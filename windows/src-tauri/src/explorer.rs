use std::os::windows::ffi::OsStrExt;
use std::path::Path;
use std::ptr::{null, null_mut};

use windows_sys::Win32::System::Com::{
    CoInitializeEx, CoTaskMemFree, CoUninitialize, COINIT_APARTMENTTHREADED,
};
use windows_sys::Win32::UI::Shell::{SHOpenFolderAndSelectItems, SHParseDisplayName};

pub(crate) fn select_in_explorer(file: &Path) -> bool {
    let path: Vec<u16> = file.as_os_str().encode_wide().chain([0]).collect();
    let mut item = null_mut();
    unsafe {
        if CoInitializeEx(null(), COINIT_APARTMENTTHREADED as u32) < 0 {
            return false;
        }
        let parsed = SHParseDisplayName(path.as_ptr(), null_mut(), &mut item, 0, null_mut()) >= 0;
        // With no child IDs, Explorer selects the item in its containing folder.
        let selected =
            parsed && !item.is_null() && SHOpenFolderAndSelectItems(item, 0, null(), 0) >= 0;
        CoTaskMemFree(item.cast());
        CoUninitialize();
        selected
    }
}
