import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { App } from '@/app/App';
import type { NovaHostApi } from '@/lib/tauri';
import type {
  ConversationSummary,
  EventEnvelope,
  ModelSettings,
  ServiceSnapshot,
  VoiceStatusResponse,
} from '@/types/nova';

function makeSnapshot(overrides: Partial<ServiceSnapshot> = {}): ServiceSnapshot {
  return {
    state: 'ready',
    pid: 4242,
    protocol_version: '1.1',
    handshake: {
      protocol_version: '1.1',
      service_name: 'nova-intelligence',
      service_version: '0.1.0',
      python_version: '3.13.14',
      pid: 4242,
      capabilities: ['ipc-ndjson-v1', 'ollama-streaming-chat'],
      methods: ['system.handshake', 'system.health', 'agent.echo', 'conversation.submit'],
    },
    health: {
      status: 'healthy',
      protocol_version: '1.1',
      pid: 4242,
      uptime_seconds: 1.5,
      ollama: {
        reachable: true,
        base_url: 'http://localhost:11434',
        target_model: 'qwen3.5:9b',
        target_model_installed: true,
        installed_models: ['qwen3.5:9b', 'gemma3:4b'],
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

const DEFAULT_SETTINGS: ModelSettings = {
  provider: 'ollama',
  model: 'qwen3.5:9b',
  host: 'http://localhost:11434',
  context_length: 4096,
  keep_alive: '2m',
  temperature: 0.7,
  thinking_enabled: false,
  system_prompt: 'You are NOVA.',
};

function createMockHost(
  snapshot: ServiceSnapshot,
  initialConversations: ConversationSummary[] = [],
): { host: NovaHostApi; emitEvent: (evt: EventEnvelope) => void } {
  let eventCb: ((evt: EventEnvelope) => void) | null = null;
  const convList = [...initialConversations];
  let mockEmergencyStop = false;
  let mockVoiceStatus: VoiceStatusResponse = {
    state: 'idle',
    microphone_status: 'off',
    epoch: 0,
    active_recording_id: null,
    active_speech_id: null,
    active_task_id: null,
    active_session_id: null,
    last_error: null,
    preferences: {
      voice_enabled: true,
      microphone_enabled: false,
      input_device_id: null,
      input_device_name: null,
      output_device_id: null,
      output_device_name: null,
      stt_model: 'small.en',
      stt_language: 'en',
      tts_voice: 'af_heart',
      tts_speed: 1.0,
      auto_speak_responses: true,
      wake_word_enabled: false,
      wake_word_model_path: null,
      vad_silence_ms: 900,
      max_record_sec: 25,
    },
    tts_assets_ready: true,
    available_tts_voices: ['af_heart', 'af_bella', 'am_adam'],
    wake_word: {
      available: false,
      enabled: false,
      running: false,
      phrase: 'Hey NOVA',
      provider: 'openwakeword',
      license_status: 'model_missing',
      reason: 'No verified open-source "Hey NOVA" wake-word model is bundled.',
    },
  };

  const host: NovaHostApi = {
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
    listConversations: vi.fn().mockImplementation(async () => ({
      conversations: convList,
    })),
    createConversation: vi.fn().mockResolvedValue({
      conversation: {
        id: 'conv_new',
        title: 'New conversation',
        created_at: '2026-12-02T09:00:00Z',
        updated_at: '2026-12-02T09:00:00Z',
        model: 'qwen3.5:9b',
        provider: 'ollama',
        thinking_enabled: false,
        message_count: 0,
      },
    }),
    getConversation: vi.fn().mockImplementation(async (id: string) => ({
      conversation: convList.find((c) => c.id === id) ?? {
        id,
        title: 'Restored Chat',
        created_at: '2026-12-02T09:00:00Z',
        updated_at: '2026-12-02T09:00:00Z',
        model: 'qwen3.5:9b',
        provider: 'ollama',
        thinking_enabled: false,
        message_count: 2,
      },
      messages: [
        {
          id: 'm_u1',
          conversation_id: id,
          role: 'user',
          content: 'Saved prompt',
          created_at: '2026-12-02T09:00:00Z',
          status: 'completed',
        },
        {
          id: 'm_a1',
          conversation_id: id,
          role: 'assistant',
          content: 'Saved **Markdown** reply',
          created_at: '2026-12-02T09:00:01Z',
          status: 'completed',
        },
      ],
    })),
    renameConversation: vi.fn().mockImplementation(async (id: string, title: string) => ({
      conversation: {
        id,
        title,
        created_at: '2026-12-02T09:00:00Z',
        updated_at: '2026-12-02T09:01:00Z',
        model: 'qwen3.5:9b',
        provider: 'ollama',
        thinking_enabled: false,
        message_count: 2,
      },
    })),
    deleteConversation: vi.fn().mockResolvedValue({ deleted: true, conversation_id: 'conv_1' }),
    submitConversationMessage: (() => {
      let turn = 0;
      return vi.fn().mockImplementation(async (opts: { content: string }) => {
        turn += 1;
        return {
          accepted: true,
          session_id: `sess_${turn}`,
          conversation_id: 'conv_1',
          conversation_created: turn === 1,
          conversation: {
            id: 'conv_1',
            title: 'Hello Qwen',
            created_at: '2026-12-02T09:00:00Z',
            updated_at: '2026-12-02T09:00:00Z',
            model: 'qwen3.5:9b',
            provider: 'ollama',
            thinking_enabled: false,
            message_count: turn * 2,
          },
          user_message: {
            id: `msg_u_${turn}`,
            conversation_id: 'conv_1',
            role: 'user',
            content: opts.content,
            created_at: '2026-12-02T09:00:00Z',
            status: 'completed',
          },
          assistant_message: {
            id: `msg_a_${turn}`,
            conversation_id: 'conv_1',
            role: 'assistant',
            content: '',
            created_at: '2026-12-02T09:00:00Z',
            status: 'streaming',
            model: 'qwen3.5:9b',
          },
        };
      });
    })(),
    cancelConversationGeneration: vi.fn().mockResolvedValue({
      cancelled: true,
      session_id: 'sess_2',
    }),
    getModelSettings: vi.fn().mockResolvedValue({
      settings: DEFAULT_SETTINGS,
      ollama: snapshot.health!.ollama,
    }),
    updateModelSettings: vi.fn().mockImplementation(async (patch) => ({
      settings: { ...DEFAULT_SETTINGS, ...patch },
    })),
    inspectOllamaModel: vi.fn().mockResolvedValue({
      ollama: snapshot.health!.ollama,
      model_info: {
        model: 'qwen3.5:9b',
        family: 'qwen35',
        parameter_size: '9.0B',
        quantization_level: 'Q4_K_M',
        capabilities: ['completion', 'thinking', 'tools'],
        declared_context_length: 262144,
        license_hint: 'Apache-2.0',
      },
    }),
    listWorkspaceRoots: vi.fn().mockResolvedValue({ roots: ['D:\\dev\\nova'] }),
    addWorkspaceRoot: vi.fn().mockImplementation(async (path: string) => ({
      roots: ['D:\\dev\\nova', path],
    })),
    removeWorkspaceRoot: vi.fn().mockResolvedValue({ roots: [] }),
    listTools: vi.fn().mockResolvedValue({
      tools: [
        {
          name: 'file.read',
          wire_name: 'file_read',
          version: '1.0.0',
          description: 'Read approved file',
          permission_category: 'read_only',
          risk_level: 'low',
          timeout_sec: 5,
          idempotent: true,
          reversible: true,
          cancellable: true,
          input_schema: {},
          output_schema: {},
        },
      ],
    }),
    submitAgentTask: vi.fn().mockImplementation(async ({ objective }: { objective: string }) => ({
      accepted: true,
      task: {
        id: 'task_m3_1',
        conversation_id: null,
        objective,
        status: 'executing',
        plan: ['Search README', 'Read README'],
        plan_rationale: 'Inspect approved workspace',
        model: 'qwen3.5:9b',
        provider: 'ollama',
        max_steps: 8,
        max_tool_calls: 12,
        max_runtime_sec: 180,
        step_count: 1,
        tool_call_count: 0,
        approval_required_count: 0,
        started_at: '2026-12-02T10:00:00Z',
        updated_at: '2026-12-02T10:00:00Z',
      },
    })),
    cancelAgentTask: vi.fn().mockResolvedValue({ cancelled: true, task_id: 'task_m3_1' }),
    emergencyStopAgent: vi.fn().mockImplementation(async (active: boolean) => {
      mockEmergencyStop = active;
      return {
        active,
        cancelled_tasks: active ? ['task_m3_1'] : [],
      };
    }),
    listAgentTasks: vi.fn().mockImplementation(async () => ({
      tasks: [],
      emergency_stop_active: mockEmergencyStop,
    })),
    getAgentTask: vi.fn().mockResolvedValue({
      task: {
        id: 'task_m3_1',
        conversation_id: null,
        objective: 'Find README and summarize',
        status: 'executing',
        plan: ['Search README', 'Read README'],
        plan_rationale: 'Inspect approved workspace',
        model: 'qwen3.5:9b',
        provider: 'ollama',
        max_steps: 8,
        max_tool_calls: 12,
        max_runtime_sec: 180,
        step_count: 1,
        tool_call_count: 1,
        approval_required_count: 0,
        started_at: '2026-12-02T10:00:00Z',
        updated_at: '2026-12-02T10:00:00Z',
      },
      steps: [
        {
          id: 'step_1',
          task_id: 'task_m3_1',
          step_index: 0,
          title: 'Search README',
          status: 'completed',
          detail: 'Found README.md',
        },
        {
          id: 'step_2',
          task_id: 'task_m3_1',
          step_index: 1,
          title: 'Read README',
          status: 'in_progress',
        },
      ],
      invocations: [
        {
          id: 'inv_1',
          task_id: 'task_m3_1',
          step_index: 0,
          tool_name: 'workspace.search_files',
          sanitized_args: { query: 'README' },
          category: 'read_only',
          risk_level: 'low',
          reversible: true,
          permission_decision: 'allow',
          status: 'completed',
          result_summary: 'Found README.md',
          duration_ms: 4.5,
        },
      ],
      approvals: [],
      audit_events: [],
    }),
    resolveTaskApproval: vi.fn().mockResolvedValue({ resolved: true, invocation_id: 'inv_2' }),
    voiceGetStatus: vi.fn().mockImplementation(async () => ({ ...mockVoiceStatus })),
    voiceListDevices: vi.fn().mockResolvedValue({
      inputs: [
        {
          id: '0',
          name: 'Microphone Array (Intel Smart Sound)',
          kind: 'input',
          host_api: 'Windows WASAPI',
          max_channels: 2,
          default_sample_rate: 48000,
          is_default: true,
        },
      ],
      outputs: [
        {
          id: '1',
          name: 'Speaker (Realtek Audio)',
          kind: 'output',
          host_api: 'Windows WASAPI',
          max_channels: 2,
          default_sample_rate: 48000,
          is_default: true,
        },
      ],
      default_input: {
        id: '0',
        name: 'Microphone Array (Intel Smart Sound)',
        kind: 'input',
        host_api: 'Windows WASAPI',
        max_channels: 2,
        default_sample_rate: 48000,
        is_default: true,
      },
      default_output: {
        id: '1',
        name: 'Speaker (Realtek Audio)',
        kind: 'output',
        host_api: 'Windows WASAPI',
        max_channels: 2,
        default_sample_rate: 48000,
        is_default: true,
      },
    }),
    voiceConfigureInput: vi.fn().mockImplementation(async (patch) => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        preferences: {
          ...mockVoiceStatus.preferences,
          ...patch,
        },
      };
      return { ...mockVoiceStatus };
    }),
    voiceConfigureOutput: vi.fn().mockImplementation(async (patch) => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        preferences: {
          ...mockVoiceStatus.preferences,
          ...patch,
        },
      };
      return { ...mockVoiceStatus };
    }),
    voiceRecordingStart: vi.fn().mockImplementation(async () => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        state: 'recording',
        microphone_status: 'recording',
        active_recording_id: 'rec_ui_1',
      };
      return {
        recording_id: 'rec_ui_1',
        epoch: 1,
        input_device: {
          id: '0',
          name: 'Microphone Array (Intel Smart Sound)',
          kind: 'input',
          host_api: 'Windows WASAPI',
          max_channels: 2,
          default_sample_rate: 48000,
          is_default: true,
        },
        state: 'recording',
      };
    }),
    voiceRecordingStop: vi.fn().mockImplementation(async () => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        state: 'transcribing',
        microphone_status: 'processing',
      };
      return {
        recording_id: 'rec_ui_1',
        audio_duration_ms: 1200,
        transcribing: true,
      };
    }),
    voiceRecordingCancel: vi.fn().mockImplementation(async () => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        state: 'idle',
        microphone_status: 'off',
        active_recording_id: null,
      };
      return { cancelled: true, recording_id: 'rec_ui_1' };
    }),
    voiceTranscriptionCancel: vi.fn().mockImplementation(async () => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        state: 'idle',
        microphone_status: 'off',
        active_recording_id: null,
      };
      return { cancelled: true, recording_id: 'rec_ui_1' };
    }),
    voiceSpeechSpeak: vi.fn().mockImplementation(async () => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        state: 'speaking',
        microphone_status: 'speaking',
        active_speech_id: 'sp_ui_1',
      };
      return { speech_id: 'sp_ui_1', voice: 'af_heart', speed: 1.0, state: 'speaking' };
    }),
    voiceSpeechStop: vi.fn().mockImplementation(async () => {
      mockVoiceStatus = {
        ...mockVoiceStatus,
        state: 'idle',
        microphone_status: 'off',
        active_speech_id: null,
      };
      return { stopped: true, speech_id: 'sp_ui_1' };
    }),
    voiceWakeWordConfigure: vi
      .fn()
      .mockRejectedValue(new Error('[WAKE_WORD_UNAVAILABLE] No Hey NOVA model bundled.')),
    voiceAudioTest: vi.fn().mockResolvedValue({
      action: 'speaker_test',
      passed: true,
      engine: 'kokoro_onnx',
      playback_ms: 410,
      total_ms: 480,
    }),
    onServiceStatus: vi.fn().mockResolvedValue(() => {}),
    onServiceEvent: vi.fn().mockImplementation(async (cb) => {
      eventCb = cb;
      return () => {};
    }),
    onShortcutTriggered: vi.fn().mockResolvedValue(() => {}),
  };

  return {
    host,
    emitEvent: (evt: EventEnvelope) => {
      if (eventCb) eventCb(evt);
    },
  };
}

describe('NOVA M2 Desktop Shell', () => {
  it('restores saved conversation history on startup and renders Markdown', async () => {
    const saved: ConversationSummary[] = [
      {
        id: 'conv_saved',
        title: 'Restored Chat',
        created_at: '2026-12-02T09:00:00Z',
        updated_at: '2026-12-02T09:00:01Z',
        model: 'qwen3.5:9b',
        provider: 'ollama',
        thinking_enabled: false,
        message_count: 2,
      },
    ];
    const { host } = createMockHost(makeSnapshot(), saved);
    render(<App host={host} />);

    await waitFor(() => {
      expect(screen.getByText('Saved prompt')).toBeInTheDocument();
    });
    expect(screen.getByText('Markdown')).toBeInTheDocument();
  });

  it('streams progressive responses, updates real Orb state to Thinking then Idle, and supports Stop', async () => {
    const { host, emitEvent } = createMockHost(makeSnapshot());
    render(<App host={host} />);

    await waitFor(() => {
      expect(screen.getByLabelText('Conversation message input')).toBeInTheDocument();
    });

    const input = screen.getByLabelText('Conversation message input');
    fireEvent.change(input, { target: { value: 'Hello Qwen' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Stop generation' })).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /NOVA orb state: Thinking/i })).toBeInTheDocument();

    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'conversation.delta',
        sequence: 1,
        correlation_id: 'r1',
        payload: {
          session_id: 'sess_1',
          conversation_id: 'conv_1',
          message_id: 'msg_a_1',
          delta: 'Hello ',
          phase: 'responding',
        },
      });
    });

    expect(screen.getByText('Hello')).toBeInTheDocument();

    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'conversation.completed',
        sequence: 2,
        correlation_id: 'r1',
        payload: {
          session_id: 'sess_1',
          conversation_id: 'conv_1',
          message_id: 'msg_a_1',
          content: 'Hello **NOVA**!',
          status: 'completed',
          prompt_tokens: 12,
          completion_tokens: 4,
          total_duration_ms: 350,
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /NOVA orb state: Idle/i })).toBeInTheDocument();
    });
    expect(screen.getAllByText('NOVA').some((el) => el.tagName === 'STRONG')).toBe(true);

    // Test Stop generation request path
    fireEvent.change(input, { target: { value: 'Cancel me' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Stop generation' })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: 'Stop generation' }));
    expect(host.cancelConversationGeneration).toHaveBeenCalledWith({ sessionId: 'sess_2' });

    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'conversation.cancelled',
        sequence: 3,
        correlation_id: 'r2',
        payload: {
          session_id: 'sess_2',
          conversation_id: 'conv_1',
          message_id: 'msg_a_2',
          partial_content: 'Stopped early',
          status: 'cancelled',
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByText('cancelled')).toBeInTheDocument();
    });
    expect(screen.getByText('Stopped early')).toBeInTheDocument();
  });

  it('persists model settings and preserves M1 Overview, Tasks, Memory, Skills, and Compact Panel', async () => {
    const { host } = createMockHost(makeSnapshot());
    render(<App host={host} />);

    // Settings
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    await waitFor(() => {
      expect(screen.getByLabelText('Default Thinking Mode')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByLabelText('Default Thinking Mode'));
    fireEvent.click(screen.getByRole('button', { name: /Save Settings/i }));
    await waitFor(() => {
      expect(screen.getByText(/Settings saved to encrypted storage/i)).toBeInTheDocument();
    });
    expect(host.updateModelSettings).toHaveBeenCalled();

    // Overview M1 echo diagnostics still preserved
    fireEvent.click(screen.getByRole('button', { name: 'Overview' }));
    await waitFor(() => {
      expect(screen.getByText('ready')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /send agent\.echo/i }));
    await waitFor(() => {
      expect(screen.getByText(/Echo response: Echoed: test/i)).toBeInTheDocument();
    });

    // M3 Tasks tab & M5/M6 placeholder tabs
    fireEvent.click(screen.getByRole('button', { name: 'Tasks' }));
    expect(screen.getByText(/Autonomous Agent Execution/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Memory' }));
    expect(screen.getByText(/Encrypted Local Memory/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Skills' }));
    expect(screen.getByText(/Personal Skill Library/i)).toBeInTheDocument();

    // Compact Orb Panel
    fireEvent.click(screen.getByRole('button', { name: /Compact Orb Panel/i }));
    expect(screen.getByLabelText('Quick chat input')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /NOVA orb state/i }));
    expect(screen.getByRole('button', { name: /Compact Orb Panel/i })).toBeInTheDocument();
  });

  it('creates, switches, renames, and deletes conversations with confirmation and renders GFM tables/code', async () => {
    const convA: ConversationSummary = {
      id: 'conv_a',
      title: 'Alpha Thread',
      created_at: '2026-12-02T09:00:00Z',
      updated_at: '2026-12-02T09:00:01Z',
      model: 'qwen3.5:9b',
      provider: 'ollama',
      thinking_enabled: false,
      message_count: 2,
    };
    const convB: ConversationSummary = {
      id: 'conv_b',
      title: 'Beta Thread',
      created_at: '2026-12-02T08:50:00Z',
      updated_at: '2026-12-02T08:50:01Z',
      model: 'qwen3.5:9b',
      provider: 'ollama',
      thinking_enabled: true,
      message_count: 2,
    };
    const { host } = createMockHost(makeSnapshot(), [convA, convB]);
    (host.getConversation as ReturnType<typeof vi.fn>).mockImplementation(async (id: string) => ({
      conversation: id === 'conv_b' ? convB : convA,
      messages: [
        {
          id: `${id}_u`,
          conversation_id: id,
          role: 'user',
          content: `Prompt for ${id}`,
          created_at: '2026-12-02T09:00:00Z',
          status: 'completed',
        },
        {
          id: `${id}_a`,
          conversation_id: id,
          role: 'assistant',
          content:
            id === 'conv_b'
              ? '| Metric | Value |\n|---|---|\n| Speed | Fast |\n\n```python\nprint("beta")\n```'
              : 'Alpha answer',
          created_at: '2026-12-02T09:00:01Z',
          status: 'completed',
        },
      ],
    }));

    render(<App host={host} />);

    await waitFor(() => {
      expect(screen.getByText('Alpha answer')).toBeInTheDocument();
    });

    // Switch conversation to Beta Thread and verify GFM table + code block
    fireEvent.click(screen.getByText('Beta Thread'));
    await waitFor(() => {
      expect(screen.getByText('Speed')).toBeInTheDocument();
    });
    expect(screen.getByText('Fast').tagName).toBe('TD');
    expect(screen.getByText('print("beta")')).toBeInTheDocument();

    // Rename Alpha Thread
    fireEvent.click(screen.getByRole('button', { name: 'Rename Alpha Thread' }));
    const renameInput = screen.getByLabelText('Rename conversation title');
    fireEvent.change(renameInput, { target: { value: 'Alpha Renamed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save title' }));
    await waitFor(() => {
      expect(host.renameConversation).toHaveBeenCalledWith('conv_a', 'Alpha Renamed');
    });

    // Delete Beta Thread with confirmation
    fireEvent.click(screen.getByRole('button', { name: 'Delete Beta Thread' }));
    expect(screen.getByText('Delete chat?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    await waitFor(() => {
      expect(host.deleteConversation).toHaveBeenCalledWith('conv_b');
    });

    // Start new conversation draft and verify first message submits without prior conversationId
    fireEvent.click(screen.getByRole('button', { name: /New Conversation/i }));
    expect(screen.getByRole('heading', { name: 'New conversation' })).toBeInTheDocument();
    expect(screen.getByText(/Local Qwen Conversation/i)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Conversation message input'), {
      target: { value: 'Brand new topic' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
    await waitFor(() => {
      expect(host.submitConversationMessage).toHaveBeenCalledWith({
        conversationId: undefined,
        content: 'Brand new topic',
        thinkingEnabled: false,
      });
    });
  });

  it('surfaces errors and Error orb state when Python service fails or conversation.failed arrives', async () => {
    const { host: failedHost } = createMockHost(
      makeSnapshot({
        state: 'failed',
        pid: null,
        last_error: 'Python process crashed repeatedly',
      }),
    );
    const { unmount } = render(<App host={failedHost} />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /NOVA orb state: Error/i })).toBeInTheDocument();
    });
    unmount();

    // Runtime conversation.failed + CompactPanel empty cancelled fallback
    const { host, emitEvent } = createMockHost(makeSnapshot());
    render(<App host={host} />);
    await waitFor(() => {
      expect(screen.getByLabelText('Conversation message input')).toBeInTheDocument();
    });

    const input = screen.getByLabelText('Conversation message input');
    fireEvent.change(input, { target: { value: 'Trigger error' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Stop generation' })).toBeInTheDocument();
    });

    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'conversation.failed',
        sequence: 1,
        correlation_id: 'r_err',
        payload: {
          session_id: 'sess_1',
          conversation_id: 'conv_1',
          message_id: 'msg_a_1',
          partial_content: '',
          status: 'failed',
          error_code: 'OLLAMA_UNREACHABLE',
          error_message: 'Ollama daemon offline',
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Ollama daemon offline');
    });
    expect(screen.getByRole('button', { name: /NOVA orb state: Error/i })).toBeInTheDocument();

    // CompactPanel displays fallback status/error text rather than blank area
    fireEvent.click(screen.getByRole('button', { name: /Compact Orb Panel/i }));
    expect(screen.getAllByText('Ollama daemon offline').length).toBeGreaterThanOrEqual(1);
  });

  it('runs autonomous tasks with plan timeline, Working/Thinking Orb states, Approval UI, and Emergency Stop', async () => {
    const { host, emitEvent } = createMockHost(makeSnapshot());
    render(<App host={host} />);

    fireEvent.click(screen.getByRole('button', { name: 'Tasks' }));
    await waitFor(() => {
      expect(screen.getByText(/Approved Workspaces/i)).toBeInTheDocument();
    });
    expect(screen.getByText('D:\\dev\\nova')).toBeInTheDocument();

    // Add an extra workspace root
    fireEvent.change(screen.getByLabelText('Workspace root path'), {
      target: { value: 'D:\\dev\\notes' },
    });
    fireEvent.submit(screen.getByLabelText('Workspace root path').closest('form')!);
    await waitFor(() => {
      expect(host.addWorkspaceRoot).toHaveBeenCalledWith('D:\\dev\\notes');
    });

    // Submit autonomous task -> transitions Orb to Working while executing
    fireEvent.change(screen.getByLabelText('Autonomous task objective'), {
      target: { value: 'Find README and summarize' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Task/i }));
    await waitFor(() => {
      expect(screen.getByText('Search README')).toBeInTheDocument();
    });
    expect(screen.getByText('workspace.search_files')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /NOVA orb state: Working/i })).toBeInTheDocument();

    // Stop Task button triggers cancellation
    fireEvent.click(screen.getByRole('button', { name: /Stop Task/i }));
    expect(host.cancelAgentTask).toHaveBeenCalledWith('task_m3_1');

    // Emit approval prompt -> dialog renders details and Approve forwards resolveTaskApproval
    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'task.awaiting_approval',
        sequence: 10,
        correlation_id: 'r_m3',
        payload: {
          task_id: 'task_m3_1',
          invocation_id: 'inv_2',
          tool_name: 'file.write',
          target_resource: 'notes.txt',
          reason: 'Host broker requires explicit user approval for file.write.',
          risk_level: 'medium',
          reversible: true,
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByRole('dialog', { name: /Tool execution approval required/i })).toBeInTheDocument();
    });
    expect(screen.getByText('notes.txt')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /NOVA orb state: Thinking/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(host.resolveTaskApproval).toHaveBeenCalledWith({
        taskId: 'task_m3_1',
        invocationId: 'inv_2',
        approved: true,
      });
    });

    // Emit completion event with updated getAgentTask response
    (host.getAgentTask as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      task: {
        id: 'task_m3_1',
        conversation_id: null,
        objective: 'Find README and summarize',
        status: 'completed',
        plan: ['Search README', 'Read README'],
        model: 'qwen3.5:9b',
        provider: 'ollama',
        max_steps: 8,
        max_tool_calls: 12,
        max_runtime_sec: 180,
        step_count: 2,
        tool_call_count: 1,
        approval_required_count: 1,
        started_at: '2026-12-02T10:00:00Z',
        updated_at: '2026-12-02T10:00:05Z',
        summary: 'NOVA architecture verified cleanly.',
        verification_status: 'verified',
        verification_summary: 'Verified workspace.search_files: completed',
      },
      steps: [],
      invocations: [],
      approvals: [],
      audit_events: [],
    });

    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'task.completed',
        sequence: 11,
        correlation_id: 'r_m3',
        payload: { task_id: 'task_m3_1' },
      });
    });

    await waitFor(() => {
      expect(screen.getByText('NOVA architecture verified cleanly.')).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /NOVA orb state: Idle/i })).toBeInTheDocument();

    // Emergency Stop toggles cleanly and disables Run Task
    fireEvent.click(screen.getByRole('button', { name: /Emergency Stop/i }));
    await waitFor(() => {
      expect(host.emergencyStopAgent).toHaveBeenCalledWith(true);
      expect(screen.getByRole('button', { name: /Resume Agent/i })).toBeInTheDocument();
    });
  });

  it('renders project-controlled code warning, executable provenance, command, and directory for project.run_tests approvals', async () => {
    const { host, emitEvent } = createMockHost(makeSnapshot());
    render(<App host={host} />);

    fireEvent.click(screen.getByRole('button', { name: 'Tasks' }));
    await waitFor(() => {
      expect(screen.getByText(/Autonomous Agent Execution/i)).toBeInTheDocument();
    });

    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'task.awaiting_approval',
        sequence: 20,
        correlation_id: 'r_proj_test',
        payload: {
          task_id: 'task_test_run',
          invocation_id: 'inv_proj_test',
          tool_name: 'project.run_tests',
          target_resource: 'pytest in .',
          reason:
            "Running 'pytest' tests executes project-controlled code inside 'D:\\dev\\nova' via 'D:\\dev\\nova\\.venv\\Scripts\\python.exe -m pytest -q'.",
          risk_level: 'high',
          reversible: true,
          execution_details: {
            executes_project_code: true,
            warning:
              'Running this test suite executes project-controlled test scripts and code inside the target workspace directory.',
            profile: 'pytest',
            project_dir: 'D:\\dev\\nova\\apps\\intelligence',
            executable: 'D:\\dev\\nova\\apps\\intelligence\\.venv\\Scripts\\python.exe',
            command: 'D:\\dev\\nova\\apps\\intelligence\\.venv\\Scripts\\python.exe -m pytest -q',
            executable_origin: 'nova_runtime_managed',
            env_keys: ['PATH', 'SYSTEMROOT', 'TEMP'],
          },
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByText('Executes Project-Controlled Code')).toBeInTheDocument();
    });
    expect(screen.getByText('pytest')).toBeInTheDocument();
    expect(screen.getByText('D:\\dev\\nova\\apps\\intelligence')).toBeInTheDocument();
    expect(screen.getByText(/nova_runtime_managed/)).toBeInTheDocument();
    expect(
      screen.getByText('D:\\dev\\nova\\apps\\intelligence\\.venv\\Scripts\\python.exe -m pytest -q'),
    ).toBeInTheDocument();
    expect(screen.getByText('PATH, SYSTEMROOT, TEMP')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Deny' }));
    await waitFor(() => {
      expect(host.resolveTaskApproval).toHaveBeenCalledWith({
        taskId: 'task_test_run',
        invocationId: 'inv_proj_test',
        approved: false,
      });
    });
  });

  it('supports M4 Compact Orb voice push-to-talk, transcript display, Speaking interruption, and honest Voice Settings', async () => {
    const { host, emitEvent } = createMockHost(makeSnapshot());
    render(<App host={host} />);

    // Open Compact Orb Panel
    await waitFor(() => {
      expect(host.voiceGetStatus).toHaveBeenCalled();
    });
    fireEvent.click(screen.getByRole('button', { name: /Compact Orb Panel/i }));

    // Mic starts explicitly disabled by default
    await waitFor(() => {
      expect(screen.getByText('Mic Off')).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /Enable Mic/i })).toBeInTheDocument();

    // Explicit user opt-in enables microphone and exposes Push to Talk
    fireEvent.click(screen.getByRole('button', { name: /Enable Mic/i }));
    await waitFor(() => {
      expect(host.voiceConfigureInput).toHaveBeenCalledWith({ microphone_enabled: true });
      expect(screen.getByRole('button', { name: /Push to Talk/i })).toBeInTheDocument();
    });

    // Start recording -> Orb reflects Recording state
    fireEvent.click(screen.getByRole('button', { name: /Push to Talk/i }));
    await waitFor(() => {
      expect(host.voiceRecordingStart).toHaveBeenCalled();
      expect(screen.getByRole('button', { name: /NOVA orb state: Recording/i })).toBeInTheDocument();
    });

    // Stop recording -> Transcribing -> transcript event -> Speaking -> Stop Speaking interrupt
    fireEvent.click(screen.getByRole('button', { name: /Stop & Send/i }));
    await waitFor(() => {
      expect(host.voiceRecordingStop).toHaveBeenCalled();
      expect(screen.getByRole('button', { name: /NOVA orb state: Transcribing/i })).toBeInTheDocument();
    });

    act(() => {
      emitEvent({
        protocol_version: '1.1',
        event: 'voice.transcript.final',
        sequence: 30,
        correlation_id: 'v_1',
        payload: { recording_id: 'rec_ui_1', text: 'Summarize the README cleanly.' },
      });
      emitEvent({
        protocol_version: '1.1',
        event: 'voice.state.changed',
        sequence: 31,
        correlation_id: 'v_1',
        payload: {
          state: 'speaking',
          previous_state: 'thinking',
          microphone_status: 'speaking',
          epoch: 2,
          reason: 'speech_started',
          active_speech_id: 'sp_ui_1',
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByText('Summarize the README cleanly.')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /NOVA orb state: Speaking/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Stop Speaking/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Stop Speaking/i }));
    await waitFor(() => {
      expect(host.voiceSpeechStop).toHaveBeenCalled();
      expect(screen.getByRole('button', { name: /NOVA orb state: Idle/i })).toBeInTheDocument();
    });

    // Switch back to Dashboard -> Settings tab and verify Voice & Audio card + Wake-Word honest unavailable badge
    fireEvent.click(screen.getByRole('button', { name: /Dashboard/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    await waitFor(() => {
      expect(screen.getByText(/Local Voice & Speech Engine \(M4\)/i)).toBeInTheDocument();
      expect(screen.getByText('Unavailable')).toBeInTheDocument();
      expect(screen.getByText(/Kokoro TTS Ready/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Test Speaker/i }));
    await waitFor(() => {
      expect(host.voiceAudioTest).toHaveBeenCalledWith({ action: 'speaker_test' });
      expect(screen.getByText(/Speaker test \(kokoro_onnx\): played 410ms cleanly/i)).toBeInTheDocument();
    });
  });
});
