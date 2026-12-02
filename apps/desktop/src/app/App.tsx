import { useCallback, useEffect, useState } from 'react';
import { LayoutDashboard, Layers, Brain, Wrench, PanelTopClose, Sparkles } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { NovaOrb } from '@/features/orb/NovaOrb';
import { CompactPanel } from '@/features/orb/CompactPanel';
import { OverviewPanel } from '@/features/dashboard/OverviewPanel';
import { PlaceholderSection } from '@/features/dashboard/PlaceholderSection';
import { formatCommandError, isTauriRuntime, novaHost, type NovaHostApi } from '@/lib/tauri';
import type {
  DashboardSection,
  EchoResult,
  OrbState,
  ServiceSnapshot,
  ShellMode,
  ShortcutStatus,
} from '@/types/nova';

export interface AppProps {
  host?: NovaHostApi;
}

const NAV_ITEMS: { id: DashboardSection; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'tasks', label: 'Tasks', icon: Layers },
  { id: 'memory', label: 'Memory', icon: Brain },
  { id: 'skills', label: 'Skills', icon: Wrench },
];

export function App({ host = novaHost }: AppProps) {
  const [shellMode, setShellMode] = useState<ShellMode>('dashboard');
  const [section, setSection] = useState<DashboardSection>('overview');
  const [snapshot, setSnapshot] = useState<ServiceSnapshot | null>(null);
  const [shortcutStatus, setShortcutStatus] = useState<ShortcutStatus | null>(null);
  const [simulatedState, setSimulatedState] = useState<OrbState | null>(null);
  const [echoResult, setEchoResult] = useState<EchoResult | null>(null);
  const [echoError, setEchoError] = useState<string | null>(null);
  const [sendingEcho, setSendingEcho] = useState(false);
  const [checkingHealth, setCheckingHealth] = useState(false);
  const [restarting, setRestarting] = useState(false);

  const runningInTauri = host !== novaHost || isTauriRuntime();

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
      } catch (err) {
        if (active) setEchoError(formatCommandError(err));
      }

      const u1 = await host.onServiceStatus((snap) => {
        if (active) setSnapshot(snap);
      });
      const u2 = await host.onServiceEvent(() => {
        // Snapshot already includes recent events on status updates; refresh snapshot on standalone events.
        void host.getServiceSnapshot().then((s) => {
          if (active) setSnapshot(s);
        });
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
      for (const unlisten of unlisteners) unlisten();
    };
  }, [host, runningInTauri]);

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
      await host.checkServiceHealth();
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
    } catch (err) {
      setEchoError(formatCommandError(err));
    } finally {
      setRestarting(false);
    }
  }, [host]);

  const handleHideWindow = useCallback(async () => {
    if (!runningInTauri) return;
    try {
      await host.toggleWindowVisibility();
    } catch (err) {
      setEchoError(formatCommandError(err));
    }
  }, [host, runningInTauri]);

  const effectiveOrbState: OrbState =
    simulatedState ??
    (sendingEcho || checkingHealth || restarting
      ? 'working'
      : echoError || snapshot?.state === 'failed' || snapshot?.state === 'stopped'
        ? 'error'
        : 'idle');

  if (shellMode === 'compact') {
    return (
      <main className="flex min-h-screen items-center justify-center bg-zinc-950 p-6">
        <CompactPanel
          orbState={effectiveOrbState}
          simulatedState={simulatedState}
          onSimulateState={setSimulatedState}
          snapshot={snapshot}
          echoResult={echoResult}
          echoError={echoError}
          sending={sendingEcho}
          onSendEcho={handleSendEcho}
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
              simulated={simulatedState !== null}
              onClick={() => setShellMode('compact')}
            />
            <div>
              <div className="flex items-center gap-1.5 text-sm font-semibold tracking-wider text-zinc-100">
                NOVA
                <Badge tone="info">M1</Badge>
              </div>
              <div className="text-[11px] capitalize text-zinc-400">
                Orb: {effectiveOrbState}
                {simulatedState ? ' (sim)' : ''}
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
                  className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    active
                      ? 'bg-cyan-500/15 text-cyan-200 border border-cyan-500/30'
                      : 'text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200 border border-transparent'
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
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px] text-zinc-400">
              <span>Simulate Orb State</span>
              {simulatedState && (
                <button
                  type="button"
                  onClick={() => setSimulatedState(null)}
                  className="text-cyan-400 hover:underline"
                >
                  Live
                </button>
              )}
            </div>
            <div className="grid grid-cols-3 gap-1">
              {(['idle', 'listening', 'thinking', 'working', 'speaking', 'error'] as OrbState[]).map(
                (st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setSimulatedState(simulatedState === st ? null : st)}
                    className={`rounded border px-1.5 py-1 text-[11px] capitalize ${
                      effectiveOrbState === st
                        ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200'
                        : 'border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    {st}
                  </button>
                ),
              )}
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

      <main className="flex-1 p-6">
        <header className="mb-5 flex items-center justify-between border-b border-zinc-800/80 pb-4">
          <div>
            <h1 className="text-lg font-semibold capitalize text-zinc-100">{section}</h1>
            <p className="text-xs text-zinc-400">
              Local-first desktop operator foundation · Supervised Rust ↔ Python IPC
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
          <PlaceholderSection
            title="Tasks & Operator Execution"
            milestone="M3"
            description="Bounded task state machine, permission approval cards, cancellation, and action receipts will be implemented in M3 after M2 model conversation integration."
          />
        )}

        {section === 'memory' && (
          <PlaceholderSection
            title="Encrypted Local Memory"
            milestone="M5"
            description="Inspectable, editable SQLCipher + DPAPI persistent memory and Context Capsules will be implemented in M5."
          />
        )}

        {section === 'skills' && (
          <PlaceholderSection
            title="Personal Skill Library"
            milestone="M6"
            description="Versioned, user-reviewed reusable workflows and Digital Workspace Twin integration will be implemented in M6."
          />
        )}
      </main>
    </div>
  );
}

export default App;
