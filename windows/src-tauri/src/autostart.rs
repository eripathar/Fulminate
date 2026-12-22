const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
const VALUE_NAME: &str = "Fulminate";

#[tauri::command]
pub fn get_auto_start() -> Result<bool, String> {
    #[cfg(target_os = "windows")]
    {
        use winreg::enums::{HKEY_CURRENT_USER, KEY_READ};
        use winreg::RegKey;
        let current_user = RegKey::predef(HKEY_CURRENT_USER);
        let key = current_user
            .open_subkey_with_flags(RUN_KEY, KEY_READ)
            .map_err(|error| error.to_string())?;
        return Ok(key.get_value::<String, _>(VALUE_NAME).is_ok());
    }
    #[cfg(not(target_os = "windows"))]
    Ok(false)
}

#[tauri::command]
pub fn set_auto_start(enabled: bool) -> Result<bool, String> {
    #[cfg(target_os = "windows")]
    {
        use winreg::enums::HKEY_CURRENT_USER;
        use winreg::RegKey;
        let current_user = RegKey::predef(HKEY_CURRENT_USER);
        let (key, _) = current_user
            .create_subkey(RUN_KEY)
            .map_err(|error| error.to_string())?;
        if enabled {
            let executable = std::env::current_exe().map_err(|error| error.to_string())?;
            key.set_value(VALUE_NAME, &format!("\"{}\"", executable.display()))
                .map_err(|error| error.to_string())?;
        } else {
            match key.delete_value(VALUE_NAME) {
                Ok(()) => {}
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
                Err(error) => return Err(error.to_string()),
            }
        }
        return Ok(enabled);
    }
    #[cfg(not(target_os = "windows"))]
    Err("Auto-start is currently supported only on Windows.".to_string())
}
