. (Join-Path $PSScriptRoot "stage-files.ps1")
. (Join-Path $PSScriptRoot "remote-ui-build.ps1")
. (Join-Path $PSScriptRoot "shipping-policy.ps1")

function Copy-ShippingFiles {
    Build-AndStageRemoteUi
    $applicationSource = Join-Path $RepoRoot "Application"
    $applicationDestination = Join-Path $StageRoot "Application"
    Copy-TreeWithExclusions -Source $applicationSource -Destination $applicationDestination -ExcludedDirs @(
        (Join-Path $applicationSource "processing\Logs"),
        (Join-Path $applicationSource "__pycache__")
    ) -ExcludedFiles @(
        "notices.db",
        "*.md",
        "*.pyc"
    )

    $tamilNaduReadmeSource = Join-Path $applicationSource "processing\reco\gstr1_ewb_einv\reference_data\tamil_nadu\README.md"
    if (Test-Path $tamilNaduReadmeSource) {
        $tamilNaduReadmeDest = Join-Path $applicationDestination "processing\reco\gstr1_ewb_einv\reference_data\tamil_nadu\README.md"
        Ensure-Dir (Split-Path -Parent $tamilNaduReadmeDest)
        Copy-Item -LiteralPath $tamilNaduReadmeSource -Destination $tamilNaduReadmeDest -Force
    }

    $incomeTaxSource = Join-Path $RepoRoot "Incometax"
    if (Test-Path -LiteralPath $incomeTaxSource -PathType Container) {
        Copy-TreeWithExclusions -Source $incomeTaxSource -Destination (Join-Path $StageRoot "Incometax")
    }

    Copy-Item -LiteralPath (Join-Path $RepoRoot "upcoming.json") -Destination $StageRoot
    foreach ($file in @("README.md", "CONTRIBUTING.md")) {
        $source = Join-Path $RepoRoot $file
        if (Test-Path $source) {
            Copy-Item -LiteralPath $source -Destination $StageRoot -Force
        }
    }

    # Verification uses fresh release defaults, even in a configured checkout.
    $stagedSettingsPath = Join-Path $StageRoot "app_settings.txt"
    $stagedSettings = @{
        "browser choice" = "edge"
        "use system edge" = $true
        "playwright missing prompt suppressed" = $false
    }
    [IO.File]::WriteAllText($stagedSettingsPath, ($stagedSettings | ConvertTo-Json), [Text.UTF8Encoding]::new($false))

    if ($CurrentVariant -eq 'Desktop') { Copy-Item -LiteralPath $ExeSource -Destination $ExeDest -Force }
    else { Build-AndStageLocalUi }
}

. (Join-Path $PSScriptRoot "microsoft-runtime.ps1")

function Write-Manifest {
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("Build: $BuildName")
    $lines.Add("Created: $(Get-Date -Format s)")
    $lines.Add("VC++ runtime delivery: Bundled")
    $lines.Add("")
    $lines.Add("Top-level contents:")
    Get-ChildItem -LiteralPath $StageRoot | Sort-Object Name | ForEach-Object {
        $lines.Add("- $($_.Name)")
    }
    $lines.Add("")
    Set-Content -LiteralPath $ManifestPath -Value $lines
}
