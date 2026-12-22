# Public notice: THIRD_PARTY_LICENSES.md.
# Explicit generation: python devscripts/generate_third_party_licenses.py --stage <stage>
# Share parsing/digest rules with generation, without adding a dependency.
function Test-ReleaseLicensing {
    param([string]$Stage, [string]$Lock, [string]$Report, [string[]]$OwnedBuildOutputs = @(),
        [string]$PythonArchive, [string]$PipWheel)
    $arguments = @((Join-Path $RepoRoot 'devscripts/generate_third_party_licenses.py'),
        '--root', $RepoRoot, '--stage', $Stage, '--validate', $Lock, '--report', $Report)
    foreach ($output in $OwnedBuildOutputs) { $arguments += @('--owned', $output) }
    if ($PythonArchive) { $arguments += @('--python-archive', $PythonArchive) }
    if ($PipWheel) { $arguments += @('--pip-wheel', $PipWheel) }
    $runtimeReport = Join-Path (Split-Path -Parent $Report) 'microsoft-runtime-provenance.json'
    if (Test-Path -LiteralPath $runtimeReport) { $arguments += @('--microsoft-report', $runtimeReport) }
    & python @arguments
    $validationExitCode = $LASTEXITCODE
    if ($validationExitCode -ne 0) { throw "Third-party licensing validation failed. See $Report" }
}

function Test-ReleaseZipLicensing {
    param([string]$Zip, [string]$Stage, [string]$Report)
    & python (Join-Path $RepoRoot 'devscripts\generate_third_party_licenses.py') `
        --root $RepoRoot --stage $Stage --zip $Zip --report $Report
    if ($LASTEXITCODE -ne 0) { throw 'Release ZIP differs from its validated stage or has invalid legal materials.' }
}
