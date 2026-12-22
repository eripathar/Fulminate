mod storage_logging;
mod runtime_control;
mod autostart;
mod application_session;
#[cfg(windows)]
mod explorer;
mod mcp_approval_overlay;
mod python_runtime;
mod sidecar_runtime;
mod startup_shell;
mod tray;

use std::sync::atomic::{AtomicU8, Ordering};

use tauri::{Emitter, Manager, RunEvent, WindowEvent};

use mcp_approval_overlay::{McpApprovalOverlayState, MCP_APPROVAL_WINDOW_LABEL};
use sidecar_runtime::{
    append_startup_log, detect_packaged_root, launch_packaged_sidecar, log_window_page_load,
    SidecarRuntime, SidecarState, DEFAULT_SIDECAR_PORT,
};
use startup_shell::{
    build_initial_runtime, create_main_window, inject_runtime, notify_startup_failed,
    notify_startup_ready, notify_setup_complete, push_runtime_to_main_window, reveal_main_window,
};

const LAUNCH_WAITING: u8 = 0;
const LAUNCH_OPENING: u8 = 1;
const LAUNCH_CANCELLED: u8 = 2;

struct DuplicateLaunchState {
    decision: AtomicU8,
}

impl DuplicateLaunchState {
    fn new(waiting: bool) -> Self {
        Self {
            decision: AtomicU8::new(if waiting {
                LAUNCH_WAITING
            } else {
                LAUNCH_OPENING
            }),
        }
    }

    fn is_waiting(&self) -> bool {
        self.decision.load(Ordering::Acquire) == LAUNCH_WAITING
    }

    fn decide(&self, decision: u8) -> bool {
        self.decision
            .compare_exchange(
                LAUNCH_WAITING,
                decision,
                Ordering::AcqRel,
                Ordering::Acquire,
            )
            .is_ok()
    }
}

fn start_desktop_runtime(app: &tauri::AppHandle) -> tauri::Result<()> {
    tray::setup(app)?;
    let Some(state) = app.try_state::<SidecarState>() else {
        return Ok(());
    };
    let initial_runtime = state.runtime();

    if let Some(root) = initial_runtime.root.clone() {
        let app_handle = app.clone();
        std::thread::spawn(move || match launch_packaged_sidecar(&root) {
            Ok((child, runtime)) => {
                append_startup_log(
                    &runtime,
                    &format!(
                        "packaged root detected, sidecar {} pid {}",
                        runtime.base_url,
                        child.id()
                    ),
                );
                if let Some(state) = app_handle.try_state::<SidecarState>() {
                    state.set_runtime(runtime.clone());
                    state.set_child(child);
                }
                push_runtime_to_main_window(&app_handle, &runtime);
                crate::runtime_control::watch_backend(app_handle.clone());
            }
            Err(error) => {
                let runtime = SidecarRuntime {
                    base_url: String::new(),
                    bearer_token: String::new(),
                    port: DEFAULT_SIDECAR_PORT,
                    packaged: true,
                    ready: false,
                    root: Some(root.clone()),
                    startup_error: Some(error.clone()),
                };
                append_startup_log(&runtime, &format!("sidecar launch failed: {error}"));
                if let Some(state) = app_handle.try_state::<SidecarState>() {
                    state.set_runtime(runtime.clone());
                }
                push_runtime_to_main_window(&app_handle, &runtime);
            }
        });
    } else {
        let window = create_main_window(app)?;
        append_startup_log(&initial_runtime, "window ready http://127.0.0.1:5173/");
        push_runtime_to_main_window(app, &initial_runtime);
        let _ = window.show();
        let _ = window.set_focus();
        reveal_main_window(app);
    }
    Ok(())
}

#[tauri::command]
fn duplicate_launch_waiting(state: tauri::State<'_, DuplicateLaunchState>) -> bool {
    state.is_waiting()
}

#[tauri::command]
fn open_duplicate_launch(
    app: tauri::AppHandle,
    state: tauri::State<'_, DuplicateLaunchState>,
) -> Result<bool, String> {
    if !state.decide(LAUNCH_OPENING) {
        return Ok(false);
    }
    if let Err(error) = start_desktop_runtime(&app) {
        app.exit(1);
        return Err(error.to_string());
    }
    Ok(true)
}

#[tauri::command]
fn cancel_duplicate_launch(
    app: tauri::AppHandle,
    state: tauri::State<'_, DuplicateLaunchState>,
) -> bool {
    if !state.decide(LAUNCH_CANCELLED) {
        return false;
    }
    app.exit(0);
    true
}

#[tauri::command]
async fn focus_app(app: tauri::AppHandle) -> Result<(), String> {
    let Some(win) = app.get_webview_window("main") else {
        return Ok(());
    };
    let _ = win.unminimize();
    let _ = win.show();
    let _ = win.set_focus();

    #[cfg(target_os = "windows")]
    {
        use windows_sys::Win32::UI::WindowsAndMessaging::{
            FlashWindowEx, FLASHWINFO, FLASHW_TIMERNOFG, FLASHW_TRAY,
        };
        if let Ok(hwnd) = win.hwnd() {
            let mut info = FLASHWINFO {
                cbSize: std::mem::size_of::<FLASHWINFO>() as u32,
                hwnd: hwnd.0 as *mut std::ffi::c_void,
                dwFlags: FLASHW_TRAY | FLASHW_TIMERNOFG,
                uCount: 3,
                dwTimeout: 0,
            };
            unsafe { FlashWindowEx(&mut info) };
        }
    }

    Ok(())
}

/// File types the Windows shell runs or installs instead of opening as documents.
const BLOCKED_OPEN_EXTENSIONS: &[&str] = &[
    "appinstaller", "application", "appref-ms", "appx", "appxbundle", "bat", "chm", "cmd",
    "com", "cpl", "dll", "exe", "gadget", "hta", "inf", "jar", "js", "jse", "lnk", "msc",
    "msi", "msix", "msixbundle", "msp", "mst", "pif", "ps1", "psd1", "psm1", "reg", "scf",
    "scr", "settingcontent-ms", "sys", "url", "vb", "vbe", "vbs", "ws", "wsc", "wsf", "wsh",
];

/// True when opening this path could run a program rather than open a document.
/// Checks the name Windows actually uses: trailing dots/spaces are ignored and
/// alternate data stream names (`file.txt:stream`) are refused outright.
fn is_blocked_open_target(path: &std::path::Path) -> bool {
    let Some(name) = path.file_name() else { return false };
    let name = name.to_string_lossy();
    if name.contains(':') {
        return true;
    }
    let shell_name = name.trim_end_matches(|c| c == '.' || c == ' ');
    shell_name
        .rsplit_once('.')
        .is_some_and(|(_, ext)| BLOCKED_OPEN_EXTENSIONS.contains(&ext.to_ascii_lowercase().as_str()))
}

#[tauri::command]
async fn open_download_file(file_path: String) -> Result<(), String> {
    let path = std::path::Path::new(&file_path);
    if !path.exists() {
        return Err(format!("File does not exist: {}", file_path));
    }
    // Check the link target too, so a renamed link to a program is still refused.
    if is_blocked_open_target(path)
        || std::fs::canonicalize(path).is_ok_and(|target| is_blocked_open_target(&target))
    {
        return Err("Fulminate does not open program or script files. Use Show in folder instead.".to_string());
    }
    #[cfg(target_os = "windows")]
    {
        let _ = std::process::Command::new("explorer")
            .arg(path)
            .spawn()
            .map_err(|e| format!("Failed to open file: {}", e))?;
    }
    #[cfg(target_os = "macos")]
    {
        let _ = std::process::Command::new("open")
            .arg(path)
            .spawn()
            .map_err(|e| format!("Failed to open file: {}", e))?;
    }
    #[cfg(target_os = "linux")]
    {
        let _ = std::process::Command::new("xdg-open")
            .arg(path)
            .spawn()
            .map_err(|e| format!("Failed to open file: {}", e))?;
    }
    Ok(())
}

#[tauri::command]
async fn reveal_download_file(file_path: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let path = std::path::Path::new(&file_path);
        if path.is_file() {
            #[cfg(windows)]
            let selected = explorer::select_in_explorer(path);
            #[cfg(not(windows))]
            let selected = tauri_plugin_opener::reveal_item_in_dir(path).is_ok();
            if selected {
                return Ok(());
            }
        }
        let folder = path.parent().filter(|parent| parent.is_dir())
            .ok_or("The containing folder is unavailable.")?;
        tauri_plugin_opener::open_path(folder, None::<&str>)
            .map_err(|_| "Could not open the containing folder.".into())
    })
    .await
    .map_err(|_| "Could not open the containing folder.")?
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run(duplicate_launch: bool) {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_notification::init())
        .invoke_handler(tauri::generate_handler![
            notify_startup_ready,
            notify_startup_failed,
            notify_setup_complete,
            duplicate_launch_waiting,
            open_duplicate_launch,
            cancel_duplicate_launch,
            focus_app,
            open_download_file,
            reveal_download_file,
            mcp_approval_overlay::show_mcp_approval_overlay,
            mcp_approval_overlay::active_mcp_approval_run,
            mcp_approval_overlay::close_mcp_approval_overlay,
            mcp_approval_overlay::dismiss_mcp_approval_overlay,
            mcp_approval_overlay::log_mcp_approval_diagnostic,
            tray::hide_to_tray,
            tray::update_tray_activity,
            autostart::get_auto_start,
            autostart::set_auto_start,
            application_session::read_application_session,
            application_session::store_application_session,
            application_session::clear_application_session
        ])
        .setup(move |app| {
            let packaged_root = detect_packaged_root();
            let initial_runtime = build_initial_runtime(packaged_root.as_ref());
            let state = SidecarState::new(None, initial_runtime.clone());

            app.manage(state);
            app.manage(DuplicateLaunchState::new(duplicate_launch));
            app.manage(McpApprovalOverlayState::default());

            if !duplicate_launch {
                start_desktop_runtime(app.handle())?;
            }
            Ok(())
        })
        .on_page_load(|window, _payload| {
            let app_handle = window.app_handle();
            if window.label() == "main" || window.label() == MCP_APPROVAL_WINDOW_LABEL {
                if let Some(state) = app_handle.try_state::<SidecarState>() {
                    inject_runtime(window, &state.runtime());
                }
            }
            log_window_page_load(&app_handle, window.label());
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| match event {
        RunEvent::WindowEvent { label, event, .. } => {
            if label == "main" {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    tray::request_quit_from_window(app_handle);
                }
            } else if label == MCP_APPROVAL_WINDOW_LABEL {
                if let WindowEvent::CloseRequested { .. } = event {
                    if let Some(state) = app_handle.try_state::<McpApprovalOverlayState>() {
                        state.dismiss_active();
                    }
                    let _ = app_handle.emit("mcp-approval-overlay-closed", ());
                }
            }
        }
        RunEvent::ExitRequested { api, .. } => {
            if let Some(state) = app_handle.try_state::<SidecarState>() {
                if !state.stop() { api.prevent_exit(); }
            }
        }
        _ => {}
    });
}

#[cfg(test)]
mod tests {
    use super::{is_blocked_open_target, DuplicateLaunchState, LAUNCH_CANCELLED, LAUNCH_OPENING};
    use std::path::Path;

    #[test]
    fn open_allows_documents_anywhere_and_refuses_programs() {
        for allowed in [r"C:\Users\a\Documents\GSTR2B.xlsx", r"Z:\clients\2025-26\reco.PDF",
            r"\\office-nas\share\returns.json", r"D:\Exports\report", r"C:\"] {
            assert!(!is_blocked_open_target(Path::new(allowed)), "{allowed}");
        }
        for blocked in [r"C:\x\setup.exe", r"Z:\x\run.BAT", r"\\nas\s\x.ps1", r"C:\x\evil.exe.",
            r"C:\x\evil.exe . ", r"C:\x\note.txt:hidden", r"C:\x\shortcut.lnk", r"\\?\C:\x\a.cmd"] {
            assert!(is_blocked_open_target(Path::new(blocked)), "{blocked}");
        }
    }

    #[test]
    fn duplicate_launch_accepts_only_one_decision() {
        let state = DuplicateLaunchState::new(true);

        assert!(state.is_waiting());
        assert!(state.decide(LAUNCH_OPENING));
        assert!(!state.decide(LAUNCH_CANCELLED));
        assert!(!state.is_waiting());
    }

    #[test]
    fn ordinary_launch_starts_in_opening_state() {
        let state = DuplicateLaunchState::new(false);

        assert!(!state.is_waiting());
        assert!(!state.decide(LAUNCH_CANCELLED));
    }
}
