'use client';

import type { ReactNode } from 'react';

/**
 * The controls you reach for during a session, in the order you reach for
 * them: your microphone, the tutor's voice, your screen, the transcript.
 *
 * Each one is a switch that reads its own state, so nothing here needs a
 * tooltip to tell you whether it is currently on. The labels stay short
 * enough for the column they sit in; the full action lives in the aria-label.
 */

interface ControlBarProps {
  micOpen: boolean;
  onToggleMic: () => void;
  outputMuted: boolean;
  onToggleOutput: () => void;
  sharing: boolean;
  onToggleShare: () => void;
  sharingAvailable: boolean;
  panelOpen: boolean;
  onTogglePanel: () => void;
  unreadCount: number;
  onReset: () => void;
  disabled?: boolean;
}

export function ControlBar({
  micOpen,
  onToggleMic,
  outputMuted,
  onToggleOutput,
  sharing,
  onToggleShare,
  sharingAvailable,
  panelOpen,
  onTogglePanel,
  unreadCount,
  onReset,
  disabled = false,
}: ControlBarProps) {
  return (
    <div className="flex items-end justify-center gap-2 sm:gap-3">
      <ControlButton
        label={micOpen ? 'Abierto' : 'Cerrado'}
        tone={micOpen ? 'you' : 'alert'}
        active={micOpen}
        onClick={onToggleMic}
        disabled={disabled}
        ariaLabel={micOpen ? 'Apagar el micrófono' : 'Encender el micrófono'}
      >
        {micOpen ? <MicIcon /> : <MicOffIcon />}
      </ControlButton>

      <ControlButton
        label={outputMuted ? 'Silencio' : 'Sonido'}
        tone={outputMuted ? 'alert' : 'neutral'}
        active={outputMuted}
        onClick={onToggleOutput}
        disabled={disabled}
        ariaLabel={outputMuted ? 'Activar el sonido de Tino' : 'Silenciar a Tino'}
      >
        {outputMuted ? <SpeakerOffIcon /> : <SpeakerIcon />}
      </ControlButton>

      <ControlButton
        label={sharing ? 'Detener' : 'Compartir'}
        tone={sharing ? 'tutor' : 'neutral'}
        active={sharing}
        onClick={onToggleShare}
        disabled={disabled || !sharingAvailable}
        ariaLabel={
          sharing ? 'Dejar de compartir tu pantalla' : 'Compartir tu pantalla'
        }
      >
        {sharing ? <StopPresentIcon /> : <PresentIcon />}
      </ControlButton>

      <ControlButton
        label="Chat"
        tone="neutral"
        active={panelOpen}
        onClick={onTogglePanel}
        badge={panelOpen ? 0 : unreadCount}
        ariaLabel={panelOpen ? 'Ocultar la conversación' : 'Mostrar la conversación'}
      >
        <ChatIcon />
      </ControlButton>

      <ControlButton
        label="Reiniciar"
        tone="neutral"
        onClick={onReset}
        disabled={disabled}
        ariaLabel="Empezar la conversación de nuevo"
      >
        <ResetIcon />
      </ControlButton>
    </div>
  );
}

interface ControlButtonProps {
  children: ReactNode;
  label: string;
  ariaLabel: string;
  onClick: () => void;
  tone: 'neutral' | 'you' | 'tutor' | 'alert';
  active?: boolean;
  badge?: number;
  disabled?: boolean;
}

const TONE_ACTIVE: Record<ControlButtonProps['tone'], string> = {
  neutral: 'bg-raised text-chalk border-line',
  you: 'bg-you text-stage border-you',
  tutor: 'bg-tutor text-stage border-tutor',
  alert: 'bg-alert text-stage border-alert',
};

function ControlButton({
  children,
  label,
  ariaLabel,
  onClick,
  tone,
  active = false,
  badge = 0,
  disabled = false,
}: ControlButtonProps) {
  return (
    <div className="flex w-16 flex-col items-center gap-1.5 sm:w-20">
      <button
        type="button"
        onClick={onClick}
        disabled={disabled}
        aria-label={ariaLabel}
        aria-pressed={active}
        className={`relative flex h-13 w-13 items-center justify-center rounded-full border transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-3 focus-visible:outline-chalk disabled:opacity-35 sm:h-14 sm:w-14 ${
          active
            ? TONE_ACTIVE[tone]
            : 'border-line bg-surface text-chalk hover:bg-raised disabled:hover:bg-surface'
        }`}
      >
        {children}
        {badge > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-tutor px-1 font-mono text-[10px] font-medium text-stage">
            {badge > 9 ? '9+' : badge}
          </span>
        )}
      </button>
      <span className="font-mono text-[10px] uppercase tracking-wider text-chalk-dim">
        {label}
      </span>
    </div>
  );
}

/* Icons ------------------------------------------------------------------ */

const iconProps = {
  width: 22,
  height: 22,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.75,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};

function MicIcon() {
  return (
    <svg {...iconProps}>
      <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3Z" />
      <path d="M5 11a7 7 0 0 0 14 0" />
      <path d="M12 18v3" />
    </svg>
  );
}

function MicOffIcon() {
  return (
    <svg {...iconProps}>
      <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3Z" />
      <path d="M5 11a7 7 0 0 0 14 0" />
      <path d="M12 18v3" />
      <path d="M4 4l16 16" />
    </svg>
  );
}

function SpeakerIcon() {
  return (
    <svg {...iconProps}>
      <path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z" />
      <path d="M16 9.5a3.5 3.5 0 0 1 0 5" />
      <path d="M18.5 7a7 7 0 0 1 0 10" />
    </svg>
  );
}

function SpeakerOffIcon() {
  return (
    <svg {...iconProps}>
      <path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z" />
      <path d="M16 9.5l5 5" />
      <path d="M21 9.5l-5 5" />
    </svg>
  );
}

function PresentIcon() {
  return (
    <svg {...iconProps}>
      <path d="M3 5h18v11H3z" />
      <path d="M9 20h6" />
      <path d="M12 13V8" />
      <path d="M9.5 10.5 12 8l2.5 2.5" />
    </svg>
  );
}

function StopPresentIcon() {
  return (
    <svg {...iconProps}>
      <path d="M3 5h18v11H3z" />
      <path d="M9 20h6" />
      <path d="M9.5 8.5h5v5h-5z" />
    </svg>
  );
}

function ChatIcon() {
  return (
    <svg {...iconProps}>
      <path d="M4 5h16v10H8.5L4 19z" />
      <path d="M8 9h8" />
      <path d="M8 12h5" />
    </svg>
  );
}

function ResetIcon() {
  return (
    <svg {...iconProps}>
      <path d="M20 12a8 8 0 1 1-2.4-5.7" />
      <path d="M20 3.5V9h-5.5" />
    </svg>
  );
}
