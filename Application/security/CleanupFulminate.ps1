$ErrorActionPreference = 'Stop'
$appRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$python = Join-Path $appRoot 'python\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $python = Join-Path $appRoot '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath (Join-Path $appRoot '.git')) {
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
            $python = Join-Path $appRoot 'node_modules\.fulminate-setup\venv\Scripts\python.exe'
        }
    } else {
        $python = $null
    }
}
if (-not $python -or -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Write-Host 'Python was not found. In a packaged build, extract the complete package again.'
    Write-Host 'In a source checkout, run StartFulminate.bat to prepare Python first.'
    exit 1
}
$env:FULMINATE_APP_ROOT = $appRoot
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = $appRoot + ';' + (Join-Path $appRoot 'python\Lib\site-packages')
Push-Location -LiteralPath $appRoot
try {
    & $python -u -m Application.security.windows_cleanup_cli scan
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    while ($true) {
        Write-Host "`n1. Scan only`n2. Clean temporary files`n3. Deep cleanup`n4. Cancel"
        $selection = Read-Host 'Select'
        switch ($selection) {
            '1' { & $python -u -m Application.security.windows_cleanup_cli scan }
            '2' { & $python -u -m Application.security.windows_cleanup_cli temporary }
            '3' { & $python -u -m Application.security.windows_cleanup_cli deep }
            '4' { exit 0 }
            default { Write-Host 'Select 1, 2, 3, or 4.' }
        }
    }
} finally { Pop-Location }
