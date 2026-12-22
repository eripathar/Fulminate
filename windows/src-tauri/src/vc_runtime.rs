#[cfg(target_os = "windows")]
use std::ffi::OsStr;
#[cfg(target_os = "windows")]
use std::os::windows::ffi::OsStrExt;
#[cfg(target_os = "windows")]
use std::os::windows::ffi::OsStringExt;
#[cfg(target_os = "windows")]
use windows_sys::Win32::Foundation::FreeLibrary;
#[cfg(target_os = "windows")]
use windows_sys::Win32::Storage::FileSystem::{
    GetFileVersionInfoSizeW, GetFileVersionInfoW, VerQueryValueW, VS_FIXEDFILEINFO,
};
#[cfg(target_os = "windows")]
use windows_sys::Win32::System::LibraryLoader::{
    GetModuleFileNameW, LoadLibraryExW, LOAD_LIBRARY_SEARCH_SYSTEM32,
};
#[cfg(target_os = "windows")]
use windows_sys::Win32::System::SystemInformation::GetSystemDirectoryW;
#[cfg(target_os = "windows")]
use windows_sys::Win32::UI::Shell::ShellExecuteW;
#[cfg(target_os = "windows")]
use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};
#[cfg(target_os = "windows")]
use winreg::enums::{HKEY_LOCAL_MACHINE, KEY_READ, KEY_WOW64_64KEY};
#[cfg(target_os = "windows")]
use winreg::RegKey;

const EXTERNAL_RUNTIME_MARKER: &str = "vc-runtime-external.marker";
const VC_REDIST_DOCUMENTATION_URL: &str =
    "https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/";
const RUNTIME_REGISTRY_KEY: &str = "SOFTWARE\\Microsoft\\VisualStudio\\14.0\\VC\\Runtimes\\x64";

#[cfg(target_os = "windows")]
fn wide(value: &str) -> Vec<u16> {
    OsStr::new(value).encode_wide().chain(Some(0)).collect()
}

#[cfg(target_os = "windows")]
fn module_file_version(handle: windows_sys::Win32::Foundation::HMODULE) -> Option<Vec<u32>> {
    let mut path = vec![0u16; 32768];
    let length = unsafe { GetModuleFileNameW(handle, path.as_mut_ptr(), path.len() as u32) };
    if length == 0 || length as usize >= path.len() {
        return None;
    }
    path.truncate(length as usize);
    let loaded_path = std::path::PathBuf::from(std::ffi::OsString::from_wide(&path));
    let loaded_directory = loaded_path.parent()?.to_string_lossy();

    let mut system_directory = vec![0u16; 32768];
    let system_directory_length = unsafe {
        GetSystemDirectoryW(system_directory.as_mut_ptr(), system_directory.len() as u32)
    };
    if system_directory_length == 0 || system_directory_length as usize >= system_directory.len() {
        return None;
    }
    let system_directory =
        std::ffi::OsString::from_wide(&system_directory[..system_directory_length as usize]);
    if !loaded_directory.eq_ignore_ascii_case(&system_directory.to_string_lossy()) {
        return None;
    }

    path.push(0);

    let mut ignored = 0u32;
    let size = unsafe { GetFileVersionInfoSizeW(path.as_ptr(), &mut ignored) };
    if size == 0 {
        return None;
    }
    let mut version_data = vec![0u8; size as usize];
    if unsafe { GetFileVersionInfoW(path.as_ptr(), 0, size, version_data.as_mut_ptr().cast()) } == 0
    {
        return None;
    }
    let root = wide("\\");
    let mut info = std::ptr::null_mut();
    let mut info_length = 0u32;
    if unsafe {
        VerQueryValueW(
            version_data.as_ptr().cast(),
            root.as_ptr(),
            &mut info,
            &mut info_length,
        )
    } == 0
        || info.is_null()
        || info_length < std::mem::size_of::<VS_FIXEDFILEINFO>() as u32
    {
        return None;
    }
    let info = unsafe { &*info.cast::<VS_FIXEDFILEINFO>() };
    if info.dwSignature != 0xFEEF04BD {
        return None;
    }
    Some(vec![
        info.dwFileVersionMS >> 16,
        info.dwFileVersionMS & 0xFFFF,
        info.dwFileVersionLS >> 16,
        info.dwFileVersionLS & 0xFFFF,
    ])
}

#[cfg(target_os = "windows")]
fn runtime_dlls_compatible(minimum: &[u32]) -> bool {
    for dll in [
        "CONCRT140.dll",
        "MSVCP140.dll",
        "MSVCP140_1.dll",
        "MSVCP140_2.dll",
        "MSVCP140_ATOMIC_WAIT.dll",
        "MSVCP140_CODECVT_IDS.dll",
        "VCRUNTIME140.dll",
        "VCRUNTIME140_1.dll",
    ] {
        let name = wide(dll);
        // Restrict resolution to System32 so a same-named application DLL cannot
        // make a missing or unusable system redistributable appear present.
        let handle = unsafe {
            LoadLibraryExW(
                name.as_ptr(),
                std::ptr::null_mut(),
                LOAD_LIBRARY_SEARCH_SYSTEM32,
            )
        };
        if handle.is_null() {
            return false;
        }
        let compatible =
            module_file_version(handle).is_some_and(|version| version.as_slice() >= minimum);
        unsafe { FreeLibrary(handle) };
        if !compatible {
            return false;
        }
    }
    true
}

#[cfg(target_os = "windows")]
fn required_minimum(root: &std::path::Path) -> Option<Vec<u32>> {
    let contents = std::fs::read_to_string(root.join(EXTERNAL_RUNTIME_MARKER)).ok()?;
    let mut schema = None;
    let mut minimum = None;
    for line in contents.lines() {
        if let Some(value) = line.strip_prefix("schema_version=") {
            schema = Some(value.trim());
        } else if let Some(value) = line.strip_prefix("minimum_version=") {
            minimum = Some(value.trim());
        }
    }
    if schema != Some("1") {
        return None;
    }
    parse_four_part_version(minimum?)
}

fn parse_four_part_version(value: &str) -> Option<Vec<u32>> {
    let value = value.strip_prefix('v').unwrap_or(value);
    let parts: Vec<u32> = value
        .split('.')
        .map(str::parse)
        .collect::<Result<_, _>>()
        .ok()?;
    (parts.len() == 4).then_some(parts)
}

#[cfg(target_os = "windows")]
fn installed_runtime_meets(minimum: &[u32]) -> bool {
    let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
    let Ok(key) = hklm.open_subkey_with_flags(RUNTIME_REGISTRY_KEY, KEY_READ | KEY_WOW64_64KEY)
    else {
        return false;
    };
    let installed: u32 = key.get_value("Installed").unwrap_or_default();
    let version: String = key.get_value("Version").unwrap_or_default();
    if installed != 1 {
        return false;
    }
    let Some(parts) = version
        .trim_start_matches('v')
        .split('.')
        .map(str::parse::<u32>)
        .collect::<Result<Vec<_>, _>>()
        .ok()
    else {
        return false;
    };
    parts.len() == 4 && parts.as_slice() >= minimum
}

#[cfg(target_os = "windows")]
pub fn ensure_external_runtime(root: &std::path::Path) -> bool {
    if !root.join(EXTERNAL_RUNTIME_MARKER).is_file() {
        return true;
    }
    let valid = required_minimum(root).is_some_and(|minimum| {
        installed_runtime_meets(&minimum) && runtime_dlls_compatible(&minimum)
    });
    if valid {
        return true;
    }

    let message = wide(
        "Fulminate needs the Microsoft Visual C++ 2015-2022 x64 Redistributable to run. The Microsoft download page will open; install it, then start Fulminate again.",
    );
    let title = wide("Microsoft Visual C++ runtime required");
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            message.as_ptr(),
            title.as_ptr(),
            MB_OK | MB_ICONERROR,
        );
        let operation = wide("open");
        let url = wide(VC_REDIST_DOCUMENTATION_URL);
        ShellExecuteW(
            std::ptr::null_mut(),
            operation.as_ptr(),
            url.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            1,
        );
    }
    false
}

#[cfg(not(target_os = "windows"))]
pub fn ensure_external_runtime(_root: &std::path::Path) -> bool {
    true
}

#[cfg(test)]
mod tests {
    use super::parse_four_part_version;

    #[test]
    fn parses_four_part_marker_versions() {
        assert_eq!(
            parse_four_part_version("14.40.33810.0"),
            Some(vec![14, 40, 33810, 0])
        );
        assert_eq!(
            parse_four_part_version("v14.40.33810.0"),
            Some(vec![14, 40, 33810, 0])
        );
    }

    #[test]
    fn rejects_malformed_or_overflowing_marker_versions() {
        assert_eq!(parse_four_part_version("14.40.33810"), None);
        assert_eq!(parse_four_part_version("14.40.nope.0"), None);
        assert_eq!(parse_four_part_version("14.40.33810.4294967296"), None);
    }
}
