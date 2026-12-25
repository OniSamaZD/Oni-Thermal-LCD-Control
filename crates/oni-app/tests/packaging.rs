//! Rust-side checks for `tools/package.ps1`: everything the portable folder is assembled from exists and
//! is well-formed, so a package built on the PC cannot silently miss its icon, licenses or themes.

use std::path::{Path, PathBuf};

fn repo() -> PathBuf { Path::new(env!("CARGO_MANIFEST_DIR")).join("../..").canonicalize().unwrap() }

#[test]
fn icon_is_a_multi_size_ico_with_256px() {
    let ico = std::fs::read(repo().join("assets/ui/oni-thermal-lcd-icon.ico")).expect("icon");
    assert_eq!(&ico[..4], &[0, 0, 1, 0], "ICONDIR header (reserved 0, type 1 = icon)");
    let count = u16::from_le_bytes([ico[4], ico[5]]) as usize;
    assert!(count >= 4, "{count} sizes");
    let sizes: Vec<u32> = (0..count).map(|i| { let w = ico[6 + i * 16]; if w == 0 { 256 } else { w as u32 } }).collect();
    for want in [16, 32, 48, 256] { assert!(sizes.contains(&want), "{want}px missing from {sizes:?}"); }
    // every entry's image lies inside the file
    for i in 0..count {
        let e = &ico[6 + i * 16..6 + (i + 1) * 16];
        let len = u32::from_le_bytes([e[8], e[9], e[10], e[11]]) as usize;
        let off = u32::from_le_bytes([e[12], e[13], e[14], e[15]]) as usize;
        assert!(off + len <= ico.len());
    }
}

#[test]
fn release_exe_uses_the_windows_gui_subsystem() {
    let main = std::fs::read_to_string(repo().join("crates/oni-app/src/main.rs")).unwrap();
    assert!(main.starts_with(r#"#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]"#));
    let build = std::fs::read_to_string(repo().join("crates/oni-app/build.rs")).unwrap();
    // GPUI loads the window icon from resource 1; only the shipped binary gets it
    assert!(build.contains("1 ICON") && build.contains("1 VERSIONINFO") && build.contains(r#"compile_for(&out, ["oni"]"#));
}

#[test]
fn package_inputs_exist() {
    let r = repo();
    let script = std::fs::read_to_string(r.join("tools/package.ps1")).expect("tools/package.ps1");
    for f in ["LICENSE", "assets/fonts/Inter-LICENSE.txt", "packaging/licenses/LGPL-2.1.txt", "packaging/licenses/GPL-3.0.txt"] {
        assert!(r.join(f).is_file(), "{f}");
        assert!(script.contains(&f.replace('/', "\\")), "package.ps1 does not copy {f}");
    }
    assert!(std::fs::read_to_string(r.join("assets/fonts/Inter-LICENSE.txt")).unwrap().contains("SIL Open Font License"));
    assert!(std::fs::read_to_string(r.join("packaging/licenses/LGPL-2.1.txt")).unwrap().contains("GNU LESSER GENERAL PUBLIC LICENSE"));
    let themes = r.join("crates/oni-themes/assets/sensor-themes");
    assert!(std::fs::read_dir(&themes).unwrap().flatten().filter(|e| e.path().join("theme.json").is_file()).count() >= 10, "built-in themes");
    assert!(script.contains(r"crates\oni-themes\assets\sensor-themes") && script.contains(r"assets\sensor-themes"));
    // version info needs a numeric x.y.z
    let v: Vec<u16> = env!("CARGO_PKG_VERSION").split('.').map(|p| p.parse().unwrap()).collect();
    assert_eq!(v.len(), 3);
}
