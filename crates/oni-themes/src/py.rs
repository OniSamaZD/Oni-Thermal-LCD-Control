//! Small helpers that reproduce the Python behaviour the original app relies on (coercions, rounding,
//! truthiness, JSON number shapes), so documents round-trip exactly like they do in the Python app.

use serde_json::{Number, Value};

/// Python's `round(x)`: round half to even.
pub fn round_half_even(x: f64) -> f64 {
    if !x.is_finite() {
        return x;
    }
    let r = x.round();
    if (x - x.trunc()).abs() == 0.5 {
        // tie: pick the even neighbour
        let t = x.trunc();
        if (t as i64) % 2 == 0 { t } else { t + x.signum() }
    } else {
        r
    }
}

/// `round(x)` returning an integer.
pub fn pyround(x: f64) -> i64 { round_half_even(x) as i64 }

/// `round(x, digits)`: Python rounds the exact binary value (correctly rounded, ties to even), which is what
/// Rust's fixed-precision formatting does.
pub fn round_digits(x: f64, digits: i32) -> f64 {
    if !x.is_finite() || digits < 0 {
        return x;
    }
    format!("{x:.prec$}", prec = digits as usize).parse().unwrap_or(x)
}

/// Python truthiness of a JSON value (`bool(value)`).
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().is_some_and(|f| f != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// `float(value)` (numbers, booleans and numeric strings), None when Python would raise.
pub fn py_float(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        Value::String(s) => parse_py_float(s),
        _ => None,
    }
}

fn parse_py_float(s: &str) -> Option<f64> {
    let t = s.trim().replace('_', "");
    match t.to_ascii_lowercase().as_str() {
        "nan" | "+nan" | "-nan" => return Some(f64::NAN),
        "inf" | "+inf" | "infinity" | "+infinity" => return Some(f64::INFINITY),
        "-inf" | "-infinity" => return Some(f64::NEG_INFINITY),
        _ => {}
    }
    t.parse::<f64>().ok()
}

/// `int(value)`: integers, booleans, integral floats (Python truncates floats; callers that reject
/// non-integral floats check that themselves) and integer strings.
pub fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(*b as i64),
        Value::Number(n) => n.as_i64().or_else(|| n.as_u64().map(|u| u as i64)).or_else(|| n.as_f64().filter(|f| f.is_finite()).map(|f| f.trunc() as i64)),
        Value::String(s) => s.trim().replace('_', "").parse::<i64>().ok(),
        _ => None,
    }
}

/// True for a JSON float that is not integral (Python `isinstance(value, float) and not value.is_integer()`).
pub fn is_nonintegral_float(v: &Value) -> bool {
    matches!(v, Value::Number(n) if n.is_f64() && n.as_f64().is_some_and(|f| f.fract() != 0.0))
}

pub fn num(f: f64) -> Value { Number::from_f64(f).map(Value::Number).unwrap_or(Value::Null) }

/// `str(value)` for the scalar values themes carry.
pub fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() } else { py_float_repr(n.as_f64().unwrap_or(0.0)) }
        }
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

/// Python `repr(float)` / `str(float)`.
pub fn py_float_repr(f: f64) -> String {
    if f.is_nan() {
        return "nan".into();
    }
    if f.is_infinite() {
        return if f > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if f == f.trunc() && f.abs() < 1e16 {
        return format!("{f:.1}");
    }
    let s = format!("{f}");
    if s.contains('e') { s } else { s }
}

/// `f"{value:.{p}f}"`.
pub fn fixed(value: f64, precision: usize) -> String {
    let s = format!("{value:.precision$}");
    // Python prints "-0.0" for negative zero, as Rust does; nothing else to adjust.
    s
}

/// Slice a string to at most `limit` characters (Python `value[:limit]`).
pub fn take_chars(s: &str, limit: usize) -> String { s.chars().take(limit).collect() }

/// Python `str.casefold()` approximation (lowercase).
pub fn casefold(s: &str) -> String { s.to_lowercase() }

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn banker() {
        assert_eq!(round_half_even(0.5), 0.0);
        assert_eq!(round_half_even(1.5), 2.0);
        assert_eq!(round_half_even(2.5), 2.0);
        assert_eq!(round_half_even(-0.5), -0.0);
        assert_eq!(round_half_even(-1.5), -2.0);
        assert_eq!(round_half_even(2.4), 2.0);
        assert_eq!(fixed(64.25, 1), "64.2");
        assert_eq!(py_float_repr(48.0), "48.0");
    }
}
