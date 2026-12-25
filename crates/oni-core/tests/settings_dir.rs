//! `ONI_LCD_SETTINGS_DIR` replaces `%LOCALAPPDATA%\OniThermalLcd` (own test binary: it sets an env var).

#[test]
fn settings_dir_override_replaces_the_data_folder() {
    let dir = tempfile::tempdir().unwrap();
    unsafe { std::env::set_var("ONI_LCD_SETTINGS_DIR", dir.path()) };
    assert_eq!(oni_core::settings::app_data_dir(), dir.path());
    assert_eq!(oni_core::settings::SettingsStore::default_path(), dir.path().join("settings.json"));
    unsafe { std::env::set_var("ONI_LCD_SETTINGS_DIR", "") };
    assert!(oni_core::settings::app_data_dir().ends_with("OniThermalLcd"));
    unsafe { std::env::remove_var("ONI_LCD_SETTINGS_DIR") };
}
