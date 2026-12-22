use std::{fs, path::{Path, PathBuf}, sync::Arc};
use std::os::windows::ffi::OsStrExt;
use tauri::{AppHandle, Manager, State};
use crate::Session;

#[path = "../../../../windows/src-tauri/src/explorer.rs"]
mod explorer;

fn preference_path(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join("reco-save-folder.json"))
}

pub fn initial_folder(app: &AppHandle) -> Option<PathBuf> {
    choose_folder(preference_path(app).as_deref(), app.path().document_dir().ok())
}

fn choose_folder(preference: Option<&Path>, documents: Option<PathBuf>) -> Option<PathBuf> {
    let remembered = preference.and_then(|path| fs::read(path).ok())
        .and_then(|bytes| serde_json::from_slice::<PathBuf>(&bytes).ok())
        .filter(|path| path.is_dir());
    remembered.or_else(|| documents.filter(|path| path.is_dir()))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn uses_saved_folder_and_falls_back_when_missing() {
        let root = crate::webview2_setup::private_run_directory("Fulminate-Reco-Save-Test").unwrap();
        let documents = root.join("documents");
        let saved = root.join("saved");
        fs::create_dir_all(&documents).unwrap();
        fs::create_dir_all(&saved).unwrap();
        let preference = root.join("folder.json");
        assert_eq!(choose_folder(Some(&preference), Some(documents.clone())), Some(documents.clone()));
        fs::write(&preference, serde_json::to_vec(&saved).unwrap()).unwrap();
        assert_eq!(choose_folder(Some(&preference), Some(documents.clone())), Some(saved.clone()));
        fs::remove_dir(&saved).unwrap();
        assert_eq!(choose_folder(Some(&preference), Some(documents.clone())), Some(documents));
        fs::remove_dir_all(root).unwrap();
    }
}

pub fn remember(app: &AppHandle, path: &Path) {
    if let (Some(preference), Some(folder)) = (preference_path(app), path.parent()) {
        if let Some(parent) = preference.parent() {
            if fs::create_dir_all(parent).is_ok() {
                if let Ok(bytes) = serde_json::to_vec(folder) { let _ = fs::write(preference, bytes); }
            }
        }
    }
}

#[tauri::command]
pub async fn open_saved_workbook(session: State<'_, Arc<Session>>, folder: bool) -> Result<(), String> {
    let file = session.saved_workbook.lock().map_err(|_| "Could not open the saved workbook.")?
        .clone().ok_or("Save the workbook first.")?;
    tauri::async_runtime::spawn_blocking(move || open_workbook_path(&file, folder))
        .await.map_err(|_| "Could not open the saved file or folder.")?
}

fn open_workbook_path(file: &Path, folder: bool) -> Result<(), String> {
    use windows_sys::Win32::UI::Shell::ShellExecuteW;
    if folder && file.is_file() && explorer::select_in_explorer(file) {
        return Ok(());
    }
    let target = if folder {
        file.parent().filter(|parent| parent.is_dir()).ok_or("The saved folder is unavailable.")?
    } else {
        file
    };
    if !target.exists() { return Err("The saved file or folder is no longer available.".into()); }
    let wide: Vec<u16> = target.as_os_str().encode_wide().chain([0]).collect();
    let result = unsafe { ShellExecuteW(std::ptr::null_mut(), std::ptr::null(), wide.as_ptr(), std::ptr::null(), std::ptr::null(), 1) } as isize;
    if result <= 32 { return Err("Could not open the saved file or folder.".into()); }
    Ok(())
}
