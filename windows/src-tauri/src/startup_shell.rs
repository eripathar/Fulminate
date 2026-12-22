use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};

use crate::sidecar_runtime::{
    append_startup_log, default_runtime, SidecarRuntime, SidecarState, DEFAULT_SIDECAR_PORT,
};

const MAIN_WINDOW_LABEL: &str = "main";
const SPLASH_WINDOW_LABEL: &str = "splashscreen";

pub fn build_initial_runtime(packaged_root: Option<&std::path::PathBuf>) -> SidecarRuntime {
    match packaged_root {
        Some(root) => SidecarRuntime {
            base_url: String::new(),
            bearer_token: String::new(),
            port: DEFAULT_SIDECAR_PORT,
            packaged: true,
            ready: false,
            root: Some(root.to_path_buf()),
            startup_error: None,
        },
        None => default_runtime(),
    }
}

pub fn create_main_window(app: &tauri::AppHandle) -> tauri::Result<tauri::WebviewWindow> {
    if let Some(window) = app.get_webview_window(MAIN_WINDOW_LABEL) {
        return Ok(window);
    }

    WebviewWindowBuilder::new(app, MAIN_WINDOW_LABEL, WebviewUrl::App("index.html".into()))
        .title("Fulminate")
        .visible(false)
        .center()
        .inner_size(520.0, 400.0)
        .min_inner_size(520.0, 400.0)
        .maximized(true)
        .resizable(true)
        .zoom_hotkeys_enabled(true)
        .build()
}

#[tauri::command]
pub fn notify_setup_complete(window: tauri::WebviewWindow) -> Result<(), String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("This command is only available in the main window.".into());
    }
    Ok(())
}

pub fn inject_runtime(window: &tauri::Webview, runtime: &SidecarRuntime) {
    let base_url = serde_json::to_string(&runtime.base_url).unwrap_or_else(|_| "\"\"".to_string());
    let bearer_token =
        serde_json::to_string(&runtime.bearer_token).unwrap_or_else(|_| "\"\"".to_string());
    let startup_error =
        serde_json::to_string(&runtime.startup_error).unwrap_or_else(|_| "null".to_string());
    let script = format!(
        "window.__FULMINATE_NATIVE__ = Object.freeze({{ sidecarUrl: {base_url}, sidecarToken: {bearer_token}, sidecarPort: {}, packaged: {}, ready: {}, startupError: {startup_error} }}); window.dispatchEvent(new CustomEvent('fulminate:native-runtime', {{ detail: window.__FULMINATE_NATIVE__ }}));",
        runtime.port, runtime.packaged, runtime.ready
    );
    let _ = window.eval(&script);
    if runtime.packaged {
        append_startup_log(
            runtime,
            &format!(
                "native runtime injected window={} ready={}",
                window.label(),
                runtime.ready
            ),
        );
    }
}

pub fn push_runtime_to_main_window(app: &tauri::AppHandle, runtime: &SidecarRuntime) {
    let window = match create_main_window(app) {
        Ok(window) => window,
        Err(error) => {
            append_startup_log(runtime, &format!("main window creation failed: {error}"));
            return;
        }
    };
    inject_runtime(window.as_ref(), runtime);
}

pub fn reveal_main_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window(MAIN_WINDOW_LABEL) {
        let _ = window.show();
        let _ = window.set_focus();
    }
    if let Some(window) = app.get_webview_window(SPLASH_WINDOW_LABEL) {
        let _ = window.close();
    }
}

#[tauri::command]
pub fn notify_startup_ready(app: tauri::AppHandle) {
    if let Some(state) = app.try_state::<SidecarState>() {
        crate::storage_logging::signal_frontend_ready();
        append_startup_log(&state.runtime(), "frontend signalled startup ready");
    }
    reveal_main_window(&app);
}

#[tauri::command]
pub fn notify_startup_failed(app: tauri::AppHandle) {
    if let Some(state) = app.try_state::<SidecarState>() {
        append_startup_log(&state.runtime(), "frontend signalled startup failed");
    }
    reveal_main_window(&app);
}
