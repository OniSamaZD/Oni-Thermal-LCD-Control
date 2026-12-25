//! Windows: embed the ONI icon (resource 1 — GPUI's window icon and Explorer's file icon) and version
//! information into `oni.exe`. Other targets build without resources.

use std::path::PathBuf;

fn main() {
    let manifest = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").expect("manifest dir"));
    let icon = manifest.join("../../assets/ui/oni-thermal-lcd-icon.ico");
    println!("cargo:rerun-if-changed={}", icon.display());
    println!("cargo:rerun-if-changed=build.rs");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    let version = std::env::var("CARGO_PKG_VERSION").unwrap_or_else(|_| "0.0.0".into());
    let rc = resource_script(&version, &icon.canonicalize().unwrap_or(icon));
    let out = PathBuf::from(std::env::var("OUT_DIR").expect("out dir")).join("oni.rc");
    std::fs::write(&out, rc).expect("write oni.rc");
    // only the shipped app gets the resources (not oni-shots / oni-idle-probe)
    match embed_resource::compile_for(&out, ["oni"], embed_resource::NONE) {
        embed_resource::CompilationResult::Ok | embed_resource::CompilationResult::NotWindows => {}
        other => println!("cargo:warning=oni.exe icon / version info not embedded: {other}"),
    }
}

fn resource_script(version: &str, icon: &std::path::Path) -> String {
    let mut parts: Vec<u16> = version.split(['.', '-', '+']).take(3).map(|p| p.parse().unwrap_or(0)).collect();
    parts.resize(3, 0);
    let num = format!("{},{},{},0", parts[0], parts[1], parts[2]);
    let dotted = format!("{}.{}.{}.0", parts[0], parts[1], parts[2]);
    let icon = icon.to_string_lossy().trim_start_matches(r"\\?\").replace('\\', "/");
    format!(
        r#"#pragma code_page(65001)
1 ICON "{icon}"

1 VERSIONINFO
FILEVERSION {num}
PRODUCTVERSION {num}
FILEFLAGSMASK 0x3fL
FILEFLAGS 0x0L
FILEOS 0x40004L
FILETYPE 0x1L
FILESUBTYPE 0x0L
BEGIN
    BLOCK "StringFileInfo"
    BEGIN
        BLOCK "040904b0"
        BEGIN
            VALUE "CompanyName", "Oni Thermal LCD contributors"
            VALUE "FileDescription", "ONI Thermal LCD Control"
            VALUE "FileVersion", "{dotted}"
            VALUE "InternalName", "oni"
            VALUE "LegalCopyright", "Copyright (c) 2026 Oni Thermal LCD contributors. MIT License."
            VALUE "OriginalFilename", "oni.exe"
            VALUE "ProductName", "ONI Thermal LCD Control"
            VALUE "ProductVersion", "{version}"
        END
    END
    BLOCK "VarFileInfo"
    BEGIN
        VALUE "Translation", 0x409, 1200
    END
END
"#
    )
}
