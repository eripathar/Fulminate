function Resolve-SevenZip {
    $command = Get-Command '7z.exe' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $command) { return $command.Source }
    foreach ($base in @(${env:ProgramFiles}, ${env:ProgramFiles(x86)})) {
        if (-not [string]::IsNullOrWhiteSpace($base)) {
            $candidate = Join-Path $base '7-Zip\7z.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
        }
    }
    throw 'Ultra ZIP compression requires 7-Zip. Install it or choose another compression option.'
}

function New-UltraZip {
    param([string]$SevenZipExe, [string]$Stage, [string]$Destination)
    $stagePath = [IO.Path]::GetFullPath($Stage).TrimEnd('\', '/')
    $zipPath = [IO.Path]::GetFullPath($Destination)
    Push-Location -LiteralPath ([IO.Path]::GetDirectoryName($stagePath))
    try {
        & $SevenZipExe a -tzip -mm=Deflate -mx=9 -- $zipPath ([IO.Path]::GetFileName($stagePath))
        if ($LASTEXITCODE -ne 0) { throw "7-Zip failed to create the archive (exit code $LASTEXITCODE)." }
    } finally { Pop-Location }
}

function Test-PackageLayout {
    Invoke-Step 'Verify staged application resources' {
        Invoke-External -Label 'staged resource verification' -Command {
            & $PythonExe -I -B (Join-Path $RepoRoot 'Application/resource_verification.py') --source $RepoRoot --stage $StageRoot
        } -FailureMessage 'Staged resource verification failed.'
    }
    Invoke-Step 'Verify two-build shipping layout' { Assert-TwoBuildLayout }
}

function Write-PackageArchive {
    param([scriptblock]$Compress)
    Invoke-Step 'Create pre-alpha zip' {
        if ($Compress) {
            & $Compress
        } else {
            Compress-Archive -LiteralPath $StageRoot -DestinationPath $ZipPath -CompressionLevel $SelectedZipCompression
        }
    }
    Invoke-Step 'Verify ZIP application resources' {
        Invoke-External -Label 'ZIP resource verification' -Command {
            & $PythonExe -I -B (Join-Path $RepoRoot 'Application/resource_verification.py') --source $RepoRoot --stage $StageRoot --zip $ZipPath
        } -FailureMessage 'ZIP resource verification failed.'
    }
    Invoke-Step 'Verify pre-alpha zip licensing' {
        Test-ReleaseZipLicensing -Zip $ZipPath -Stage $StageRoot -Report $LicenseReport
    }
}

function Write-PackageChecksum {
    $checksum = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$ZipPath.sha256", "$checksum  $([IO.Path]::GetFileName($ZipPath))`n", [Text.UTF8Encoding]::new($false))
}

function New-PublicPackage {
    param([ValidateSet('Desktop', 'WebServer')][string]$CurrentVariant)
    $BuildName = "Fulminate-$CurrentVariant-win-x64-v$Version"
    $StageRoot = Join-Path $WorkRoot $BuildName
    $PythonRoot = Join-Path $StageRoot 'python'
    $PythonExe = Join-Path $PythonRoot 'python.exe'
    $BundledSitePackages = Join-Path $PythonRoot 'Lib/site-packages'
    $ExeDest = Join-Path $StageRoot 'Fulminate.exe'
    $reportRoot = Join-Path $BuildRoot "reports/$CurrentVariant"
    $ManifestPath = Join-Path $reportRoot 'manifest.txt'
    $LicenseReport = Join-Path $reportRoot 'third-party-license-validation.json'
    $ZipPath = Join-Path $ZipRoot "fulminate-$($CurrentVariant.ToLowerInvariant())-full-win-x64-v$(($Version -replace '-alpha\.(\d+)$', 'a$1'))-prealpha.zip"
    Ensure-Dir $reportRoot
    Assert-BuildWorkspaceAvailable -Stages @($StageRoot)
    Ensure-Dir $PythonRoot
    Invoke-Step 'Prepare bundled Python' { Initialize-BundledPython }
    Copy-ShippingFiles
    Stage-FulminateCli
    if ($CurrentVariant -eq 'Desktop') { Assert-ApprovalOverlayAssets }
    Apply-ModuleBuildSelection -Selection $ModuleSelection
    Copy-VcRuntimeDlls -Source $VcRedistSource -SourceSelection automatic -Stage $StageRoot -Report (Join-Path $reportRoot 'microsoft-runtime-provenance.json')
    if ($env:FULMINATE_PUBLIC_CI_BOOTSTRAP -eq '1') {
        . (Join-Path $PSScriptRoot 'public-ci-bootstrap.ps1')
        Initialize-PublicCiVerification
    }
    if ($CurrentVariant -eq 'Desktop') { Verify-StagedExecutable; Verify-StagedSidecar }
    else { Verify-StagedLocalWeb }
    Verify-StagedModuleSelection -Selection $ModuleSelection
    Invoke-External -Label 'Verify CLI' -Command { & (Join-Path $StageRoot 'fulminate.cmd') --help } -FailureMessage 'CLI verification failed.'
    Invoke-External -Label 'Verify instructions' -Command { & (Join-Path $StageRoot 'fulminate.cmd') instructions --json } -FailureMessage 'CLI instructions failed.'
    Verify-StagedPythonTrust
    Complete-ShippingStage
    Assert-AuditedReleaseInputs
    Test-PackageLayout
    $owned = @()
    if ($CurrentVariant -eq 'Desktop') { $owned += $ExeSource }
    Test-ReleaseLicensing -Stage $StageRoot -Lock $BuildRequirementsPath -Report $LicenseReport -OwnedBuildOutputs $owned -PythonArchive $PythonPackagePath -PipWheel (Get-VerifiedBootstrapWheel)
    Write-Manifest
    Write-PackageArchive -Compress { New-UltraZip -SevenZipExe $SevenZipExe -Stage $StageRoot -Destination $ZipPath }
    Write-PackageChecksum
    if ($env:FULMINATE_PUBLIC_CI_BOOTSTRAP -eq '1') {
        Test-PublicArchiveStartup -Archive $ZipPath -Variant $CurrentVariant
    }
}
