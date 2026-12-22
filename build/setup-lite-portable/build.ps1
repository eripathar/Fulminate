param([Parameter(Mandatory)][string]$Version, [Parameter(Mandatory)][string]$OutputRoot,
      [ValidateSet('Desktop', 'WebServer', 'Both')][string]$BuildVariant = 'Both')

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$actualVersion = (Get-Content -Raw -LiteralPath (Join-Path $sourceRoot 'ui/package.json') | ConvertFrom-Json).version
if ($Version -cne $actualVersion -or $Version -cnotmatch '^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$') {
    throw 'Setup Lite Portable packaging requires the explicitly selected existing application version.'
}
if (-not (Select-String -LiteralPath (Join-Path $sourceRoot 'build/pre-alpha/module-build.ps1') -Pattern '^function Resolve-PublicModules\b' -Quiet)) {
    throw 'Run this experimental packager from the reviewed public projection after sync.'
}
$output = [IO.Path]::GetFullPath($OutputRoot)
if ($output -eq $sourceRoot -or $output.StartsWith($sourceRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or
    (Test-Path -LiteralPath $output)) {
    throw 'Choose a new output directory outside the source checkout.'
}
$tempRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).ProviderPath.TrimEnd('\')
$BuildRoot = Join-Path $tempRoot ('fulminate-setup-lite-build-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($BuildRoot) | Out-Null
$previousModules = $env:FULMINATE_BUILD_MODULES
$previousCargo = $env:CARGO_TARGET_DIR
try {
    $RepoRoot = Join-Path $BuildRoot 'source'
    $sourceArchive = Join-Path $BuildRoot 'source.zip'
    & git -C $sourceRoot archive --format=zip "--output=$sourceArchive" HEAD
    if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the committed source snapshot.' }
    Expand-Archive -LiteralPath $sourceArchive -DestinationPath $RepoRoot
    $liteRoot = Join-Path $RepoRoot 'build/setup-lite-portable'
    if (-not (Test-Path -LiteralPath (Join-Path $liteRoot 'build.ps1') -PathType Leaf)) {
        throw 'The reviewed Setup Lite Portable files must be committed in the source snapshot.'
    }
    $UiRoot = Join-Path $RepoRoot 'ui'
    $snapshotVersion = (Get-Content -Raw -LiteralPath (Join-Path $UiRoot 'package.json') | ConvertFrom-Json).version
    if ($snapshotVersion -cne $Version) { throw 'The confirmed version must match the committed source snapshot.' }
    $WindowsRoot = Join-Path $RepoRoot 'windows'
    $setupRoot = Join-Path $WindowsRoot 'first-time-setup'
    $preAlpha = Join-Path $RepoRoot 'build/pre-alpha'
    foreach ($helper in @('build-tools', 'module-build', 'remote-ui-build', 'local-web-stage', 'shipping-policy', 'stage-verification', 'microsoft-runtime-evidence')) {
        . (Join-Path $preAlpha "$helper.ps1")
    }
    $CargoTargetDir = Join-Path $BuildRoot 'cargo-target'
    $ExeSource = Join-Path $CargoTargetDir 'release/fulminate.exe'
    $TauriConfigPath = Join-Path $WindowsRoot 'src-tauri/tauri.conf.json'
    $TauriCmd = Join-Path $UiRoot 'node_modules/.bin/tauri.cmd'
    $SkipNpmCi = $false
    $constraints = Join-Path $RepoRoot 'requirements/constraints'
    $profiles = Get-Content -Raw -LiteralPath (Join-Path $constraints 'profiles.json') | ConvertFrom-Json
    $PythonVersion = $profiles.python_version
    $selection = Resolve-PublicModules
    Assert-ShippingSourceFiles -WithCli
    & python -B -E (Join-Path $RepoRoot 'devscripts/check_build_version.py') --root $RepoRoot
    if ($LASTEXITCODE -ne 0) { throw 'Application versions disagree.' }
    & python -B -E (Join-Path $RepoRoot 'devscripts/release_preflight.py') --root $RepoRoot --lock $selection.RequirementsPath ('--modules=' + ($selection.SelectedIds -join ','))
    if ($LASTEXITCODE -ne 0) { throw 'Setup Lite Portable source preflight failed.' }
    $crtSource = Resolve-VcRedistSource (Find-LatestVcRedistSource)
    $crt = @(Get-VerifiedVcRuntimeSources $crtSource)
    $crtHashes = [ordered]@{}
    foreach ($dll in $crt) { $crtHashes[$dll.filename] = $dll.sha256 }

    $variants = if ($BuildVariant -eq 'Both') { @('Desktop', 'WebServer') } else { @($BuildVariant) }
    $resourceLock = Join-Path $BuildRoot 'resource-check.lock'
    $lockedWorkbookPackages = [regex]::Matches([IO.File]::ReadAllText($selection.RequirementsPath),
        '(?m)^(openpyxl|et-xmlfile)==[^\r\n]+(?:\r?\n[ \t]+--hash=sha256:[0-9a-f]{64}[^\r\n]*)+')
    if ($lockedWorkbookPackages.Count -ne 2) { throw 'The workbook verifier dependencies are missing from the public lock.' }
    [IO.File]::WriteAllLines($resourceLock, [string[]]@($lockedWorkbookPackages | ForEach-Object Value))
    $resourceEnvironment = Join-Path $BuildRoot 'resource-check'
    & python -m venv $resourceEnvironment
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the workbook verifier environment.' }
    $resourcePython = Join-Path $resourceEnvironment 'Scripts/python.exe'
    & $resourcePython -I -m pip install --require-hashes --only-binary=:all: --no-deps -r $resourceLock
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the locked workbook verifier dependencies.' }

    Install-LockedUiDependencies
    if ('Desktop' -in $variants) {
        Build-TauriExecutable
        Push-Location $UiRoot
        try {
            & (Join-Path $UiRoot 'node_modules/.bin/vite.cmd') build --config vite.setup.config.ts
            if ($LASTEXITCODE) { throw 'Could not build the first-time setup interface.' }
        } finally {
            Pop-Location
        }
        $env:CARGO_TARGET_DIR = $CargoTargetDir
        cargo build --release --locked --manifest-path (Join-Path $setupRoot 'Cargo.toml') --features custom-protocol
        if ($LASTEXITCODE -ne 0) { throw 'Could not build First_time_setup.exe.' }
        $checkSetupLicences = @'
import json
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
from devscripts.release_preflight import missing_coverage, parse_notice

metadata = json.loads(subprocess.check_output([
    "cargo", "metadata", "--format-version", "1", "--locked",
    "--filter-platform", "x86_64-pc-windows-msvc", "--manifest-path", sys.argv[2],
    "--features", "custom-protocol",
]))
resolved = {node["id"] for node in metadata["resolve"]["nodes"]}
packages = [(p["name"], p["version"]) for p in metadata["packages"]
            if p["source"] and p["id"] in resolved]
records = parse_notice((root / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8"))
blockers = missing_coverage(records, "cargo", packages)
if not packages or blockers:
    raise SystemExit("\n".join(blockers) or "Setup executable dependency list is empty")
print(f"Existing public notices cover all {len(packages)} resolved setup crate dependencies")
'@
        $checkSetupLicences | & python -B -E - $RepoRoot (Join-Path $setupRoot 'Cargo.toml')
        if ($LASTEXITCODE -ne 0) { throw 'Setup executable dependency licence check failed.' }
    }
    if ('WebServer' -in $variants) {
        Push-Location $UiRoot
        try { Invoke-External -Label 'Build local browser UI' -Command { npm run build:local } -FailureMessage 'Local browser UI build failed.' }
        finally { Pop-Location }
    }

    $pythonTrust = Get-Content -Raw -LiteralPath (Join-Path $preAlpha 'stage-verification.ps1')
    $trustSource = [regex]::Match($pythonTrust, "(?ms)function Verify-StagedPythonTrust \{.*?@'\r?\n(.*?)\r?\n'@")
    if (-not $trustSource.Success -or -not $script:PythonArchiveHashes[$PythonVersion]) { throw 'Could not resolve existing Python trust inputs.' }
    $runtimeManifest = [ordered]@{
        python = [ordered]@{
            version = $PythonVersion; filename = "python-$PythonVersion.nupkg"
            url = "https://www.nuget.org/api/v2/package/python/$PythonVersion"
            sha256 = $script:PythonArchiveHashes[$PythonVersion]
        }
        package_count = @(Select-String -LiteralPath $selection.RequirementsPath -Pattern '^[\w.-]+==').Count
        bootstrap = $profiles.bootstrap
        crt = $crtHashes
    }

    $pendingOutput = Join-Path $BuildRoot 'packages'
    Ensure-Dir $pendingOutput
    $hashArguments = @()
    foreach ($variant in $variants) {
        $name = "Fulminate-$variant-Setup-Lite-Portable-win-x64-v$Version"
        $StageRoot = Join-Path $BuildRoot $name
        Ensure-Dir $StageRoot
        Build-AndStageRemoteUi
        $applicationSource = Join-Path $RepoRoot 'Application'
        $applicationDestination = Join-Path $StageRoot 'Application'
        Copy-TreeWithExclusions $applicationSource $applicationDestination -ExcludedDirs @((Join-Path $applicationSource 'processing/Logs')) -ExcludedFiles @('notices.db', '*.md')
        Copy-TreeWithExclusions (Join-Path $RepoRoot 'Incometax') (Join-Path $StageRoot 'Incometax')
        $resourceReadme = 'processing/reco/gstr1_ewb_einv/reference_data/tamil_nadu/README.md'
        Copy-Item -LiteralPath (Join-Path $applicationSource $resourceReadme) -Destination (Join-Path $applicationDestination $resourceReadme)
        Stage-FulminateCli
        Apply-ModuleBuildSelection -Selection $selection
        foreach ($file in @('LICENSE', 'THIRD_PARTY_LICENSES.md', 'PRIVACY.md', 'DISCLAIMER.md', 'upcoming.json')) {
            Copy-Item -LiteralPath (Join-Path $RepoRoot $file) -Destination $StageRoot
        }
        Copy-Item -LiteralPath (Join-Path $liteRoot 'README-Setup-Lite-Portable.md') -Destination $StageRoot
        foreach ($dll in $crt) {
            $target = Join-Path $StageRoot $dll.filename
            Copy-Item -LiteralPath (Join-Path $crtSource $dll.filename) -Destination $target
            if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ine $dll.sha256) { throw 'Copied Microsoft runtime failed verification.' }
        }

        $runtimeSetup = Join-Path $StageRoot 'runtime-setup'
        Copy-Item -LiteralPath (Join-Path $liteRoot 'runtime-setup') -Destination $runtimeSetup -Recurse
        Copy-Item -LiteralPath $selection.RequirementsPath -Destination (Join-Path $runtimeSetup 'requirements.lock')
        Copy-Item -LiteralPath (Join-Path $constraints 'bootstrap.txt') -Destination $runtimeSetup
        [IO.File]::WriteAllText((Join-Path $runtimeSetup 'manifest.json'), ($runtimeManifest | ConvertTo-Json -Depth 8))
        [IO.File]::WriteAllText((Join-Path $runtimeSetup 'check_python_trust.py'), $trustSource.Groups[1].Value)

        if ($variant -eq 'Desktop') {
            $ExeDest = Join-Path $StageRoot 'Fulminate.exe'
            Copy-Item -LiteralPath $ExeSource -Destination $ExeDest
            Assert-ApprovalOverlayAssets
            Copy-Item -LiteralPath (Join-Path $CargoTargetDir 'release/first-time-setup.exe') -Destination (Join-Path $StageRoot 'First_time_setup.exe')
        } else {
            Copy-Item -LiteralPath (Join-Path $UiRoot 'dist-local') -Destination (Join-Path $StageRoot 'ui') -Recurse
            Copy-Item -LiteralPath (Join-Path $liteRoot 'StartFulminate.bat') -Destination $StageRoot
        }
        Complete-ShippingStage
        $archiveName = "fulminate-$($variant.ToLowerInvariant())-setup-lite-portable-win-x64-v$(($Version -replace '-alpha\.(\d+)$', 'a$1'))-prealpha"
        $zip = Join-Path $pendingOutput "$archiveName.zip"
        $resourceCheck = Join-Path $RepoRoot 'Application/resource_verification.py'
        & $resourcePython -I -B $resourceCheck --source $RepoRoot --stage $StageRoot
        if ($LASTEXITCODE -ne 0) { throw 'Staged application resources are incomplete.' }
        & python -I -B -c 'import shutil,sys; shutil.make_archive(sys.argv[1], sys.argv[4], sys.argv[2], sys.argv[3])' (Join-Path $pendingOutput $archiveName) $BuildRoot $name zip
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Setup Lite Portable archive.' }
        & $resourcePython -I -B $resourceCheck --source $RepoRoot --stage $StageRoot --zip $zip
        if ($LASTEXITCODE -ne 0) { throw 'Archived application resources are incomplete.' }
        $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
        [IO.File]::WriteAllText("$zip.sha256", ($hash + '  ' + $archiveName + '.zip' + [Environment]::NewLine))
        $hashArguments += @("--$($variant.ToLowerInvariant())-sha256", $hash)
    }
    & python -B (Join-Path $liteRoot 'verify_artifacts.py') --artifacts $pendingOutput @hashArguments --destination (Join-Path $BuildRoot 'archive-check')
    if ($LASTEXITCODE -ne 0) { throw 'Setup Lite Portable archive validation failed.' }
    [IO.Directory]::CreateDirectory($output) | Out-Null
    Get-ChildItem -LiteralPath $pendingOutput -File | Copy-Item -Destination $output
    Get-Content -LiteralPath @(Get-ChildItem -LiteralPath $output -Filter '*.sha256' -File | ForEach-Object FullName)
} finally {
    $env:FULMINATE_BUILD_MODULES = $previousModules
    $env:CARGO_TARGET_DIR = $previousCargo
    try {
        $resolvedBuild = (Resolve-Path -LiteralPath $BuildRoot).ProviderPath
        if ((Split-Path -Parent $resolvedBuild) -ine $tempRoot -or
                (Split-Path -Leaf $resolvedBuild) -cnotmatch '^fulminate-setup-lite-build-[0-9a-f]{32}$') {
            throw 'Refusing to clean an unexpected Setup Lite Portable build directory.'
        }
        [IO.Directory]::Delete($resolvedBuild, $true)
    } catch {
        Write-Warning "Could not clean the temporary Setup Lite Portable build: $_"
    }
}
