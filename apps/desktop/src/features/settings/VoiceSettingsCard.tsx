import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Mic,
  RefreshCw,
  ShieldAlert,
  Volume2,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import type {
  VoiceAudioTestResponse,
  VoiceDevicesResponse,
  VoiceInputPatch,
  VoiceOutputPatch,
  VoiceStatusResponse,
} from '@/types/nova';

interface VoiceSettingsCardProps {
  voiceStatus: VoiceStatusResponse | null;
  voiceDevices: VoiceDevicesResponse | null;
  savingVoice: boolean;
  testingAudio: boolean;
  voiceError: string | null;
  lastAudioTest: VoiceAudioTestResponse | null;
  onConfigureInput: (patch: VoiceInputPatch) => Promise<void>;
  onConfigureOutput: (patch: VoiceOutputPatch) => Promise<void>;
  onRefreshDevices: () => Promise<void>;
  onConfigureWakeWord: (enabled: boolean) => Promise<void>;
  onTestAudio: (action: 'mic_level' | 'speaker_test') => Promise<void>;
}

const STT_MODELS = ['small.en', 'base.en', 'tiny.en', 'small', 'base'];

export function VoiceSettingsCard({
  voiceStatus,
  voiceDevices,
  savingVoice,
  testingAudio,
  voiceError,
  lastAudioTest,
  onConfigureInput,
  onConfigureOutput,
  onRefreshDevices,
  onConfigureWakeWord,
  onTestAudio,
}: VoiceSettingsCardProps) {
  const prefs = voiceStatus?.preferences;
  const [voiceEnabled, setVoiceEnabled] = useState(prefs?.voice_enabled ?? true);
  const [micEnabled, setMicEnabled] = useState(prefs?.microphone_enabled ?? false);
  const [inputDeviceId, setInputDeviceId] = useState(prefs?.input_device_id ?? '');
  const [outputDeviceId, setOutputDeviceId] = useState(prefs?.output_device_id ?? '');
  const [sttModel, setSttModel] = useState(prefs?.stt_model ?? 'small.en');
  const [ttsVoice, setTtsVoice] = useState(prefs?.tts_voice ?? 'af_heart');
  const [ttsSpeed, setTtsSpeed] = useState(String(prefs?.tts_speed ?? 1.0));
  const [autoSpeak, setAutoSpeak] = useState(prefs?.auto_speak_responses ?? true);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!prefs) return;
    setVoiceEnabled(prefs.voice_enabled);
    setMicEnabled(prefs.microphone_enabled);
    setInputDeviceId(prefs.input_device_id ?? '');
    setOutputDeviceId(prefs.output_device_id ?? '');
    setSttModel(prefs.stt_model);
    setTtsVoice(prefs.tts_voice);
    setTtsSpeed(String(prefs.tts_speed));
    setAutoSpeak(prefs.auto_speak_responses);
  }, [prefs]);

  const inputOptions = voiceDevices?.inputs ?? [];
  const outputOptions = voiceDevices?.outputs ?? [];
  const voiceOptions = Array.from(
    new Set([ttsVoice, ...(voiceStatus?.available_tts_voices ?? ['af_heart'])]),
  );
  const wakeWord = voiceStatus?.wake_word;

  const handleSaveVoice = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavedMsg(null);
    const parsedSpeed = Number.parseFloat(ttsSpeed);
    const clampedSpeed = Number.isNaN(parsedSpeed)
      ? 1.0
      : Math.min(2.0, Math.max(0.5, parsedSpeed));

    const chosenIn = inputOptions.find((d) => d.id === inputDeviceId) ?? null;
    const chosenOut = outputOptions.find((d) => d.id === outputDeviceId) ?? null;

    await onConfigureInput({
      voice_enabled: voiceEnabled,
      microphone_enabled: micEnabled,
      input_device_id: inputDeviceId || null,
      input_device_name: chosenIn?.name ?? null,
      stt_model: sttModel,
    });
    await onConfigureOutput({
      output_device_id: outputDeviceId || null,
      output_device_name: chosenOut?.name ?? null,
      tts_voice: ttsVoice,
      tts_speed: clampedSpeed,
      auto_speak_responses: autoSpeak,
    });
    setSavedMsg('Local voice and audio settings saved.');
  };

  return (
    <Card>
      <div className="mb-4">
        <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
          <Volume2 className="h-4 w-4 text-cyan-400" />
          Local Voice &amp; Speech Engine (M4)
        </div>
        <p className="mt-1 text-xs text-zinc-400">
          Offline CPU INT8 Whisper STT + Kokoro ONNX TTS. Raw audio is never stored or uploaded.
        </p>
      </div>
      <form onSubmit={handleSaveVoice} className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Badge tone={voiceStatus?.tts_assets_ready ? 'success' : 'warning'}>
              {voiceStatus?.tts_assets_ready ? 'Kokoro TTS Ready' : 'TTS Fallback Mode'}
            </Badge>
            <Badge tone={micEnabled ? 'success' : 'neutral'}>
              {micEnabled ? 'Mic Opt-In Enabled' : 'Mic Disabled (Default)'}
            </Badge>
          </div>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={testingAudio}
            onClick={() => void onRefreshDevices()}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh Audio Devices
          </Button>
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          <label className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2.5 text-xs">
            <span className="font-medium text-zinc-200">Voice Subsystem Enabled</span>
            <input
              type="checkbox"
              aria-label="Voice Subsystem Enabled"
              checked={voiceEnabled}
              onChange={(e) => setVoiceEnabled(e.target.checked)}
              className="h-4 w-4 accent-cyan-500"
            />
          </label>

          <label className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2.5 text-xs">
            <span className="font-medium text-zinc-200">Microphone Access Opt-In</span>
            <input
              type="checkbox"
              aria-label="Microphone Access Opt-In"
              checked={micEnabled}
              onChange={(e) => setMicEnabled(e.target.checked)}
              className="h-4 w-4 accent-cyan-500"
            />
          </label>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-mic-dev">
              Input Microphone
            </label>
            <select
              id="cfg-mic-dev"
              value={inputDeviceId}
              onChange={(e) => setInputDeviceId(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-cyan-500 focus:outline-none"
            >
              <option value="">
                System Default ({voiceDevices?.default_input?.name ?? 'auto'})
              </option>
              {inputOptions.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.host_api})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-spk-dev">
              Output Speaker
            </label>
            <select
              id="cfg-spk-dev"
              value={outputDeviceId}
              onChange={(e) => setOutputDeviceId(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-cyan-500 focus:outline-none"
            >
              <option value="">
                System Default ({voiceDevices?.default_output?.name ?? 'auto'})
              </option>
              {outputOptions.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.host_api})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-stt-model">
              Local STT Model (CPU INT8)
            </label>
            <select
              id="cfg-stt-model"
              value={sttModel}
              onChange={(e) => setSttModel(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-cyan-500 focus:outline-none"
            >
              {STT_MODELS.map((m) => (
                <option key={m} value={m}>
                  faster-whisper {m}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                className="mb-1 block text-xs font-medium text-zinc-300"
                htmlFor="cfg-tts-voice"
              >
                TTS Voice
              </label>
              <select
                id="cfg-tts-voice"
                value={ttsVoice}
                onChange={(e) => setTtsVoice(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-cyan-500 focus:outline-none"
              >
                {voiceOptions.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label
                className="mb-1 block text-xs font-medium text-zinc-300"
                htmlFor="cfg-tts-speed"
              >
                Speed (0.5–2.0x)
              </label>
              <input
                id="cfg-tts-speed"
                type="number"
                min={0.5}
                max={2.0}
                step={0.05}
                value={ttsSpeed}
                onChange={(e) => setTtsSpeed(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
          </div>
        </div>

        <label className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2.5 text-xs">
          <div>
            <div className="font-medium text-zinc-200">Auto-speak Voice Replies</div>
            <div className="text-[11px] text-zinc-400">
              Speaks spoken responses after voice-initiated turns using local Kokoro ONNX.
            </div>
          </div>
          <input
            type="checkbox"
            aria-label="Auto-speak Voice Replies"
            checked={autoSpeak}
            onChange={(e) => setAutoSpeak(e.target.checked)}
            className="h-4 w-4 accent-cyan-500"
          />
        </label>

        {/* Honest Wake-Word Gate Notice */}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950/50 p-3 text-xs">
          <div className="space-y-0.5">
            <div className="flex items-center gap-2 font-medium text-zinc-200">
              <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
              Wake-Word (&quot;{wakeWord?.phrase ?? 'Hey NOVA'}&quot;)
              <Badge tone={wakeWord?.available ? 'success' : 'warning'}>
                {wakeWord?.available ? 'Ready' : 'Unavailable'}
              </Badge>
            </div>
            <p className="text-[11px] text-zinc-400">
              {wakeWord?.reason ??
                'Push-to-talk and global shortcut are active; verified custom Hey NOVA model required.'}
            </p>
          </div>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={!micEnabled || savingVoice}
            onClick={() => void onConfigureWakeWord(!(wakeWord?.enabled ?? false))}
          >
            {wakeWord?.enabled ? 'Disable Wake-Word' : 'Enable Wake-Word'}
          </Button>
        </div>

        {voiceError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200"
          >
            {voiceError}
          </div>
        )}

        {lastAudioTest && (
          <div className="flex items-center gap-2 rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-2.5 text-xs text-cyan-100">
            <CheckCircle2 className="h-4 w-4 text-cyan-400" />
            {lastAudioTest.action === 'mic_level'
              ? `Mic test (${lastAudioTest.device_name ?? 'default'}): RMS=${lastAudioTest.rms_level ?? 0}, duration=${Math.round(lastAudioTest.duration_ms ?? 0)}ms`
              : `Speaker test (${lastAudioTest.engine ?? 'local'}): played ${Math.round(lastAudioTest.playback_ms ?? 0)}ms cleanly`}
          </div>
        )}

        {savedMsg && !voiceError && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs text-emerald-200">
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
            {savedMsg}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={!micEnabled || testingAudio}
              onClick={() => void onTestAudio('mic_level')}
            >
              <Mic className="h-3.5 w-3.5" />
              Test Mic Level
            </Button>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={!voiceEnabled || testingAudio}
              onClick={() => void onTestAudio('speaker_test')}
            >
              <Volume2 className="h-3.5 w-3.5" />
              Test Speaker
            </Button>
          </div>
          <Button type="submit" disabled={savingVoice}>
            {savingVoice ? 'Saving...' : 'Save Voice Settings'}
          </Button>
        </div>
      </form>
    </Card>
  );
}
