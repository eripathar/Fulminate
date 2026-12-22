# Python 3.13.2 from NuGet, cross-checked against its published SHA-512 metadata:
# https://api.nuget.org/v3/registration5-semver1/python/3.13.2.json
$script:PythonArchiveHashes = @{
    '3.13.2' = 'a8f8f67d36c098787e845079c53f0e760d2841186d1a3f87c2ec6468527c1017'
}
$script:ExecutableStartupTimeoutSeconds = 75
$script:ExecutableStartupPollMilliseconds = 500
$script:ExecutableExitTimeoutMilliseconds = 10000

function Ensure-VerifiedPythonPackage {
    $expected = $script:PythonArchiveHashes[$PythonVersion]
    if (-not $expected) { throw "No verified Python archive hash is pinned for version $PythonVersion." }
    if (Test-Path -LiteralPath $PythonPackagePath -PathType Leaf) {
        if ((Get-FileHash -LiteralPath $PythonPackagePath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
            throw "Cached Python archive failed its SHA-256 integrity check. Remove $PythonPackagePath and retry."
        }
        return
    }
    $temporary = "$PythonPackagePath.download"
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $PythonPackageUrl -OutFile $temporary
        if ((Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
            throw 'Downloaded Python archive failed its SHA-256 integrity check.'
        }
        Move-Item -LiteralPath $temporary -Destination $PythonPackagePath -Force
    } finally {
        Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue
    }
}

function Verify-StagedExecutable {
    if (-not (Test-Path -LiteralPath $ExeDest -PathType Leaf)) {
        throw 'Staged Fulminate executable is missing.'
    }
    $running = @(Get-CimInstance Win32_Process -Filter "Name = 'Fulminate.exe'" | Where-Object {
        $_.ExecutablePath -and [IO.Path]::GetFullPath($_.ExecutablePath) -eq [IO.Path]::GetFullPath($ExeDest)
    })
    if ($running.Count -gt 0) { throw 'Close the staged Fulminate app before executable verification.' }
    # Fresh installs have no persistent log before storage selection.
    $ownerPath = Join-Path $StageRoot '.fulminate-owner.json'
    $startupLog = Join-Path $StageRoot 'startup.log'
    if (Test-Path -LiteralPath $startupLog) { Remove-Item -LiteralPath $startupLog -Force }
    $process = $null
    $verified = $false
    $verifiedSidecarId = $null
    try {
        $process = Start-Process -FilePath $ExeDest -WorkingDirectory $StageRoot -PassThru -WindowStyle Hidden
        $deadline = (Get-Date).AddSeconds($script:ExecutableStartupTimeoutSeconds)
        while ((Get-Date) -lt $deadline) {
            if ($process.HasExited) { throw 'Staged Fulminate executable exited before startup completed.' }
            $frontendReady = $false
            $owner = $null
            try {
                $event = [Threading.EventWaitHandle]::OpenExisting("Local\Fulminate.StartupReady.$($process.Id)")
                try { $frontendReady = $event.WaitOne(0) } finally { $event.Dispose() }
            } catch [Threading.WaitHandleCannotBeOpenedException] { }
            # Keep verification of older staged binaries without making fresh
            # bootstrap depend on a persistent log outside selected storage.
            $startup = if (Test-Path -LiteralPath $startupLog) { Get-Content -LiteralPath $startupLog -Raw } else { '' }
            if ($startup -match 'sidecar launch failed:|main window creation failed:|frontend signalled startup failed') {
                throw "Staged Fulminate startup failed. See $startupLog"
            }
            $legacyReady = ($startup -match '(?m)^sidecar health check passed\r?$' -and
                $startup -match '(?m)^native runtime injected window=main ready=true\r?$' -and
                $startup -match '(?m)^frontend signalled startup ready\r?$')
            if ($frontendReady -or $legacyReady) {
                if ($frontendReady) {
                if (-not (Test-Path -LiteralPath $ownerPath)) { Start-Sleep -Milliseconds $script:ExecutableStartupPollMilliseconds; continue }
                $owner = Get-Content -LiteralPath $ownerPath -Raw | ConvertFrom-Json
                $ready = $null
                try {
                    $ready = Invoke-RestMethod -Uri "$($owner.base_url)/internal/runtime/ready" -Headers @{ Authorization = "Bearer $($owner.token)" } -TimeoutSec 2
                } catch { }
                if (-not $ready -or -not $ready.ready -or $ready.pid -ne $owner.pid) { Start-Sleep -Milliseconds $script:ExecutableStartupPollMilliseconds; continue }
                }
                $pidPath = Join-Path $StageRoot "sidecar.$($process.Id).pid"
                $sidecarId = [int](Get-Content -LiteralPath $pidPath -Raw)
                $sidecar = Get-CimInstance Win32_Process -Filter "ProcessId = $sidecarId"
                if (-not $sidecar -or $sidecar.ParentProcessId -ne $process.Id -or
                    -not $sidecar.ExecutablePath -or
                    [IO.Path]::GetFullPath($sidecar.ExecutablePath) -ne [IO.Path]::GetFullPath($PythonExe)) {
                    throw 'Staged Fulminate did not start its own bundled Python sidecar.'
                }
                if ($null -ne $owner -and $sidecarId -ne $owner.pid) { throw 'Runtime ownership does not match the staged sidecar.' }
                $verifiedSidecarId = $sidecarId
                Write-Host '    Staged EXE, bundled sidecar, native runtime and frontend startup OK.'
                $verified = $true
                return
            }
            Start-Sleep -Milliseconds $script:ExecutableStartupPollMilliseconds
        }
        throw "Staged Fulminate startup did not complete within $script:ExecutableStartupTimeoutSeconds seconds. Check the visible startup error or configured storage Logs folder."
    } finally {
        $cleanupFailed = $false
        if ($process) {
            $sidecarIds = @()
            if ($null -ne $verifiedSidecarId) { $sidecarIds += $verifiedSidecarId }
            $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($process.Id)" | Where-Object {
                $_.ExecutablePath -and [IO.Path]::GetFullPath($_.ExecutablePath) -eq [IO.Path]::GetFullPath($PythonExe)
            })
            $sidecarIds += @($children | ForEach-Object { [int]$_.ProcessId })
            foreach ($sidecarId in @($sidecarIds | Select-Object -Unique)) {
                $childProcess = Get-Process -Id $sidecarId -ErrorAction SilentlyContinue
                if ($childProcess) {
                    & taskkill.exe /PID $sidecarId /T /F | Out-Null
                    if (-not $childProcess.WaitForExit($script:ExecutableExitTimeoutMilliseconds)) {
                        $cleanupFailed = $true
                    }
                }
            }
        }
        if ($process -and -not $process.HasExited) {
            # Stop only this launched app and its descendants, including browser prewarm.
            & taskkill.exe /PID $process.Id /T /F | Out-Null
            if (-not $process.WaitForExit($script:ExecutableExitTimeoutMilliseconds)) { $cleanupFailed = $true }
        }
        # These files belong to this smoke launch and must not enter the release ZIP.
        if ($process -and $verified -and -not $cleanupFailed) {
            foreach ($name in @('startup.log', "sidecar.$($process.Id).pid", "sidecar.$($process.Id).stdout.log", "sidecar.$($process.Id).stderr.log")) {
                $path = Join-Path $StageRoot $name
                if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
            }
        }
        if ($cleanupFailed) { throw 'Could not stop the executable verification process tree.' }
    }
}

function Find-FreeLocalPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    try {
        return $listener.LocalEndpoint.Port
    } finally {
        $listener.Stop()
    }
}

function Wait-HttpHealth {
    param(
        [string]$BaseUrl,
        [int]$TimeoutSeconds
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri "$BaseUrl/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) {
                return $true
            }
        } catch {
        }
        Start-Sleep -Milliseconds 350
    }

    return $false
}

function Verify-StagedSidecar {
    Assert-StagedRemoteUi
    $port = Find-FreeLocalPort
    $process = $null

    $env:PYTHONNOUSERSITE = "1"
    $env:PYTHONPATH = $BundledSitePackages
    $env:FULMINATE_APP_ROOT = $StageRoot

    try {
        $process = Start-Process -FilePath $PythonExe -ArgumentList @(
            "-m",
            "Application.sidecar.runner",
            "--host",
            "127.0.0.1",
            "--port",
            $port
        ) -WorkingDirectory $StageRoot -PassThru -WindowStyle Hidden

        if (-not (Wait-HttpHealth -BaseUrl "http://127.0.0.1:$port" -TimeoutSeconds 30)) {
            throw "Staged sidecar did not become healthy on port $port"
        }

        Write-Host "    Staged sidecar health OK on port $port"
    } finally {
        if ($process -and -not $process.HasExited) {
            Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
        }
        Remove-Item Env:PYTHONNOUSERSITE -ErrorAction SilentlyContinue
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
        Remove-Item Env:FULMINATE_APP_ROOT -ErrorAction SilentlyContinue
    }
}

function Verify-StagedPythonTrust {
    $check = @'
import hashlib, importlib.metadata, pathlib, re, ssl, sys, zipfile
import certifi, pip, pip._vendor.certifi, ensurepip
assert importlib.metadata.version('certifi') == '2026.10.23'
assert pip.__version__ == ensurepip.version() == '26.2.2'
blocked = '86a1ecba089c4a8d3bbe2734c612ba341d813e043cf9e8a862cd5c57a36bbe6b'
bundles = [(str(p), pathlib.Path(p).read_text()) for p in (certifi.where(), pip._vendor.certifi.where())]
for wheel in (pathlib.Path(sys.prefix) / 'Lib/ensurepip/_bundled').glob('*.whl'):
    with zipfile.ZipFile(wheel) as archive:
        bundles.extend((wheel.name + ':' + name, archive.read(name).decode())
                       for name in archive.namelist() if name.endswith('cacert.pem'))
assert len(bundles) == 3, 'Expected installed, vendored and bootstrap CA bundles'
for label, bundle in bundles:
    certificates = re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', bundle, re.S)
    assert certificates, 'Empty CA bundle: ' + label
    assert all(hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() != blocked for pem in certificates), label
print('Staged trust verified: certifi 2026.10.23, pip/ensurepip 26.2.2; affected emSign root absent from all three bundles')
'@
    & $PythonExe -I -c $check
    if ($LASTEXITCODE -ne 0) { throw 'Staged Python dependency or certificate verification failed.' }
}
