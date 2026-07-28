'use client';

import { useEffect, useRef, useState } from 'react';
import {
  DOMAIN_LABELS,
  LANGUAGE_LABELS,
  PROFICIENCY_LEVELS,
  type ProficiencyLevel,
  type TargetLanguage,
  type TeachingDomain,
  type Turn,
} from './types';

/**
 * The panel beside the stage: everything said so far, and the settings that
 * change how the tutor answers.
 *
 * Typing here is a first-class way to ask — the answer still comes back as
 * speech, so you can switch to the keyboard in a quiet room without leaving
 * the conversation.
 */

interface SidePanelProps {
  open: boolean;
  onClose: () => void;
  turns: Turn[];
  onSend: (text: string) => void;
  canSend: boolean;
  domain: TeachingDomain;
  onDomainChange: (domain: TeachingDomain) => void;
  language: TargetLanguage;
  onLanguageChange: (language: TargetLanguage) => void;
  proficiency: ProficiencyLevel;
  onProficiencyChange: (level: ProficiencyLevel) => void;
}

type Tab = 'transcript' | 'session';

export function SidePanel({
  open,
  onClose,
  turns,
  onSend,
  canSend,
  domain,
  onDomainChange,
  language,
  onLanguageChange,
  proficiency,
  onProficiencyChange,
}: SidePanelProps) {
  const [tab, setTab] = useState<Tab>('transcript');
  const [draft, setDraft] = useState('');
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' });
  }, [turns.length, tab, open]);

  if (!open) return null;

  const submit = () => {
    const text = draft.trim();
    if (!text || !canSend) return;

    onSend(text);
    setDraft('');
  };

  return (
    <aside
      aria-label="Panel de la sesión"
      className="absolute inset-0 z-20 flex flex-col border-line bg-surface sm:static sm:z-auto sm:w-90 sm:shrink-0 sm:border-l"
    >
      <div className="flex items-center gap-1 border-b border-line px-2">
        <PanelTab active={tab === 'transcript'} onClick={() => setTab('transcript')}>
          Conversación
        </PanelTab>
        <PanelTab active={tab === 'session'} onClick={() => setTab('session')}>
          Sesión
        </PanelTab>
        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar el panel"
          className="ml-auto rounded-full p-2 text-chalk-dim transition-colors hover:bg-raised hover:text-chalk focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chalk"
        >
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            strokeLinecap="round"
            aria-hidden
          >
            <path d="M6 6l12 12M18 6 6 18" />
          </svg>
        </button>
      </div>

      {tab === 'transcript' ? (
        <>
          <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5">
            {turns.length === 0 ? (
              <p className="text-sm leading-relaxed text-chalk-dim">
                Todavía no dijiste nada. Habla en voz alta o escribe tu pregunta abajo:
                de las dos formas Tino te responde hablando.
              </p>
            ) : (
              turns.map((turn) => <TurnLine key={turn.id} turn={turn} />)
            )}
            <div ref={endRef} />
          </div>

          <form
            className="flex items-end gap-2 border-t border-line p-3"
            onSubmit={(event) => {
              event.preventDefault();
              submit();
            }}
          >
            <label htmlFor="composer" className="sr-only">
              Escribe tu pregunta
            </label>
            <textarea
              id="composer"
              rows={1}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  submit();
                }
              }}
              placeholder="Escribe tu pregunta"
              className="max-h-32 flex-1 resize-none rounded-xl border border-line bg-stage px-3 py-2.5 text-sm text-chalk placeholder:text-chalk-dim focus:border-chalk-dim focus:outline-none"
            />
            <button
              type="submit"
              disabled={!canSend || draft.trim().length === 0}
              aria-label="Enviar pregunta"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-you text-stage transition-opacity disabled:opacity-30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chalk"
            >
              <svg
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
              >
                <path d="M12 19V5M5 12l7-7 7 7" />
              </svg>
            </button>
          </form>
        </>
      ) : (
        <div className="flex-1 space-y-7 overflow-y-auto px-5 py-6">
          <section>
            <h3 className="font-mono text-[10px] uppercase tracking-wider text-chalk-dim">
              En qué estás trabajando
            </h3>
            <div className="mt-3 space-y-2">
              {(Object.keys(DOMAIN_LABELS) as TeachingDomain[]).map((option) => {
                const { title, blurb } = DOMAIN_LABELS[option];
                const selected = domain === option;

                return (
                  <button
                    key={option}
                    type="button"
                    onClick={() => onDomainChange(option)}
                    aria-pressed={selected}
                    className={`w-full rounded-xl border px-4 py-3 text-left transition-colors ${
                      selected
                        ? 'border-tutor bg-tutor/10'
                        : 'border-line bg-stage hover:border-chalk-dim'
                    }`}
                  >
                    <span className="block text-sm text-chalk">{title}</span>
                    <span className="mt-0.5 block text-xs text-chalk-dim">{blurb}</span>
                  </button>
                );
              })}
            </div>
          </section>

          {domain === 'language_learning' && (
            <section>
              <h3 className="font-mono text-[10px] uppercase tracking-wider text-chalk-dim">
                Idioma que practicas
              </h3>
              <div className="mt-3 flex flex-wrap gap-2">
                {(Object.keys(LANGUAGE_LABELS) as TargetLanguage[]).map((code) => (
                  <button
                    key={code}
                    type="button"
                    onClick={() => onLanguageChange(code)}
                    aria-pressed={language === code}
                    className={`rounded-full border px-4 py-1.5 text-sm transition-colors ${
                      language === code
                        ? 'border-you bg-you/15 text-chalk'
                        : 'border-line text-chalk-dim hover:border-chalk-dim hover:text-chalk'
                    }`}
                  >
                    {LANGUAGE_LABELS[code]}
                  </button>
                ))}
              </div>

              <label
                htmlFor="proficiency"
                className="mt-5 block font-mono text-[10px] uppercase tracking-wider text-chalk-dim"
              >
                Tu nivel
              </label>
              <select
                id="proficiency"
                value={proficiency}
                onChange={(event) =>
                  onProficiencyChange(event.target.value as ProficiencyLevel)
                }
                className="mt-2 w-full rounded-xl border border-line bg-stage px-3 py-2.5 text-sm text-chalk focus:border-chalk-dim focus:outline-none"
              >
                {PROFICIENCY_LEVELS.map((level) => (
                  <option key={level} value={level}>
                    {level}
                  </option>
                ))}
              </select>
            </section>
          )}
        </div>
      )}
    </aside>
  );
}

function PanelTab({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`-mb-px border-b-2 px-3 py-3.5 text-sm transition-colors ${
        active
          ? 'border-tutor text-chalk'
          : 'border-transparent text-chalk-dim hover:text-chalk'
      }`}
    >
      {children}
    </button>
  );
}

function TurnLine({ turn }: { turn: Turn }) {
  const isTutor = turn.speaker === 'tutor';

  return (
    <div>
      <p
        className={`font-mono text-[10px] uppercase tracking-wider ${
          isTutor ? 'text-tutor' : 'text-you'
        }`}
      >
        {isTutor ? 'Tino' : 'Tú'}
      </p>
      <p
        className={
          isTutor
            ? 'voice mt-1.5 text-base leading-snug text-chalk'
            : 'mt-1.5 text-sm leading-relaxed text-chalk'
        }
      >
        {turn.text}
        {turn.interrupted && (
          <span className="ml-1.5 font-mono text-[10px] uppercase tracking-wider text-chalk-dim">
            — lo interrumpiste
          </span>
        )}
      </p>
    </div>
  );
}
