#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[path = "../../../../windows/src-tauri/src/webview2_setup.rs"]
mod webview2_setup;
mod saved_workbook;

use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::{self, Write};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;
use std::time::{Duration, Instant};
use tauri::{ipc::{Channel, InvokeBody, Request}, AppHandle, State};
use tauri_plugin_dialog::DialogExt;

const CREATE_NO_WINDOW: u32 = 0x08000000;
const MAX_FILE_BYTES: u64 = 512 * 1024 * 1024;
const MAX_TOTAL_SOURCE_BYTES: u64 = 2 * 1024 * 1024 * 1024;
fn source_error(error: &io::Error, fallback: &'static str) -> &'static str {
    if matches!(error.raw_os_error(), Some(32 | 33)) { "The file is currently in use. Close it and try again." } else { fallback }
}

fn picker_kind(kind: &str) -> Result<(&'static str, &'static [&'static str], bool), String> {
    match kind {
        "purchase" => Ok(("Purchase Register", &["xlsx", "xls", "csv"], false)),
        "returns" => Ok(("GSTR-2B JSON", &["json"], true)),
        "tally" => Ok(("Tally Voucher Register", &["xlsx", "xlsm"], false)),
        _ => Err("Unknown file type.".into()),
    }
}

fn show_error(message: &str) {
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};
    let text: Vec<u16> = message.encode_utf16().chain([0]).collect();
    let title: Vec<u16> = "Fulminate Reco".encode_utf16().chain([0]).collect();
    unsafe { MessageBoxW(std::ptr::null_mut(), text.as_ptr(), title.as_ptr(), MB_OK | MB_ICONERROR); }
}

struct Session {
    app_root: PathBuf,
    scratch: PathBuf,
    operation: Mutex<()>,
    cancel_generation: AtomicU64,
    closing: AtomicBool,
    next_source: AtomicU64,
    source_bytes: AtomicU64,
    saved_workbook: Mutex<Option<PathBuf>>,
    suggested_filename: Mutex<Option<String>>,
}

impl Session {
    fn new(app_root: PathBuf) -> io::Result<Self> {
        let scratch = webview2_setup::private_run_directory("Fulminate-Reco").map_err(io::Error::other)?;
        if let Err(error) = fs::create_dir(scratch.join("sources")) {
            let _ = fs::remove_dir(&scratch);
            return Err(error);
        }
        Ok(Self {
            app_root, scratch, operation: Mutex::new(()), cancel_generation: AtomicU64::new(0),
            closing: AtomicBool::new(false), next_source: AtomicU64::new(1), source_bytes: AtomicU64::new(0), saved_workbook: Mutex::new(None),
            suggested_filename: Mutex::new(None),
        })
    }

    fn stage_source(&self, name: &str, size: u64, input: impl io::Read, extensions: &[&str]) -> Result<Value, String> {
        if name.is_empty() || name.contains(['/', '\\', ':', '\0']) || name.ends_with([' ', '.']) {
            return Err("Choose a supported file name.".into());
        }
        let suffix = Path::new(name).extension().and_then(|value| value.to_str()).unwrap_or("").to_ascii_lowercase();
        if !extensions.contains(&suffix.as_str()) {
            return Err("Choose a supported file type.".into());
        }
        if size > MAX_FILE_BYTES {
            return Err("Choose a file smaller than 512 MiB.".into());
        }
        if self.source_bytes.load(Ordering::Relaxed) + size > MAX_TOTAL_SOURCE_BYTES {
            return Err("Close this run before selecting more than 2 GiB of files.".into());
        }
        let id = self.next_source.fetch_add(1, Ordering::Relaxed).to_string();
        let folder = self.scratch.join("sources").join(&id);
        fs::create_dir(&folder).map_err(|_| "Could not stage the selected file.")?;
        let staged = folder.join(name);
        let copied = (|| {
            let mut output = File::create_new(&staged)?;
            io::copy(&mut input.take(size + 1), &mut output)
        })();
        if !matches!(copied, Ok(bytes) if bytes == size) {
            let _ = fs::remove_file(&staged);
            let _ = fs::remove_dir(&folder);
            return Err(match copied { Err(error) => source_error(&error, "The selected file could not be copied."), _ => "The selected file could not be copied." }.into());
        }
        self.source_bytes.fetch_add(size, Ordering::Relaxed);
        Ok(json!({"storedPath": id, "fileName": name, "sheetNames": []}))
    }

    fn copy_source(&self, path: &Path, extensions: &[&str]) -> Result<Value, String> {
        let name = path.file_name().and_then(|value| value.to_str()).ok_or("Choose a file.")?;
        let file = File::open(path).map_err(|error| source_error(&error, "Could not read the selected file."))?;
        let meta = file.metadata().map_err(|_| "Could not read the selected file.")?;
        if !meta.is_file() {
            return Err("Choose a file.".into());
        }
        self.stage_source(name, meta.len(), file, extensions)
    }

    // The shared review table prefetches pages while an earlier page is loading.
    fn start_operation(&self) -> Result<MutexGuard<'_, ()>, String> {
        let guard = self.operation.lock().map_err(|_| "Could not start the reconciliation action.")?;
        if self.closing.load(Ordering::Acquire) {
            return Err("The reconciliation window is closing.".into());
        }
        Ok(guard)
    }

    fn request(&self, payload: Value, progress: Option<Channel<String>>, generation: u64) -> Result<Value, String> {
        let _guard = self.start_operation()?;
        let operation = payload.get("operation").and_then(Value::as_str);
        let cancellable = matches!(operation, Some("prepare" | "run"));
        if cancellable && self.cancel_generation.load(Ordering::Acquire) != generation {
            return Err("Reconciliation stopped.".into());
        }
        let bytes = serde_json::to_vec(&payload).map_err(|_| "Could not read the request.")?;
        if bytes.len() > 8 * 1024 * 1024 {
            return Err("The reconciliation request is too large.".into());
        }
        let response = self.scratch.join("worker-response.json");
        let progress_file = self.scratch.join("worker-progress.json");
        let stop_file = self.scratch.join("worker-stop");
        if cancellable {
            remove_worker_signal(&stop_file)?;
            remove_worker_signal(&progress_file)?;
        }
        let output = File::create(&response).map_err(|_| "Could not open the run folder.")?;
        let mut child = Command::new(self.app_root.join("python").join("python.exe"))
            .arg("-I").arg("-B").arg("-c")
            .arg("import runpy, sys; from pathlib import Path; p = Path(sys.argv[1]); sys.path.insert(0, str(p.parents[2])); sys.argv = sys.argv[1:]; runpy.run_path(str(p), run_name='__main__')")
            .arg(self.app_root.join("Application").join("standalone_reco").join("reco_worker.py")).arg(&self.scratch)
            .arg(&self.app_root)
            .current_dir(&self.scratch)
            .stdin(Stdio::piped()).stdout(output).stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .spawn().map_err(|_| "Run First_time_setup.exe before opening Fulminate Reco.")?;
        let result = (|| {
            child.stdin.take().ok_or("Could not open the worker input.")?
                .write_all(&bytes).map_err(|_| "Could not send the worker request.")?;
            let mut stop_started = None;
            let mut last_progress = String::new();
            loop {
                if let Some(channel) = &progress {
                    if let Ok(content) = fs::read_to_string(&progress_file) {
                        if content != last_progress {
                            if let Ok(message) = serde_json::from_str::<String>(&content) {
                                let _ = channel.send(message);
                                last_progress = content;
                            }
                        }
                    }
                }
                if self.closing.load(Ordering::Acquire)
                    || (cancellable && self.cancel_generation.load(Ordering::Acquire) != generation)
                {
                    let started = stop_started.get_or_insert_with(|| {
                        let _ = File::create(&stop_file);
                        Instant::now()
                    });
                    if started.elapsed() >= Duration::from_secs(3) {
                        return Err("Reconciliation stopped.");
                    }
                }
                if let Some(status) = child.try_wait().map_err(|_| "Could not wait for reconciliation.")? {
                    if !status.success() {
                        return Err("The reconciliation worker stopped unexpectedly.");
                    }
                    break;
                }
                thread::sleep(Duration::from_millis(30));
            }
            let result_file = File::open(&response).map_err(|_| "Could not read the result.")?;
            if result_file.metadata().map_err(|_| "Could not read the result.")?.len() > 32 * 1024 * 1024 {
                return Err("The worker response is too large.");
            }
            serde_json::from_reader::<_, Value>(result_file).map_err(|_| "Could not read the worker response.")
        })();
        if result.is_err() {
            let _ = child.kill();
            let _ = child.wait();
        }
        let _ = fs::remove_file(response);
        if cancellable {
            let _ = fs::remove_file(stop_file);
            let _ = fs::remove_file(progress_file);
        }
        // Prepare may have committed a replacement review. Discard output only for Run.
        if operation == Some("run") && self.cancel_generation.load(Ordering::Acquire) != generation {
            let _ = fs::remove_file(self.scratch.join("result.pending.xlsx"));
            let _ = fs::remove_file(self.scratch.join("result.xlsx"));
            return Err("Reconciliation stopped.".into());
        }
        let response = result?;
        if let Some(error) = response.get("error").and_then(Value::as_str) {
            return Err(error.to_owned());
        }
        let value = response.get("value").cloned().ok_or("The worker returned no result.")?;
        if operation == Some("run") {
            *self.suggested_filename.lock().map_err(|_| "Could not remember the workbook filename.")? =
                value.get("suggestedFilename").and_then(Value::as_str).map(str::to_owned);
        }
        Ok(value)
    }
}

fn remove_worker_signal(path: &Path) -> Result<(), String> {
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(_) => Err("Could not reset reconciliation progress. Try again.".into()),
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.scratch);
    }
}

#[tauri::command]
async fn reco_pick(app: AppHandle, window: tauri::WebviewWindow, session: State<'_, Arc<Session>>, kind: String) -> Result<Vec<Value>, String> {
    let session = Arc::clone(&session);
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = session.start_operation()?;
        let (label, extensions, multiple) = picker_kind(&kind)?;
        let picker = app.dialog().file().set_parent(&window).add_filter(label, extensions);
        let paths = if multiple {
            picker.blocking_pick_files().unwrap_or_default()
        } else {
            picker.blocking_pick_file().into_iter().collect()
        };
        paths.into_iter().map(|file| {
            let path = file.into_path().map_err(|_| "Choose a local file.")?;
            session.copy_source(&path, extensions)
        }).collect()
    }).await.map_err(|_| "Could not open the file picker.")?
}

#[tauri::command]
fn reco_drop(session: State<'_, Arc<Session>>, request: Request<'_>) -> Result<Value, String> {
    let _guard = session.operation.try_lock().map_err(|_| "Wait for reconciliation to finish.")?;
    let kind = request.headers().get("x-reco-kind").and_then(|header| header.to_str().ok()).unwrap_or("");
    let (_, extensions, _) = picker_kind(kind)?;
    let InvokeBody::Raw(bytes) = request.body() else { return Err("Drop the file again.".into()); };
    if bytes.len() > 64 * 1024 * 1024 {
        return Err("Use Browse for files over 64 MiB.".into());
    }
    let name_end = bytes.iter().take(1025).position(|byte| *byte == 0).ok_or("Could not read the file name.")?;
    let name = std::str::from_utf8(&bytes[..name_end]).map_err(|_| "Could not read the file name.")?;
    let content = &bytes[name_end + 1..];
    session.stage_source(name, content.len() as u64, content, extensions)
}

#[tauri::command]
async fn reco_request(session: State<'_, Arc<Session>>, payload: Value) -> Result<Value, String> {
    run_worker_request(session.inner().clone(), payload, None).await
}

#[tauri::command]
async fn reco_run(session: State<'_, Arc<Session>>, payload: Value, progress: Channel<String>) -> Result<Value, String> {
    run_worker_request(session.inner().clone(), payload, Some(progress)).await
}

async fn run_worker_request(session: Arc<Session>, payload: Value, progress: Option<Channel<String>>) -> Result<Value, String> {
    let generation = session.cancel_generation.load(Ordering::Acquire);
    tauri::async_runtime::spawn_blocking(move || session.request(payload, progress, generation))
        .await.map_err(|_| "The reconciliation worker stopped.")?
}

#[tauri::command]
fn reco_cancel(session: State<'_, Arc<Session>>) {
    session.cancel_generation.fetch_add(1, Ordering::AcqRel);
}

#[tauri::command]
async fn reco_save(app: AppHandle, window: tauri::WebviewWindow, session: State<'_, Arc<Session>>, template: bool) -> Result<Option<String>, String> {
    let session = Arc::clone(&session);
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = session.start_operation()?;
        let (source, name) = if template {
            ("template.xlsx", "Purchase Register Template.xlsx".to_owned())
        } else {
            let suggested = session.suggested_filename.lock().map_err(|_| "Could not read the workbook filename.")?;
            ("result.xlsx", suggested.clone().unwrap_or_else(|| "Purchase vs GSTR-2B.xlsx".to_owned()))
        };
        let input = session.scratch.join(source);
        if !input.is_file() {
            return Err("Generate the workbook first.".into());
        }
        let mut picker = app.dialog().file().set_parent(&window).add_filter("Excel workbook", &["xlsx"]).set_file_name(name);
        if !template { if let Some(folder) = saved_workbook::initial_folder(&app) { picker = picker.set_directory(folder); } }
        let Some(chosen) = picker.blocking_save_file() else { return Ok(None); };
        let mut path = chosen.into_path().map_err(|_| "Choose a local destination.")?;
        if path.extension().is_none() {
            path.set_extension("xlsx");
        }
        if !path.extension().and_then(|value| value.to_str()).is_some_and(|value| value.eq_ignore_ascii_case("xlsx")) {
            return Err("Save the workbook with an .xlsx extension.".into());
        }
        let mut output = File::create_new(&path).map_err(|error| match error.kind() {
            io::ErrorKind::AlreadyExists => "A file already exists there. Choose a new filename.",
            _ => "Could not save the workbook at that location.",
        })?;
        if File::open(input).and_then(|mut file| io::copy(&mut file, &mut output)).is_err() {
            drop(output);
            let _ = fs::remove_file(path);
            return Err("Could not save the complete workbook.".into());
        }
        if !template { saved_workbook::remember(&app, &path); *session.saved_workbook.lock().map_err(|_| "Could not remember the saved workbook.")? = Some(path.clone()); }
        Ok(Some(path.to_string_lossy().into_owned()))
    }).await.map_err(|_| "Could not open the save dialog.")?
}

fn main() {
    let app_root = std::env::current_exe().ok().and_then(|path| path.parent().map(Path::to_path_buf));
    let Some(app_root) = app_root else { return; };
    if !app_root.join("python").join("python.exe").is_file() {
        show_error("Run First_time_setup.exe before opening Fulminate Reco.");
        return;
    }
    if !webview2_setup::ensure_webview2() {
        return;
    }
    let session = match Session::new(app_root) {
        Ok(session) => Arc::new(session),
        Err(_) => {
            show_error("Could not create the temporary reconciliation folder.");
            return;
        }
    };
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(session.clone())
        .invoke_handler(tauri::generate_handler![reco_pick, reco_drop, reco_request, reco_run, reco_cancel, reco_save, saved_workbook::open_saved_workbook])
        .build(tauri::generate_context!())
        .expect("could not open Fulminate Reco");
    app.run(move |handle, event| {
        if let tauri::RunEvent::ExitRequested { code: None, api, .. } = event {
            api.prevent_exit();
            if session.closing.swap(true, Ordering::AcqRel) {
                return;
            }
            let handle = handle.clone();
            let session = Arc::clone(&session);
            thread::spawn(move || {
                if let Ok(_guard) = session.operation.lock() {
                    let _ = fs::remove_dir_all(&session.scratch);
                }
                handle.exit(0);
            });
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc;

    #[test]
    fn review_prefetch_waits_for_active_worker() {
        let session = Session::new(std::env::current_dir().unwrap()).unwrap();
        let active = session.start_operation().unwrap();
        let (started, starting) = mpsc::channel();
        let (finished, completing) = mpsc::channel();
        thread::scope(|scope| {
            scope.spawn(|| {
                started.send(()).unwrap();
                finished.send(session.start_operation().is_ok()).unwrap();
            });
            starting.recv().unwrap();
            let blocked = completing.recv_timeout(Duration::from_millis(50));
            drop(active);
            assert!(matches!(blocked, Err(mpsc::RecvTimeoutError::Timeout)));
            assert!(completing.recv_timeout(Duration::from_secs(2)).unwrap());
        });
    }
}
