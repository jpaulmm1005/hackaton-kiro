'use client';

/**
 * Main Tutor Interface Component
 * Integrates audio input/output, screen capture, and WebSocket client
 * Requirements: 11.1, 11.2, 11.4, 11.5, 11.6, 11.7, 11.10, 11.11, 11.12, 11.13, 12.1
 */

import { useEffect, useState, useRef, useCallback } from 'react';
import {
  AudioInputHandler,
  AudioInputMode,
  MicrophoneState,
  createAudioInputHandler,
} from '@/lib/audio-input-handler';
import {
  AudioOutputHandler,
  PlaybackState,
  createAudioOutputHandler,
} from '@/lib/audio-output-handler';
import {
  ScreenCaptureModule,
  createScreenCapture,
  createCaptureFlashEffect,
} from '@/lib/screen-capture';
import {
  WebSocketClient,
  ConnectionState,
  MessageType,
  createWebSocketClient,
} from '@/lib/websocket-client';

type TeachingDomain = 'mathematics' | 'language_learning' | 'design' | 'general';

/** Languages the tutor can converse in and speak (Requirements 2.8, 8.7) */
type TargetLanguage = 'en' | 'es' | 'fr' | 'zh';

/** CEFR levels the tutor adapts its complexity to (Requirement 8.5) */
type ProficiencyLevel = 'A1' | 'A2' | 'B1' | 'B2' | 'C1' | 'C2';

const LANGUAGE_LABELS: Record<TargetLanguage, string> = {
  en: 'English',
  es: 'Español',
  fr: 'Français',
  zh: '中文',
};

const PROFICIENCY_LEVELS: ProficiencyLevel[] = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

/**
 * Whether the user has been asked about sharing their screen.
 * Requirements: 13.7 (notice before the first capture), 13.8 (declining
 * disables visual features).
 */
type VisualConsent = 'unknown' | 'granted' | 'denied';

const VISUAL_CONSENT_STORAGE_KEY = 'ai-tutor:visual-consent';

interface VisualIndicatorProps {
  state: 'inactive' | 'active' | 'processing' | 'speaking';
}

function VisualIndicator({ state }: VisualIndicatorProps) {
  const colors = {
    inactive: 'bg-gray-300',
    active: 'bg-green-500 animate-pulse',
    processing: 'bg-yellow-500 animate-spin',
    speaking: 'bg-blue-500 animate-pulse',
  };

  const labels = {
    inactive: 'Ready',
    active: 'Listening',
    processing: 'Processing',
    speaking: 'Speaking',
  };

  return (
    <div className="flex items-center gap-3">
      <div className={`w-4 h-4 rounded-full ${colors[state]}`} />
      <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
        {labels[state]}
      </span>
    </div>
  );
}

/**
 * Shortest hold that can plausibly contain a spoken question. Below this the
 * button was tapped, not held, and there is nothing to transcribe.
 */
const MIN_UTTERANCE_MS = 400;

export default function TutorPage() {
  // State management
  const [connectionState, setConnectionState] = useState<ConnectionState>(ConnectionState.DISCONNECTED);
  const [micState, setMicState] = useState<MicrophoneState>(MicrophoneState.INACTIVE);
  const [playbackState, setPlaybackState] = useState<PlaybackState>(PlaybackState.IDLE);
  const [audioMode, setAudioMode] = useState<AudioInputMode>(AudioInputMode.PUSH_TO_TALK);
  const [domain, setDomain] = useState<TeachingDomain>('general');
  const [targetLanguage, setTargetLanguage] = useState<TargetLanguage>('es');
  const [proficiency, setProficiency] = useState<ProficiencyLevel>('B1');
  const [isMuted, setIsMuted] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string>('');
  const [infoMessage, setInfoMessage] = useState<string>('');
  const [showResetConfirm, setShowResetConfirm] = useState(false);
  // Empty on the server: a clock-derived id renders differently there than on
  // the client and fails hydration. The effect below fills it in after mount,
  // and every consumer already waits for a non-empty id.
  const [sessionId, setSessionId] = useState('');
  const [visualConsent, setVisualConsent] = useState<VisualConsent>('unknown');
  const [showPrivacyNotice, setShowPrivacyNotice] = useState(false);

  // Refs for handlers
  const audioInputRef = useRef<AudioInputHandler | null>(null);
  const audioOutputRef = useRef<AudioOutputHandler | null>(null);
  const screenCaptureRef = useRef<ScreenCaptureModule | null>(null);
  const wsClientRef = useRef<WebSocketClient | null>(null);

  /**
   * Screenshot waiting to be paired with the next utterance, so "show this"
   * plus a spoken question travel together as one turn.
   */
  const pendingCaptureRef = useRef<Blob | null>(null);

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
   * Latest teaching settings, for the connect handler to replay.
   *
   * That handler is created once per session id, so reading the state directly
   * would resend whatever was selected at mount every time the socket
   * reconnects, silently undoing the user's choices.
   */
  const settingsRef = useRef({ domain, targetLanguage, proficiency, visualConsent });
  settingsRef.current = { domain, targetLanguage, proficiency, visualConsent };

  // Mint the session id on the client only, for the hydration reason above
  useEffect(() => {
    setSessionId(`session-${Date.now()}`);
  }, []);

  // Initialize handlers
  useEffect(() => {
    // Nothing to connect to until the id exists (first render on the client)
    if (!sessionId) return;

    // Initialize WebSocket client
    const wsUrl = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000';
    wsClientRef.current = createWebSocketClient(
      {
        baseUrl: wsUrl,
        sessionId: sessionId,
        accessToken: process.env.NEXT_PUBLIC_ACCESS_TOKEN,
        debug: true,
      },
      {
        onConnectionStateChange: (state) => {
          setConnectionState(state);
          if (state === ConnectionState.CONNECTED) {
            // The selector already shows a language, but until now it only
            // reached the backend if the user changed it. Left unsent, the
            // session had no target language: replies came back in English
            // and the synthesiser guessed an accent for them.
            const current = settingsRef.current;
            wsClientRef.current?.sendControl('set_language', {
              language: current.targetLanguage,
              proficiency_level: current.proficiency,
            });
            wsClientRef.current?.sendControl('change_domain', {
              domain: current.domain,
            });

            // A remembered answer is restored from localStorage, which stops
            // the notice from being shown again — but sessions are per page
            // load, so without replaying it the backend keeps refusing screen
            // capture and asking for a notice the user can no longer reach.
            if (current.visualConsent !== 'unknown') {
              wsClientRef.current?.sendControl('set_visual_consent', {
                granted: current.visualConsent === 'granted',
              });
            }

            setInfoMessage('Connected to tutor service');
            setTimeout(() => setInfoMessage(''), 3000);
          }
        },
        onAudioChunk: (audioData) => {
          // Hold the chunk until the reply is complete; see audioBufferRef
          audioBufferRef.current.push(audioData);
        },
        onAudioComplete: () => {
          const chunks = audioBufferRef.current;
          audioBufferRef.current = [];

          if (chunks.length === 0 || !audioOutputRef.current) return;

          audioOutputRef.current.enqueueAudio(
            new Blob(chunks, { type: 'audio/mpeg' })
          );
        },
        onError: (error) => {
          setErrorMessage(error.message);
          setTimeout(() => setErrorMessage(''), 5000);
          
          // Display text fallback if available
          if (error.text_fallback) {
            console.log('Text fallback:', error.text_fallback);
          }
        },
        onInfo: (info) => {
          setInfoMessage(info.message);
          setTimeout(() => setInfoMessage(''), 3000);
        },
      }
    );

    // Initialize audio input handler
    audioInputRef.current = createAudioInputHandler(
      {
        mode: AudioInputMode.PUSH_TO_TALK,
        debug: true,
      },
      {
        onStateChange: (state) => {
          setMicState(state);
        },
        onUtterance: (utterance, durationMs) => {
          // Send the complete recording, not the individual encoder slices:
          // only the first slice carries the container header, so the backend
          // can only decode the whole thing.
          if (!wsClientRef.current?.isConnected()) return;

          // A tap rather than a hold captures no speech, but the backend can
          // no longer reject it on length: compressed audio has no reliable
          // duration to measure. Left through, the tutor answers a question
          // nobody asked. Only the client knows how long the button was held.
          if (durationMs < MIN_UTTERANCE_MS) {
            pendingCaptureRef.current = null;
            setInfoMessage('Hold the button while you speak, then release.');
            setTimeout(() => setInfoMessage(''), 4000);
            return;
          }

          const pendingCapture = pendingCaptureRef.current;

          if (pendingCapture) {
            // Screenshot taken during this turn: let the backend analyze audio
            // and image in parallel (Requirements 6.3, 15.3)
            pendingCaptureRef.current = null;
            wsClientRef.current.sendAudioVisual(utterance, pendingCapture).catch((error) => {
              console.error('Failed to send audio-visual turn:', error);
            });
          } else {
            wsClientRef.current.sendBinary(utterance);
          }
        },
        onMaxDurationReached: () => {
          setInfoMessage('Recording stopped at 2 minutes. Send it and keep going.');
          setTimeout(() => setInfoMessage(''), 5000);
        },
        onError: (error) => {
          setErrorMessage(`Microphone error: ${error.message}`);
          setTimeout(() => setErrorMessage(''), 5000);
        },
        onPermissionDenied: () => {
          setErrorMessage('Microphone permission denied. Please allow microphone access.');
        },
      }
    );

    // Initialize audio output handler
    audioOutputRef.current = createAudioOutputHandler(
      {
        debug: true,
      },
      {
        onStateChange: (state) => {
          setPlaybackState(state);
        },
        onError: (error) => {
          setErrorMessage(`Audio playback error: ${error.message}`);
          setTimeout(() => setErrorMessage(''), 5000);
        },
      }
    );

    // Initialize screen capture
    screenCaptureRef.current = createScreenCapture(
      {
        maxSizeBytes: 5 * 1024 * 1024, // 5MB
        format: 'image/jpeg',
        quality: 0.85,
      },
      {
        onCaptureStart: () => {
          setInfoMessage('Capturing screen...');
        },
        onCaptureSuccess: (result) => {
          setInfoMessage('Screen captured. Ask your question about it.');
          setTimeout(() => setInfoMessage(''), 5000);

          // Show flash effect
          createCaptureFlashEffect();

          // Hold the image until the user speaks, so both halves of the turn
          // reach the backend together and get analyzed in parallel
          pendingCaptureRef.current = result.blob;
        },
        onCaptureError: (error) => {
          setErrorMessage(`Screen capture failed: ${error.message}`);
          setTimeout(() => setErrorMessage(''), 5000);
        },
        onThrottled: (remainingMs) => {
          setErrorMessage(`Please wait ${Math.ceil(remainingMs / 1000)}s before next capture`);
          setTimeout(() => setErrorMessage(''), 2000);
        },
      }
    );

    // Connect to WebSocket
    wsClientRef.current.connect();

    // Initialize audio input (request permissions)
    audioInputRef.current.initialize().catch((error) => {
      console.error('Failed to initialize audio input:', error);
    });

    // Cleanup on unmount
    return () => {
      audioInputRef.current?.dispose();
      audioOutputRef.current?.dispose();
      wsClientRef.current?.disconnect();
    };
  }, [sessionId]);

  // Handle microphone button press/release
  const handleMicPress = useCallback(() => {
    if (!audioInputRef.current) return;
    
    if (audioMode === AudioInputMode.PUSH_TO_TALK) {
      audioInputRef.current.startRecording();
    }
  }, [audioMode]);

  const handleMicRelease = useCallback(() => {
    if (!audioInputRef.current) return;
    
    if (audioMode === AudioInputMode.PUSH_TO_TALK) {
      audioInputRef.current.stopRecording();
    }
  }, [audioMode]);

  // Handle mode toggle
  const handleModeToggle = useCallback(() => {
    const newMode = audioMode === AudioInputMode.PUSH_TO_TALK 
      ? AudioInputMode.CONTINUOUS 
      : AudioInputMode.PUSH_TO_TALK;
    
    setAudioMode(newMode);
    
    if (audioInputRef.current) {
      audioInputRef.current.setMode(newMode);
      
      if (newMode === AudioInputMode.CONTINUOUS) {
        audioInputRef.current.startRecording();
      }
    }
  }, [audioMode]);

  // Remember the user's answer so the notice is only shown once (Req 13.7)
  useEffect(() => {
    const stored = window.localStorage.getItem(VISUAL_CONSENT_STORAGE_KEY);
    if (stored === 'granted' || stored === 'denied') {
      setVisualConsent(stored);
    }
  }, []);

  const captureScreen = useCallback(() => {
    if (!screenCaptureRef.current) return;

    screenCaptureRef.current.captureFullScreen().catch((error) => {
      console.error('Screen capture failed:', error);
    });
  }, []);

  // Tell the backend about the answer and remember it locally
  const recordVisualConsent = useCallback((granted: boolean) => {
    const decision: VisualConsent = granted ? 'granted' : 'denied';

    setVisualConsent(decision);
    window.localStorage.setItem(VISUAL_CONSENT_STORAGE_KEY, decision);
    setShowPrivacyNotice(false);

    if (wsClientRef.current?.isConnected()) {
      wsClientRef.current.sendControl('set_visual_consent', { granted });
    }

    if (granted) {
      captureScreen();
    } else {
      setInfoMessage('Screen sharing is off. Audio tutoring still works.');
      setTimeout(() => setInfoMessage(''), 5000);
    }
  }, [captureScreen]);

  // Handle screen capture
  const handleScreenCapture = useCallback(() => {
    if (!screenCaptureRef.current) return;

    // Show the privacy notice before the first capture (Requirement 13.7)
    if (visualConsent === 'unknown') {
      setShowPrivacyNotice(true);
      return;
    }

    // Visual features stay disabled if the user declined (Requirement 13.8)
    if (visualConsent === 'denied') return;

    captureScreen();
  }, [visualConsent, captureScreen]);

  // Handle mute toggle
  const handleMuteToggle = useCallback(() => {
    if (!audioOutputRef.current) return;
    
    if (isMuted) {
      audioOutputRef.current.unmute();
    } else {
      audioOutputRef.current.mute();
    }
    
    setIsMuted(!isMuted);
  }, [isMuted]);

  // Handle session reset
  const handleResetConfirm = useCallback(() => {
    // Send reset command to backend
    if (wsClientRef.current?.isConnected()) {
      wsClientRef.current.sendControl('reset');
    }
    
    // Clear local state
    setErrorMessage('');
    setInfoMessage('Session reset');
    setTimeout(() => setInfoMessage(''), 3000);
    
    setShowResetConfirm(false);
  }, []);

  // Push the target language and CEFR level to the backend. Both steer the
  // tutor prompt and the voice the answer is spoken in (Req 2.7, 8.5, 8.6).
  const sendLanguage = useCallback(
    (language: TargetLanguage, level: ProficiencyLevel) => {
      if (wsClientRef.current?.isConnected()) {
        wsClientRef.current.sendControl('set_language', {
          language,
          proficiency_level: level,
        });
      }
    },
    []
  );

  const handleLanguageChange = useCallback((language: TargetLanguage) => {
    setTargetLanguage(language);
    sendLanguage(language, proficiency);
    setInfoMessage(`Practising in ${LANGUAGE_LABELS[language]}`);
    setTimeout(() => setInfoMessage(''), 3000);
  }, [proficiency, sendLanguage]);

  const handleProficiencyChange = useCallback((level: ProficiencyLevel) => {
    setProficiency(level);
    sendLanguage(targetLanguage, level);
  }, [targetLanguage, sendLanguage]);

  // Handle domain change
  const handleDomainChange = useCallback((newDomain: TeachingDomain) => {
    setDomain(newDomain);

    // Send domain change to backend
    if (wsClientRef.current?.isConnected()) {
      wsClientRef.current.sendControl('change_domain', { domain: newDomain });
    }

    // The language domain is useless until the backend knows which language to
    // practise, so send the current selection as soon as it is picked
    if (newDomain === 'language_learning') {
      sendLanguage(targetLanguage, proficiency);
    }

    // Display domain-specific transition message
    const domainMessages: Record<TeachingDomain, string> = {
      mathematics: 'Switched to Mathematics domain. Ready to help with equations, calculus, geometry, and statistics.',
      language_learning: 'Switched to Language Learning domain. Ready to practice conversation and provide feedback.',
      design: 'Switched to Design domain. Ready to review compositions, colors, and layouts.',
      general: 'Switched to General domain. Ready to help with general topics.',
    };
    
    setInfoMessage(domainMessages[newDomain]);
    setTimeout(() => setInfoMessage(''), 5000);
  }, [targetLanguage, proficiency, sendLanguage]);

  // Determine visual indicator state
  const getIndicatorState = (): 'inactive' | 'active' | 'processing' | 'speaking' => {
    if (playbackState === PlaybackState.PLAYING) return 'speaking';
    if (micState === MicrophoneState.PROCESSING) return 'processing';
    if (micState === MicrophoneState.ACTIVE) return 'active';
    return 'inactive';
  };

  return (
    <div className="flex flex-col min-h-screen bg-gradient-to-br from-blue-50 to-indigo-100 dark:from-gray-900 dark:to-gray-800">
      {/* Header */}
      <header className="bg-white dark:bg-gray-800 shadow-sm">
        <div className="max-w-7xl mx-auto px-4 py-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
                AI Tutor
              </h1>
              <p className="text-sm text-gray-500 dark:text-gray-400">
                Multimodal Learning Assistant
              </p>
            </div>
            
            {/* Connection status */}
            <div className="flex items-center gap-2">
              <div className={`w-2 h-2 rounded-full ${
                connectionState === ConnectionState.CONNECTED ? 'bg-green-500' : 
                connectionState === ConnectionState.CONNECTING ? 'bg-yellow-500 animate-pulse' :
                connectionState === ConnectionState.RECONNECTING ? 'bg-orange-500 animate-pulse' :
                'bg-red-500'
              }`} />
              <span className="text-sm text-gray-600 dark:text-gray-400">
                {connectionState === ConnectionState.CONNECTED ? 'Connected' :
                 connectionState === ConnectionState.CONNECTING ? 'Connecting...' :
                 connectionState === ConnectionState.RECONNECTING ? 'Reconnecting...' :
                 'Disconnected'}
              </span>
            </div>
          </div>
        </div>
      </header>

      {/* Main content */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 py-8 sm:px-6 lg:px-8">
        {/* Domain selection */}
        <div className="mb-8 bg-white dark:bg-gray-800 rounded-lg shadow p-6">
          <h2 className="text-lg font-semibold mb-4 text-gray-900 dark:text-white">
            Select Learning Domain
          </h2>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {(['mathematics', 'language_learning', 'design', 'general'] as TeachingDomain[]).map((d) => {
              const domainLabels: Record<TeachingDomain, { title: string; icon: string }> = {
                mathematics: { title: 'Mathematics', icon: '📐' },
                language_learning: { title: 'Language Learning', icon: '🗣️' },
                design: { title: 'Design', icon: '🎨' },
                general: { title: 'General', icon: '📚' },
              };
              
              const { title, icon } = domainLabels[d];
              
              return (
                <button
                  key={d}
                  onClick={() => handleDomainChange(d)}
                  className={`px-4 py-3 rounded-lg font-medium transition-colors ${
                    domain === d
                      ? 'bg-blue-600 text-white'
                      : 'bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600'
                  }`}
                >
                  <span className="mr-2">{icon}</span>
                  {title}
                </button>
              );
            })}
          </div>
        </div>

        {/* Language options, only meaningful for the language domain */}
        {domain === 'language_learning' && (
          <div className="mb-8 bg-white dark:bg-gray-800 rounded-lg shadow p-6">
            <h2 className="text-lg font-semibold mb-4 text-gray-900 dark:text-white">
              Practice Language
            </h2>

            <div className="flex flex-wrap gap-3 mb-6">
              {(Object.keys(LANGUAGE_LABELS) as TargetLanguage[]).map((code) => (
                <button
                  key={code}
                  onClick={() => handleLanguageChange(code)}
                  aria-pressed={targetLanguage === code}
                  className={`px-4 py-2 rounded-lg font-medium transition-colors ${
                    targetLanguage === code
                      ? 'bg-blue-600 text-white'
                      : 'bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600'
                  }`}
                >
                  {LANGUAGE_LABELS[code]}
                </button>
              ))}
            </div>

            <label
              htmlFor="proficiency"
              className="block text-sm font-medium mb-2 text-gray-700 dark:text-gray-300"
            >
              Your level (CEFR)
            </label>
            <select
              id="proficiency"
              value={proficiency}
              onChange={(e) => handleProficiencyChange(e.target.value as ProficiencyLevel)}
              className="px-4 py-2 rounded-lg bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300"
            >
              {PROFICIENCY_LEVELS.map((level) => (
                <option key={level} value={level}>
                  {level}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Visual indicator */}
        <div className="mb-8 bg-white dark:bg-gray-800 rounded-lg shadow p-6">
          <VisualIndicator state={getIndicatorState()} />
        </div>

        {/* Messages */}
        {errorMessage && (
          <div className="mb-4 bg-red-100 dark:bg-red-900 border border-red-400 dark:border-red-600 text-red-700 dark:text-red-200 px-4 py-3 rounded">
            {errorMessage}
          </div>
        )}
        
        {infoMessage && (
          <div className="mb-4 bg-blue-100 dark:bg-blue-900 border border-blue-400 dark:border-blue-600 text-blue-700 dark:text-blue-200 px-4 py-3 rounded">
            {infoMessage}
          </div>
        )}

        {/* Control buttons */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {/* Audio controls */}
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-6">
            <h3 className="text-lg font-semibold mb-4 text-gray-900 dark:text-white">
              Audio Controls
            </h3>
            
            <div className="space-y-4">
              {/* Microphone button */}
              <button
                onMouseDown={handleMicPress}
                onMouseUp={handleMicRelease}
                onTouchStart={handleMicPress}
                onTouchEnd={handleMicRelease}
                disabled={connectionState !== ConnectionState.CONNECTED}
                className={`w-full py-4 rounded-lg font-semibold text-white transition-colors ${
                  micState === MicrophoneState.ACTIVE
                    ? 'bg-red-600 hover:bg-red-700'
                    : 'bg-blue-600 hover:bg-blue-700 disabled:bg-gray-400'
                }`}
              >
                {audioMode === AudioInputMode.PUSH_TO_TALK ? (
                  micState === MicrophoneState.ACTIVE ? '🎤 Release to Send' : '🎤 Press to Talk'
                ) : (
                  micState === MicrophoneState.ACTIVE ? '🎤 Recording...' : '🎤 Continuous Mode'
                )}
              </button>

              {/* Mode toggle */}
              <button
                onClick={handleModeToggle}
                className="w-full py-2 rounded-lg font-medium bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600"
              >
                Switch to {audioMode === AudioInputMode.PUSH_TO_TALK ? 'Continuous' : 'Push-to-Talk'}
              </button>

              {/* Mute button */}
              <button
                onClick={handleMuteToggle}
                className={`w-full py-2 rounded-lg font-medium ${
                  isMuted
                    ? 'bg-red-200 dark:bg-red-900 text-red-700 dark:text-red-200'
                    : 'bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300'
                } hover:opacity-80`}
              >
                {isMuted ? '🔇 Unmute' : '🔊 Mute'}
              </button>
            </div>
          </div>

          {/* Screen capture controls */}
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-6">
            <h3 className="text-lg font-semibold mb-4 text-gray-900 dark:text-white">
              Visual Context
            </h3>
            
            <div className="space-y-4">
              {/* Show This button */}
              <button
                onClick={handleScreenCapture}
                disabled={
                  connectionState !== ConnectionState.CONNECTED ||
                  visualConsent === 'denied' ||
                  !screenCaptureRef.current?.canCapture()
                }
                className="w-full py-4 rounded-lg font-semibold text-white bg-green-600 hover:bg-green-700 disabled:bg-gray-400 transition-colors"
              >
                📸 Show This
              </button>

              <p className="text-sm text-gray-600 dark:text-gray-400">
                {visualConsent === 'denied'
                  ? 'Screen sharing is off. You can turn it back on below.'
                  : "Capture your screen to share what you're working on with the tutor"}
              </p>

              {visualConsent === 'denied' && (
                <button
                  onClick={() => setShowPrivacyNotice(true)}
                  className="text-sm underline text-blue-600 dark:text-blue-400"
                >
                  Review screen sharing settings
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Session controls */}
        <div className="mt-6 bg-white dark:bg-gray-800 rounded-lg shadow p-6">
          <h3 className="text-lg font-semibold mb-4 text-gray-900 dark:text-white">
            Session Management
          </h3>
          
          {!showResetConfirm ? (
            <button
              onClick={() => setShowResetConfirm(true)}
              className="px-6 py-2 rounded-lg font-medium bg-orange-600 text-white hover:bg-orange-700"
            >
              Reset Session
            </button>
          ) : (
            <div className="flex gap-3">
              <button
                onClick={handleResetConfirm}
                className="px-6 py-2 rounded-lg font-medium bg-red-600 text-white hover:bg-red-700"
              >
                Confirm Reset
              </button>
              <button
                onClick={() => setShowResetConfirm(false)}
                className="px-6 py-2 rounded-lg font-medium bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600"
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      </main>

      {/* Privacy notice shown before the first screen capture (Req 13.7, 13.8) */}
      {showPrivacyNotice && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="privacy-notice-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
        >
          <div className="max-w-lg w-full bg-white dark:bg-gray-800 rounded-lg shadow-xl p-6">
            <h2
              id="privacy-notice-title"
              className="text-lg font-semibold mb-3 text-gray-900 dark:text-white"
            >
              Before sharing your screen
            </h2>

            <ul className="space-y-2 text-sm text-gray-700 dark:text-gray-300 mb-6 list-disc list-inside">
              <li>Screenshots are only taken when you press “Show This”.</li>
              <li>
                Each image is sent to the tutor&apos;s vision service for analysis and
                is never written to disk.
              </li>
              <li>Images are held in memory for under a minute, then deleted.</li>
              <li>
                If you decline, audio tutoring keeps working and no screenshots are
                ever taken.
              </li>
            </ul>

            <div className="flex gap-3 justify-end">
              <button
                onClick={() => recordVisualConsent(false)}
                className="px-6 py-2 rounded-lg font-medium bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600"
              >
                Not now
              </button>
              <button
                onClick={() => recordVisualConsent(true)}
                className="px-6 py-2 rounded-lg font-medium bg-blue-600 text-white hover:bg-blue-700"
              >
                Allow screen sharing
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Footer */}
      <footer className="bg-white dark:bg-gray-800 shadow-sm mt-8">
        <div className="max-w-7xl mx-auto px-4 py-4 sm:px-6 lg:px-8 text-center text-sm text-gray-500 dark:text-gray-400">
          Session ID: {sessionId}
        </div>
      </footer>
    </div>
  );
}
