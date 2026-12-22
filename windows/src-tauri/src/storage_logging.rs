//! Bootstrap logs stay bounded in memory until an approved storage root exists.
use std::collections::{HashMap, VecDeque};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Mutex, OnceLock};

pub fn log_directory(root: &Path) -> Option<PathBuf> {
    static PATHS: OnceLock<Mutex<HashMap<PathBuf, Option<PathBuf>>>> = OnceLock::new();
    let mut paths = PATHS.get_or_init(|| Mutex::new(HashMap::new())).lock().ok()?;
    paths.entry(root.to_path_buf()).or_insert_with(|| {
        let python = root.join("python").join("python.exe");
        if !python.is_file() { return None; }
        let mut command = Command::new(python);
        command.args(["-m", "Application.storage_launcher"]).arg(root)
            .current_dir(root).env("PYTHONPATH", root);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }
        let output = command.output().ok()?;
        if !output.status.success() { return None; }
        let text = String::from_utf8(output.stdout).ok()?;
        let path = PathBuf::from(text.trim());
        if path.is_absolute() && path.is_dir() { Some(path) } else { None }
    }).clone()
}

pub fn buffer(message: &str) {
    static BUFFER: OnceLock<Mutex<VecDeque<String>>> = OnceLock::new();
    if let Ok(mut entries) = BUFFER.get_or_init(|| Mutex::new(VecDeque::new())).lock() {
        if entries.len() == 64 { entries.pop_front(); }
        let lower = message.to_lowercase();
        entries.push_back(if ["token", "password", "cookie", "credential"].iter().any(|word| lower.contains(word)) {
            "Startup diagnostic omitted".to_string()
        } else { message.chars().take(512).collect() });
    }
}

/// A non-secret process-lifetime readiness signal lets package verification
/// observe the existing frontend-ready callback without writing bootstrap logs.
pub fn signal_frontend_ready() {
    #[cfg(windows)]
    {
        use windows_sys::Win32::System::Threading::{CreateEventW, SetEvent};
        static EVENT: OnceLock<usize> = OnceLock::new();
        let handle = *EVENT.get_or_init(|| {
            let name: Vec<u16> = format!("Local\\Fulminate.StartupReady.{}", std::process::id())
                .encode_utf16().chain(Some(0)).collect();
            unsafe { CreateEventW(std::ptr::null(), 1, 0, name.as_ptr()) as usize }
        });
        if handle != 0 { unsafe { SetEvent(handle as _); } }
    }
}
