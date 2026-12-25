//! Shared-memory / snapshot decoders (`sensors/providers.py`). Element sizes and offsets come from
//! each mapping's own header so newer revisions with tail fields still decode; unknown shorter
//! layouts fail closed.

#![allow(clippy::type_complexity)]

use serde_json::Value as Json;

use crate::model::{SensorDefinition, SensorValue, Value};
use crate::provider::PollError;

#[derive(Debug, Clone, PartialEq)]
pub struct Record {
    pub id: String,
    pub name: String,
    pub category: String,
    pub unit: String,
    pub value: Value,
    pub canonical_key: String,
}

fn bad(msg: &str) -> PollError { PollError::Other(format!("ValueError: {msg}")) }

fn u32_at(d: &[u8], o: usize) -> u32 { u32::from_le_bytes(d[o..o + 4].try_into().unwrap()) }

fn bounds(d: &[u8], offset: usize, size: usize, count: usize) -> Result<(), PollError> {
    if size == 0 || offset.checked_add(size.checked_mul(count).ok_or_else(|| bad("overflow"))?).is_none_or(|end| end > d.len()) {
        return Err(bad("shared-memory table exceeds snapshot bounds"));
    }
    Ok(())
}

const CP1252: [char; 32] = ['€', '\u{81}', '‚', 'ƒ', '„', '…', '†', '‡', 'ˆ', '‰', 'Š', '‹', 'Œ', '\u{8d}', 'Ž', '\u{8f}', '\u{90}', '‘', '’', '“', '”', '•', '–', '—', '˜', '™', 'š', '›', 'œ', '\u{9d}', 'ž', 'Ÿ'];

/// NUL-terminated string: UTF-8, else Windows-1252 (Afterburner writes "\xb0C").
pub fn cstring(raw: &[u8]) -> String {
    let raw = &raw[..raw.iter().position(|&b| b == 0).unwrap_or(raw.len())];
    match std::str::from_utf8(raw) {
        Ok(s) => s.trim().to_string(),
        Err(_) => raw.iter().map(|&b| if (0x80..0xA0).contains(&b) { CP1252[(b - 0x80) as usize] } else { b as char }).collect::<String>().trim().to_string(),
    }
}

pub fn category(name: &str, unit: &str) -> String {
    let l = name.to_lowercase();
    let c = if l.contains("gpu") { "GPU" } else if l.contains("cpu") || l.contains("core") { "CPU" } else if l.contains("memory") || l.contains("ram") { "Memory" }
        else if l.contains("fan") || unit.eq_ignore_ascii_case("rpm") { "Fan" } else if l.contains("network") || l.contains("download") || l.contains("upload") { "Network" }
        else if l.contains("drive") || l.contains("ssd") || l.contains("hdd") { "Storage" } else if l.contains("fps") || l.contains("frame") { "Framerate" } else { "Other" };
    c.into()
}

pub fn canonical(name: &str, unit: &str) -> String {
    let lowered: String = name.chars().filter(|c| c.is_alphanumeric()).flat_map(char::to_lowercase).collect();
    const ALIASES: [(&[&str], &str); 7] = [
        (&["cpuusage", "totalcpuusage"], "cpu.usage"), (&["gpuusage", "gpu1usage"], "gpu.usage"), (&["gputemperature", "gputemp"], "gpu.temperature"),
        (&["cpupackagetemperature", "cputemperature", "cputemp"], "cpu.temperature"), (&["framerate", "fps"], "game.fps"), (&["frametime"], "game.frametime"),
        (&["memoryusage", "ramusage"], "memory.usage"),
    ];
    for (names, c) in ALIASES {
        if names.contains(&lowered.as_str()) {
            return c.into();
        }
    }
    let u: String = unit.chars().filter(|c| c.is_alphanumeric()).flat_map(char::to_lowercase).collect();
    format!("{lowered}.{u}")
}

fn rec(id: String, name: String, category: String, unit: String, value: Value, canonical_key: String) -> Record { Record { id, name, category, unit, value, canonical_key } }

/// HWiNFO Shared Memory v2 (`Global\HWiNFO_SENS_SM2`). Returns records and "version.revision".
pub fn hwinfo(d: &[u8]) -> Result<(Vec<Record>, String, usize, usize), PollError> {
    if d.len() < 44 || &d[..4] != b"HWiS" {
        return Err(bad("not a HWiNFO snapshot"));
    }
    let version = format!("{}.{}", u32_at(d, 4), u32_at(d, 8));
    let (s_off, s_size, s_count) = (u32_at(d, 20) as usize, u32_at(d, 24) as usize, u32_at(d, 28) as usize);
    let (r_off, r_size, r_count) = (u32_at(d, 32) as usize, u32_at(d, 36) as usize, u32_at(d, 40) as usize);
    if s_size < 264 || r_size < 300 {
        return Err(bad("unsupported HWiNFO element layout"));
    }
    bounds(d, s_off, s_size, s_count)?;
    bounds(d, r_off, r_size, r_count)?;
    let sensors: Vec<String> = (0..s_count).map(|i| {
        let b = s_off + i * s_size;
        let (orig, user) = (cstring(&d[b + 8..b + 136]), cstring(&d[b + 136..b + 264]));
        if user.is_empty() { orig } else { user }
    }).collect();
    let mut out = Vec::with_capacity(r_count + 4);
    for i in 0..r_count {
        let b = r_off + i * r_size;
        let (sensor_index, reading_id) = (u32_at(d, b + 4) as usize, u32_at(d, b + 8));
        let (orig, user, unit) = (cstring(&d[b + 12..b + 140]), cstring(&d[b + 140..b + 268]), cstring(&d[b + 268..b + 284]));
        let value = f64::from_le_bytes(d[b + 284..b + 292].try_into().unwrap());
        let sensor_name = sensors.get(sensor_index).cloned().unwrap_or_default();
        let name = if !user.is_empty() { user } else if !orig.is_empty() { orig } else { format!("Reading {reading_id}") };
        let cat = if sensor_name.is_empty() { category(&name, &unit) } else { sensor_name };
        let can = canonical(&name, &unit);
        out.push(rec(format!("{sensor_index}:{reading_id}"), name, cat, unit, Value::Number(value), can));
    }
    append_vram_totals(&mut out);
    Ok((out, version, s_count, r_count))
}

/// Derive VRAM used/total (GB) from HWiNFO's per-adapter "GPU Memory Available/Allocated" MB pair.
pub fn append_vram_totals(records: &mut Vec<Record>) {
    let mut by_adapter: std::collections::BTreeMap<String, (Option<f64>, Option<f64>)> = Default::default();
    for r in records.iter() {
        let n = r.name.to_lowercase();
        if n != "gpu memory available" && n != "gpu memory allocated" {
            continue;
        }
        let Some(v) = r.value.as_f64() else { continue };
        if !r.unit.eq_ignore_ascii_case("mb") || v < 0.0 {
            continue;
        }
        let e = by_adapter.entry(r.category.clone()).or_default();
        if n.contains("available") { e.0 = Some(v) } else { e.1 = Some(v) }
    }
    for (index, (cat, pair)) in by_adapter.into_iter().enumerate() {
        if let (Some(avail), Some(alloc)) = pair {
            records.push(rec(format!("derived-vram-used:{index}"), "GPU Memory Used".into(), cat.clone(), "GB".into(), Value::Number(alloc / 1024.0), "gpu.memory_used".into()));
            records.push(rec(format!("derived-vram-total:{index}"), "GPU Memory Total".into(), cat, "GB".into(), Value::Number((avail + alloc) / 1024.0), "gpu.memory_total".into()));
        }
    }
}

/// MSI Afterburner `MAHMSharedMemory` (signature 'MAHM' stored as b"MHAM"; 0xDEAD while closing).
pub fn afterburner(d: &[u8]) -> Result<Vec<Record>, PollError> {
    if d.len() >= 4 && d[..4] == [0xAD, 0xDE, 0, 0] {
        return Ok(Vec::new());
    }
    if d.len() < 20 || !(&d[..4] == b"MHAM" || &d[..4] == b"MAHM") {
        return Err(bad("not an Afterburner snapshot"));
    }
    let (version, header, count, entry) = (u32_at(d, 4), u32_at(d, 8) as usize, u32_at(d, 12) as usize, u32_at(d, 16) as usize);
    if !(20..=d.len()).contains(&header) || entry < 64 {
        return Err(bad(&format!("unsupported MAHM layout version {version:#x}")));
    }
    bounds(d, header, entry, count)?;
    let (name_span, unit_span, value_offset) = if entry > 5 * 260 + 3 { ((0, 260), (260, 520), 5 * 260) } else { ((0, 32), (32, 48), 112) };
    if entry < value_offset + 4 {
        return Err(bad("truncated MAHM entry"));
    }
    let mut out = Vec::new();
    for i in 0..count {
        let e = &d[header + i * entry..header + (i + 1) * entry];
        let name = cstring(&e[name_span.0..name_span.1]);
        let unit = cstring(&e[unit_span.0..unit_span.1]);
        if name.is_empty() {
            continue;
        }
        let v = f32::from_le_bytes(e[value_offset..value_offset + 4].try_into().unwrap());
        if v.is_nan() || v.abs() >= 3.0e38 {
            continue;
        }
        let (cat, can) = (category(&name, &unit), canonical(&name, &unit));
        out.push(rec(name.clone(), name, cat, unit, Value::Number(v as f64), can));
    }
    Ok(out)
}

/// RTSS `RTSSSharedMemoryV2`: FPS and frame time per hooked application.
pub fn rtss(d: &[u8]) -> Result<Vec<Record>, PollError> {
    if d.len() < 4 || &d[..4] != b"RTSS" {
        return Err(bad("not an RTSS snapshot"));
    }
    if d.len() < 20 {
        return Err(bad("truncated RTSS header"));
    }
    let (version, entry, off, count) = (u32_at(d, 4), u32_at(d, 8) as usize, u32_at(d, 12) as usize, u32_at(d, 16) as usize);
    if entry < 284 {
        return Err(bad(&format!("unsupported RTSS ABI version {version:#x}")));
    }
    bounds(d, off, entry, count)?;
    let mut out = Vec::new();
    for i in 0..count {
        let b = off + i * entry;
        let pid = u32_at(d, b);
        if pid == 0 {
            continue;
        }
        let app = { let n = cstring(&d[b + 4..b + 264]); if n.is_empty() { format!("PID {pid}") } else { n } };
        let (t0, t1, frames, ft_us) = (u32_at(d, b + 268), u32_at(d, b + 272), u32_at(d, b + 276), u32_at(d, b + 280));
        if t1 > t0 && frames > 0 {
            out.push(rec(format!("{pid}.fps"), format!("{app} FPS"), "Framerate".into(), "FPS".into(), Value::Number(frames as f64 * 1000.0 / (t1 - t0) as f64), "game.fps".into()));
        }
        if ft_us > 0 {
            out.push(rec(format!("{pid}.frametime"), format!("{app} Frametime"), "Framerate".into(), "ms".into(), Value::Number(ft_us as f64 / 1000.0), "game.frametime".into()));
        }
    }
    Ok(out)
}

fn number_or_text(raw: &str) -> Value {
    let cleaned = raw.trim().replace(',', ".");
    cleaned.parse::<f64>().map(Value::Number).unwrap_or_else(|_| Value::Text(raw.trim().to_string()))
}

/// AIDA64 External Applications XML (`AIDA64_SensorValues`): every leaf element is a record.
pub fn aida64(text: &str) -> Result<Vec<Record>, PollError> {
    let text = text.split('\0').next().unwrap_or("").trim();
    if text.is_empty() {
        return Ok(Vec::new());
    }
    if text.starts_with('{') || text.starts_with('[') {
        return structured(&serde_json::from_str(text).map_err(|e| bad(&e.to_string()))?);
    }
    use quick_xml::events::Event;
    // AIDA64 writes a forest of <sys>/<temp>... elements without a single root (the Python
    // ElementTree parse rejected that); wrap it once when there is no single root element.
    let wrapped = if text.starts_with("<root>") { text.to_string() } else { format!("<root>{text}</root>") };
    let mut reader = quick_xml::Reader::from_str(&wrapped);
    // (tag, attributes, text, has_children, element index in document order; the root is 0)
    let mut stack: Vec<(String, Vec<(String, String)>, String, bool, usize)> = Vec::new();
    let mut out = Vec::new();
    let mut index = 0usize;
    let attrs = |e: &quick_xml::events::BytesStart| -> Vec<(String, String)> {
        e.attributes().flatten().map(|a| (String::from_utf8_lossy(a.key.as_ref()).to_lowercase(), a.unescape_value().map(|v| v.to_string()).unwrap_or_default())).collect()
    };
    let emit = |tag: &str, at: &[(String, String)], text: &str, index: usize, out: &mut Vec<Record>| {
        let get = |k: &str| at.iter().find(|(n, _)| n == k).map(|(_, v)| v.clone()).filter(|v| !v.is_empty());
        let id = get("id").or_else(|| get("key")).unwrap_or_else(|| format!("{tag}:{index}"));
        let name = get("label").or_else(|| get("name")).or_else(|| get("description")).unwrap_or_else(|| id.clone());
        let unit = get("unit").unwrap_or_default();
        let raw = get("value").unwrap_or_else(|| text.trim().to_string());
        let (cat, can) = (category(&name, &unit), canonical(&name, &unit));
        out.push(rec(id, name, cat, unit, number_or_text(&raw), can));
    };
    loop {
        match reader.read_event() {
            Ok(Event::Start(e)) => {
                if let Some(parent) = stack.last_mut() {
                    parent.3 = true;
                }
                stack.push((String::from_utf8_lossy(e.name().as_ref()).into_owned(), attrs(&e), String::new(), false, index));
                index += 1;
            }
            Ok(Event::Empty(e)) => {
                if let Some(parent) = stack.last_mut() {
                    parent.3 = true;
                }
                if !stack.is_empty() {
                    emit(&String::from_utf8_lossy(e.name().as_ref()), &attrs(&e), "", index, &mut out);
                }
                index += 1;
            }
            Ok(Event::Text(t)) => {
                if let Some(top) = stack.last_mut() {
                    top.2.push_str(&t.unescape().map(|s| s.into_owned()).unwrap_or_default());
                }
            }
            Ok(Event::End(_)) => {
                if let Some((tag, at, text, has_children, i)) = stack.pop()
                    && !has_children && !stack.is_empty() {
                        emit(&tag, &at, &text, i, &mut out);
                    }
            }
            Ok(Event::Eof) => break,
            Err(e) => return Err(bad(&e.to_string())),
            _ => {}
        }
    }
    Ok(out)
}

/// Decoded fixture / JSON records (`_structured_records`).
pub fn structured(v: &Json) -> Result<Vec<Record>, PollError> {
    let list = match v {
        Json::Object(m) => m.get("sensors").or_else(|| m.get("values")).cloned().unwrap_or_else(|| Json::Array(vec![v.clone()])),
        other => other.clone(),
    };
    let Json::Array(items) = list else { return Err(bad("snapshot is not a sensor-record sequence")) };
    items.iter().map(|r| {
        let m = r.as_object().ok_or_else(|| bad("snapshot contains a non-record entry"))?;
        let s = |k: &str| m.get(k).map(|v| match v { Json::String(s) => s.clone(), Json::Null => String::new(), o => o.to_string() }).unwrap_or_default();
        let id = { let i = s("id"); if i.trim().is_empty() { s("name") } else { i } }.trim().to_string();
        let name = { let n = s("name"); if n.trim().is_empty() { id.clone() } else { n.trim().to_string() } };
        if id.is_empty() {
            return Err(bad("sensor record lacks id/name"));
        }
        let unit = s("unit");
        let cat = { let c = s("category"); if c.is_empty() { category(&name, &unit) } else { c } };
        let value = match m.get("value") { Some(Json::Number(n)) => Value::Number(n.as_f64().unwrap_or(f64::NAN)), Some(Json::String(t)) => Value::Text(t.clone()), Some(Json::Bool(b)) => Value::Number(*b as u8 as f64), _ => Value::None };
        Ok(rec(id, name, cat, unit, value, s("canonical_key")))
    }).collect()
}

/// `_record_value`.
pub fn to_values(provider: &str, records: Vec<Record>, timestamp: f64) -> Vec<SensorValue> {
    records.into_iter().map(|r| SensorValue::at(SensorDefinition { id: r.id, provider: provider.into(), name: r.name, category: r.category, unit: r.unit, canonical_key: r.canonical_key, description: String::new() }, r.value, timestamp)).collect()
}

/// Core Temp v2 shared memory (`CoreTempMappingObjectEx`, `_pack_ = 4`).
pub const CORE_TEMP_SIZE: usize = 256 * 4 + 128 * 4 + 4 + 4 + 256 * 4 + 4 * 4 + 100 + 4 + 4 + 128 * 4 + 128 * 4 + 256 * 4;

pub fn core_temp(d: &[u8]) -> Result<Vec<Record>, PollError> {
    if d.len() < CORE_TEMP_SIZE {
        return Err(PollError::NotFound("Core Temp shared-memory structure is incomplete".into()));
    }
    let f32_at = |o: usize| f32::from_le_bytes(d[o..o + 4].try_into().unwrap());
    let load = 0;
    let tj_max = 1024;
    let core_count = u32_at(d, 1536) as usize;
    let cpu_count = u32_at(d, 1540) as usize;
    let temps = 1544;
    let after_temps = temps + 1024;
    let (vid, speed, _fsb, mult) = (f32_at(after_temps), f32_at(after_temps + 4), f32_at(after_temps + 8), f32_at(after_temps + 12));
    let name_off = after_temps + 16;
    let flags = name_off + 100;
    let (fahrenheit, delta) = (d[flags], d[flags + 1]);
    let version = u32_at(d, flags + 4);
    let power_off = flags + 8 + 512;
    if version != 2 || !(1..=256).contains(&core_count) || !(1..=128).contains(&cpu_count) {
        return Err(PollError::NotFound("Core Temp shared-memory layout is unsupported".into()));
    }
    let mut out = Vec::new();
    let add = |out: &mut Vec<Record>, key: &str, name: &str, value: f64, unit: &str| {
        if value.is_finite() {
            out.push(rec(key.into(), name.into(), "CPU".into(), unit.into(), Value::Number(value), key.into()));
        }
    };
    let model = cstring(&d[name_off..name_off + 100]);
    if !model.is_empty() {
        out.push(rec("cpu.model".into(), "CPU Model".into(), "CPU".into(), String::new(), Value::Text(model), "cpu.model".into()));
    }
    let count = (core_count * cpu_count).min(256);
    let round2 = |v: f64| (v * 100.0).round() / 100.0;
    let mut temperatures = Vec::new();
    let mut loads = Vec::new();
    for i in 0..count {
        let mut t = f32_at(temps + i * 4) as f64;
        if delta != 0 {
            t = u32_at(d, tj_max + (i / core_count).min(127) * 4) as f64 - t;
        } else if fahrenheit != 0 {
            t = (t - 32.0) * 5.0 / 9.0;
        }
        if t.is_finite() && (-20.0..=150.0).contains(&t) {
            temperatures.push(t);
        }
        let l = u32_at(d, load + i * 4);
        if l <= 100 {
            loads.push(l as f64);
        }
    }
    if !temperatures.is_empty() {
        add(&mut out, "cpu.temperature", "CPU Temperature", round2(temperatures.iter().sum::<f64>() / temperatures.len() as f64), "°C");
    }
    if !loads.is_empty() {
        add(&mut out, "cpu.usage", "CPU Utilization", round2(loads.iter().sum::<f64>() / loads.len() as f64), "%");
    }
    if speed > 0.0 && speed < 100000.0 {
        add(&mut out, "cpu.clock", "CPU Clock", round2(speed as f64), "MHz");
    }
    let power = f32_at(power_off);
    if d[flags + 3] != 0 && (0.0..10000.0).contains(&power) {
        add(&mut out, "cpu.power", "CPU Power", round2(power as f64), "W");
    }
    let _ = (vid, mult);
    Ok(out)
}
