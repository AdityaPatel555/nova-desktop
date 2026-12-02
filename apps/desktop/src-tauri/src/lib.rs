pub mod commands;
pub mod error;
pub mod ipc;
pub mod lifecycle;
pub mod platform;
pub mod process_manager;
pub mod security;

use std::sync::Arc;

use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    AppHandle, Emitter, Manager, RunEvent,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

use crate::commands::{
    add_workspace_root, cancel_agent_task, cancel_conversation_generation, check_service_health,
    create_conversation, delete_conversation, emergency_stop_agent, get_agent_task,
    get_conversation, get_model_settings, get_service_snapshot, get_shortcut_status,
    hide_main_window, inspect_ollama_model, list_agent_tasks, list_conversations, list_tools,
    list_workspace_roots, remove_workspace_root, rename_conversation, resolve_task_approval,
    restart_intelligence_service, send_echo_message, submit_agent_task,
    submit_conversation_message, toggle_or_focus_window_impl, toggle_window_visibility,
    update_model_settings, voice_audio_test, voice_configure_input, voice_configure_output,
    voice_get_status, voice_list_devices, voice_recording_cancel, voice_recording_start,
    voice_recording_stop, voice_speech_speak, voice_speech_stop, voice_transcription_cancel,
    voice_wake_word_configure, AppState, ShortcutStatus,
};
use crate::ipc::EventEnvelope;
use crate::lifecycle::{ServiceSnapshot, Supervisor, SupervisorSink};
use crate::platform::DEFAULT_GLOBAL_SHORTCUT;
use crate::process_manager::SidecarLaunchConfig;

struct TauriSink {
    app: AppHandle,
}

impl SupervisorSink for TauriSink {
    fn on_snapshot(&self, snapshot: ServiceSnapshot) {
        let _ = self.app.emit("nova://service-status", snapshot);
    }

    fn on_event(&self, event: EventEnvelope) {
        let _ = self.app.emit("nova://service-event", event);
    }
}

fn toggle_or_focus_window(app: &AppHandle) {
    let _ = toggle_or_focus_window_impl(app);
}

fn setup_tray(app: &AppHandle) -> Result<(), String> {
    let show_item = MenuItem::with_id(app, "toggle", "Show / Hide NOVA", true, None::<&str>)
        .map_err(|e| e.to_string())?;
    let restart_item = MenuItem::with_id(
        app,
        "restart",
        "Restart Intelligence Service",
        true,
        None::<&str>,
    )
    .map_err(|e| e.to_string())?;
    let quit_item = MenuItem::with_id(app, "quit", "Quit NOVA", true, None::<&str>)
        .map_err(|e| e.to_string())?;

    let menu = Menu::with_items(app, &[&show_item, &restart_item, &quit_item])
        .map_err(|e| e.to_string())?;

    let mut builder = TrayIconBuilder::with_id("nova-tray")
        .menu(&menu)
        .tooltip("NOVA — Local AI Assistant")
        .on_menu_event(|app, event| match event.id().as_ref() {
            "toggle" => toggle_or_focus_window(app),
            "restart" => {
                if let Some(state) = app.try_state::<AppState>() {
                    let sup = state.supervisor.clone();
                    tauri::async_runtime::spawn(async move {
                        let _ = sup.restart().await;
                    });
                }
            }
            "quit" => {
                app.exit(0);
            }
            _ => {}
        });

    if let Some(icon) = app.default_window_icon().cloned() {
        builder = builder.icon(icon);
    }

    builder.build(app).map_err(|e| e.to_string())?;
    Ok(())
}

fn setup_global_shortcut(app: &AppHandle) -> ShortcutStatus {
    let shortcut = std::env::var("NOVA_GLOBAL_SHORTCUT")
        .unwrap_or_else(|_| DEFAULT_GLOBAL_SHORTCUT.to_string());

    let reg_result =
        app.global_shortcut()
            .on_shortcut(shortcut.as_str(), |app, _shortcut, event| {
                if event.state == ShortcutState::Pressed {
                    toggle_or_focus_window(app);
                    let _ = app.emit("nova://shortcut-triggered", ());
                }
            });

    match reg_result {
        Ok(()) => ShortcutStatus {
            shortcut,
            registered: true,
            error: None,
        },
        Err(err) => ShortcutStatus {
            shortcut,
            registered: false,
            error: Some(err.to_string()),
        },
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .setup(|app| {
            let handle = app.handle().clone();
            let config = SidecarLaunchConfig::discover_dev_default().unwrap_or_else(|e| {
                eprintln!("[nova-host] {e}");
                SidecarLaunchConfig {
                    program: std::path::PathBuf::from("python"),
                    args: vec!["-m".to_string(), "nova".to_string()],
                    working_dir: std::env::current_dir().unwrap_or_else(|_| ".".into()),
                    env: vec![],
                }
            });

            let sink = Arc::new(TauriSink {
                app: handle.clone(),
            });
            let supervisor = Supervisor::new(config, sink);
            let shortcut_status = setup_global_shortcut(&handle);

            if let Err(err) = setup_tray(&handle) {
                eprintln!("[nova-host] Tray setup warning: {err}");
            }

            let startup_sup = supervisor.clone();
            tauri::async_runtime::spawn(async move {
                if let Err(err) = startup_sup.start().await {
                    eprintln!("[nova-host] Failed to start Python service: {err}");
                }
            });

            app.manage(AppState {
                supervisor,
                shortcut_status,
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_service_snapshot,
            check_service_health,
            send_echo_message,
            restart_intelligence_service,
            get_shortcut_status,
            toggle_window_visibility,
            hide_main_window,
            list_conversations,
            create_conversation,
            get_conversation,
            rename_conversation,
            delete_conversation,
            submit_conversation_message,
            cancel_conversation_generation,
            get_model_settings,
            update_model_settings,
            inspect_ollama_model,
            list_workspace_roots,
            add_workspace_root,
            remove_workspace_root,
            list_tools,
            submit_agent_task,
            cancel_agent_task,
            emergency_stop_agent,
            list_agent_tasks,
            get_agent_task,
            resolve_task_approval,
            voice_get_status,
            voice_list_devices,
            voice_configure_input,
            voice_configure_output,
            voice_recording_start,
            voice_recording_stop,
            voice_recording_cancel,
            voice_transcription_cancel,
            voice_speech_speak,
            voice_speech_stop,
            voice_wake_word_configure,
            voice_audio_test,
        ])
        .build(tauri::generate_context!())
        .expect("error while building NOVA tauri application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<AppState>() {
                let sup = state.supervisor.clone();
                tauri::async_runtime::block_on(async move {
                    sup.shutdown().await;
                });
            }
        }
    });
}
