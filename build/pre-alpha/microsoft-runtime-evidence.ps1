# Technical provenance only. Installed Visual Studio and valid signatures do not grant redistribution rights.
$script:VcRuntimeNames = @('concrt140.dll', 'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll',
    'msvcp140_atomic_wait.dll', 'msvcp140_codecvt_ids.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')

function Assert-RuntimePlainPath {
    param([string]$Path)
    $current = [IO.Path]::GetFullPath($Path)
    while ($current) {
        if ((Test-Path -LiteralPath $current) -and
            ((Get-Item -LiteralPath $current -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'VC runtime paths must not contain links or junctions.'
        }
        $current = [IO.Path]::GetDirectoryName($current)
    }
}

function Resolve-VcRedistSource {
    param([string]$Source)
    Assert-RuntimePlainPath $Source
    $resolved = (Resolve-Path -LiteralPath $Source -ErrorAction Stop).ProviderPath.TrimEnd('\')
    if ($resolved -notmatch '^(?<installation>.+)\\VC\\Redist\\MSVC\\[\d.]+\\x64\\Microsoft\.VC14\d\.CRT$') {
        throw 'Supply the exact release x64 CRT directory under Visual Studio VC\Redist\MSVC; system directories are not supported.'
    }
    $installation = $Matches.installation
    $vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
    $instances = & $vswhere -all -products '*' -format json | Out-String | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or -not @($instances | Where-Object {
        [string]::Equals([string]$_.installationPath, $installation, [StringComparison]::OrdinalIgnoreCase) -and
        -not $_.isPrerelease
    }).Count) { throw 'The selected Redist source is not part of a registered release Visual Studio installation.' }
    return $resolved
}

function Find-LatestVcRedistSource {
    param([object[]]$Instances)
    if ($null -eq $Instances) {
        $vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
        if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
            throw 'Cannot automatically locate the VC++ runtime because Visual Studio Installer (vswhere.exe) is not installed. Install Visual Studio or Build Tools with the C++ workload, or supply -VcRedistSource.'
        }
        $instanceJson = & $vswhere -all -products '*' -format json | Out-String
        $Instances = @((ConvertFrom-Json -InputObject $instanceJson) | ForEach-Object { $_ })
        if ($LASTEXITCODE -ne 0) {
            throw 'Cannot automatically locate the VC++ runtime because Visual Studio Installer (vswhere.exe) failed. Supply -VcRedistSource.'
        }
    }

    $candidates = @(
        foreach ($instance in $Instances | Where-Object { -not $_.isPrerelease -and $_.installationPath }) {
            $redistRoot = Join-Path ([string]$instance.installationPath) 'VC\Redist\MSVC'
            if (-not (Test-Path -LiteralPath $redistRoot -PathType Container)) { continue }
            foreach ($versionDirectory in Get-ChildItem -LiteralPath $redistRoot -Directory | Where-Object { $_.Name -match '^\d+(?:\.\d+)+$' }) {
                $crt = Get-ChildItem -LiteralPath (Join-Path $versionDirectory.FullName 'x64') -Directory -ErrorAction SilentlyContinue |
                    Where-Object { $_.Name -match '^Microsoft\.VC14\d\.CRT$' } |
                    Select-Object -First 1
                if ($crt) {
                    [pscustomobject]@{
                        Path = $crt.FullName
                        RuntimeVersion = [version]$versionDirectory.Name
                        InstallationVersion = [version]$instance.installationVersion
                    }
                }
            }
        }
    )
    if (-not $candidates.Count) {
        throw 'No stable Visual Studio or Build Tools x64 VC++ runtime was found. Install the C++ workload, or supply -VcRedistSource.'
    }
    return ($candidates | Sort-Object RuntimeVersion, InstallationVersion -Descending | Select-Object -First 1).Path
}

function Get-VcRuntimeFacts {
    param([string]$Path)
    Assert-RuntimePlainPath $Path
    $file = Get-Item -LiteralPath $Path -ErrorAction Stop
    $stream = [IO.File]::OpenRead($file.FullName)
    try {
        $reader = [IO.BinaryReader]::new($stream)
        if ($reader.ReadUInt16() -ne 0x5a4d) { throw 'VC runtime is not a PE binary.' }
        $stream.Position = 0x3c
        $offset = $reader.ReadInt32()
        if ($offset -lt 64 -or $offset -gt $stream.Length - 6) { throw 'Invalid VC runtime PE header.' }
        $stream.Position = $offset
        if ($reader.ReadUInt32() -ne 0x4550 -or $reader.ReadUInt16() -ne 0x8664) { throw 'VC runtime must be an x64 PE binary.' }
    } finally { $stream.Dispose() }
    $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
    $microsoftSigned = $signature.Status -eq 'Valid' -and $signature.SignerCertificate -and
        $signature.SignerCertificate.Subject -match '(?:^|,\s*)O=Microsoft Corporation(?:,|$)'
    return [pscustomobject]@{ filename=$file.Name; original_filename=$file.VersionInfo.OriginalFilename;
        version=$file.VersionInfo.FileVersionRaw.ToString(); architecture='x64';
        sha256=(Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant();
        microsoft_signature_valid=[bool]$microsoftSigned }
}

function Get-VerifiedVcRuntimeSources {
    param([string]$SourcePath)
    $versions = @()
    foreach ($name in $script:VcRuntimeNames) {
        $facts = Get-VcRuntimeFacts (Join-Path $SourcePath $name)
        if (-not $facts.microsoft_signature_valid -or $facts.original_filename -ine $name) {
            throw "VC runtime signature or original filename mismatch: $name"
        }
        $versions += $facts.version
        $facts
    }
    if (@($versions | Select-Object -Unique).Count -ne 1) { throw 'VC runtime source contains mixed file versions.' }
}

function Get-HistoricalWheelRuntimeEvidence {
    param($Facts)
    if ($Facts.original_filename -ine 'msvcp140.dll' -or
        $Facts.architecture -cne 'x64' -or -not $Facts.microsoft_signature_valid) { return $null }
    # Exact bytes verified by extracting Microsoft's signed installers without installing them.
    if ($Facts.version -ceq '14.51.36247.0' -and
        $Facts.sha256 -ceq '7c26614e1d733892c2deac7e245ce115504b1d80592dd0a01b08e3e5a55f89ca') {
        return [ordered]@{
            installer_url='https://download.visualstudio.microsoft.com/download/pr/ebdab8e5-1d7b-4d9f-a11b-cbb1720c3b12/843068991DAAA1F73AD9F6239BCE4D0F6A07A51F18C37EA2A867E9BECA71295C/VC_redist.x64.exe'
            installer_sha256='843068991daaa1f73ad9f6239bce4d0f6a07a51f18c37ea2a867e9beca71295c'
            payload='WixAttachedContainer/a4: packages/vcRuntimeMinimum_amd64/cab1.cab'
            payload_sha256='6e8ee73933678c55973e83366e48e948b394c7a36743a36b7224c95de979b13f'
            member='msvcp140.dll_amd64'; sha256=$Facts.sha256
        }
    }
    if ($Facts.sha256 -cne 'a4c2229bdc2a2a630acdc095b4d86008e5c3e3bc7773174354f3da4f5beb9cde' -or
        $Facts.version -cne '14.40.33810.0') { return $null }
    return [ordered]@{
        manifest_url='https://raw.githubusercontent.com/microsoft/winget-pkgs/master/manifests/m/Microsoft/VCRedist/2015%2B/x64/14.40.33810.0/Microsoft.VCRedist.2015%2B.x64.installer.yaml'
        installer_url='https://download.visualstudio.microsoft.com/download/pr/1754ea58-11a6-44ab-a262-696e194ce543/3642E3F95D50CC193E4B5A0B0FFBF7FE2C08801517758B4C8AEB7105A091208A/VC_redist.x64.exe'
        installer_sha256='3642e3f95d50cc193e4b5a0b0ffbf7fe2c08801517758b4c8aeb7105a091208a'
        payload='WixAttachedContainer/a12: packages/vcRuntimeMinimum_amd64/cab1.cab'
        payload_sha256='8fafd6d0754ee53125902df1b67ef2db86eb7af4c097522f2fb58443501fecdd'
        member='msvcp140.dll_amd64'; sha256=$Facts.sha256
    }
}

function Copy-BundledVcRuntime {
    param([string]$StagePath, [string]$SourcePath, [System.Collections.IDictionary]$Result)
    foreach ($destination in @($stagePath, (Join-Path $stagePath 'python'))) {
        foreach ($facts in $result.source_files) { Assert-RuntimePlainPath (Join-Path $destination $facts.filename) }
    }
    # Keep the established bundled flow: source integrity is checked before copying,
    # then wheel RECORD integrity is verified against the unchanged staged wheels.
    foreach ($facts in $result.source_files) {
        foreach ($prefix in @('', 'python\')) {
            $relative = $prefix + $facts.filename
            $target = Join-Path $stagePath $relative
            Copy-Item -LiteralPath (Join-Path $sourcePath $facts.filename) -Destination $target -Force
            if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant() -cne $facts.sha256) {
                throw "Copied VC runtime hash mismatch: $relative"
            }
            $result.copies += [ordered]@{ path=$relative; sha256=$facts.sha256; integrity='verified' }
        }
    }
}

function Test-StagedWheelRuntimes {
    param([string]$StagePath, [System.Collections.IDictionary]$Result)
    $site = Join-Path $stagePath 'python\Lib\site-packages'
    if (-not (Test-Path -LiteralPath $site -PathType Container)) { throw 'Bundled Python site-packages is missing.' }
    foreach ($wheel in Get-ChildItem -LiteralPath $site -Recurse -File -Filter '*.dll' | Where-Object {
        $_.Name -match '^(?:msvcp|vcruntime|concrt)\d.*-[a-f0-9]+\.dll$'
    }) {
        $facts = Get-VcRuntimeFacts $wheel.FullName
        $relative = $wheel.FullName.Substring($site.Length + 1).Replace('\', '/')
        $owners = @()
        foreach ($info in Get-ChildItem -LiteralPath $site -Directory -Filter '*.dist-info') {
            $record = Join-Path $info.FullName 'RECORD'
            if (-not (Test-Path -LiteralPath $record)) { continue }
            foreach ($row in @(Import-Csv -LiteralPath $record -Header Path,Hash,Size | Where-Object { $_.Path -ceq $relative })) {
                $metadata = Get-Content -LiteralPath (Join-Path $info.FullName 'METADATA') -Raw -Encoding UTF8
                $owners += [pscustomobject]@{ name=[regex]::Match($metadata, '(?m)^Name: *([^\r\n]+)').Groups[1].Value;
                    version=[regex]::Match($metadata, '(?m)^Version: *([^\r\n]+)').Groups[1].Value; record=$row }
            }
        }
        $integrity = 'failed'
        if ($owners.Count -eq 1 -and $owners[0].name -and $owners[0].version) {
            $row = $owners[0].record
            $hashBytes = for ($i=0; $i -lt 64; $i+=2) { [Convert]::ToByte($facts.sha256.Substring($i, 2), 16) }
            $expected = 'sha256=' + [Convert]::ToBase64String([byte[]]$hashBytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
            if ($row.Hash -ceq $expected -and $row.Size -ceq [string]$wheel.Length) { $integrity = 'verified' }
        }
        $matches = @($result.source_files | Where-Object { $_.sha256 -ceq $facts.sha256 -and $_.original_filename -ieq $facts.original_filename })
        $historical = Get-HistoricalWheelRuntimeEvidence $facts
        $result.wheels += [ordered]@{ path=('python/Lib/site-packages/' + $relative); owner=@($owners | Select-Object name,version);
            version=$facts.version; architecture=$facts.architecture; sha256=$facts.sha256; wheel_integrity=$integrity;
            microsoft_provenance=$(if ($matches.Count) { 'matches-verified-redist' } elseif ($historical) { 'matches-verified-microsoft-distribution' } else { 'unresolved' });
            microsoft_source=$historical; rights='unresolved' }
        if ($integrity -ne 'verified') { $result.errors += "Wheel runtime integrity failed: $relative" }
    }
}

function Assert-VcRuntimeStage {
    param([string]$StagePath, [string]$ReportPath)
    if ($ReportPath.StartsWith($StagePath + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Runtime provenance report must be outside the shipping stage.'
    }
}

function Assert-VcRuntimeDirectories {
    param([string]$StagePath)
    Assert-RuntimePlainPath $StagePath
    if (-not (Test-Path -LiteralPath $StagePath -PathType Container) -or
        -not (Test-Path -LiteralPath (Join-Path $StagePath 'python') -PathType Container)) {
        throw 'Existing runtime staging directories are required.'
    }
}

function Write-VcRuntimeReport {
    param([string]$ReportPath, [System.Collections.IDictionary]$Result)
    $parent = Split-Path -Parent $ReportPath
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    $Result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
}
