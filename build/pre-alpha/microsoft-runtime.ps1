. (Join-Path $PSScriptRoot "microsoft-runtime-evidence.ps1")

function Copy-VcRuntimeDlls {
    param([Parameter(Mandatory)][string]$Source, [ValidateSet('automatic', 'manual')][string]$SourceSelection = 'manual',
        [Parameter(Mandatory)][string]$Stage,
        [Parameter(Mandatory)][string]$Report)
    $ErrorActionPreference = 'Stop'
    $stagePath = [IO.Path]::GetFullPath($Stage).TrimEnd('\')
    $reportPath = [IO.Path]::GetFullPath($Report)
    Assert-VcRuntimeStage -StagePath $stagePath -ReportPath $reportPath
    $result = [ordered]@{ schema_version=3; stage=$stagePath; source_directory=$Source; source_selection=$SourceSelection;
        delivery_mode='Bundled'; minimum_version=$null;
        minimum_version_basis='maximum selected source and detected wheel CRT file versions; does not prove every build toolchain requirement';
        entitlement='unresolved'; source_files=@(); copies=@(); removed_files=@(); wheels=@(); errors=@(); status='failed' }
    try {
        $sourcePath = Resolve-VcRedistSource $Source
        $result.source_directory = $sourcePath
        Get-VerifiedVcRuntimeSources $sourcePath | ForEach-Object { $result.source_files += $_ }
        Assert-VcRuntimeDirectories -StagePath $stagePath
        Copy-BundledVcRuntime -StagePath $stagePath -SourcePath $sourcePath -Result $result
        Test-StagedWheelRuntimes -StagePath $stagePath -Result $result
        if ($result.errors.Count) { throw 'Wheel runtime integrity verification failed; see the provenance report.' }
        $result.status = 'technical-checks-passed'
    } catch {
        $result.errors += $_.Exception.Message
        throw
    } finally {
        Write-VcRuntimeReport -ReportPath $reportPath -Result $result
    }
}
