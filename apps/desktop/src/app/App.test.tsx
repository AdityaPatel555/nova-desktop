import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { App } from '@/app/App';
import type { NovaHostApi } from '@/lib/tauri';
import type { ServiceSnapshot } from '@/types/nova';

function makeSnapshot(overrides: Partial<ServiceSnapshot> = {}): ServiceSnapshot {
  return {
    state: 'ready',
    pid: 4242,
    protocol_version: '1.0',
    handshake: {
      protocol_version: '1.0',
      service_name: 'nova-intelligence',
      service_version: '0.1.0',
      python_version: '3.13.14',
      pid: 4242,
      capabilities: ['ipc-ndjson-v1'],
      methods: ['system.handshake', 'system.health', 'agent.echo', 'system.shutdown'],
    },
    health: {
      status: 'healthy',
      protocol_version: '1.0',
      pid: 4242,
      uptime_seconds: 1.5,
      ollama: {
        reachable: true,
        base_url: 'http://localhost:11434',
        target_model: 'qwen3.5:9b',
        target_model_installed: true,
        installed_models: ['qwen3.5:9b'],
        error: null,
      },
    },
    restart_count: 0,
    max_restarts: 3,
    last_error: null,
    recent_logs: [],
    recent_events: [],
    ...overrides,
  };
}

function createMockHost(snapshot: ServiceSnapshot): NovaHostApi {
  return {
    getServiceSnapshot: vi.fn().mockResolvedValue(snapshot),
    checkServiceHealth: vi.fn().mockResolvedValue(snapshot.health!),
    sendEchoMessage: vi.fn().mockResolvedValue({
      echo: 'Echoed: test',
      correlation_id: 'req_test_1',
      received_at: '2026-12-02T07:00:00Z',
      pid: 4242,
    }),
    restartIntelligenceService: vi.fn().mockResolvedValue(snapshot),
    getShortcutStatus: vi.fn().mockResolvedValue({
      shortcut: 'Ctrl+Shift+Space',
      registered: true,
      error: null,
    }),
    toggleWindowVisibility: vi.fn().mockResolvedValue(true),
    hideMainWindow: vi.fn().mockResolvedValue(undefined),
    onServiceStatus: vi.fn().mockResolvedValue(() => {}),
    onServiceEvent: vi.fn().mockResolvedValue(() => {}),
    onShortcutTriggered: vi.fn().mockResolvedValue(() => {}),
  };
}

describe('NOVA App M1 Shell', () => {
  it('displays Python service status, Ollama readiness, and handles agent.echo round-trip', async () => {
    const host = createMockHost(makeSnapshot());
    render(<App host={host} />);

    await waitFor(() => {
      expect(screen.getByText('ready')).toBeInTheDocument();
    });
    expect(screen.getByText('qwen3.5:9b ready')).toBeInTheDocument();

    const input = screen.getByLabelText('IPC echo input');
    fireEvent.change(input, { target: { value: 'hello nova' } });
    fireEvent.click(screen.getByRole('button', { name: /send agent\.echo/i }));

    await waitFor(() => {
      expect(screen.getByText(/Echo response: Echoed: test/i)).toBeInTheDocument();
    });
    expect(host.sendEchoMessage).toHaveBeenCalledWith('hello nova');
  });

  it('transitions orb states and switches between compact panel and dashboard sections', async () => {
    const host = createMockHost(makeSnapshot());
    render(<App host={host} />);

    await waitFor(() => {
      expect(screen.getByText('ready')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'listening' }));
    expect(screen.getByRole('button', { name: /NOVA orb state: Listening/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Tasks' }));
    expect(screen.getByText(/Tasks & Operator Execution/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Memory' }));
    expect(screen.getByText(/Encrypted Local Memory/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Skills' }));
    expect(screen.getByText(/Personal Skill Library/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Compact Orb Panel/i }));
    expect(screen.getByLabelText('Echo test message')).toBeInTheDocument();

    // Clicking the floating orb in Compact mode expands back to Dashboard.
    fireEvent.click(screen.getByRole('button', { name: /NOVA orb state/i }));
    expect(screen.getByRole('button', { name: /Compact Orb Panel/i })).toBeInTheDocument();
  });

  it('surfaces errors and error orb state when Python service fails', async () => {
    const host = createMockHost(
      makeSnapshot({
        state: 'failed',
        pid: null,
        last_error: 'Python process crashed repeatedly',
      }),
    );
    host.sendEchoMessage = vi.fn().mockRejectedValue({
      code: 'SERVICE_UNAVAILABLE',
      message: 'Python intelligence service is not running',
      retryable: true,
    });

    render(<App host={host} />);

    await waitFor(() => {
      expect(screen.getByText(/Python process crashed repeatedly/i)).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /NOVA orb state: Error/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /send agent\.echo/i }));
    await waitFor(() => {
      expect(screen.getByText(/\[SERVICE_UNAVAILABLE\]/i)).toBeInTheDocument();
    });
  });
});
