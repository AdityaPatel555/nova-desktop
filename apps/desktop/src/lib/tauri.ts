import { invoke } from '@tauri-apps/api/core';
import { listen, type UnlistenFn } from '@tauri-apps/api/event';
import type {
  AgentBudgetConfig,
  AgentCancelResponse,
  AgentSubmitResponse,
  AgentTaskDetailResponse,
  AgentTaskListResponse,
  CancelConversationResponse,
  CommandError,
  ConversationDeleteResponse,
  ConversationDetailResponse,
  ConversationListResponse,
  ConversationSingleResponse,
  EchoResult,
  EmergencyStopResponse,
  EventEnvelope,
  HealthResult,
  ModelInspectResponse,
  ServiceSnapshot,
  SettingsPatch,
  SettingsResponse,
  SettingsUpdateResponse,
  ShortcutStatus,
  SubmitConversationResponse,
  ToolsListResponse,
  WorkspaceRootsResponse,
} from '@/types/nova';

export function isTauriRuntime(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

export function formatCommandError(err: unknown): string {
  if (typeof err === 'string') return err;
  if (err && typeof err === 'object') {
    const maybeCmd = err as Partial<CommandError>;
    if (maybeCmd.code && maybeCmd.message) {
      return `[${maybeCmd.code}] ${maybeCmd.message}`;
    }
    if ('message' in err && typeof (err as { message: unknown }).message === 'string') {
      return (err as { message: string }).message;
    }
  }
  return 'Unknown host communication error';
}

export interface NovaHostApi {
  getServiceSnapshot: () => Promise<ServiceSnapshot>;
  checkServiceHealth: () => Promise<HealthResult>;
  sendEchoMessage: (message: string) => Promise<EchoResult>;
  restartIntelligenceService: () => Promise<ServiceSnapshot>;
  getShortcutStatus: () => Promise<ShortcutStatus>;
  toggleWindowVisibility: () => Promise<boolean>;
  hideMainWindow: () => Promise<void>;
  listConversations: (limit?: number, search?: string) => Promise<ConversationListResponse>;
  createConversation: (opts?: {
    title?: string;
    model?: string;
    thinking_enabled?: boolean;
  }) => Promise<ConversationSingleResponse>;
  getConversation: (conversationId: string) => Promise<ConversationDetailResponse>;
  renameConversation: (
    conversationId: string,
    title: string,
  ) => Promise<ConversationSingleResponse>;
  deleteConversation: (conversationId: string) => Promise<ConversationDeleteResponse>;
  submitConversationMessage: (opts: {
    conversationId?: string;
    content: string;
    thinkingEnabled?: boolean;
    sessionId?: string;
  }) => Promise<SubmitConversationResponse>;
  cancelConversationGeneration: (opts: {
    sessionId?: string;
    conversationId?: string;
  }) => Promise<CancelConversationResponse>;
  getModelSettings: () => Promise<SettingsResponse>;
  updateModelSettings: (patch: SettingsPatch) => Promise<SettingsUpdateResponse>;
  inspectOllamaModel: (model?: string) => Promise<ModelInspectResponse>;
  listWorkspaceRoots: () => Promise<WorkspaceRootsResponse>;
  addWorkspaceRoot: (path: string) => Promise<WorkspaceRootsResponse>;
  removeWorkspaceRoot: (path: string) => Promise<WorkspaceRootsResponse>;
  listTools: () => Promise<ToolsListResponse>;
  submitAgentTask: (opts: {
    objective: string;
    conversationId?: string;
    thinkingEnabled?: boolean;
    budget?: AgentBudgetConfig;
  }) => Promise<AgentSubmitResponse>;
  cancelAgentTask: (taskId: string, reason?: string) => Promise<AgentCancelResponse>;
  emergencyStopAgent: (active: boolean, reason?: string) => Promise<EmergencyStopResponse>;
  listAgentTasks: (limit?: number) => Promise<AgentTaskListResponse>;
  getAgentTask: (taskId: string) => Promise<AgentTaskDetailResponse>;
  resolveTaskApproval: (opts: {
    taskId: string;
    invocationId: string;
    approved: boolean;
    reason?: string;
  }) => Promise<Record<string, unknown>>;
  onServiceStatus: (cb: (snapshot: ServiceSnapshot) => void) => Promise<UnlistenFn>;
  onServiceEvent: (cb: (event: EventEnvelope) => void) => Promise<UnlistenFn>;
  onShortcutTriggered: (cb: () => void) => Promise<UnlistenFn>;
}

export const novaHost: NovaHostApi = {
  getServiceSnapshot: () => invoke<ServiceSnapshot>('get_service_snapshot'),
  checkServiceHealth: () => invoke<HealthResult>('check_service_health'),
  sendEchoMessage: (message: string) => invoke<EchoResult>('send_echo_message', { message }),
  restartIntelligenceService: () => invoke<ServiceSnapshot>('restart_intelligence_service'),
  getShortcutStatus: () => invoke<ShortcutStatus>('get_shortcut_status'),
  toggleWindowVisibility: () => invoke<boolean>('toggle_window_visibility'),
  hideMainWindow: () => invoke<void>('hide_main_window'),
  listConversations: (limit, search) =>
    invoke<ConversationListResponse>('list_conversations', { limit, search }),
  createConversation: (opts) =>
    invoke<ConversationSingleResponse>('create_conversation', {
      title: opts?.title,
      model: opts?.model,
      thinkingEnabled: opts?.thinking_enabled,
    }),
  getConversation: (conversationId) =>
    invoke<ConversationDetailResponse>('get_conversation', { conversationId }),
  renameConversation: (conversationId, title) =>
    invoke<ConversationSingleResponse>('rename_conversation', { conversationId, title }),
  deleteConversation: (conversationId) =>
    invoke<ConversationDeleteResponse>('delete_conversation', { conversationId }),
  submitConversationMessage: (opts) =>
    invoke<SubmitConversationResponse>('submit_conversation_message', {
      conversationId: opts.conversationId,
      content: opts.content,
      thinkingEnabled: opts.thinkingEnabled,
      sessionId: opts.sessionId,
    }),
  cancelConversationGeneration: (opts) =>
    invoke<CancelConversationResponse>('cancel_conversation_generation', {
      sessionId: opts.sessionId,
      conversationId: opts.conversationId,
    }),
  getModelSettings: () => invoke<SettingsResponse>('get_model_settings'),
  updateModelSettings: (patch) => invoke<SettingsUpdateResponse>('update_model_settings', { patch }),
  inspectOllamaModel: (model) => invoke<ModelInspectResponse>('inspect_ollama_model', { model }),
  listWorkspaceRoots: () => invoke<WorkspaceRootsResponse>('list_workspace_roots'),
  addWorkspaceRoot: (path) => invoke<WorkspaceRootsResponse>('add_workspace_root', { path }),
  removeWorkspaceRoot: (path) => invoke<WorkspaceRootsResponse>('remove_workspace_root', { path }),
  listTools: () => invoke<ToolsListResponse>('list_tools'),
  submitAgentTask: (opts) =>
    invoke<AgentSubmitResponse>('submit_agent_task', {
      objective: opts.objective,
      conversationId: opts.conversationId,
      thinkingEnabled: opts.thinkingEnabled,
      budget: opts.budget,
    }),
  cancelAgentTask: (taskId, reason) =>
    invoke<AgentCancelResponse>('cancel_agent_task', { taskId, reason }),
  emergencyStopAgent: (active, reason) =>
    invoke<EmergencyStopResponse>('emergency_stop_agent', { active, reason }),
  listAgentTasks: (limit) => invoke<AgentTaskListResponse>('list_agent_tasks', { limit }),
  getAgentTask: (taskId) => invoke<AgentTaskDetailResponse>('get_agent_task', { taskId }),
  resolveTaskApproval: (opts) =>
    invoke<Record<string, unknown>>('resolve_task_approval', {
      taskId: opts.taskId,
      invocationId: opts.invocationId,
      approved: opts.approved,
      reason: opts.reason,
    }),
  onServiceStatus: (cb) => listen<ServiceSnapshot>('nova://service-status', (e) => cb(e.payload)),
  onServiceEvent: (cb) => listen<EventEnvelope>('nova://service-event', (e) => cb(e.payload)),
  onShortcutTriggered: (cb) => listen('nova://shortcut-triggered', () => cb()),
};
