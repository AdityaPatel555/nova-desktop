import { invoke } from '@tauri-apps/api/core';
import { listen, type UnlistenFn } from '@tauri-apps/api/event';
import type {
  CommandError,
  EchoResult,
  EventEnvelope,
  HealthResult,
  ServiceSnapshot,
  ShortcutStatus,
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
  onServiceStatus: (cb) => listen<ServiceSnapshot>('nova://service-status', (e) => cb(e.payload)),
  onServiceEvent: (cb) => listen<EventEnvelope>('nova://service-event', (e) => cb(e.payload)),
  onShortcutTriggered: (cb) => listen('nova://shortcut-triggered', () => cb()),
};
