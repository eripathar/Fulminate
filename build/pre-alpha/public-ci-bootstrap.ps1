function Initialize-PublicCiVerification {
    # Only GitHub-hosted disposable runners may create the synthetic Windows credential.
    if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
        $env:FULMINATE_PUBLIC_CI_BOOTSTRAP -ne '1' -or [string]::IsNullOrWhiteSpace($env:RUNNER_TEMP)) {
        throw 'Public CI setup requires an explicitly enabled GitHub-hosted disposable runner.'
    }
    foreach ($name in @('app_settings.txt', 'app_settings.json')) {
        $settingsPath = Join-Path $StageRoot $name
        if (Test-Path -LiteralPath $settingsPath) {
            $settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
            foreach ($key in @('storage_root', 'storage root')) {
                $property = $settings.PSObject.Properties[$key]
                if ($property -and -not [string]::IsNullOrWhiteSpace([string]$property.Value)) {
                    throw 'Staged settings refer to existing storage; refusing CI verification.'
                }
            }
        }
    }
    if (Get-Variable -Name PublicCiAccountCreated -Scope Script -ErrorAction SilentlyContinue) { return }
    $temporaryRoot = Join-Path $env:RUNNER_TEMP ('fulminate-verify-' + [guid]::NewGuid().ToString('N'))
    $appRoot = Join-Path $temporaryRoot 'app'
    $storageRoot = Join-Path $temporaryRoot 'storage'
    $process = $null
    $names = @('PYTHONNOUSERSITE', 'PYTHONPATH', 'FULMINATE_APP_ROOT', 'FULMINATE_SIDECAR_TOKEN', 'FULMINATE_CALLER_TOKENS')
    $original = @{}
    foreach ($name in $names) { $original[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
    $phase = 'initialization'
    $safeReason = 'unspecified'
    try {
        New-Item -ItemType Directory -Path $appRoot, $storageRoot -ErrorAction Stop | Out-Null
        Copy-Item -LiteralPath (Join-Path $StageRoot 'module-manifest.json') -Destination $appRoot
        $port = Find-FreeLocalPort
        $token = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
        $password = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
        $headers = @{ Authorization = "Bearer $token" }
        $env:PYTHONNOUSERSITE = '1'
        $env:PYTHONPATH = "$StageRoot;$BundledSitePackages"
        $env:FULMINATE_APP_ROOT = $appRoot
        $env:FULMINATE_SIDECAR_TOKEN = $token
        $env:FULMINATE_CALLER_TOKENS = (@{ browser_dev = $token } | ConvertTo-Json -Compress)
        $process = Start-Process -FilePath $PythonExe -ArgumentList @('-m', 'Application.sidecar.runner', '--host', '127.0.0.1', '--port', $port) -WorkingDirectory $StageRoot -PassThru -WindowStyle Hidden
        $base = "http://127.0.0.1:$port"
        if (-not (Wait-HttpHealth -BaseUrl $base -TimeoutSeconds 30)) { throw 'Synthetic setup sidecar failed to start.' }
        $phase = 'fresh account inspection'
        $state = Invoke-RestMethod -Uri "$base/api/app-auth/setup/status" -Headers $headers -TimeoutSec 5
        # Fresh proves both the normal account database and fixed Windows key are absent.
        if ($state.state -ne 'fresh') { throw 'Disposable runner account is not fresh; refusing synthetic setup.' }
        $phase = 'account setup'
        $body = @{ password = $password; confirmation = $password } | ConvertTo-Json -Compress
        $null = Invoke-RestMethod -Method Post -Uri "$base/api/app-auth/setup" -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 60
        $ready = $false
        for ($attempt = 0; $attempt -lt 60; $attempt++) {
            $state = Invoke-RestMethod -Uri "$base/api/app-auth/setup/status" -Headers $headers -TimeoutSec 5
            if ($state.state -eq 'ready') { $ready = $true; break }
            if ($state.state -ne 'starting') { throw 'Synthetic account setup failed.' }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) { throw 'Synthetic account setup timed out.' }
        $phase = 'sign-in'
        $username = (& $PythonExe -c 'from Application.security.authentication.service import DEFAULT_ADMIN_USERNAME; print(DEFAULT_ADMIN_USERNAME)').Trim()
        if ($LASTEXITCODE -ne 0 -or -not $username) { throw 'Could not determine the setup account.' }
        $body = @{ username = $username; password = $password } | ConvertTo-Json -Compress
        $login = Invoke-RestMethod -Method Post -Uri "$base/api/app-auth/login" -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 15
        $headers['X-Fulminate-User-Session'] = $login.session_token
        $phase = 'storage selection'
        $body = @{ path = $storageRoot; acknowledge_onedrive = $false } | ConvertTo-Json -Compress
        $null = Invoke-RestMethod -Method Post -Uri "$base/api/storage/select" -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 60
        $phase = 'storage initialization'
        $ready = $false
        for ($attempt = 0; $attempt -lt 90; $attempt++) {
            $state = Invoke-RestMethod -Uri "$base/api/storage/status" -Headers $headers -TimeoutSec 5
            if ($state.state -eq 'ready') { $ready = $true; break }
            if ($state.state -in @('unavailable', 'recovery_required')) {
                if ([string]$state.code -match '^STORAGE_[A-Z_]+$') { $safeReason = [string]$state.code }
                throw 'Synthetic storage initialization failed.'
            }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) { throw 'Synthetic storage initialization timed out.' }
    } catch {
        # Avoid logging request bodies, authentication headers or secrets.
        $httpStatus = 0
        $responseProperty = $_.Exception.PSObject.Properties['Response']
        if ($responseProperty -and $responseProperty.Value -and $responseProperty.Value.StatusCode) {
            $httpStatus = [int]$responseProperty.Value.StatusCode
        }
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) {
            try {
                $details = $_.ErrorDetails.Message | ConvertFrom-Json
                if ([string]$details.detail.code -match '^STORAGE_[A-Z_]+$') { $safeReason = [string]$details.detail.code }
            } catch { }
        }
        if ($phase -eq 'storage selection') {
            $identityCreated = Test-Path -LiteralPath (Join-Path $storageRoot '.fulminate-storage.json')
            $dataCreated = Test-Path -LiteralPath (Join-Path $storageRoot 'app_data')
            $lockCreated = Test-Path -LiteralPath (Join-Path $storageRoot '.fulminate-workspace.lock')
            $settingsCreated = Test-Path -LiteralPath (Join-Path $appRoot 'app_settings.txt')
            Write-Host "    Storage selection progress: lock=$lockCreated; identity=$identityCreated; data=$dataCreated; settings=$settingsCreated"
        }
        $exceptionType = $_.Exception.GetType().Name
        throw "Public CI synthetic setup failed during $phase ($exceptionType; HTTP $httpStatus; $safeReason)."
    } finally {
        try {
            if ($process) {
                if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
                if (-not $process.WaitForExit(15000)) { throw 'Synthetic setup sidecar did not stop.' }
            }
        } finally {
            foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $original[$name], 'Process') }
        }
    }
    $script:PublicCiAccountCreated = $true
    Write-Host '    Synthetic first-run account and storage startup OK'
}

function Test-PublicArchiveStartup {
    param([string]$Archive, [string]$Variant)
    if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
        -not $script:PublicCiAccountCreated) { throw 'Archive startup verification requires the disposable CI account.' }
    $extract = Join-Path $env:RUNNER_TEMP ('fulminate-smoke-' + [guid]::NewGuid().ToString('N'))
    Expand-Archive -LiteralPath $Archive -DestinationPath $extract
    $StageRoot = Join-Path $extract ("Fulminate-$Variant-win-x64-v$Version")
    $PythonExe = [IO.Path]::GetFullPath((Join-Path $StageRoot 'python\python.exe'))
    if ($Variant -eq 'Desktop') {
        $ExeDest = Join-Path $StageRoot 'Fulminate.exe'
        Verify-StagedExecutable
        return
    }
    $launcher = Start-Process -FilePath $env:ComSpec -ArgumentList '/d /c StartFulminate.bat' -WorkingDirectory $StageRoot -PassThru -WindowStyle Hidden
    $deadline = [DateTime]::UtcNow.AddSeconds($script:ExecutableStartupTimeoutSeconds)
    try {
        while ([DateTime]::UtcNow -lt $deadline -and -not $launcher.HasExited) {
            $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($launcher.Id)" |
                Where-Object { $_.ExecutablePath -ieq $PythonExe })
            foreach ($child in $children) {
                $listeners = @(Get-NetTCPConnection -State Listen -OwningProcess $child.ProcessId -ErrorAction SilentlyContinue |
                    Where-Object LocalAddress -eq '127.0.0.1')
                foreach ($listener in $listeners) {
                    $url = "http://127.0.0.1:$($listener.LocalPort)"
                    try {
                        $health = Invoke-WebRequest -Uri "$url/health" -UseBasicParsing -TimeoutSec 2
                        $page = Invoke-WebRequest -Uri "$url/" -UseBasicParsing -TimeoutSec 2
                        if ($health.StatusCode -eq 200 -and $page.Headers['Content-Type'] -match 'text/html') { return }
                    } catch { continue }
                }
            }
            Start-Sleep -Milliseconds 500
        }
        throw 'Extracted WebServer launcher did not serve the UI from bundled Python.'
    } finally {
        $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($launcher.Id)" |
            Where-Object { $_.ExecutablePath -ieq $PythonExe })
        foreach ($child in $children) {
            $process = Get-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
            if ($process -and $process.Path -ieq $PythonExe) {
                $process.Kill()
                if (-not $process.WaitForExit(15000)) { throw 'Bundled WebServer process did not exit.' }
            }
        }
        if (-not $launcher.HasExited) { $launcher.Kill() }
        $launcher.Dispose()
    }
}
