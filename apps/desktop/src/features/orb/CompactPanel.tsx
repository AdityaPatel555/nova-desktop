import { useState } from 'react';
import {
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  Send,
  Square,
  StopCircle,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { MarkdownContent } from '@/features/chat/MarkdownContent';
import { NovaOrb } from './NovaOrb';
import type {
  MessageRecord,
  OrbState,
  ServiceSnapshot,
  VoiceRoute,
  VoiceStatusResponse,
} from '@/types/nova';

interface CompactPanelProps {
  orbState: OrbState;
  snapshot: ServiceSnapshot | null;
  activeModel: string;
  latestAssistantMessage: MessageRecord | null;
  chatError: string | null;
  isStreaming: boolean;
  reasoningActive: boolean;
  voiceStatus?: VoiceStatusResponse | null;
  voiceRoute?: VoiceRoute;
  liveTranscript?: string | null;
  transcriptFinal?: boolean;
  voiceError?: string | null;
  emergencyStopActive?: boolean;
  onVoiceRouteChange?: (route: VoiceRoute) => void;
  onEnableMicrophone?: () => Promise<void>;
  onStartRecording?: () => Promise<void>;
  onStopRecording?: () => Promise<void>;
  onCancelRecording?: () => Promise<void>;
  onCancelTranscription?: () => Promise<void>;
  onStopSpeaking?: () => Promise<void>;
  onSpeakText?: (text: string) => Promise<void>;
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
  voiceStatus = null,
  voiceRoute = 'agent',
  liveTranscript = null,
  transcriptFinal = false,
  voiceError = null,
  emergencyStopActive = false,
  onVoiceRouteChange,
  onEnableMicrophone,
  onStartRecording,
  onStopRecording,
  onCancelRecording,
  onCancelTranscription,
  onStopSpeaking,
  onSpeakText,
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
  const voiceState = voiceStatus?.state ?? 'idle';
  const micEnabled = voiceStatus?.preferences.microphone_enabled ?? false;
  const voiceEnabled = voiceStatus?.preferences.voice_enabled ?? true;
  const micStatus = voiceStatus?.microphone_status ?? 'off';
  const isRecording = voiceState === 'recording';
  const isTranscribing = voiceState === 'transcribing';
  const isSpeaking = voiceState === 'speaking';

  return (
    <div className="mx-auto flex w-full max-w-xl flex-col gap-4 rounded-2xl border border-zinc-800 bg-zinc-950/95 p-5 shadow-2xl">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <NovaOrb state={orbState} size="md" onClick={onExpandDashboard} />
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-semibold tracking-wide text-zinc-100">NOVA</h2>
              <Badge tone={serviceReady ? 'success' : 'danger'}>
                {snapshot?.state ?? 'connecting'}
              </Badge>
              <Badge
                tone={
                  isRecording
                    ? 'danger'
                    : isSpeaking || isTranscribing
                      ? 'info'
                      : micEnabled
                        ? 'success'
                        : 'neutral'
                }
              >
                {micEnabled ? `Mic: ${micStatus}` : 'Mic Off'}
              </Badge>
              <span className="font-mono text-[11px] text-zinc-400">{activeModel}</span>
            </div>
            <p className="text-xs text-zinc-400">
              Orb: <span className="capitalize text-zinc-200">{orbState}</span>
              {voiceStatus?.wake_word.running ? ' · Wake active' : ''}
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

      {/* M4 Voice Capture, Playback Interrupt & Routing Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800/90 bg-zinc-900/60 px-3 py-2.5">
        <div className="flex items-center gap-2">
          {!micEnabled ? (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={!voiceEnabled || emergencyStopActive}
              onClick={() => onEnableMicrophone && void onEnableMicrophone()}
            >
              <MicOff className="h-3.5 w-3.5 text-zinc-400" />
              Enable Mic
            </Button>
          ) : isRecording ? (
            <>
              <Button
                type="button"
                size="sm"
                variant="danger"
                onClick={() => onStopRecording && void onStopRecording()}
              >
                <Square className="h-3.5 w-3.5" />
                Stop &amp; Send
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => onCancelRecording && void onCancelRecording()}
              >
                <X className="h-3.5 w-3.5" />
                Cancel
              </Button>
            </>
          ) : isTranscribing ? (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              onClick={() => onCancelTranscription && void onCancelTranscription()}
            >
              <X className="h-3.5 w-3.5" />
              Cancel Transcription
            </Button>
          ) : (
            <Button
              type="button"
              size="sm"
              disabled={!voiceEnabled || emergencyStopActive || isStreaming}
              onClick={() => onStartRecording && void onStartRecording()}
            >
              <Mic className="h-3.5 w-3.5" />
              Push to Talk
            </Button>
          )}

          {isSpeaking && (
            <Button
              type="button"
              size="sm"
              variant="danger"
              onClick={() => onStopSpeaking && void onStopSpeaking()}
            >
              <VolumeX className="h-3.5 w-3.5" />
              Stop Speaking
            </Button>
          )}
        </div>

        <div className="flex items-center gap-1.5 text-xs text-zinc-400">
          <span>Route:</span>
          <select
            aria-label="Voice target route"
            value={voiceRoute}
            onChange={(e) => onVoiceRouteChange?.(e.target.value as VoiceRoute)}
            className="rounded-md border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-zinc-200 focus:border-cyan-500 focus:outline-none"
          >
            <option value="agent">Agent Task</option>
            <option value="chat">Direct Chat</option>
          </select>
        </div>
      </div>

      {liveTranscript && (
        <div className="rounded-lg border border-cyan-500/30 bg-cyan-500/5 px-3 py-2 text-xs text-zinc-200">
          <span className="font-medium text-cyan-300">
            {transcriptFinal ? 'Voice Transcript: ' : 'Transcribing: '}
          </span>
          <span>{liveTranscript}</span>
        </div>
      )}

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

      {(voiceError || chatError) && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200"
        >
          {voiceError ?? chatError}
        </div>
      )}

      {latestAssistantMessage && (
        <div className="max-h-60 overflow-y-auto rounded-lg border border-zinc-800 bg-zinc-900/70 p-3">
          {latestAssistantMessage.status === 'streaming' && !latestAssistantMessage.content ? (
            <div className="text-xs text-cyan-300">
              {reasoningActive ? 'Reasoning with Qwen...' : 'Generating response...'}
            </div>
          ) : latestAssistantMessage.content ? (
            <div className="space-y-2">
              <MarkdownContent content={latestAssistantMessage.content} />
              {voiceEnabled && !isSpeaking && onSpeakText && (
                <div className="flex justify-end">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => void onSpeakText(latestAssistantMessage.content)}
                  >
                    <Volume2 className="h-3.5 w-3.5" />
                    Speak Reply
                  </Button>
                </div>
              )}
            </div>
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
