export type OrbState =
  | 'idle'
  | 'listening'
  | 'recording'
  | 'transcribing'
  | 'thinking'
  | 'working'
  | 'speaking'
  | 'interrupted'
  | 'error';

export type SupervisorState =
  | 'starting'
  | 'handshaking'
  | 'ready'
  | 'degraded'
  | 'restarting'
  | 'stopped'
  | 'failed';

export type DashboardSection =
  | 'chat'
  | 'overview'
  | 'tasks'
  | 'memory'
  | 'skills'
  | 'settings';

export type ShellMode = 'compact' | 'dashboard';

export interface HandshakeResult {
  protocol_version: string;
  service_name: string;
  service_version: string;
  python_version: string;
  pid: number;
  capabilities: string[];
  methods: string[];
}

export interface OllamaStatus {
  reachable: boolean;
  base_url: string;
  target_model: string;
  target_model_installed: boolean;
  installed_models: string[];
  error: string | null;
}

export interface HealthResult {
  status: 'healthy' | 'degraded';
  protocol_version: string;
  pid: number;
  uptime_seconds: number;
  ollama: OllamaStatus;
}

export interface EventEnvelope {
  protocol_version: string;
  event: string;
  sequence: number;
  correlation_id: string | null;
  payload: Record<string, unknown>;
}

export interface ServiceSnapshot {
  state: SupervisorState;
  pid: number | null;
  protocol_version: string;
  handshake: HandshakeResult | null;
  health: HealthResult | null;
  restart_count: number;
  max_restarts: number;
  last_error: string | null;
  recent_logs: string[];
  recent_events: EventEnvelope[];
}

export interface EchoResult {
  echo: string;
  correlation_id: string;
  received_at: string;
  pid: number;
}

export interface ShortcutStatus {
  shortcut: string;
  registered: boolean;
  error: string | null;
}

export interface CommandError {
  code: string;
  message: string;
  retryable: boolean;
}

// --- M2 Conversational & Model Settings Types ---

export type MessageStatus =
  | 'streaming'
  | 'completed'
  | 'cancelled'
  | 'failed'
  | 'incomplete';

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  model: string;
  provider: string;
  thinking_enabled: boolean;
  message_count: number;
}

export interface MessageRecord {
  id: string;
  conversation_id: string;
  role: 'system' | 'user' | 'assistant';
  content: string;
  created_at: string;
  status: MessageStatus;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  total_duration_ms?: number | null;
  model?: string | null;
  error_message?: string | null;
}

export interface ConversationListResponse {
  conversations: ConversationSummary[];
}

export interface ConversationSingleResponse {
  conversation: ConversationSummary;
}

export interface ConversationDetailResponse {
  conversation: ConversationSummary;
  messages: MessageRecord[];
}

export interface ConversationDeleteResponse {
  deleted: boolean;
  conversation_id: string;
}

export interface SubmitConversationResponse {
  accepted: boolean;
  session_id: string;
  conversation_id: string;
  conversation_created: boolean;
  conversation: ConversationSummary;
  user_message: MessageRecord;
  assistant_message: MessageRecord;
}

export interface CancelConversationResponse {
  cancelled: boolean;
  session_id: string | null;
}

export interface ModelSettings {
  provider: string;
  model: string;
  host: string;
  context_length: number;
  keep_alive: string;
  temperature: number;
  thinking_enabled: boolean;
  system_prompt: string;
}

export interface SettingsPatch {
  model?: string;
  host?: string;
  context_length?: number;
  keep_alive?: string;
  temperature?: number;
  thinking_enabled?: boolean;
  system_prompt?: string;
}

export interface SettingsResponse {
  settings: ModelSettings;
  ollama: OllamaStatus;
}

export interface SettingsUpdateResponse {
  settings: ModelSettings;
}

export interface ModelInspection {
  model: string;
  family: string | null;
  parameter_size: string | null;
  quantization_level: string | null;
  capabilities: string[];
  declared_context_length: number | null;
  license_hint: string | null;
}

export interface ModelInspectResponse {
  ollama: OllamaStatus;
  model_info: ModelInspection | null;
}

// --- M3 Autonomous Agent, Tool Registry & Permission Broker Types ---

export type TaskStatus =
  | 'queued'
  | 'planning'
  | 'awaiting_approval'
  | 'executing'
  | 'verifying'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type PermissionCategory = 'read_only' | 'reversible_write' | 'execution' | 'sensitive';
export type RiskLevel = 'low' | 'medium' | 'high' | 'critical';

export interface AgentBudgetConfig {
  max_steps?: number;
  max_tool_calls?: number;
  max_retries?: number;
  max_runtime_sec?: number;
  max_tool_output_bytes?: number;
  max_planning_iterations?: number;
}

export interface ToolMetadata {
  name: string;
  wire_name: string;
  version: string;
  description: string;
  permission_category: PermissionCategory;
  risk_level: RiskLevel;
  timeout_sec: number;
  idempotent: boolean;
  reversible: boolean;
  cancellable: boolean;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
}

export interface AgentStepRecord {
  id: string;
  task_id: string;
  step_index: number;
  title: string;
  status: 'pending' | 'in_progress' | 'awaiting_approval' | 'completed' | 'failed' | 'cancelled' | 'skipped';
  detail?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface ToolInvocationRecord {
  id: string;
  task_id: string;
  step_index: number;
  tool_name: string;
  sanitized_args: Record<string, unknown>;
  category: PermissionCategory;
  risk_level: RiskLevel;
  reversible: boolean;
  permission_decision: 'allow' | 'deny' | 'approved_by_user' | 'rejected_by_user' | 'pending';
  decision_reason?: string | null;
  approved_by?: string | null;
  status: 'pending' | 'awaiting_approval' | 'running' | 'completed' | 'denied' | 'failed' | 'cancelled';
  result_summary?: string | null;
  output_hash?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  duration_ms?: number | null;
}

export interface ApprovalRequestRecord {
  id: string;
  task_id: string;
  invocation_id: string;
  tool_name: string;
  target_resource: string;
  reason: string;
  risk_level: RiskLevel;
  reversible: boolean;
  status: 'pending' | 'approved' | 'rejected' | 'cancelled';
  decided_by?: string | null;
  created_at: string;
  decided_at?: string | null;
}

export interface AuditEventRecord {
  id: string;
  task_id: string;
  event_type: string;
  actor: string;
  summary: string;
  created_at: string;
}

export interface AgentTaskRecord {
  id: string;
  conversation_id?: string | null;
  objective: string;
  status: TaskStatus;
  plan: string[];
  plan_rationale?: string | null;
  model: string;
  provider: string;
  max_steps: number;
  max_tool_calls: number;
  max_runtime_sec: number;
  step_count: number;
  tool_call_count: number;
  approval_required_count: number;
  started_at: string;
  completed_at?: string | null;
  updated_at: string;
  summary?: string | null;
  verification_status?: string | null;
  verification_summary?: string | null;
  error_code?: string | null;
  error_message?: string | null;
}

export interface AgentSubmitResponse {
  accepted: boolean;
  task: AgentTaskRecord;
}

export interface AgentCancelResponse {
  cancelled: boolean;
  task_id: string;
}

export interface AgentTaskListResponse {
  tasks: AgentTaskRecord[];
  emergency_stop_active: boolean;
}

export interface AgentTaskDetailResponse {
  task: AgentTaskRecord;
  steps: AgentStepRecord[];
  invocations: ToolInvocationRecord[];
  approvals: ApprovalRequestRecord[];
  audit_events: AuditEventRecord[];
}

export interface ToolsListResponse {
  tools: ToolMetadata[];
}

export interface WorkspaceRootsResponse {
  roots: string[];
}

export interface EmergencyStopResponse {
  active: boolean;
  cancelled_tasks: string[];
}

export interface ApprovalExecutionDetails {
  executes_project_code?: boolean;
  warning?: string;
  profile?: string;
  project_dir?: string;
  executable?: string;
  command?: string;
  executable_origin?: string;
  env_keys?: string[];
}

export interface PendingApprovalPrompt {
  task_id: string;
  invocation_id: string;
  tool_name: string;
  target_resource: string;
  reason: string;
  risk_level: RiskLevel | string;
  reversible: boolean;
  execution_details?: ApprovalExecutionDetails | null;
}

// --- M4 Voice Interaction & Local Speech Types ---

export type VoiceRoute = 'agent' | 'chat';

export type VoiceStateType =
  | 'idle'
  | 'wake_listening'
  | 'recording'
  | 'transcribing'
  | 'thinking'
  | 'speaking'
  | 'interrupted'
  | 'cancelled'
  | 'error';

export type MicrophoneStatusType =
  | 'off'
  | 'wake_listening'
  | 'recording'
  | 'processing'
  | 'speaking'
  | 'error';

export interface AudioDeviceInfo {
  id: string;
  name: string;
  kind: 'input' | 'output' | string;
  host_api: string;
  max_channels: number;
  default_sample_rate: number;
  is_default: boolean;
}

export interface VoiceDevicesResponse {
  inputs: AudioDeviceInfo[];
  outputs: AudioDeviceInfo[];
  default_input: AudioDeviceInfo | null;
  default_output: AudioDeviceInfo | null;
}

export interface VoicePreferences {
  voice_enabled: boolean;
  microphone_enabled: boolean;
  input_device_id: string | null;
  input_device_name: string | null;
  output_device_id: string | null;
  output_device_name: string | null;
  stt_model: 'tiny.en' | 'base.en' | 'small.en' | 'base' | 'small' | string;
  stt_language: string;
  tts_voice: string;
  tts_speed: number;
  auto_speak_responses: boolean;
  wake_word_enabled: boolean;
  wake_word_model_path: string | null;
  vad_silence_ms: number;
  max_record_sec: number;
}

export interface VoiceInputPatch {
  voice_enabled?: boolean;
  microphone_enabled?: boolean;
  input_device_id?: string | null;
  input_device_name?: string | null;
  stt_model?: string;
  stt_language?: string;
  vad_silence_ms?: number;
  max_record_sec?: number;
}

export interface VoiceOutputPatch {
  output_device_id?: string | null;
  output_device_name?: string | null;
  tts_voice?: string;
  tts_speed?: number;
  auto_speak_responses?: boolean;
}

export interface VoiceWakeWordStatus {
  available: boolean;
  enabled: boolean;
  running: boolean;
  phrase: string;
  provider: string;
  license_status: string;
  reason: string | null;
}

export interface VoiceStatusResponse {
  state: VoiceStateType | string;
  microphone_status: MicrophoneStatusType | string;
  epoch: number;
  active_recording_id: string | null;
  active_speech_id: string | null;
  active_task_id: string | null;
  active_session_id: string | null;
  last_error: string | null;
  preferences: VoicePreferences;
  tts_assets_ready: boolean;
  available_tts_voices: string[];
  wake_word: VoiceWakeWordStatus;
  licenses?: Record<string, unknown>;
  last_metrics?: Record<string, unknown>;
}

export interface VoiceRecordingStartResponse {
  recording_id: string;
  epoch: number;
  input_device: AudioDeviceInfo;
  state: string;
}

export interface VoiceRecordingStopResponse {
  recording_id: string;
  audio_duration_ms: number;
  transcribing: boolean;
}

export interface VoiceCancelResponse {
  cancelled: boolean;
  recording_id: string | null;
}

export interface VoiceSpeechSpeakResponse {
  speech_id: string;
  voice: string;
  speed: number;
  state: string;
}

export interface VoiceSpeechStopResponse {
  stopped: boolean;
  speech_id: string | null;
}

export interface VoiceAudioTestResponse {
  action: 'mic_level' | 'speaker_test' | string;
  passed: boolean;
  device_name?: string | null;
  duration_ms?: number | null;
  rms_level?: number | null;
  peak_level?: number | null;
  engine?: string | null;
  playback_ms?: number | null;
  total_ms?: number | null;
}
