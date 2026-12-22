$script:RemoteUiBuilt = $false

function Build-AndStageRemoteUi {
    if ($script:RemoteUiBuilt) {
        Write-Host "    Reusing private browser UI built earlier in this run."
    } else {
        Push-Location $UiRoot
        try {
            Invoke-External -Label "Build private browser UI" -Command { npm run build:remote } -FailureMessage "Private browser UI build failed."
            Invoke-External -Label "Verify private browser UI" -Command { npm run verify:remote-build } -FailureMessage "Private browser UI verification failed."
        } finally {
            Pop-Location
        }
        $script:RemoteUiBuilt = $true
    }
    $remoteUiSource = Join-Path $UiRoot "dist-remote"
    if (-not (Test-Path -LiteralPath (Join-Path $remoteUiSource "index.html") -PathType Leaf)) {
        throw "The private browser interface is missing its main entry."
    }
    $remoteUiParent = Join-Path $StageRoot "ui"
    Ensure-Dir $remoteUiParent
    Copy-Item -LiteralPath $remoteUiSource -Destination $remoteUiParent -Recurse -Force
    Assert-StagedRemoteUi
}

function Assert-StagedRemoteUi {
    $remoteUiRoot = Join-Path $StageRoot "ui\dist-remote"
    foreach ($relative in @("index.html", "theme-bootstrap.js", ".vite\manifest.json")) {
        if (-not (Test-Path -LiteralPath (Join-Path $remoteUiRoot $relative) -PathType Leaf)) {
            throw "The staged private browser interface is incomplete."
        }
    }
    $manifest = Get-Content -LiteralPath (Join-Path $remoteUiRoot ".vite\manifest.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($entry in $manifest.PSObject.Properties.Value) {
        foreach ($property in @("file", "css", "assets")) {
            if ($entry.PSObject.Properties.Name -contains $property) {
                foreach ($relative in @($entry.$property)) {
                    $asset = [IO.Path]::GetFullPath((Join-Path $remoteUiRoot $relative))
                    $boundary = [IO.Path]::GetFullPath($remoteUiRoot).TrimEnd('\') + '\'
                    if (-not $asset.StartsWith($boundary, [StringComparison]::OrdinalIgnoreCase) -or
                        -not (Test-Path -LiteralPath $asset -PathType Leaf)) {
                        throw "The staged private browser interface is missing a compiled asset."
                    }
                }
            }
        }
    }
}
