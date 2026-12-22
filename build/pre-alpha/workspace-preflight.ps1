# Inspect existing byte-range locks without creating workspace files or stopping processes.
function Assert-BuildWorkspaceAvailable {
    param([string[]]$Stages)

    if (-not [string]::IsNullOrWhiteSpace($env:WIN_PD_OVERRIDE_LOCAL_APPDATA)) {
        throw 'Cannot safely check the shared workspace while WIN_PD_OVERRIDE_LOCAL_APPDATA is set. Close Fulminate and run the build without that override.'
    }
    $localData = [Environment]::GetFolderPath('LocalApplicationData')
    if ([string]::IsNullOrWhiteSpace($localData)) {
        throw 'Cannot locate the shared Fulminate account workspace. Close Fulminate and check Windows user storage before building.'
    }
    $roots = @((Join-Path $localData 'Fulminate\data')) + @($Stages)
    foreach ($root in $roots | Select-Object -Unique) {
        $lock = Join-Path $root '.fulminate-workspace.lock'
        $stream = $null
        $locked = $false
        try {
            $stream = [IO.File]::Open($lock, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite,
                [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete)
            $stream.Lock(0, 1)
            $locked = $true
        } catch {
            $cause = $_.Exception
            while ($cause.InnerException) { $cause = $cause.InnerException }
            if ($cause -is [IO.FileNotFoundException] -or $cause -is [IO.DirectoryNotFoundException]) { continue }
            throw 'A Fulminate workspace is in use or cannot be checked. Close the running Fulminate instance and retry the build. Nothing was stopped.'
        } finally {
            if ($stream) {
                if ($locked) { $stream.Unlock(0, 1) }
                $stream.Dispose()
            }
        }
    }
}
