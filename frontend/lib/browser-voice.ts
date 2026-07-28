/**
 * The voice of last resort: the one already inside the browser.
 *
 * Speech synthesis is the one part of this product that runs on somebody
 * else's quota, and a quota is a thing that runs out — mid-session, mid-demo,
 * without warning. When it does, the backend still sends the answer as text
 * and the session goes silent, which for a product you talk to reads as
 * broken rather than as degraded.
 *
 * The browser has had a speech synthesiser for a decade. It sounds worse and
 * it cannot be streamed, but it costs nothing, needs no network, and turns a
 * dead session into a slightly robotic one.
 */

export interface BrowserVoiceEvents {
  onStart?: () => void;
  onEnd?: () => void;
}

/** Voice locale to use for each language the tutor speaks */
const LOCALES: Record<string, string> = {
  en: 'en-US',
  es: 'es-ES',
  fr: 'fr-FR',
  zh: 'zh-CN',
};

export class BrowserVoice {
  private events: BrowserVoiceEvents;
  private speaking = false;

  constructor(events: BrowserVoiceEvents = {}) {
    this.events = events;
  }

  isSupported(): boolean {
    return typeof window !== 'undefined' && 'speechSynthesis' in window;
  }

  isSpeaking(): boolean {
    return this.speaking;
  }

  /**
   * Say something out loud. Replaces whatever is currently being said.
   */
  speak(text: string, language = 'es'): void {
    if (!this.isSupported() || !text.trim()) return;

    this.cancel();

    const utterance = new SpeechSynthesisUtterance(text);
    const locale = LOCALES[language] ?? LOCALES.es;
    utterance.lang = locale;

    const voice = this.pickVoice(locale);
    if (voice) utterance.voice = voice;

    // A shade slower than default: this is instruction, not narration, and the
    // listener is usually looking at their screen rather than at the words
    utterance.rate = 0.95;

    utterance.onstart = () => {
      this.speaking = true;
      this.events.onStart?.();
    };

    const finish = () => {
      this.speaking = false;
      this.events.onEnd?.();
    };
    utterance.onend = finish;
    utterance.onerror = finish;

    window.speechSynthesis.speak(utterance);
  }

  /** Stop mid-word. This is what an interruption has to be able to do. */
  cancel(): void {
    if (!this.isSupported()) return;

    window.speechSynthesis.cancel();
    this.speaking = false;
  }

  /**
   * Prefer a voice that actually speaks the language.
   *
   * The list is populated asynchronously in some browsers, so an empty list
   * here is normal on the first call; the utterance still carries `lang` and
   * the browser picks something reasonable on its own.
   */
  private pickVoice(locale: string): SpeechSynthesisVoice | null {
    const voices = window.speechSynthesis.getVoices();
    if (voices.length === 0) return null;

    const prefix = locale.split('-')[0];

    return (
      voices.find((candidate) => candidate.lang === locale) ??
      voices.find((candidate) => candidate.lang.startsWith(prefix)) ??
      null
    );
  }
}

export function createBrowserVoice(events?: BrowserVoiceEvents): BrowserVoice {
  return new BrowserVoice(events);
}
