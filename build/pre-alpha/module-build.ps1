. (Join-Path $PSScriptRoot "module-staging.ps1")

function Resolve-PublicModules {
    # Public sync projects the reviewed profile into the catalog.
    $catalog = Read-ModuleCatalog
    $selected = @{}
    foreach ($module in $catalog.modules) {
        if ($module.public_selected -eq $true) { $selected[[string]$module.id] = $true }
    }
    if (-not $selected.Count) { throw 'The projected public module profile is missing.' }
    foreach ($module in $catalog.modules | Where-Object { $selected.ContainsKey([string]$_.id) }) {
        foreach ($requiredId in $module.requires) {
            if (-not $selected.ContainsKey([string]$requiredId)) {
                throw "Public module $($module.id) requires an unselected module $requiredId."
            }
        }
    }
    return Resolve-CatalogModules -Catalog $catalog -Selected $selected
}

function Verify-StagedModuleSelection {
    param([object]$Selection)
    Test-StagedModuleSelection -Selection $Selection
}


function Resolve-RequirementsLock {
    param([string[]]$RequirementFiles)
    Get-RequirementsLock -RequirementFiles $RequirementFiles
}
