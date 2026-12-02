export type OrbState =
  | 'idle'
  | 'listening'
  | 'thinking'
  | 'working'
  | 'speaking'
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
