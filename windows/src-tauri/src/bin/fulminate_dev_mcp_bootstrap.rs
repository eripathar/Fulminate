#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::env;
use std::fs;
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Command, ExitCode, Stdio};

use serde::Deserialize;

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const DEV_RUNTIME_FILE: &str = "fulminate-dev-runtime.json";

#[derive(Deserialize)]
struct DevRuntimeConfig {
    app_root: PathBuf,
}

fn fail(message: &str) -> ExitCode {
    eprintln!("{message}");
    ExitCode::FAILURE
}

fn runtime_config_path() -> Option<PathBuf> {
    Some(env::current_exe().ok()?.parent()?.join(DEV_RUNTIME_FILE))
}

fn app_root() -> Option<PathBuf> {
    let config_path = runtime_config_path()?;
    let raw = fs::read_to_string(config_path).ok()?;
    let config: DevRuntimeConfig = serde_json::from_str(&raw).ok()?;
    Some(config.app_root)
}

fn main() -> ExitCode {
    let Some(root) = app_root() else {
        return fail("Fulminate development MCP configuration is unavailable.");
    };
    let python = [
        root.join(".venv/Scripts/python.exe"),
        root.join("node_modules/.fulminate-setup/venv/Scripts/python.exe"),
    ]
    .into_iter()
    .find(|path| path.is_file());
    let Some(python) = python else {
        return fail(
            "Development Python is missing. Run StartFulminate.bat in the configured checkout.",
        );
    };
    let launcher = root
        .join("Application")
        .join("mcp_server")
        .join("launcher.py");
    if !launcher.is_file() {
        return fail(
            "Fulminate development runtime is unavailable. Start from the configured checkout.",
        );
    }

    let status = match Command::new(python)
        .args(["-m", "Application.mcp_server.launcher"])
        .current_dir(root)
        .env("PYTHONNOUSERSITE", "1")
        .stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit())
        .creation_flags(CREATE_NO_WINDOW)
        .status()
    {
        Ok(status) => status,
        Err(_) => return fail("Fulminate development MCP bridge could not start."),
    };
    ExitCode::from(status.code().unwrap_or(1) as u8)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dev_runtime_config_uses_an_explicit_checkout_root() {
        let config: DevRuntimeConfig =
            serde_json::from_str(r#"{"app_root":"C:\\work\\fulminate"}"#)
                .expect("config should parse");
        assert_eq!(config.app_root, PathBuf::from(r"C:\work\fulminate"));
    }
}
