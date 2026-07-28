'use client';

/**
 * You, in the room.
 *
 * The tutor's orb tells you when it is talking; this tells you when the
 * microphone is picking you up. It is deliberately binary — lit or not — and
 * never a meter: a moving level reads as a gauge you have to fill or empty
 * before you are allowed an answer, and people talk to the meter instead of to
 * the tutor.
 */

interface SelfTileProps {
  micOpen: boolean;
  /** The microphone is currently hearing speech */
  speaking: boolean;
}

export function SelfTile({ micOpen, speaking }: SelfTileProps) {
  const state = !micOpen ? 'off' : speaking ? 'speaking' : 'open';

  const ring = {
    off: 'border-line',
    open: 'border-line',
    speaking: 'border-you',
  }[state];

  return (
    <div
      className={`flex w-24 flex-col items-center gap-2 rounded-2xl border bg-surface/85 px-3 py-3 backdrop-blur-sm transition-colors duration-150 ${ring}`}
      data-testid="self-tile"
      data-state={state}
    >
      <div
        className={`flex h-11 w-11 items-center justify-center rounded-full transition-colors duration-150 ${
          state === 'speaking' ? 'bg-you text-stage' : 'bg-raised text-chalk-dim'
        }`}
      >
        {micOpen ? (
          <span className="text-sm font-semibold leading-none tracking-tight">Tú</span>
        ) : (
          <svg
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            strokeLinecap="round"
            aria-hidden
          >
            <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3Z" />
            <path d="M5 11a7 7 0 0 0 14 0" />
            <path d="M12 18v3" />
            <path d="M4 4l16 16" />
          </svg>
        )}
      </div>

      <p
        className={`font-mono text-[10px] uppercase tracking-wider ${
          state === 'speaking' ? 'text-you' : 'text-chalk-dim'
        }`}
        aria-live="polite"
      >
        {state === 'off' ? 'Sin micro' : state === 'speaking' ? 'Hablas tú' : 'Te escucho'}
      </p>
    </div>
  );
}
