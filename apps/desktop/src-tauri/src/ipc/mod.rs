use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::error::NovaError;

pub const PROTOCOL_VERSION: &str = "1.1";
pub const PROTOCOL_MAJOR: u64 = 1;
pub const MAX_MESSAGE_BYTES: usize = 1_048_576; // 1 MiB

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RequestEnvelope {
    pub protocol_version: String,
    pub id: String,
    pub method: String,
    #[serde(default)]
    pub params: Value,
}

impl RequestEnvelope {
    pub fn new(id: impl Into<String>, method: impl Into<String>, params: Value) -> Self {
        Self {
            protocol_version: PROTOCOL_VERSION.to_string(),
            id: id.into(),
            method: method.into(),
            params,
        }
    }

    pub fn to_ndjson_line(&self) -> Result<String, NovaError> {
        let mut line = serde_json::to_string(self).map_err(|e| NovaError::Transport {
            message: format!("Failed to serialize IPC request: {e}"),
        })?;
        if line.len() > MAX_MESSAGE_BYTES {
            return Err(NovaError::IpcProtocol {
                code: "MESSAGE_TOO_LARGE".to_string(),
                message: format!(
                    "Outbound IPC request ({} bytes) exceeds limit ({MAX_MESSAGE_BYTES} bytes)",
                    line.len()
                ),
                retryable: false,
            });
        }
        line.push('\n');
        Ok(line)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ErrorDetail {
    pub code: String,
    pub message: String,
    #[serde(default)]
    pub retryable: bool,
    #[serde(default)]
    pub details: Option<Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ResponseEnvelope {
    pub protocol_version: String,
    pub id: String,
    pub result: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ErrorEnvelope {
    pub protocol_version: String,
    pub id: Option<String>,
    pub error: ErrorDetail,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EventEnvelope {
    pub protocol_version: String,
    pub event: String,
    pub sequence: u64,
    #[serde(default)]
    pub correlation_id: Option<String>,
    #[serde(default)]
    pub payload: Value,
}

#[derive(Debug, Clone)]
pub enum IncomingMessage {
    Response(ResponseEnvelope),
    Error(ErrorEnvelope),
    Event(EventEnvelope),
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HandshakeResult {
    pub protocol_version: String,
    pub service_name: String,
    pub service_version: String,
    pub python_version: String,
    pub pid: u32,
    pub capabilities: Vec<String>,
    pub methods: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OllamaStatus {
    pub reachable: bool,
    pub base_url: String,
    pub target_model: String,
    pub target_model_installed: bool,
    pub installed_models: Vec<String>,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HealthResult {
    pub status: String,
    pub protocol_version: String,
    pub pid: u32,
    pub uptime_seconds: f64,
    pub ollama: OllamaStatus,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EchoResult {
    pub echo: String,
    pub correlation_id: String,
    pub received_at: String,
    pub pid: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ShutdownResult {
    pub accepted: bool,
    pub reason: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationSummary {
    pub id: String,
    pub title: String,
    pub created_at: String,
    pub updated_at: String,
    pub model: String,
    pub provider: String,
    pub thinking_enabled: bool,
    pub message_count: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MessageRecord {
    pub id: String,
    pub conversation_id: String,
    pub role: String,
    pub content: String,
    pub created_at: String,
    pub status: String,
    pub prompt_tokens: Option<u64>,
    pub completion_tokens: Option<u64>,
    pub total_duration_ms: Option<f64>,
    pub model: Option<String>,
    pub error_message: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationListResponse {
    pub conversations: Vec<ConversationSummary>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationSingleResponse {
    pub conversation: ConversationSummary,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationDetailResponse {
    pub conversation: ConversationSummary,
    pub messages: Vec<MessageRecord>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationDeleteResponse {
    pub deleted: bool,
    pub conversation_id: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SubmitConversationResponse {
    pub accepted: bool,
    pub session_id: String,
    pub conversation_id: String,
    pub conversation_created: bool,
    pub conversation: ConversationSummary,
    pub user_message: MessageRecord,
    pub assistant_message: MessageRecord,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CancelConversationResponse {
    pub cancelled: bool,
    pub session_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModelSettings {
    pub provider: String,
    pub model: String,
    pub host: String,
    pub context_length: u32,
    pub keep_alive: String,
    pub temperature: f64,
    pub thinking_enabled: bool,
    pub system_prompt: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SettingsResponse {
    pub settings: ModelSettings,
    pub ollama: OllamaStatus,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SettingsUpdateResponse {
    pub settings: ModelSettings,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModelInspection {
    pub model: String,
    pub family: Option<String>,
    pub parameter_size: Option<String>,
    pub quantization_level: Option<String>,
    pub capabilities: Vec<String>,
    pub declared_context_length: Option<u64>,
    pub license_hint: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModelInspectResponse {
    pub ollama: OllamaStatus,
    pub model_info: Option<ModelInspection>,
}

// --- M3 Autonomous Agent & Tool Execution Types ---

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentBudgetConfig {
    pub max_steps: Option<u32>,
    pub max_tool_calls: Option<u32>,
    pub max_retries: Option<u32>,
    pub max_runtime_sec: Option<f64>,
    pub max_tool_output_bytes: Option<u32>,
    pub max_planning_iterations: Option<u32>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolMetadata {
    pub name: String,
    pub wire_name: String,
    pub version: String,
    pub description: String,
    pub permission_category: String,
    pub risk_level: String,
    pub timeout_sec: f64,
    pub idempotent: bool,
    pub reversible: bool,
    pub cancellable: bool,
    pub input_schema: Value,
    pub output_schema: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentStepRecord {
    pub id: String,
    pub task_id: String,
    pub step_index: u32,
    pub title: String,
    pub status: String,
    pub detail: Option<String>,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolInvocationRecord {
    pub id: String,
    pub task_id: String,
    pub step_index: u32,
    pub tool_name: String,
    pub sanitized_args: Value,
    pub category: String,
    pub risk_level: String,
    pub reversible: bool,
    pub permission_decision: String,
    pub decision_reason: Option<String>,
    pub approved_by: Option<String>,
    pub status: String,
    pub result_summary: Option<String>,
    pub output_hash: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
    pub duration_ms: Option<f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ApprovalRequestRecord {
    pub id: String,
    pub task_id: String,
    pub invocation_id: String,
    pub tool_name: String,
    pub target_resource: String,
    pub reason: String,
    pub risk_level: String,
    pub reversible: bool,
    pub status: String,
    pub decided_by: Option<String>,
    pub created_at: String,
    pub decided_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AuditEventRecord {
    pub id: String,
    pub task_id: String,
    pub event_type: String,
    pub actor: String,
    pub summary: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentTaskRecord {
    pub id: String,
    pub conversation_id: Option<String>,
    pub objective: String,
    pub status: String,
    pub plan: Vec<String>,
    pub plan_rationale: Option<String>,
    pub model: String,
    pub provider: String,
    pub max_steps: u32,
    pub max_tool_calls: u32,
    pub max_runtime_sec: f64,
    pub step_count: u32,
    pub tool_call_count: u32,
    pub approval_required_count: u32,
    pub started_at: String,
    pub completed_at: Option<String>,
    pub updated_at: String,
    pub summary: Option<String>,
    pub verification_status: Option<String>,
    pub verification_summary: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentSubmitResponse {
    pub accepted: bool,
    pub task: AgentTaskRecord,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentCancelResponse {
    pub cancelled: bool,
    pub task_id: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentTaskListResponse {
    pub tasks: Vec<AgentTaskRecord>,
    pub emergency_stop_active: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentTaskDetailResponse {
    pub task: AgentTaskRecord,
    pub steps: Vec<AgentStepRecord>,
    pub invocations: Vec<ToolInvocationRecord>,
    pub approvals: Vec<ApprovalRequestRecord>,
    pub audit_events: Vec<AuditEventRecord>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolsListResponse {
    pub tools: Vec<ToolMetadata>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkspaceRootsResponse {
    pub roots: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EmergencyStopResponse {
    pub active: bool,
    pub cancelled_tasks: Vec<String>,
}

pub fn check_protocol_version(version: &str) -> Result<(), NovaError> {
    let Some((major_str, minor_str)) = version.split_once('.') else {
        return Err(NovaError::IpcProtocol {
            code: "UNSUPPORTED_PROTOCOL_VERSION".to_string(),
            message: format!("Malformed protocol version '{version}'"),
            retryable: false,
        });
    };
    let Ok(major) = major_str.parse::<u64>() else {
        return Err(NovaError::IpcProtocol {
            code: "UNSUPPORTED_PROTOCOL_VERSION".to_string(),
            message: format!("Invalid major version in '{version}'"),
            retryable: false,
        });
    };
    if minor_str.parse::<u64>().is_err() {
        return Err(NovaError::IpcProtocol {
            code: "UNSUPPORTED_PROTOCOL_VERSION".to_string(),
            message: format!("Invalid minor version in '{version}'"),
            retryable: false,
        });
    }
    if major != PROTOCOL_MAJOR {
        return Err(NovaError::IpcProtocol {
            code: "UNSUPPORTED_PROTOCOL_VERSION".to_string(),
            message: format!(
                "Incompatible protocol major version {major}; expected {PROTOCOL_MAJOR}.x"
            ),
            retryable: false,
        });
    }
    Ok(())
}

pub fn parse_incoming_line(line: &str) -> Result<IncomingMessage, NovaError> {
    let trimmed = line.trim_end_matches(&['\r', '\n'][..]);
    if trimmed.len() > MAX_MESSAGE_BYTES {
        return Err(NovaError::IpcProtocol {
            code: "MESSAGE_TOO_LARGE".to_string(),
            message: format!(
                "Inbound IPC message ({} bytes) exceeds limit ({MAX_MESSAGE_BYTES} bytes)",
                trimmed.len()
            ),
            retryable: false,
        });
    }
    let val: Value = serde_json::from_str(trimmed).map_err(|e| NovaError::IpcProtocol {
        code: "PARSE_ERROR".to_string(),
        message: format!("Malformed JSON from Python service: {e}"),
        retryable: false,
    })?;

    let version = val
        .get("protocol_version")
        .and_then(Value::as_str)
        .ok_or_else(|| NovaError::IpcProtocol {
            code: "INVALID_RESPONSE".to_string(),
            message: "Missing 'protocol_version' in IPC message".to_string(),
            retryable: false,
        })?;
    check_protocol_version(version)?;

    if val.get("event").is_some() {
        let evt: EventEnvelope =
            serde_json::from_value(val).map_err(|e| NovaError::IpcProtocol {
                code: "INVALID_EVENT".to_string(),
                message: format!("Invalid event envelope: {e}"),
                retryable: false,
            })?;
        return Ok(IncomingMessage::Event(evt));
    }

    if val.get("error").is_some() {
        let err_env: ErrorEnvelope =
            serde_json::from_value(val).map_err(|e| NovaError::IpcProtocol {
                code: "INVALID_ERROR_ENVELOPE".to_string(),
                message: format!("Invalid error envelope: {e}"),
                retryable: false,
            })?;
        return Ok(IncomingMessage::Error(err_env));
    }

    if val.get("result").is_some() {
        let res: ResponseEnvelope =
            serde_json::from_value(val).map_err(|e| NovaError::IpcProtocol {
                code: "INVALID_RESPONSE".to_string(),
                message: format!("Invalid response envelope: {e}"),
                retryable: false,
            })?;
        return Ok(IncomingMessage::Response(res));
    }

    Err(NovaError::IpcProtocol {
        code: "INVALID_MESSAGE".to_string(),
        message: "Unknown IPC envelope shape".to_string(),
        retryable: false,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_response_event_and_error() {
        let resp = parse_incoming_line(
            r#"{"protocol_version":"1.0","id":"req_1","result":{"echo":"hi"}}"#,
        )
        .expect("should parse response");
        assert!(matches!(resp, IncomingMessage::Response(r) if r.id == "req_1"));

        let evt = parse_incoming_line(
            r#"{"protocol_version":"1.0","event":"service.ready","sequence":1,"payload":{}}"#,
        )
        .expect("should parse event");
        assert!(matches!(evt, IncomingMessage::Event(e) if e.event == "service.ready"));

        let err = parse_incoming_line(
            r#"{"protocol_version":"1.0","id":"req_2","error":{"code":"METHOD_NOT_FOUND","message":"nope","retryable":false}}"#,
        )
        .expect("should parse error");
        assert!(matches!(err, IncomingMessage::Error(e) if e.error.code == "METHOD_NOT_FOUND"));
    }

    #[test]
    fn rejects_major_version_mismatch_and_malformed_json() {
        let bad_ver = parse_incoming_line(r#"{"protocol_version":"2.0","id":"req_1","result":{}}"#);
        assert!(matches!(
            bad_ver,
            Err(NovaError::IpcProtocol { code, .. }) if code == "UNSUPPORTED_PROTOCOL_VERSION"
        ));

        let bad_json = parse_incoming_line("{not valid json");
        assert!(matches!(
            bad_json,
            Err(NovaError::IpcProtocol { code, .. }) if code == "PARSE_ERROR"
        ));
    }
}
