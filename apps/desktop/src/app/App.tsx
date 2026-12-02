import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Brain,
  LayoutDashboard,
  Layers,
  MessageSquare,
  PanelTopClose,
  Settings,
  Sparkles,
  Wrench,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ChatPanel } from '@/features/chat/ChatPanel';
import { OverviewPanel } from '@/features/dashboard/OverviewPanel';
import { PlaceholderSection } from '@/features/dashboard/PlaceholderSection';
import { CompactPanel } from '@/features/orb/CompactPanel';
import { NovaOrb } from '@/features/orb/NovaOrb';
import { SettingsPanel } from '@/features/settings/SettingsPanel';
import { ApprovalCard } from '@/features/tasks/ApprovalCard';
import { TasksPanel } from '@/features/tasks/TasksPanel';
import { formatCommandError, isTauriRuntime, novaHost, type NovaHostApi } from '@/lib/tauri';
import type {
  AgentTaskDetailResponse,
  AgentTaskRecord,
  ConversationSummary,
  DashboardSection,
  EchoResult,
  MessageRecord,
  ModelInspectResponse,
  ModelSettings,
  OllamaStatus,
  OrbState,
  PendingApprovalPrompt,
  ServiceSnapshot,
  SettingsPatch,
  ShellMode,
  ShortcutStatus,
  ToolMetadata,
  VoiceAudioTestResponse,
  VoiceDevicesResponse,
  VoiceInputPatch,
  VoiceOutputPatch,
  VoiceRoute,
  VoiceStatusResponse,
} from '@/types/nova';

export interface AppProps {
  host?: NovaHostApi;
}

const NAV_ITEMS: { id: DashboardSection; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'chat', label: 'Chat', icon: MessageSquare },
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'tasks', label: 'Tasks', icon: Layers },
  { id: 'memory', label: 'Memory', icon: Brain },
  { id: 'skills', label: 'Skills', icon: Wrench },
  { id: 'settings', label: 'Settings', icon: Settings },
];

export function App({ host = novaHost }: AppProps) {
  const [shellMode, setShellMode] = useState<ShellMode>('dashboard');
  const [section, setSection] = useState<DashboardSection>('chat');
  const [snapshot, setSnapshot] = useState<ServiceSnapshot | null>(null);
  const [shortcutStatus, setShortcutStatus] = useState<ShortcutStatus | null>(null);

  // M1 Echo diagnostics state (kept on Overview)
  const [echoResult, setEchoResult] = useState<EchoResult | null>(null);
  const [echoError, setEchoError] = useState<string | null>(null);
  const [sendingEcho, setSendingEcho] = useState(false);
  const [checkingHealth, setCheckingHealth] = useState(false);
  const [restarting, setRestarting] = useState(false);

  // M2 Conversational & Model Settings state
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversation, setActiveConversation] = useState<ConversationSummary | null>(null);
  const [messages, setMessages] = useState<MessageRecord[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [reasoningActive, setReasoningActive] = useState(false);
  const [thinkingEnabled, setThinkingEnabled] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [chatError, setChatError] = useState<string | null>(null);
  const [settings, setSettings] = useState<ModelSettings | null>(null);
  const [ollamaStatus, setOllamaStatus] = useState<OllamaStatus | null>(null);
  const [inspection, setInspection] = useState<ModelInspectResponse | null>(null);
  const [savingSettings, setSavingSettings] = useState(false);
  const [inspectingModel, setInspectingModel] = useState(false);
  const [settingsError, setSettingsError] = useState<string | null>(null);

  // M3 Autonomous Agent, Tool Registry & Permission Broker state
  const [tasks, setTasks] = useState<AgentTaskRecord[]>([]);
  const [activeTaskDetail, setActiveTaskDetail] = useState<AgentTaskDetailResponse | null>(null);
  const [workspaceRoots, setWorkspaceRoots] = useState<string[]>([]);
  const [tools, setTools] = useState<ToolMetadata[]>([]);
  const [pendingApproval, setPendingApproval] = useState<PendingApprovalPrompt | null>(null);
  const [emergencyStopActive, setEmergencyStopActive] = useState(false);
  const [submittingTask, setSubmittingTask] = useState(false);
  const [resolvingApproval, setResolvingApproval] = useState(false);
  const [taskError, setTaskError] = useState<string | null>(null);

  // M4 Local Voice & Speech state
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatusResponse | null>(null);
  const [voiceDevices, setVoiceDevices] = useState<VoiceDevicesResponse | null>(null);
  const [voiceRoute, setVoiceRoute] = useState<VoiceRoute>('agent');
  const [liveTranscript, setLiveTranscript] = useState<string | null>(null);
  const [transcriptFinal, setTranscriptFinal] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [savingVoice, setSavingVoice] = useState(false);
  const [testingAudio, setTestingAudio] = useState(false);
  const [lastAudioTest, setLastAudioTest] = useState<VoiceAudioTestResponse | null>(null);

  const activeSessionRef = useRef<string | null>(null);
  const activeConvIdRef = useRef<string | null>(null);
  const activeTaskIdRef = useRef<string | null>(null);
  const loadedOnceRef = useRef(false);
  const searchQueryRef = useRef('');
  searchQueryRef.current = searchQuery;

  const runningInTauri = host !== novaHost || isTauriRuntime();

  const refreshConversations = useCallback(
    async (query?: string) => {
      try {
        const res = await host.listConversations(100, query?.trim() ? query.trim() : undefined);
        setConversations(res.conversations);
        return res.conversations;
      } catch (err) {
        setChatError(formatCommandError(err));
        return [];
      }
    },
    [host],
  );

  const loadConversationDetail = useCallback(
    async (convId: string) => {
      try {
        const detail = await host.getConversation(convId);
        activeConvIdRef.current = detail.conversation.id;
        setActiveConversation(detail.conversation);
        setThinkingEnabled(detail.conversation.thinking_enabled);
        setMessages(detail.messages);
        setChatError(null);
      } catch (err) {
        setChatError(formatCommandError(err));
      }
    },
    [host],
  );

  const refreshTasks = useCallback(async () => {
    try {
      const res = await host.listAgentTasks(50);
      setTasks(res.tasks);
      setEmergencyStopActive(res.emergency_stop_active);
      return res.tasks;
    } catch {
      return [];
    }
  }, [host]);

  const loadTaskDetail = useCallback(
    async (taskId: string) => {
      try {
        const detail = await host.getAgentTask(taskId);
        activeTaskIdRef.current = detail.task.id;
        setActiveTaskDetail(detail);
      } catch (err) {
        setTaskError(formatCommandError(err));
      }
    },
    [host],
  );

  const loadInitialM2Data = useCallback(async () => {
    try {
      const convPromise = host.listConversations(100).then(async (convListRes) => {
        setConversations(convListRes.conversations);
        if (convListRes.conversations.length > 0 && !activeConvIdRef.current) {
          await loadConversationDetail(convListRes.conversations[0].id);
        }
      });
      const settingsPromise = host.getModelSettings().then((settingsRes) => {
        setSettings(settingsRes.settings);
        setOllamaStatus(settingsRes.ollama);
        setThinkingEnabled(settingsRes.settings.thinking_enabled);
      });
      const agentPromise = Promise.all([
        host.listWorkspaceRoots().then((r) => setWorkspaceRoots(r.roots)).catch(() => {}),
        host.listTools().then((t) => setTools(t.tools)).catch(() => {}),
        host.voiceGetStatus().then((v) => setVoiceStatus(v)).catch(() => {}),
        host.voiceListDevices().then((d) => setVoiceDevices(d)).catch(() => {}),
        refreshTasks().then(async (taskList) => {
          if (taskList.length > 0 && !activeTaskIdRef.current) {
            await loadTaskDetail(taskList[0].id);
          }
        }),
      ]);
      await Promise.all([convPromise, settingsPromise, agentPromise]);
    } catch (err) {
      setChatError(formatCommandError(err));
    }
  }, [host, loadConversationDetail, loadTaskDetail, refreshTasks]);

  useEffect(() => {
    if (!runningInTauri) return;
    let active = true;
    const unlisteners: Array<() => void> = [];

    const init = async () => {
      try {
        const [snap, shortcut] = await Promise.all([
          host.getServiceSnapshot(),
          host.getShortcutStatus(),
        ]);
        if (!active) return;
        setSnapshot(snap);
        setShortcutStatus(shortcut);
        if (snap.health?.ollama) {
          setOllamaStatus(snap.health.ollama);
        }
        if ((snap.state === 'ready' || snap.state === 'degraded') && !loadedOnceRef.current) {
          loadedOnceRef.current = true;
          void loadInitialM2Data();
        }
      } catch (err) {
        if (active) setEchoError(formatCommandError(err));
      }

      const u1 = await host.onServiceStatus((snap) => {
        if (!active) return;
        setSnapshot(snap);
        if (snap.health?.ollama) {
          setOllamaStatus(snap.health.ollama);
        }
        if ((snap.state === 'ready' || snap.state === 'degraded') && !loadedOnceRef.current) {
          loadedOnceRef.current = true;
          void loadInitialM2Data();
        }
      });

      const u2 = await host.onServiceEvent((evt) => {
        if (!active) return;

        if (evt.event === 'agent.emergency_stopped') {
          const stopped = Boolean(evt.payload.active);
          setEmergencyStopActive(stopped);
          if (stopped) {
            setPendingApproval(null);
          }
          void refreshTasks();
          return;
        }

        if (
          evt.event.startsWith('task.') ||
          evt.event === 'agent.permission_denied' ||
          evt.event === 'agent.authorization_requested'
        ) {
          const evtTaskId = typeof evt.payload.task_id === 'string' ? evt.payload.task_id : null;
          if (evt.event === 'task.awaiting_approval' && evtTaskId) {
            const invId =
              typeof evt.payload.invocation_id === 'string' ? evt.payload.invocation_id : '';
            if (invId) {
              const rawDetails =
                evt.payload.execution_details &&
                typeof evt.payload.execution_details === 'object' &&
                !Array.isArray(evt.payload.execution_details)
                  ? (evt.payload.execution_details as PendingApprovalPrompt['execution_details'])
                  : null;
              setPendingApproval({
                task_id: evtTaskId,
                invocation_id: invId,
                tool_name:
                  typeof evt.payload.tool_name === 'string' ? evt.payload.tool_name : 'tool',
                target_resource:
                  typeof evt.payload.target_resource === 'string'
                    ? evt.payload.target_resource
                    : '',
                reason:
                  typeof evt.payload.reason === 'string'
                    ? evt.payload.reason
                    : 'Approval required before execution.',
                risk_level:
                  typeof evt.payload.risk_level === 'string' ? evt.payload.risk_level : 'medium',
                reversible: Boolean(evt.payload.reversible),
                execution_details: rawDetails,
              });
            }
          }

          if (evt.event === 'task.completed' || evt.event === 'task.cancelled') {
            setTaskError(null);
            setPendingApproval((prev) => (prev && prev.task_id === evtTaskId ? null : prev));
          } else if (evt.event === 'task.failed') {
            const msg =
              typeof evt.payload.error_message === 'string'
                ? evt.payload.error_message
                : 'Autonomous task failed.';
            if (evtTaskId && evtTaskId === activeTaskIdRef.current) {
              setTaskError(msg);
            }
            setPendingApproval((prev) => (prev && prev.task_id === evtTaskId ? null : prev));
          }

          void refreshTasks();
          if (
            evtTaskId &&
            (evtTaskId === activeTaskIdRef.current || evt.event === 'task.created')
          ) {
            void loadTaskDetail(evtTaskId);
          }
          return;
        }

        if (!evt.event.startsWith('conversation.')) {
          if (evt.event.startsWith('voice.')) {
            const vp = evt.payload;
            if (evt.event === 'voice.state.changed') {
              const nextState = typeof vp.state === 'string' ? vp.state : 'idle';
              const nextMic =
                typeof vp.microphone_status === 'string' ? vp.microphone_status : 'off';
              setVoiceStatus((prev) =>
                prev
                  ? {
                      ...prev,
                      state: nextState,
                      microphone_status: nextMic,
                      epoch: typeof vp.epoch === 'number' ? vp.epoch : prev.epoch,
                      active_recording_id:
                        typeof vp.active_recording_id === 'string' ? vp.active_recording_id : null,
                      active_speech_id:
                        typeof vp.active_speech_id === 'string' ? vp.active_speech_id : null,
                      active_task_id: typeof vp.task_id === 'string' ? vp.task_id : null,
                      active_session_id: typeof vp.session_id === 'string' ? vp.session_id : null,
                      last_error: typeof vp.last_error === 'string' ? vp.last_error : null,
                    }
                  : prev,
              );
              if (nextState === 'recording' || nextState === 'idle') {
                setVoiceError(null);
              }
              return;
            }
            if (evt.event === 'voice.devices.updated') {
              setVoiceDevices(vp as unknown as VoiceDevicesResponse);
              return;
            }
            if (evt.event === 'voice.transcript.partial') {
              if (typeof vp.text === 'string' && vp.text.trim()) {
                setLiveTranscript(vp.text);
                setTranscriptFinal(false);
              }
              return;
            }
            if (evt.event === 'voice.transcript.final') {
              setLiveTranscript(typeof vp.text === 'string' ? vp.text : '');
              setTranscriptFinal(true);
              setVoiceError(null);
              return;
            }
            if (evt.event === 'voice.conversation.updated') {
              const cid = typeof vp.conversation_id === 'string' ? vp.conversation_id : null;
              void refreshConversations(searchQueryRef.current);
              if (cid && (activeConvIdRef.current === cid || !activeConvIdRef.current)) {
                void loadConversationDetail(cid);
              }
              if (typeof vp.task_id === 'string') {
                void refreshTasks();
              }
              return;
            }
            if (evt.event === 'voice.error') {
              const errCode = typeof vp.error_code === 'string' ? vp.error_code : 'VOICE_ERROR';
              const errMsg = typeof vp.message === 'string' ? vp.message : 'Voice error occurred.';
              setVoiceError(`[${errCode}] ${errMsg}`);
              return;
            }
            return;
          }
          void host.getServiceSnapshot().then((s) => {
            if (active) setSnapshot(s);
          });
          return;
        }

        const payload = evt.payload;
        const evtSessionId = typeof payload.session_id === 'string' ? payload.session_id : null;
        if (!evtSessionId || evtSessionId !== activeSessionRef.current) {
          return;
        }

        const msgId = typeof payload.message_id === 'string' ? payload.message_id : null;

        if (evt.event === 'conversation.delta') {
          const delta = typeof payload.delta === 'string' ? payload.delta : '';
          const phase = payload.phase === 'reasoning' ? 'reasoning' : 'responding';
          setReasoningActive(phase === 'reasoning' && !delta);
          if (delta && msgId) {
            setMessages((prev) =>
              prev.map((m) => (m.id === msgId ? { ...m, content: m.content + delta } : m)),
            );
          }
          return;
        }

        if (evt.event === 'conversation.completed') {
          const content = typeof payload.content === 'string' ? payload.content : '';
          const promptTokens =
            typeof payload.prompt_tokens === 'number' ? payload.prompt_tokens : null;
          const completionTokens =
            typeof payload.completion_tokens === 'number' ? payload.completion_tokens : null;
          const totalDurationMs =
            typeof payload.total_duration_ms === 'number' ? payload.total_duration_ms : null;

          activeSessionRef.current = null;
          setActiveSessionId(null);
          setReasoningActive(false);

          if (msgId) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === msgId
                  ? {
                      ...m,
                      content,
                      status: 'completed',
                      prompt_tokens: promptTokens,
                      completion_tokens: completionTokens,
                      total_duration_ms: totalDurationMs,
                    }
                  : m,
              ),
            );
          }
          void refreshConversations(searchQueryRef.current);
          return;
        }

        if (evt.event === 'conversation.cancelled') {
          const partial = typeof payload.partial_content === 'string' ? payload.partial_content : '';
          activeSessionRef.current = null;
          setActiveSessionId(null);
          setReasoningActive(false);
          if (msgId) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === msgId ? { ...m, content: partial, status: 'cancelled' } : m,
              ),
            );
          }
          void refreshConversations(searchQueryRef.current);
          return;
        }

        if (evt.event === 'conversation.failed') {
          const partial = typeof payload.partial_content === 'string' ? payload.partial_content : '';
          const status = payload.status === 'incomplete' ? 'incomplete' : 'failed';
          const errCode = typeof payload.error_code === 'string' ? payload.error_code : 'ERROR';
          const errMsg =
            typeof payload.error_message === 'string'
              ? payload.error_message
              : 'Generation failed.';

          activeSessionRef.current = null;
          setActiveSessionId(null);
          setReasoningActive(false);
          setChatError(`[${errCode}] ${errMsg}`);
          if (msgId) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === msgId
                  ? { ...m, content: partial, status, error_message: errMsg }
                  : m,
              ),
            );
          }
          void refreshConversations(searchQueryRef.current);
        }
      });

      const u3 = await host.onShortcutTriggered(() => {
        if (active) {
          setShellMode((prev) => (prev === 'compact' ? 'dashboard' : 'compact'));
        }
      });
      unlisteners.push(u1, u2, u3);
    };

    void init();
    return () => {
      active = false;
      loadedOnceRef.current = false;
      for (const unlisten of unlisteners) unlisten();
    };
  }, [host, loadInitialM2Data, loadTaskDetail, refreshConversations, refreshTasks, runningInTauri]);

  // Search conversations when searchQuery changes
  useEffect(() => {
    if (!runningInTauri || !loadedOnceRef.current) return;
    const handle = window.setTimeout(() => {
      void refreshConversations(searchQuery);
    }, 150);
    return () => window.clearTimeout(handle);
  }, [refreshConversations, runningInTauri, searchQuery]);

  const handleSendMessage = useCallback(
    async (content: string) => {
      if (activeSessionRef.current !== null) return;
      setChatError(null);
      try {
        const res = await host.submitConversationMessage({
          conversationId: activeConvIdRef.current ?? undefined,
          content,
          thinkingEnabled,
        });
        activeConvIdRef.current = res.conversation_id;
        activeSessionRef.current = res.session_id;
        setActiveSessionId(res.session_id);
        setReasoningActive(thinkingEnabled);
        setActiveConversation(res.conversation);
        setMessages((prev) => [...prev, res.user_message, res.assistant_message]);
        void refreshConversations(searchQuery);
      } catch (err) {
        setChatError(formatCommandError(err));
      }
    },
    [host, refreshConversations, searchQuery, thinkingEnabled],
  );

  const handleStopGeneration = useCallback(async () => {
    const sid = activeSessionRef.current;
    if (!sid) return;
    try {
      await host.cancelConversationGeneration({ sessionId: sid });
    } catch (err) {
      setChatError(formatCommandError(err));
    }
  }, [host]);

  const handleNewConversation = useCallback(async () => {
    if (activeSessionRef.current !== null) return;
    setChatError(null);
    activeConvIdRef.current = null;
    setActiveConversation(null);
    setMessages([]);
    if (settings) {
      setThinkingEnabled(settings.thinking_enabled);
    }
  }, [settings]);

  const handleSelectConversation = useCallback(
    async (convId: string) => {
      if (activeSessionRef.current !== null) return;
      await loadConversationDetail(convId);
    },
    [loadConversationDetail],
  );

  const handleRenameConversation = useCallback(
    async (convId: string, title: string) => {
      try {
        const res = await host.renameConversation(convId, title);
        if (activeConvIdRef.current === convId) {
          setActiveConversation(res.conversation);
        }
        await refreshConversations(searchQuery);
      } catch (err) {
        setChatError(formatCommandError(err));
      }
    },
    [host, refreshConversations, searchQuery],
  );

  const handleDeleteConversation = useCallback(
    async (convId: string) => {
      try {
        await host.deleteConversation(convId);
        const list = await refreshConversations(searchQuery);
        if (activeConvIdRef.current === convId) {
          activeConvIdRef.current = null;
          setActiveConversation(null);
          setMessages([]);
          if (list.length > 0) {
            await loadConversationDetail(list[0].id);
          }
        }
      } catch (err) {
        setChatError(formatCommandError(err));
      }
    },
    [host, loadConversationDetail, refreshConversations, searchQuery],
  );

  const handleSaveSettings = useCallback(
    async (patch: SettingsPatch) => {
      setSavingSettings(true);
      setSettingsError(null);
      try {
        const res = await host.updateModelSettings(patch);
        setSettings(res.settings);
        setThinkingEnabled(res.settings.thinking_enabled);
        const insp = await host.inspectOllamaModel(res.settings.model);
        setInspection(insp);
        setOllamaStatus(insp.ollama);
      } catch (err) {
        setSettingsError(formatCommandError(err));
      } finally {
        setSavingSettings(false);
      }
    },
    [host],
  );

  const handleTestConnectivity = useCallback(
    async (model?: string) => {
      setInspectingModel(true);
      setSettingsError(null);
      try {
        const res = await host.inspectOllamaModel(model);
        setInspection(res);
        setOllamaStatus(res.ollama);
      } catch (err) {
        setSettingsError(formatCommandError(err));
      } finally {
        setInspectingModel(false);
      }
    },
    [host],
  );

  const handleSendEcho = useCallback(
    async (message: string) => {
      setSendingEcho(true);
      setEchoError(null);
      try {
        const result = await host.sendEchoMessage(message);
        setEchoResult(result);
        const snap = await host.getServiceSnapshot();
        setSnapshot(snap);
      } catch (err) {
        setEchoError(formatCommandError(err));
      } finally {
        setSendingEcho(false);
      }
    },
    [host],
  );

  const handleRefreshHealth = useCallback(async () => {
    setCheckingHealth(true);
    setEchoError(null);
    try {
      const health = await host.checkServiceHealth();
      setOllamaStatus(health.ollama);
      const snap = await host.getServiceSnapshot();
      setSnapshot(snap);
    } catch (err) {
      setEchoError(formatCommandError(err));
    } finally {
      setCheckingHealth(false);
    }
  }, [host]);

  const handleRestartService = useCallback(async () => {
    setRestarting(true);
    setEchoError(null);
    try {
      const snap = await host.restartIntelligenceService();
      setSnapshot(snap);
      if (snap.health?.ollama) {
        setOllamaStatus(snap.health.ollama);
      }
    } catch (err) {
      setEchoError(formatCommandError(err));
    } finally {
      setRestarting(false);
    }
  }, [host]);

  const handleHideWindow = useCallback(async () => {
    if (!runningInTauri) return;
    try {
      await host.hideMainWindow();
    } catch (err) {
      setEchoError(formatCommandError(err));
    }
  }, [host, runningInTauri]);

  // M3 Autonomous Agent Handlers
  const handleSubmitTask = useCallback(
    async (objective: string) => {
      setSubmittingTask(true);
      setTaskError(null);
      try {
        const res = await host.submitAgentTask({
          objective,
          conversationId: activeConvIdRef.current ?? undefined,
          thinkingEnabled: false,
        });
        activeTaskIdRef.current = res.task.id;
        await refreshTasks();
        await loadTaskDetail(res.task.id);
      } catch (err) {
        setTaskError(formatCommandError(err));
      } finally {
        setSubmittingTask(false);
      }
    },
    [host, loadTaskDetail, refreshTasks],
  );

  const handleSelectTask = useCallback(
    async (taskId: string) => {
      setTaskError(null);
      await loadTaskDetail(taskId);
    },
    [loadTaskDetail],
  );

  const handleCancelTask = useCallback(
    async (taskId: string) => {
      try {
        await host.cancelAgentTask(taskId);
      } catch (err) {
        setTaskError(formatCommandError(err));
      }
    },
    [host],
  );

  const handleResolveApproval = useCallback(
    async (approved: boolean) => {
      if (!pendingApproval) return;
      setResolvingApproval(true);
      try {
        await host.resolveTaskApproval({
          taskId: pendingApproval.task_id,
          invocationId: pendingApproval.invocation_id,
          approved,
        });
        const tid = pendingApproval.task_id;
        setPendingApproval(null);
        await loadTaskDetail(tid);
      } catch (err) {
        setTaskError(formatCommandError(err));
      } finally {
        setResolvingApproval(false);
      }
    },
    [host, loadTaskDetail, pendingApproval],
  );

  const handleToggleEmergencyStop = useCallback(
    async (activeFlag: boolean) => {
      try {
        const res = await host.emergencyStopAgent(activeFlag);
        setEmergencyStopActive(res.active);
        if (res.active) {
          setPendingApproval(null);
        }
        await refreshTasks();
        if (activeTaskIdRef.current) {
          await loadTaskDetail(activeTaskIdRef.current);
        }
      } catch (err) {
        setTaskError(formatCommandError(err));
      }
    },
    [host, loadTaskDetail, refreshTasks],
  );

  const handleAddWorkspaceRoot = useCallback(
    async (path: string) => {
      setTaskError(null);
      try {
        const res = await host.addWorkspaceRoot(path);
        setWorkspaceRoots(res.roots);
      } catch (err) {
        setTaskError(formatCommandError(err));
      }
    },
    [host],
  );

  const handleRemoveWorkspaceRoot = useCallback(
    async (path: string) => {
      setTaskError(null);
      try {
        const res = await host.removeWorkspaceRoot(path);
        setWorkspaceRoots(res.roots);
      } catch (err) {
        setTaskError(formatCommandError(err));
      }
    },
    [host],
  );

  // M4 Local Voice & Speech Handlers
  const handleEnableMicrophone = useCallback(async () => {
    setVoiceError(null);
    setSavingVoice(true);
    try {
      const next = await host.voiceConfigureInput({ microphone_enabled: true });
      setVoiceStatus(next);
    } catch (err) {
      setVoiceError(formatCommandError(err));
    } finally {
      setSavingVoice(false);
    }
  }, [host]);

  const handleStartRecording = useCallback(async () => {
    setVoiceError(null);
    try {
      await host.voiceRecordingStart({
        mode: 'push_to_talk',
        route: voiceRoute,
        autoSubmit: true,
        conversationId: activeConvIdRef.current ?? undefined,
        thinkingEnabled,
      });
      setLiveTranscript(null);
      setTranscriptFinal(false);
      setVoiceStatus(await host.voiceGetStatus());
    } catch (err) {
      setVoiceError(formatCommandError(err));
    }
  }, [host, thinkingEnabled, voiceRoute]);

  const handleStopRecording = useCallback(async () => {
    setVoiceError(null);
    try {
      await host.voiceRecordingStop();
      setVoiceStatus(await host.voiceGetStatus());
    } catch (err) {
      setVoiceError(formatCommandError(err));
    }
  }, [host]);

  const handleCancelRecording = useCallback(async () => {
    setVoiceError(null);
    try {
      await host.voiceRecordingCancel({ reason: 'user_cancelled' });
      setVoiceStatus(await host.voiceGetStatus());
    } catch (err) {
      setVoiceError(formatCommandError(err));
    }
  }, [host]);

  const handleCancelTranscription = useCallback(async () => {
    setVoiceError(null);
    try {
      await host.voiceTranscriptionCancel({ reason: 'user_cancelled' });
      setVoiceStatus(await host.voiceGetStatus());
    } catch (err) {
      setVoiceError(formatCommandError(err));
    }
  }, [host]);

  const handleStopSpeaking = useCallback(async () => {
    setVoiceError(null);
    try {
      await host.voiceSpeechStop({ reason: 'user_stopped' });
      setVoiceStatus(await host.voiceGetStatus());
    } catch (err) {
      setVoiceError(formatCommandError(err));
    }
  }, [host]);

  const handleSpeakText = useCallback(
    async (text: string) => {
      setVoiceError(null);
      try {
        await host.voiceSpeechSpeak({ text, interruptExisting: true });
        setVoiceStatus(await host.voiceGetStatus());
      } catch (err) {
        setVoiceError(formatCommandError(err));
      }
    },
    [host],
  );

  const handleConfigureVoiceInput = useCallback(
    async (patch: VoiceInputPatch) => {
      setSavingVoice(true);
      setVoiceError(null);
      try {
        setVoiceStatus(await host.voiceConfigureInput(patch));
      } catch (err) {
        setVoiceError(formatCommandError(err));
      } finally {
        setSavingVoice(false);
      }
    },
    [host],
  );

  const handleConfigureVoiceOutput = useCallback(
    async (patch: VoiceOutputPatch) => {
      setSavingVoice(true);
      setVoiceError(null);
      try {
        setVoiceStatus(await host.voiceConfigureOutput(patch));
      } catch (err) {
        setVoiceError(formatCommandError(err));
      } finally {
        setSavingVoice(false);
      }
    },
    [host],
  );

  const handleRefreshVoiceDevices = useCallback(async () => {
    setVoiceError(null);
    try {
      setVoiceDevices(await host.voiceListDevices());
    } catch (err) {
      setVoiceError(formatCommandError(err));
    }
  }, [host]);

  const handleConfigureWakeWord = useCallback(
    async (enabled: boolean) => {
      setSavingVoice(true);
      setVoiceError(null);
      try {
        setVoiceStatus(await host.voiceWakeWordConfigure(enabled));
      } catch (err) {
        setVoiceError(formatCommandError(err));
      } finally {
        setSavingVoice(false);
      }
    },
    [host],
  );

  const handleTestAudio = useCallback(
    async (action: 'mic_level' | 'speaker_test') => {
      setTestingAudio(true);
      setVoiceError(null);
      try {
        const res = await host.voiceAudioTest({ action });
        setLastAudioTest(res);
      } catch (err) {
        setVoiceError(formatCommandError(err));
      } finally {
        setTestingAudio(false);
      }
    },
    [host],
  );

  // Real M3+M4 Orb State transitions driven by live chat, agent, and voice events.
  const activeAgentStatus = activeTaskDetail?.task.status ?? null;
  const activeVoiceState = voiceStatus?.state ?? 'idle';
  const effectiveOrbState: OrbState =
    activeVoiceState === 'recording'
      ? 'recording'
      : activeVoiceState === 'transcribing'
        ? 'transcribing'
        : activeVoiceState === 'speaking'
          ? 'speaking'
          : activeVoiceState === 'wake_listening'
            ? 'listening'
            : activeVoiceState === 'interrupted'
              ? 'interrupted'
              : activeVoiceState === 'error'
                ? 'error'
                : pendingApproval !== null ||
                    activeSessionId !== null ||
                    activeVoiceState === 'thinking' ||
                    activeAgentStatus === 'queued' ||
                    activeAgentStatus === 'planning' ||
                    activeAgentStatus === 'awaiting_approval' ||
                    activeAgentStatus === 'verifying'
                  ? 'thinking'
                  : activeAgentStatus === 'executing'
                    ? 'working'
                    : chatError ||
                        echoError ||
                        taskError ||
                        voiceError ||
                        snapshot?.state === 'failed' ||
                        snapshot?.state === 'stopped'
                      ? 'error'
                      : 'idle';

  const latestAssistant =
    [...messages].reverse().find((m) => m.role === 'assistant') ?? null;
  const activeModel = activeConversation?.model ?? settings?.model ?? 'qwen3.5:9b';

  if (shellMode === 'compact') {
    return (
      <main className="flex min-h-screen items-center justify-center bg-zinc-950 p-6">
        <CompactPanel
          orbState={effectiveOrbState}
          snapshot={snapshot}
          activeModel={activeModel}
          latestAssistantMessage={latestAssistant}
          chatError={chatError}
          isStreaming={activeSessionId !== null}
          reasoningActive={reasoningActive}
          voiceStatus={voiceStatus}
          voiceRoute={voiceRoute}
          liveTranscript={liveTranscript}
          transcriptFinal={transcriptFinal}
          voiceError={voiceError}
          emergencyStopActive={emergencyStopActive}
          onVoiceRouteChange={setVoiceRoute}
          onEnableMicrophone={handleEnableMicrophone}
          onStartRecording={handleStartRecording}
          onStopRecording={handleStopRecording}
          onCancelRecording={handleCancelRecording}
          onCancelTranscription={handleCancelTranscription}
          onStopSpeaking={handleStopSpeaking}
          onSpeakText={handleSpeakText}
          onSendMessage={handleSendMessage}
          onStopGeneration={handleStopGeneration}
          onExpandDashboard={() => setShellMode('dashboard')}
          onHideWindow={handleHideWindow}
        />
      </main>
    );
  }

  return (
    <div className="flex min-h-screen bg-zinc-950 text-zinc-100">
      <aside className="flex w-60 shrink-0 flex-col justify-between border-r border-zinc-800/80 bg-zinc-950 p-4">
        <div>
          <div className="flex items-center gap-3 px-2 py-2">
            <NovaOrb
              state={effectiveOrbState}
              size="sm"
              onClick={() => setShellMode('compact')}
            />
            <div>
              <div className="flex items-center gap-1.5 text-sm font-semibold tracking-wider text-zinc-100">
                NOVA
                <Badge tone="info">M4</Badge>
              </div>
              <div className="text-[11px] capitalize text-zinc-400">
                Orb: {effectiveOrbState}
                {pendingApproval ? ' · approval' : ''}
              </div>
            </div>
          </div>

          <nav aria-label="Primary dashboard navigation" className="mt-6 space-y-1">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = section === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSection(item.id)}
                  className={`flex w-full items-center gap-2.5 rounded-lg border px-3 py-2 text-sm font-medium transition-colors ${
                    active
                      ? 'border-cyan-500/30 bg-cyan-500/15 text-cyan-200'
                      : 'border-transparent text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {item.label}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="space-y-3 border-t border-zinc-800/80 pt-3">
          <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/50 p-2.5 text-[11px]">
            <div className="font-medium text-zinc-300">Live Orb Mapping</div>
            <div className="mt-1 space-y-0.5 text-zinc-400">
              <div>Active: Idle · Recording · Transcribing</div>
              <div className="text-zinc-500">
                Thinking · Working · Speaking · Error
              </div>
            </div>
          </div>
          <Button
            size="sm"
            variant="secondary"
            className="w-full"
            onClick={() => setShellMode('compact')}
          >
            <Sparkles className="h-3.5 w-3.5" />
            Compact Orb Panel
          </Button>
        </div>
      </aside>

      <main className="flex min-w-0 flex-1 flex-col p-6">
        <header className="mb-4 flex items-center justify-between border-b border-zinc-800/80 pb-4">
          <div>
            <h1 className="text-lg font-semibold capitalize text-zinc-100">{section}</h1>
            <p className="text-xs text-zinc-400">
              Local-first AI desktop operator · Supervised Rust ↔ Python ↔ Ollama
            </p>
          </div>
          <div className="flex items-center gap-2">
            {!runningInTauri && (
              <Badge tone="warning">Browser preview mode (no Tauri host)</Badge>
            )}
            {runningInTauri && (
              <Button size="sm" variant="ghost" onClick={handleHideWindow}>
                <PanelTopClose className="h-3.5 w-3.5" />
                Hide to Tray
              </Button>
            )}
          </div>
        </header>

        {pendingApproval && section !== 'tasks' && (
          <div className="mb-4">
            <ApprovalCard
              approval={pendingApproval}
              resolving={resolvingApproval}
              onDecision={handleResolveApproval}
            />
          </div>
        )}

        {section === 'chat' && (
          <ChatPanel
            conversations={conversations}
            activeConversation={activeConversation}
            messages={messages}
            activeSessionId={activeSessionId}
            reasoningActive={reasoningActive}
            thinkingEnabled={thinkingEnabled}
            settings={settings}
            ollama={ollamaStatus}
            chatError={chatError}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
            onToggleThinking={() => setThinkingEnabled((v) => !v)}
            onNewConversation={handleNewConversation}
            onSelectConversation={handleSelectConversation}
            onRenameConversation={handleRenameConversation}
            onDeleteConversation={handleDeleteConversation}
            onSendMessage={handleSendMessage}
            onStopGeneration={handleStopGeneration}
          />
        )}

        {section === 'overview' && (
          <OverviewPanel
            snapshot={snapshot}
            shortcutStatus={shortcutStatus}
            echoResult={echoResult}
            echoError={echoError}
            sendingEcho={sendingEcho}
            restarting={restarting}
            checkingHealth={checkingHealth}
            onSendEcho={handleSendEcho}
            onRefreshHealth={handleRefreshHealth}
            onRestartService={handleRestartService}
          />
        )}

        {section === 'tasks' && (
          <TasksPanel
            tasks={tasks}
            activeTaskDetail={activeTaskDetail}
            workspaceRoots={workspaceRoots}
            tools={tools}
            pendingApproval={pendingApproval}
            emergencyStopActive={emergencyStopActive}
            submittingTask={submittingTask}
            resolvingApproval={resolvingApproval}
            taskError={taskError}
            onSubmitTask={handleSubmitTask}
            onSelectTask={handleSelectTask}
            onCancelTask={handleCancelTask}
            onResolveApproval={handleResolveApproval}
            onToggleEmergencyStop={handleToggleEmergencyStop}
            onAddRoot={handleAddWorkspaceRoot}
            onRemoveRoot={handleRemoveWorkspaceRoot}
          />
        )}

        {section === 'memory' && (
          <PlaceholderSection
            title="Encrypted Local Memory"
            milestone="M5"
            description="Inspectable, editable long-term memory and Context Capsules will be implemented in M5 (conversation persistence is active now in M2)."
          />
        )}

        {section === 'skills' && (
          <PlaceholderSection
            title="Personal Skill Library"
            milestone="M6"
            description="Versioned, user-reviewed reusable workflows and Digital Workspace Twin integration will be implemented in M6."
          />
        )}

        {section === 'settings' && (
          <SettingsPanel
            settings={settings}
            ollama={ollamaStatus}
            inspection={inspection}
            saving={savingSettings}
            inspecting={inspectingModel}
            error={settingsError}
            onSave={handleSaveSettings}
            onTestConnectivity={handleTestConnectivity}
            voiceStatus={voiceStatus}
            voiceDevices={voiceDevices}
            savingVoice={savingVoice}
            testingAudio={testingAudio}
            voiceError={voiceError}
            lastAudioTest={lastAudioTest}
            onConfigureVoiceInput={handleConfigureVoiceInput}
            onConfigureVoiceOutput={handleConfigureVoiceOutput}
            onRefreshVoiceDevices={handleRefreshVoiceDevices}
            onConfigureWakeWord={handleConfigureWakeWord}
            onTestAudio={handleTestAudio}
          />
        )}
      </main>
    </div>
  );
}

export default App;
