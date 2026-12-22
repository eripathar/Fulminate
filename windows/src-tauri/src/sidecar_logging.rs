use std::fs::OpenOptions;
use std::io::Write;
use std::path::{Path, PathBuf};

use tauri::Manager;

use crate::sidecar_runtime::{SidecarRuntime, SidecarState};

pub fn stdout_log_path(root: &Path) -> PathBuf {
    root.join(format!("sidecar.{}.stdout.log", std::process::id()))
}

pub fn stderr_log_path(root: &Path) -> PathBuf {
    root.join(format!("sidecar.{}.stderr.log", std::process::id()))
}

pub fn prepare_log_file(path: &Path) -> Result<std::fs::File, String> {
    OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(path)
        .map_err(|error| format!("Failed to open {}: {error}", path.display()))
}

pub fn append_startup_log(runtime: &SidecarRuntime, message: &str) {
    let Some(root) = runtime.root.as_ref() else {
        return;
    };
    let path = root.join("startup.log");
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(file, "{message}");
    }
}

pub fn log_window_page_load(app: &tauri::AppHandle, label: &str) {
    let Some(state) = app.try_state::<SidecarState>() else {
        return;
    };
    let runtime = state.runtime();
    if !runtime.packaged {
        return;
    }
    if let Some(window) = app.get_webview_window(label) {
        if let Ok(url) = window.url() {
            append_startup_log(&runtime, &format!("page loaded {url}"));
        }
    }
}
