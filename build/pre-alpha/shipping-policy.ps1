# Name-based rules apply at every depth, including future nested test/cache folders.
$script:ShippingExcludedDirectories = @(
    '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache', '.cache',
    '.hypothesis', '.tox', '.nox', 'tests', 'test', '__tests__',
    'test_data', 'testdata', 'test-data', '.git', 'node_modules'
)
$script:ShippingExcludedFiles = @('*.pyc', '*.pyo', 'test_*.py', '*_test.py', '*.test.*', '*.spec.*', '*.7z')

function Complete-ShippingStage {
    $stagePath = [IO.Path]::GetFullPath($StageRoot).TrimEnd('\')
    $buildPath = [IO.Path]::GetFullPath($BuildRoot).TrimEnd('\')
    if ($stagePath -eq $buildPath -or -not $stagePath.StartsWith($buildPath + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Refusing shipping cleanup outside a dedicated stage directory.'
    }
    $stagePrefix = $stagePath + '\'
    # Verification can recreate caches. Clean only after verification, before ZIP.
    $entries = @(Get-ChildItem -LiteralPath $stagePath -Recurse -Force -ErrorAction Stop)
    foreach ($entry in $entries) {
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Shipping stage contains a link; refusing recursive cleanup.'
        }
    }
    foreach ($entry in @($entries | Sort-Object { $_.FullName.Length } -Descending)) {
        $remove = $entry.PSIsContainer -and $entry.Name -in $script:ShippingExcludedDirectories
        $relative = $entry.FullName.Substring($stagePrefix.Length).Replace('\', '/')
        # Only generated application state in the dedicated fresh-release stage.
        if ($relative -match '^(app_data|Downloads|Logs)(/|$)' -or
                $relative -match '^\.(fulminate-|owner-)' -or
                $relative -match '^(startup\.log|sidecar\.\d+\.(pid|stdout\.log|stderr\.log))$' -or
                $relative -match '^Application/notices/notices\.db(?:-wal|-shm)?$') {
            $remove = $true
        }
        if (-not $entry.PSIsContainer) {
            foreach ($pattern in $script:ShippingExcludedFiles) {
                if ($entry.Name -like $pattern) { $remove = $true; break }
            }
            if ($remove -and $entry.Extension -in @('.pyc', '.pyo')) {
                $source = [IO.Path]::ChangeExtension($entry.FullName, '.py')
                if ($entry.Directory.Name -eq '__pycache__') {
                    $source = Join-Path $entry.Directory.Parent.FullName ($entry.Name -replace '\.[^.]+(?:\.opt-\d+)?\.py[co]$', '.py')
                }
                if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
                    throw 'Shipping cleanup found bytecode without Python source; refusing to remove a possible runtime dependency.'
                }
            }
        }
        if ($remove) {
            $target = [IO.Path]::GetFullPath($entry.FullName)
            if (-not $target.StartsWith($stagePrefix, [StringComparison]::OrdinalIgnoreCase)) {
                throw 'Refusing shipping cleanup outside the stage root.'
            }
            Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction Stop
        }
    }
    # Do not overwrite installed preferences when extracting a portable upgrade.
    # First launch uses existing defaults and persists its own workspace UUID.
    foreach ($name in @('app_settings.txt', 'app_settings.json')) {
        $settingsPath = Join-Path $stagePath $name
        if (Test-Path -LiteralPath $settingsPath -PathType Leaf) {
            Remove-Item -LiteralPath $settingsPath -Force -ErrorAction Stop
        }
    }
    Write-Host '    Fresh shipping stage cleaned of generated runtime state, tests and caches.'
}
