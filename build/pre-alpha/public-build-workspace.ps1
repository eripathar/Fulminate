function New-PublicBuildRun {
    param([Parameter(Mandatory)][string]$OutputRoot)
    $root = [IO.Path]::GetFullPath($OutputRoot)
    Assert-RuntimePlainPath $root
    [IO.Directory]::CreateDirectory($root) | Out-Null
    Assert-RuntimePlainPath $root
    $run = Join-Path $root ('run-' + [Guid]::NewGuid().ToString('N'))
    # New-Item without Force refuses a pre-existing run directory.
    New-Item -ItemType Directory -Path $run -ErrorAction Stop | Out-Null
    return $run
}

function Enter-BuildCheckoutLock {
    param([Parameter(Mandatory)][string]$Checkout)
    # An exclusive handle also covers callers reaching the checkout through a drive alias.
    $path = Join-Path $Checkout 'build/pre-alpha/.build.lock'
    Assert-RuntimePlainPath $path
    try {
        return [IO.File]::Open($path, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    } catch [IO.IOException] {
        throw 'Cannot lock this checkout for building. Check for another build and verify the directory is writable.'
    }
}
