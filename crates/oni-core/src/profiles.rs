//! `profiles.py` + `profile_package.normalize_profile_name`.

use crate::settings::{AppSettings, DisplayProfile};

pub const MAX_USER_PROFILES: usize = 20;
pub const LIMIT_MESSAGE: &str = "You can save up to 20 profiles. Delete an existing profile before creating another.";

#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum ProfileError {
    #[error("profile name cannot be empty")]
    Empty,
    #[error("profile name contains control characters")]
    ControlCharacters,
    #[error("profile '{0}' already exists")]
    Exists(String),
    #[error("profile '{0}' does not exist")]
    Missing(String),
    #[error("{}", LIMIT_MESSAGE)]
    Limit,
}

/// Collapse whitespace, reject empty / control characters, cap at 80 characters.
pub fn normalize_profile_name(value: &str) -> Result<String, ProfileError> {
    let v = value.split_whitespace().collect::<Vec<_>>().join(" ");
    if v.is_empty() {
        return Err(ProfileError::Empty);
    }
    if v.chars().any(|c| (c as u32) < 32) {
        return Err(ProfileError::ControlCharacters);
    }
    Ok(v.chars().take(80).collect())
}

/// `safe_filename`: profile name usable as a file name.
pub fn safe_filename(value: &str) -> String {
    let name = normalize_profile_name(value).unwrap_or_default();
    let mut out = String::new();
    let mut in_bad = false;
    for c in name.chars() {
        if "<>:\"/\\|?*".contains(c) {
            if !in_bad {
                out.push('_');
            }
            in_bad = true;
        } else {
            out.push(c);
            in_bad = false;
        }
    }
    let trimmed = out.trim_matches(|c| c == ' ' || c == '.').to_string();
    if trimmed.is_empty() { "Profile".into() } else { trimmed }
}

pub fn user_profile_count(settings: &AppSettings, device: Option<&str>) -> usize {
    settings.profiles.iter().filter(|(name, devs)| name.as_str() != "Default" && device.is_none_or(|d| devs.contains_key(d))).count()
}

pub fn save_device_profile(settings: &mut AppSettings, name: &str, device: &str, profile: &DisplayProfile, overwrite: bool) -> Result<String, ProfileError> {
    let name = normalize_profile_name(name)?;
    let exists = settings.profiles.get(&name).is_some_and(|d| d.contains_key(device));
    if exists && !overwrite {
        return Err(ProfileError::Exists(name));
    }
    if !exists && name != "Default" && user_profile_count(settings, Some(device)) >= MAX_USER_PROFILES {
        return Err(ProfileError::Limit);
    }
    settings.profiles.entry(name.clone()).or_default().insert(device.to_string(), profile.clone());
    settings.active_profile = name.clone();
    Ok(name)
}

pub fn rename_profile(settings: &mut AppSettings, old: &str, new: &str, overwrite: bool) -> Result<String, ProfileError> {
    let new = normalize_profile_name(new)?;
    if !settings.profiles.contains_key(old) {
        return Err(ProfileError::Missing(old.into()));
    }
    if new != old && settings.profiles.contains_key(&new) && !overwrite {
        return Err(ProfileError::Exists(new));
    }
    let value = settings.profiles.shift_remove(old).expect("present");
    if let Some(existing) = settings.profiles.get_mut(&new) {
        existing.extend(value);
    } else {
        settings.profiles.insert(new.clone(), value);
    }
    if settings.active_profile == old {
        settings.active_profile = new.clone();
    }
    Ok(new)
}

pub fn duplicate_profile(settings: &mut AppSettings, source: &str, target: &str) -> Result<String, ProfileError> {
    let target = normalize_profile_name(target)?;
    if settings.profiles.contains_key(&target) {
        return Err(ProfileError::Exists(target));
    }
    if target != "Default" && user_profile_count(settings, None) >= MAX_USER_PROFILES {
        return Err(ProfileError::Limit);
    }
    let copy = settings.profiles.get(source).cloned().ok_or_else(|| ProfileError::Missing(source.into()))?;
    settings.profiles.insert(target.clone(), copy);
    Ok(target)
}

pub fn delete_profile(settings: &mut AppSettings, name: &str) -> Result<(), ProfileError> {
    if name == "Default" || settings.profiles.shift_remove(name).is_none() {
        return Err(ProfileError::Missing(name.into()));
    }
    if settings.active_profile == name {
        settings.active_profile = "Default".into();
    }
    Ok(())
}
