import { invoke } from '@tauri-apps/api/core';
import { listen, type UnlistenFn } from '@tauri-apps/api/event';
import type {
  CancelConversationResponse,
  CommandError,
  ConversationDeleteResponse,
  ConversationDetailResponse,
  ConversationListResponse,
  ConversationSingleResponse,
  EchoResult,
  EventEnvelope,
  HealthResult,
  ModelInspectResponse,
  ServiceSnapshot,
  SettingsPatch,
  SettingsResponse,
  SettingsUpdateResponse,
  ShortcutStatus,
  SubmitConversationResponse,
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
  onServiceStatus: (cb) => listen<ServiceSnapshot>('nova://service-status', (e) => cb(e.payload)),
  onServiceEvent: (cb) => listen<EventEnvelope>('nova://service-event', (e) => cb(e.payload)),
  onShortcutTriggered: (cb) => listen('nova://shortcut-triggered', () => cb()),
};
