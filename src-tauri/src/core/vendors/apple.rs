//! Apple AirPods & Beats BLE Continuity (0x004C) battery & model parser.

use crate::models::{now_epoch_secs, BatteryInfo, BatterySource};

pub const APPLE_COMPANY_ID: u16 = 0x004C;

fn apple_model_name(model_id: u16) -> &'static str {
    match model_id {
        0x0220 => "AirPods (1st Gen)",
        0x0F20 => "AirPods (2nd Gen)",
        0x1320 => "AirPods (3rd Gen)",
        0x1920 => "AirPods (4th Gen)",
        0x1B20 => "AirPods (4th Gen ANC)",
        0x0E20 => "AirPods Pro",
        0x1420 => "AirPods Pro (2nd Gen)",
        0x2420 => "AirPods Pro (2nd Gen USB-C)",
        0x0A20 => "AirPods Max",
        0x1F20 => "AirPods Max (USB-C)",
        0x0320 => "Powerbeats3",
        0x0520 => "BeatsX",
        0x0620 => "Beats Solo3",
        0x0920 => "Beats Studio3",
        0x0B20 => "Powerbeats Pro",
        0x0C20 => "Beats Solo Pro",
        0x0D20 => "Powerbeats 4",
        0x1020 => "Beats Flex",
        0x1120 => "Beats Studio Buds",
        0x1220 => "Beats Fit Pro",
        0x1620 => "Beats Studio Buds+",
        0x1720 => "Beats Studio Pro",
        0x2520 => "Beats Solo 4",
        0x2620 => "Beats Solo Buds",
        _ => "AirPods / Beats",
    }
}

fn is_single_headset_model(model_id: u16) -> bool {
    matches!(
        model_id,
        0x0A20 | 0x1F20 | 0x0620 | 0x0920 | 0x0C20 | 0x1720 | 0x2520 | 0x0520 | 0x1020
    )
}

/// Parse Apple Continuity Proximity Pairing (0x07) BLE manufacturer data (27+ bytes).
pub fn parse_apple_continuity(company_id: u16, data: &[u8]) -> Option<BatteryInfo> {
    if company_id != APPLE_COMPANY_ID || data.len() < 27 {
        return None;
    }
    if data[0] != 0x07 || data[1] != 0x19 {
        return None;
    }

    let model_id = ((data[3] as u16) << 8) | (data[4] as u16);
    let model_name = apple_model_name(model_id);

    let status = data[5];
    let is_flipped = (status & 0x02) == 0;

    let mut raw_left = (data[6] >> 4) & 0x0F;
    let mut raw_right = data[6] & 0x0F;
    let charge_flags = (data[7] >> 4) & 0x0F;
    let raw_case = data[7] & 0x0F;

    let mut r_chg = (charge_flags & 0x01) != 0;
    let mut l_chg = (charge_flags & 0x02) != 0;
    let c_chg = (charge_flags & 0x04) != 0;

    if is_flipped {
        std::mem::swap(&mut raw_left, &mut raw_right);
        std::mem::swap(&mut l_chg, &mut r_chg);
    }

    let decode = |nibble: u8| -> Option<u8> {
        if nibble <= 10 {
            Some((nibble * 10).min(100))
        } else {
            None
        }
    };

    let left = decode(raw_left);
    let right = decode(raw_right);
    let case = decode(raw_case);

    if left.is_none() && right.is_none() && case.is_none() {
        return None;
    }

    if is_single_headset_model(model_id) {
        let single = left.or(right).or(case);
        return Some(BatteryInfo {
            level: single,
            is_charging: l_chg || r_chg || c_chg,
            source: BatterySource::Adv,
            protocol_label: "Apple BLE".to_string(),
            model_hint: model_name.to_string(),
            updated_at: now_epoch_secs(),
            ..Default::default()
        });
    }

    let primary = match (left, right) {
        (Some(l), Some(r)) => Some(l.min(r)),
        (Some(l), None) => Some(l),
        (None, Some(r)) => Some(r),
        (None, None) => case,
    };

    Some(BatteryInfo {
        level: primary,
        left,
        right,
        case,
        is_charging: l_chg || r_chg,
        left_charging: l_chg,
        right_charging: r_chg,
        case_charging: c_chg,
        source: BatterySource::Adv,
        protocol_label: "Apple BLE".to_string(),
        model_hint: model_name.to_string(),
        updated_at: now_epoch_secs(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_apple_airpods_models_and_flags() {
        let mut payload = [0u8; 27];
        payload[0] = 0x07;
        payload[1] = 0x19;
        payload[3] = 0x14;
        payload[4] = 0x20; // AirPods Pro (2nd Gen)
        payload[5] = 0x02; // not flipped
        payload[6] = (8 << 4) | 9;
        payload[7] = (0x04 << 4) | 6;

        let info = parse_apple_continuity(APPLE_COMPANY_ID, &payload).expect("apple parse");
        assert_eq!(info.left, Some(80));
        assert_eq!(info.right, Some(90));
        assert_eq!(info.case, Some(60));
        assert!(info.case_charging);
        assert_eq!(info.model_hint, "AirPods Pro (2nd Gen)");
        assert_eq!(info.format_short("盒"), "L 80% · R 90% · 盒 60%⚡");

        // Flipped bit test
        payload[5] = 0x00;
        let flipped = parse_apple_continuity(APPLE_COMPANY_ID, &payload).expect("flipped parse");
        assert_eq!(flipped.left, Some(90));
        assert_eq!(flipped.right, Some(80));
    }
}
