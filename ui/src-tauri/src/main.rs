// minimal tauri 2 entrypoint, shell plugin covers sidecar spawning
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

// a portable copy has a `portable.flag` file next to the executable and never updates itself:
// the updater would otherwise install over it as if it were an installed app
#[tauri::command]
fn is_portable() -> bool {
    std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(|dir| dir.join("portable.flag").exists()))
        .unwrap_or(false)
}

fn main() {
    let builder = tauri::Builder::default().plugin(tauri_plugin_shell::init());

    #[cfg(desktop)]
    let builder = builder
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_updater::Builder::new().build());

    builder
        .invoke_handler(tauri::generate_handler![is_portable])
        .run(tauri::generate_context!())
        .expect("failed to run harness ui");
}
