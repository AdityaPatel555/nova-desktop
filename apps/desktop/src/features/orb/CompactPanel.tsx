import { useState } from 'react';
import { Maximize2, Minimize2, Send, StopCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { MarkdownContent } from '@/features/chat/MarkdownContent';
import { NovaOrb } from './NovaOrb';
import type { MessageRecord, OrbState, ServiceSnapshot } from '@/types/nova';

interface CompactPanelProps {
  orbState: OrbState;
  snapshot: ServiceSnapshot | null;
  activeModel: string;
  latestAssistantMessage: MessageRecord | null;
  chatError: string | null;
  isStreaming: boolean;
  reasoningActive: boolean;
  onSendMessage: (message: string) => Promise<void>;
  onStopGeneration: () => Promise<void>;
  onExpandDashboard: () => void;
  onHideWindow: () => void;
}

export function CompactPanel({
  orbState,
  snapshot,
  activeModel,
  latestAssistantMessage,
  chatError,
  isStreaming,
  reasoningActive,
  onSendMessage,
  onStopGeneration,
  onExpandDashboard,
  onHideWindow,
}: CompactPanelProps) {
  const [message, setMessage] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!message.trim() || isStreaming) return;
    const text = message.trim();
    setMessage('');
    await onSendMessage(text);
  };

  const serviceReady = snapshot?.state === 'ready' || snapshot?.state === 'degraded';

  return (
    <div className="mx-auto flex w-full max-w-xl flex-col gap-4 rounded-2xl border border-zinc-800 bg-zinc-950/95 p-5 shadow-2xl">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <NovaOrb state={orbState} size="md" onClick={onExpandDashboard} />
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold tracking-wide text-zinc-100">NOVA</h2>
              <Badge tone={serviceReady ? 'success' : 'danger'}>
                {snapshot?.state ?? 'connecting'}
              </Badge>
              <span className="font-mono text-[11px] text-zinc-400">{activeModel}</span>
            </div>
            <p className="text-xs text-zinc-400">
              Orb: <span className="capitalize text-zinc-200">{orbState}</span>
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
          placeholder={`Ask ${activeModel}...`}
          aria-label="Quick chat input"
          className="flex-1 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-cyan-500 focus:outline-none"
        />
        {isStreaming ? (
          <Button type="button" variant="danger" onClick={() => void onStopGeneration()}>
            <StopCircle className="h-3.5 w-3.5" />
            Stop
          </Button>
        ) : (
          <Button type="submit" disabled={!message.trim()}>
            <Send className="h-3.5 w-3.5" />
            Ask
          </Button>
        )}
      </form>

      {chatError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200"
        >
          {chatError}
        </div>
      )}

      {latestAssistantMessage && (
        <div className="max-h-60 overflow-y-auto rounded-lg border border-zinc-800 bg-zinc-900/70 p-3">
          {latestAssistantMessage.status === 'streaming' && !latestAssistantMessage.content ? (
            <div className="text-xs text-cyan-300">
              {reasoningActive ? 'Reasoning with Qwen...' : 'Generating response...'}
            </div>
          ) : latestAssistantMessage.content ? (
            <MarkdownContent content={latestAssistantMessage.content} />
          ) : (
            <div className="text-xs italic text-zinc-500">
              {latestAssistantMessage.error_message ?? `Response ${latestAssistantMessage.status}.`}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
