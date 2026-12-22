# Local browser variant helpers; invoked by the existing pre-alpha build only.
$script:RequiredShippingSourceFiles = @(
    'upcoming.json',
    'Application\sidecar\runner.py',
    'Application\security\CleanupFulminate.bat', 'Application\security\CleanupFulminate.ps1',
    'Application\security\windows_cleanup.py', 'Application\security\windows_cleanup_os.py',
    'Application\security\windows_cleanup_cli.py', 'Application\security\authentication\account_inspection.py'
)
$script:CliShippingFiles = [ordered]@{
    'fulminate.cmd' = 'cli/fulminate.cmd'
    'cli/__init__.py' = 'cli/__init__.py'
    'cli/__main__.py' = 'cli/__main__.py'
    'cli/commands.py' = 'cli/commands.py'
    'cli/purchase_reco.py' = 'cli/purchase_reco.py'
    'cli/reco_share.py' = 'cli/reco_share.py'
    'cli/reco_match.py' = 'cli/reco_match.py'
    'cli/reco_match_sparse.py' = 'cli/reco_match_sparse.py'
    'cli/README.md' = 'cli/README.md'
    'cli/SKILL.md' = 'cli/APP_SKILL.md'
    'cli/RECO_SKILL.md' = 'plugins/fulminate-reco/skills/fulminate-reco/SKILL.md'
}

function Assert-ShippingSourceFiles {
    param([switch]$WithCli)
    $required = $script:RequiredShippingSourceFiles
    if ($WithCli) { $required += @($script:CliShippingFiles.Values) }
    $missing = @($required | Where-Object {
        -not (Test-Path -LiteralPath (Join-Path $RepoRoot $_) -PathType Leaf)
    })
    if ($missing.Count) { throw "Required release source files are missing: $($missing -join ', ')" }
}

function Stage-FulminateCli {
    Ensure-Dir (Join-Path $StageRoot 'cli')
    foreach ($entry in $script:CliShippingFiles.GetEnumerator()) {
        Copy-Item -LiteralPath (Join-Path $RepoRoot $entry.Value) -Destination (Join-Path $StageRoot $entry.Key)
    }
}

function Build-AndStageLocalUi {
    Push-Location $UiRoot
    try {
        Invoke-External -Label 'Build local browser UI' -Command { npm run build:local } -FailureMessage 'Local browser UI build failed.'
    } finally { Pop-Location }
    Copy-Item -LiteralPath (Join-Path $UiRoot 'dist-local') -Destination (Join-Path $StageRoot 'ui') -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $RepoRoot 'build/pre-alpha/StartFulminate.bat') -Destination $StageRoot
    Verify-StagedLocalWeb
}

function Verify-StagedLocalWeb {
    $originalRoot = $env:FULMINATE_APP_ROOT
    $originalPath = $env:PYTHONPATH
    try {
        $env:FULMINATE_APP_ROOT = $StageRoot
        $env:PYTHONPATH = "$StageRoot;$BundledSitePackages"
        Push-Location $StageRoot
        try {
            @'
from pathlib import Path
from Application.sidecar.local_web import verify_assets
verify_assets(Path('ui/dist-local'))
import uvicorn, httpx, Application.sidecar.runner
print('Bundled local browser assets and imports OK (no application launch)')
'@ | & $PythonExe -
            if ($LASTEXITCODE -ne 0) { throw 'Bundled local browser validation failed.' }
        } finally { Pop-Location }
    } finally {
        $env:FULMINATE_APP_ROOT = $originalRoot
        $env:PYTHONPATH = $originalPath
    }
}

function Assert-StageNotRunning {
    param([string]$Stage)
    $prefix = [IO.Path]::GetFullPath($Stage).TrimEnd('\') + '\'
    $running = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
    })
    if ($running.Count) { throw 'Close the running staged Fulminate before rebuilding. Nothing was stopped.' }
}

function Assert-ShippingLayout {
    param(
        [string[]]$AllowedTopLevel,
        [string[]]$AdditionalRequiredFiles = @()
    )
    $allowedTopLevel += if ($CurrentVariant -eq 'Desktop') { 'Fulminate.exe' } else { 'StartFulminate.bat' }
    $allowedTopLevel += $script:VcRuntimeNames
    foreach ($entry in Get-ChildItem -LiteralPath $StageRoot -Force) {
        if ($entry.Name -notin $allowedTopLevel) {
            throw 'Unexpected top-level release content. Review the staging allowlist.'
        }
    }
    foreach ($entry in Get-ChildItem -LiteralPath $StageRoot -Recurse -Force) {
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Release links are not permitted.' }
        if ($entry.Name -match '^\.fulminate-|^\.owner-|^app_settings\.(txt|json)$|^remote_access_policy\.json$|^clients\.sqlite3(?:-wal|-shm)?$|^sidecar-runtime.*\.json$|^storage_state.*\.json$|^cookies\.json$' -or
                $entry.Name -match '\.(log|pid|7z)$|-(wal|shm)$') {
            throw 'Runtime or private state found in the release stage.'
        }
    }
    $required = @('python\python.exe', 'module-manifest.json') + $script:RequiredShippingSourceFiles
    $required += $AdditionalRequiredFiles
    $missing = @($required | Where-Object {
        -not (Test-Path -LiteralPath (Join-Path $StageRoot $_) -PathType Leaf)
    })
    if ($missing.Count) { throw "Required runtime content is missing: $($missing -join ', ')" }
    if ($CurrentVariant -eq 'WebServer' -and (Test-Path -LiteralPath $ExeDest)) { throw 'The WebServer ZIP must not contain Tauri.' }
}
