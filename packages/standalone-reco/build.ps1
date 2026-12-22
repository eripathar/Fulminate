param([Parameter(Mandatory)][string]$OutputRoot)

$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$output = [IO.Path]::GetFullPath($OutputRoot)
if ($output -eq $repo -or $output.StartsWith($repo + '\', [StringComparison]::OrdinalIgnoreCase) -or (Test-Path -LiteralPath $output)) {
    throw 'Choose a new output directory outside the source checkout.'
}
$ui = Join-Path $repo 'ui'
$constraints = Join-Path $repo 'requirements/constraints'
$profiles = Get-Content -Raw -LiteralPath (Join-Path $constraints 'profiles.json') | ConvertFrom-Json
$version = (Get-Content -Raw -LiteralPath (Join-Path $ui 'package.json') | ConvertFrom-Json).version
$name = "fulminate-reco-setup-win-x64-v$version"
$work = Join-Path ([IO.Path]::GetTempPath()) ('fulminate-reco-build-' + [guid]::NewGuid().ToString('N'))
$stage = Join-Path $work $name
$setup = Join-Path $repo 'windows/first-time-setup'
$desktop = Join-Path $PSScriptRoot 'desktop'
$preAlpha = Join-Path $repo 'build/pre-alpha'
$previousTarget = $env:CARGO_TARGET_DIR
$target = if ($previousTarget) { [IO.Path]::GetFullPath($previousTarget) } else { Join-Path $desktop 'target' }
$env:CARGO_TARGET_DIR = $target

try {
    . (Join-Path $preAlpha 'stage-verification.ps1')
    . (Join-Path $preAlpha 'microsoft-runtime-evidence.ps1')
    $crtSource = Resolve-VcRedistSource (Find-LatestVcRedistSource)
    $crt = @(Get-VerifiedVcRuntimeSources $crtSource)
    $crtHashes = [ordered]@{}
    $trust = [regex]::Match([IO.File]::ReadAllText((Join-Path $preAlpha 'stage-verification.ps1')),
        "(?ms)function Verify-StagedPythonTrust \{.*?@'\r?\n(.*?)\r?\n'@")
    $pythonVersion = $profiles.python_version
    if (-not $trust.Success -or -not $script:PythonArchiveHashes[$pythonVersion]) { throw 'Could not resolve the shared Python trust inputs.' }

    Push-Location $ui
    try {
        $vite = Join-Path $ui 'node_modules/.bin/vite.cmd'
        if (-not (Test-Path -LiteralPath $vite)) {
            npm ci
            if ($LASTEXITCODE) { throw 'Could not install the locked frontend dependencies.' }
        }
        & (Join-Path $ui 'node_modules/.bin/tsc.cmd') -p tsconfig.app.json
        if ($LASTEXITCODE) { throw 'Frontend typecheck failed.' }
        & $vite build --config vite.reco.config.ts --mode reco
        if ($LASTEXITCODE) { throw 'Could not build the Reco interface.' }
        & $vite build --config vite.setup.config.ts
        if ($LASTEXITCODE) { throw 'Could not build the first-time setup interface.' }
    } finally { Pop-Location }

    foreach ($crate in @($desktop, $setup)) {
        cargo build --release --locked --manifest-path (Join-Path $crate 'Cargo.toml') --features custom-protocol --target x86_64-pc-windows-msvc
        if ($LASTEXITCODE) { throw 'Could not build a Windows x64 executable.' }
    }
    $release = Join-Path $target 'x86_64-pc-windows-msvc/release'
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    Copy-Item -LiteralPath (Join-Path $release 'fulminate-reco.exe') -Destination (Join-Path $stage 'Fulminate.exe')
    Copy-Item -LiteralPath (Join-Path $release 'first-time-setup.exe') -Destination (Join-Path $stage 'First_time_setup.exe')
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README-Reco.md') -Destination $stage
    foreach ($file in @('LICENSE', 'THIRD_PARTY_LICENSES.md', 'PRIVACY.md', 'DISCLAIMER.md')) {
        Copy-Item -LiteralPath (Join-Path $repo $file) -Destination $stage
    }
    foreach ($dll in $crt) {
        $dest = Join-Path $stage $dll.filename
        Copy-Item -LiteralPath (Join-Path $crtSource $dll.filename) -Destination $dest
        if ((Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -ine $dll.sha256) { throw 'Copied Microsoft runtime failed verification.' }
        $crtHashes[$dll.filename] = $dll.sha256
    }
    $runtime = Join-Path $stage 'runtime-setup'
    [IO.Directory]::CreateDirectory($runtime) | Out-Null
    foreach ($file in @('runtime-setup.ps1', 'check_runtime.py')) {
        Copy-Item -LiteralPath (Join-Path $repo "build/setup-lite-portable/runtime-setup/$file") -Destination $runtime
    }
    $lock = Join-Path $PSScriptRoot 'requirements.lock'
    Copy-Item -LiteralPath $lock, (Join-Path $constraints 'bootstrap.txt') -Destination $runtime
    & python -I -B (Join-Path $PSScriptRoot 'stage.py') $stage
    if ($LASTEXITCODE) { throw 'Could not verify Python notices or stage the canonical Python source.' }
    $manifest = [ordered]@{
        python = @{
            version = $pythonVersion; filename = "python-$pythonVersion.nupkg"
            url = "https://www.nuget.org/api/v2/package/python/$pythonVersion"
            sha256 = $script:PythonArchiveHashes[$pythonVersion]
        }
        package_count = @(Select-String -LiteralPath $lock -Pattern '^[\w.-]+==').Count
        bootstrap = $profiles.bootstrap
        crt = $crtHashes
        imports = @('defusedxml', 'loguru', 'openpyxl', 'pandas', 'psutil', 'pydantic', 'rapidfuzz', 'xlrd')
    }
    [IO.File]::WriteAllText((Join-Path $runtime 'manifest.json'), ($manifest | ConvertTo-Json -Depth 6))
    [IO.File]::WriteAllText((Join-Path $runtime 'check_python_trust.py'), $trust.Groups[1].Value)

    $archiveName = "fulminate-reco-setup-win-x64-v$(($version -replace '-alpha\.(\d+)$', 'a$1'))-prealpha"
    $zip = Join-Path $work "$archiveName.zip"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
    & python -I -B -c "from zipfile import ZipFile; import sys; result = ZipFile(sys.argv[1]).testzip(); sys.exit(result)" $zip
    if ($LASTEXITCODE) { throw 'ZIP integrity check failed.' }
    [IO.Directory]::CreateDirectory($output) | Out-Null
    Move-Item -LiteralPath $zip -Destination $output
    $artifact = Join-Path $output "$archiveName.zip"
    $hash = (Get-FileHash -LiteralPath $artifact -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$artifact.sha256", "$hash  $archiveName.zip`n")
    Get-Item -LiteralPath $artifact
} finally {
    $env:CARGO_TARGET_DIR = $previousTarget
    if (Test-Path -LiteralPath $work -PathType Container) {
        $resolved = (Resolve-Path -LiteralPath $work).ProviderPath
        if ($resolved -ieq $work) { Remove-Item -LiteralPath $resolved -Recurse -Force }
    }
}
