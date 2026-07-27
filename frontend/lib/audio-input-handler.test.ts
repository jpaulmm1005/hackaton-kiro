/**
 * Unit tests for AudioInputHandler
 * 
 * Test coverage:
 * - Microphone activation and permission handling
 * - Voice Activity Detection (VAD) with threshold and timeout
 * - Audio chunking (500ms intervals)
 * - Push-to-talk and continuous listening modes
 * 
 * Requirements: 1.1, 1.2, 1.8, 11.1, 11.14, 11.15, 11.16
 */

import {
  AudioInputHandler,
  AudioInputMode,
  MicrophoneState,
  AudioInputConfig,
  AudioInputEvents,
  AudioInputError,
  createAudioInputHandler,
} from './audio-input-handler';

// Mock browser APIs
class MockMediaStream {
  private tracks: MockMediaStreamTrack[] = [];

  constructor() {
    this.tracks = [new MockMediaStreamTrack()];
  }

  getTracks() {
    return this.tracks;
  }

  getAudioTracks() {
    return this.tracks;
  }
}

class MockMediaStreamTrack {
  kind = 'audio';
  enabled = true;
  stopped = false;

  stop() {
    this.stopped = true;
    this.enabled = false;
  }
}

class MockMediaRecorder {
  static isTypeSupported = jest.fn((type: string) => type === 'audio/webm;codecs=opus');

  state: 'inactive' | 'recording' | 'paused' = 'inactive';
  ondataavailable: ((event: any) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: ((error: any) => void) | null = null;

  constructor(public stream: MediaStream, public options?: any) {}

  start(timeslice?: number) {
    this.state = 'recording';
  }

  stop() {
    this.state = 'inactive';
    if (this.onstop) {
      this.onstop();
    }
  }

  pause() {
    this.state = 'paused';
  }

  resume() {
    this.state = 'recording';
  }

  requestData() {
    if (this.ondataavailable) {
      this.ondataavailable({ data: new Blob(['mock audio data'], { type: 'audio/webm' }) });
    }
  }
}

class MockAudioContext {
  state: 'running' | 'suspended' | 'closed' = 'running';
  sampleRate = 16000;

  createAnalyser() {
    return new MockAnalyserNode();
  }

  createMediaStreamSource(stream: MediaStream) {
    return new MockMediaStreamAudioSourceNode();
  }

  async close() {
    this.state = 'closed';
  }
}

class MockAnalyserNode {
  fftSize = 2048;
  frequencyBinCount = 1024;
  smoothingTimeConstant = 0.8;

  connect(destination: any) {}
  disconnect() {}

  getByteFrequencyData(array: Uint8Array) {
    // Simulate audio data
    for (let i = 0; i < array.length; i++) {
      array[i] = Math.floor(Math.random() * 128); // Simulate moderate audio level
    }
  }
}

class MockMediaStreamAudioSourceNode {
  connect(destination: any) {}
  disconnect() {}
}

// Setup global mocks
const mockGetUserMedia = jest.fn();
let originalMediaDevices: any;

beforeAll(() => {
  // Save original mediaDevices
  originalMediaDevices = navigator.mediaDevices;
  
  // Mock MediaRecorder
  (global as any).MediaRecorder = MockMediaRecorder;

  // Mock AudioContext
  (global as any).AudioContext = MockAudioContext;
  (global as any).webkitAudioContext = MockAudioContext;
});

beforeEach(() => {
  jest.clearAllMocks();
  jest.useFakeTimers();
  mockGetUserMedia.mockResolvedValue(new MockMediaStream());
  
  // Mock navigator.mediaDevices before each test
  Object.defineProperty(global.navigator, 'mediaDevices', {
    writable: true,
    configurable: true,
    value: {
      getUserMedia: mockGetUserMedia,
    },
  });
});

afterEach(() => {
  jest.runOnlyPendingTimers();
  jest.useRealTimers();
  
  // Restore navigator.mediaDevices
  Object.defineProperty(global.navigator, 'mediaDevices', {
    writable: true,
    configurable: true,
    value: originalMediaDevices,
  });
});

describe('AudioInputHandler', () => {
  describe('Initialization', () => {
    /**
     * Test microphone activation timing
     * Requirement: 11.1 - Microphone activates within 200ms of button press
     */
    it('should activate microphone within 200ms', async () => {
      const handler = new AudioInputHandler({ debug: false });
      
      const startTime = Date.now();
      await handler.initialize();
      const endTime = Date.now();
      
      const activationTime = endTime - startTime;
      expect(activationTime).toBeLessThan(200);
      expect(mockGetUserMedia).toHaveBeenCalledWith({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      
      handler.dispose();
    });

    /**
     * Test microphone permission denial handling
     * Requirement: 1.1 - Handle microphone permission errors
     */
    it('should handle permission denied error', async () => {
      const onError = jest.fn();
      const onPermissionDenied = jest.fn();
      
      const handler = new AudioInputHandler(
        { debug: false },
        { onError, onPermissionDenied }
      );
      
      const permissionError = new Error('Permission denied');
      permissionError.name = 'NotAllowedError';
      mockGetUserMedia.mockRejectedValue(permissionError);
      
      await expect(handler.initialize()).rejects.toThrow();
      
      expect(onError).toHaveBeenCalledWith(
        expect.objectContaining({
          type: 'permission',
          message: 'Microphone permission denied',
        })
      );
      expect(onPermissionDenied).toHaveBeenCalled();
      expect(handler.getState()).toBe(MicrophoneState.ERROR);
      
      handler.dispose();
    });

    /**
     * Test device not found error handling
     * Requirement: 1.1 - Handle device errors
     */
    it('should handle device not found error', async () => {
      const onError = jest.fn();
      
      const handler = new AudioInputHandler({ debug: false }, { onError });
      
      const deviceError = new Error('No device found');
      deviceError.name = 'NotFoundError';
      mockGetUserMedia.mockRejectedValue(deviceError);
      
      await expect(handler.initialize()).rejects.toThrow();
      
      expect(onError).toHaveBeenCalledWith(
        expect.objectContaining({
          type: 'device_not_found',
          message: 'No microphone device found',
        })
      );
      expect(handler.getState()).toBe(MicrophoneState.ERROR);
      
      handler.dispose();
    });

    /**
     * Test browser support check
     */
    it('should handle unsupported browser', async () => {
      const onError = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onError });
      
      // Temporarily remove getUserMedia
      Object.defineProperty(global.navigator, 'mediaDevices', {
        writable: true,
        configurable: true,
        value: undefined,
      });
      
      try {
        await handler.initialize();
        fail('Should have thrown an error');
      } catch (error) {
        expect(onError).toHaveBeenCalledWith(
          expect.objectContaining({
            type: 'not_supported',
            message: expect.stringContaining('not supported'),
          })
        );
      }
      
      handler.dispose();
    });
  });

  describe('Recording Control', () => {
    /**
     * Test basic recording start/stop
     * Requirement: 1.1 - Audio capture in 16kHz, 16-bit, mono format
     */
    it('should start and stop recording', async () => {
      const onStateChange = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onStateChange });
      
      await handler.initialize();
      await handler.startRecording();
      
      expect(handler.getState()).toBe(MicrophoneState.ACTIVE);
      expect(onStateChange).toHaveBeenCalledWith(MicrophoneState.ACTIVE);
      
      handler.stopRecording();
      
      expect(handler.getState()).toBe(MicrophoneState.INACTIVE);
      expect(onStateChange).toHaveBeenCalledWith(MicrophoneState.INACTIVE);
      
      handler.dispose();
    });

    /**
     * Test auto-initialization when starting recording
     */
    it('should auto-initialize if not initialized', async () => {
      const handler = new AudioInputHandler({ debug: false });
      
      await handler.startRecording();
      
      expect(mockGetUserMedia).toHaveBeenCalled();
      expect(handler.getState()).toBe(MicrophoneState.ACTIVE);
      
      handler.dispose();
    });

    /**
     * Test prevent duplicate recording
     */
    it('should not start recording if already recording', async () => {
      const handler = new AudioInputHandler({ debug: false });
      
      await handler.startRecording();
      const firstState = handler.getState();
      
      await handler.startRecording(); // Try to start again
      const secondState = handler.getState();
      
      expect(firstState).toBe(secondState);
      expect(firstState).toBe(MicrophoneState.ACTIVE);
      
      handler.dispose();
    });
  });

  describe('Audio Chunking', () => {
    /**
     * Test audio chunking at 500ms intervals
     * Requirement: 1.1 - Audio chunking every 500ms
     */
    it('should emit audio chunks at 500ms intervals', async () => {
      const onAudioChunk = jest.fn();
      const handler = new AudioInputHandler(
        { chunkInterval: 500, debug: false },
        { onAudioChunk }
      );
      
      await handler.startRecording();
      
      // Simulate MediaRecorder data available events
      const mockRecorder = (handler as any).mediaRecorder as MockMediaRecorder;
      
      // First chunk
      mockRecorder.requestData();
      expect(onAudioChunk).toHaveBeenCalledTimes(1);
      expect(onAudioChunk).toHaveBeenCalledWith(expect.any(Blob));
      
      // Second chunk
      mockRecorder.requestData();
      expect(onAudioChunk).toHaveBeenCalledTimes(2);
      
      handler.dispose();
    });

    /**
     * Test custom chunk interval
     */
    it('should support custom chunk intervals', async () => {
      const onAudioChunk = jest.fn();
      const customInterval = 250;
      
      const handler = new AudioInputHandler(
        { chunkInterval: customInterval, debug: false },
        { onAudioChunk }
      );
      
      await handler.startRecording();
      
      const mockRecorder = (handler as any).mediaRecorder as MockMediaRecorder;
      expect(mockRecorder.options?.mimeType).toBe('audio/webm;codecs=opus');
      
      handler.dispose();
    });
  });

  describe('Utterance Assembly', () => {
    /**
     * Regression: the handler used to push every encoder slice into
     * `audioChunks` and never read it, while the page sent each slice to the
     * backend on its own. Only the first slice carries the container header,
     * so none of them were decodable.
     * Requirement: 1.3
     */
    it('emits one blob containing every recorded slice', async () => {
      const onUtterance = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onUtterance });

      await handler.startRecording();

      const mockRecorder = (handler as any).mediaRecorder as MockMediaRecorder;
      mockRecorder.requestData();
      mockRecorder.requestData();
      mockRecorder.requestData();

      handler.stopRecording();

      expect(onUtterance).toHaveBeenCalledTimes(1);
      const [utterance] = onUtterance.mock.calls[0];
      expect(utterance).toBeInstanceOf(Blob);

      // Three slices of the same mock payload, concatenated
      const oneSlice = new Blob(['mock audio data']).size;
      expect(utterance.size).toBe(oneSlice * 3);

      handler.dispose();
    });

    it('reports how long the recording lasted', async () => {
      const onUtterance = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onUtterance });

      await handler.startRecording();
      (handler as any).mediaRecorder.requestData();
      handler.stopRecording();

      const [, durationMs] = onUtterance.mock.calls[0];
      expect(typeof durationMs).toBe('number');
      expect(durationMs).toBeGreaterThanOrEqual(0);

      handler.dispose();
    });

    it('returns the microphone to idle after handing the utterance over', async () => {
      const handler = new AudioInputHandler({ debug: false }, { onUtterance: jest.fn() });

      await handler.startRecording();
      (handler as any).mediaRecorder.requestData();
      handler.stopRecording();

      // Staying in PROCESSING would leave the visual indicator spinning
      expect(handler.getState()).toBe(MicrophoneState.INACTIVE);

      handler.dispose();
    });

    it('does not emit an utterance when nothing was captured', async () => {
      const onUtterance = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onUtterance });

      await handler.startRecording();
      handler.stopRecording();

      expect(onUtterance).not.toHaveBeenCalled();

      handler.dispose();
    });

    it('still reports individual slices for local UI', async () => {
      const onAudioChunk = jest.fn();
      const onUtterance = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onAudioChunk, onUtterance });

      await handler.startRecording();
      (handler as any).mediaRecorder.requestData();
      (handler as any).mediaRecorder.requestData();

      expect(onAudioChunk).toHaveBeenCalledTimes(2);
      expect(onUtterance).not.toHaveBeenCalled();

      handler.dispose();
    });

    it('starts a fresh buffer for the next utterance', async () => {
      const onUtterance = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onUtterance });

      await handler.startRecording();
      (handler as any).mediaRecorder.requestData();
      (handler as any).mediaRecorder.requestData();
      handler.stopRecording();

      await handler.startRecording();
      (handler as any).mediaRecorder.requestData();
      handler.stopRecording();

      const oneSlice = new Blob(['mock audio data']).size;
      expect(onUtterance.mock.calls[0][0].size).toBe(oneSlice * 2);
      expect(onUtterance.mock.calls[1][0].size).toBe(oneSlice);

      handler.dispose();
    });

    /**
     * Requirement 1.5: recording stops by itself at the maximum length so a
     * compressed stream never has to be cut server-side.
     */
    it('stops by itself at the maximum duration', async () => {
      jest.useFakeTimers();
      const onMaxDurationReached = jest.fn();
      const onUtterance = jest.fn();
      const handler = new AudioInputHandler(
        { maxRecordingDuration: 120000, debug: false },
        { onMaxDurationReached, onUtterance }
      );

      await handler.startRecording();
      (handler as any).mediaRecorder.requestData();

      jest.advanceTimersByTime(120001);

      expect(onMaxDurationReached).toHaveBeenCalled();
      expect(onUtterance).toHaveBeenCalledTimes(1);

      handler.dispose();
      jest.useRealTimers();
    });

    it('pins the encoder bitrate so the backend can estimate duration', async () => {
      const handler = new AudioInputHandler({ debug: false }, {});

      await handler.startRecording();

      const mockRecorder = (handler as any).mediaRecorder as MockMediaRecorder;
      expect(mockRecorder.options?.audioBitsPerSecond).toBe(32000);

      handler.dispose();
    });
  });

  describe('Voice Activity Detection (VAD)', () => {
    /**
     * Test VAD silence detection with threshold
     * Requirement: 1.2 - VAD with -40 dBFS threshold and 1.5s timeout
     */
    it('should detect silence below -40 dBFS threshold', async () => {
      const onSilenceDetected = jest.fn();
      const handler = new AudioInputHandler(
        { 
          vadThreshold: -40,
          silenceTimeout: 1500,
          mode: AudioInputMode.CONTINUOUS,
          debug: false,
        },
        { onSilenceDetected }
      );
      
      await handler.startRecording();
      
      // Mock analyser to return low audio levels (silence)
      const mockAnalyser = (handler as any).analyser as MockAnalyserNode;
      mockAnalyser.getByteFrequencyData = jest.fn((array: Uint8Array) => {
        // Fill with very low values (silence)
        array.fill(0);
      });
      
      // Advance time to trigger VAD checks
      jest.advanceTimersByTime(100); // First VAD check
      jest.advanceTimersByTime(1500); // Silence timeout
      
      expect(onSilenceDetected).toHaveBeenCalled();
      
      handler.dispose();
    });

    /**
     * Test VAD threshold configuration
     */
    it('should use custom VAD threshold', async () => {
      const customThreshold = -30;
      const handler = new AudioInputHandler({
        vadThreshold: customThreshold,
        mode: AudioInputMode.CONTINUOUS,
        debug: false,
      });
      
      await handler.startRecording();
      
      expect((handler as any).config.vadThreshold).toBe(customThreshold);
      
      handler.dispose();
    });

    /**
     * Test silence timeout is 1.5 seconds
     * Requirement: 1.2 - 1.5s silence timeout
     */
    it('should trigger silence callback after 1.5 seconds', async () => {
      const onSilenceDetected = jest.fn();
      const handler = new AudioInputHandler(
        {
          silenceTimeout: 1500,
          mode: AudioInputMode.CONTINUOUS,
          debug: false,
        },
        { onSilenceDetected }
      );
      
      await handler.startRecording();
      
      // Mock silence
      const mockAnalyser = (handler as any).analyser as MockAnalyserNode;
      mockAnalyser.getByteFrequencyData = jest.fn((array: Uint8Array) => {
        array.fill(0);
      });
      
      // Advance time by less than timeout
      jest.advanceTimersByTime(100); // Start VAD
      jest.advanceTimersByTime(1400);
      expect(onSilenceDetected).not.toHaveBeenCalled();
      
      // Advance to complete timeout
      jest.advanceTimersByTime(100);
      expect(onSilenceDetected).toHaveBeenCalled();
      
      handler.dispose();
    });

    /**
     * Test VAD reset when audio is detected
     */
    it('should reset silence timer when audio is detected', async () => {
      const onSilenceDetected = jest.fn();
      const handler = new AudioInputHandler(
        {
          vadThreshold: -40,
          silenceTimeout: 1500,
          mode: AudioInputMode.CONTINUOUS,
          debug: false,
        },
        { onSilenceDetected }
      );
      
      await handler.startRecording();
      
      const mockAnalyser = (handler as any).analyser as MockAnalyserNode;
      
      // Start with silence
      mockAnalyser.getByteFrequencyData = jest.fn((array: Uint8Array) => {
        array.fill(0);
      });
      jest.advanceTimersByTime(100); // Start VAD check
      jest.advanceTimersByTime(1000); // Wait but not timeout
      
      // Now simulate audio
      mockAnalyser.getByteFrequencyData = jest.fn((array: Uint8Array) => {
        array.fill(128); // High level
      });
      jest.advanceTimersByTime(100); // VAD check detects audio
      
      // Wait full timeout period from audio detection
      jest.advanceTimersByTime(1500);
      
      // Should not have triggered because timer was reset
      expect(onSilenceDetected).not.toHaveBeenCalled();
      
      handler.dispose();
    });
  });

  describe('Mode Switching', () => {
    /**
     * Test push-to-talk mode
     * Requirement: 11.14 - Push-to-talk mode support
     */
    it('should start in push-to-talk mode by default', () => {
      const handler = new AudioInputHandler({ debug: false });
      
      expect(handler.getMode()).toBe(AudioInputMode.PUSH_TO_TALK);
      
      handler.dispose();
    });

    /**
     * Test continuous listening mode activation
     * Requirement: 11.15 - Continuous mode activation
     */
    it('should switch to continuous mode and activate microphone', async () => {
      const handler = new AudioInputHandler({
        mode: AudioInputMode.PUSH_TO_TALK,
        debug: false,
      });
      
      await handler.startRecording();
      expect(handler.getMode()).toBe(AudioInputMode.PUSH_TO_TALK);
      
      handler.setMode(AudioInputMode.CONTINUOUS);
      expect(handler.getMode()).toBe(AudioInputMode.CONTINUOUS);
      
      handler.dispose();
    });

    /**
     * Test switching from continuous to push-to-talk mode
     * Requirement: 11.16 - Push-to-talk mode deactivation
     */
    it('should switch to push-to-talk and deactivate microphone', async () => {
      const handler = new AudioInputHandler({
        mode: AudioInputMode.CONTINUOUS,
        debug: false,
      });
      
      await handler.startRecording();
      expect(handler.getState()).toBe(MicrophoneState.ACTIVE);
      
      handler.setMode(AudioInputMode.PUSH_TO_TALK);
      
      expect(handler.getMode()).toBe(AudioInputMode.PUSH_TO_TALK);
      expect(handler.getState()).toBe(MicrophoneState.INACTIVE);
      
      handler.dispose();
    });

    /**
     * Test continuous mode timeout
     * Requirement: 1.8 - 60 minute inactivity timeout
     */
    it('should timeout after 60 minutes in continuous mode', async () => {
      const handler = new AudioInputHandler({
        mode: AudioInputMode.CONTINUOUS,
        continuousTimeout: 60 * 60 * 1000, // 60 minutes
        debug: false,
      });
      
      await handler.startRecording();
      expect(handler.getState()).toBe(MicrophoneState.ACTIVE);
      
      // Advance time by 60 minutes
      jest.advanceTimersByTime(60 * 60 * 1000);
      
      expect(handler.getState()).toBe(MicrophoneState.INACTIVE);
      
      handler.dispose();
    });

    /**
     * Test continuous mode doesn't timeout in push-to-talk
     */
    it('should not apply continuous timeout in push-to-talk mode', async () => {
      const handler = new AudioInputHandler({
        mode: AudioInputMode.PUSH_TO_TALK,
        continuousTimeout: 1000, // Short timeout for testing
        debug: false,
      });
      
      await handler.startRecording();
      expect(handler.getState()).toBe(MicrophoneState.ACTIVE);
      
      // Advance time beyond timeout
      jest.advanceTimersByTime(2000);
      
      // Should still be active (no continuous timeout in push-to-talk)
      expect(handler.getState()).toBe(MicrophoneState.ACTIVE);
      
      handler.dispose();
    });
  });

  describe('State Management', () => {
    /**
     * Test state transitions
     */
    it('should transition through states correctly', async () => {
      const states: MicrophoneState[] = [];
      const onStateChange = (state: MicrophoneState) => states.push(state);
      
      const handler = new AudioInputHandler({ debug: false }, { onStateChange });
      
      await handler.initialize();
      await handler.startRecording();
      handler.stopRecording();
      
      expect(states).toContain(MicrophoneState.ACTIVATING);
      expect(states).toContain(MicrophoneState.INACTIVE);
      expect(states).toContain(MicrophoneState.ACTIVE);
      
      handler.dispose();
    });

    /**
     * Test error state
     */
    it('should enter error state on failure', async () => {
      const onError = jest.fn();
      const handler = new AudioInputHandler({ debug: false }, { onError });
      
      const error = new Error('Test error');
      error.name = 'UnknownError';
      mockGetUserMedia.mockRejectedValue(error);
      
      try {
        await handler.initialize();
        fail('Should have thrown an error');
      } catch (e) {
        expect(handler.getState()).toBe(MicrophoneState.ERROR);
        expect(onError).toHaveBeenCalled();
      }
      
      handler.dispose();
    });
  });

  describe('Resource Cleanup', () => {
    /**
     * Test proper disposal of resources
     */
    it('should clean up all resources on dispose', async () => {
      const handler = new AudioInputHandler({ debug: false });
      
      await handler.initialize();
      await handler.startRecording();
      
      const mockStream = (handler as any).audioStream as MockMediaStream;
      const mockContext = (handler as any).audioContext as MockAudioContext;
      
      handler.dispose();
      
      expect(mockStream.getTracks()[0].stopped).toBe(true);
      expect(mockContext.state).toBe('closed');
      expect(handler.getState()).toBe(MicrophoneState.INACTIVE);
    });

    /**
     * Test dispose during active recording
     */
    it('should safely dispose during active recording', async () => {
      const handler = new AudioInputHandler({ debug: false });
      
      await handler.startRecording();
      expect(handler.getState()).toBe(MicrophoneState.ACTIVE);
      
      handler.dispose();
      
      expect(handler.getState()).toBe(MicrophoneState.INACTIVE);
    });
  });

  describe('Factory Function', () => {
    /**
     * Test factory function
     */
    it('should create handler via factory function', () => {
      const config: AudioInputConfig = {
        sampleRate: 16000,
        vadThreshold: -40,
        debug: false,
      };
      
      const events: AudioInputEvents = {
        onStateChange: jest.fn(),
      };
      
      const handler = createAudioInputHandler(config, events);
      
      expect(handler).toBeInstanceOf(AudioInputHandler);
      expect(handler.getMode()).toBe(AudioInputMode.PUSH_TO_TALK);
      
      handler.dispose();
    });
  });

  describe('Edge Cases', () => {
    /**
     * Test stopping when not recording
     */
    it('should handle stop when not recording', () => {
      const handler = new AudioInputHandler({ debug: false });
      
      expect(() => handler.stopRecording()).not.toThrow();
      expect(handler.getState()).toBe(MicrophoneState.INACTIVE);
      
      handler.dispose();
    });

    /**
     * Test multiple initializations
     */
    it('should handle multiple initializations', async () => {
      const handler = new AudioInputHandler({ debug: false });
      
      await handler.initialize();
      const firstStream = (handler as any).audioStream;
      
      await handler.initialize();
      const secondStream = (handler as any).audioStream;
      
      expect(secondStream).toBe(firstStream);
      
      handler.dispose();
    });

    /**
     * Test VAD in push-to-talk mode (should not auto-stop)
     */
    it('should not trigger silence detection in push-to-talk mode', async () => {
      const onSilenceDetected = jest.fn();
      const handler = new AudioInputHandler(
        {
          mode: AudioInputMode.PUSH_TO_TALK,
          vadThreshold: -40,
          silenceTimeout: 1500,
          debug: false,
        },
        { onSilenceDetected }
      );
      
      await handler.startRecording();
      
      // Mock silence
      const mockAnalyser = (handler as any).analyser as MockAnalyserNode;
      mockAnalyser.getByteFrequencyData = jest.fn((array: Uint8Array) => {
        array.fill(0);
      });
      
      // Advance time beyond silence timeout
      jest.advanceTimersByTime(100); // VAD check
      jest.advanceTimersByTime(2000);
      
      // Should not have been called in push-to-talk mode
      expect(onSilenceDetected).not.toHaveBeenCalled();
      
      handler.dispose();
    });
  });
});
