'use client';

import type { Activity } from './types';

/**
 * The tutor, as a presence in the room.
 *
 * It shows what the tutor is doing — resting, thinking, speaking — and nothing
 * about what your microphone is picking up. There is deliberately no level
 * meter: a ring that moves with your voice reads as a gauge that has to empty
 * before you get an answer, so people stop talking and watch it instead.
 * When you talk over the tutor, the core snaps shut.
 */

const STATUS: Record<Activity, string> = {
  idle: 'Micrófono apagado',
  listening: 'Escuchando',
  thinking: 'Pensando',
  speaking: 'Hablando',
};

interface OrbProps {
  activity: Activity;
  /**
   * Changes every time the user cuts the tutor off. Used as a React key so the
   * snap animation replays on each interruption rather than only the first.
   */
  cutToken: number;
  /** True for the moment right after an interruption, while the core snaps */
  cutting?: boolean;
  /** Small corner version, shown while a screen has the stage */
  compact?: boolean;
}

export function Orb({ activity, cutToken, cutting = false, compact = false }: OrbProps) {
  const speaking = activity === 'speaking';
  const size = compact ? 132 : 260;

  return (
    <div className="flex flex-col items-center gap-5">
      <div className="relative" style={{ width: size, height: size }}>
        <svg
          viewBox="0 0 260 260"
          width={size}
          height={size}
          role="img"
          aria-label={STATUS[activity]}
        >
          <defs>
            <radialGradient id="orb-core-gradient" cx="38%" cy="32%">
              <stop offset="0%" stopColor="#fff0c4" />
              <stop offset="55%" stopColor="var(--tutor)" />
              <stop offset="100%" stopColor="#b8862a" />
            </radialGradient>
            <radialGradient id="orb-sleep-gradient" cx="38%" cy="32%">
              <stop offset="0%" stopColor="#3a4353" />
              <stop offset="100%" stopColor="#212936" />
            </radialGradient>
          </defs>

          {/* The tutor's voice pushing outward */}
          {speaking && (
            <>
              <circle
                className="orb-halo"
                cx="130"
                cy="130"
                r="78"
                fill="none"
                stroke="var(--tutor)"
                strokeWidth="1.5"
                opacity="0.5"
              />
              <circle
                className="orb-halo"
                cx="130"
                cy="130"
                r="78"
                fill="none"
                stroke="var(--tutor)"
                strokeWidth="1.5"
                opacity="0.5"
                style={{ animationDelay: '1.2s' }}
              />
            </>
          )}

          {/* A quiet edge that says the microphone is open, and nothing more */}
          <circle
            cx="130"
            cy="130"
            r="104"
            fill="none"
            stroke={activity === 'idle' ? 'var(--line)' : 'var(--you)'}
            strokeWidth={activity === 'idle' ? 2 : 1.5}
            opacity={activity === 'idle' ? 1 : 0.35}
          />

          <g
            key={cutToken}
            className="orb-core"
            data-state={speaking ? 'speaking' : cutting ? 'cut' : 'rest'}
            style={{ transformOrigin: '130px 130px' }}
          >
            <circle
              cx="130"
              cy="130"
              r="72"
              fill={
                activity === 'idle' ? 'url(#orb-sleep-gradient)' : 'url(#orb-core-gradient)'
              }
            />
          </g>

          {activity === 'thinking' && (
            <g>
              {[-18, 0, 18].map((offset, index) => (
                <circle
                  key={offset}
                  className="thinking-dot"
                  cx={130 + offset}
                  cy="130"
                  r="4.5"
                  fill="#4a3a10"
                  style={{ animationDelay: `${index * 0.18}s` }}
                />
              ))}
            </g>
          )}
        </svg>
      </div>

      {!compact && (
        <p
          className="voice text-xl text-chalk"
          data-testid="activity-status"
          aria-live="polite"
        >
          {STATUS[activity]}
        </p>
      )}
    </div>
  );
}
