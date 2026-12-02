import { motion } from 'motion/react';
import { cn } from '@/lib/utils';
import type { OrbState } from '@/types/nova';

export interface NovaOrbProps {
  state: OrbState;
  size?: 'sm' | 'md' | 'lg';
  onClick?: () => void;
  simulated?: boolean;
}

const ORB_META: Record<
  OrbState,
  { label: string; ring: string; core: string; glow: string }
> = {
  idle: {
    label: 'Idle',
    ring: 'border-cyan-400/40',
    core: 'from-cyan-400/80 via-sky-500/70 to-zinc-900',
    glow: 'shadow-[0_0_24px_rgba(34,211,238,0.22)]',
  },
  listening: {
    label: 'Listening',
    ring: 'border-sky-400/80',
    core: 'from-sky-300 via-cyan-400 to-blue-600',
    glow: 'shadow-[0_0_32px_rgba(56,189,248,0.45)]',
  },
  recording: {
    label: 'Recording',
    ring: 'border-rose-400/90',
    core: 'from-rose-400 via-amber-400 to-orange-600',
    glow: 'shadow-[0_0_36px_rgba(251,113,133,0.52)]',
  },
  transcribing: {
    label: 'Transcribing',
    ring: 'border-violet-400/85',
    core: 'from-violet-300 via-sky-400 to-indigo-700',
    glow: 'shadow-[0_0_32px_rgba(167,139,250,0.46)]',
  },
  thinking: {
    label: 'Thinking',
    ring: 'border-indigo-400/80',
    core: 'from-indigo-400 via-violet-500 to-slate-900',
    glow: 'shadow-[0_0_32px_rgba(129,140,248,0.42)]',
  },
  working: {
    label: 'Working',
    ring: 'border-emerald-400/80',
    core: 'from-emerald-300 via-teal-500 to-zinc-900',
    glow: 'shadow-[0_0_32px_rgba(52,211,153,0.42)]',
  },
  speaking: {
    label: 'Speaking',
    ring: 'border-teal-300/85',
    core: 'from-teal-200 via-cyan-400 to-emerald-600',
    glow: 'shadow-[0_0_32px_rgba(45,212,191,0.45)]',
  },
  interrupted: {
    label: 'Interrupted',
    ring: 'border-amber-400/85',
    core: 'from-amber-300 via-orange-500 to-zinc-900',
    glow: 'shadow-[0_0_28px_rgba(251,191,36,0.38)]',
  },
  error: {
    label: 'Error',
    ring: 'border-rose-500/90',
    core: 'from-rose-400 via-red-600 to-zinc-950',
    glow: 'shadow-[0_0_32px_rgba(244,63,94,0.48)]',
  },
};

export function NovaOrb({ state, size = 'md', onClick, simulated = false }: NovaOrbProps) {
  const meta = ORB_META[state];
  const dims =
    size === 'sm' ? 'h-10 w-10' : size === 'lg' ? 'h-20 w-20' : 'h-14 w-14';

  const animateProps =
    state === 'idle'
      ? { scale: [1, 1.04, 1], opacity: [0.9, 1, 0.9] }
      : state === 'listening'
        ? { scale: [1, 1.12, 1], opacity: [0.85, 1, 0.85] }
        : state === 'recording'
          ? { scale: [1, 1.18, 0.96, 1.16, 1], opacity: [0.9, 1, 0.9] }
          : state === 'transcribing'
            ? { rotate: [0, 180, 360], scale: [1, 1.08, 1] }
            : state === 'thinking'
              ? { rotate: [0, 360], scale: [0.98, 1.05, 0.98] }
              : state === 'working'
                ? { scale: [1, 1.08, 1] }
                : state === 'speaking'
                  ? { scale: [1, 1.12, 0.96, 1.08, 1] }
                  : state === 'interrupted'
                    ? { scale: [1, 1.02, 1], opacity: [0.75, 0.95, 0.75] }
                    : { scale: [1, 1.05, 1] };

  const duration =
    state === 'idle'
      ? 3.6
      : state === 'thinking'
        ? 4.0
        : state === 'recording'
          ? 0.9
          : state === 'speaking' || state === 'transcribing'
            ? 1.1
            : 1.4;

  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`NOVA orb state: ${meta.label}${simulated ? ' (simulated)' : ''}`}
      data-orb-state={state}
      className={cn(
        'group relative inline-flex items-center justify-center rounded-full border bg-zinc-950/90 transition-shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400',
        dims,
        meta.ring,
        meta.glow,
      )}
    >
      <motion.span
        aria-hidden="true"
        animate={animateProps}
        transition={{ repeat: Infinity, duration, ease: 'easeInOut' }}
        className={cn(
          'block h-[72%] w-[72%] rounded-full bg-gradient-to-br',
          meta.core,
        )}
      />
      <span className="sr-only">{meta.label}</span>
    </button>
  );
}

export const ALL_ORB_STATES: OrbState[] = [
  'idle',
  'listening',
  'recording',
  'transcribing',
  'thinking',
  'working',
  'speaking',
  'interrupted',
  'error',
];
