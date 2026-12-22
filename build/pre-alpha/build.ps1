# Builds the Windows Desktop and WebServer ZIPs. See README.md for prerequisites.
param([ValidateSet('Desktop', 'WebServer', 'Both')][string]$BuildVariant = 'Both',
      [switch]$PreflightOnly, [string]$OutputRoot = (Join-Path $PSScriptRoot 'out'))

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$RepoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$UiRoot = Join-Path $RepoRoot 'ui'
$WindowsRoot = Join-Path $RepoRoot 'windows'
. (Join-Path $PSScriptRoot 'build-tools.ps1')
. (Join-Path $PSScriptRoot 'build-support.ps1')
. (Join-Path $PSScriptRoot 'stage-verification.ps1')
. (Join-Path $PSScriptRoot 'module-build.ps1')
. (Join-Path $PSScriptRoot 'local-web-build.ps1')
. (Join-Path $PSScriptRoot 'workspace-preflight.ps1')
. (Join-Path $PSScriptRoot 'public-build-workspace.ps1')
. (Join-Path $PSScriptRoot 'license-validation.ps1')
. (Join-Path $PSScriptRoot 'package-variant.ps1')

$checkoutLock = Enter-BuildCheckoutLock $RepoRoot
$originalModules = $env:FULMINATE_BUILD_MODULES
try {
    Assert-BuildWorkspaceAvailable -Stages @()
    $Version = (Get-Content (Join-Path $UiRoot 'package.json') -Raw | ConvertFrom-Json).version
    if ($Version -cnotmatch '^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$') { throw 'Invalid release version.' }
    $output = [IO.Path]::GetFullPath($OutputRoot)
    foreach ($tree in @('Application', 'Incometax', 'ui', 'windows')) {
        $source = Join-Path $RepoRoot $tree
        if ($output -eq $source -or $output.StartsWith($source + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Choose an output directory outside the application and toolchain source trees.'
        }
    }
    $BuildRoot = New-PublicBuildRun $output
    if ($env:GITHUB_ACTIONS -eq 'true' -and $env:GITHUB_OUTPUT) {
        Add-Content -LiteralPath $env:GITHUB_OUTPUT -Value "run_root=$BuildRoot" -Encoding UTF8
    }
    $WorkRoot = Join-Path $BuildRoot 'work'
    $CacheRoot = Join-Path $WorkRoot 'cache'
    Ensure-Dir $CacheRoot
    $PythonVersion = (Get-Content (Join-Path $RepoRoot 'requirements/constraints/profiles.json') -Raw | ConvertFrom-Json).python_version
    $PythonPackageName = "python-$PythonVersion.nupkg"
    $PythonPackagePath = Join-Path $CacheRoot $PythonPackageName
    $PythonPackageUrl = "https://www.nuget.org/api/v2/package/python/$PythonVersion"
    $GetPipPath = Join-Path $CacheRoot 'get-pip.py'
    $GetPipUrl = 'https://raw.githubusercontent.com/pypa/get-pip/af54dfe793b24685f8dc4ebba0630d9f2d77653c/public/get-pip.py'
    $CargoTargetDir = Join-Path $WorkRoot 'cargo-target'
    $TauriConfigPath = Join-Path $WindowsRoot 'src-tauri/tauri.conf.json'
    $TauriCmd = Join-Path $UiRoot 'node_modules/.bin/tauri.cmd'
    $ExeSource = Join-Path $CargoTargetDir 'release/fulminate.exe'
    $ModuleSelection = Resolve-PublicModules
    $BuildRequirementsPath = $ModuleSelection.RequirementsPath
    Assert-ReleaseSourceInputs
    & python -B -E (Join-Path $RepoRoot 'devscripts/check_build_version.py') --root $RepoRoot
    if ($LASTEXITCODE -ne 0) { throw 'Release versions disagree.' }

    $auditHashes = @{}
    if ($env:GITHUB_ACTIONS -ne 'true') {
        $inputs = @($BuildRequirementsPath, (Join-Path $RepoRoot 'requirements/constraints/bootstrap.txt'),
            (Join-Path $RepoRoot 'requirements/constraints/profiles.json'), (Join-Path $UiRoot 'package.json'),
            (Join-Path $UiRoot 'package-lock.json'), (Join-Path $WindowsRoot 'src-tauri/Cargo.lock'))
        foreach ($inputPath in $inputs) { $auditHashes[$inputPath] = (Get-FileHash $inputPath).Hash }
        $auditPython = $env:FULMINATE_AUDIT_PYTHON
        if (-not $auditPython) { $auditPython = 'python' }
        & $auditPython -B -E (Join-Path $RepoRoot 'devscripts/release_audit.py') --python-lock $BuildRequirementsPath
        if ($LASTEXITCODE -ne 0) { throw 'Dependency audit blocked release preparation.' }
    }
    function Assert-AuditedReleaseInputs {
        foreach ($path in $auditHashes.Keys) {
            if ((Get-FileHash $path).Hash -ne $auditHashes[$path]) { throw "Audited input changed: $path" }
        }
    }
    Assert-AuditedReleaseInputs
    $VcRedistSource = Find-LatestVcRedistSource
    $modules = '--modules=' + ($ModuleSelection.SelectedIds -join ',')
    & python -B -E (Join-Path $RepoRoot 'devscripts/release_preflight.py') --root $RepoRoot --lock $BuildRequirementsPath $modules
    if ($LASTEXITCODE -ne 0) { throw 'Release preflight failed.' }
    if ($PreflightOnly) {
        Ensure-VerifiedPythonPackage
        $null = Get-VerifiedBootstrapWheel
        $null = @(Get-VerifiedVcRuntimeSources (Resolve-VcRedistSource $VcRedistSource))
        Write-Host 'Release preflight passed.'
        return
    }
    $SkipNpmCi = $false
    $SevenZipExe = Resolve-SevenZip
    Invoke-Step 'Install UI dependencies' { Install-LockedUiDependencies }
    if ($BuildVariant -ne 'WebServer') {
        Invoke-Step 'Build Windows executable' { Build-TauriExecutable }
    }
    $ZipRoot = Join-Path $BuildRoot 'pending'
    Ensure-Dir $ZipRoot
    $variants = if ($BuildVariant -eq 'Both') { @('Desktop', 'WebServer') } else { @($BuildVariant) }
    foreach ($variant in $variants) { New-PublicPackage -CurrentVariant $variant }
    [IO.Directory]::Move($ZipRoot, (Join-Path $BuildRoot 'packages'))
    Write-Host "Verified packages: $BuildRoot\packages"
} finally {
    $env:FULMINATE_BUILD_MODULES = $originalModules
    $checkoutLock.Dispose()
}
