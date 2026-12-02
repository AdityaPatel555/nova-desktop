import { useState } from 'react';
import { Maximize2, Minimize2, Send } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { ALL_ORB_STATES, NovaOrb } from './NovaOrb';
import type { EchoResult, OrbState, ServiceSnapshot } from '@/types/nova';

interface CompactPanelProps {
  orbState: OrbState;
  simulatedState: OrbState | null;
  onSimulateState: (state: OrbState | null) => void;
  snapshot: ServiceSnapshot | null;
  echoResult: EchoResult | null;
  echoError: string | null;
  sending: boolean;
  onSendEcho: (message: string) => Promise<void>;
  onExpandDashboard: () => void;
  onHideWindow: () => void;
}

export function CompactPanel({
  orbState,
  simulatedState,
  onSimulateState,
  snapshot,
  echoResult,
  echoError,
  sending,
  onSendEcho,
  onExpandDashboard,
  onHideWindow,
}: CompactPanelProps) {
  const [message, setMessage] = useState('Hello NOVA');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!message.trim() || sending) return;
    await onSendEcho(message.trim());
  };

  const serviceReady = snapshot?.state === 'ready' || snapshot?.state === 'degraded';

  return (
    <div className="mx-auto flex max-w-xl flex-col gap-4 rounded-2xl border border-zinc-800 bg-zinc-950/95 p-5 shadow-2xl">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <NovaOrb
            state={orbState}
            size="md"
            simulated={simulatedState !== null}
            onClick={onExpandDashboard}
          />
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold tracking-wide text-zinc-100">NOVA</h2>
              <Badge tone={serviceReady ? 'success' : 'danger'}>
                {snapshot?.state ?? 'connecting'}
              </Badge>
            </div>
            <p className="text-xs text-zinc-400">
              Orb: <span className="text-zinc-200 capitalize">{orbState}</span>
              {simulatedState ? ' (simulated)' : ''}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5">
          <Button size="sm" variant="secondary" onClick={onExpandDashboard}>
            <Maximize2 className="h-3.5 w-3.5" />
            Dashboard
          </Button>
          <Button size="sm" variant="ghost" onClick={onHideWindow} title="Hide to tray">
            <Minimize2 className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="flex gap-2">
        <input
          type="text"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Send agent.echo test through Rust -> Python..."
          aria-label="Echo test message"
          className="flex-1 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-cyan-500 focus:outline-none"
        />
        <Button type="submit" disabled={sending || !message.trim()}>
          <Send className="h-3.5 w-3.5" />
          {sending ? 'Sending...' : 'Echo'}
        </Button>
      </form>

      {echoError && (
        <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {echoError}
        </div>
      )}

      {echoResult && (
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-3 text-xs">
          <div className="font-medium text-cyan-300">Python Response: {echoResult.echo}</div>
          <div className="mt-1 text-zinc-400">
            Correlation: <code>{echoResult.correlation_id}</code> · PID {echoResult.pid}
          </div>
        </div>
      )}

      <div className="border-t border-zinc-800/80 pt-3">
        <div className="mb-2 flex items-center justify-between text-xs text-zinc-400">
          <span>M1 Orb State Preview (voice simulated)</span>
          {simulatedState && (
            <button
              type="button"
              onClick={() => onSimulateState(null)}
              className="text-cyan-400 hover:underline"
            >
              Reset to live
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {ALL_ORB_STATES.map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => onSimulateState(simulatedState === st ? null : st)}
              className={`rounded-md border px-2.5 py-1 text-xs capitalize transition-colors ${
                orbState === st
                  ? 'border-cyan-500/60 bg-cyan-500/15 text-cyan-200'
                  : 'border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
