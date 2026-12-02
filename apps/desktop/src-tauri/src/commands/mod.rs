use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tauri::{AppHandle, Manager, State};

use crate::error::CommandError;
use crate::ipc::{
    AgentBudgetConfig, AgentCancelResponse, AgentSubmitResponse, AgentTaskDetailResponse,
    AgentTaskListResponse, CancelConversationResponse, ConversationDeleteResponse,
    ConversationDetailResponse, ConversationListResponse, ConversationSingleResponse, EchoResult,
    EmergencyStopResponse, HealthResult, ModelInspectResponse, SettingsResponse,
    SettingsUpdateResponse, SubmitConversationResponse, ToolsListResponse, VoiceAudioTestResponse,
    VoiceCancelResponse, VoiceDevicesResponse, VoiceRecordingStartResponse,
    VoiceRecordingStopResponse, VoiceSpeechSpeakResponse, VoiceSpeechStopResponse,
    VoiceStatusResponse, WorkspaceRootsResponse,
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

// --- M3 Autonomous Agent, Tool Registry & Permission Broker Commands ---

#[tauri::command]
pub fn list_workspace_roots(state: State<'_, AppState>) -> WorkspaceRootsResponse {
    WorkspaceRootsResponse {
        roots: state.supervisor.broker().list_roots(),
    }
}

#[tauri::command]
pub async fn add_workspace_root(
    state: State<'_, AppState>,
    path: String,
) -> Result<WorkspaceRootsResponse, CommandError> {
    let _roots = state
        .supervisor
        .broker()
        .add_root(&path)
        .map_err(|e| CommandError {
            code: "WORKSPACE_BOUNDARY_ERROR".to_string(),
            message: e,
            retryable: false,
        })?;
    let synced = state
        .supervisor
        .sync_workspace_roots()
        .await
        .map_err(|e| e.into_command_error())?;
    Ok(WorkspaceRootsResponse { roots: synced })
}

#[tauri::command]
pub async fn remove_workspace_root(
    state: State<'_, AppState>,
    path: String,
) -> Result<WorkspaceRootsResponse, CommandError> {
    let _roots = state
        .supervisor
        .broker()
        .remove_root(&path)
        .map_err(|e| CommandError {
            code: "WORKSPACE_BOUNDARY_ERROR".to_string(),
            message: e,
            retryable: false,
        })?;
    let synced = state
        .supervisor
        .sync_workspace_roots()
        .await
        .map_err(|e| e.into_command_error())?;
    Ok(WorkspaceRootsResponse { roots: synced })
}

#[tauri::command]
pub async fn list_tools(state: State<'_, AppState>) -> Result<ToolsListResponse, CommandError> {
    state
        .supervisor
        .call_ipc("tools.list", json!({}))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn submit_agent_task(
    state: State<'_, AppState>,
    objective: String,
    conversation_id: Option<String>,
    thinking_enabled: Option<bool>,
    budget: Option<AgentBudgetConfig>,
) -> Result<AgentSubmitResponse, CommandError> {
    if state.supervisor.broker().is_emergency_stopped() {
        return Err(CommandError {
            code: "EMERGENCY_STOP_ACTIVE".to_string(),
            message: "Emergency stop is active; clear it before launching autonomous tasks."
                .to_string(),
            retryable: false,
        });
    }

    let mut params = serde_json::Map::new();
    params.insert("objective".into(), json!(objective));
    if let Some(cid) = conversation_id {
        params.insert("conversation_id".into(), json!(cid));
    }
    if let Some(th) = thinking_enabled {
        params.insert("thinking_enabled".into(), json!(th));
    }
    if let Some(b) = budget {
        params.insert("budget".into(), json!(b));
    }

    state
        .supervisor
        .call_ipc("agent.submit", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn cancel_agent_task(
    state: State<'_, AppState>,
    task_id: String,
    reason: Option<String>,
) -> Result<AgentCancelResponse, CommandError> {
    let mut params = serde_json::Map::new();
    params.insert("task_id".into(), json!(task_id));
    if let Some(r) = reason {
        params.insert("reason".into(), json!(r));
    }
    state
        .supervisor
        .call_ipc("agent.cancel", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn emergency_stop_agent(
    state: State<'_, AppState>,
    active: bool,
    reason: Option<String>,
) -> Result<EmergencyStopResponse, CommandError> {
    state.supervisor.broker().set_emergency_stop(active);
    let mut params = serde_json::Map::new();
    params.insert("active".into(), json!(active));
    if let Some(r) = reason {
        params.insert("reason".into(), json!(r));
    }
    state
        .supervisor
        .call_ipc("agent.emergency_stop", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn list_agent_tasks(
    state: State<'_, AppState>,
    limit: Option<u32>,
) -> Result<AgentTaskListResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(lim) = limit {
        params.insert("limit".into(), json!(lim));
    }
    let mut res: AgentTaskListResponse = state
        .supervisor
        .call_ipc("agent.list", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())?;
    res.emergency_stop_active = state.supervisor.broker().is_emergency_stopped();
    Ok(res)
}

#[tauri::command]
pub async fn get_agent_task(
    state: State<'_, AppState>,
    task_id: String,
) -> Result<AgentTaskDetailResponse, CommandError> {
    state
        .supervisor
        .call_ipc("agent.get", json!({ "task_id": task_id }))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn resolve_task_approval(
    state: State<'_, AppState>,
    task_id: String,
    invocation_id: String,
    approved: bool,
    reason: Option<String>,
) -> Result<Value, CommandError> {
    if state.supervisor.broker().is_emergency_stopped() && approved {
        return Err(CommandError {
            code: "EMERGENCY_STOP_ACTIVE".to_string(),
            message: "Cannot approve operation while emergency stop is active.".to_string(),
            retryable: false,
        });
    }

    state
        .supervisor
        .broker()
        .take_pending_for_task(&invocation_id, &task_id)
        .map_err(|msg| {
            let code = if msg.contains("does not match target task") {
                "INVALID_PARAMS"
            } else {
                "APPROVAL_NOT_FOUND"
            };
            CommandError {
                code: code.to_string(),
                message: msg,
                retryable: false,
            }
        })?;

    state
        .supervisor
        .call_ipc(
            "agent.authorize",
            json!({
                "task_id": task_id,
                "invocation_id": invocation_id,
                "decision": if approved { "allow" } else { "deny" },
                "reason": reason.unwrap_or_else(|| if approved { "Approved by user.".to_string() } else { "Rejected by user.".to_string() }),
                "decided_by": "user_ui",
            }),
        )
        .await
        .map_err(|e| e.into_command_error())
}

// --- M4 Voice Interaction & Local Speech Commands ---

#[derive(Debug, Deserialize)]
pub struct VoiceInputPatch {
    pub voice_enabled: Option<bool>,
    pub microphone_enabled: Option<bool>,
    pub input_device_id: Option<String>,
    pub input_device_name: Option<String>,
    pub stt_model: Option<String>,
    pub stt_language: Option<String>,
    pub vad_silence_ms: Option<u32>,
    pub max_record_sec: Option<u32>,
}

#[derive(Debug, Deserialize)]
pub struct VoiceOutputPatch {
    pub output_device_id: Option<String>,
    pub output_device_name: Option<String>,
    pub tts_voice: Option<String>,
    pub tts_speed: Option<f64>,
    pub auto_speak_responses: Option<bool>,
}

#[tauri::command]
pub async fn voice_get_status(
    state: State<'_, AppState>,
) -> Result<VoiceStatusResponse, CommandError> {
    state
        .supervisor
        .call_ipc("voice.status.get", json!({}))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_list_devices(
    state: State<'_, AppState>,
) -> Result<VoiceDevicesResponse, CommandError> {
    state
        .supervisor
        .call_ipc("voice.devices.list", json!({}))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_configure_input(
    state: State<'_, AppState>,
    patch: VoiceInputPatch,
) -> Result<VoiceStatusResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(v) = patch.voice_enabled {
        params.insert("voice_enabled".into(), json!(v));
    }
    if let Some(v) = patch.microphone_enabled {
        params.insert("microphone_enabled".into(), json!(v));
    }
    if let Some(v) = patch.input_device_id {
        params.insert("input_device_id".into(), json!(v));
    }
    if let Some(v) = patch.input_device_name {
        params.insert("input_device_name".into(), json!(v));
    }
    if let Some(v) = patch.stt_model {
        params.insert("stt_model".into(), json!(v));
    }
    if let Some(v) = patch.stt_language {
        params.insert("stt_language".into(), json!(v));
    }
    if let Some(v) = patch.vad_silence_ms {
        params.insert("vad_silence_ms".into(), json!(v));
    }
    if let Some(v) = patch.max_record_sec {
        params.insert("max_record_sec".into(), json!(v));
    }
    state
        .supervisor
        .call_ipc("voice.input.configure", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_configure_output(
    state: State<'_, AppState>,
    patch: VoiceOutputPatch,
) -> Result<VoiceStatusResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(v) = patch.output_device_id {
        params.insert("output_device_id".into(), json!(v));
    }
    if let Some(v) = patch.output_device_name {
        params.insert("output_device_name".into(), json!(v));
    }
    if let Some(v) = patch.tts_voice {
        params.insert("tts_voice".into(), json!(v));
    }
    if let Some(v) = patch.tts_speed {
        params.insert("tts_speed".into(), json!(v));
    }
    if let Some(v) = patch.auto_speak_responses {
        params.insert("auto_speak_responses".into(), json!(v));
    }
    state
        .supervisor
        .call_ipc("voice.output.configure", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_recording_start(
    state: State<'_, AppState>,
    mode: Option<String>,
    route: Option<String>,
    auto_submit: Option<bool>,
    conversation_id: Option<String>,
    thinking_enabled: Option<bool>,
) -> Result<VoiceRecordingStartResponse, CommandError> {
    if state.supervisor.broker().is_emergency_stopped() {
        return Err(CommandError {
            code: "EMERGENCY_STOP_ACTIVE".to_string(),
            message: "Emergency stop is active; microphone capture is blocked.".to_string(),
            retryable: false,
        });
    }
    let mut params = serde_json::Map::new();
    if let Some(m) = mode {
        params.insert("mode".into(), json!(m));
    }
    if let Some(r) = route {
        params.insert("route".into(), json!(r));
    }
    if let Some(a) = auto_submit {
        params.insert("auto_submit".into(), json!(a));
    }
    if let Some(cid) = conversation_id {
        params.insert("conversation_id".into(), json!(cid));
    }
    if let Some(th) = thinking_enabled {
        params.insert("thinking_enabled".into(), json!(th));
    }
    state
        .supervisor
        .call_ipc("voice.recording.start", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_recording_stop(
    state: State<'_, AppState>,
    recording_id: Option<String>,
) -> Result<VoiceRecordingStopResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(rid) = recording_id {
        params.insert("recording_id".into(), json!(rid));
    }
    state
        .supervisor
        .call_ipc("voice.recording.stop", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_recording_cancel(
    state: State<'_, AppState>,
    recording_id: Option<String>,
    reason: Option<String>,
) -> Result<VoiceCancelResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(rid) = recording_id {
        params.insert("recording_id".into(), json!(rid));
    }
    if let Some(r) = reason {
        params.insert("reason".into(), json!(r));
    }
    state
        .supervisor
        .call_ipc("voice.recording.cancel", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_transcription_cancel(
    state: State<'_, AppState>,
    recording_id: Option<String>,
    reason: Option<String>,
) -> Result<VoiceCancelResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(rid) = recording_id {
        params.insert("recording_id".into(), json!(rid));
    }
    if let Some(r) = reason {
        params.insert("reason".into(), json!(r));
    }
    state
        .supervisor
        .call_ipc("voice.transcription.cancel", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_speech_speak(
    state: State<'_, AppState>,
    text: String,
    voice: Option<String>,
    speed: Option<f64>,
    interrupt_existing: Option<bool>,
) -> Result<VoiceSpeechSpeakResponse, CommandError> {
    if state.supervisor.broker().is_emergency_stopped() {
        return Err(CommandError {
            code: "EMERGENCY_STOP_ACTIVE".to_string(),
            message: "Emergency stop is active; voice output is blocked.".to_string(),
            retryable: false,
        });
    }
    let mut params = serde_json::Map::new();
    params.insert("text".into(), json!(text));
    if let Some(v) = voice {
        params.insert("voice".into(), json!(v));
    }
    if let Some(s) = speed {
        params.insert("speed".into(), json!(s));
    }
    if let Some(i) = interrupt_existing {
        params.insert("interrupt_existing".into(), json!(i));
    }
    state
        .supervisor
        .call_ipc("voice.speech.speak", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_speech_stop(
    state: State<'_, AppState>,
    speech_id: Option<String>,
    reason: Option<String>,
) -> Result<VoiceSpeechStopResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(sid) = speech_id {
        params.insert("speech_id".into(), json!(sid));
    }
    if let Some(r) = reason {
        params.insert("reason".into(), json!(r));
    }
    state
        .supervisor
        .call_ipc("voice.speech.stop", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_wake_word_configure(
    state: State<'_, AppState>,
    enabled: bool,
    model_path: Option<String>,
) -> Result<VoiceStatusResponse, CommandError> {
    let mut params = serde_json::Map::new();
    params.insert("enabled".into(), json!(enabled));
    if let Some(mp) = model_path {
        params.insert("model_path".into(), json!(mp));
    }
    state
        .supervisor
        .call_ipc("voice.wake_word.configure", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}

#[tauri::command]
pub async fn voice_audio_test(
    state: State<'_, AppState>,
    action: Option<String>,
    text: Option<String>,
    duration_ms: Option<u32>,
) -> Result<VoiceAudioTestResponse, CommandError> {
    let mut params = serde_json::Map::new();
    if let Some(a) = action {
        params.insert("action".into(), json!(a));
    }
    if let Some(t) = text {
        params.insert("text".into(), json!(t));
    }
    if let Some(d) = duration_ms {
        params.insert("duration_ms".into(), json!(d));
    }
    state
        .supervisor
        .call_ipc("voice.audio.test", Value::Object(params))
        .await
        .map_err(|e| e.into_command_error())
}
