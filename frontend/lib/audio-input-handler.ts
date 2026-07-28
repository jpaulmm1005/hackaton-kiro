/**
 * AudioInputHandler for Multimodal AI Tutor
 * Manages microphone input, voice activity detection, and audio streaming
 * 
 * Requirements: 1.1, 1.2, 1.8, 11.1, 11.14, 11.15, 11.16
 */

export enum AudioInputMode {
  PUSH_TO_TALK = 'push-to-talk',
  CONTINUOUS = 'continuous',
}

export enum MicrophoneState {
  INACTIVE = 'inactive',
  ACTIVATING = 'activating',
  ACTIVE = 'active',
  PROCESSING = 'processing',
  ERROR = 'error',
}

export interface AudioInputConfig {
  /**
   * Sample rate for audio capture (default: 16000 Hz)
   */
  sampleRate?: number;
  
  /**
   * Number of audio channels (default: 1 for mono)
   */
  channels?: number;
  
  /**
   * Voice Activity Detection threshold in dBFS (default: -40)
   */
  vadThreshold?: number;
  
  /**
   * Silence timeout in milliseconds before processing (default: 1500ms)
   */
  silenceTimeout?: number;
  
  /**
   * Audio chunk interval in milliseconds (default: 500ms)
   */
  chunkInterval?: number;
  
  /**
   * Continuous listening timeout in milliseconds (default: 60 minutes)
   */
  continuousTimeout?: number;

  /**
   * Encoder bitrate in bits per second (default: 32000).
   *
   * Pinned so the backend can estimate an utterance's duration from its byte
   * size: compressed containers carry no duration the server can read cheaply.
   */
  audioBitsPerSecond?: number;

  /**
   * Hard cap on a single utterance in milliseconds (default: 120000).
   * Recording stops by itself at this point (Requirement 1.5).
   */
  maxRecordingDuration?: number;

  /**
   * Initial mode (default: push-to-talk)
   */
  mode?: AudioInputMode;

  /**
   * Enable debug logging
   */
  debug?: boolean;
}

export interface AudioInputEvents {
  onStateChange?: (state: MicrophoneState) => void;
  /**
   * Fired for every encoder slice. Useful for meters and progress UI.
   *
   * These slices are NOT independently decodable: only the first one carries
   * the container header. Never send them to the backend one by one — use
   * `onUtterance` instead.
   */
  onAudioChunk?: (chunk: Blob) => void;
  /**
   * Fired once with the complete recording when the user stops talking.
   * This is the blob to send for transcription.
   */
  onUtterance?: (utterance: Blob, durationMs: number) => void;
  onSilenceDetected?: () => void;
  onMaxDurationReached?: () => void;
  onError?: (error: AudioInputError) => void;
  onPermissionDenied?: () => void;
}

export interface AudioInputError {
  type: 'permission' | 'not_supported' | 'device_not_found' | 'unknown';
  message: string;
  originalError?: Error;
}

/**
 * AudioInputHandler manages microphone input with voice activity detection
 * 
 * Features:
 * - 16kHz, 16-bit, mono PCM audio capture
 * - Voice Activity Detection (VAD) with configurable threshold
 * - Push-to-talk and continuous listening modes
 * - Automatic silence detection and timeout
 * - Audio chunking for streaming
 */
export class AudioInputHandler {
  private config: Required<AudioInputConfig>;
  private events: AudioInputEvents;
  private currentState: MicrophoneState = MicrophoneState.INACTIVE;
  private currentMode: AudioInputMode;
  
  // MediaRecorder and stream
  private mediaRecorder: MediaRecorder | null = null;
  private audioStream: MediaStream | null = null;
  
  // Audio analysis
  private audioContext: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private microphone: MediaStreamAudioSourceNode | null = null;
  
  // Timers
  private silenceTimer: NodeJS.Timeout | null = null;
  private chunkTimer: NodeJS.Timeout | null = null;
  private continuousTimer: NodeJS.Timeout | null = null;
  private vadCheckInterval: NodeJS.Timeout | null = null;
  
  // Audio buffer
  private audioChunks: Blob[] = [];
  private isRecording: boolean = false;
  private lastAudioLevel: number = -Infinity;
  private recordingStartedAt: number = 0;

  /**
   * Set when the button is released while `startRecording` is still awaiting
   * the microphone.
   *
   * Acquiring the stream takes long enough that a normal press-and-release can
   * finish first. `stopRecording` used to return early because `isRecording`
   * was still false, leaving the recorder to start with nobody to stop it: the
   * next press reported "already recording" and the next release shipped the
   * previous attempt's audio.
   */
  private stopRequestedDuringStart: boolean = false;
  private recordingMimeType: string = '';
  private maxDurationTimer: NodeJS.Timeout | null = null;

  constructor(config: AudioInputConfig = {}, events: AudioInputEvents = {}) {
    this.config = {
      sampleRate: config.sampleRate || 16000,
      channels: config.channels || 1,
      vadThreshold: config.vadThreshold || -40,
      silenceTimeout: config.silenceTimeout || 1500,
      chunkInterval: config.chunkInterval || 500,
      continuousTimeout: config.continuousTimeout || 60 * 60 * 1000, // 60 minutes
      audioBitsPerSecond: config.audioBitsPerSecond || 32000,
      maxRecordingDuration: config.maxRecordingDuration || 120000, // 120s
      mode: config.mode || AudioInputMode.PUSH_TO_TALK,
      debug: config.debug || false,
    };
    this.events = events;
    this.currentMode = this.config.mode;
    
    this.log('AudioInputHandler initialized', { config: this.config });
  }

  /**
   * Request microphone permission and initialize audio context
   * Requirements: 11.1
   */
  async initialize(): Promise<void> {
    this.log('Initializing audio input');
    
    try {
      // Check if getUserMedia is supported
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw this.createError('not_supported', 'getUserMedia is not supported in this browser');
      }
      
      this.updateState(MicrophoneState.ACTIVATING);
      
      // Request microphone access with constraints
      const constraints: MediaStreamConstraints = {
        audio: {
          sampleRate: this.config.sampleRate,
          channelCount: this.config.channels,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      };
      
      this.audioStream = await navigator.mediaDevices.getUserMedia(constraints);
      this.log('Microphone access granted');
      
      // Initialize audio context for analysis
      this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)({
        sampleRate: this.config.sampleRate,
      });
      
      this.analyser = this.audioContext.createAnalyser();
      this.analyser.fftSize = 2048;
      this.analyser.smoothingTimeConstant = 0.8;
      
      this.microphone = this.audioContext.createMediaStreamSource(this.audioStream);
      this.microphone.connect(this.analyser);
      
      this.log('Audio context initialized');
      this.updateState(MicrophoneState.INACTIVE);
      
    } catch (error) {
      this.log('Failed to initialize audio input', error, 'error');
      
      if (error instanceof Error) {
        if (error.name === 'NotAllowedError' || error.name === 'PermissionDeniedError') {
          const err = this.createError('permission', 'Microphone permission denied', error);
          this.handleError(err);
          if (this.events.onPermissionDenied) {
            this.events.onPermissionDenied();
          }
        } else if (error.name === 'NotFoundError' || error.name === 'DevicesNotFoundError') {
          const err = this.createError('device_not_found', 'No microphone device found', error);
          this.handleError(err);
        } else {
          const err = this.createError('unknown', `Failed to initialize: ${error.message}`, error);
          this.handleError(err);
        }
      } else if (error && typeof error === 'object' && 'type' in error) {
        this.handleError(error as AudioInputError);
      }
      
      throw error;
    }
  }

  /**
   * Start recording audio
   * Requirements: 11.1, 11.15
   */
  async startRecording(): Promise<void> {
    this.log('Starting recording', { mode: this.currentMode });

    this.stopRequestedDuringStart = false;

    if (!this.audioStream) {
      await this.initialize();
    }

    if (this.isRecording) {
      this.log('Already recording', null, 'warn');
      return;
    }

    // Released before the microphone was ready: there is nothing worth
    // recording, so leave without arming the recorder.
    if (this.stopRequestedDuringStart) {
      this.stopRequestedDuringStart = false;
      this.log('Released before the microphone was ready, not recording', null, 'warn');
      this.updateState(MicrophoneState.INACTIVE);
      return;
    }

    try {
      this.updateState(MicrophoneState.ACTIVE);
      
      // Create MediaRecorder with opus codec
      const mimeType = this.getSupportedMimeType();
      this.recordingMimeType = mimeType;
      this.mediaRecorder = new MediaRecorder(this.audioStream!, {
        mimeType,
        audioBitsPerSecond: this.config.audioBitsPerSecond,
      });

      this.audioChunks = [];
      this.recordingStartedAt = Date.now();

      // Handle data available event
      this.mediaRecorder.ondataavailable = (event: BlobEvent) => {
        if (event.data.size > 0) {
          this.audioChunks.push(event.data);

          // Slices are for local UI only - they are not independently decodable
          if (this.events.onAudioChunk) {
            this.events.onAudioChunk(event.data);
          }
        }
      };

      // Handle recording stop: assemble the slices into one playable file
      this.mediaRecorder.onstop = () => {
        this.log('MediaRecorder stopped');
        this.updateState(MicrophoneState.PROCESSING);
        this.emitUtterance();
      };

      // Start recording with time slices for chunking
      this.mediaRecorder.start(this.config.chunkInterval);
      this.isRecording = true;

      // Stop by ourselves at the maximum utterance length (Requirement 1.5)
      this.maxDurationTimer = setTimeout(() => {
        this.log('Maximum recording duration reached');
        if (this.events.onMaxDurationReached) {
          this.events.onMaxDurationReached();
        }
        this.stopRecording();
      }, this.config.maxRecordingDuration);
      
      // Start VAD monitoring
      this.startVAD();
      
      // Set continuous mode timeout if in continuous mode
      if (this.currentMode === AudioInputMode.CONTINUOUS) {
        this.continuousTimer = setTimeout(() => {
          this.log('Continuous mode timeout reached');
          this.stopRecording();
        }, this.config.continuousTimeout);
      }
      
      this.log('Recording started');
      
    } catch (error) {
      this.log('Failed to start recording', error, 'error');
      const err = this.createError('unknown', 'Failed to start recording', error as Error);
      this.handleError(err);
      throw error;
    }
  }

  /**
   * Stop recording audio
   */
  stopRecording(): void {
    this.log('Stopping recording');
    
    if (!this.isRecording || !this.mediaRecorder) {
      // A start may still be awaiting the microphone; tell it to give up
      // rather than leave a recorder running that nobody will ever stop.
      this.stopRequestedDuringStart = true;
      this.log('Not currently recording', null, 'warn');
      return;
    }
    
    // Stop VAD monitoring
    this.stopVAD();
    
    // Clear timers
    this.clearTimers();
    
    // Stop MediaRecorder
    if (this.mediaRecorder.state !== 'inactive') {
      this.mediaRecorder.stop();
    }
    
    this.isRecording = false;
    this.updateState(MicrophoneState.INACTIVE);
    
    this.log('Recording stopped');
  }

  /**
   * Switch between push-to-talk and continuous modes
   * Requirements: 11.14, 11.15, 11.16
   */
  setMode(mode: AudioInputMode): void {
    this.log('Switching mode', { from: this.currentMode, to: mode });
    
    const wasRecording = this.isRecording;
    
    // Stop current recording if active
    if (wasRecording) {
      this.stopRecording();
    }
    
    this.currentMode = mode;
    
    // Auto-start in continuous mode
    if (mode === AudioInputMode.CONTINUOUS && wasRecording) {
      this.startRecording();
    }
  }

  /**
   * Get current mode
   */
  getMode(): AudioInputMode {
    return this.currentMode;
  }

  /**
   * Get current state
   */
  getState(): MicrophoneState {
    return this.currentState;
  }

  /**
   * Clean up resources
   */
  dispose(): void {
    this.log('Disposing audio input handler');
    
    this.stopRecording();
    this.clearTimers();
    
    if (this.microphone) {
      this.microphone.disconnect();
      this.microphone = null;
    }
    
    if (this.analyser) {
      this.analyser.disconnect();
      this.analyser = null;
    }
    
    if (this.audioContext && this.audioContext.state !== 'closed') {
      this.audioContext.close();
      this.audioContext = null;
    }
    
    if (this.audioStream) {
      this.audioStream.getTracks().forEach(track => track.stop());
      this.audioStream = null;
    }
    
    this.mediaRecorder = null;
  }

  // Private methods

  /**
   * Start Voice Activity Detection monitoring
   * Requirements: 1.2
   */
  private startVAD(): void {
    if (!this.analyser) return;
    
    this.log('Starting VAD monitoring', { threshold: this.config.vadThreshold });
    
    const bufferLength = this.analyser.frequencyBinCount;
    const dataArray = new Uint8Array(bufferLength);
    
    // Check audio level periodically
    this.vadCheckInterval = setInterval(() => {
      if (!this.analyser) return;
      
      this.analyser.getByteFrequencyData(dataArray);
      
      // Calculate RMS (Root Mean Square) and convert to dBFS
      let sum = 0;
      for (let i = 0; i < bufferLength; i++) {
        const normalized = dataArray[i] / 255; // Normalize to 0-1
        sum += normalized * normalized;
      }
      const rms = Math.sqrt(sum / bufferLength);
      const db = 20 * Math.log10(rms + 1e-10); // Add small value to avoid log(0)
      
      this.lastAudioLevel = db;
      
      // Check if below threshold (silence detected)
      if (db < this.config.vadThreshold) {
        this.handleSilence();
      } else {
        // Reset silence timer if audio detected
        this.resetSilenceTimer();
      }
    }, 100); // Check every 100ms
  }

  /**
   * Stop Voice Activity Detection monitoring
   */
  private stopVAD(): void {
    if (this.vadCheckInterval) {
      clearInterval(this.vadCheckInterval);
      this.vadCheckInterval = null;
    }
  }

  /**
   * Handle silence detection
   * Requirements: 1.2
   */
  private handleSilence(): void {
    // Only process silence in continuous mode or when explicitly monitoring
    if (this.currentMode !== AudioInputMode.CONTINUOUS) {
      return;
    }
    
    // Start silence timer if not already started
    if (!this.silenceTimer) {
      this.log('Silence detected, starting timer');
      
      this.silenceTimer = setTimeout(() => {
        this.log('Silence timeout reached');
        
        if (this.events.onSilenceDetected) {
          this.events.onSilenceDetected();
        }
        
        // Stop recording and process audio
        this.stopRecording();
      }, this.config.silenceTimeout);
    }
  }

  /**
   * Reset silence timer when audio is detected
   */
  private resetSilenceTimer(): void {
    if (this.silenceTimer) {
      clearTimeout(this.silenceTimer);
      this.silenceTimer = null;
    }
  }

  /**
   * Clear all timers
   */
  private clearTimers(): void {
    if (this.silenceTimer) {
      clearTimeout(this.silenceTimer);
      this.silenceTimer = null;
    }
    
    if (this.chunkTimer) {
      clearTimeout(this.chunkTimer);
      this.chunkTimer = null;
    }
    
    if (this.continuousTimer) {
      clearTimeout(this.continuousTimer);
      this.continuousTimer = null;
    }

    if (this.maxDurationTimer) {
      clearTimeout(this.maxDurationTimer);
      this.maxDurationTimer = null;
    }

    if (this.vadCheckInterval) {
      clearInterval(this.vadCheckInterval);
      this.vadCheckInterval = null;
    }
  }

  /**
   * Assemble the recorded slices into a single decodable file and hand it over.
   *
   * Only the first slice carries the container header, so the backend can only
   * transcribe the concatenation of all of them, never an individual slice.
   */
  private emitUtterance(): void {
    if (this.maxDurationTimer) {
      clearTimeout(this.maxDurationTimer);
      this.maxDurationTimer = null;
    }

    if (this.audioChunks.length === 0) {
      this.log('No audio captured, nothing to send', null, 'warn');
      this.updateState(MicrophoneState.INACTIVE);
      return;
    }

    const utterance = new Blob(this.audioChunks, {
      type: this.recordingMimeType || 'audio/webm',
    });
    const durationMs = Date.now() - this.recordingStartedAt;

    this.audioChunks = [];

    this.log('Utterance ready', { bytes: utterance.size, durationMs });

    if (this.events.onUtterance) {
      this.events.onUtterance(utterance, durationMs);
    }

    // The microphone is free again the moment the utterance is handed over.
    // Progress while the backend thinks is reported by the backend itself, so
    // staying in PROCESSING here would leave the indicator spinning forever.
    this.updateState(MicrophoneState.INACTIVE);
  }

  /**
   * Get supported MIME type for MediaRecorder
   */
  private getSupportedMimeType(): string {
    const types = [
      'audio/webm;codecs=opus',
      'audio/webm',
      'audio/ogg;codecs=opus',
      'audio/wav',
    ];
    
    for (const type of types) {
      if (MediaRecorder.isTypeSupported(type)) {
        this.log('Using MIME type', { type });
        return type;
      }
    }
    
    this.log('No supported MIME type found, using default', null, 'warn');
    return '';
  }

  /**
   * Update microphone state
   */
  private updateState(newState: MicrophoneState): void {
    if (this.currentState !== newState) {
      this.currentState = newState;
      this.log('State changed', { state: newState });
      
      if (this.events.onStateChange) {
        this.events.onStateChange(newState);
      }
    }
  }

  /**
   * Create error object
   */
  private createError(type: AudioInputError['type'], message: string, originalError?: Error): AudioInputError {
    return {
      type,
      message,
      originalError,
    };
  }

  /**
   * Handle error
   */
  private handleError(error: AudioInputError): void {
    this.updateState(MicrophoneState.ERROR);
    
    if (this.events.onError) {
      this.events.onError(error);
    }
  }

  /**
   * Log message
   */
  private log(message: string, data?: any, level: 'log' | 'warn' | 'error' = 'log'): void {
    if (this.config.debug) {
      const prefix = '[AudioInputHandler]';
      if (data) {
        console[level](prefix, message, data);
      } else {
        console[level](prefix, message);
      }
    }
  }
}

/**
 * Factory function to create an AudioInputHandler instance
 */
export function createAudioInputHandler(
  config?: AudioInputConfig,
  events?: AudioInputEvents
): AudioInputHandler {
  return new AudioInputHandler(config, events);
}
