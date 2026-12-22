@echo off
setlocal
set "FULMINATE_SETUP_FILE=%~f0"
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -Command "$file = $env:FULMINATE_SETUP_FILE; $source = [IO.File]::ReadAllText($file); $marker = '# FULMINATE_SETUP_POWERSHELL'; $start = $source.LastIndexOf($marker); try { & ([scriptblock]::Create($source.Substring($start + $marker.Length))) $file } catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }"
if errorlevel 1 (
    pause
    exit /b 1
)
exit /b 0

# FULMINATE_SETUP_POWERSHELL
# Run the source checkout in local browser development mode.
param([string]$LauncherPath)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $LauncherPath
$ui = Join-Path $root 'ui'
$cache = Join-Path $root 'node_modules\.fulminate-setup'
$pythonVersion = '3.13.2'
$nodeVersion = '26.13.1'

function Invoke-Checked($Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Setup command failed with exit code $LASTEXITCODE. See the error above and rerun setup." }
}

function Install-VerifiedArchive($Url, $Hash, $Destination, $ArchiveDirectory, $ExecutableName) {
    $executable = Join-Path $Destination $ExecutableName
    if (Test-Path -LiteralPath $executable -PathType Leaf) { return $executable }
    $temporary = Join-Path $cache ([guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temporary | Out-Null
    try {
        $archive = Join-Path $temporary 'runtime.zip'
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $archive -TimeoutSec 180
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $Hash) {
            throw "Runtime download failed its SHA-256 check. Rerun setup. Source: $Url"
        }
        $expanded = Join-Path $temporary 'expanded'
        Expand-Archive -LiteralPath $archive -DestinationPath $expanded
        Move-Item -LiteralPath (Join-Path $expanded $ArchiveDirectory) -Destination $Destination
        return $executable
    } finally {
        $resolved = (Resolve-Path -LiteralPath $temporary).ProviderPath
        if ((Split-Path -Parent $resolved) -eq (Resolve-Path -LiteralPath $cache).ProviderPath) {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}

function Find-Python {
    $probe = "import platform,sys; print(sys.executable) if platform.machine().lower() == 'amd64' and sys.maxsize > 2**32 and platform.python_version() == sys.argv[1] else sys.exit(1)"
    foreach ($name in @('py.exe', 'python.exe')) {
        $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (!$command -or $command.Source -like '*\Microsoft\WindowsApps\*') { continue }
        $arguments = @('-I', '-c', $probe, $pythonVersion)
        if ($name -eq 'py.exe') { $arguments = @('-3.13') + $arguments }
        try { $result = & $command.Source @arguments 2>$null } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $result -and (Test-Path -LiteralPath $result -PathType Leaf)) { return $result }
    }
    . (Join-Path $root 'build\pre-alpha\stage-verification.ps1')
    return Install-VerifiedArchive "https://www.nuget.org/api/v2/package/python/$pythonVersion" `
        $script:PythonArchiveHashes[$pythonVersion] (Join-Path $cache "python-$pythonVersion") 'tools' 'python.exe'
}

function Find-Node {
    $command = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) {
        $npm = Join-Path (Split-Path -Parent $command.Source) 'node_modules\npm\bin\npm-cli.js'
        if ((Test-Path -LiteralPath $npm) -and (& $command.Source -p "process.arch + process.versions.node.split('.')[0]") -eq 'x6426') {
            return $command.Source
        }
    }
    $name = "node-v$nodeVersion-win-x64"
    # Node release checksums: https://nodejs.org/dist/v26.13.1/SHASUMS256.txt
    return Install-VerifiedArchive "https://nodejs.org/dist/v$nodeVersion/$name.zip" `
        'e2edda75bfb089654705cf65a13b58933bfd5f57148e8ebda916f58a2474f1f7' (Join-Path $cache $name) $name 'node.exe'
}

function Get-Listener([int]$Port) {
    Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
}

function Test-ProcessTree([int]$ProcessId, [int]$RootId) {
    while ($ProcessId -gt 0) {
        if ($ProcessId -eq $RootId) { return $true }
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId"
        if (!$process -or $process.ParentProcessId -eq $ProcessId) { break }
        $ProcessId = $process.ParentProcessId
    }
    return $false
}

function Wait-ForService($Process, [int]$Port, $Path, $Label) {
    $deadline = [datetime]::UtcNow.AddSeconds(60)
    $url = "http://127.0.0.1:${Port}$Path"
    do {
        $Process.Refresh()
        if ($Process.HasExited) { throw "$Label exited with code $($Process.ExitCode). See the startup error above." }
        foreach ($listener in @(Get-Listener $Port)) {
            if ($listener.LocalAddress -ne '127.0.0.1' -or !(Test-ProcessTree $listener.OwningProcess $Process.Id)) {
                throw "$Label could not claim local port $Port. Close the other service and rerun setup."
            }
            try {
                $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
                if ($response.StatusCode -eq 200) { return [Diagnostics.Process]::GetProcessById($listener.OwningProcess) }
            } catch { }
        }
        Start-Sleep -Milliseconds 400
    } while ([datetime]::UtcNow -lt $deadline)
    throw "$Label did not become ready. See the startup output and rerun setup."
}

if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'Run setup in 64-bit PowerShell on Windows x64.' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if ((New-Object Security.Principal.WindowsPrincipal($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run Fulminate setup from a regular PowerShell window.'
}

$guard = $sidecar = $sidecarListener = $vite = $viteListener = $null
$oldPath = $env:Path
$localSettings = @{
    FULMINATE_APP_ROOT = $null
    FULMINATE_RUNTIME_MODE = 'development'
    FULMINATE_REMOTE_BROWSER_DEV = $null
    FULMINATE_SIDECAR_TOKEN = $null
    FULMINATE_CALLER_TOKENS = $null
    VITE_SIDECAR_URL = 'http://127.0.0.1:8765'
    VITE_SIDECAR_TOKEN = $null
}
$previousSettings = @{}
Push-Location $root
try {
    New-Item -ItemType Directory -Path $cache -Force | Out-Null
    try {
        $guard = [IO.File]::Open((Join-Path $cache 'setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch { throw 'Could not lock setup. Close any other Fulminate setup for this clone and retry.' }

    $vc = Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    if ($vc.Installed -ne 1) {
        throw 'Install the Microsoft Visual C++ Redistributable x64 from https://aka.ms/vc14/vc_redist.x64.exe, then run StartFulminate.bat again.'
    }
    if (Get-Listener 8765) { throw 'Port 8765 is busy. Close the service using it and rerun setup.' }
    # 5174 is reserved for remote development; the sidecar allows the other local ports below.
    $vitePort = @(5173, 5175, 5176, 5177, 5178) | Where-Object { !(Get-Listener $_) } | Select-Object -First 1
    if (!$vitePort) { throw 'No local UI port is available (5173, 5175-5178). Close another service and rerun setup.' }

    $basePython = Find-Python
    $node = Find-Node
    $nodeDirectory = Split-Path -Parent $node
    $npm = Join-Path $nodeDirectory 'node_modules\npm\bin\npm-cli.js'
    $env:Path = "$nodeDirectory;$oldPath"

    $bootstrap = Join-Path $root 'requirements\constraints\bootstrap.txt'
    $requirements = Join-Path $root 'requirements.txt'
    $privateInstaller = Join-Path $root 'scripts\install-private-lock.py'
    $privateLock = Join-Path $root 'requirements-private.lock'
    $pythonInputs = @($requirements, $bootstrap, $basePython)
    if (Test-Path -LiteralPath $privateLock) { $pythonInputs += @($privateLock, $privateInstaller) }
    $pythonKey = ($pythonInputs | ForEach-Object { (Get-FileHash -LiteralPath $_).Hash }) -join ' '
    $venv = Join-Path $cache 'venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    $pythonMarker = Join-Path $venv 'setup-complete'
    if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $pythonMarker) -or
        (Get-Content -LiteralPath $pythonMarker -Raw).Trim() -ne "$basePython $pythonKey") {
        Invoke-Checked $basePython @('-I', '-m', 'venv', '--clear', $venv)
        Invoke-Checked $python @('-I', '-m', 'pip', 'install', '--require-hashes', '--only-binary=:all:', '-r', $bootstrap)
        if (Test-Path -LiteralPath $privateLock) {
            Invoke-Checked $python @('-I', $privateInstaller)
        } else {
            Invoke-Checked $python @('-I', '-m', 'pip', 'install', '--require-hashes', '--only-binary=:all:', '-r', $requirements)
            Invoke-Checked $python @('-I', '-m', 'pip', 'check')
        }
        Set-Content -LiteralPath $pythonMarker -Value "$basePython $pythonKey"
    }

    $nodeKey = "$node $( & $node --version) " + ((@('package.json', 'package-lock.json') | ForEach-Object {
        (Get-FileHash -LiteralPath (Join-Path $ui $_)).Hash
    }) -join ' ')
    $npmMarker = Join-Path $ui 'node_modules\.fulminate-setup-complete'
    if (!(Test-Path -LiteralPath (Join-Path $ui 'node_modules\vite\bin\vite.js')) -or
        !(Test-Path -LiteralPath $npmMarker) -or (Get-Content -LiteralPath $npmMarker -Raw).Trim() -ne $nodeKey) {
        Remove-Item -LiteralPath $npmMarker -ErrorAction SilentlyContinue
        Push-Location $ui
        try { Invoke-Checked $node @($npm, 'ci', '--no-audit', '--no-fund') } finally { Pop-Location }
        Set-Content -LiteralPath $npmMarker -Value $nodeKey
    }

    foreach ($name in $localSettings.Keys) {
        $previousSettings[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $localSettings[$name], 'Process')
    }
    $sidecar = Start-Process -FilePath $python -ArgumentList '-E -s -m Application.sidecar.runner --host 127.0.0.1 --port 8765' `
        -WorkingDirectory $root -NoNewWindow -PassThru
    $sidecarListener = Wait-ForService $sidecar 8765 '/health' 'Python sidecar'
    $vite = Start-Process -FilePath $node -ArgumentList ('"{0}" run dev -- --host 127.0.0.1 --port {1} --strictPort' -f $npm, $vitePort) `
        -WorkingDirectory $ui -NoNewWindow -PassThru
    $viteListener = Wait-ForService $vite $vitePort '/' 'Vite'
    Write-Host "Fulminate is ready at http://127.0.0.1:${vitePort}. Press Ctrl+C to stop."
    do { Start-Sleep -Milliseconds 500 } while (!$sidecar.HasExited -and !$vite.HasExited -and !$viteListener.HasExited)
    throw 'A Fulminate service stopped. See the output above and rerun setup.'
} finally {
    foreach ($process in @($vite, $viteListener, $sidecar, $sidecarListener)) {
        if ($process -and !$process.HasExited) {
            try { & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F 2>$null | Out-Null } catch { }
        }
    }
    foreach ($name in $previousSettings.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousSettings[$name], 'Process')
    }
    if ($guard) { $guard.Dispose() }
    $env:Path = $oldPath
    Pop-Location
}
