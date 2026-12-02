use serde::Serialize;
use tauri::{AppHandle, Manager, State};

use crate::error::CommandError;
use crate::ipc::{EchoResult, HealthResult};
use crate::lifecycle::{ServiceSnapshot, Supervisor};

#[derive(Debug, Clone, Serialize)]
pub struct ShortcutStatus {
    pub shortcut: String,
    pub registered: bool,
    pub error: Option<String>,
}

pub struct AppState {
    pub supervisor: Supervisor,
    pub shortcut_status: ShortcutStatus,
}

#[tauri::command]
pub fn get_service_snapshot(state: State<'_, AppState>) -> ServiceSnapshot {
    state.supervisor.snapshot()
}

#[tauri::command]
pub async fn check_service_health(
    state: State<'_, AppState>,
) -> Result<HealthResult, CommandError> {
    state
        .supervisor
        .check_health()
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn send_echo_message(
    state: State<'_, AppState>,
    message: String,
) -> Result<EchoResult, CommandError> {
    state
        .supervisor
        .send_echo(message)
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn restart_intelligence_service(
    state: State<'_, AppState>,
) -> Result<ServiceSnapshot, CommandError> {
    state
        .supervisor
        .restart()
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub fn get_shortcut_status(state: State<'_, AppState>) -> ShortcutStatus {
    state.shortcut_status.clone()
}

#[tauri::command]
pub fn toggle_window_visibility(app: AppHandle) -> Result<bool, CommandError> {
    if let Some(window) = app.get_webview_window("main") {
        let visible = window.is_visible().unwrap_or(true);
        if visible {
            window.hide().map_err(|e| CommandError {
                code: "WINDOW_ERROR".to_string(),
                message: e.to_string(),
                retryable: false,
            })?;
            Ok(false)
        } else {
            window.show().map_err(|e| CommandError {
                code: "WINDOW_ERROR".to_string(),
                message: e.to_string(),
                retryable: false,
            })?;
            let _ = window.set_focus();
            Ok(true)
        }
    } else {
        Err(CommandError {
            code: "WINDOW_NOT_FOUND".to_string(),
            message: "Main window is unavailable".to_string(),
            retryable: false,
        })
    }
}
