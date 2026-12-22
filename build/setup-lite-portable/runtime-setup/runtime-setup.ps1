param([ValidateSet('Text', 'Json')][string]$OutputMode = 'Text')

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root 'python'
$lockFile = Join-Path $PSScriptRoot 'requirements.lock'
$bootstrapLock = Join-Path $PSScriptRoot 'bootstrap.txt'
$manifestFile = Join-Path $PSScriptRoot 'manifest.json'
$runtimeCheck = Join-Path $PSScriptRoot 'check_runtime.py'
$trustCheck = Join-Path $PSScriptRoot 'check_python_trust.py'
$logPath = Join-Path $root 'Setup-Lite.log'
$runtimeLockMessage = 'Close your AI app or disconnect the Fulminate MCP server, then run setup again.'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Write-SetupEvent {
    param([string]$Type, [string]$Message, [string]$Stage = '')
    # Keep terminal, JSON transport and the on-disk log on the same sanitized text.
    $message = $Message -replace '\x1b\][^\x07]*(?:\x07|\x1b\\)' -replace '\x1b\[[0-?]*[ -/]*[@-~]' -replace '[\x00-\x08\x0b-\x1f\x7f]'
    if ($script:log) { $script:log.WriteLine($message) }
    if ($OutputMode -eq 'Json') {
        [Console]::WriteLine((@{ type = $Type; stage = $Stage; message = $message } | ConvertTo-Json -Compress))
    } else {
        [Console]::WriteLine($message)
    }
}

function Get-Hash($Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-Download($Directory, $Name, $Url, $Hash) {
    if ($Name -cnotmatch '^[A-Za-z0-9_.-]+\.(nupkg|whl)$' -or $Hash -cnotmatch '^[a-f0-9]{64}$') {
        throw 'Invalid bundled download manifest.'
    }
    # The caller holds the cache lock, so matching partials are from interrupted setup.
    $partialName = '^' + [regex]::Escape($Name) + '-[a-f0-9]{32}\.download$'
    foreach ($partial in Get-ChildItem -LiteralPath $Directory -Filter "$Name-*.download" -File -Force) {
        if ($partial.Name -cmatch $partialName -and -not ($partial.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            try { [IO.File]::Delete($partial.FullName) }
            catch { Write-SetupEvent log "An interrupted download of $Name could not be removed." }
        }
    }
    $target = Join-Path $Directory $Name
    Assert-PlainFile $target
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        if ((Get-Hash $target) -eq $Hash) { return $target }
        Remove-Item -LiteralPath $target
        throw "Cached $Name failed SHA-256 verification and was removed. Retry setup."
    }
    $temporary = "$target-$([guid]::NewGuid().ToString('N')).download"
    try {
        Write-SetupEvent log "Downloading $Name."
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $temporary
        if ((Get-Hash $temporary) -ne $Hash) { throw "Downloaded $Name failed SHA-256 verification." }
        [IO.File]::Move($temporary, $target)
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
    return $target
}

function Invoke-Python($Executable, [string[]]$Arguments) {
    $previousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $Executable -I -B @Arguments 2>&1 | ForEach-Object { Write-SetupEvent log ([string]$_) }
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousPreference
    }
}

function Invoke-RequiredPython($Executable, [string[]]$Arguments, [string]$Failure) {
    $code = Invoke-Python $Executable $Arguments
    if ($code -ne 0) { $script:exitCode = $code; throw "$Failure (exit code $code)." }
}

function Assert-PlainFile($Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw "Setup requires an ordinary file: $Path"
    }
}

function Open-SetupLock($Path) {
    Assert-PlainFile $Path
    try { [IO.File]::Open($Path, 'OpenOrCreate', 'ReadWrite', 'None') }
    catch [IO.IOException] { throw 'Setup is already running for this location. Wait for it to finish and retry.' }
}

function Assert-PlainDirectory($Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and ((-not $item.PSIsContainer) -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw "Setup requires an ordinary directory: $Path"
    }
}

# Keep native children owned by this PowerShell process. The OS closes the
# handle and stops remaining setup children if the launcher terminates setup.
Add-Type -TypeDefinition @"
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class FulminateSetupJob {
    [StructLayout(LayoutKind.Sequential)]
    struct BasicLimits {
        public long ProcessTime, JobTime;
        public uint Flags;
        public UIntPtr MinWorkingSet, MaxWorkingSet;
        public uint ActiveLimit;
        public UIntPtr Affinity;
        public uint Priority, Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct ExtendedLimits {
        public BasicLimits Basic;
        public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes;
        public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
    }
    [DllImport("kernel32", SetLastError = true)]
    static extern IntPtr CreateJobObject(IntPtr attributes, IntPtr name);
    [DllImport("kernel32", SetLastError = true)]
    static extern bool SetInformationJobObject(IntPtr job, int kind, ref ExtendedLimits limits, int size);
    [DllImport("kernel32", SetLastError = true)]
    static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32")]
    static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32")]
    static extern bool CloseHandle(IntPtr handle);
    public static void OwnChildren() {
        IntPtr job = CreateJobObject(IntPtr.Zero, IntPtr.Zero);
        if (job == IntPtr.Zero) throw new Win32Exception();
        var limits = new ExtendedLimits();
        limits.Basic.Flags = 0x2000; // KILL_ON_JOB_CLOSE
        if (!SetInformationJobObject(job, 9, ref limits, Marshal.SizeOf(limits))
            || !AssignProcessToJobObject(job, GetCurrentProcess())) {
            int error = Marshal.GetLastWin32Error();
            CloseHandle(job);
            throw new Win32Exception(error);
        }
    }
}
"@

$script:log = $null
$script:exitCode = 1
$rootLock = $null
$cacheLock = $null
$temporary = $null
try {
    $rootLock = Open-SetupLock (Join-Path $root '.fulminate-setup-lite.lock')
    Assert-PlainFile $logPath
    $script:log = [IO.StreamWriter]::new($logPath, $false, [Text.UTF8Encoding]::new($false))
    $script:log.AutoFlush = $true
    [FulminateSetupJob]::OwnChildren()
    $backup = Join-Path $root '.fulminate-setup-lite-previous-python'
    Assert-PlainDirectory $runtime
    Assert-PlainDirectory $backup
    if ([IO.Directory]::Exists($backup) -and -not [IO.Directory]::Exists($runtime)) {
        [IO.Directory]::Move($backup, $runtime)
    }
    foreach ($old in Get-ChildItem -LiteralPath $root -Directory -Force -Filter '.fulminate-setup-lite-work-*') {
        if ($old.Name -cnotmatch '^\.fulminate-setup-lite-work-[a-f0-9]{32}$') { continue }
        Assert-PlainDirectory $old.FullName
        try { [IO.Directory]::Delete($old.FullName, $true) }
        catch { Write-SetupEvent log 'Interrupted setup files could not be removed.' }
    }
    $manifest = Get-Content -Raw -LiteralPath $manifestFile | ConvertFrom-Json
    $fingerprint = (Get-Hash $manifestFile) + (Get-Hash $lockFile) + (Get-Hash $bootstrapLock) +
        (Get-Hash $runtimeCheck) + (Get-Hash $trustCheck) + (Get-Hash $PSCommandPath)
    $receiptName = '.fulminate-setup-lite-runtime'
    $receipt = Join-Path $runtime $receiptName
    $exe = Join-Path $runtime 'python.exe'

    Write-SetupEvent stage 'Checking the portable Python runtime.' 'check'
    if ((Test-Path -LiteralPath $exe -PathType Leaf) -and (Test-Path -LiteralPath $receipt -PathType Leaf) -and
        ([IO.File]::ReadAllText($receipt) -eq $fingerprint) -and
        ((Invoke-Python $exe @($runtimeCheck, $manifest.python.version, $lockFile, $trustCheck)) -eq 0)) {
        Write-SetupEvent complete 'The portable Python runtime is ready.'
        exit 0
    }

    $localAppData = [Environment]::GetFolderPath('LocalApplicationData')
    if (-not $localAppData) { throw 'Could not find the Windows local app data folder.' }
    $cacheRoot = Join-Path $localAppData 'Fulminate'
    $cache = Join-Path $cacheRoot 'Cache'
    Assert-PlainDirectory $cacheRoot
    Assert-PlainDirectory $cache
    [IO.Directory]::CreateDirectory($cache) | Out-Null
    $cacheLock = Open-SetupLock (Join-Path $cache '.setup-lite-cache.lock')
    $temporary = Join-Path $root ('.fulminate-setup-lite-work-' + [guid]::NewGuid().ToString('N'))
    [IO.Directory]::CreateDirectory($temporary) | Out-Null
    $pending = Join-Path $temporary 'tools'
    $temporaryExe = Join-Path $pending 'python.exe'

    Write-SetupEvent stage "Preparing portable Python $($manifest.python.version)." 'python'
    $archive = Get-Download $cache $manifest.python.filename $manifest.python.url $manifest.python.sha256
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, $temporary)
    foreach ($dll in $manifest.crt.PSObject.Properties) {
        if ($dll.Name -cnotmatch '^[a-z0-9_]+\.dll$') { throw 'Invalid runtime DLL name in manifest.' }
        $source = Join-Path $root $dll.Name
        if ((Get-Hash $source) -ne $dll.Value) { throw "Runtime DLL failed verification: $($dll.Name)." }
        Copy-Item -LiteralPath $source -Destination (Join-Path $pending $dll.Name)
    }
    Invoke-RequiredPython $temporaryExe @('-c', "import platform,struct; assert platform.python_version() == '$($manifest.python.version)' and struct.calcsize('P') == 8 and platform.machine().lower() == 'amd64'") 'Portable Python identity check failed'

    Write-SetupEvent stage 'Preparing pinned pip and installing locked dependencies.' 'dependencies'
    $bootstrap = $manifest.bootstrap
    if ((Get-Content -Raw -LiteralPath $bootstrapLock).Trim() -cne "pip==$($bootstrap.version) --hash=sha256:$($bootstrap.sha256)") {
        throw 'Pip bootstrap lock does not match the manifest.'
    }
    $pipWheel = Get-Download $cache $bootstrap.filename $bootstrap.url $bootstrap.sha256
    Get-ChildItem Env:PIP_* | Remove-Item
    $env:PIP_CONFIG_FILE = 'NUL'
    $pip = @('-m', 'pip', '--disable-pip-version-check', '--no-input')
    Invoke-RequiredPython $temporaryExe @('-m', 'ensurepip', '--upgrade') 'Preparing pip failed'
    Invoke-RequiredPython $temporaryExe ($pip + @('install', '--no-index', '--find-links', $cache, '--upgrade', '--require-hashes', '--only-binary=:all:', '-r', $bootstrapLock)) 'Installing pinned pip failed'
    $ensurepip = Join-Path $pending 'Lib/ensurepip'
    $installer = Join-Path $ensurepip '__init__.py'
    $contents = [IO.File]::ReadAllText($installer)
    if ($contents -notmatch '(?m)^_PIP_VERSION = "[0-9.]+"') { throw 'Unrecognized ensurepip version declaration.' }
    $contents = $contents -replace '(?m)^_PIP_VERSION = "[0-9.]+"', ('_PIP_VERSION = "' + $bootstrap.version + '"')
    [IO.File]::WriteAllText($installer, $contents, [Text.UTF8Encoding]::new($false))
    Get-ChildItem -LiteralPath (Join-Path $ensurepip '_bundled') -Filter 'pip-*.whl' -File | Remove-Item
    Copy-Item -LiteralPath $pipWheel -Destination (Join-Path $ensurepip '_bundled')

    $wheelhouse = Join-Path $cache ('wheels-' + (Get-Hash $lockFile))
    $complete = Join-Path $wheelhouse '.complete'
    Assert-PlainDirectory $wheelhouse
    [IO.Directory]::CreateDirectory($wheelhouse) | Out-Null
    Assert-PlainFile $complete
    $hashes = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($match in [regex]::Matches([IO.File]::ReadAllText($lockFile), '--hash=sha256:([a-f0-9]{64})')) {
        $null = $hashes.Add($match.Groups[1].Value)
    }
    foreach ($wheel in Get-ChildItem -LiteralPath $wheelhouse -Filter '*.whl' -File) {
        Assert-PlainFile $wheel.FullName
        if (-not $hashes.Contains((Get-Hash $wheel.FullName))) {
            Remove-Item -LiteralPath $wheel.FullName
            if ([IO.File]::Exists($complete)) { [IO.File]::Delete($complete) }
            throw "Cached $($wheel.Name) failed SHA-256 verification and was removed. Retry setup."
        }
    }
    $install = $pip + @('install', '--no-cache-dir', '--no-index', '--find-links', $wheelhouse, '--require-hashes', '--only-binary=:all:', '-r', $lockFile)
    if (-not (Test-Path -LiteralPath $complete -PathType Leaf)) {
        $download = $pip + @('download', '--no-cache-dir', '--find-links', $wheelhouse, '--dest', $wheelhouse, '--require-hashes', '--only-binary=:all:', '-r', $lockFile)
        $wheelCount = @(Get-ChildItem -LiteralPath $wheelhouse -Filter '*.whl' -File).Count
        $allAvailable = $wheelCount -ge $manifest.package_count -and
            (Invoke-Python $temporaryExe ($download + @('--no-index'))) -eq 0
        if (-not $allAvailable) {
            Invoke-RequiredPython $temporaryExe ($download + @('--index-url', 'https://pypi.org/simple')) 'Downloading locked wheels failed'
        }
    }
    $code = Invoke-Python $temporaryExe $install
    if ($code -ne 0) {
        if ([IO.File]::Exists($complete)) { [IO.File]::Delete($complete) }
        $script:exitCode = $code
        throw "Installing from verified wheels failed (exit code $code). Retry setup to refresh missing downloads."
    }
    [IO.File]::WriteAllText($complete, 'Downloaded and installed')
    $cacheLock.Dispose()
    $cacheLock = $null

    Write-SetupEvent stage 'Verifying the prepared runtime.' 'verify'
    Invoke-RequiredPython $temporaryExe @($runtimeCheck, $manifest.python.version, $lockFile, $trustCheck) 'Portable Python verification failed'
    [IO.File]::WriteAllText((Join-Path $pending $receiptName), $fingerprint)

    $rollback = $backup
    if (Test-Path -LiteralPath $runtime) {
        $prefix = $root.TrimEnd('\') + '\'
        $running = @(Get-CimInstance Win32_Process | Where-Object {
            $_.ExecutablePath -and ($_.ExecutablePath -ieq (Join-Path $root 'Fulminate.exe') -or
                $_.ExecutablePath.StartsWith(($prefix + 'python\'), [StringComparison]::OrdinalIgnoreCase))
        })
        if ($running.Count -and $running.ExecutablePath -icontains (Join-Path $root 'Fulminate.exe')) {
            throw 'Close Fulminate before replacing its portable Python runtime, then retry.'
        }
        if ($running.Count) { throw $runtimeLockMessage }
        if ([IO.Directory]::Exists($backup)) {
            # Keep the older backup available for startup recovery if setup is cancelled during the swap.
            $rollback = Join-Path $temporary 'previous-python'
        }
        try { [IO.Directory]::Move($runtime, $rollback) }
        catch { throw $runtimeLockMessage }
    }
    try { [IO.Directory]::Move($pending, $runtime) }
    catch {
        if ([IO.Directory]::Exists($rollback)) { [IO.Directory]::Move($rollback, $runtime) }
        throw $runtimeLockMessage
    }
    if ([IO.Directory]::Exists($backup)) {
        try { [IO.Directory]::Delete($backup, $true) }
        catch { Write-SetupEvent log 'The previous runtime could not be removed and was preserved.' }
    }
    Write-SetupEvent complete 'The portable Python runtime is ready.'
    exit 0
} catch {
    Write-SetupEvent failed $_.Exception.Message
    exit $script:exitCode
} finally {
    if ($cacheLock) { $cacheLock.Dispose() }
    if ($temporary -and [IO.Directory]::Exists($temporary)) {
        try { [IO.Directory]::Delete($temporary, $true) }
        catch { Write-SetupEvent log "Temporary setup files remain in $temporary." }
    }
    if ($script:log) { $script:log.Dispose() }
    if ($rootLock) { $rootLock.Dispose() }
}
