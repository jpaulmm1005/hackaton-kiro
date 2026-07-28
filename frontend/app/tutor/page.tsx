'use client';

/**
 * The tutoring session.
 *
 * Modelled on a video call rather than a form: you join once, your microphone
 * stays open, and you talk when you have something to say. Sharing your screen
 * leaves it shared, so every question after that already has the picture. And
 * because a tutor who cannot be interrupted is a recording, talking over the
 * answer stops it mid-sentence.
 *
 * Requirements: 1.1, 1.2, 2.4, 2.5, 3.1, 6.3, 11.x, 12.1, 13.7, 13.8, 15.3
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AudioInputHandler,
  MicrophoneState,
  createAudioInputHandler,
} from '@/lib/audio-input-handler';
import {
  AudioOutputHandler,
  PlaybackState,
  createAudioOutputHandler,
} from '@/lib/audio-output-handler';
import { BrowserVoice, createBrowserVoice } from '@/lib/browser-voice';
import { ScreenShareModule, createScreenShare } from '@/lib/screen-share';
import {
  WebSocketClient,
  ConnectionState,
  MessageType,
  createWebSocketClient,
  type WebSocketMessage,
} from '@/lib/websocket-client';
import { ControlBar } from './control-bar';
import { Orb } from './orb';
import { SelfTile } from './self-tile';
import { SidePanel } from './side-panel';
import {
  DOMAIN_LABELS,
  DOMAIN_READY_MESSAGE,
  LANGUAGE_LABELS,
  type Activity,
  type ProficiencyLevel,
  type Speaker,
  type TargetLanguage,
  type TeachingDomain,
  type Turn,
} from './types';

/**
 * Whether the user has been asked about sharing their screen.
 * Requirements: 13.7 (notice before the first capture), 13.8 (declining
 * disables visual features).
 */
type VisualConsent = 'unknown' | 'granted' | 'denied';

const VISUAL_CONSENT_STORAGE_KEY = 'ai-tutor:visual-consent';

/**
 * Shortest utterance worth sending. Anything below this is a cough or a chair.
 */
const MIN_UTTERANCE_MS = 400;

/**
 * Quietest level that can ever count as speech.
 *
 * Only a backstop against a dead-silent room turning the microphone into a
 * hair trigger. What actually decides is the margin over the room's own noise,
 * measured continuously — see `speechMarginDb` in the handler.
 */
const LISTENING_THRESHOLD_DB = -50;

/**
 * How far above the room's own noise your voice has to be, in dB.
 *
 * This is the dial to turn if the microphone misbehaves: raise it if the room
 * keeps triggering the tutor, lower it if you have to shout to be heard.
 */
const SPEECH_MARGIN_DB = 10;

/**
 * Level speech has to clear while the tutor is talking.
 *
 * Echo cancellation removes most of the reply from the microphone but not all
 * of it, and a leaked word must not read as the user interrupting.
 */
const BARGE_IN_THRESHOLD_DB = -28;

/**
 * How long a pause ends your turn, in milliseconds.
 *
 * Short enough that the answer starts coming while you are still looking at
 * the screen, long enough to survive drawing a breath mid-sentence.
 */
const END_OF_TURN_SILENCE_MS = 1100;

/**
 * What a failing microphone means for the person using it.
 *
 * The handler reports the cause in its own words for the console; the user
 * gets told what to do about it instead.
 */
const MIC_ERROR_MESSAGES: Record<string, string> = {
  permission:
    'El micrófono está bloqueado. Permítelo en tu navegador y vuelve a encenderlo.',
  device_not_found: 'No encontramos ningún micrófono conectado.',
  not_supported: 'Este navegador no permite grabar audio. Prueba con Chrome o Edge.',
  unknown: 'No pudimos abrir el micrófono. Vuelve a intentarlo.',
};

export default function TutorPage() {
  // Connection and session
  const [connectionState, setConnectionState] = useState<ConnectionState>(
    ConnectionState.DISCONNECTED
  );
  // Empty on the server: a clock-derived id renders differently there than on
  // the client and fails hydration. The effect below fills it in after mount,
  // and every consumer already waits for a non-empty id.
  const [sessionId, setSessionId] = useState('');
  const [joined, setJoined] = useState(false);

  // Conversation
  const [turns, setTurns] = useState<Turn[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [awaitingReply, setAwaitingReply] = useState(false);

  // Microphone
  const [micOpen, setMicOpen] = useState(false);
  const [micState, setMicState] = useState<MicrophoneState>(MicrophoneState.INACTIVE);
  /**
   * Whether the microphone is hearing speech right now. Binary on purpose —
   * it lights your own tile and nothing else. See SelfTile.
   */
  const [userSpeaking, setUserSpeaking] = useState(false);

  // Playback
  const [playbackState, setPlaybackState] = useState<PlaybackState>(PlaybackState.IDLE);
  /** The browser's own synthesiser is speaking, because the service could not */
  const [fallbackSpeaking, setFallbackSpeaking] = useState(false);
  const [outputMuted, setOutputMuted] = useState(false);
  const [cutToken, setCutToken] = useState(0);
  const [cutting, setCutting] = useState(false);

  // Screen sharing
  const [shareStream, setShareStream] = useState<MediaStream | null>(null);
  const [visualConsent, setVisualConsent] = useState<VisualConsent>('unknown');
  const [showPrivacyNotice, setShowPrivacyNotice] = useState(false);

  // Teaching settings
  const [domain, setDomain] = useState<TeachingDomain>('general');
  const [targetLanguage, setTargetLanguage] = useState<TargetLanguage>('es');
  const [proficiency, setProficiency] = useState<ProficiencyLevel>('B1');

  // Chrome
  const [panelOpen, setPanelOpen] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [infoMessage, setInfoMessage] = useState('');
  const [showResetConfirm, setShowResetConfirm] = useState(false);

  const audioInputRef = useRef<AudioInputHandler | null>(null);
  const audioOutputRef = useRef<AudioOutputHandler | null>(null);
  const screenShareRef = useRef<ScreenShareModule | null>(null);
  const browserVoiceRef = useRef<BrowserVoice | null>(null);
  const wsClientRef = useRef<WebSocketClient | null>(null);
  const shareVideoRef = useRef<HTMLVideoElement | null>(null);

  /**
   * Chunks of the reply currently being received.
   *
   * The player gives every chunk its own <audio> element, so handing them over
   * one by one put an audible gap between each of the ~250 pieces of a single
   * answer. Collecting them and playing the concatenation makes the reply one
   * continuous sound. MP3 frames concatenate directly, which is the format the
   * backend streams.
   */
  const audioBufferRef = useRef<ArrayBuffer[]>([]);

  /**
   * Set when the user talks over the tutor.
   *
   * The backend cannot be told to stop mid-answer, so the rest of the reply
   * still arrives. Dropping it here is what makes an interruption final
   * instead of a pause before the same sentence resumes.
   */
  const discardReplyRef = useRef(false);

  const turnSeqRef = useRef(0);
  const lastTutorTurnRef = useRef<string | null>(null);
  const panelOpenRef = useRef(panelOpen);
  const outputMutedRef = useRef(outputMuted);

  /**
   * Latest teaching settings, for the connect handler to replay.
   *
   * That handler is created once per session id, so reading the state directly
   * would resend whatever was selected at mount every time the socket
   * reconnects, silently undoing the user's choices.
   */
  const settingsRef = useRef({ domain, targetLanguage, proficiency, visualConsent });

  useEffect(() => {
    settingsRef.current = { domain, targetLanguage, proficiency, visualConsent };
  }, [domain, targetLanguage, proficiency, visualConsent]);

  useEffect(() => {
    panelOpenRef.current = panelOpen;
  }, [panelOpen]);

  useEffect(() => {
    outputMutedRef.current = outputMuted;
  }, [outputMuted]);

  const sharing = shareStream !== null;
  const tutorSpeaking =
    playbackState === PlaybackState.PLAYING ||
    playbackState === PlaybackState.BUFFERING ||
    fallbackSpeaking;

  const activity: Activity = useMemo(() => {
    if (playbackState === PlaybackState.PLAYING || fallbackSpeaking) return 'speaking';
    if (awaitingReply || playbackState === PlaybackState.BUFFERING) return 'thinking';
    if (micOpen) return 'listening';
    return 'idle';
  }, [playbackState, fallbackSpeaking, awaitingReply, micOpen]);

  const flash = useCallback((message: string, kind: 'info' | 'error' = 'info') => {
    if (kind === 'error') {
      setErrorMessage(message);
      setTimeout(() => setErrorMessage(''), 6000);
    } else {
      setInfoMessage(message);
      setTimeout(() => setInfoMessage(''), 4000);
    }
  }, []);

  const addTurn = useCallback((speaker: Speaker, text: string) => {
    const id = `turn-${(turnSeqRef.current += 1)}`;

    if (speaker === 'tutor') {
      lastTutorTurnRef.current = id;
    }

    setTurns((current) => [...current, { id, speaker, text }]);

    if (!panelOpenRef.current) {
      setUnreadCount((count) => count + 1);
    }
  }, []);

  /**
   * Send a spoken turn, with the shared screen attached when there is one.
   *
   * Audio and image travel as a single message so the backend can analyze both
   * in parallel (Requirements 6.3, 15.3).
   */
  /**
   * Clear whatever the previous answer left behind.
   *
   * The discard flag survives the reply it belonged to: a reply is only
   * enqueued once every chunk has arrived, so an interruption always happens
   * after `audio_complete` and there is no completion left to reset it. Left
   * set, it would swallow the answer to this new question.
   */
  const beginTurn = useCallback(() => {
    discardReplyRef.current = false;
    audioBufferRef.current = [];
    setAwaitingReply(true);
  }, []);

  const sendSpokenTurn = useCallback(async (utterance: Blob) => {
    const client = wsClientRef.current;
    if (!client?.isConnected()) return;

    beginTurn();

    // A live stream is the only thing that decides whether a turn carries a
    // picture. Gating on the remembered consent instead meant that a stale
    // "not now" from an earlier visit silently dropped every frame while the
    // user was, visibly, sharing their screen — and the tutor answered that it
    // cannot see anything.
    let frame: Blob | null = null;
    if (screenShareRef.current?.isSharing()) {
      try {
        frame = await screenShareRef.current.grabFrame();
      } catch (error) {
        console.error('Failed to grab a frame of the shared screen:', error);
      }
    }

    if (frame) {
      console.log(`[Tutor] Turn sent with the screen attached (${frame.size} bytes)`);
      client.sendAudioVisual(utterance, frame).catch((error) => {
        console.error('Failed to send audio-visual turn:', error);
        setAwaitingReply(false);
      });
    } else {
      console.log('[Tutor] Turn sent as audio only');
      client.sendBinary(utterance);
    }
  }, [beginTurn]);

  // Mint the session id on the client only, for the hydration reason above,
  // and read back the remembered privacy answer (Req 13.7). Both are browser
  // facts that do not exist during the server render, so an effect is the
  // only place they can be picked up.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSessionId(`session-${Date.now()}`);

    const stored = window.localStorage.getItem(VISUAL_CONSENT_STORAGE_KEY);
    if (stored === 'granted' || stored === 'denied') {
      setVisualConsent(stored);
    }
  }, []);

  useEffect(() => {
    // Nothing to connect to until the id exists (first render on the client)
    if (!sessionId) return;

    const wsUrl = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000';

    wsClientRef.current = createWebSocketClient(
      {
        baseUrl: wsUrl,
        sessionId,
        accessToken: process.env.NEXT_PUBLIC_ACCESS_TOKEN,
        debug: true,
      },
      {
        onConnectionStateChange: (state) => {
          setConnectionState(state);

          if (state !== ConnectionState.CONNECTED) return;

          // The selector already shows a language, but until now it only
          // reached the backend if the user changed it. Left unsent, the
          // session had no target language: replies came back in English
          // and the synthesiser guessed an accent for them.
          const current = settingsRef.current;
          wsClientRef.current?.sendControl('set_language', {
            language: current.targetLanguage,
            proficiency_level: current.proficiency,
          });
          wsClientRef.current?.sendControl('change_domain', { domain: current.domain });

          // A remembered answer is restored from localStorage, which stops
          // the notice from being shown again — but sessions are per page
          // load, so without replaying it the backend keeps refusing screen
          // capture and asking for a notice the user can no longer reach.
          if (current.visualConsent !== 'unknown') {
            wsClientRef.current?.sendControl('set_visual_consent', {
              granted: current.visualConsent === 'granted',
            });
          }
        },
        onMessage: (message: WebSocketMessage) => {
          // What the user said, as the backend heard it
          if (message.type === MessageType.TRANSCRIPTION) {
            const text =
              typeof message.payload === 'string' ? message.payload : message.payload?.text;
            if (text) addTurn('you', text);
          }
        },
        onAudioChunk: (audioData) => {
          // The reply was interrupted; the rest of it is no longer wanted
          if (discardReplyRef.current) return;

          // Hold the chunk until the reply is complete; see audioBufferRef
          audioBufferRef.current.push(audioData);
        },
        onAudioComplete: () => {
          const chunks = audioBufferRef.current;
          audioBufferRef.current = [];

          if (discardReplyRef.current) {
            discardReplyRef.current = false;
            setAwaitingReply(false);
            return;
          }

          setAwaitingReply(false);

          if (chunks.length === 0 || !audioOutputRef.current) return;

          audioOutputRef.current.enqueueAudio(new Blob(chunks, { type: 'audio/mpeg' }));
        },
        onError: (error) => {
          setAwaitingReply(false);

          // The answer survived, only its voice did not — the synthesis
          // service is down or out of quota. Say it with the browser's own
          // voice rather than leaving a product you talk to sitting silent
          // (Requirement 2.9).
          if (error.text_fallback) {
            addTurn('tutor', error.text_fallback);

            if (!outputMutedRef.current) {
              browserVoiceRef.current?.speak(
                error.text_fallback,
                settingsRef.current.targetLanguage
              );
            }
            return;
          }

          flash(error.message, 'error');
        },
        onInfo: (info) => {
          // An info message carrying text is the reply itself, arriving just
          // before the audio for it
          if (typeof info.text === 'string' && info.text.length > 0) {
            addTurn('tutor', info.text);
            return;
          }

          flash(info.message);
        },
      }
    );

    audioInputRef.current = createAudioInputHandler(
      {
        vadThreshold: LISTENING_THRESHOLD_DB,
        speechMarginDb: SPEECH_MARGIN_DB,
        silenceTimeout: END_OF_TURN_SILENCE_MS,
        debug: true,
      },
      {
        onStateChange: setMicState,
        // Only the on/off of it reaches the interface, never the level
        onLevel: (_db, isSpeech) => setUserSpeaking(isSpeech),
        onSpeechStart: () => {
          // Talking over the tutor stops it, here and now — whichever voice
          // it happens to be using
          const output = audioOutputRef.current;
          const voice = browserVoiceRef.current;
          if (!output?.isPlaying() && !voice?.isSpeaking()) return;

          output?.stop();
          voice?.cancel();
          setFallbackSpeaking(false);
          discardReplyRef.current = true;
          setAwaitingReply(false);
          setCutToken((token) => token + 1);
          setCutting(true);
          setTimeout(() => setCutting(false), 400);

          const interruptedId = lastTutorTurnRef.current;
          if (interruptedId) {
            setTurns((current) =>
              current.map((turn) =>
                turn.id === interruptedId ? { ...turn, interrupted: true } : turn
              )
            );
          }
        },
        onUtterance: (utterance, durationMs) => {
          // The VAD stops with the recording, so the last level it reported
          // would otherwise leave your tile lit after you stopped talking
          setUserSpeaking(false);

          if (!wsClientRef.current?.isConnected()) return;
          if (durationMs < MIN_UTTERANCE_MS) return;

          void sendSpokenTurn(utterance);
        },
        onMaxDurationReached: () => {
          flash('Fueron dos minutos, así que salió como una sola pregunta.');
        },
        onContinuousTimeout: () => {
          setMicOpen(false);
          setUserSpeaking(false);
          flash('El micrófono se cerró tras un silencio largo. Enciéndelo para seguir.');
        },
        onError: (error) => {
          flash(MIC_ERROR_MESSAGES[error.type] ?? MIC_ERROR_MESSAGES.unknown, 'error');
        },
        onPermissionDenied: () => {
          setMicOpen(false);
          setErrorMessage(MIC_ERROR_MESSAGES.permission);
        },
      }
    );

    audioOutputRef.current = createAudioOutputHandler(
      { debug: true },
      {
        onStateChange: setPlaybackState,
        onError: () => flash('No pudimos reproducir la respuesta.', 'error'),
      }
    );

    browserVoiceRef.current = createBrowserVoice({
      onStart: () => setFallbackSpeaking(true),
      onEnd: () => setFallbackSpeaking(false),
    });

    screenShareRef.current = createScreenShare(
      { debug: true },
      {
        onStart: (stream) => {
          setShareStream(stream);
          wsClientRef.current?.sendControl('set_screen_sharing', { sharing: true });
        },
        onStop: (reason) => {
          setShareStream(null);

          // Tell the backend to forget the last capture. Otherwise the tutor
          // keeps answering about a screen the user closed minutes ago, which
          // reads as it making things up.
          wsClientRef.current?.sendControl('set_screen_sharing', { sharing: false });

          if (reason === 'browser') {
            flash('Dejaste de compartir. Tino te sigue escuchando.');
          }
        },
        onError: (error) => flash(error.message, 'error'),
      }
    );

    wsClientRef.current.connect();

    return () => {
      audioInputRef.current?.dispose();
      audioOutputRef.current?.dispose();
      browserVoiceRef.current?.cancel();
      screenShareRef.current?.dispose();
      wsClientRef.current?.disconnect();
    };
  }, [sessionId, addTurn, flash, sendSpokenTurn]);

  // Show the live screen in the stage tile
  useEffect(() => {
    if (shareVideoRef.current && shareStream) {
      shareVideoRef.current.srcObject = shareStream;
    }
  }, [shareStream]);

  // Interrupting has to be deliberate while the tutor is talking
  useEffect(() => {
    audioInputRef.current?.setVadThreshold(
      tutorSpeaking ? BARGE_IN_THRESHOLD_DB : LISTENING_THRESHOLD_DB
    );
  }, [tutorSpeaking]);

  const handleTogglePanel = useCallback(() => {
    setPanelOpen((open) => {
      // Opening the panel is reading it; anything new after that is counted
      // again by addTurn, which knows whether the panel is up
      if (!open) setUnreadCount(0);
      return !open;
    });
  }, []);

  const openMic = useCallback(async () => {
    try {
      await audioInputRef.current?.startContinuous();
      setMicOpen(true);
    } catch {
      // The handler already reported the reason through onError
      setMicOpen(false);
    }
  }, []);

  const handleJoin = useCallback(async () => {
    setJoined(true);
    await openMic();
  }, [openMic]);

  const handleToggleMic = useCallback(async () => {
    if (micOpen) {
      audioInputRef.current?.stopContinuous();
      setMicOpen(false);
      setUserSpeaking(false);
      return;
    }

    await openMic();
  }, [micOpen, openMic]);

  const handleToggleOutput = useCallback(() => {
    const output = audioOutputRef.current;
    if (!output) return;

    if (outputMuted) {
      output.unmute();
    } else {
      output.mute();
      // The browser voice has no volume of its own; muting has to silence it
      browserVoiceRef.current?.cancel();
      setFallbackSpeaking(false);
    }

    setOutputMuted(!outputMuted);
  }, [outputMuted]);

  const startSharing = useCallback(() => {
    screenShareRef.current?.start().catch(() => {
      // Reported through the module's onError
    });
  }, []);

  const handleToggleShare = useCallback(() => {
    if (sharing) {
      screenShareRef.current?.stop();
      return;
    }

    // The notice comes before the first frame ever leaves the browser, and is
    // the way back for anyone who declined (Requirements 13.7, 13.8)
    if (visualConsent !== 'granted') {
      setShowPrivacyNotice(true);
      return;
    }

    startSharing();
  }, [sharing, visualConsent, startSharing]);

  const recordVisualConsent = useCallback(
    (granted: boolean) => {
      const decision: VisualConsent = granted ? 'granted' : 'denied';

      setVisualConsent(decision);
      window.localStorage.setItem(VISUAL_CONSENT_STORAGE_KEY, decision);
      setShowPrivacyNotice(false);

      if (wsClientRef.current?.isConnected()) {
        wsClientRef.current.sendControl('set_visual_consent', { granted });
      }

      if (granted) {
        startSharing();
      } else {
        flash('La pantalla queda sin compartir. Hablar con Tino sigue funcionando.');
      }
    },
    [startSharing, flash]
  );

  const handleSendText = useCallback(
    (text: string) => {
      const client = wsClientRef.current;
      if (!client?.isConnected()) return;

      // Asking is taking the floor, whether you say it or type it
      audioOutputRef.current?.stop();
      browserVoiceRef.current?.cancel();
      setFallbackSpeaking(false);

      addTurn('you', text);
      client.sendText(text);
      beginTurn();
    },
    [addTurn, beginTurn]
  );

  const sendLanguage = useCallback(
    (language: TargetLanguage, level: ProficiencyLevel) => {
      wsClientRef.current?.sendControl('set_language', {
        language,
        proficiency_level: level,
      });
    },
    []
  );

  const handleDomainChange = useCallback(
    (newDomain: TeachingDomain) => {
      setDomain(newDomain);
      wsClientRef.current?.sendControl('change_domain', { domain: newDomain });

      // The language domain is useless until the backend knows which language
      // to practise, so send the current selection as soon as it is picked
      if (newDomain === 'language_learning') {
        sendLanguage(targetLanguage, proficiency);
      }

      flash(DOMAIN_READY_MESSAGE[newDomain]);
    },
    [targetLanguage, proficiency, sendLanguage, flash]
  );

  const handleLanguageChange = useCallback(
    (language: TargetLanguage) => {
      setTargetLanguage(language);
      sendLanguage(language, proficiency);
      flash(`Practicando en ${LANGUAGE_LABELS[language]}.`);
    },
    [proficiency, sendLanguage, flash]
  );

  const handleProficiencyChange = useCallback(
    (nextLevel: ProficiencyLevel) => {
      setProficiency(nextLevel);
      sendLanguage(targetLanguage, nextLevel);
    },
    [targetLanguage, sendLanguage]
  );

  const handleResetConfirm = useCallback(() => {
    wsClientRef.current?.sendControl('reset');

    audioOutputRef.current?.stop();
    browserVoiceRef.current?.cancel();
    setFallbackSpeaking(false);
    audioBufferRef.current = [];
    discardReplyRef.current = false;

    setTurns([]);
    setUnreadCount(0);
    setAwaitingReply(false);
    setShowResetConfirm(false);
    flash('Empezamos de nuevo. Tino olvidó la conversación.');
  }, [flash]);

  const connected = connectionState === ConnectionState.CONNECTED;
  const lastYou = [...turns].reverse().find((turn) => turn.speaker === 'you');
  const lastTutor = [...turns].reverse().find((turn) => turn.speaker === 'tutor');

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-stage text-chalk">
      <header className="flex shrink-0 items-center gap-3 border-b border-line px-4 py-3 sm:px-6">
        <div className="flex items-center gap-2.5">
          <span
            className={`live-dot h-2 w-2 rounded-full ${
              connected ? 'bg-you' : 'bg-alert'
            }`}
            aria-hidden
          />
          <span className="font-mono text-[11px] uppercase tracking-wider text-chalk-dim">
            {connectionState === ConnectionState.CONNECTED
              ? 'En vivo'
              : connectionState === ConnectionState.CONNECTING
                ? 'Conectando'
                : connectionState === ConnectionState.RECONNECTING
                  ? 'Reconectando'
                  : 'Sin conexión'}
          </span>
        </div>

        <span className="h-4 w-px bg-line" aria-hidden />

        <h1 className="text-base font-semibold leading-none tracking-tight">Tino</h1>

        <span className="rounded-full border border-line px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider text-chalk-dim">
          {DOMAIN_LABELS[domain].title}
        </span>

        {sharing && (
          <span className="rounded-full border border-tutor px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider text-tutor">
            Compartiendo pantalla
          </span>
        )}

        <span className="ml-auto hidden font-mono text-[10px] text-chalk-dim sm:inline">
          {sessionId}
        </span>
      </header>

      <div className="relative flex min-h-0 flex-1">
        <main className="relative flex min-w-0 flex-1 flex-col">
          <div className="relative flex flex-1 items-center justify-center overflow-hidden p-4">
            {sharing ? (
              <>
                <video
                  ref={shareVideoRef}
                  autoPlay
                  muted
                  playsInline
                  aria-label="Tu pantalla compartida"
                  className="max-h-full max-w-full rounded-2xl border border-line bg-black object-contain"
                />
                <div className="absolute bottom-4 right-4 rounded-2xl border border-line bg-surface/85 p-2 backdrop-blur-sm">
                  <Orb activity={activity} cutToken={cutToken} cutting={cutting} compact />
                </div>
              </>
            ) : (
              <Orb activity={activity} cutToken={cutToken} cutting={cutting} />
            )}

            {/* Your own tile keeps the same corner whether or not a screen has
                the stage, so you always know where to look for yourself */}
            {joined && (
              <div className="absolute bottom-4 left-4">
                <SelfTile micOpen={micOpen} speaking={userSpeaking} />
              </div>
            )}

            {!joined && (
              <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-6 bg-stage/92 px-6 text-center backdrop-blur-sm">
                <div>
                  <h2 className="text-3xl font-semibold tracking-tight">Cuando quieras</h2>
                  <p className="mx-auto mt-3 max-w-md text-sm leading-relaxed text-chalk-dim">
                    Tu micrófono queda abierto toda la sesión: solo habla. Comparte tu
                    pantalla cuando quieras que Tino vea en qué estás trabajando, y
                    háblale encima en cualquier momento para cortar una respuesta.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleJoin}
                  disabled={!connected}
                  className="rounded-full bg-you px-8 py-3.5 text-sm font-medium text-stage transition-opacity hover:opacity-90 disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-3 focus-visible:outline-chalk"
                >
                  {connected ? 'Empezar la sesión' : 'Conectando con Tino…'}
                </button>
              </div>
            )}
          </div>

          {/* Live captions, in the voice of whoever is speaking */}
          {joined && (lastYou || lastTutor) && (
            <div className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col items-center gap-2 px-4 pb-4 sm:px-44">
              {lastYou && (
                <p
                  key={lastYou.id}
                  className="caption-line max-w-2xl rounded-xl bg-stage/85 px-4 py-2 text-center text-sm text-you backdrop-blur-sm"
                >
                  {lastYou.text}
                </p>
              )}
              {lastTutor && (
                <p
                  key={lastTutor.id}
                  className="caption-line voice max-w-3xl rounded-xl bg-stage/85 px-5 py-3 text-center text-lg leading-snug text-chalk backdrop-blur-sm"
                >
                  {lastTutor.text}
                </p>
              )}
            </div>
          )}

          {(errorMessage || infoMessage) && (
            <div className="pointer-events-none absolute inset-x-0 top-4 flex justify-center px-4">
              <p
                role="status"
                className={`max-w-xl rounded-xl border px-4 py-2.5 text-center text-sm backdrop-blur-sm ${
                  errorMessage
                    ? 'border-alert bg-alert/15 text-chalk'
                    : 'border-line bg-surface/90 text-chalk-dim'
                }`}
              >
                {errorMessage || infoMessage}
              </p>
            </div>
          )}
        </main>

        <SidePanel
          open={panelOpen}
          onClose={() => setPanelOpen(false)}
          turns={turns}
          onSend={handleSendText}
          canSend={connected}
          domain={domain}
          onDomainChange={handleDomainChange}
          language={targetLanguage}
          onLanguageChange={handleLanguageChange}
          proficiency={proficiency}
          onProficiencyChange={handleProficiencyChange}
        />
      </div>

      <footer className="shrink-0 border-t border-line px-4 py-3 sm:px-6">
        <ControlBar
          micOpen={micOpen}
          onToggleMic={handleToggleMic}
          outputMuted={outputMuted}
          onToggleOutput={handleToggleOutput}
          sharing={sharing}
          onToggleShare={handleToggleShare}
          sharingAvailable={connected}
          panelOpen={panelOpen}
          onTogglePanel={handleTogglePanel}
          unreadCount={unreadCount}
          onReset={() => setShowResetConfirm(true)}
          disabled={!joined}
        />
        {micState === MicrophoneState.ERROR && (
          <p className="mt-2 text-center text-xs text-alert">
            El micrófono no está disponible.
          </p>
        )}
      </footer>

      {/* Notice shown before the first frame of a screen leaves the browser */}
      {showPrivacyNotice && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="privacy-notice-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
        >
          <div className="w-full max-w-lg rounded-2xl border border-line bg-surface p-6">
            <h2 id="privacy-notice-title" className="text-2xl font-semibold tracking-tight">
              Antes de compartir tu pantalla
            </h2>

            <ul className="mt-4 space-y-2.5 text-sm leading-relaxed text-chalk-dim">
              <li>Tú eliges qué ventana o pantalla compartes, y puedes cortarlo cuando quieras.</li>
              <li>
                Solo se toma una captura cuando haces una pregunta, y se envía al servicio
                de visión de Tino para que la describa.
              </li>
              <li>
                Las capturas nunca se guardan en disco y se descartan en menos de un minuto.
              </li>
              <li>Si no aceptas, hablar con Tino sigue funcionando igual que ahora.</li>
            </ul>

            <div className="mt-6 flex justify-end gap-3">
              <button
                type="button"
                onClick={() => recordVisualConsent(false)}
                className="rounded-full border border-line px-5 py-2.5 text-sm text-chalk transition-colors hover:bg-raised"
              >
                Ahora no
              </button>
              <button
                type="button"
                onClick={() => recordVisualConsent(true)}
                className="rounded-full bg-tutor px-5 py-2.5 text-sm font-medium text-stage transition-opacity hover:opacity-90"
              >
                Compartir mi pantalla
              </button>
            </div>
          </div>
        </div>
      )}

      {showResetConfirm && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="reset-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
        >
          <div className="w-full max-w-md rounded-2xl border border-line bg-surface p-6">
            <h2 id="reset-title" className="text-2xl font-semibold tracking-tight">
              ¿Empezamos de nuevo?
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-chalk-dim">
              Tino olvida todo lo conversado y se borra la transcripción. Tu
              configuración queda como está.
            </p>

            <div className="mt-6 flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setShowResetConfirm(false)}
                className="rounded-full border border-line px-5 py-2.5 text-sm text-chalk transition-colors hover:bg-raised"
              >
                Seguir conversando
              </button>
              <button
                type="button"
                onClick={handleResetConfirm}
                className="rounded-full bg-alert px-5 py-2.5 text-sm font-medium text-stage transition-opacity hover:opacity-90"
              >
                Empezar de nuevo
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
