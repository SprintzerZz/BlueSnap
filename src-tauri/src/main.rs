#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use windows::core::PCWSTR;
use windows::Win32::Foundation::{CloseHandle, GetLastError, ERROR_ALREADY_EXISTS, HANDLE};
use windows::Win32::System::Threading::CreateMutexW;

fn acquire_single_instance_mutex() -> Option<HANDLE> {
    let name: Vec<u16> = "Local\\BlueSnapTraySingleInstanceMutex"
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    unsafe {
        let handle = CreateMutexW(None, false, PCWSTR(name.as_ptr())).ok()?;
        if GetLastError() == ERROR_ALREADY_EXISTS {
            let _ = CloseHandle(handle);
            return None;
        }
        Some(handle)
    }
}

fn run_self_test() -> i32 {
    let bats = bluesnap_lib::core::win32_bt::read_pnp_batteries();
    let classic = bluesnap_lib::core::win32_bt::enum_win32_classic_devices(false);
    let hid24g = bluesnap_lib::core::hid_24g::probe_24g_devices();
    println!(
        "BlueSnap {} (Rust) self-test OK (pnp={}, classic={}, hid24g={})",
        env!("CARGO_PKG_VERSION"),
        bats.len(),
        classic.len(),
        hid24g.len()
    );
    for d in &hid24g {
        let lvl = d
            .battery
            .as_ref()
            .and_then(|b| b.primary_level())
            .map(|v| format!("{}%", v))
            .unwrap_or_else(|| "?".to_string());
        println!("  [2.4G] {} ({}) -> {}", d.name, d.formatted_mac, lvl);
    }
    0
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "--version" || a == "-V") {
        println!("BlueSnap {}", env!("CARGO_PKG_VERSION"));
        return;
    }
    if args.iter().any(|a| a == "--self-test") {
        std::process::exit(run_self_test());
    }
    let minimized = args.iter().any(|a| a == "--minimized");

    let Some(mutex) = acquire_single_instance_mutex() else {
        return;
    };

    bluesnap_lib::run(minimized);

    unsafe {
        let _ = CloseHandle(mutex);
    }
}
