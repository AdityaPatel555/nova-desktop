import { useState } from 'react';
import { Activity, AlertTriangle, Cpu, RefreshCw, RotateCcw, Send, Terminal } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import type { EchoResult, ServiceSnapshot, ShortcutStatus } from '@/types/nova';

interface OverviewPanelProps {
  snapshot: ServiceSnapshot | null;
  shortcutStatus: ShortcutStatus | null;
  echoResult: EchoResult | null;
  echoError: string | null;
  sendingEcho: boolean;
  restarting: boolean;
  checkingHealth: boolean;
  onSendEcho: (message: string) => Promise<void>;
  onRefreshHealth: () => Promise<void>;
  onRestartService: () => Promise<void>;
}

function stateTone(state: ServiceSnapshot['state'] | undefined) {
  switch (state) {
    case 'ready':
      return 'success';
    case 'degraded':
    case 'restarting':
      return 'warning';
    case 'starting':
    case 'handshaking':
      return 'info';
    case 'failed':
    case 'stopped':
      return 'danger';
    default:
      return 'neutral';
  }
}

export function OverviewPanel({
  snapshot,
  shortcutStatus,
  echoResult,
  echoError,
  sendingEcho,
  restarting,
  checkingHealth,
  onSendEcho,
  onRefreshHealth,
  onRestartService,
}: OverviewPanelProps) {
  const [echoInput, setEchoInput] = useState('Hello from NOVA desktop');

  const handleEchoSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!echoInput.trim() || sendingEcho) return;
    await onSendEcho(echoInput.trim());
  };

  const ollama = snapshot?.health?.ollama;
  const handshake = snapshot?.handshake;

  return (
    <div className="flex flex-col gap-4">
      {snapshot?.last_error && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3.5 text-sm text-rose-200"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <div>
            <div className="font-medium">Python Service Alert</div>
            <div className="text-xs text-rose-200/80">{snapshot.last_error}</div>
          </div>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Activity className="h-4 w-4 text-cyan-400" />
              Python Intelligence Service
            </div>
            <Badge tone={stateTone(snapshot?.state)}>{snapshot?.state ?? 'unknown'}</Badge>
          </div>
          <dl className="mt-3 grid grid-cols-2 gap-y-2 text-xs">
            <dt className="text-zinc-400">Process ID</dt>
            <dd className="text-right font-mono text-zinc-200">{snapshot?.pid ?? '—'}</dd>
            <dt className="text-zinc-400">IPC Protocol</dt>
            <dd className="text-right font-mono text-zinc-200">
              v{handshake?.protocol_version ?? snapshot?.protocol_version ?? '1.0'}
            </dd>
            <dt className="text-zinc-400">Python Runtime</dt>
            <dd className="text-right font-mono text-zinc-200">
              {handshake?.python_version ?? '—'}
            </dd>
            <dt className="text-zinc-400">Restarts (60s window)</dt>
            <dd className="text-right font-mono text-zinc-200">
              {snapshot ? `${snapshot.restart_count} / ${snapshot.max_restarts}` : '—'}
            </dd>
            <dt className="text-zinc-400">Global Shortcut</dt>
            <dd className="text-right font-mono text-zinc-200">
              {shortcutStatus
                ? `${shortcutStatus.shortcut} (${shortcutStatus.registered ? 'active' : 'unavailable'})`
                : '—'}
            </dd>
          </dl>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="secondary"
              onClick={onRefreshHealth}
              disabled={checkingHealth}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${checkingHealth ? 'animate-spin' : ''}`} />
              Check Health
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={onRestartService}
              disabled={restarting}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              {restarting ? 'Restarting...' : 'Restart Service'}
            </Button>
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Cpu className="h-4 w-4 text-cyan-400" />
              Local Ollama & Model Check
            </div>
            <Badge
              tone={
                ollama === undefined
                  ? 'neutral'
                  : ollama.reachable && ollama.target_model_installed
                    ? 'success'
                    : 'warning'
              }
            >
              {ollama === undefined
                ? 'pending'
                : ollama.reachable
                  ? ollama.target_model_installed
                    ? 'qwen3.5:9b ready'
                    : 'model missing'
                  : 'unreachable'}
            </Badge>
          </div>
          <dl className="mt-3 grid grid-cols-2 gap-y-2 text-xs">
            <dt className="text-zinc-400">Endpoint</dt>
            <dd className="truncate text-right font-mono text-zinc-200">
              {ollama?.base_url ?? 'http://localhost:11434'}
            </dd>
            <dt className="text-zinc-400">Target Model</dt>
            <dd className="text-right font-mono text-zinc-200">
              {ollama?.target_model ?? 'qwen3.5:9b'}
            </dd>
            <dt className="text-zinc-400">Installed Models</dt>
            <dd className="text-right font-mono text-zinc-200">
              {ollama?.installed_models.length ? ollama.installed_models.join(', ') : 'None detected'}
            </dd>
          </dl>
          {ollama?.error && (
            <p className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-xs text-amber-200">
              {ollama.error}
            </p>
          )}
          {handshake && (
            <div className="mt-3 border-t border-zinc-800 pt-2.5 text-xs text-zinc-400">
              Methods: <span className="font-mono text-zinc-300">{handshake.methods.join(', ')}</span>
            </div>
          )}
        </Card>
      </div>

      <Card>
        <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
          <Terminal className="h-4 w-4 text-cyan-400" />
          End-to-End IPC Echo Verification (Frontend → Rust → Python → Rust → Frontend)
        </div>
        <form onSubmit={handleEchoSubmit} className="mt-3 flex gap-2">
          <input
            type="text"
            value={echoInput}
            onChange={(e) => setEchoInput(e.target.value)}
            placeholder="Enter message for agent.echo"
            aria-label="IPC echo input"
            className="flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-cyan-500 focus:outline-none"
          />
          <Button type="submit" disabled={sendingEcho || !echoInput.trim()}>
            <Send className="h-3.5 w-3.5" />
            {sendingEcho ? 'Running...' : 'Send agent.echo'}
          </Button>
        </form>

        {echoError && (
          <div role="alert" className="mt-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
            {echoError}
          </div>
        )}

        {echoResult && (
          <div className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-100">
            <div className="font-medium">Echo response: {echoResult.echo}</div>
            <div className="mt-1 font-mono text-emerald-200/80">
              id={echoResult.correlation_id} · pid={echoResult.pid} · at={echoResult.received_at}
            </div>
          </div>
        )}
      </Card>

      {snapshot && snapshot.recent_events.length > 0 && (
        <Card>
          <div className="mb-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
            Recent Python IPC Events
          </div>
          <div className="max-h-36 space-y-1.5 overflow-y-auto font-mono text-xs text-zinc-300">
            {snapshot.recent_events
              .slice()
              .reverse()
              .map((evt) => (
                <div
                  key={`${evt.sequence}-${evt.event}`}
                  className="flex items-center justify-between rounded bg-zinc-950/70 px-2.5 py-1.5"
                >
                  <span>
                    #{evt.sequence} <span className="text-cyan-300">{evt.event}</span>
                  </span>
                  <span className="truncate text-zinc-500">
                    {evt.correlation_id ?? 'broadcast'}
                  </span>
                </div>
              ))}
          </div>
        </Card>
      )}
    </div>
  );
}
