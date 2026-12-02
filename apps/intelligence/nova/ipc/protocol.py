"""Pydantic IPC v1.1 message envelopes and method contracts."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROTOCOL_VERSION = "1.1"
PROTOCOL_MAJOR = 1
MAX_MESSAGE_BYTES = 1_048_576  # 1 MiB per NDJSON message line
VERSION_RE = re.compile(r"^([0-9]+)\.([0-9]+)$")
DEFAULT_SYSTEM_PROMPT = (
    "You are NOVA, a calm, accurate local-first desktop AI assistant. "
    "Answer clearly and concisely. Do not claim to have executed desktop tools or external actions."
)


class ErrorCode:
    PARSE_ERROR = "PARSE_ERROR"
    MESSAGE_TOO_LARGE = "MESSAGE_TOO_LARGE"
    INVALID_REQUEST = "INVALID_REQUEST"
    UNSUPPORTED_PROTOCOL_VERSION = "UNSUPPORTED_PROTOCOL_VERSION"
    METHOD_NOT_FOUND = "METHOD_NOT_FOUND"
    INVALID_PARAMS = "INVALID_PARAMS"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    SHUTTING_DOWN = "SHUTTING_DOWN"
    CANCELLED = "CANCELLED"
    OLLAMA_UNREACHABLE = "OLLAMA_UNREACHABLE"
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    GENERATION_TIMEOUT = "GENERATION_TIMEOUT"
    STREAM_INTERRUPTED = "STREAM_INTERRUPTED"
    OLLAMA_MALFORMED_RESPONSE = "OLLAMA_MALFORMED_RESPONSE"
    CONVERSATION_NOT_FOUND = "CONVERSATION_NOT_FOUND"
    CONVERSATION_BUSY = "CONVERSATION_BUSY"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    ENCRYPTION_KEY_ERROR = "ENCRYPTION_KEY_ERROR"
    TOOL_NOT_FOUND = "TOOL_NOT_FOUND"
    TOOL_VALIDATION_ERROR = "TOOL_VALIDATION_ERROR"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    WORKSPACE_BOUNDARY_ERROR = "WORKSPACE_BOUNDARY_ERROR"
    TASK_NOT_FOUND = "TASK_NOT_FOUND"
    TASK_BUSY = "TASK_BUSY"
    EMERGENCY_STOP_ACTIVE = "EMERGENCY_STOP_ACTIVE"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    APPROVAL_REJECTED = "APPROVAL_REJECTED"
    VOICE_UNAVAILABLE = "VOICE_UNAVAILABLE"
    MICROPHONE_DISABLED = "MICROPHONE_DISABLED"
    AUDIO_DEVICE_ERROR = "AUDIO_DEVICE_ERROR"
    RECORDING_ACTIVE = "RECORDING_ACTIVE"
    STT_FAILED = "STT_FAILED"
    TTS_FAILED = "TTS_FAILED"
    WAKE_WORD_UNAVAILABLE = "WAKE_WORD_UNAVAILABLE"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequestEnvelope(StrictModel):
    protocol_version: str = Field(pattern=r"^[0-9]+\.[0-9]+$")
    id: str = Field(min_length=1, max_length=128)
    method: str = Field(min_length=1, max_length=128)
    params: dict[str, Any] = Field(default_factory=dict)


class ResponseEnvelope(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    id: str
    result: dict[str, Any]


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    id: str | None
    error: ErrorDetail


class EventEnvelope(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    event: str
    sequence: int = Field(ge=1)
    correlation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class HandshakeParams(StrictModel):
    client_name: str = "nova-desktop"
    client_version: str = "0.1.0"
    supported_versions: list[str] = Field(default_factory=lambda: [PROTOCOL_VERSION])


class HandshakeResult(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    service_name: str = "nova-intelligence"
    service_version: str
    python_version: str
    pid: int
    capabilities: list[str]
    methods: list[str]


class OllamaStatus(BaseModel):
    reachable: bool
    base_url: str
    target_model: str
    target_model_installed: bool
    installed_models: list[str] = Field(default_factory=list)
    error: str | None = None


class HealthResult(BaseModel):
    status: Literal["healthy", "degraded"]
    protocol_version: str = PROTOCOL_VERSION
    pid: int
    uptime_seconds: float
    ollama: OllamaStatus


class EchoParams(StrictModel):
    message: str = Field(min_length=1, max_length=16384)
    emit_event: bool = True


class EchoResult(BaseModel):
    echo: str
    correlation_id: str
    received_at: str
    pid: int


class ShutdownParams(StrictModel):
    reason: str = "host_requested"


class ShutdownResult(BaseModel):
    accepted: bool
    reason: str


# --- M2 Conversation, Storage & Model Settings Models ---


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    model: str
    provider: str
    thinking_enabled: bool
    message_count: int = 0


class ConversationDetail(ConversationSummary):
    pass


class MessageRecord(BaseModel):
    id: str
    conversation_id: str
    role: Literal["system", "user", "assistant"]
    content: str
    created_at: str
    status: Literal["streaming", "completed", "cancelled", "failed", "incomplete"]
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_duration_ms: float | None = None
    model: str | None = None
    error_message: str | None = None


class ModelSettings(BaseModel):
    provider: Literal["ollama"] = "ollama"
    model: str = Field(default="qwen3.5:9b", min_length=1, max_length=128)
    host: str = Field(default="http://localhost:11434", min_length=1, max_length=256)
    context_length: int = Field(default=4096, ge=512, le=32768)
    keep_alive: str = Field(default="2m", min_length=1, max_length=32)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    thinking_enabled: bool = False
    system_prompt: str = Field(default=DEFAULT_SYSTEM_PROMPT, max_length=8192)

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        clean = value.strip().rstrip("/")
        if not (clean.startswith("http://") or clean.startswith("https://")):
            raise ValueError("Ollama host must start with http:// or https://")
        return clean


class ModelInspection(BaseModel):
    model: str
    family: str | None = None
    parameter_size: str | None = None
    quantization_level: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    declared_context_length: int | None = None
    license_hint: str | None = None


class ConversationListParams(StrictModel):
    limit: int = Field(default=100, ge=1, le=500)
    search: str | None = Field(default=None, max_length=256)


class ConversationCreateParams(StrictModel):
    title: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    thinking_enabled: bool | None = None


class ConversationGetParams(StrictModel):
    conversation_id: str = Field(min_length=1, max_length=128)


class ConversationRenameParams(StrictModel):
    conversation_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)


class ConversationDeleteParams(StrictModel):
    conversation_id: str = Field(min_length=1, max_length=128)


class ConversationSubmitParams(StrictModel):
    conversation_id: str | None = Field(default=None, min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=65536)
    thinking_enabled: bool | None = None
    session_id: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("content")
    @classmethod
    def validate_non_whitespace_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message content cannot be blank.")
        return value


class ConversationCancelParams(StrictModel):
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=128)


class SettingsUpdateParams(StrictModel):
    model: str | None = Field(default=None, min_length=1, max_length=128)
    host: str | None = Field(default=None, min_length=1, max_length=256)
    context_length: int | None = Field(default=None, ge=512, le=32768)
    keep_alive: str | None = Field(default=None, min_length=1, max_length=32)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    thinking_enabled: bool | None = None
    system_prompt: str | None = Field(default=None, max_length=8192)


class ModelsInspectParams(StrictModel):
    model: str | None = Field(default=None, min_length=1, max_length=128)


# --- M3 Autonomous Agent, Tool Registry & Permission Broker Models ---

TaskStatus = Literal[
    "queued",
    "planning",
    "awaiting_approval",
    "executing",
    "verifying",
    "completed",
    "failed",
    "cancelled",
]

PermissionCategory = Literal["read_only", "reversible_write", "execution", "sensitive"]
RiskLevel = Literal["low", "medium", "high", "critical"]


class AgentBudgetConfig(StrictModel):
    max_steps: int = Field(default=8, ge=1, le=20)
    max_tool_calls: int = Field(default=12, ge=1, le=32)
    max_retries: int = Field(default=1, ge=0, le=3)
    max_runtime_sec: float = Field(default=180.0, ge=10.0, le=600.0)
    max_tool_output_bytes: int = Field(default=32_768, ge=1024, le=262_144)
    max_planning_iterations: int = Field(default=10, ge=1, le=20)


class ToolMetadata(BaseModel):
    name: str
    wire_name: str
    version: str = "1.0.0"
    description: str
    permission_category: PermissionCategory
    risk_level: RiskLevel
    timeout_sec: float
    idempotent: bool
    reversible: bool
    cancellable: bool = False
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class AgentStepRecord(BaseModel):
    id: str
    task_id: str
    step_index: int
    title: str
    status: Literal[
        "pending",
        "in_progress",
        "awaiting_approval",
        "completed",
        "failed",
        "cancelled",
        "skipped",
    ]
    detail: str | None = None
    started_at: str | None = None
    completed_at: str | None = None


class ToolInvocationRecord(BaseModel):
    id: str
    task_id: str
    step_index: int
    tool_name: str
    sanitized_args: dict[str, Any] = Field(default_factory=dict)
    category: PermissionCategory
    risk_level: RiskLevel
    reversible: bool
    permission_decision: Literal[
        "allow",
        "deny",
        "approved_by_user",
        "rejected_by_user",
        "pending",
    ]
    decision_reason: str | None = None
    approved_by: str | None = None
    status: Literal[
        "pending",
        "awaiting_approval",
        "running",
        "completed",
        "denied",
        "failed",
        "cancelled",
    ]
    result_summary: str | None = None
    output_hash: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: float | None = None


class ApprovalRequestRecord(BaseModel):
    id: str
    task_id: str
    invocation_id: str
    tool_name: str
    target_resource: str
    reason: str
    risk_level: RiskLevel
    reversible: bool
    status: Literal["pending", "approved", "rejected", "cancelled"]
    decided_by: str | None = None
    created_at: str
    decided_at: str | None = None


class AuditEventRecord(BaseModel):
    id: str
    task_id: str
    event_type: str
    actor: str
    summary: str
    created_at: str


class AgentTaskRecord(BaseModel):
    id: str
    conversation_id: str | None = None
    objective: str
    status: TaskStatus
    plan: list[str] = Field(default_factory=list)
    plan_rationale: str | None = None
    model: str
    provider: str
    max_steps: int = 8
    max_tool_calls: int = 12
    max_runtime_sec: float = 180.0
    step_count: int = 0
    tool_call_count: int = 0
    approval_required_count: int = 0
    started_at: str
    completed_at: str | None = None
    updated_at: str
    summary: str | None = None
    verification_status: str | None = None
    verification_summary: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class AgentSubmitParams(StrictModel):
    objective: str = Field(min_length=1, max_length=32_768)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=128)
    thinking_enabled: bool | None = None
    budget: AgentBudgetConfig = Field(default_factory=AgentBudgetConfig)
    approved_roots: list[str] | None = None

    @field_validator("objective")
    @classmethod
    def validate_objective_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Task objective cannot be blank.")
        return value.strip()


class AgentCancelParams(StrictModel):
    task_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(default="user_cancelled", max_length=256)


class AgentGetParams(StrictModel):
    task_id: str = Field(min_length=1, max_length=128)


class AgentListParams(StrictModel):
    limit: int = Field(default=50, ge=1, le=200)


class AgentAuthorizeParams(StrictModel):
    task_id: str = Field(min_length=1, max_length=128)
    invocation_id: str = Field(min_length=1, max_length=128)
    decision: Literal["allow", "deny"]
    reason: str | None = Field(default=None, max_length=512)
    decided_by: str = Field(default="rust_broker", min_length=1, max_length=64)


class AgentEmergencyStopParams(StrictModel):
    active: bool = True
    reason: str = Field(default="emergency_stop", max_length=256)


class WorkspaceSyncRootsParams(StrictModel):
    roots: list[str] = Field(default_factory=list, max_length=64)


# --- M4 Voice Interaction & Local Speech Contracts ---

VoiceStateType = Literal[
    "idle",
    "wake_listening",
    "recording",
    "transcribing",
    "thinking",
    "speaking",
    "interrupted",
    "cancelled",
    "error",
]

MicrophoneStatusType = Literal[
    "off",
    "wake_listening",
    "recording",
    "processing",
    "speaking",
    "error",
]


class AudioDeviceInfo(BaseModel):
    id: str
    name: str
    kind: Literal["input", "output"]
    host_api: str
    max_channels: int
    default_sample_rate: float
    is_default: bool = False


class VoicePreferences(BaseModel):
    voice_enabled: bool = True
    microphone_enabled: bool = False
    input_device_id: str | None = None
    input_device_name: str | None = None
    output_device_id: str | None = None
    output_device_name: str | None = None
    stt_model: Literal["tiny.en", "base.en", "small.en", "base", "small"] = "small.en"
    stt_language: str = Field(default="en", min_length=2, max_length=16)
    tts_voice: str = Field(default="af_heart", min_length=1, max_length=64)
    tts_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    auto_speak_responses: bool = True
    wake_word_enabled: bool = False
    wake_word_model_path: str | None = Field(default=None, max_length=512)
    vad_silence_ms: int = Field(default=900, ge=300, le=4000)
    max_record_sec: int = Field(default=25, ge=3, le=30)


class VoiceInputConfigureParams(StrictModel):
    voice_enabled: bool | None = None
    microphone_enabled: bool | None = None
    input_device_id: str | None = Field(default=None, max_length=128)
    input_device_name: str | None = Field(default=None, max_length=256)
    stt_model: Literal["tiny.en", "base.en", "small.en", "base", "small"] | None = None
    stt_language: str | None = Field(default=None, min_length=2, max_length=16)
    vad_silence_ms: int | None = Field(default=None, ge=300, le=4000)
    max_record_sec: int | None = Field(default=None, ge=3, le=30)


class VoiceOutputConfigureParams(StrictModel):
    output_device_id: str | None = Field(default=None, max_length=128)
    output_device_name: str | None = Field(default=None, max_length=256)
    tts_voice: str | None = Field(default=None, min_length=1, max_length=64)
    tts_speed: float | None = Field(default=None, ge=0.5, le=2.0)
    auto_speak_responses: bool | None = None


class VoiceRecordingStartParams(StrictModel):
    mode: Literal["push_to_talk", "utterance"] = "push_to_talk"
    route: Literal["chat", "agent", "transcribe_only"] = "agent"
    auto_submit: bool = True
    conversation_id: str | None = Field(default=None, min_length=1, max_length=128)
    thinking_enabled: bool | None = None


class VoiceRecordingStopParams(StrictModel):
    recording_id: str | None = Field(default=None, min_length=1, max_length=128)


class VoiceRecordingCancelParams(StrictModel):
    recording_id: str | None = Field(default=None, min_length=1, max_length=128)
    reason: str = Field(default="user_cancelled", max_length=256)


class VoiceTranscriptionCancelParams(StrictModel):
    recording_id: str | None = Field(default=None, min_length=1, max_length=128)
    reason: str = Field(default="user_cancelled", max_length=256)


class VoiceSpeechSpeakParams(StrictModel):
    text: str = Field(min_length=1, max_length=16_384)
    voice: str | None = Field(default=None, min_length=1, max_length=64)
    speed: float | None = Field(default=None, ge=0.5, le=2.0)
    interrupt_existing: bool = True

    @field_validator("text")
    @classmethod
    def validate_speech_text_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Speech text cannot be blank.")
        return value


class VoiceSpeechStopParams(StrictModel):
    speech_id: str | None = Field(default=None, min_length=1, max_length=128)
    reason: str = Field(default="user_stopped", max_length=256)


class VoiceWakeWordConfigureParams(StrictModel):
    enabled: bool
    model_path: str | None = Field(default=None, max_length=512)


class VoiceAudioTestParams(StrictModel):
    action: Literal["mic_level", "speaker_test"] = "speaker_test"
    text: str = Field(default="NOVA local voice engine check.", min_length=1, max_length=256)
    duration_ms: int = Field(default=600, ge=200, le=2000)
