//! BlueSnap Tauri 2 library entrypoint, IPC commands, native tray, and Windows 11 DWM flyout.

pub mod config;
pub mod core;
pub mod i18n;
pub mod models;
pub mod tray;

use crate::core::service::{AppStateSnapshot, BlueSnapService};
use crate::core::win32_bt::{apply_dwm_window_chrome, compute_flyout_position};
use crate::models::{AncMode, DiscoveredDevice};
use crate::tray::{build_tray_menu, render_tray_rgba, TRAY_ID};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::image::Image;
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, State, WindowEvent, Wry};

pub struct SharedState {
    pub service: Arc<BlueSnapService>,
    pub last_hide_ms: AtomicU64,
}

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

pub fn show_flyout(app: &AppHandle<Wry>, open_scan: bool) {
    let Some(win) = app.get_webview_window("main") else {
        return;
    };
    let scale = win.scale_factor().unwrap_or(1.0);
    let phys_w = (416.0 * scale).round() as i32;
    let phys_h = (544.0 * scale).round() as i32;
    let margin = (12.0 * scale).round() as i32;
    let (x, y) = compute_flyout_position(phys_w, phys_h, margin);
    let _ = win.set_position(PhysicalPosition::new(x, y));

    let dark = {
        let st = app.state::<SharedState>();
        let svc = st.service.clone();
        tauri::async_runtime::block_on(async move { svc.snapshot().await.resolved_dark })
    };
    let bg = if dark {
        tauri::window::Color(0x14, 0x14, 0x15, 255)
    } else {
        tauri::window::Color(0xFA, 0xFA, 0xFA, 255)
    };
    let _ = win.set_background_color(Some(bg));
    if let Ok(hwnd) = win.hwnd() {
        apply_dwm_window_chrome(hwnd.0 as isize, dark);
    }

    let _ = win.show();
    let _ = win.set_focus();
    if open_scan {
        let _ = app.emit("open-scan-tab", ());
    } else {
        let _ = app.emit("open-paired-tab", ());
    }

    let svc = app.state::<SharedState>().service.clone();
    tauri::async_runtime::spawn(async move {
        svc.refresh_devices(true).await;
    });
}

pub fn toggle_flyout(app: &AppHandle<Wry>) {
    let Some(win) = app.get_webview_window("main") else {
        return;
    };
    let st = app.state::<SharedState>();
    if win.is_visible().unwrap_or(false) {
        let _ = win.hide();
        st.last_hide_ms.store(now_ms(), Ordering::Release);
        return;
    }
    // Debounce tray click right after focus-lost hide
    let last = st.last_hide_ms.load(Ordering::Acquire);
    if now_ms().saturating_sub(last) < 220 {
        return;
    }
    show_flyout(app, false);
}

// ---------------------------------------------------------------------------
// Tauri IPC Commands
// ---------------------------------------------------------------------------

#[tauri::command]
async fn get_initial_state(state: State<'_, SharedState>) -> Result<AppStateSnapshot, String> {
    Ok(state.service.snapshot().await)
}

#[tauri::command]
async fn refresh_devices(state: State<'_, SharedState>) -> Result<(), String> {
    let svc = state.service.clone();
    tauri::async_runtime::spawn(async move {
        svc.force_refresh().await;
    });
    Ok(())
}

#[tauri::command]
async fn toggle_radio(state: State<'_, SharedState>, enabled: bool) -> Result<(), String> {
    let svc = state.service.clone();
    tauri::async_runtime::spawn(async move {
        svc.toggle_radio(enabled).await;
    });
    Ok(())
}

#[tauri::command]
async fn toggle_connection(state: State<'_, SharedState>, address: String) -> Result<(), String> {
    let svc = state.service.clone();
    tauri::async_runtime::spawn(async move {
        svc.toggle_connection(address).await;
    });
    Ok(())
}

#[tauri::command]
async fn set_anc_mode(
    state: State<'_, SharedState>,
    address: String,
    mode: AncMode,
) -> Result<(), String> {
    let svc = state.service.clone();
    tauri::async_runtime::spawn(async move {
        svc.set_anc_mode(address, mode).await;
    });
    Ok(())
}

#[tauri::command]
async fn toggle_pin(state: State<'_, SharedState>, address: String) -> Result<(), String> {
    state.service.toggle_pin(address).await;
    Ok(())
}

#[tauri::command]
async fn set_tray_target(state: State<'_, SharedState>, address: String) -> Result<(), String> {
    state.service.set_tray_target(address).await;
    Ok(())
}

#[tauri::command]
async fn unpair_device_cmd(state: State<'_, SharedState>, address: String) -> Result<(), String> {
    let svc = state.service.clone();
    tauri::async_runtime::spawn(async move {
        svc.unpair_device(address).await;
    });
    Ok(())
}

#[tauri::command]
async fn start_scan(state: State<'_, SharedState>) -> Result<(), String> {
    state.service.start_scan().await;
    Ok(())
}

#[tauri::command]
async fn stop_scan(state: State<'_, SharedState>) -> Result<(), String> {
    state.service.stop_scan().await;
    Ok(())
}

#[tauri::command]
async fn pair_device_cmd(
    state: State<'_, SharedState>,
    candidate: DiscoveredDevice,
) -> Result<(), String> {
    let svc = state.service.clone();
    tauri::async_runtime::spawn(async move {
        svc.pair_device(candidate).await;
    });
    Ok(())
}

#[tauri::command]
async fn update_config(
    state: State<'_, SharedState>,
    patch: serde_json::Value,
) -> Result<(), String> {
    state.service.update_config(patch).await;
    Ok(())
}

#[tauri::command]
async fn set_autostart(state: State<'_, SharedState>, enabled: bool) -> Result<(), String> {
    state.service.set_autostart(enabled).await;
    Ok(())
}

#[tauri::command]
fn open_windows_bt_settings() -> Result<(), String> {
    use windows::core::w;
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::Shell::ShellExecuteW;
    use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

    unsafe {
        ShellExecuteW(
            HWND::default(),
            w!("open"),
            w!("ms-settings:bluetooth"),
            None,
            None,
            SW_SHOWNORMAL,
        );
    }
    Ok(())
}

#[tauri::command]
fn hide_flyout(app: AppHandle<Wry>) -> Result<(), String> {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.hide();
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Application Runner
// ---------------------------------------------------------------------------

pub fn run(minimized: bool) {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            get_initial_state,
            refresh_devices,
            toggle_radio,
            toggle_connection,
            set_anc_mode,
            toggle_pin,
            set_tray_target,
            unpair_device_cmd,
            start_scan,
            stop_scan,
            pair_device_cmd,
            update_config,
            set_autostart,
            open_windows_bt_settings,
            hide_flyout,
        ])
        .setup(move |app| {
            let handle = app.handle().clone();
            let service = BlueSnapService::create(handle.clone());
            app.manage(SharedState {
                service: service.clone(),
                last_hide_ms: AtomicU64::new(0),
            });

            // Build system tray icon + bilingual context menu
            let init_rgba = render_tray_rgba(None, Some(true));
            let init_lang = crate::i18n::detect_system_language();
            let menu = build_tray_menu(&handle, &[], Some(true), false, init_lang)?;

            let _tray = TrayIconBuilder::with_id(TRAY_ID)
                .icon(Image::new_owned(init_rgba, 64, 64))
                .tooltip("BlueSnap")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        toggle_flyout(tray.app_handle());
                    }
                })
                .on_menu_event(|app, event| {
                    let id = event.id().as_ref().to_string();
                    let svc = app.state::<SharedState>().service.clone();
                    match id.as_str() {
                        "open" => show_flyout(app, false),
                        "scan" => {
                            show_flyout(app, true);
                            tauri::async_runtime::spawn(async move {
                                svc.start_scan().await;
                            });
                        }
                        "toggle_radio" => {
                            tauri::async_runtime::spawn(async move {
                                let cur = svc.snapshot().await.radio_on.unwrap_or(true);
                                svc.toggle_radio(!cur).await;
                            });
                        }
                        "refresh" => {
                            tauri::async_runtime::spawn(async move {
                                svc.force_refresh().await;
                            });
                        }
                        "toggle_autostart" => {
                            tauri::async_runtime::spawn(async move {
                                let cur = svc.snapshot().await.config.launch_at_startup;
                                svc.set_autostart(!cur).await;
                            });
                        }
                        "quit" => {
                            let app_q = app.clone();
                            tauri::async_runtime::spawn(async move {
                                svc.shutdown().await;
                                app_q.exit(0);
                            });
                        }
                        other if other.starts_with("dev:") => {
                            let mac = other.trim_start_matches("dev:").to_string();
                            tauri::async_runtime::spawn(async move {
                                svc.toggle_connection(mac).await;
                            });
                        }
                        _ => {}
                    }
                })
                .build(app)?;

            // Auto-hide flyout when focus leaves (unless pinned)
            if let Some(win) = app.get_webview_window("main") {
                let app_ev = handle.clone();
                win.on_window_event(move |event| {
                    if let WindowEvent::Focused(false) = event {
                        let st = app_ev.state::<SharedState>();
                        let svc = st.service.clone();
                        let app_h = app_ev.clone();
                        tauri::async_runtime::spawn(async move {
                            if !svc.is_window_pinned().await {
                                if let Some(w) = app_h.get_webview_window("main") {
                                    let _ = w.hide();
                                    app_h
                                        .state::<SharedState>()
                                        .last_hide_ms
                                        .store(now_ms(), Ordering::Release);
                                }
                            }
                        });
                    }
                });
            }

            service.start();
            if !minimized {
                show_flyout(&handle, false);
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running BlueSnap");
}
