function Read-ModuleCatalog {
    $catalogPath = Join-Path $RepoRoot "Application\modules\catalog.json"
    $catalog = Get-Content -LiteralPath $catalogPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($catalog.schema_version -ne 1 -or $catalog.registry_version -ne 1) {
        throw "Unsupported optional module catalog version."
    }
    return $catalog
}

function Resolve-CatalogModules {
    param([object]$Catalog, [hashtable]$Selected)

    $known = @{}
    $pathOwners = @{}
    foreach ($module in @($catalog.modules)) {
        $id = [string]$module.id
        if ($known.ContainsKey($id)) { throw "Duplicate optional module ID: $id" }
        $known[$id] = $module
        foreach ($relativePath in @($module.source_paths)) {
            $sourcePath = [IO.Path]::GetFullPath((Join-Path $RepoRoot ([string]$relativePath)))
            $repoPrefix = $RepoRoot.TrimEnd('\') + '\'
            if (-not $sourcePath.StartsWith($repoPrefix, [StringComparison]::OrdinalIgnoreCase)) {
                throw "Catalog path escapes repository root: $relativePath"
            }
            if ($pathOwners.ContainsKey($sourcePath)) { throw "Catalog path has multiple owners: $relativePath" }
            $pathOwners[$sourcePath] = $id
        }
    }

    $changed = $true
    while ($changed) {
        $changed = $false
        foreach ($id in @($selected.Keys)) {
            if (-not $known.ContainsKey($id)) { throw "Unknown optional module selected: $id" }
            foreach ($requiredId in @($known[$id].requires)) {
                if (-not $known.ContainsKey([string]$requiredId)) { throw "Module $id requires unknown module $requiredId" }
                if (-not $selected.ContainsKey([string]$requiredId)) {
                    $selected[[string]$requiredId] = $true
                    $changed = $true
                }
            }
        }
    }

    $selectedIds = @($catalog.modules | Where-Object { $selected.ContainsKey([string]$_.id) } | ForEach-Object { [string]$_.id })
    foreach ($module in @($catalog.modules | Where-Object { $selected.ContainsKey([string]$_.id) })) {
        foreach ($relativePath in @($module.source_paths)) {
            if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot ([string]$relativePath)))) {
                throw "Selected module $($module.id) catalog path is missing: $relativePath"
            }
        }
    }
    $requirementFiles = [Collections.Generic.List[string]]::new()
    $requirementFiles.Add("requirements-core.txt")
    foreach ($module in @($catalog.modules | Where-Object { $selected.ContainsKey([string]$_.id) })) {
        foreach ($relativePath in @($module.requirements_files)) {
            $path = [IO.Path]::GetFullPath((Join-Path $RepoRoot ([string]$relativePath)))
            if (-not (Test-Path -LiteralPath $path)) { throw "Optional requirements file is missing: $relativePath" }
            $requirementFiles.Add([string]$relativePath)
        }
    }
    $requirementsPath = Resolve-RequirementsLock -RequirementFiles $requirementFiles.ToArray()
    $env:FULMINATE_BUILD_MODULES = ConvertTo-Json -Compress -InputObject @($selectedIds)
    [PSCustomObject]@{ Catalog = $catalog; SelectedIds = $selectedIds; RequirementsPath = $requirementsPath }
}

function Get-RequirementsLock {
    param([string[]]$RequirementFiles, [string]$UnsupportedMessage = "Selected requirements are unsupported by the bundled Python runtime.")
    $lockRoot = Join-Path $RepoRoot "requirements\constraints"
    $manifest = Get-Content -LiteralPath (Join-Path $lockRoot "profiles.json") -Raw | ConvertFrom-Json
    if ($manifest.schema_version -ne 1 -or $manifest.python_version -ne $PythonVersion -or $manifest.platform -ne "win_amd64") {
        throw "Dependency locks do not support this bundled Python runtime."
    }
    $selected = @($RequirementFiles | ForEach-Object { $_.Replace('\', '/').ToLowerInvariant() } | Sort-Object -Unique)
    foreach ($file in $selected) {
        $expected = $manifest.requirements_sha256.PSObject.Properties[$file]
        $text = (Get-Content -LiteralPath (Join-Path $RepoRoot $file) -Raw -Encoding UTF8).Replace("`r`n", "`n")
        $hasher = [Security.Cryptography.SHA256]::Create()
        try { $actual = ([BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($text)))).Replace('-', '').ToLowerInvariant() }
        finally { $hasher.Dispose() }
        if ($null -eq $expected -or $actual -ne $expected.Value) {
            throw "Dependency requirements changed without updating the verified locks: $file"
        }
    }
    $profile = @($manifest.profiles | Where-Object { (@($_.requirements_files | Sort-Object -Unique) -join '|') -eq ($selected -join '|') })
    if (@($manifest.unsupported_requirement_files | Where-Object { $_ -in $selected }).Count -gt 0) {
        throw $UnsupportedMessage
    }
    if ($profile.Count -ne 1) { throw "No verified dependency lock exists for the selected module requirements." }
    $lockPath = Join-Path $lockRoot ([string]$profile[0].lock_file)
    if (-not (Test-Path -LiteralPath $lockPath -PathType Leaf)) { throw "The selected dependency lock is missing." }
    return $lockPath
}

function Install-LockedPythonRequirements {
    $actualVersion = & $PythonExe -I -c "import platform; print(platform.python_version())"
    if ($LASTEXITCODE -ne 0 -or $actualVersion.Trim() -ne $PythonVersion) {
        throw "The staged Python runtime does not match the verified dependency locks."
    }
    $bootstrapLock = Join-Path $RepoRoot "requirements\constraints\bootstrap.txt"
    $pipRequirement = (Get-Content -LiteralPath $bootstrapLock | Where-Object { $_ -match '^pip==' } | Select-Object -First 1).Split(' ')[0]
    if ($pipRequirement -notmatch '^pip==[0-9][0-9.]*$') { throw "The verified pip bootstrap pin is missing." }
    try {
        Invoke-External -Label "ensurepip" -Command { & $PythonExe -I -m ensurepip --upgrade } -FailureMessage "ensurepip failed."
    } catch {
        Ensure-VerifiedGetPip
        $pipWheel = Get-VerifiedBootstrapWheel
        Invoke-External -Label "verified get-pip fallback" -Command {
            & $PythonExe -I $GetPipPath --no-index --no-deps --no-setuptools --no-wheel $pipWheel --no-warn-script-location
        } -FailureMessage "Verified pip bootstrap failed."
    }
    Invoke-External -Label "locked pip setup" -Command {
        & $PythonExe -I -m pip install --upgrade --require-hashes --only-binary=:all: -r $bootstrapLock --no-warn-script-location
    } -FailureMessage "Locked pip setup failed."
    # The NuGet runtime also carries an older pip wheel with its own CA bundle.
    $pipWheel = Get-VerifiedBootstrapWheel
    $ensurepip = Join-Path $PythonRoot 'Lib\ensurepip'
    $initializer = Join-Path $ensurepip '__init__.py'
    $text = Get-Content -LiteralPath $initializer -Raw -Encoding UTF8
    if ($text -notmatch '(?m)^_PIP_VERSION = "[0-9.]+"') { throw 'Unrecognized ensurepip version declaration.' }
    $version = $pipRequirement.Substring(5)
    $text = $text -replace '(?m)^_PIP_VERSION = "[0-9.]+"', ('_PIP_VERSION = "' + $version + '"')
    [IO.File]::WriteAllText($initializer, $text, [Text.UTF8Encoding]::new($false))
    Get-ChildItem -LiteralPath (Join-Path $ensurepip '_bundled') -Filter 'pip-*.whl' -File | Remove-Item -Force
    Copy-Item -LiteralPath $pipWheel -Destination (Join-Path $ensurepip '_bundled') -Force
    Invoke-External -Label "locked requirements install" -Command {
        & $PythonExe -I -m pip install --require-hashes --only-binary=:all: -r $BuildRequirementsPath --target $BundledSitePackages --ignore-installed --no-warn-script-location
    } -FailureMessage "Locked requirements install failed."
}

function Get-VerifiedBootstrapWheel {
    $lockRoot = Join-Path $RepoRoot "requirements\constraints"
    $spec = (Get-Content -LiteralPath (Join-Path $lockRoot "profiles.json") -Raw | ConvertFrom-Json).bootstrap
    $pin = Get-Content -LiteralPath (Join-Path $lockRoot "bootstrap.txt") -Raw
    if ($pin.Trim() -ne "pip==$($spec.version) --hash=sha256:$($spec.sha256)") {
        throw "The bootstrap wheel and pip lock do not match."
    }
    $wheelPath = Join-Path $CacheRoot ([IO.Path]::GetFileName([string]$spec.filename))
    if (-not (Test-Path -LiteralPath $wheelPath -PathType Leaf)) {
        $temporary = "$wheelPath.download"
        try {
            Invoke-WebRequest -Uri ([string]$spec.url) -OutFile $temporary
            if ((Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash.ToLowerInvariant() -ne $spec.sha256) {
                throw "Downloaded bootstrap wheel failed its SHA-256 integrity check."
            }
            Move-Item -LiteralPath $temporary -Destination $wheelPath
        } finally {
            Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue
        }
    }
    if ((Get-FileHash -LiteralPath $wheelPath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $spec.sha256) {
        throw "Cached bootstrap wheel failed its SHA-256 integrity check."
    }
    return $wheelPath
}

function Apply-ModuleBuildSelection {
    param([object]$Selection)

    $selected = @{}
    foreach ($id in @($Selection.SelectedIds)) { $selected[[string]$id] = $true }
    $stagePrefix = $StageRoot.TrimEnd('\') + '\'
    foreach ($module in @($Selection.Catalog.modules | Where-Object { $selected.ContainsKey([string]$_.id) })) {
        foreach ($relativePath in @($module.source_paths)) {
            $source = [IO.Path]::GetFullPath((Join-Path $RepoRoot ([string]$relativePath)))
            $target = [IO.Path]::GetFullPath((Join-Path $StageRoot ([string]$relativePath)))
            if (-not $target.StartsWith($stagePrefix, [StringComparison]::OrdinalIgnoreCase)) {
                throw "Refusing staged copy outside stage root: $relativePath"
            }
            if (-not (Test-Path -LiteralPath $target)) {
                $parent = Split-Path -Parent $target
                if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
                Copy-Item -LiteralPath $source -Destination $target -Recurse -Force
            }
        }
    }
    foreach ($module in @($Selection.Catalog.modules)) {
        if ($selected.ContainsKey([string]$module.id)) { continue }
        foreach ($relativePath in @($module.source_paths)) {
            $target = [IO.Path]::GetFullPath((Join-Path $StageRoot ([string]$relativePath)))
            if (-not $target.StartsWith($stagePrefix, [StringComparison]::OrdinalIgnoreCase)) {
                throw "Refusing staged exclusion outside stage root: $relativePath"
            }
            if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
        }
    }
    $manifestModules = @($Selection.Catalog.modules | Where-Object { $selected.ContainsKey([string]$_.id) } | ForEach-Object {
        [ordered]@{ id = [string]$_.id; version = [string]$_.version; min_registry_version = [int]$_.min_registry_version }
    })
    $manifest = [ordered]@{ schema_version = 1; registry_version = 1; selection_schema_version = 2; modules = $manifestModules }
    $manifestPath = Join-Path $StageRoot "module-manifest.json"
    $manifestJson = $manifest | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText($manifestPath, $manifestJson, [Text.UTF8Encoding]::new($false))
}

function Test-StagedModuleSelection {
    param(
        [object]$Selection,
        [hashtable[]]$AdditionalRouteChecks = @()
    )

    $port = Find-FreeLocalPort
    $process = $null
    $verificationToken = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
    $verificationHeaders = @{ Authorization = "Bearer $verificationToken" }
    $originalSidecarToken = $env:FULMINATE_SIDECAR_TOKEN
    $originalCallerTokens = $env:FULMINATE_CALLER_TOKENS
    $env:PYTHONNOUSERSITE = "1"
    $env:PYTHONPATH = $BundledSitePackages
    $env:FULMINATE_APP_ROOT = $StageRoot
    $env:FULMINATE_SIDECAR_TOKEN = $verificationToken
    $env:FULMINATE_CALLER_TOKENS = (@{ browser_dev = $verificationToken } | ConvertTo-Json -Compress)
    try {
        $process = Start-Process -FilePath $PythonExe -ArgumentList @(
            "-m", "Application.sidecar.runner", "--host", "127.0.0.1", "--port", $port
        ) -WorkingDirectory $StageRoot -PassThru -WindowStyle Hidden
        if (-not (Wait-HttpHealth -BaseUrl "http://127.0.0.1:$port" -TimeoutSeconds 30)) {
            throw "Staged module verification sidecar did not become healthy."
        }
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/modules" -Headers $verificationHeaders -TimeoutSec 5
        $actual = @{}
        foreach ($record in @($response.modules)) { $actual[[string]$record.id] = [bool]$record.available }
        $expected = @{}
        foreach ($id in @($Selection.SelectedIds)) { $expected[[string]$id] = $true }
        foreach ($module in @($Selection.Catalog.modules)) {
            $id = [string]$module.id
            if ([bool]$actual[$id] -ne $expected.ContainsKey($id)) { throw "Staged module state mismatch for $id" }
        }
        $openApi = Invoke-RestMethod -Uri "http://127.0.0.1:$port/openapi.json" -Headers $verificationHeaders -TimeoutSec 5
        $routes = @($openApi.paths.PSObject.Properties.Name)
        foreach ($rule in @(
            @{ Id = "download-pw"; Prefix = "/download/" },
            @{ Id = "download-pw"; Prefix = "/api/downloads/" },
            @{ Id = "ledgers"; Prefix = "/api/ledgers/" }
        )) {
            $present = @($routes | Where-Object { $_.StartsWith($rule.Prefix) }).Count -gt 0
            if ($present -ne $expected.ContainsKey($rule.Id)) { throw "Staged route mismatch for $($rule.Id): $($rule.Prefix)" }
        }
        foreach ($rule in @(
            @{ Id = "notices-basic"; Path = "/api/notices" },
            @{ Id = "notices-basic"; Path = "/api/notices/sync" },
            @{ Id = "notices-basic"; Path = "/api/notices/export" }
        ) + $AdditionalRouteChecks) {
            $present = $routes -contains $rule.Path
            if ($present -ne $expected.ContainsKey($rule.Id)) {
                throw "Staged route mismatch for $($rule.Id): $($rule.Path)"
            }
        }
        Write-Host "    Staged optional module states and routes OK"
    } finally {
        if ($process -and -not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PYTHONNOUSERSITE -ErrorAction SilentlyContinue
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
        Remove-Item Env:FULMINATE_APP_ROOT -ErrorAction SilentlyContinue
        if ($null -eq $originalSidecarToken) {
            Remove-Item Env:FULMINATE_SIDECAR_TOKEN -ErrorAction SilentlyContinue
        } else {
            $env:FULMINATE_SIDECAR_TOKEN = $originalSidecarToken
        }
        if ($null -eq $originalCallerTokens) {
            Remove-Item Env:FULMINATE_CALLER_TOKENS -ErrorAction SilentlyContinue
        } else {
            $env:FULMINATE_CALLER_TOKENS = $originalCallerTokens
        }
    }
}
