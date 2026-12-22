#![cfg_attr(debug_assertions, allow(dead_code))]

use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, ERROR_ALREADY_EXISTS, HANDLE};
use windows_sys::Win32::System::Threading::CreateMutexW;

const LAUNCH_MARKER_NAME: &str =
    "Local\\Fulminate.DuplicateLaunch.6D414F2E-7A30-4D20-91AF-991745C875A2";

pub struct LaunchMarker {
    handle: HANDLE,
    duplicate: bool,
}

impl LaunchMarker {
    pub fn create() -> Self {
        let name: Vec<u16> = LAUNCH_MARKER_NAME
            .encode_utf16()
            .chain(std::iter::once(0))
            .collect();
        let handle = unsafe { CreateMutexW(std::ptr::null(), 0, name.as_ptr()) };
        if handle.is_null() {
            return Self {
                handle,
                duplicate: false,
            };
        }

        let duplicate = unsafe { GetLastError() } == ERROR_ALREADY_EXISTS;
        Self { handle, duplicate }
    }

    pub fn is_duplicate(&self) -> bool {
        self.duplicate
    }
}

impl Drop for LaunchMarker {
    fn drop(&mut self) {
        if !self.handle.is_null() {
            unsafe {
                CloseHandle(self.handle);
            }
        }
    }
}
