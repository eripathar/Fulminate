function Ensure-VerifiedGetPip {
    $expectedSha256 = "fb24e693bab954209a063d90953621412ccad4a500905a726286e038f508ddf6"
    if (Test-Path -LiteralPath $GetPipPath -PathType Leaf) {
        $actual = (Get-FileHash -LiteralPath $GetPipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $expectedSha256) {
            throw "Cached get-pip.py failed its SHA-256 integrity check. Remove it from the build cache and retry."
        }
        return
    }

    $downloadPath = "$GetPipPath.download"
    Remove-Item -LiteralPath $downloadPath -Force -ErrorAction SilentlyContinue
    try {
        Invoke-WebRequest -Uri $GetPipUrl -OutFile $downloadPath
        $actual = (Get-FileHash -LiteralPath $downloadPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $expectedSha256) {
            throw "Downloaded get-pip.py failed its SHA-256 integrity check."
        }
        Move-Item -LiteralPath $downloadPath -Destination $GetPipPath
    } finally {
        Remove-Item -LiteralPath $downloadPath -Force -ErrorAction SilentlyContinue
    }
}

$script:StagedFileLockRetryAttempts = 5
$script:StagedFileLockRetryDelayMilliseconds = 1000

function Test-TransientStageLockError {
    param([Exception]$Exception)

    return $Exception -is [IO.IOException] -or $Exception -is [UnauthorizedAccessException]
}

function Invoke-StagedFileOperationWithRetry {
    param(
        [string]$Label,
        [scriptblock]$Action
    )

    for ($attempt = 1; $attempt -le $script:StagedFileLockRetryAttempts; $attempt++) {
        try {
            & $Action
            return
        } catch {
            if (-not (Test-TransientStageLockError $_.Exception) -or $attempt -eq $script:StagedFileLockRetryAttempts) {
                throw "$Label could not complete because a file in the staged build is still locked. Original error: $($_.Exception.Message)"
            }
            Write-Host "    $Label is waiting for a staged file lock to clear (attempt $attempt of $script:StagedFileLockRetryAttempts)." -ForegroundColor Yellow
            Start-Sleep -Milliseconds $script:StagedFileLockRetryDelayMilliseconds
        }
    }
}
