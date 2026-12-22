use std::path::PathBuf;
use std::time::{Duration, Instant};

#[cfg(target_os = "windows")]
use std::ffi::OsStr;
#[cfg(target_os = "windows")]
use std::os::windows::ffi::OsStrExt;

#[cfg(target_os = "windows")]
use winreg::enums::{HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE};
#[cfg(target_os = "windows")]
use winreg::RegKey;

#[cfg(target_os = "windows")]
use windows_sys::Win32::UI::WindowsAndMessaging::{
    MessageBoxW, IDYES, MB_ICONERROR, MB_ICONINFORMATION, MB_ICONQUESTION, MB_OK, MB_YESNO,
    SW_SHOWNORMAL,
};

#[cfg(target_os = "windows")]
use windows_sys::Win32::UI::Shell::ShellExecuteW;

const BOOTSTRAPPER_PERMALINK: &str = "https://go.microsoft.com/fwlink/p/?LinkId=2124703";

// ── WebView2 registry check ─────────────────────────────────────────────────

#[cfg(target_os = "windows")]
pub fn webview2_available() -> bool {
    // All known registry locations for WebView2 Evergreen runtime
    let checks: &[(_, &str)] = &[
        (HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients\\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        (HKEY_LOCAL_MACHINE, "SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        (HKEY_CURRENT_USER,  "Software\\Microsoft\\EdgeUpdate\\Clients\\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
    ];

    for (hive, path) in checks {
        let root = RegKey::predef(*hive);
        if registry_has_webview2(&root, path) {
            return true;
        }
    }
    false
}

#[cfg(target_os = "windows")]
fn registry_has_webview2(root: &RegKey, path: &str) -> bool {
    let Ok(version) = root.open_subkey(path).and_then(|key| key.get_value::<String, _>("pv")) else {
        return false;
    };
    let mut parts = version.split('.');
    let mut nonzero = false;
    for _ in 0..4 {
        let Some(part) = parts.next().and_then(|part| part.parse::<u32>().ok()) else {
            return false;
        };
        nonzero |= part != 0;
    }
    nonzero && parts.next().is_none()
}

#[cfg(not(target_os = "windows"))]
pub fn webview2_available() -> bool {
    true
}

// ── Native dialog helpers ───────────────────────────────────────────────────

#[cfg(target_os = "windows")]
fn wide(s: &str) -> Vec<u16> {
    OsStr::new(s)
        .encode_wide()
        .chain(std::iter::once(0))
        .collect()
}

// ── Installer download + launch ─────────────────────────────────────────────

#[cfg(target_os = "windows")]
fn installer_cache_path() -> Result<PathBuf, String> {
    private_run_directory("Fulminate-WebView2").map(|directory| directory.join("MicrosoftEdgeWebview2Setup.exe"))
}

#[cfg(target_os = "windows")]
pub(super) fn private_run_directory(prefix: &str) -> Result<PathBuf, String> {
    use std::os::windows::fs::MetadataExt;
    use windows_sys::Win32::Security::Authorization::ConvertStringSecurityDescriptorToSecurityDescriptorW;
    use windows_sys::Win32::Security::SECURITY_ATTRIBUTES;
    use windows_sys::Win32::Storage::FileSystem::{CreateDirectoryW, FILE_ATTRIBUTE_REPARSE_POINT};
    let base = PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("Local application storage is unavailable.")?);
    if !base.is_absolute() { return Err("Local application storage is unavailable.".into()); }
    for parent in base.ancestors() {
        let metadata = std::fs::symlink_metadata(parent).map_err(|_| "Could not verify private storage.")?;
        if !metadata.is_dir() || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err("Private storage must not use links.".into());
        }
    }
    let mut random = [0u8; 16];
    getrandom::fill(&mut random).map_err(|_| "Could not prepare private storage.")?;
    let suffix: String = random.iter().map(|byte| format!("{byte:02x}")).collect();
    let directory = base.join(format!("{prefix}-{suffix}"));
    let directory_wide: Vec<u16> = directory.as_os_str().encode_wide().chain([0]).collect();
    // Create exclusively with a protected DACL: owner, SYSTEM and administrators only.
    let mut descriptor = std::ptr::null_mut();
    unsafe {
        if ConvertStringSecurityDescriptorToSecurityDescriptorW(
            wide("D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)").as_ptr(),
            1, &mut descriptor, std::ptr::null_mut(),
        ) == 0 { return Err("Could not protect private storage.".into()); }
        let attributes = SECURITY_ATTRIBUTES {
            nLength: std::mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: descriptor, bInheritHandle: 0,
        };
        let created = CreateDirectoryW(directory_wide.as_ptr(), &attributes);
        windows_sys::Win32::Foundation::LocalFree(descriptor);
        if created == 0 { return Err("Could not create private storage.".into()); }
    }
    Ok(directory)
}

#[cfg(target_os = "windows")]
pub(super) fn system_powershell() -> Option<PathBuf> {
    std::env::var_os("SystemRoot")
        .map(|root| PathBuf::from(root).join("System32/WindowsPowerShell/v1.0/powershell.exe"))
}

/// Download using PowerShell's Invoke-WebRequest (available on Win10+).
#[cfg(target_os = "windows")]
fn download_bootstrapper(dest: &PathBuf) -> Result<(), String> {
    // IMPORTANT: keep the PowerShell command on ONE line — no backslash continuations.
    let script = format!(
        "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '{}' -OutFile '{}' -UseBasicParsing",
        BOOTSTRAPPER_PERMALINK,
        dest.display().to_string().replace('\'', "''")
    );

    let powershell = system_powershell().ok_or("Windows storage is unavailable.")?;
    let status = std::process::Command::new(powershell)
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            &script,
        ])
        .status()
        .map_err(|e| format!("PowerShell launch failed: {e}"))?;

    if !status.success() {
        return Err(format!(
            "Download failed with exit code: {:?}",
            status.code()
        ));
    }

    if !dest.exists() {
        return Err("Installer file not found after download".to_string());
    }

    Ok(())
}

#[cfg(target_os = "windows")]
fn verified_installer(installer: &PathBuf) -> Result<std::fs::File, String> {
    use std::os::windows::fs::OpenOptionsExt;
    use windows_sys::Win32::Storage::FileSystem::FILE_SHARE_READ;
    // Keep this handle alive through confirmation and launch: no writes or replacement.
    let guard = std::fs::OpenOptions::new().read(true).share_mode(FILE_SHARE_READ)
        .open(installer).map_err(|_| "Could not protect the downloaded installer.")?;
    let script = format!(
        "$s = Get-AuthenticodeSignature -LiteralPath '{}'; if ($s.Status -ne 'Valid' -or !$s.SignerCertificate -or $s.SignerCertificate.Subject -notmatch '(?:^|,\\s*)O=Microsoft Corporation(?:,|$)') {{ exit 1 }}",
        installer.display().to_string().replace('\'', "''")
    );
    let powershell = system_powershell().ok_or("Windows storage is unavailable.")?;
    let status = std::process::Command::new(powershell)
        .args(["-NoProfile", "-NonInteractive", "-Command", &script]).status()
        .map_err(|_| "Could not verify the Microsoft installer signature.")?;
    if !status.success() { return Err("The Microsoft installer signature could not be verified.".into()); }
    Ok(guard)
}

#[cfg(all(test, target_os = "windows"))]
#[path = "webview2_setup_tests.rs"]
mod tests;

/// Launch the official Microsoft installer visibly (no /silent flag).
#[cfg(target_os = "windows")]
fn launch_installer_and_wait(installer: &PathBuf) -> Result<(), String> {
    // Launch via ShellExecuteW with the "runas" verb to trigger UAC and show
    // the installer's own UI. ShellExecute returns immediately, so poll the
    // registry to detect when the runtime is present.
    let path_str = installer.display().to_string();
    let path_wide: Vec<u16> = OsStr::new(&path_str)
        .encode_wide()
        .chain(std::iter::once(0))
        .collect();
    let runas_wide: Vec<u16> = OsStr::new("runas")
        .encode_wide()
        .chain(std::iter::once(0))
        .collect();

    unsafe {
        let res = ShellExecuteW(
            std::ptr::null_mut(), // HWND owner (use null)
            runas_wide.as_ptr(),
            path_wide.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            SW_SHOWNORMAL,
        );

        let code = res as isize;
        // ShellExecuteW returns a value > 32 on success
        if code <= 32 {
            return Err(format!("ShellExecuteW failed with code: {}", code));
        }
    }

    // Poll registry for up to 5 minutes
    let deadline = Instant::now() + Duration::from_secs(300);
    while Instant::now() < deadline {
        std::thread::sleep(Duration::from_secs(3));
        if webview2_available() {
            return Ok(());
        }
    }

    if webview2_available() {
        Ok(())
    } else {
        Err("WebView2 installation timed out. Please try again.".to_string())
    }
}

// ── Public entry point ──────────────────────────────────────────────────────

/// Call at the very top of main(), before tauri::Builder.
/// Returns false if the app should exit.
pub fn ensure_webview2() -> bool {
    if webview2_available() {
        return true; // Already installed — fast path
    }

    #[cfg(target_os = "windows")]
    {
        let prompt = concat!(
            "WebView2 Runtime is required but not installed on this account.\n\n",
            "The app will download the official Microsoft WebView2 installer (~2 MB).\n",
            "The installer will open and show download and installation progress.\n\n",
            "Administrator permission will be requested to install for all users.\n\n",
            "Click YES to download and install now.\n",
            "Click NO to exit (you can install manually from:\n",
            "https://developer.microsoft.com/en-us/microsoft-edge/webview2/)"
        );

        let answer = unsafe {
            MessageBoxW(
                std::ptr::null_mut(),
                wide(prompt).as_ptr(),
                wide("Fulminate — WebView2 Required").as_ptr(),
                MB_ICONQUESTION | MB_YESNO,
            )
        };

        if answer != IDYES as i32 {
            return false;
        }

        let installer_path = match installer_cache_path() {
            Ok(path) => path,
            Err(error) => {
                unsafe { MessageBoxW(std::ptr::null_mut(), wide(&error).as_ptr(),
                    wide("Fulminate — WebView2 Setup Failed").as_ptr(), MB_ICONERROR | MB_OK); }
                return false;
            }
        };

        // Download phase
        let _ = unsafe {
            MessageBoxW(
                std::ptr::null_mut(),
                wide("Downloading the Microsoft WebView2 installer...\n\nThis window will close automatically when the download is ready.").as_ptr(),
                wide("Fulminate — Downloading WebView2").as_ptr(),
                MB_ICONINFORMATION | MB_OK,
            )
        };

        if let Err(e) = download_bootstrapper(&installer_path) {
            let _ = std::fs::remove_file(&installer_path);
            let _ = std::fs::remove_dir(installer_path.parent().unwrap());
            let _ = unsafe {
                MessageBoxW(
                    std::ptr::null_mut(),
                    wide(&format!("Could not download the WebView2 installer.\n\nError: {}\n\nPlease install manually from:\nhttps://developer.microsoft.com/en-us/microsoft-edge/webview2/", e)).as_ptr(),
                    wide("Fulminate — Download Failed").as_ptr(),
                    MB_ICONERROR | MB_OK,
                )
            };
            return false;
        }

        let installer_guard = match verified_installer(&installer_path) {
            Ok(guard) => guard,
            Err(error) => {
                let _ = std::fs::remove_file(&installer_path);
                let _ = std::fs::remove_dir(installer_path.parent().unwrap());
                unsafe { MessageBoxW(std::ptr::null_mut(),
                    wide(&format!("{}\n\nInstall manually from:\nhttps://developer.microsoft.com/en-us/microsoft-edge/webview2/", error)).as_ptr(),
                    wide("Fulminate — WebView2 Setup Failed").as_ptr(), MB_ICONERROR | MB_OK); }
                return false;
            }
        };

        let _ = unsafe {
            MessageBoxW(
                std::ptr::null_mut(),
                wide("The Microsoft WebView2 installer will now open.\n\n• Accept the UAC (Administrator) prompt when asked\n• The installer will show download and installation progress\n\nClick OK to launch the installer.").as_ptr(),
                wide("Fulminate — Install WebView2").as_ptr(),
                MB_ICONINFORMATION | MB_OK,
            )
        };

        let result = launch_installer_and_wait(&installer_path);
        drop(installer_guard);
        let _ = std::fs::remove_file(&installer_path);
        let _ = std::fs::remove_dir(installer_path.parent().unwrap());
        match result {
            Ok(()) => {
                let _ = unsafe {
                    MessageBoxW(
                        std::ptr::null_mut(),
                        wide("WebView2 installed successfully!\n\nThe app will now start.")
                            .as_ptr(),
                        wide("Fulminate — Ready").as_ptr(),
                        MB_ICONINFORMATION | MB_OK,
                    )
                };
                true
            }
            Err(e) => {
                let _ = unsafe {
                    MessageBoxW(
                        std::ptr::null_mut(),
                        wide(&format!("WebView2 installation did not complete within the expected time.\n\n{}\n\nIf the Microsoft installer is still running, please wait for it to finish and then launch the app again.", e)).as_ptr(),
                        wide("Fulminate — Installation Incomplete").as_ptr(),
                        MB_ICONERROR | MB_OK,
                    )
                };
                false
            }
        }
    }

    #[cfg(not(target_os = "windows"))]
    true
}
