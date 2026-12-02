import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BrainCircuit,
  Check,
  Edit3,
  MessageSquarePlus,
  Search,
  Send,
  StopCircle,
  Trash2,
  X,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { MarkdownContent } from '@/features/chat/MarkdownContent';
import type {
  ConversationSummary,
  MessageRecord,
  ModelSettings,
  OllamaStatus,
} from '@/types/nova';

interface ChatPanelProps {
  conversations: ConversationSummary[];
  activeConversation: ConversationSummary | null;
  messages: MessageRecord[];
  activeSessionId: string | null;
  reasoningActive: boolean;
  thinkingEnabled: boolean;
  settings: ModelSettings | null;
  ollama: OllamaStatus | null;
  chatError: string | null;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onToggleThinking: () => void;
  onNewConversation: () => Promise<void>;
  onSelectConversation: (id: string) => Promise<void>;
  onRenameConversation: (id: string, title: string) => Promise<void>;
  onDeleteConversation: (id: string) => Promise<void>;
  onSendMessage: (content: string) => Promise<void>;
  onStopGeneration: () => Promise<void>;
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function statusBadgeTone(status: MessageRecord['status']) {
  switch (status) {
    case 'completed':
      return 'success';
    case 'cancelled':
    case 'incomplete':
      return 'warning';
    case 'failed':
      return 'danger';
    default:
      return 'info';
  }
}

export function ChatPanel({
  conversations,
  activeConversation,
  messages,
  activeSessionId,
  reasoningActive,
  thinkingEnabled,
  settings,
  ollama,
  chatError,
  searchQuery,
  onSearchChange,
  onToggleThinking,
  onNewConversation,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onSendMessage,
  onStopGeneration,
}: ChatPanelProps) {
  const [draft, setDraft] = useState('');
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);

  const isStreaming = activeSessionId !== null;
  const activeModel = activeConversation?.model ?? settings?.model ?? 'qwen3.5:9b';

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, messages[messages.length - 1]?.content]);

  const handleSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const trimmed = draft.trim();
    if (!trimmed || isStreaming) return;
    setDraft('');
    await onSendMessage(trimmed);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void handleSubmit();
    }
  };

  const startRename = (conv: ConversationSummary) => {
    setConfirmDeleteId(null);
    setRenamingId(conv.id);
    setRenameText(conv.title);
  };

  const commitRename = async (id: string) => {
    const trimmed = renameText.trim();
    if (!trimmed) return;
    await onRenameConversation(id, trimmed);
    setRenamingId(null);
  };

  return (
    <div className="flex h-[calc(100vh-8.5rem)] min-h-[460px] overflow-hidden rounded-xl border border-zinc-800/90 bg-zinc-900/40">
      {/* Left Conversation History Rail */}
      <aside className="flex w-64 shrink-0 flex-col border-r border-zinc-800/80 bg-zinc-950/70">
        <div className="space-y-2 border-b border-zinc-800/80 p-3">
          <Button
            size="sm"
            className="w-full justify-start"
            onClick={() => void onNewConversation()}
            disabled={isStreaming}
          >
            <MessageSquarePlus className="h-4 w-4" />
            New Conversation
          </Button>
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Search history..."
              aria-label="Search conversations"
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-1.5 pl-8 pr-2.5 text-xs text-zinc-200 placeholder:text-zinc-500 focus:border-cyan-500 focus:outline-none"
            />
          </div>
        </div>

        <div className="flex-1 space-y-1 overflow-y-auto p-2" role="list" aria-label="Conversations">
          {conversations.length === 0 ? (
            <div className="px-2 py-6 text-center text-xs text-zinc-500">
              No saved conversations yet. Send a message to start.
            </div>
          ) : (
            conversations.map((conv) => {
              const selected = activeConversation?.id === conv.id;
              const isRenaming = renamingId === conv.id;
              const isConfirmingDelete = confirmDeleteId === conv.id;

              return (
                <div
                  key={conv.id}
                  role="listitem"
                  className={`group rounded-lg border p-2 transition-colors ${
                    selected
                      ? 'border-cyan-500/40 bg-cyan-500/10'
                      : 'border-transparent hover:border-zinc-800 hover:bg-zinc-900/70'
                  }`}
                >
                  {isRenaming ? (
                    <div className="flex items-center gap-1">
                      <input
                        type="text"
                        value={renameText}
                        onChange={(e) => setRenameText(e.target.value)}
                        aria-label="Rename conversation title"
                        className="min-w-0 flex-1 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-100 focus:border-cyan-500 focus:outline-none"
                        autoFocus
                      />
                      <button
                        type="button"
                        aria-label="Save title"
                        onClick={() => void commitRename(conv.id)}
                        className="rounded p-1 text-emerald-400 hover:bg-zinc-800"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        aria-label="Cancel rename"
                        onClick={() => setRenamingId(null)}
                        className="rounded p-1 text-zinc-400 hover:bg-zinc-800"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : isConfirmingDelete ? (
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="text-rose-300">Delete chat?</span>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={async () => {
                            await onDeleteConversation(conv.id);
                            setConfirmDeleteId(null);
                          }}
                          className="rounded bg-rose-500/20 px-2 py-0.5 text-rose-200 hover:bg-rose-500/30"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded bg-zinc-800 px-2 py-0.5 text-zinc-300 hover:bg-zinc-700"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex items-start justify-between gap-1.5">
                      <button
                        type="button"
                        onClick={() => void onSelectConversation(conv.id)}
                        disabled={isStreaming && !selected}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="truncate text-xs font-medium text-zinc-200">
                          {conv.title}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-zinc-500">
                          <span className="truncate font-mono">{conv.model}</span>
                          <span>·</span>
                          <span>{conv.message_count} msgs</span>
                        </div>
                      </button>
                      <div className="flex shrink-0 items-center gap-0.5 opacity-80 group-hover:opacity-100">
                        <button
                          type="button"
                          aria-label={`Rename ${conv.title}`}
                          onClick={() => startRename(conv)}
                          disabled={isStreaming}
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 disabled:opacity-40"
                        >
                          <Edit3 className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete ${conv.title}`}
                          onClick={() => {
                            setRenamingId(null);
                            setConfirmDeleteId(conv.id);
                          }}
                          disabled={isStreaming}
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-rose-300 disabled:opacity-40"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* Main Conversation Pane */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 bg-zinc-950/50 px-4 py-3">
          <div className="min-w-0">
            <h2 className="truncate text-sm font-semibold text-zinc-100">
              {activeConversation?.title ?? 'New conversation'}
            </h2>
            <div className="mt-0.5 flex items-center gap-2 text-xs text-zinc-400">
              <span className="font-mono text-zinc-300">{activeModel}</span>
              <Badge
                tone={
                  ollama === null
                    ? 'neutral'
                    : ollama.reachable && ollama.target_model_installed
                      ? 'success'
                      : 'warning'
                }
              >
                {ollama === null
                  ? 'checking ollama'
                  : ollama.reachable
                    ? ollama.target_model_installed
                      ? 'local ready'
                      : 'model missing'
                    : 'ollama offline'}
              </Badge>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant={thinkingEnabled ? 'default' : 'secondary'}
              onClick={onToggleThinking}
              disabled={isStreaming}
              aria-pressed={thinkingEnabled}
              title="Toggle Qwen deliberate thinking mode"
            >
              <BrainCircuit className="h-3.5 w-3.5" />
              {thinkingEnabled ? 'Thinking: On' : 'Normal Mode'}
            </Button>
          </div>
        </header>

        {chatError && (
          <div
            role="alert"
            className="mx-4 mt-3 flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <span>{chatError}</span>
          </div>
        )}

        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center text-center">
              <div className="max-w-md space-y-2 rounded-xl border border-zinc-800/80 bg-zinc-950/60 p-6">
                <div className="text-sm font-medium text-zinc-200">
                  Local Qwen Conversation ({activeModel})
                </div>
                <p className="text-xs leading-relaxed text-zinc-400">
                  Responses run 100% locally via Ollama and persist in an encrypted SQLCipher
                  database protected by Windows DPAPI. Use Normal Mode for fast replies or toggle
                  Thinking Mode for deeper reasoning.
                </p>
              </div>
            </div>
          ) : (
            messages.map((msg) => {
              const isUser = msg.role === 'user';
              const isCurrentStream = msg.status === 'streaming';
              return (
                <div
                  key={msg.id}
                  className={`flex flex-col ${isUser ? 'items-end' : 'items-start'}`}
                >
                  <div
                    className={`max-w-[85%] rounded-2xl border px-4 py-3 ${
                      isUser
                        ? 'border-cyan-500/30 bg-cyan-500/10 text-zinc-100'
                        : 'border-zinc-800 bg-zinc-950/80 text-zinc-100'
                    }`}
                  >
                    <div className="mb-1.5 flex items-center justify-between gap-3 text-[11px] text-zinc-400">
                      <span className="font-medium capitalize text-zinc-300">
                        {isUser ? 'You' : `NOVA · ${msg.model ?? activeModel}`}
                      </span>
                      <div className="flex items-center gap-2">
                        {!isUser && msg.status !== 'completed' && (
                          <Badge tone={statusBadgeTone(msg.status)}>{msg.status}</Badge>
                        )}
                        <span>{formatTime(msg.created_at)}</span>
                      </div>
                    </div>

                    {isUser ? (
                      <div className="whitespace-pre-wrap text-sm leading-relaxed text-zinc-100">
                        {msg.content}
                      </div>
                    ) : isCurrentStream && !msg.content ? (
                      <div className="flex items-center gap-2 text-xs text-cyan-300">
                        <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-cyan-400" />
                        {reasoningActive ? 'Reasoning with Qwen...' : 'Generating response...'}
                      </div>
                    ) : msg.content ? (
                      <MarkdownContent content={msg.content} />
                    ) : (
                      <div className="text-xs italic text-zinc-500">
                        {msg.error_message ?? 'No content produced.'}
                      </div>
                    )}

                    {msg.error_message && msg.content && (
                      <div className="mt-2 rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-200">
                        {msg.error_message}
                      </div>
                    )}

                    {!isUser &&
                      msg.status === 'completed' &&
                      (msg.completion_tokens != null || msg.total_duration_ms != null) && (
                        <div className="mt-2 border-t border-zinc-800/70 pt-1.5 font-mono text-[10px] text-zinc-500">
                          {msg.prompt_tokens ?? '?'} prompt · {msg.completion_tokens ?? '?'} gen
                          tokens
                          {msg.total_duration_ms != null
                            ? ` · ${(msg.total_duration_ms / 1000).toFixed(2)}s`
                            : ''}
                        </div>
                      )}
                  </div>
                </div>
              );
            })
          )}
          <div ref={threadEndRef} />
        </div>

        <form
          onSubmit={handleSubmit}
          className="border-t border-zinc-800/80 bg-zinc-950/70 p-3"
        >
          <div className="flex items-end gap-2">
            <textarea
              rows={2}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Message NOVA (Enter to send, Shift+Enter for newline)..."
              aria-label="Conversation message input"
              className="max-h-36 min-h-[44px] flex-1 resize-y rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-cyan-500 focus:outline-none"
            />
            {isStreaming ? (
              <Button
                type="button"
                variant="danger"
                onClick={() => void onStopGeneration()}
                aria-label="Stop generation"
              >
                <StopCircle className="h-4 w-4" />
                Stop
              </Button>
            ) : (
              <Button
                type="submit"
                disabled={!draft.trim()}
                aria-label="Send message"
              >
                <Send className="h-4 w-4" />
                Send
              </Button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
