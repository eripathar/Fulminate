use std::fs::OpenOptions;
use std::io::Write;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use tauri::Manager;

use crate::python_runtime::resolve_python_launch;

pub const DEFAULT_SIDECAR_PORT: u16 = 8765;
const MAX_PORT_SCAN_ATTEMPTS: u16 = 20;

#[cfg(target_os = "windows")]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone)]
pub struct SidecarRuntime {
    pub base_url: String,
    pub bearer_token: String,
    pub port: u16,
    pub packaged: bool,
    pub ready: bool,
    pub root: Option<PathBuf>,
    pub startup_error: Option<String>,
}

pub struct SidecarState {
    child: Mutex<Option<Child>>,
    runtime: Mutex<SidecarRuntime>,
}

impl SidecarState {
    pub fn new(child: Option<Child>, runtime: SidecarRuntime) -> Self {
        Self {
            child: Mutex::new(child),
            runtime: Mutex::new(runtime),
        }
    }

    pub fn runtime(&self) -> SidecarRuntime {
        self.runtime
            .lock()
            .map(|runtime| runtime.clone())
            .unwrap_or_else(|_| default_runtime())
    }

    pub fn set_runtime(&self, runtime: SidecarRuntime) {
        if let Ok(mut guard) = self.runtime.lock() {
            *guard = runtime;
        }
    }

    pub fn set_child(&self, child: Child) {
        if let Ok(mut guard) = self.child.lock() {
            *guard = Some(child);
        }
    }

    pub fn stop(&self) -> bool {
        let mut guard = match self.child.lock() {
            Ok(guard) => guard,
            Err(_) => return false,
        };

        if let Some(child) = guard.as_mut() {
            use crate::runtime_control::{StopOwnedResult, confirm_force_stop, stop_owned, wait_for_owned_exit};
            let mut result = self.runtime().root.as_ref()
                .map_or(StopOwnedResult::NotAccepted, |root| stop_owned(root, child));
            loop {
                match result {
                    StopOwnedResult::Stopped => break,
                    StopOwnedResult::NotAccepted => {
                        if !confirm_force_stop() { return false; }
                        let _ = child.kill();
                        let _ = child.wait();
                        break;
                    }
                    StopOwnedResult::Waiting => {
                        if confirm_force_stop() {
                            let _ = child.kill();
                            let _ = child.wait();
                            break;
                        }
                        result = wait_for_owned_exit(child);
                    }
                }
            }
        }
        guard.take();

        if let Some(root) = self.runtime().root.as_ref() {
            let _ = std::fs::remove_file(sidecar_pid_path(root));
        }
        true
    }

    pub fn child_exited(&self) -> bool {
        self.child.lock().ok().is_some_and(|mut guard| {
            guard.as_mut().is_some_and(|child| matches!(child.try_wait(), Ok(Some(_))))
        })
    }
}

pub fn default_runtime() -> SidecarRuntime {
    SidecarRuntime {
        base_url: format!("http://127.0.0.1:{DEFAULT_SIDECAR_PORT}"),
        bearer_token: std::env::var("FULMINATE_SIDECAR_TOKEN").unwrap_or_default(),
        port: DEFAULT_SIDECAR_PORT,
        packaged: false,
        ready: true,
        root: None,
        startup_error: None,
    }
}

fn generate_bearer_token() -> Result<String, String> {
    let mut bytes = [0_u8; 32];
    getrandom::fill(&mut bytes).map_err(|error| format!("Failed to generate sidecar token: {error}"))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

pub fn detect_packaged_root() -> Option<PathBuf> {
    let exe_path = std::env::current_exe().ok()?;
    let root = exe_path.parent()?.to_path_buf();
    let application_path = root.join("Application");
    if application_path.is_dir() {
        Some(root)
    } else {
        None
    }
}

fn find_available_port() -> Result<u16, String> {
    for offset in 0..MAX_PORT_SCAN_ATTEMPTS {
        let port = DEFAULT_SIDECAR_PORT + offset;
        if TcpListener::bind(("127.0.0.1", port)).is_ok() {
            return Ok(port);
        }
    }

    let fallback = TcpListener::bind(("127.0.0.1", 0)).map_err(|error| error.to_string())?;
    let port = fallback
        .local_addr()
        .map_err(|error| error.to_string())?
        .port();
    drop(fallback);
    Ok(port)
}

fn bundled_playwright_path(root: &Path) -> PathBuf {
    root.join("playwright-browsers")
}

fn bundled_site_packages_path(root: &Path) -> PathBuf {
    root.join("python").join("Lib").join("site-packages")
}

fn sidecar_pid_path(root: &Path) -> PathBuf {
    sidecar_pid_path_for(root, std::process::id())
}

fn sidecar_pid_path_for(root: &Path, parent_pid: u32) -> PathBuf {
    root.join(format!("sidecar.{parent_pid}.pid"))
}

fn sidecar_stdout_log_path(root: &Path) -> PathBuf {
    root.join(format!("sidecar.{}.stdout.log", std::process::id()))
}

fn sidecar_stderr_log_path(root: &Path) -> PathBuf {
    root.join(format!("sidecar.{}.stderr.log", std::process::id()))
}

fn prepare_sidecar_log_file(path: &Path) -> Result<std::fs::File, String> {
    OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(path)
        .map_err(|error| format!("Failed to open {}: {error}", path.display()))
}

pub fn launch_packaged_sidecar(root: &Path) -> Result<(Child, SidecarRuntime), String> {
    let bearer_token = generate_bearer_token()?;
    let probe_runtime = SidecarRuntime {
        base_url: format!("http://127.0.0.1:{DEFAULT_SIDECAR_PORT}"),
        bearer_token: bearer_token.clone(),
        port: DEFAULT_SIDECAR_PORT,
        packaged: true,
        ready: false,
        root: Some(root.to_path_buf()),
        startup_error: None,
    };
    append_startup_log(&probe_runtime, "resolving python runtime");
    let python = resolve_python_launch(root)?;
    append_startup_log(
        &probe_runtime,
        &format!(
            "python runtime resolved {} bundled_site_packages={}",
            python.executable.display(),
            python.use_bundled_site_packages
        ),
    );

    let port = find_available_port()?;
    let runtime = SidecarRuntime {
        base_url: format!("http://127.0.0.1:{port}"),
        bearer_token: bearer_token.clone(),
        port,
        packaged: true,
        ready: true,
        root: Some(root.to_path_buf()),
        startup_error: None,
    };

    append_startup_log(&runtime, &format!("launching sidecar on port {port}"));

    let log_dir = crate::storage_logging::log_directory(root);
    let stdout_log = match &log_dir {
        Some(path) => Stdio::from(prepare_sidecar_log_file(&sidecar_stdout_log_path(path))?),
        None => Stdio::inherit(),
    };
    let stderr_log = match &log_dir {
        Some(path) => Stdio::from(prepare_sidecar_log_file(&sidecar_stderr_log_path(path))?),
        None => Stdio::inherit(),
    };

    let mut command = Command::new(&python.executable);
    command
        .arg("-m")
        .arg("Application.sidecar.runner")
        .arg("--host")
        .arg("127.0.0.1")
        .arg("--port")
        .arg(port.to_string())
        .current_dir(root)
        .env("PLAYWRIGHT_BROWSERS_PATH", bundled_playwright_path(root))
        .env("SIDECAR_PARENT_PID", std::process::id().to_string())
        .env("FULMINATE_APP_ROOT", root)
        .env("FULMINATE_RUNTIME_MODE", "desktop")
        .env("FULMINATE_SIDECAR_TOKEN", &bearer_token)
        .stdin(Stdio::null())
        .stdout(stdout_log)
        .stderr(stderr_log);

    if python.use_bundled_site_packages {
        command
            .env("PYTHONNOUSERSITE", "1")
            .env("PYTHONPATH", bundled_site_packages_path(root));
    }

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = command.spawn().map_err(|error| error.to_string())?;
    append_startup_log(
        &runtime,
        &format!("sidecar spawned pid {} waiting for health", child.id()),
    );
    match crate::runtime_control::wait_owned(port, &bearer_token, &mut child) {
      crate::runtime_control::WaitOwnedResult::Ready => {
        let _ = std::fs::write(sidecar_pid_path(root), child.id().to_string());
        append_startup_log(&runtime, "sidecar health check passed");
        Ok((child, runtime))
      }
      crate::runtime_control::WaitOwnedResult::Exited => {
        let _ = std::fs::remove_file(sidecar_pid_path(root));
        Err("The bundled sidecar exited before it was ready. Check the local startup logs for details.".into())
      }
      crate::runtime_control::WaitOwnedResult::StatusUnavailable => {
        Err("Could not check whether the bundled sidecar is still running. Check the local startup logs and close Fulminate before retrying.".into())
      }
    }
}

pub fn append_startup_log(runtime: &SidecarRuntime, message: &str) {
    let Some(root) = runtime.root.as_ref() else {
        return;
    };
    let Some(log_dir) = crate::storage_logging::log_directory(root) else {
        crate::storage_logging::buffer(message);
        return;
    };
    let path = log_dir.join("startup.log");
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(file, "{message}");
    }
}

pub fn log_window_page_load(app: &tauri::AppHandle, label: &str) {
    let Some(state) = app.try_state::<SidecarState>() else {
        return;
    };
    let runtime = state.runtime();
    if !runtime.packaged {
        return;
    }
    if let Some(window) = app.get_webview_window(label) {
        if let Ok(url) = window.url() {
            append_startup_log(&runtime, &format!("page loaded {}", url));
        }
    }
}
