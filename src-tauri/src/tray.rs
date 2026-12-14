//! Dynamic 64x64 high-DPI RGBA system tray icon renderer (2x supersampled) & Tauri tray menu.

use crate::i18n::tr;
use crate::models::BluetoothDeviceInfo;
use tauri::image::Image;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::TrayIcon;
use tauri::{AppHandle, Wry};

pub const TRAY_ID: &str = "bluesnap-tray";

fn blend_px(buf: &mut [u8], size: usize, x: i32, y: i32, r: u8, g: u8, b: u8, a: f32) {
    if x < 0 || y < 0 || x >= size as i32 || y >= size as i32 || a <= 0.001 {
        return;
    }
    let idx = ((y as usize) * size + (x as usize)) * 4;
    let src_a = a.clamp(0.0, 1.0);
    let dst_a = buf[idx + 3] as f32 / 255.0;
    let out_a = src_a + dst_a * (1.0 - src_a);
    if out_a <= 0.0001 {
        return;
    }
    let blend = |src: u8, dst: u8| -> u8 {
        let s = src as f32 / 255.0;
        let d = dst as f32 / 255.0;
        let o = (s * src_a + d * dst_a * (1.0 - src_a)) / out_a;
        (o * 255.0).round().clamp(0.0, 255.0) as u8
    };
    buf[idx] = blend(r, buf[idx]);
    buf[idx + 1] = blend(g, buf[idx + 1]);
    buf[idx + 2] = blend(b, buf[idx + 2]);
    buf[idx + 3] = (out_a * 255.0).round().clamp(0.0, 255.0) as u8;
}

fn fill_circle(buf: &mut [u8], size: usize, cx: f32, cy: f32, radius: f32, col: (u8, u8, u8, u8)) {
    let min_x = (cx - radius - 2.0).floor() as i32;
    let max_x = (cx + radius + 2.0).ceil() as i32;
    let min_y = (cy - radius - 2.0).floor() as i32;
    let max_y = (cy + radius + 2.0).ceil() as i32;
    let base_a = col.3 as f32 / 255.0;
    for y in min_y..=max_y {
        for x in min_x..=max_x {
            let dx = x as f32 + 0.5 - cx;
            let dy = y as f32 + 0.5 - cy;
            let dist = (dx * dx + dy * dy).sqrt();
            let cov = (radius + 0.5 - dist).clamp(0.0, 1.0);
            if cov > 0.0 {
                blend_px(buf, size, x, y, col.0, col.1, col.2, cov * base_a);
            }
        }
    }
}

fn draw_arc(
    buf: &mut [u8],
    size: usize,
    cx: f32,
    cy: f32,
    radius: f32,
    thickness: f32,
    fraction: f32,
    col: (u8, u8, u8, u8),
) {
    let half_t = thickness * 0.5;
    let outer = radius + half_t + 2.0;
    let min_x = (cx - outer).floor() as i32;
    let max_x = (cx + outer).ceil() as i32;
    let min_y = (cy - outer).floor() as i32;
    let max_y = (cy + outer).ceil() as i32;
    let base_a = col.3 as f32 / 255.0;
    let max_angle = fraction.clamp(0.0, 1.0) * std::f32::consts::TAU;

    for y in min_y..=max_y {
        for x in min_x..=max_x {
            let dx = x as f32 + 0.5 - cx;
            let dy = y as f32 + 0.5 - cy;
            let dist = (dx * dx + dy * dy).sqrt();
            let ring_dist = (dist - radius).abs();
            let cov = (half_t + 0.5 - ring_dist).clamp(0.0, 1.0);
            if cov <= 0.0 {
                continue;
            }
            if fraction < 0.999 {
                // Clockwise angle starting from 12 o'clock (0, -1)
                let mut ang = dx.atan2(-dy);
                if ang < 0.0 {
                    ang += std::f32::consts::TAU;
                }
                if ang > max_angle {
                    continue;
                }
            }
            blend_px(buf, size, x, y, col.0, col.1, col.2, cov * base_a);
        }
    }
}

fn dist_to_segment(px: f32, py: f32, x1: f32, y1: f32, x2: f32, y2: f32) -> f32 {
    let vx = x2 - x1;
    let vy = y2 - y1;
    let wx = px - x1;
    let wy = py - y1;
    let len2 = vx * vx + vy * vy;
    if len2 <= 1e-6 {
        return (wx * wx + wy * wy).sqrt();
    }
    let t = ((wx * vx + wy * vy) / len2).clamp(0.0, 1.0);
    let proj_x = x1 + t * vx;
    let proj_y = y1 + t * vy;
    ((px - proj_x).powi(2) + (py - proj_y).powi(2)).sqrt()
}

fn draw_line(
    buf: &mut [u8],
    size: usize,
    x1: f32,
    y1: f32,
    x2: f32,
    y2: f32,
    thickness: f32,
    col: (u8, u8, u8, u8),
) {
    let r = thickness * 0.5;
    let min_x = (x1.min(x2) - r - 2.0).floor() as i32;
    let max_x = (x1.max(x2) + r + 2.0).ceil() as i32;
    let min_y = (y1.min(y2) - r - 2.0).floor() as i32;
    let max_y = (y1.max(y2) + r + 2.0).ceil() as i32;
    let base_a = col.3 as f32 / 255.0;
    for y in min_y..=max_y {
        for x in min_x..=max_x {
            let d = dist_to_segment(x as f32 + 0.5, y as f32 + 0.5, x1, y1, x2, y2);
            let cov = (r + 0.5 - d).clamp(0.0, 1.0);
            if cov > 0.0 {
                blend_px(buf, size, x, y, col.0, col.1, col.2, cov * base_a);
            }
        }
    }
}

fn draw_bt_rune(buf: &mut [u8], size: usize, col: (u8, u8, u8, u8), thickness: f32) {
    let cx = size as f32 * 0.5;
    let pts = [
        (cx - 10.0, 21.0),
        (cx + 11.0, 41.0),
        (cx, 50.0),
        (cx, 14.0),
        (cx + 11.0, 23.0),
        (cx - 10.0, 43.0),
    ];
    for w in pts.windows(2) {
        draw_line(buf, size, w[0].0, w[0].1, w[1].0, w[1].1, thickness, col);
    }
}

/// Crisp 5x7 vector-stroke monospace digits (0-9) for razor-sharp taskbar battery percentages.
fn draw_digit(
    buf: &mut [u8],
    size: usize,
    ch: char,
    x: f32,
    y: f32,
    w: f32,
    h: f32,
    stroke: f32,
    col: (u8, u8, u8, u8),
) {
    let l = x;
    let r = x + w;
    let t = y;
    let m = y + h * 0.5;
    let b = y + h;
    let segs: &[((f32, f32), (f32, f32))] = match ch {
        '0' => &[
            ((l, t), (r, t)),
            ((r, t), (r, b)),
            ((r, b), (l, b)),
            ((l, b), (l, t)),
        ],
        '1' => &[((x + w * 0.55, t), (x + w * 0.55, b)), ((l + w * 0.2, t + h * 0.18), (x + w * 0.55, t))],
        '2' => &[
            ((l, t), (r, t)),
            ((r, t), (r, m)),
            ((r, m), (l, m)),
            ((l, m), (l, b)),
            ((l, b), (r, b)),
        ],
        '3' => &[
            ((l, t), (r, t)),
            ((r, t), (r, b)),
            ((l, m), (r, m)),
            ((l, b), (r, b)),
        ],
        '4' => &[((l, t), (l, m)), ((l, m), (r, m)), ((r, t), (r, b))],
        '5' => &[
            ((r, t), (l, t)),
            ((l, t), (l, m)),
            ((l, m), (r, m)),
            ((r, m), (r, b)),
            ((r, b), (l, b)),
        ],
        '6' => &[
            ((r, t), (l, t)),
            ((l, t), (l, b)),
            ((l, m), (r, m)),
            ((r, m), (r, b)),
            ((r, b), (l, b)),
        ],
        '7' => &[((l, t), (r, t)), ((r, t), (l + w * 0.35, b))],
        '8' => &[
            ((l, t), (r, t)),
            ((r, t), (r, b)),
            ((r, b), (l, b)),
            ((l, b), (l, t)),
            ((l, m), (r, m)),
        ],
        '9' => &[
            ((r, b), (r, t)),
            ((r, t), (l, t)),
            ((l, t), (l, m)),
            ((l, m), (r, m)),
            ((l, b), (r, b)),
        ],
        _ => &[],
    };
    for &(p1, p2) in segs {
        draw_line(buf, size, p1.0, p1.1, p2.0, p2.1, stroke, col);
    }
}

pub fn render_tray_rgba(battery_level: Option<u8>, radio_on: Option<bool>) -> Vec<u8> {
    let size = 64usize;
    let mut buf = vec![0u8; size * size * 4];

    if radio_on == Some(false) {
        draw_bt_rune(&mut buf, size, (0x8A, 0x8A, 0x8A, 255), 4.2);
        draw_line(&mut buf, size, 12.0, 12.0, 52.0, 52.0, 4.8, (0xFF, 0x7B, 0x72, 255));
        return buf;
    }

    if let Some(raw_lvl) = battery_level {
        let lvl = raw_lvl.min(100);
        let ring_col = if lvl <= 20 {
            (0xF0, 0x7A, 0x8C, 255) // Arke danger
        } else if lvl <= 40 {
            (0xF2, 0xC6, 0x61, 255) // Arke warning
        } else {
            (0x6C, 0xCB, 0x5F, 255) // Arke synced green
        };

        // Arke ground disc (#101012)
        fill_circle(&mut buf, size, 32.0, 32.0, 30.0, (0x10, 0x10, 0x12, 245));
        // Subtle background ring track
        draw_arc(&mut buf, size, 32.0, 32.0, 26.0, 5.0, 1.0, (237, 237, 237, 42));
        // Active progress arc
        draw_arc(&mut buf, size, 32.0, 32.0, 26.0, 5.0, lvl as f32 / 100.0, ring_col);

        // Crisp centered numeric readout
        let text = lvl.to_string();
        let chars: Vec<char> = text.chars().collect();
        let (dw, dh, gap, stroke) = if chars.len() >= 3 {
            (9.0, 17.0, 3.6, 3.0)
        } else if chars.len() == 2 {
            (11.5, 20.0, 4.5, 3.4)
        } else {
            (13.0, 21.0, 0.0, 3.6)
        };
        let total_w = chars.len() as f32 * dw + (chars.len().saturating_sub(1)) as f32 * gap;
        let start_x = (size as f32 - total_w) * 0.5;
        let start_y = (size as f32 - dh) * 0.5;
        for (i, ch) in chars.iter().enumerate() {
            let cx = start_x + i as f32 * (dw + gap);
            draw_digit(&mut buf, size, *ch, cx, start_y, dw, dh, stroke, (237, 237, 237, 255));
        }
    } else {
        // Quiet matte graphite circular Bluetooth mark
        fill_circle(&mut buf, size, 32.0, 32.0, 28.0, (0x1F, 0x1F, 0x22, 255));
        draw_bt_rune(&mut buf, size, (0xED, 0xED, 0xED, 255), 4.0);
    }

    buf
}

pub fn build_tray_tooltip(devices: &[BluetoothDeviceInfo], radio_on: Option<bool>, lang: &str) -> String {
    if radio_on == Some(false) {
        return tr("tray_bt_off", lang).to_string();
    }
    let mut lines = vec!["BlueSnap".to_string()];
    let case_lbl = tr("case_short", lang);
    let connected: Vec<&BluetoothDeviceInfo> = devices.iter().filter(|d| d.is_connected()).collect();
    if connected.is_empty() {
        lines.push(tr("tray_none", lang).to_string());
    } else {
        for d in connected.iter().take(4) {
            let short = d
                .battery
                .as_ref()
                .map(|b| b.format_short(case_lbl))
                .unwrap_or_default();
            if short.is_empty() {
                lines.push(format!("● {}", d.name));
            } else {
                lines.push(format!("● {} ({})", d.name, short));
            }
        }
    }
    lines.join("\n")
}

pub fn build_tray_menu(
    app: &AppHandle<Wry>,
    devices: &[BluetoothDeviceInfo],
    radio_on: Option<bool>,
    autostart: bool,
    lang: &str,
) -> tauri::Result<Menu<Wry>> {
    let menu = Menu::new(app)?;
    let open = MenuItem::with_id(app, "open", tr("tray_open", lang), true, None::<&str>)?;
    let scan = MenuItem::with_id(app, "scan", tr("tray_scan", lang), true, None::<&str>)?;
    menu.append(&open)?;
    menu.append(&scan)?;
    menu.append(&PredefinedMenuItem::separator(app)?)?;

    // Top 5 paired devices for instant right-click toggle
    if !devices.is_empty() {
        let case_lbl = tr("case_short", lang);
        for d in devices.iter().take(5) {
            let dot = if d.is_connected() { "● " } else { "○ " };
            let bat = d
                .battery
                .as_ref()
                .map(|b| b.format_short(case_lbl))
                .unwrap_or_default();
            let title = if bat.is_empty() {
                format!("{}{}", dot, d.name)
            } else {
                format!("{}{} ({})", dot, d.name, bat)
            };
            let item_id = if d.is_24g() {
                "show".to_string()
            } else {
                format!("dev:{}", d.address)
            };
            let item = MenuItem::with_id(app, item_id, title, true, None::<&str>)?;
            menu.append(&item)?;
        }
        menu.append(&PredefinedMenuItem::separator(app)?)?;
    }

    let radio_label = if radio_on == Some(false) {
        tr("tray_turn_on", lang)
    } else {
        tr("tray_turn_off", lang)
    };
    let toggle_radio = MenuItem::with_id(app, "toggle_radio", radio_label, true, None::<&str>)?;
    let refresh = MenuItem::with_id(app, "refresh", tr("tray_refresh", lang), true, None::<&str>)?;
    let startup = CheckMenuItem::with_id(
        app,
        "toggle_autostart",
        tr("tray_autostart", lang),
        true,
        autostart,
        None::<&str>,
    )?;
    let quit = MenuItem::with_id(app, "quit", tr("tray_quit", lang), true, None::<&str>)?;

    menu.append(&toggle_radio)?;
    menu.append(&refresh)?;
    menu.append(&startup)?;
    menu.append(&PredefinedMenuItem::separator(app)?)?;
    menu.append(&quit)?;
    Ok(menu)
}

pub fn update_tray(
    app: &AppHandle<Wry>,
    tray: &TrayIcon<Wry>,
    devices: &[BluetoothDeviceInfo],
    tray_device_address: &str,
    radio_on: Option<bool>,
    autostart: bool,
    lang: &str,
) {
    let primary = pick_tray_battery_device(devices, tray_device_address);
    let level = primary
        .and_then(|d| d.battery.as_ref())
        .and_then(|b| b.primary_level());
    let rgba = render_tray_rgba(level, radio_on);
    let _ = tray.set_icon(Some(Image::new_owned(rgba, 64, 64)));
    let tip = build_tray_tooltip(devices, radio_on, lang);
    let _ = tray.set_tooltip(Some(tip));
    if let Ok(menu) = build_tray_menu(app, devices, radio_on, autostart, lang) {
        let _ = tray.set_menu(Some(menu));
    }
}

pub fn pick_tray_battery_device<'a>(
    devices: &'a [BluetoothDeviceInfo],
    tray_target: &str,
) -> Option<&'a BluetoothDeviceInfo> {
    if !tray_target.is_empty() {
        if let Some(d) = devices
            .iter()
            .find(|d| d.address == tray_target && d.is_connected() && d.battery.is_some())
        {
            return Some(d);
        }
    }
    let connected_with_bat: Vec<&BluetoothDeviceInfo> = devices
        .iter()
        .filter(|d| {
            d.is_connected()
                && d.battery
                    .as_ref()
                    .and_then(|b| b.primary_level())
                    .is_some()
        })
        .collect();
    if connected_with_bat.is_empty() {
        return None;
    }
    connected_with_bat
        .iter()
        .copied()
        .find(|d| d.is_audio)
        .or_else(|| connected_with_bat.first().copied())
}
