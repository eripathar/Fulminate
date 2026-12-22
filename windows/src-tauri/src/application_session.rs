const SESSION_TARGET: &str = "Fulminate.ApplicationSession.v1";
const MAX_CREDENTIAL_BYTES: usize = 2_560;

#[cfg(target_os = "windows")]
mod platform {
    use super::{MAX_CREDENTIAL_BYTES, SESSION_TARGET};
    use std::ptr::null_mut;
    use windows_sys::Win32::Foundation::{GetLastError, ERROR_NOT_FOUND};
    use windows_sys::Win32::Security::Credentials::{
        CredDeleteW, CredFree, CredReadW, CredWriteW, CREDENTIALW, CRED_PERSIST_LOCAL_MACHINE,
        CRED_TYPE_GENERIC,
    };

    fn target_name() -> Vec<u16> {
        SESSION_TARGET.encode_utf16().chain(Some(0)).collect()
    }

    pub fn read() -> Result<Option<String>, String> {
        let target_name = target_name();
        let mut credential: *mut CREDENTIALW = null_mut();
        let found = unsafe {
            CredReadW(target_name.as_ptr(), CRED_TYPE_GENERIC, 0, &mut credential)
        };
        if found == 0 {
            let error = unsafe { GetLastError() };
            return if error == ERROR_NOT_FOUND {
                Ok(None)
            } else {
                Err("Could not restore the saved application session.".to_string())
            };
        }
        if credential.is_null() {
            return Err("Could not restore the saved application session.".to_string());
        }

        let result = unsafe {
            let value = std::slice::from_raw_parts(
                (*credential).CredentialBlob,
                (*credential).CredentialBlobSize as usize,
            );
            String::from_utf8(value.to_vec())
                .map(Some)
                .map_err(|_| "The saved application session is invalid.".to_string())
        };
        unsafe { CredFree(credential.cast()) };
        result
    }

    pub fn store(token: &str) -> Result<(), String> {
        let value = token.as_bytes();
        if value.is_empty() || value.len() > MAX_CREDENTIAL_BYTES {
            return Err("Could not save the application session.".to_string());
        }
        let mut target_name = target_name();
        let credential = CREDENTIALW {
            Flags: 0,
            Type: CRED_TYPE_GENERIC,
            TargetName: target_name.as_mut_ptr(),
            Comment: null_mut(),
            LastWritten: unsafe { std::mem::zeroed() },
            CredentialBlobSize: value.len() as u32,
            CredentialBlob: value.as_ptr().cast_mut(),
            Persist: CRED_PERSIST_LOCAL_MACHINE,
            AttributeCount: 0,
            Attributes: null_mut(),
            TargetAlias: null_mut(),
            UserName: null_mut(),
        };
        if unsafe { CredWriteW(&credential, 0) } == 0 {
            return Err("Could not save the application session.".to_string());
        }
        Ok(())
    }

    pub fn clear() -> Result<(), String> {
        let target_name = target_name();
        if unsafe { CredDeleteW(target_name.as_ptr(), CRED_TYPE_GENERIC, 0) } != 0 {
            return Ok(());
        }
        let error = unsafe { GetLastError() };
        if error == ERROR_NOT_FOUND {
            Ok(())
        } else {
            Err("Could not remove the saved application session.".to_string())
        }
    }
}

#[cfg(not(target_os = "windows"))]
mod platform {
    pub fn read() -> Result<Option<String>, String> { Ok(None) }
    pub fn store(_token: &str) -> Result<(), String> { Ok(()) }
    pub fn clear() -> Result<(), String> { Ok(()) }
}

fn require_main_window(window: &tauri::WebviewWindow) -> Result<(), String> {
    if window.label() == "main" {
        Ok(())
    } else {
        Err("Application session access is restricted to the main window.".to_string())
    }
}

#[tauri::command]
pub fn read_application_session(window: tauri::WebviewWindow) -> Result<Option<String>, String> {
    if window.label() != "mcp-approval" {
        require_main_window(&window)?;
    }
    platform::read()
}

#[tauri::command]
pub fn store_application_session(window: tauri::WebviewWindow, token: String) -> Result<(), String> {
    require_main_window(&window)?;
    platform::store(&token)
}

#[tauri::command]
pub fn clear_application_session(window: tauri::WebviewWindow) -> Result<(), String> {
    require_main_window(&window)?;
    platform::clear()
}
