param([Parameter(Mandatory)][string]$ExtractedRoot)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Package launch verification requires a disposable GitHub-hosted Windows runner.'
}
$RepoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
. (Join-Path $RepoRoot 'build/pre-alpha/stage-verification.ps1')
. (Join-Path $RepoRoot 'build/pre-alpha/public-ci-bootstrap.ps1')
. (Join-Path $RepoRoot 'build/pre-alpha/microsoft-runtime-evidence.ps1')
$systemPowerShell = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'

function Invoke-PackagedSetup($Root, $Mode = 'Text') {
    & $systemPowerShell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $Root 'runtime-setup/runtime-setup.ps1') -OutputMode $Mode
}

function Assert-SetupSuccess($Root, [switch]$FromCache) {
    $output = @(Invoke-PackagedSetup $Root)
    $exitCode = $LASTEXITCODE
    $output | Write-Host
    if ($exitCode -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $Root 'python/.fulminate-setup-lite-runtime'))) {
        throw "Packaged setup failed with exit code $exitCode."
    }
    if ($FromCache -and ($output -match '^Downloading |Collecting .*https?://')) {
        throw 'Setup attempted a download with a complete verified cache.'
    }
}

function Test-WebLauncher {
    $launcher = Start-Process -FilePath $env:ComSpec -ArgumentList '/d /c StartFulminate.bat' -WorkingDirectory $StageRoot -PassThru -WindowStyle Hidden
    try {
        $deadline = [DateTime]::UtcNow.AddMinutes(8)
        while ([DateTime]::UtcNow -lt $deadline -and -not $launcher.HasExited) {
            $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($launcher.Id)" |
                Where-Object { $_.ExecutablePath -ieq $PythonExe })
            foreach ($child in $children) {
                $ports = @(Get-NetTCPConnection -State Listen -OwningProcess $child.ProcessId -ErrorAction SilentlyContinue |
                    Where-Object LocalAddress -eq '127.0.0.1')
                foreach ($port in $ports) {
                    $url = "http://127.0.0.1:$($port.LocalPort)"
                    try {
                        $health = Invoke-WebRequest -Uri "$url/health" -NoProxy -UseBasicParsing -TimeoutSec 2
                        $page = Invoke-WebRequest -Uri "$url/" -NoProxy -UseBasicParsing -TimeoutSec 2
                        if ($health.StatusCode -eq 200 -and $page.Headers['Content-Type'] -match 'text/html') {
                            Write-Host 'WebServer Setup Lite Portable launcher served the UI using its extracted Python.'
                            return
                        }
                    } catch { continue }
                }
            }
            Start-Sleep -Milliseconds 500
        }
        throw 'WebServer Setup Lite Portable did not serve the UI using its extracted Python.'
    } finally {
        if (-not $launcher.HasExited) {
            & taskkill.exe /PID $launcher.Id /T /F | Out-Null
            if (-not $launcher.WaitForExit(15000)) { throw 'WebServer Setup Lite Portable did not stop.' }
        }
        $launcher.Dispose()
    }
}

$desktopFolders = @(Get-ChildItem -LiteralPath $ExtractedRoot -Directory -Filter 'Fulminate-Desktop-Setup-Lite-Portable-*')
$webFolders = @(Get-ChildItem -LiteralPath $ExtractedRoot -Directory -Filter 'Fulminate-WebServer-Setup-Lite-Portable-*')
if ($desktopFolders.Count -gt 1 -or $webFolders.Count -gt 1 -or
        $desktopFolders.Count + $webFolders.Count -eq 0) { throw 'Expected one or both verified Setup Lite Portable variants.' }
$desktopRoot = if ($desktopFolders.Count) { $desktopFolders[0].FullName }
$webRoot = if ($webFolders.Count) { $webFolders[0].FullName }

$proxy = $env:HTTPS_PROXY
$httpProxy = $env:HTTP_PROXY
$cache = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Fulminate/Cache'
if (Test-Path -LiteralPath $cache) { throw 'Expected a fresh download cache on the disposable runner.' }

if ($desktopRoot) {
    $manifestPath = Join-Path $desktopRoot 'runtime-setup/manifest.json'
    $manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
    [IO.Directory]::CreateDirectory($cache) | Out-Null
    $badArchive = Join-Path $cache $manifest.python.filename
    [IO.File]::WriteAllText($badArchive, 'deliberately invalid test archive')
    $failure = @(Invoke-PackagedSetup $desktopRoot Json | ForEach-Object { $_ | ConvertFrom-Json })
    if ($LASTEXITCODE -eq 0 -or $failure[-1].type -ne 'failed' -or
        $failure[-1].message -notmatch 'failed SHA-256 verification' -or
        (Test-Path -LiteralPath $badArchive) -or (Test-Path -LiteralPath (Join-Path $desktopRoot 'python'))) {
        throw 'Packaged setup failed the corrupt-cache and safe-retry check.'
    }

    $lock = [IO.File]::Open((Join-Path $desktopRoot '.fulminate-setup-lite.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    try {
        $textEvents = @(Invoke-PackagedSetup $desktopRoot)
        $textCode = $LASTEXITCODE
        $jsonEvents = @(Invoke-PackagedSetup $desktopRoot Json | ForEach-Object { ($_ | ConvertFrom-Json).message })
        if ($textCode -eq 0 -or $LASTEXITCODE -eq 0 -or ($textEvents -join '|') -cne ($jsonEvents -join '|')) {
            throw 'Concurrent setup or Text/JSON message parity check failed.'
        }
    } finally { $lock.Dispose() }

    # Interrupt the exact shipped engine after it starts the dependency stage.
    $setupScript = Join-Path $desktopRoot 'runtime-setup/runtime-setup.ps1'
    $stdout = Join-Path $ExtractedRoot 'setup-interruption.stdout'
    $stderr = Join-Path $ExtractedRoot 'setup-interruption.stderr'
    $arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $setupScript + '" -OutputMode Json'
    $interrupted = Start-Process -FilePath $systemPowerShell -ArgumentList $arguments -WorkingDirectory $desktopRoot -PassThru -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    try {
        $deadline = [DateTime]::UtcNow.AddMinutes(8)
        while (-not $interrupted.HasExited -and [DateTime]::UtcNow -lt $deadline) {
            if (Select-String -LiteralPath $stdout -SimpleMatch '"stage":"dependencies"' -Quiet) { break }
            Start-Sleep -Milliseconds 100
        }
        if ($interrupted.HasExited -or [DateTime]::UtcNow -ge $deadline) {
            throw 'Packaged setup did not reach the dependency stage for the interruption check.'
        }
    } finally {
        if (-not $interrupted.HasExited) { $interrupted.Kill() }
        if (-not $interrupted.WaitForExit(15000)) { throw 'Interrupted setup process did not exit.' }
        $interrupted.Dispose()
    }
    if (Test-Path -LiteralPath (Join-Path $desktopRoot 'python/.fulminate-setup-lite-runtime')) {
        throw 'Interrupted setup left a false completion receipt.'
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    do {
        $ownedChildren = @(Get-CimInstance Win32_Process | Where-Object {
            $_.ExecutablePath -and $_.ExecutablePath.StartsWith(
                ($desktopRoot + '\.fulminate-setup-lite-work-'), [StringComparison]::OrdinalIgnoreCase)
        })
        if (-not $ownedChildren.Count) { break }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($ownedChildren.Count) { throw 'Interrupted setup left child processes running.' }

    Assert-SetupSuccess $desktopRoot
    try {
        $env:HTTPS_PROXY = 'http://127.0.0.1:1'
        $env:HTTP_PROXY = $env:HTTPS_PROXY
        $movedDesktop = Join-Path $ExtractedRoot ("Desktop moved " + [char]0x00E9)
        [IO.Directory]::Move($desktopRoot, $movedDesktop)
        $desktopRoot = $movedDesktop
        Assert-SetupSuccess $desktopRoot -FromCache
    } finally {
        $env:HTTPS_PROXY = $proxy
        $env:HTTP_PROXY = $httpProxy
    }
}

$env:FULMINATE_PUBLIC_CI_BOOTSTRAP = '1'
$previousBrowser = $env:BROWSER
try {
    $env:BROWSER = "$env:ComSpec /d /c exit 0 %s"
    foreach ($root in @($desktopRoot, $webRoot) | Where-Object { $_ }) {
        $StageRoot = $root
        $PythonExe = Join-Path $StageRoot 'python/python.exe'
        $BundledSitePackages = Join-Path $StageRoot 'python/Lib/site-packages'
        if ($root -eq $webRoot) {
            if (Test-Path -LiteralPath $PythonExe) { throw 'WebServer ZIP unexpectedly has an installed runtime.' }
            if ($desktopRoot) {
                $env:HTTPS_PROXY = 'http://127.0.0.1:1'
                $env:HTTP_PROXY = $env:HTTPS_PROXY
            }
            try { Test-WebLauncher }
            finally {
                $env:HTTPS_PROXY = $proxy
                $env:HTTP_PROXY = $httpProxy
            }
            $webLog = Join-Path $StageRoot 'Setup-Lite.log'
            if (-not (Test-Path -LiteralPath (Join-Path $StageRoot 'python/.fulminate-setup-lite-runtime')) -or
                ($desktopRoot -and (Select-String -LiteralPath $webLog -Pattern '^Downloading |Collecting .*https?://' -Quiet))) {
                throw 'WebServer launcher did not finish the expected runtime setup.'
            }
        }
        $crtEvidence = @{ wheels = @(); errors = @() }
        Test-StagedWheelRuntimes -StagePath $StageRoot -Result $crtEvidence
        if ($crtEvidence.errors.Count) { throw 'Installed native runtime verification failed.' }
        $installedManifest = Get-Content -Raw -LiteralPath (Join-Path $StageRoot 'module-manifest.json') | ConvertFrom-Json
        $catalog = Get-Content -Raw -LiteralPath (Join-Path $RepoRoot 'Application/modules/catalog.json') | ConvertFrom-Json
        $expected = @($catalog.modules | Where-Object public_selected | ForEach-Object id)
        $actual = @($installedManifest.modules | ForEach-Object id)
        if (($expected -join '|') -cne ($actual -join '|')) { throw 'Packaged module selection differs from the public catalog.' }
        & (Join-Path $StageRoot 'fulminate.cmd') --help
        if ($LASTEXITCODE -ne 0) { throw 'Packaged CLI did not start.' }
        if ($root -eq $desktopRoot) {
            Initialize-PublicCiVerification
            $ExeDest = Join-Path $StageRoot 'Fulminate.exe'
            Verify-StagedExecutable
        }
    }
} finally {
    $env:BROWSER = $previousBrowser
}
Write-Host 'Distributed ZIP integration passed. Installer GUI interaction and clean-machine acceptance are separate manual checks.'
