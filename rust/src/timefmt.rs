//! 零依赖 UTC 时间格式化（Howard Hinnant civil-from-days 算法）。

use std::time::{SystemTime, UNIX_EPOCH};

fn civil_from_days(z: i64) -> (i64, u32, u32) {
    let z = z + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = y + i64::from(m <= 2);
    (year, m as u32, d as u32)
}

fn unix_secs_to_parts(secs: i64) -> (i64, u32, u32, u32, u32, u32) {
    let days = secs.div_euclid(86_400);
    let sod = secs.rem_euclid(86_400) as u32;
    let (year, month, day) = civil_from_days(days);
    let hour = sod / 3600;
    let min = (sod % 3600) / 60;
    let sec = sod % 60;
    (year, month, day, hour, min, sec)
}

fn now_unix_secs() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs() as i64)
}

/// 返回当前 UTC 时间 `YYYY-MM-DDTHH:MM:SSZ`。
pub fn now_iso_utc() -> String {
    let (y, m, d, hh, mm, ss) = unix_secs_to_parts(now_unix_secs());
    format!("{y:04}-{m:02}-{d:02}T{hh:02}:{mm:02}:{ss:02}Z")
}

/// 返回当前 UTC 日期 `YYYYMMDD`。
pub fn today_ymd_utc() -> String {
    let (y, m, d, _, _, _) = unix_secs_to_parts(now_unix_secs());
    format!("{y:04}{m:02}{d:02}")
}

/// 将 Unix 秒格式化为 `YYYYMMDD`（用于快照命名）。
pub fn ymd_utc_from_unix(secs: i64) -> String {
    let (y, m, d, _, _, _) = unix_secs_to_parts(secs);
    format!("{y:04}{m:02}{d:02}")
}
