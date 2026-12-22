use std::sync::{
    atomic::{AtomicBool, AtomicUsize, Ordering},
    Mutex,
};

use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, Manager, Wry,
};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};

use crate::sidecar_runtime::SidecarState;

const MAIN_WINDOW_LABEL: &str = "main";
const SPLASH_WINDOW_LABEL: &str = "splashscreen";
const TRAY_ID: &str = "fulminate-tray";
const OPEN_MENU_ID: &str = "open";
const STATUS_MENU_ID: &str = "status";
const QUIT_MENU_ID: &str = "quit";

pub struct TrayState {
    active_count: AtomicUsize,
    prompt_open: AtomicBool,
    quitting: AtomicBool,
    status_item: MenuItem<Wry>,
    status_text: Mutex<String>,
}

impl TrayState {
    fn new(status_item: MenuItem<Wry>) -> Self {
        Self {
            active_count: AtomicUsize::new(0),
            prompt_open: AtomicBool::new(false),
            quitting: AtomicBool::new(false),
            status_item,
            status_text: Mutex::new("Ready".to_string()),
        }
    }

    pub fn is_active(&self) -> bool {
        self.active_count.load(Ordering::Relaxed) > 0
    }
}

pub fn setup(app: &AppHandle) -> tauri::Result<()> {
    let open_item = MenuItem::with_id(app, OPEN_MENU_ID, "Open Fulminate", true, None::<&str>)?;
    let status_item = MenuItem::with_id(app, STATUS_MENU_ID, "Status: Ready", false, None::<&str>)?;
    let quit_item = MenuItem::with_id(app, QUIT_MENU_ID, "Quit Fulminate", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open_item, &status_item, &quit_item])?;

    app.manage(TrayState::new(status_item));

    TrayIconBuilder::with_id(TRAY_ID)
        .icon(
            app.default_window_icon()
                .expect("application icon is required for the system tray")
                .clone(),
        )
        .tooltip("Fulminate - Ready")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            OPEN_MENU_ID => show_main_window(app),
            QUIT_MENU_ID => request_quit(app),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if matches!(
                event,
                TrayIconEvent::Click {
                    button: MouseButton::Left,
                    button_state: MouseButtonState::Up,
                    ..
                } | TrayIconEvent::DoubleClick {
                    button: MouseButton::Left,
                    ..
                }
            ) {
                show_main_window(tray.app_handle());
            }
        })
        .build(app)?;

    Ok(())
}

pub fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(MAIN_WINDOW_LABEL) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    } else if let Some(window) = app.get_webview_window(SPLASH_WINDOW_LABEL) {
        let _ = window.show();
        let _ = window.set_focus();
    }
}

#[tauri::command]
pub fn hide_to_tray(app: AppHandle) -> Result<(), String> {
    let window = app
        .get_webview_window(MAIN_WINDOW_LABEL)
        .ok_or_else(|| "Fulminate window is not available.".to_string())?;
    window
        .hide()
        .map_err(|error| format!("Could not hide Fulminate to the system tray: {error}"))
}

#[tauri::command]
pub fn update_tray_activity(
    app: AppHandle,
    status: String,
    active_count: usize,
) -> Result<(), String> {
    let state = app
        .try_state::<TrayState>()
        .ok_or_else(|| "System tray state is not available.".to_string())?;
    let normalized = normalize_status(&status, active_count);

    state.active_count.store(active_count, Ordering::Relaxed);
    if let Ok(mut current) = state.status_text.lock() {
        if *current == normalized {
            return Ok(());
        }
        *current = normalized.clone();
    }

    state
        .status_item
        .set_text(format!("Status: {normalized}"))
        .map_err(|error| error.to_string())?;
    if let Some(tray) = app.tray_by_id(TRAY_ID) {
        tray.set_tooltip(Some(format!("Fulminate - {normalized}")))
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}

pub fn request_quit_from_window(app: &AppHandle) {
    request_quit(app);
}

fn request_quit(app: &AppHandle) {
    if app.try_state::<TrayState>().is_some_and(|state| state.quitting.load(Ordering::Acquire)) {
        return;
    }
    if is_active(app) {
        confirm_force_exit(
            app,
            "Fulminate is still running activities. Quit now and cancel them immediately?",
        );
    } else {
        force_exit(app);
    }
}

fn is_active(app: &AppHandle) -> bool {
    app.try_state::<TrayState>()
        .map(|state| state.is_active())
        .unwrap_or(false)
}

fn confirm_force_exit(app: &AppHandle, message: &str) {
    let Some(state) = app.try_state::<TrayState>() else {
        force_exit(app);
        return;
    };
    if state.prompt_open.swap(true, Ordering::AcqRel) {
        return;
    }

    let handle = app.clone();
    app.dialog()
        .message(message)
        .title("Quit Fulminate")
        .kind(MessageDialogKind::Warning)
        .buttons(MessageDialogButtons::OkCancelCustom(
            "Quit now".to_string(),
            "Keep running".to_string(),
        ))
        .show(move |confirmed| {
            if let Some(state) = handle.try_state::<TrayState>() {
                state.prompt_open.store(false, Ordering::Release);
            }
            if confirmed {
                force_exit(&handle);
            }
        });
}

fn force_exit(app: &AppHandle) {
    if let Some(state) = app.try_state::<TrayState>() {
        if state.quitting.swap(true, Ordering::AcqRel) { return; }
    }
    let _ = app.emit("desktop-shutdown-started", ());
    let handle = app.clone();
    std::thread::spawn(move || {
        if let Some(state) = handle.try_state::<SidecarState>() {
            if !state.stop() {
                if let Some(tray) = handle.try_state::<TrayState>() {
                    tray.quitting.store(false, Ordering::Release);
                }
                let _ = handle.emit("desktop-shutdown-cancelled", ());
                return;
            }
        }
        handle.exit(0);
    });
}

fn normalize_status(status: &str, active_count: usize) -> String {
    if active_count > 1 {
        return format!("{active_count} activities running");
    }

    match status.trim() {
        "Downloading" if active_count == 1 => "Downloading".to_string(),
        "Processing" if active_count == 1 => "Processing".to_string(),
        "Portal active" => "Portal active".to_string(),
        "Error" => "Error".to_string(),
        _ if active_count == 1 => "1 activity running".to_string(),
        _ => "Ready".to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::normalize_status;

    #[test]
    fn normalizes_idle_and_multiple_activity_labels() {
        assert_eq!(normalize_status("Processing", 0), "Ready");
        assert_eq!(normalize_status("Error", 0), "Error");
        assert_eq!(normalize_status("Portal active", 0), "Portal active");
        assert_eq!(normalize_status("Processing", 3), "3 activities running");
    }

    #[test]
    fn restricts_single_activity_labels() {
        assert_eq!(normalize_status("Downloading", 1), "Downloading");
        assert_eq!(
            normalize_status("sensitive detail", 1),
            "1 activity running"
        );
    }
}
