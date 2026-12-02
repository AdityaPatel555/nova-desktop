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

export type DashboardSection = 'overview' | 'tasks' | 'memory' | 'skills';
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
