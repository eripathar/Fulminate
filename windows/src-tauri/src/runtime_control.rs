//! Private local runtime control; never attach based on public /health alone.
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::Path;
use std::process::Child;
use std::time::Duration;

fn request(port: u16, token: &str, method: &str, path: &str, generation: &str) -> Option<serde_json::Value> {
    let mut stream = TcpStream::connect_timeout(
        &format!("127.0.0.1:{port}").parse().ok()?, Duration::from_secs(1),
    ).ok()?;
    stream.set_read_timeout(Some(Duration::from_secs(2))).ok()?;
    stream.set_write_timeout(Some(Duration::from_secs(2))).ok()?;
    let message = format!("{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {token}\r\nX-Fulminate-Runtime-Generation: {generation}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
    stream.write_all(message.as_bytes()).ok()?;
    let mut bytes = Vec::new();
    stream.take(8192).read_to_end(&mut bytes).ok()?;
    let response = String::from_utf8(bytes).ok()?;
    if !response.starts_with("HTTP/1.1 200") { return None; }
    serde_json::from_str(response.split_once("\r\n\r\n")?.1).ok()
}

pub enum WaitOwnedResult { Ready, Exited, StatusUnavailable }

pub fn wait_owned(port: u16, token: &str, child: &mut Child) -> WaitOwnedResult {
    loop {
        match child.try_wait() {
            Ok(Some(_)) => return WaitOwnedResult::Exited,
            Err(_) => return WaitOwnedResult::StatusUnavailable,
            Ok(None) => {}
        }
        if let Some(response) = request(port, token, "GET", "/internal/runtime/ready", "") {
            if response["ready"] == true && response["pid"].as_u64() == Some(child.id() as u64) {
                return WaitOwnedResult::Ready;
            }
        }
        // Confirmation prompts and slow first runs must not be killed by a timer.
        std::thread::sleep(Duration::from_millis(200));
    }
}

pub enum StopOwnedResult { Stopped, Waiting, NotAccepted }

pub fn stop_owned(root: &Path, child: &mut Child) -> StopOwnedResult {
    if matches!(child.try_wait(), Ok(Some(_))) { return StopOwnedResult::Stopped; }
    let Some(owner) = std::fs::read(root.join(".fulminate-owner.json")).ok()
        .and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok()) else { return StopOwnedResult::NotAccepted; };
    if owner["pid"].as_u64() != Some(child.id() as u64) { return StopOwnedResult::NotAccepted; }
    let Some(port) = owner["base_url"].as_str()
        .and_then(|url| url.strip_prefix("http://127.0.0.1:"))
        .and_then(|port| port.parse::<u16>().ok()) else { return StopOwnedResult::NotAccepted; };
    let Some(token) = owner["token"].as_str() else { return StopOwnedResult::NotAccepted; };
    let Some(generation) = owner["generation"].as_str() else { return StopOwnedResult::NotAccepted; };
    // A lost response does not prove the stop request was not accepted.
    if request(port, token, "POST", "/internal/runtime/stop", generation).is_none() { return StopOwnedResult::Waiting; }
    wait_for_owned_exit(child)
}

pub fn wait_for_owned_exit(child: &mut Child) -> StopOwnedResult {
    for _ in 0..150 {
        if matches!(child.try_wait(), Ok(Some(_))) { return StopOwnedResult::Stopped; }
        std::thread::sleep(Duration::from_millis(200));
    }
    StopOwnedResult::Waiting
}

pub fn confirm_force_stop() -> bool {
    #[cfg(target_os = "windows")]
    {
        use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_YESNO, MB_ICONWARNING, IDYES};
        let message: Vec<u16> = "Fulminate has not stopped. Force stop? Running work may be interrupted.\0".encode_utf16().collect();
        let title: Vec<u16> = "Fulminate\0".encode_utf16().collect();
        unsafe { MessageBoxW(std::ptr::null_mut(), message.as_ptr(), title.as_ptr(), MB_YESNO | MB_ICONWARNING) == IDYES }
    }
    #[cfg(not(target_os = "windows"))]
    { false }
}

pub fn watch_backend(app: tauri::AppHandle) {
    use tauri::Manager;
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_millis(500));
        let Some(state) = app.try_state::<crate::sidecar_runtime::SidecarState>() else { return; };
        if state.child_exited() {
            app.exit(0);
            return;
        }
    });
}

#[cfg(all(test, target_os = "windows"))]
mod tests {
    use super::{wait_owned, WaitOwnedResult};

    #[test]
    fn exited_child_is_not_reported_as_timeout() {
        let mut child = std::process::Command::new("cmd")
            .args(["/C", "exit", "7"])
            .spawn().unwrap();
        assert!(matches!(wait_owned(0, "", &mut child), WaitOwnedResult::Exited));
    }
}
