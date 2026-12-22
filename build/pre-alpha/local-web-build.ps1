. (Join-Path $PSScriptRoot "local-web-stage.ps1")

function Assert-ReleaseSourceInputs {
    Assert-ShippingSourceFiles -WithCli
}

function Assert-TwoBuildLayout {
    $allowed = @('Application', 'Incometax', 'python', 'ui', 'module-manifest.json',
        'LICENSE', 'THIRD_PARTY_LICENSES.md', 'PRIVACY.md', 'DISCLAIMER.md',
        'README.md', 'CONTRIBUTING.md', 'upcoming.json', 'cli', 'fulminate.cmd')
    Assert-ShippingLayout -AllowedTopLevel $allowed -AdditionalRequiredFiles @($script:CliShippingFiles.Keys)
}
