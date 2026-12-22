#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[path = "../../src-tauri/src/webview2_setup.rs"]
mod webview2_setup;

use serde_json::{json, Value};
use std::io::{self, BufRead, BufReader, Read};
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, State};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const SETUP_EVENT: &str = "setup";
const EXIT_CHECK_INTERVAL: Duration = Duration::from_millis(100);

#[derive(Default)]
enum Setup {
    #[default]
    Idle,
    Running {
        child: Child,
        stopping: bool,
    },
    Ready,
}

impl Setup {
    fn request_stop(&mut self) -> io::Result<()> {
        if let Self::Running { child, stopping } = self {
            if !*stopping && child.try_wait()?.is_none() {
                child.kill()?;
                *stopping = true;
            }
        }
        Ok(())
    }
}

fn portable_root() -> Result<PathBuf, String> {
    let executable = std::env::current_exe().map_err(|error| error.to_string())?;
    executable
        .parent()
        .map(PathBuf::from)
        .ok_or_else(|| "Could not find the portable folder.".into())
}

fn log_event(message: &str) -> Value {
    json!({ "type": "log", "message": message })
}

fn read_records(stream: impl Read, mut accept: impl FnMut(&str)) -> io::Result<()> {
    let mut stream = BufReader::new(stream);
    let mut record = Vec::new();
    while stream.read_until(b'\n', &mut record)? > 0 {
        let text = String::from_utf8_lossy(&record);
        accept(text.trim_end_matches(['\r', '\n']));
        record.clear();
    }
    Ok(())
}

fn read_setup_output(
    stream: impl Read,
    mut publish: impl FnMut(Value),
) -> io::Result<Option<Value>> {
    let mut result = None;
    read_records(stream, |record| {
        let event = serde_json::from_str::<Value>(record)
            .ok()
            .filter(|event| event["message"].is_string());
        match event.as_ref().and_then(|event| event["type"].as_str()) {
            Some("complete" | "failed") => result = event,
            Some("stage" | "log") => publish(event.expect("event kind was validated")),
            _ => publish(log_event(record)),
        }
    })?;
    Ok(result)
}

fn setup_result(stopping: bool, successful_exit: bool, reported: Option<Value>) -> Value {
    if stopping {
        return json!({"type": "cancelled", "message": "Setup cancelled. You can retry."});
    }
    reported
        .filter(|result| result["type"] == "failed" || successful_exit)
        .unwrap_or_else(|| {
            json!({
                "type": "failed",
                "message": "Setup ended unexpectedly. See the setup log and retry.",
            })
        })
}

fn wait_for_exit(setup: &Mutex<Setup>) -> io::Result<ExitStatus> {
    loop {
        let result = {
            let mut state = setup
                .lock()
                .map_err(|_| io::Error::other("Setup process state is unavailable."))?;
            let Setup::Running { child, .. } = &mut *state else {
                return Err(io::Error::other("No setup process is running."));
            };
            child.try_wait()?
        };
        if let Some(status) = result {
            return Ok(status);
        }
        thread::sleep(EXIT_CHECK_INTERVAL);
    }
}

fn supervise(app: AppHandle, stdout: impl Read + Send, stderr: impl Read + Send) {
    let setup = app.state::<Mutex<Setup>>();
    let (exit, report) = thread::scope(|scope| {
        let stdout = scope.spawn(|| {
            read_setup_output(stdout, |event| {
                let _ = app.emit(SETUP_EVENT, event);
            })
        });
        let stderr = scope.spawn(|| {
            read_records(stderr, |record| {
                let _ = app.emit(SETUP_EVENT, log_event(record));
            })
        });
        let exit = wait_for_exit(&setup);
        let report = stdout.join().ok().and_then(Result::ok).flatten();
        let _ = stderr.join();
        (exit, report)
    });
    if let Ok(mut state) = setup.lock() {
        let stopping = matches!(*state, Setup::Running { stopping: true, .. });
        let event = setup_result(stopping, exit.is_ok_and(|status| status.success()), report);
        *state = if event["type"] == "complete" {
            Setup::Ready
        } else {
            Setup::Idle
        };
        let _ = app.emit(SETUP_EVENT, event);
    };
}

#[tauri::command]
fn start_setup(app: AppHandle, setup: State<'_, Mutex<Setup>>) -> Result<(), String> {
    let root = portable_root()?;
    let powershell = webview2_setup::system_powershell().ok_or("Could not find Windows.")?;
    let mut state = setup.lock().map_err(|error| error.to_string())?;
    if matches!(*state, Setup::Running { .. }) {
        return Err("Setup is already running.".into());
    }
    *state = Setup::Idle;
    let mut child = Command::new(powershell)
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
        ])
        .arg(root.join("runtime-setup").join("runtime-setup.ps1"))
        .args(["-OutputMode", "Json"])
        .current_dir(&root)
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|error| format!("Could not start setup: {error}"))?;

    let stdout = child.stdout.take().expect("setup stdout is piped");
    let stderr = child.stderr.take().expect("setup stderr is piped");
    *state = Setup::Running {
        child,
        stopping: false,
    };
    thread::spawn(move || supervise(app, stdout, stderr));
    Ok(())
}

#[tauri::command]
fn cancel_setup(setup: State<'_, Mutex<Setup>>) -> Result<(), String> {
    setup
        .lock()
        .map_err(|error| error.to_string())?
        .request_stop()
        .map_err(|error| format!("Could not cancel setup: {error}"))
}

#[tauri::command]
fn open_fulminate(app: AppHandle, setup: State<'_, Mutex<Setup>>) -> Result<(), String> {
    let root = portable_root()?;
    let state = setup.lock().map_err(|error| error.to_string())?;
    if !matches!(*state, Setup::Ready) {
        return Err("Complete setup before opening Fulminate.".into());
    }
    Command::new(root.join("Fulminate.exe"))
        .current_dir(&root)
        .spawn()
        .map_err(|error| format!("Could not open Fulminate: {error}"))?;
    drop(state);
    app.exit(0);
    Ok(())
}

#[tauri::command]
fn close_setup(app: AppHandle) {
    app.exit(0);
}

fn main() {
    if !webview2_setup::ensure_webview2() {
        std::process::exit(1);
    }
    tauri::Builder::default()
        .manage(Mutex::new(Setup::Idle))
        .invoke_handler(tauri::generate_handler![
            start_setup,
            cancel_setup,
            open_fulminate,
            close_setup
        ])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                let setup = window.state::<Mutex<Setup>>();
                if let Ok(mut state) = setup.lock() {
                    if matches!(*state, Setup::Running { .. }) {
                        api.prevent_close();
                        let _ = state.request_stop();
                    }
                };
            }
        })
        .run(tauri::generate_context!())
        .expect("could not run Fulminate setup");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_progress_and_diagnostics_are_streamed() {
        let input = [
            r#"{"type":"stage","stage":"check","message":"Checking"}"#,
            "plain diagnostic",
            r#"{"type":"complete","message":"Ready"}"#,
            r#"{"type":"log","message":"Cleanup"}"#,
        ]
        .join("\r\n");
        let mut streamed = Vec::new();
        let terminal = read_setup_output(input.as_bytes(), |event| streamed.push(event)).unwrap();
        assert_eq!(streamed.len(), 3);
        assert_eq!(streamed[0]["stage"], "check");
        assert_eq!(streamed[1], log_event("plain diagnostic"));
        assert_eq!(streamed[2], log_event("Cleanup"));
        assert_eq!(terminal.unwrap()["type"], "complete");
    }

    #[test]
    fn launcher_opens_only_after_verified_success() {
        let complete = Some(json!({"type": "complete", "message": "Ready"}));
        let failed = Some(json!({"type": "failed", "message": "Download failed"}));
        assert_eq!(
            setup_result(false, true, complete.clone())["type"],
            "complete"
        );
        assert_eq!(
            setup_result(false, false, complete.clone())["type"],
            "failed"
        );
        assert_eq!(setup_result(true, true, complete)["type"], "cancelled");
        assert_eq!(setup_result(false, true, None)["type"], "failed");
        assert_eq!(
            setup_result(false, false, failed)["message"],
            "Download failed"
        );
    }

    #[test]
    fn cancelling_reaps_the_owned_process() {
        let child = Command::new(webview2_setup::system_powershell().unwrap())
            .args([
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Start-Sleep -Seconds 30",
            ])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .unwrap();
        let mut setup = Setup::Running {
            child,
            stopping: false,
        };
        setup.request_stop().unwrap();
        setup.request_stop().unwrap();
        assert!(matches!(setup, Setup::Running { stopping: true, .. }));
        assert!(!wait_for_exit(&Mutex::new(setup)).unwrap().success());
    }
}
