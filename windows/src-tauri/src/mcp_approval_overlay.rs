use std::collections::HashSet;
use std::sync::Mutex;

use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};

use crate::sidecar_runtime::SidecarState;
use crate::startup_shell::inject_runtime;

pub const MCP_APPROVAL_WINDOW_LABEL: &str = "mcp-approval";

#[derive(Default)]
struct OverlaySession {
    active_run: String,
    active_purpose: String,
    dismissed_runs: HashSet<String>,
}

#[derive(Default)]
pub struct McpApprovalOverlayState {
    session: Mutex<OverlaySession>,
}

fn valid_task_id(task_id: &str) -> bool {
    task_id.len() == 36
        && task_id.starts_with("task_")
        && task_id[4..].bytes().all(|value| value.is_ascii_hexdigit())
}

#[tauri::command]
pub async fn show_mcp_approval_overlay(
    app: tauri::AppHandle,
    state: tauri::State<'_, McpApprovalOverlayState>,
    task_id: String,
    purpose: String,
) -> Result<bool, String> {
    if !valid_task_id(&task_id) || !matches!(purpose.as_str(), "approval" | "purchase_register") {
        return Err("Invalid Task identifier.".to_string());
    }

    let mut session = state
        .session
        .lock()
        .map_err(|_| "Approval overlay state is unavailable.")?;
    let request_key = format!("{task_id}:{purpose}");
    if session.dismissed_runs.contains(&request_key) {
        return Ok(false);
    }
    if let Some(window) = app.get_webview_window(MCP_APPROVAL_WINDOW_LABEL) {
        if session.active_run == task_id && session.active_purpose == purpose {
            let _ = window.show();
            let _ = window.set_focus();
            return Ok(true);
        }
        return Ok(false);
    }

    session.active_run = task_id;
    session.active_purpose = purpose;
    drop(session);

    let window = WebviewWindowBuilder::new(
        &app,
        MCP_APPROVAL_WINDOW_LABEL,
        // The main entry is already proven in packaged builds. Its query selects
        // the approval-only renderer without a second WebView entry navigation.
        WebviewUrl::App("index.html?window=mcp-approval".into()),
    )
    .title("Fulminate approval")
    .inner_size(700.0, 420.0)
    .min_inner_size(620.0, 360.0)
    .resizable(true)
    .decorations(false)
    .always_on_top(true)
    .skip_taskbar(false)
    .center()
    .build()
    .map_err(|error| error.to_string())?;

    if let Some(runtime) = app.try_state::<SidecarState>() {
        inject_runtime(window.as_ref(), &runtime.runtime());
    }
    let _ = window.show();
    let _ = window.set_focus();
    Ok(true)
}

#[tauri::command]
pub fn active_mcp_approval_run(
    state: tauri::State<'_, McpApprovalOverlayState>,
) -> Result<String, String> {
    let session = state
        .session
        .lock()
        .map_err(|_| "Approval overlay state is unavailable.")?;
    Ok(session.active_run.clone())
}

#[tauri::command]
pub fn close_mcp_approval_overlay(
    app: tauri::AppHandle,
    state: tauri::State<'_, McpApprovalOverlayState>,
    task_id: String,
) -> Result<(), String> {
    let mut session = state
        .session
        .lock()
        .map_err(|_| "Approval overlay state is unavailable.")?;
    if session.active_run == task_id {
        let purpose = std::mem::take(&mut session.active_purpose);
        session.dismissed_runs.insert(format!("{task_id}:{purpose}"));
        session.active_run.clear();
    }
    drop(session);
    if let Some(window) = app.get_webview_window(MCP_APPROVAL_WINDOW_LABEL) {
        let _ = window.close();
    }
    Ok(())
}

#[tauri::command]
pub fn dismiss_mcp_approval_overlay(
    app: tauri::AppHandle,
    state: tauri::State<'_, McpApprovalOverlayState>,
) -> Result<(), String> {
    state.dismiss_active();
    if let Some(window) = app.get_webview_window(MCP_APPROVAL_WINDOW_LABEL) {
        let _ = window.close();
    }
    Ok(())
}

#[tauri::command]
pub fn log_mcp_approval_diagnostic(
    app: tauri::AppHandle,
    event: String,
    detail: String,
) -> Result<(), String> {
    let event = event
        .chars()
        .filter(|value| value.is_ascii_alphanumeric() || *value == '-' || *value == '_')
        .take(48)
        .collect::<String>();
    let detail = detail
        .chars()
        .filter(|value| value.is_ascii_graphic() || *value == ' ')
        .take(160)
        .collect::<String>();
    if event.is_empty() {
        return Err("Invalid approval diagnostic event.".to_string());
    }
    if let Some(runtime) = app.try_state::<SidecarState>() {
        let runtime = runtime.runtime();
        if runtime.packaged {
            crate::sidecar_runtime::append_startup_log(
                &runtime,
                &format!("mcp approval {event}: {detail}"),
            );
        }
    }
    Ok(())
}

impl McpApprovalOverlayState {
    pub fn dismiss_active(&self) {
        if let Ok(mut session) = self.session.lock() {
            let task_id = std::mem::take(&mut session.active_run);
            let purpose = std::mem::take(&mut session.active_purpose);
            if !task_id.is_empty() {
                session.dismissed_runs.insert(format!("{task_id}:{purpose}"));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::valid_task_id;

    #[test]
    fn accepts_only_public_task_ids() {
        assert!(valid_task_id(&format!("task_{}", "a".repeat(32))));
        assert!(!valid_task_id("task_not-valid"));
    }
}
