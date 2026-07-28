/**
 * Integration tests for the tutoring session.
 *
 * The session behaves like a call: the microphone stays open, a shared screen
 * stays shared, and talking over the tutor cuts the answer off. These are the
 * contracts that make that true.
 *
 * Requirements: 1.1, 1.2, 2.5, 3.1, 6.3, 11.x, 12.1, 12.6, 13.7, 13.8
 */

import { render, screen, fireEvent, act, within } from '@testing-library/react';
import '@testing-library/jest-dom';
import TutorPage from './page';

let audioInput: any;
let audioInputEvents: any;
let audioOutput: any;
let audioOutputEvents: any;
let screenShare: any;
let screenShareEvents: any;
let browserVoice: any;
let browserVoiceEvents: any;
let wsClient: any;
let wsEvents: any;

const SCREEN_FRAME = new Blob(['frame'], { type: 'image/jpeg' });

jest.mock('@/lib/audio-input-handler', () => ({
  createAudioInputHandler: jest.fn((_config, events) => {
    audioInputEvents = events;
    audioInput = {
      initialize: jest.fn().mockResolvedValue(undefined),
      startContinuous: jest.fn().mockResolvedValue(undefined),
      stopContinuous: jest.fn(),
      startRecording: jest.fn().mockResolvedValue(undefined),
      stopRecording: jest.fn(),
      setVadThreshold: jest.fn(),
      isContinuousActive: jest.fn().mockReturnValue(true),
      getState: jest.fn().mockReturnValue('inactive'),
      dispose: jest.fn(),
    };
    return audioInput;
  }),
  AudioInputMode: { PUSH_TO_TALK: 'push-to-talk', CONTINUOUS: 'continuous' },
  MicrophoneState: {
    INACTIVE: 'inactive',
    ACTIVATING: 'activating',
    ACTIVE: 'active',
    PROCESSING: 'processing',
    ERROR: 'error',
  },
}));

jest.mock('@/lib/audio-output-handler', () => ({
  createAudioOutputHandler: jest.fn((_config, events) => {
    audioOutputEvents = events;
    audioOutput = {
      enqueueAudio: jest.fn(),
      stop: jest.fn(),
      mute: jest.fn(),
      unmute: jest.fn(),
      isPlaying: jest.fn().mockReturnValue(false),
      getState: jest.fn().mockReturnValue('idle'),
      dispose: jest.fn(),
    };
    return audioOutput;
  }),
  PlaybackState: {
    IDLE: 'idle',
    BUFFERING: 'buffering',
    PLAYING: 'playing',
    PAUSED: 'paused',
    STOPPED: 'stopped',
    ERROR: 'error',
  },
}));

jest.mock('@/lib/browser-voice', () => ({
  createBrowserVoice: jest.fn((events) => {
    browserVoiceEvents = events;
    let talking = false;
    browserVoice = {
      isSupported: jest.fn().mockReturnValue(true),
      isSpeaking: jest.fn(() => talking),
      speak: jest.fn(() => {
        talking = true;
        events.onStart?.();
      }),
      cancel: jest.fn(() => {
        talking = false;
      }),
    };
    return browserVoice;
  }),
}));

jest.mock('@/lib/screen-share', () => ({
  createScreenShare: jest.fn((_options, events) => {
    screenShareEvents = events;

    // A live stream, not a stored preference, is what makes a turn carry a
    // picture, so the double has to actually track whether it is sharing
    let live = false;

    screenShare = {
      start: jest.fn(async () => {
        live = true;
        const stream = { id: 'screen' } as unknown as MediaStream;
        events.onStart?.(stream);
        return stream;
      }),
      stop: jest.fn(() => {
        live = false;
        events.onStop?.('app');
      }),
      grabFrame: jest.fn().mockResolvedValue(SCREEN_FRAME),
      isSharing: jest.fn(() => live),
      getStream: jest.fn().mockReturnValue(null),
      dispose: jest.fn(),
    };
    return screenShare;
  }),
}));

jest.mock('@/lib/websocket-client', () => ({
  createWebSocketClient: jest.fn((_config, events) => {
    wsEvents = events;
    wsClient = {
      connect: jest.fn(() => {
        setTimeout(() => events.onConnectionStateChange?.('connected'), 10);
      }),
      disconnect: jest.fn(),
      sendMessage: jest.fn(),
      sendBinary: jest.fn(),
      sendText: jest.fn(),
      sendControl: jest.fn(),
      sendAudioVisual: jest.fn().mockResolvedValue(undefined),
      isConnected: jest.fn().mockReturnValue(true),
      getState: jest.fn().mockReturnValue('connected'),
    };
    return wsClient;
  }),
  ConnectionState: {
    CONNECTING: 'connecting',
    CONNECTED: 'connected',
    DISCONNECTED: 'disconnected',
    RECONNECTING: 'reconnecting',
  },
  MessageType: {
    AUDIO_CHUNK: 'audio_chunk',
    TRANSCRIPTION: 'transcription',
    IMAGE_CAPTURE: 'image_capture',
    TEXT_RESPONSE: 'text_response',
    AUDIO_RESPONSE: 'audio_response',
    ERROR: 'error',
    CONTROL: 'control',
    INFO: 'info',
    AUDIO_VISUAL: 'audio_visual',
    AUDIO_COMPLETE: 'audio_complete',
  },
}));

/** Let the mocked socket report a connection */
const connect = () => {
  act(() => {
    jest.advanceTimersByTime(50);
  });
};

/** Join the session, which is what opens the microphone */
const join = async () => {
  connect();
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Empezar la sesión' }));
  });
};

/** The user said something and the recorder handed the utterance over */
const speak = async (utterance = new Blob(['an utterance'])) => {
  await act(async () => {
    audioInputEvents.onSpeechStart();
    audioInputEvents.onUtterance(utterance, 2200);
  });
};

const tutorStartsSpeaking = () => {
  audioOutput.isPlaying.mockReturnValue(true);
  act(() => {
    audioOutputEvents.onStateChange('playing');
  });
};

const openPanel = () => {
  fireEvent.click(screen.getByRole('button', { name: 'Mostrar la conversación' }));
};

/**
 * The stage shows the latest line as a caption as well, so transcript
 * assertions are scoped to the panel to keep them about the transcript.
 */
const transcript = () => within(screen.getByRole('complementary'));

describe('Tutoring session', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.useFakeTimers();
    // The privacy decision is remembered across sessions, so each test starts
    // from a clean slate
    window.localStorage.clear();
  });

  afterEach(() => {
    // Timers left over from a toast still update state when they fire
    act(() => {
      jest.runOnlyPendingTimers();
    });
    jest.useRealTimers();
  });

  describe('Joining', () => {
    it('waits behind a join gate until the socket is up', () => {
      render(<TutorPage />);

      expect(
        screen.getByRole('button', { name: /Conectando con Tino/ })
      ).toBeDisabled();
      expect(audioInput.startContinuous).not.toHaveBeenCalled();
    });

    it('opens the microphone and leaves it open', async () => {
      render(<TutorPage />);
      await join();

      expect(audioInput.startContinuous).toHaveBeenCalledTimes(1);
      expect(screen.getByRole('button', { name: 'Apagar el micrófono' })).toBeInTheDocument();
      expect(screen.getByTestId('activity-status')).toHaveTextContent('Escuchando');
    });

    it('closes the microphone when the user mutes it', async () => {
      render(<TutorPage />);
      await join();

      fireEvent.click(screen.getByRole('button', { name: 'Apagar el micrófono' }));

      expect(audioInput.stopContinuous).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId('activity-status')).toHaveTextContent('Micrófono apagado');
    });
  });

  describe('Sending a turn', () => {
    it('sends the utterance on its own when no screen is shared', async () => {
      render(<TutorPage />);
      await join();
      const utterance = new Blob(['an utterance']);
      await speak(utterance);

      expect(wsClient.sendBinary).toHaveBeenCalledWith(utterance);
      expect(wsClient.sendAudioVisual).not.toHaveBeenCalled();
    });

    it('ignores a burst too short to be a question', async () => {
      render(<TutorPage />);
      await join();

      await act(async () => {
        audioInputEvents.onUtterance(new Blob(['tick']), 120);
      });

      expect(wsClient.sendBinary).not.toHaveBeenCalled();
    });

    /**
     * The screen is shared once and stays shared, so a follow-up question
     * about the same screen must carry a fresh frame without asking again.
     */
    it('attaches the screen as it looks right now to every spoken turn', async () => {
      window.localStorage.setItem('ai-tutor:visual-consent', 'granted');

      render(<TutorPage />);
      await join();

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });

      await speak();
      await speak();

      expect(screenShare.grabFrame).toHaveBeenCalledTimes(2);
      expect(wsClient.sendAudioVisual).toHaveBeenCalledTimes(2);
      expect(wsClient.sendAudioVisual).toHaveBeenLastCalledWith(
        expect.any(Blob),
        SCREEN_FRAME
      );
      expect(wsClient.sendBinary).not.toHaveBeenCalled();
    });

    /**
     * The consent answer is remembered in localStorage. Gating the picture on
     * that instead of on a live stream meant a stale "not now" from an earlier
     * visit silently dropped every frame while the user was, visibly, sharing
     * — and the tutor replied that it cannot see screens.
     */
    it('attaches the screen even if an old visit had declined', async () => {
      window.localStorage.setItem('ai-tutor:visual-consent', 'denied');

      render(<TutorPage />);
      await join();

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir mi pantalla' }));
      });

      await speak();

      expect(wsClient.sendAudioVisual).toHaveBeenCalledTimes(1);
      expect(wsClient.sendBinary).not.toHaveBeenCalled();
    });

    it('goes back to audio only once sharing stops', async () => {
      window.localStorage.setItem('ai-tutor:visual-consent', 'granted');

      render(<TutorPage />);
      await join();

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });
      await act(async () => {
        fireEvent.click(
          screen.getByRole('button', { name: 'Dejar de compartir tu pantalla' })
        );
      });

      await speak();

      expect(wsClient.sendAudioVisual).not.toHaveBeenCalled();
      expect(wsClient.sendBinary).toHaveBeenCalledTimes(1);
    });

    it('sends a typed question and shows it straight away', async () => {
      render(<TutorPage />);
      await join();
      openPanel();

      fireEvent.change(screen.getByLabelText('Escribe tu pregunta'), {
        target: { value: 'What is a derivative?' },
      });
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Enviar pregunta' }));
      });

      expect(wsClient.sendText).toHaveBeenCalledWith('What is a derivative?');
      expect(transcript().getByText('What is a derivative?')).toBeInTheDocument();
    });
  });

  describe('Interrupting the tutor', () => {
    it('stops the reply the moment the user starts talking', async () => {
      render(<TutorPage />);
      await join();
      tutorStartsSpeaking();

      await act(async () => {
        audioInputEvents.onSpeechStart();
      });

      expect(audioOutput.stop).toHaveBeenCalledTimes(1);
    });

    /**
     * The backend keeps streaming the answer it already committed to. Playing
     * what arrives after an interruption would resume the sentence the user
     * just talked over.
     */
    it('throws away the rest of an interrupted reply', async () => {
      render(<TutorPage />);
      await join();
      tutorStartsSpeaking();

      await act(async () => {
        audioInputEvents.onSpeechStart();
      });

      act(() => {
        wsEvents.onAudioChunk(new ArrayBuffer(8));
        wsEvents.onAudioComplete();
      });

      expect(audioOutput.enqueueAudio).not.toHaveBeenCalled();
    });

    it('plays a reply that was allowed to finish', async () => {
      render(<TutorPage />);
      await join();

      act(() => {
        wsEvents.onAudioChunk(new ArrayBuffer(8));
        wsEvents.onAudioComplete();
      });

      expect(audioOutput.enqueueAudio).toHaveBeenCalledTimes(1);
    });

    /**
     * A reply is only enqueued once every chunk has arrived, so interruptions
     * always land after `audio_complete`. The flag that drops the rest of an
     * interrupted reply therefore has no completion left to reset it, and used
     * to swallow every answer that came after the first interruption.
     */
    it('plays the answer to the question that interrupted', async () => {
      render(<TutorPage />);
      await join();

      act(() => {
        wsEvents.onAudioChunk(new ArrayBuffer(8));
        wsEvents.onAudioComplete();
      });
      tutorStartsSpeaking();

      await speak();

      act(() => {
        wsEvents.onAudioChunk(new ArrayBuffer(8));
        wsEvents.onAudioComplete();
      });

      expect(audioOutput.enqueueAudio).toHaveBeenCalledTimes(2);
    });

    it('marks the interrupted line in the transcript', async () => {
      render(<TutorPage />);
      await join();
      openPanel();

      act(() => {
        wsEvents.onInfo({ message: 'Generating audio response...', text: 'Una derivada es…' });
      });
      tutorStartsSpeaking();

      await act(async () => {
        audioInputEvents.onSpeechStart();
      });

      expect(screen.getByText(/lo interrumpiste/i)).toBeInTheDocument();
    });

    /**
     * The tutor's own voice leaks into an open microphone. Interrupting has to
     * clear a higher bar than starting a turn in silence, or the tutor cuts
     * itself off.
     */
    it('raises the bar for speech while the tutor is talking', async () => {
      render(<TutorPage />);
      await join();

      audioInput.setVadThreshold.mockClear();
      tutorStartsSpeaking();

      expect(audioInput.setVadThreshold).toHaveBeenCalledWith(-28);

      act(() => {
        audioOutputEvents.onStateChange('idle');
      });

      expect(audioInput.setVadThreshold).toHaveBeenLastCalledWith(-50);
    });
  });

  describe('Your own tile', () => {
    it('lights up while the microphone is hearing you', async () => {
      render(<TutorPage />);
      await join();

      const tile = () => screen.getByTestId('self-tile');
      expect(tile()).toHaveAttribute('data-state', 'open');

      act(() => {
        audioInputEvents.onLevel(-12, true);
      });
      expect(tile()).toHaveAttribute('data-state', 'speaking');

      act(() => {
        audioInputEvents.onLevel(-52, false);
      });
      expect(tile()).toHaveAttribute('data-state', 'open');
    });

    it('goes dark when the microphone is off', async () => {
      render(<TutorPage />);
      await join();

      act(() => {
        audioInputEvents.onLevel(-12, true);
      });

      fireEvent.click(screen.getByRole('button', { name: 'Apagar el micrófono' }));

      expect(screen.getByTestId('self-tile')).toHaveAttribute('data-state', 'off');
    });

    /** The level meter stops with the recording; a lit tile must not stick */
    it('stops showing you as talking once the turn is sent', async () => {
      render(<TutorPage />);
      await join();

      act(() => {
        audioInputEvents.onLevel(-12, true);
      });
      await speak();

      expect(screen.getByTestId('self-tile')).toHaveAttribute('data-state', 'open');
    });
  });

  describe('Transcript', () => {
    it('shows both sides of the conversation', async () => {
      render(<TutorPage />);
      await join();
      openPanel();

      act(() => {
        wsEvents.onMessage({ type: 'transcription', payload: 'How do I factor this?' });
        wsEvents.onInfo({ message: 'Generating audio response...', text: 'Start with the roots.' });
      });

      expect(transcript().getByText('How do I factor this?')).toBeInTheDocument();
      expect(transcript().getByText('Start with the roots.')).toBeInTheDocument();
    });

    /**
     * Requirement 2.9: speech can fail while the answer itself is fine, and
     * losing the answer with it is the worst of both.
     */
    it('keeps the answer when speech synthesis fails', async () => {
      render(<TutorPage />);
      await join();
      openPanel();

      act(() => {
        wsEvents.onError({
          module: 'audio_output_processor',
          error_type: 'tts_failure',
          message: 'Speech synthesis failed.',
          text_fallback: 'The derivative is the rate of change.',
        });
      });

      expect(
        transcript().getByText('The derivative is the rate of change.')
      ).toBeInTheDocument();
    });

    /**
     * The synthesis service runs on somebody else's quota, and a quota runs
     * out mid-demo. A product you talk to must not answer in silence.
     */
    it('says the answer with the browser voice when the service cannot', async () => {
      render(<TutorPage />);
      await join();

      act(() => {
        wsEvents.onError({
          module: 'audio_output_processor',
          error_type: 'tts_failure',
          message: 'Speech synthesis failed.',
          text_fallback: 'Empieza por factorizar.',
        });
      });

      expect(browserVoice.speak).toHaveBeenCalledWith('Empieza por factorizar.', 'es');
      expect(screen.getByTestId('activity-status')).toHaveTextContent('Hablando');
    });

    it('can be interrupted while the browser voice is talking', async () => {
      render(<TutorPage />);
      await join();

      act(() => {
        wsEvents.onError({
          module: 'audio_output_processor',
          error_type: 'tts_failure',
          message: 'Speech synthesis failed.',
          text_fallback: 'Empieza por factorizar.',
        });
      });

      await act(async () => {
        audioInputEvents.onSpeechStart();
      });

      expect(browserVoice.cancel).toHaveBeenCalled();
    });

    it('stays quiet when the tutor is muted', async () => {
      render(<TutorPage />);
      await join();

      fireEvent.click(screen.getByRole('button', { name: 'Silenciar a Tino' }));

      act(() => {
        wsEvents.onError({
          module: 'audio_output_processor',
          error_type: 'tts_failure',
          message: 'Speech synthesis failed.',
          text_fallback: 'Empieza por factorizar.',
        });
      });

      expect(browserVoice.speak).not.toHaveBeenCalled();
    });
  });

  describe('Screen sharing consent', () => {
    it('asks before the first frame ever leaves the browser', async () => {
      render(<TutorPage />);
      await join();

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });

      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screenShare.start).not.toHaveBeenCalled();
    });

    it('starts sharing and tells the backend once the user accepts', async () => {
      render(<TutorPage />);
      await join();

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir mi pantalla' }));
      });

      expect(screenShare.start).toHaveBeenCalled();
      expect(wsClient.sendControl).toHaveBeenCalledWith('set_visual_consent', {
        granted: true,
      });
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(
        screen.getByRole('button', { name: 'Dejar de compartir tu pantalla' })
      ).toBeInTheDocument();
    });

    it('keeps sharing off when the user declines', async () => {
      render(<TutorPage />);
      await join();

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Ahora no' }));
      });

      expect(screenShare.start).not.toHaveBeenCalled();
      expect(wsClient.sendControl).toHaveBeenCalledWith('set_visual_consent', {
        granted: false,
      });
    });

    it('does not ask again once the answer is remembered', async () => {
      window.localStorage.setItem('ai-tutor:visual-consent', 'granted');

      render(<TutorPage />);
      await join();

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });

      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(screenShare.start).toHaveBeenCalled();
    });

    /**
     * The browser's own stop-sharing bar ends the stream without telling the
     * page, which used to leave the UI claiming to share a screen that was
     * already gone.
     */
    it('follows the browser when sharing is stopped from outside the app', async () => {
      window.localStorage.setItem('ai-tutor:visual-consent', 'granted');

      render(<TutorPage />);
      await join();
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Compartir tu pantalla' }));
      });

      act(() => {
        screenShareEvents.onStop('browser');
      });

      expect(
        screen.getByRole('button', { name: 'Compartir tu pantalla' })
      ).toBeInTheDocument();
    });
  });

  describe('Session settings', () => {
    it('sends the domain change without resetting the conversation', async () => {
      render(<TutorPage />);
      await join();
      openPanel();

      fireEvent.click(screen.getByRole('button', { name: 'Sesión' }));
      fireEvent.click(screen.getByRole('button', { name: /Matemáticas/ }));

      expect(wsClient.sendControl).toHaveBeenCalledWith('change_domain', {
        domain: 'mathematics',
      });
      expect(
        wsClient.sendControl.mock.calls.filter((call: any[]) => call[0] === 'reset')
      ).toHaveLength(0);
    });

    it('offers the practice language only for the language domain', async () => {
      render(<TutorPage />);
      await join();
      openPanel();
      fireEvent.click(screen.getByRole('button', { name: 'Sesión' }));

      expect(screen.queryByRole('button', { name: 'Français' })).not.toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /Idiomas/ }));
      fireEvent.click(screen.getByRole('button', { name: 'Français' }));

      expect(wsClient.sendControl).toHaveBeenLastCalledWith('set_language', {
        language: 'fr',
        proficiency_level: 'B1',
      });
    });

    it('confirms before starting over, then clears the transcript', async () => {
      render(<TutorPage />);
      await join();
      openPanel();

      act(() => {
        wsEvents.onMessage({ type: 'transcription', payload: 'Something I said' });
      });
      expect(transcript().getByText('Something I said')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: 'Empezar la conversación de nuevo' }));
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Empezar de nuevo' }));
      });

      expect(wsClient.sendControl).toHaveBeenCalledWith('reset');
      expect(screen.queryByText('Something I said')).not.toBeInTheDocument();
    });
  });
});

