use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tauri::{AppHandle, Manager, State};

use crate::error::CommandError;
use crate::ipc::{
    CancelConversationResponse, ConversationDeleteResponse, ConversationDetailResponse,
    ConversationListResponse, ConversationSingleResponse, EchoResult, HealthResult,
    ModelInspectResponse, SettingsResponse, SettingsUpdateResponse, SubmitConversationResponse,
};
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

#[derive(Debug, Deserialize)]
pub struct SettingsPatch {
    pub model: Option<String>,
    pub host: Option<String>,
    pub context_length: Option<u32>,
    pub keep_alive: Option<String>,
    pub temperature: Option<f64>,
    pub thinking_enabled: Option<bool>,
    pub system_prompt: Option<String>,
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

pub fn toggle_or_focus_window_impl(app: &AppHandle) -> Result<bool, CommandError> {
    let Some(window) = app.get_webview_window("main") else {
        return Err(CommandError {
            code: "WINDOW_NOT_FOUND".to_string(),
            message: "Main window is unavailable".to_string(),
            retryable: false,
        });
    };

    let visible = window.is_visible().unwrap_or(false);
    let minimized = window.is_minimized().unwrap_or(false);

    if visible && !minimized {
        window.hide().map_err(|e| CommandError {
            code: "WINDOW_ERROR".to_string(),
            message: e.to_string(),
            retryable: false,
        })?;
        Ok(false)
    } else {
        if minimized {
            window.unminimize().map_err(|e| CommandError {
                code: "WINDOW_ERROR".to_string(),
                message: e.to_string(),
                retryable: false,
            })?;
        }
        window.show().map_err(|e| CommandError {
            code: "WINDOW_ERROR".to_string(),
            message: e.to_string(),
            retryable: false,
        })?;
        let _ = window.set_focus();
        Ok(true)
    }
}

#[tauri::command]
pub fn toggle_window_visibility(app: AppHandle) -> Result<bool, CommandError> {
    toggle_or_focus_window_impl(&app)
}

#[tauri::command]
pub fn hide_main_window(app: AppHandle) -> Result<(), CommandError> {
    let Some(window) = app.get_webview_window("main") else {
        return Err(CommandError {
            code: "WINDOW_NOT_FOUND".to_string(),
            message: "Main window is unavailable".to_string(),
            retryable: false,
        });
    };
    window.hide().map_err(|e| CommandError {
        code: "WINDOW_ERROR".to_string(),
        message: e.to_string(),
        retryable: false,
    })
}

// --- M2 Conversational & Model Settings Commands ---

#[tauri::command]
pub async fn list_conversations(
    state: State<'_, AppState>,
    limit: Option<u32>,
    search: Option<String>,
) -> Result<ConversationListResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(lim) = limit {
        params.insert("limit".into(), json!(lim));
    }
    if let Some(s) = search {
        params.insert("search".into(), json!(s));
    }
    state
        .supervisor
        .call_ipc("conversation.list", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn create_conversation(
    state: State<'_, AppState>,
    title: Option<String>,
    model: Option<String>,
    thinking_enabled: Option<bool>,
) -> Result<ConversationSingleResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(t) = title {
        params.insert("title".into(), json!(t));
    }
    if let Some(m) = model {
        params.insert("model".into(), json!(m));
    }
    if let Some(th) = thinking_enabled {
        params.insert("thinking_enabled".into(), json!(th));
    }
    state
        .supervisor
        .call_ipc("conversation.create", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn get_conversation(
    state: State<'_, AppState>,
    conversation_id: String,
) -> Result<ConversationDetailResponse, CommandError> {
    state
        .supervisor
        .call_ipc(
            "conversation.get",
            json!({ "conversation_id": conversation_id }),
        )
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn rename_conversation(
    state: State<'_, AppState>,
    conversation_id: String,
    title: String,
) -> Result<ConversationSingleResponse, CommandError> {
    state
        .supervisor
        .call_ipc(
            "conversation.rename",
            json!({ "conversation_id": conversation_id, "title": title }),
        )
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn delete_conversation(
    state: State<'_, AppState>,
    conversation_id: String,
) -> Result<ConversationDeleteResponse, CommandError> {
    state
        .supervisor
        .call_ipc(
            "conversation.delete",
            json!({ "conversation_id": conversation_id }),
        )
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn submit_conversation_message(
    state: State<'_, AppState>,
    conversation_id: Option<String>,
    content: String,
    thinking_enabled: Option<bool>,
    session_id: Option<String>,
) -> Result<SubmitConversationResponse, CommandError> {
    let mut params = serde_json::Map::new();
    params.insert("content".into(), json!(content));
    if let Some(cid) = conversation_id {
        params.insert("conversation_id".into(), json!(cid));
    }
    if let Some(th) = thinking_enabled {
        params.insert("thinking_enabled".into(), json!(th));
    }
    if let Some(sid) = session_id {
        params.insert("session_id".into(), json!(sid));
    }
    state
        .supervisor
        .call_ipc("conversation.submit", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn cancel_conversation_generation(
    state: State<'_, AppState>,
    session_id: Option<String>,
    conversation_id: Option<String>,
) -> Result<CancelConversationResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(sid) = session_id {
        params.insert("session_id".into(), json!(sid));
    }
    if let Some(cid) = conversation_id {
        params.insert("conversation_id".into(), json!(cid));
    }
    state
        .supervisor
        .call_ipc("conversation.cancel", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn get_model_settings(
    state: State<'_, AppState>,
) -> Result<SettingsResponse, CommandError> {
    state
        .supervisor
        .call_ipc("settings.get", json!({}))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn update_model_settings(
    state: State<'_, AppState>,
    patch: SettingsPatch,
) -> Result<SettingsUpdateResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(v) = patch.model {
        params.insert("model".into(), json!(v));
    }
    if let Some(v) = patch.host {
        params.insert("host".into(), json!(v));
    }
    if let Some(v) = patch.context_length {
        params.insert("context_length".into(), json!(v));
    }
    if let Some(v) = patch.keep_alive {
        params.insert("keep_alive".into(), json!(v));
    }
    if let Some(v) = patch.temperature {
        params.insert("temperature".into(), json!(v));
    }
    if let Some(v) = patch.thinking_enabled {
        params.insert("thinking_enabled".into(), json!(v));
    }
    if let Some(v) = patch.system_prompt {
        params.insert("system_prompt".into(), json!(v));
    }
    state
        .supervisor
        .call_ipc("settings.update", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn inspect_ollama_model(
    state: State<'_, AppState>,
    model: Option<String>,
) -> Result<ModelInspectResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(m) = model {
        params.insert("model".into(), json!(m));
    }
    state
        .supervisor
        .call_ipc("models.inspect", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}
