use std::path::{Path, PathBuf};
use std::process::Command;

const REQUIRED_PYTHON_VERSION: &str = "3.13.2";
#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone)]
pub struct PythonLaunchConfig {
    pub executable: PathBuf,
    pub use_bundled_site_packages: bool,
}

fn python_probe_args() -> [String; 2] {
    [
        "-c".to_string(),
        format!(
            "import sys, pathlib; assert sys.version.split()[0] == '{REQUIRED_PYTHON_VERSION}'; print(pathlib.Path(sys.executable).resolve())"
        ),
    ]
}

fn run_probe(command: &mut Command) -> Option<PathBuf> {
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let output = command.output().ok()?;
    if !output.status.success() {
        return None;
    }
    let stdout = String::from_utf8(output.stdout).ok()?;
    let path = stdout.trim();
    if path.is_empty() {
        None
    } else {
        Some(PathBuf::from(path))
    }
}

fn exact_python_from_executable(path: &Path) -> Option<PathBuf> {
    if !path.is_file() {
        return None;
    }
    let mut command = Command::new(path);
    command.env("PYTHONIOENCODING", "utf-8");
    command.args(python_probe_args());
    run_probe(&mut command)
}

pub fn resolve_python_launch(root: &Path) -> Result<PythonLaunchConfig, String> {
    let bundled = root.join("python").join("python.exe");
    if let Some(executable) = exact_python_from_executable(&bundled) {
        return Ok(PythonLaunchConfig {
            executable,
            use_bundled_site_packages: true,
        });
    }

    if root.join("First_time_setup.exe").is_file() {
        return Err("Run First_time_setup.exe before opening Fulminate.".to_string());
    }

    Err(format!(
        "Fulminate could not start because the bundled Python runtime is missing or invalid at {}. Restore the portable app folder and relaunch Fulminate.",
        bundled.display()
    ))
}

#[cfg(test)]
mod tests {
    use super::{python_probe_args, resolve_python_launch, REQUIRED_PYTHON_VERSION};

    #[test]
    fn missing_runtime_gives_package_specific_recovery() {
        let root = std::env::temp_dir().join(format!("fulminate-python-test-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let full_error = resolve_python_launch(&root).err().unwrap();
        assert!(full_error.contains("Restore the portable app folder"));
        std::fs::write(root.join("First_time_setup.exe"), b"").unwrap();
        let setup_error = resolve_python_launch(&root).err().unwrap();
        std::fs::remove_dir_all(&root).unwrap();
        assert!(setup_error.contains("Run First_time_setup.exe before opening Fulminate."));
    }

    #[test]
    fn runtime_probe_checks_only_python_identity() {
        let args = python_probe_args();
        let probe = &args[1];

        assert!(probe.contains(REQUIRED_PYTHON_VERSION));
        assert!(!probe.contains("fastapi"));
        assert!(!probe.contains("pandas"));
        assert!(!probe.contains("playwright"));
    }
}
