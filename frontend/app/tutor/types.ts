/**
 * Shared vocabulary for the tutor session UI.
 */

export type TeachingDomain = 'mathematics' | 'language_learning' | 'design' | 'general';

/** Languages the tutor can converse in and speak (Requirements 2.8, 8.7) */
export type TargetLanguage = 'en' | 'es' | 'fr' | 'zh';

/** CEFR levels the tutor adapts its complexity to (Requirement 8.5) */
export type ProficiencyLevel = 'A1' | 'A2' | 'B1' | 'B2' | 'C1' | 'C2';

export const LANGUAGE_LABELS: Record<TargetLanguage, string> = {
  en: 'English',
  es: 'Español',
  fr: 'Français',
  zh: '中文',
};

export const PROFICIENCY_LEVELS: ProficiencyLevel[] = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

export const DOMAIN_LABELS: Record<TeachingDomain, { title: string; blurb: string }> = {
  mathematics: {
    title: 'Matemáticas',
    blurb: 'Ecuaciones, cálculo, geometría, estadística',
  },
  language_learning: {
    title: 'Idiomas',
    blurb: 'Práctica de conversación y correcciones',
  },
  design: { title: 'Diseño', blurb: 'Composición, color, maquetación' },
  general: { title: 'General', blurb: 'Cualquier otra cosa en la que estés trabajando' },
};

/** What the tutor says it is ready for after a change of subject */
export const DOMAIN_READY_MESSAGE: Record<TeachingDomain, string> = {
  mathematics: 'Listo para ecuaciones, cálculo, geometría y estadística.',
  language_learning: 'Listo para practicar conversación y corregirte.',
  design: 'Listo para revisar composición, color y maquetación.',
  general: 'Listo para lo que quieras trabajar.',
};

export type Speaker = 'you' | 'tutor';

export interface Turn {
  id: string;
  speaker: Speaker;
  text: string;
  /** The tutor was cut off mid-sentence, so this line was only partly spoken */
  interrupted?: boolean;
}

/**
 * What the session is doing right now, in the order it takes precedence.
 * Everything the interface shows about state is derived from this one value.
 *
 * Deliberately has no state for "the user is talking": a meter that reacts to
 * your own voice reads as a gauge you have to satisfy before the tutor will
 * answer, and people wait for it instead of just talking.
 */
export type Activity = 'idle' | 'listening' | 'thinking' | 'speaking';
