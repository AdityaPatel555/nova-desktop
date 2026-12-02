use serde::Serialize;
use thiserror::Error;

#[derive(Debug, Error, Clone, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum NovaError {
    #[error("IPC protocol error [{code}]: {message}")]
    IpcProtocol {
        code: String,
        message: String,
        retryable: bool,
    },
    #[error("IPC transport error: {message}")]
    Transport { message: String },
    #[error("IPC request timed out after {timeout_ms} ms")]
    Timeout { timeout_ms: u64 },
    #[error("Python intelligence service is unavailable: {message}")]
    ServiceUnavailable { message: String },
    #[error("Process supervisor error: {message}")]
    Process { message: String },
}

impl NovaError {
    pub fn into_command_error(self) -> CommandError {
        match self {
            NovaError::IpcProtocol {
                code,
                message,
                retryable,
            } => CommandError {
                code,
                message,
                retryable,
            },
            NovaError::Transport { message } => CommandError {
                code: "TRANSPORT_ERROR".to_string(),
                message,
                retryable: true,
            },
            NovaError::Timeout { timeout_ms } => CommandError {
                code: "IPC_TIMEOUT".to_string(),
                message: format!("Request timed out after {timeout_ms} ms"),
                retryable: true,
            },
            NovaError::ServiceUnavailable { message } => CommandError {
                code: "SERVICE_UNAVAILABLE".to_string(),
                message,
                retryable: true,
            },
            NovaError::Process { message } => CommandError {
                code: "PROCESS_ERROR".to_string(),
                message,
                retryable: false,
            },
        }
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct CommandError {
    pub code: String,
    pub message: String,
    pub retryable: bool,
}
