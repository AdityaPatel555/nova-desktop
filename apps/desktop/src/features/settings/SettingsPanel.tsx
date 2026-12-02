import { useEffect, useState } from 'react';
import { BrainCircuit, CheckCircle2, Cpu, RefreshCw, Save } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { VoiceSettingsCard } from './VoiceSettingsCard';
import type {
  ModelInspectResponse,
  ModelSettings,
  OllamaStatus,
  SettingsPatch,
  VoiceAudioTestResponse,
  VoiceDevicesResponse,
  VoiceInputPatch,
  VoiceOutputPatch,
  VoiceStatusResponse,
} from '@/types/nova';

interface SettingsPanelProps {
  settings: ModelSettings | null;
  ollama: OllamaStatus | null;
  inspection: ModelInspectResponse | null;
  saving: boolean;
  inspecting: boolean;
  error: string | null;
  onSave: (patch: SettingsPatch) => Promise<void>;
  onTestConnectivity: (model?: string) => Promise<void>;
  voiceStatus?: VoiceStatusResponse | null;
  voiceDevices?: VoiceDevicesResponse | null;
  savingVoice?: boolean;
  testingAudio?: boolean;
  voiceError?: string | null;
  lastAudioTest?: VoiceAudioTestResponse | null;
  onConfigureVoiceInput?: (patch: VoiceInputPatch) => Promise<void>;
  onConfigureVoiceOutput?: (patch: VoiceOutputPatch) => Promise<void>;
  onRefreshVoiceDevices?: () => Promise<void>;
  onConfigureWakeWord?: (enabled: boolean) => Promise<void>;
  onTestAudio?: (action: 'mic_level' | 'speaker_test') => Promise<void>;
}

export function SettingsPanel({
  settings,
  ollama,
  inspection,
  saving,
  inspecting,
  error,
  onSave,
  onTestConnectivity,
  voiceStatus = null,
  voiceDevices = null,
  savingVoice = false,
  testingAudio = false,
  voiceError = null,
  lastAudioTest = null,
  onConfigureVoiceInput,
  onConfigureVoiceOutput,
  onRefreshVoiceDevices,
  onConfigureWakeWord,
  onTestAudio,
}: SettingsPanelProps) {
  const [model, setModel] = useState(settings?.model ?? 'qwen3.5:9b');
  const [host, setHost] = useState(settings?.host ?? 'http://localhost:11434');
  const [contextLength, setContextLength] = useState(String(settings?.context_length ?? 4096));
  const [keepAlive, setKeepAlive] = useState(settings?.keep_alive ?? '2m');
  const [temperature, setTemperature] = useState(String(settings?.temperature ?? 0.7));
  const [thinkingEnabled, setThinkingEnabled] = useState(settings?.thinking_enabled ?? false);
  const [systemPrompt, setSystemPrompt] = useState(settings?.system_prompt ?? '');
  const [localMsg, setLocalMsg] = useState<string | null>(null);
  const [validationErr, setValidationErr] = useState<string | null>(null);

  useEffect(() => {
    if (!settings) return;
    setModel(settings.model);
    setHost(settings.host);
    setContextLength(String(settings.context_length));
    setKeepAlive(settings.keep_alive);
    setTemperature(String(settings.temperature));
    setThinkingEnabled(settings.thinking_enabled);
    setSystemPrompt(settings.system_prompt);
  }, [settings]);

  const installedModels = ollama?.installed_models ?? [];
  const selectableModels = Array.from(
    new Set([model, ...installedModels].filter((m) => m.trim().length > 0)),
  );

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setLocalMsg(null);
    setValidationErr(null);

    const parsedCtx = Number.parseInt(contextLength, 10);
    if (Number.isNaN(parsedCtx) || parsedCtx < 512 || parsedCtx > 32768) {
      setValidationErr('Context length must be between 512 and 32768 tokens.');
      return;
    }
    const parsedTemp = Number.parseFloat(temperature);
    if (Number.isNaN(parsedTemp) || parsedTemp < 0 || parsedTemp > 2) {
      setValidationErr('Temperature must be between 0.0 and 2.0.');
      return;
    }
    if (!host.trim().startsWith('http://') && !host.trim().startsWith('https://')) {
      setValidationErr('Ollama host must start with http:// or https://.');
      return;
    }

    await onSave({
      model: model.trim(),
      host: host.trim(),
      context_length: parsedCtx,
      keep_alive: keepAlive.trim() || '2m',
      temperature: parsedTemp,
      thinking_enabled: thinkingEnabled,
      system_prompt: systemPrompt,
    });
    setLocalMsg('Settings saved to encrypted storage.');
  };

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Cpu className="h-4 w-4 text-cyan-400" />
              Local Model Provider (Ollama)
            </div>
            <p className="mt-1 text-xs text-zinc-400">
              Cloud providers are disabled in M2 (₹0 local-first mode).
            </p>
          </div>
          <div className="flex items-center gap-2">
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
                ? 'unknown'
                : ollama.reachable
                  ? ollama.target_model_installed
                    ? `${ollama.target_model} installed`
                    : `${ollama.target_model} missing`
                  : 'ollama unreachable'}
            </Badge>
            <Button
              size="sm"
              variant="secondary"
              disabled={inspecting}
              onClick={() => void onTestConnectivity(model)}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${inspecting ? 'animate-spin' : ''}`} />
              Test Connectivity
            </Button>
          </div>
        </div>

        {ollama?.error && (
          <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-xs text-amber-200">
            {ollama.error}
          </div>
        )}

        {inspection?.model_info && (
          <div className="mt-3 grid grid-cols-2 gap-2 rounded-lg border border-zinc-800 bg-zinc-950/60 p-3 text-xs sm:grid-cols-4">
            <div>
              <span className="text-zinc-500">Parameters</span>
              <div className="font-mono text-zinc-200">
                {inspection.model_info.parameter_size ?? '—'}
              </div>
            </div>
            <div>
              <span className="text-zinc-500">Quantization</span>
              <div className="font-mono text-zinc-200">
                {inspection.model_info.quantization_level ?? '—'}
              </div>
            </div>
            <div>
              <span className="text-zinc-500">Capabilities</span>
              <div className="font-mono text-zinc-200">
                {inspection.model_info.capabilities.join(', ') || '—'}
              </div>
            </div>
            <div>
              <span className="text-zinc-500">Max Declared Ctx</span>
              <div className="font-mono text-zinc-200">
                {inspection.model_info.declared_context_length ?? '—'}
              </div>
            </div>
          </div>
        )}
      </Card>

      <Card>
        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-model">
                Active Model
              </label>
              <select
                id="cfg-model"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:border-cyan-500 focus:outline-none"
              >
                {selectableModels.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-host">
                Ollama Host URL
              </label>
              <input
                id="cfg-host"
                type="text"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-ctx">
                Context Length (4096 recommended baseline)
              </label>
              <input
                id="cfg-ctx"
                type="number"
                min={512}
                max={32768}
                step={512}
                value={contextLength}
                onChange={(e) => setContextLength(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-temp">
                  Temperature (0.0–2.0)
                </label>
                <input
                  id="cfg-temp"
                  type="number"
                  min={0}
                  max={2}
                  step={0.1}
                  value={temperature}
                  onChange={(e) => setTemperature(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:border-cyan-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-keep">
                  Retention (keep_alive)
                </label>
                <input
                  id="cfg-keep"
                  type="text"
                  value={keepAlive}
                  onChange={(e) => setKeepAlive(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 focus:border-cyan-500 focus:outline-none"
                />
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2.5">
            <div className="flex items-center gap-2.5">
              <BrainCircuit className="h-4 w-4 text-cyan-400" />
              <div>
                <div className="text-xs font-medium text-zinc-200">Default Thinking Mode</div>
                <div className="text-[11px] text-zinc-400">
                  Disabled by default for low-latency chat; internal reasoning traces stay hidden.
                </div>
              </div>
            </div>
            <input
              type="checkbox"
              aria-label="Default Thinking Mode"
              checked={thinkingEnabled}
              onChange={(e) => setThinkingEnabled(e.target.checked)}
              className="h-4 w-4 accent-cyan-500"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-zinc-300" htmlFor="cfg-prompt">
              System Prompt
            </label>
            <textarea
              id="cfg-prompt"
              rows={3}
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-cyan-500 focus:outline-none"
            />
          </div>

          {(validationErr || error) && (
            <div
              role="alert"
              className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200"
            >
              {validationErr ?? error}
            </div>
          )}

          {localMsg && !validationErr && !error && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs text-emerald-200">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              {localMsg}
            </div>
          )}

          <div className="flex justify-end">
            <Button type="submit" disabled={saving}>
              <Save className="h-3.5 w-3.5" />
              {saving ? 'Saving...' : 'Save Settings'}
            </Button>
          </div>
        </form>
      </Card>

      {onConfigureVoiceInput &&
        onConfigureVoiceOutput &&
        onRefreshVoiceDevices &&
        onConfigureWakeWord &&
        onTestAudio && (
          <VoiceSettingsCard
            voiceStatus={voiceStatus}
            voiceDevices={voiceDevices}
            savingVoice={savingVoice}
            testingAudio={testingAudio}
            voiceError={voiceError}
            lastAudioTest={lastAudioTest}
            onConfigureInput={onConfigureVoiceInput}
            onConfigureOutput={onConfigureVoiceOutput}
            onRefreshDevices={onRefreshVoiceDevices}
            onConfigureWakeWord={onConfigureWakeWord}
            onTestAudio={onTestAudio}
          />
        )}
    </div>
  );
}
