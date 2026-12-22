function Ensure-Dir {
    param([string]$Path)
    New-Item -ItemType Directory -Force -Path $Path | Out-Null
}

function Reset-Path {
    param([string]$Path)
    if (Test-Path $Path) {
        Remove-Item -LiteralPath $Path -Recurse -Force
    }
}

function Invoke-Step {
    param(
        [string]$Title,
        [scriptblock]$Action
    )
    Write-Host ""
    Write-Host "==> $Title"
    $timer = [Diagnostics.Stopwatch]::StartNew()
    try {
        & $Action
    } finally {
        $timer.Stop()
        Write-Host ("    == {0}: {1:0.0}s" -f $Title, $timer.Elapsed.TotalSeconds)
    }
}

function Invoke-External {
    param(
        [string]$Label,
        [scriptblock]$Command,
        [string]$FailureMessage
    )
    $startedAt = Get-Date
    Write-Host ("    -> {0} [{1}]" -f $Label, $startedAt.ToString("HH:mm:ss"))
    & $Command
    $exitCode = $LASTEXITCODE
    $finishedAt = Get-Date
    if ($exitCode -ne 0) {
        throw "$FailureMessage Exit code: $exitCode"
    }
    $duration = [math]::Round(($finishedAt - $startedAt).TotalSeconds)
    Write-Host ("    <- {0} done in {1}s [{2}]" -f $Label, $duration, $finishedAt.ToString("HH:mm:ss"))
}

function Copy-TreeWithExclusions {
    param(
        [string]$Source,
        [string]$Destination,
        [string[]]$ExcludedDirs = @(),
        [string[]]$ExcludedFiles = @()
    )

    Ensure-Dir $Destination
    $robocopyArgs = @(
        $Source,
        $Destination,
        "/E",
        "/NFL",
        "/NDL",
        "/NJH",
        "/NJS",
        "/NC",
        "/NS",
        "/NP",
        "/R:1",
        "/W:1"
    )

    $ExcludedDirs = @($ExcludedDirs) + $script:ShippingExcludedDirectories
    $ExcludedFiles = @($ExcludedFiles) + $script:ShippingExcludedFiles
    if ($ExcludedDirs.Count -gt 0) {
        $robocopyArgs += "/XD"
        $robocopyArgs += $ExcludedDirs
    }
    if ($ExcludedFiles.Count -gt 0) {
        $robocopyArgs += "/XF"
        $robocopyArgs += $ExcludedFiles
    }

    & robocopy @robocopyArgs | Out-Null
    $exitCode = $LASTEXITCODE
    if ($exitCode -ge 8) {
        throw "robocopy failed for $Source with exit code $exitCode"
    }
}

function Initialize-BundledPython {
    Ensure-Dir $CacheRoot
    Ensure-VerifiedPythonPackage

    Write-Host "    Preparing bundled Python package cache..."
    $ExtractRoot = Join-Path $WorkRoot "python-extract"
    $PythonZipPath = Join-Path $CacheRoot "python-$PythonVersion.zip"
    Reset-Path $ExtractRoot
    Ensure-Dir $ExtractRoot

    Write-Host "    Expanding bundled Python archive..."
    Copy-Item -LiteralPath $PythonPackagePath -Destination $PythonZipPath -Force
    try {
        Expand-Archive -LiteralPath $PythonZipPath -DestinationPath $ExtractRoot -Force
    } finally {
        Remove-Item -LiteralPath $PythonZipPath -Force -ErrorAction SilentlyContinue
    }

    Write-Host "    Copying bundled Python runtime files..."
    Invoke-StagedFileOperationWithRetry -Label "Copy bundled Python runtime" -Action { Copy-Item -Path (Join-Path $ExtractRoot "tools\*") -Destination $PythonRoot -Recurse -Force }
    Ensure-Dir $BundledSitePackages

    if (-not (Test-Path $PythonExe)) {
        throw "Bundled python.exe not found at $PythonExe"
    }

    $env:PYTHONNOUSERSITE = "1"
    $env:PYTHONPATH = $BundledSitePackages
    $env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
    $env:PIP_NO_WARN_SCRIPT_LOCATION = "1"

    try {
        Install-LockedPythonRequirements

        Invoke-External -Label "python runtime verification" -Command {
            & $PythonExe -c "import fastapi, httpx, pandas, playwright; print('python runtime ok')"
        } -FailureMessage "Bundled python runtime verification failed."
    } finally {
        Remove-Item Env:PYTHONNOUSERSITE -ErrorAction SilentlyContinue
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
        Remove-Item Env:PIP_DISABLE_PIP_VERSION_CHECK -ErrorAction SilentlyContinue
        Remove-Item Env:PIP_NO_WARN_SCRIPT_LOCATION -ErrorAction SilentlyContinue
    }
}

function Install-LockedUiDependencies {
    if ($SkipNpmCi) {
        return
    }

    foreach ($path in @($UiRoot, (Join-Path $UiRoot 'node_modules'))) {
        $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Refusing to install UI dependencies through a linked directory: $path"
        }
    }
    Push-Location $UiRoot
    try {
        Invoke-External -Label "npm ci" -Command { npm ci } -FailureMessage "npm ci failed."
    } finally {
        Pop-Location
    }
}

function Build-TauriExecutable {
    if (-not (Test-Path $TauriCmd)) {
        throw "Tauri CLI not found at $TauriCmd"
    }

    $env:CARGO_TARGET_DIR = $CargoTargetDir
    Push-Location $WindowsRoot
    try {
        Invoke-External -Label "tauri build --no-bundle" -Command {
            & $TauriCmd build --config $TauriConfigPath --no-bundle -- --locked
        } -FailureMessage "tauri build failed."
    } finally {
        Pop-Location
        Remove-Item Env:CARGO_TARGET_DIR -ErrorAction SilentlyContinue
    }

    if (-not (Test-Path $ExeSource)) {
        throw "Tauri executable not found at $ExeSource"
    }
}

function Assert-ApprovalOverlayAssets {
    if (-not (Test-Path $ExeDest -PathType Leaf)) {
        throw "Staged Fulminate executable is missing."
    }
    $embedded = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($ExeDest))
    foreach ($required in @("mcp-approval.html", "/mcp-approval-shell.js", "/assets/mcpApproval-")) {
        if (-not $embedded.Contains($required)) {
            throw "Staged Fulminate executable is missing approval asset marker: $required"
        }
    }
    Write-Host "    Staged MCP approval assets verified."
}
