#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod vc_runtime;
mod webview2_setup;

fn main() {
    let packaged_root = std::env::current_exe()
        .ok()
        .and_then(|path| path.parent().map(std::path::Path::to_path_buf));
    if let Some(root) = packaged_root {
        if !vc_runtime::ensure_external_runtime(&root) {
            std::process::exit(1);
        }
    }

    // The common Python workspace owner coordinates Desktop and Web together.
    let duplicate_launch = false;

    if !webview2_setup::ensure_webview2() {
        std::process::exit(1);
    }
    fulminate_lib::run(duplicate_launch);
}
