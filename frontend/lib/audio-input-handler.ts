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

/** How often the input level is sampled while recording, in milliseconds */
const VAD_CHECK_INTERVAL_MS = 100;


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
   * Absolute floor for voice detection in dBFS (default: -40).
   *
   * Speech also has to clear the room, see `speechMarginDb`; this is only the
   * quietest level that can ever count as speech.
   */
  vadThreshold?: number;

  /**
   * How far above the room's own noise speech has to be, in dB (default: 12).
   *
   * A fixed threshold assumes a quiet room. In a real one — a fan, traffic, a
   * café — the level never drops back under it, so the recording never ends
   * and nothing is ever sent. Measuring against the room instead of against a
   * constant is what makes the microphone work anywhere.
   */
  speechMarginDb?: number;

  /**
   * How far the level has to fall back below the speech threshold before the
   * utterance is treated as over, in dB (default: 3).
   *
   * Without this gap the decision flickers on every syllable boundary.
   */
  releaseMarginDb?: number;

  /**
   * How much recent audio the room is measured over, in milliseconds
   * (default: 4000). Its quietest moment is taken as the room.
   */
  noiseWindowMs?: number;

  /**
   * How long a single uninterrupted stretch of speech can run before the turn
   * is sent regardless, in milliseconds (default: 20000).
   *
   * The last line of defence against a room whose noise never dips: better a
   * turn cut long than a microphone that never hands anything over.
   */
  endpointFailsafeMs?: number;
  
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
   * How long the level has to stay above the threshold before it counts as
   * speech, in milliseconds (default: 200).
   *
   * A single loud frame is a door, a cough or the tutor's own voice leaking
   * through the speakers. Requiring a couple of consecutive frames is what
   * keeps an always-open microphone from answering the room.
   */
  speechConfirmMs?: number;

  /**
   * Encoder slices kept while waiting for speech (default: 2).
   *
   * With the microphone always open the recorder would otherwise buffer the
   * whole silent wait. Keeping the last couple of slices bounds the memory and
   * still preserves the moment just before the user started talking, which is
   * where the first syllable lives.
   */
  preRollSlices?: number;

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
  /**
   * Fired once per recording, the moment the level has stayed above the
   * threshold long enough to count as speech.
   *
   * This is the barge-in signal: the user started talking, so whatever the
   * tutor is saying should stop immediately.
   */
  onSpeechStart?: () => void;
  /**
   * Fired on every VAD check with the current level in dBFS and whether it is
   * currently being treated as speech. Drives level meters.
   */
  onLevel?: (db: number, isSpeech: boolean) => void;
  onSilenceDetected?: () => void;
  onMaxDurationReached?: () => void;
  /**
   * The microphone was closed after `continuousTimeout` without a word
   * (Requirement 1.8). Someone walked away from an open microphone.
   */
  onContinuousTimeout?: () => void;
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

  /**
   * True between `startContinuous` and `stopContinuous`: the microphone is
   * open and the recorder re-arms itself after every utterance.
   *
   * Kept separate from `currentMode` so that callers driving the recorder by
   * hand keep the original one-recording-per-call behaviour.
   */
  private continuousActive: boolean = false;

  /** Whether the current recording has contained speech yet */
  private speechDetected: boolean = false;

  /** Consecutive VAD checks above the threshold, for speech confirmation */
  private aboveThresholdChecks: number = 0;

  /**
   * Running estimate of how loud the room is when nobody is talking.
   *
   * Only frames that are not already speech feed into it, so a long sentence
   * cannot drag the estimate up behind itself.
   */
  private noiseFloorDb: number = -70;

  /** Ring buffer of recent levels; its minimum is the room */
  private recentLevels: number[] = [];
  private recentLevelsIndex: number = 0;
  private recentLevelsFilled: number = 0;

  private traceCounter: number = 0;

  /**
   * Closes an open microphone nobody has spoken into for a long time.
   *
   * Reset by every utterance rather than by every recording: with the
   * microphone always open the recorder restarts constantly, so anything tied
   * to a single recording would never expire.
   */
  private idleTimer: NodeJS.Timeout | null = null;

  constructor(config: AudioInputConfig = {}, events: AudioInputEvents = {}) {
    this.config = {
      sampleRate: config.sampleRate || 16000,
      channels: config.channels || 1,
      vadThreshold: config.vadThreshold || -40,
      speechMarginDb: config.speechMarginDb ?? 12,
      releaseMarginDb: config.releaseMarginDb ?? 3,
      noiseWindowMs: config.noiseWindowMs ?? 4000,
      endpointFailsafeMs: config.endpointFailsafeMs ?? 20000,
      silenceTimeout: config.silenceTimeout || 1500,
      chunkInterval: config.chunkInterval || 500,
      continuousTimeout: config.continuousTimeout || 60 * 60 * 1000, // 60 minutes
      audioBitsPerSecond: config.audioBitsPerSecond || 32000,
      maxRecordingDuration: config.maxRecordingDuration || 120000, // 120s
      speechConfirmMs: config.speechConfirmMs ?? 200,
      preRollSlices: config.preRollSlices ?? 2,
      mode: config.mode || AudioInputMode.PUSH_TO_TALK,
      debug: config.debug || false,
    };
    this.events = events;
    this.currentMode = this.config.mode;
    this.recentLevels = new Array(
      Math.max(1, Math.round(this.config.noiseWindowMs / VAD_CHECK_INTERVAL_MS))
    ).fill(0);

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
      this.speechDetected = false;
      this.aboveThresholdChecks = 0;

      // Handle data available event
      this.mediaRecorder.ondataavailable = (event: BlobEvent) => {
        if (event.data.size > 0) {
          this.audioChunks.push(event.data);

          // An open microphone waits through arbitrarily long silences, so
          // until speech arrives only a short pre-roll is worth keeping
          if (this.continuousActive && !this.speechDetected) {
            this.trimToPreRoll();
          }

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
        this.rearmIfContinuous();
      };

      // Start recording with time slices for chunking
      this.mediaRecorder.start(this.config.chunkInterval);
      this.isRecording = true;

      // Stop by ourselves at the maximum utterance length (Requirement 1.5).
      // With the microphone always open the clock starts at the first word
      // instead, otherwise the cap would expire during a long silence.
      if (!this.continuousActive) {
        this.startMaxDurationTimer();
      }

      // Start VAD monitoring
      this.startVAD();
      
      // Set continuous mode timeout if in continuous mode. An always-open
      // microphone measures the same timeout across recordings instead, since
      // this one would be cancelled by every re-arm.
      if (this.currentMode === AudioInputMode.CONTINUOUS && !this.continuousActive) {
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
   * Open the microphone and keep it open.
   *
   * The recorder re-arms itself after every utterance, so the user talks
   * whenever they want instead of holding a button: speech is cut out of the
   * stream on silence and handed over, and the microphone goes straight back
   * to listening. Recordings that never contained speech are dropped.
   */
  async startContinuous(): Promise<void> {
    this.log('Opening the microphone');

    this.continuousActive = true;
    this.currentMode = AudioInputMode.CONTINUOUS;

    try {
      await this.startRecording();
    } catch (error) {
      this.continuousActive = false;
      throw error;
    }

    this.armIdleTimeout();
  }

  /**
   * Close the microphone. Anything recorded so far is discarded rather than
   * sent: the user muted mid-sentence because they did not want it heard.
   */
  stopContinuous(): void {
    this.log('Closing the microphone');

    this.continuousActive = false;
    this.speechDetected = false;
    this.audioChunks = [];
    this.clearIdleTimeout();
    this.stopRecording();

    // The room is measured again next time the microphone opens: it may be a
    // different room by then, or the same one with the window now open.
    this.recentLevelsFilled = 0;
    this.recentLevelsIndex = 0;
  }

  /** Whether the microphone is currently held open */
  isContinuousActive(): boolean {
    return this.continuousActive;
  }

  /**
   * Raise or lower the level speech has to clear, in dBFS.
   *
   * The caller raises it while the tutor is speaking: echo cancellation
   * removes most of the reply from the microphone, but not all of it, and a
   * leaked word must not be mistaken for the user interrupting.
   */
  setVadThreshold(thresholdDb: number): void {
    this.config.vadThreshold = thresholdDb;
    this.log('VAD threshold changed', { thresholdDb });
  }

  /** Most recent measured input level in dBFS */
  getAudioLevel(): number {
    return this.lastAudioLevel;
  }

  /** Current estimate of the room's own noise, in dBFS */
  getNoiseFloor(): number {
    return this.noiseFloorDb;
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

    this.continuousActive = false;
    this.clearIdleTimeout();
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

    const samples = new Uint8Array(new ArrayBuffer(this.analyser.fftSize));

    // Check audio level periodically
    this.vadCheckInterval = setInterval(() => {
      if (!this.analyser) return;

      const db = this.measureLevel(samples);
      this.lastAudioLevel = db;

      // Every frame describes the room, including loud ones. An estimate that
      // only learns from frames it has already judged to be silence can never
      // recover from judging wrongly: the level stays "speech", the estimate
      // stays frozen, and the turn never ends. This one cannot get stuck.
      this.rememberLevel(db);

      const speechThreshold = this.speechThresholdDb();
      const isSpeech = this.speechDetected
        ? db >= speechThreshold - this.config.releaseMarginDb
        : db >= speechThreshold;

      if (!isSpeech) {
        this.aboveThresholdChecks = 0;
        this.handleSilence();
      } else {
        this.aboveThresholdChecks++;
        this.confirmSpeech();

        // Reset silence timer if audio detected
        this.resetSilenceTimer();
        this.enforceEndpointFailsafe();
      }

      this.traceLevel(db, speechThreshold, isSpeech);

      if (this.events.onLevel) {
        this.events.onLevel(db, isSpeech);
      }
    }, VAD_CHECK_INTERVAL_MS);
  }

  /**
   * Loudness of the last few milliseconds, in dBFS.
   *
   * Read from the waveform rather than the spectrum on purpose. The frequency
   * data is smoothed over time by the analyser and squashed onto its own
   * decibel range, which flattens exactly the short dips between words that
   * tell you a sentence has ended. This is plain RMS amplitude: silence is
   * around -70, a voice is around -20.
   */
  private measureLevel(samples: Uint8Array<ArrayBuffer>): number {
    this.analyser!.getByteTimeDomainData(samples);

    let sum = 0;
    for (let i = 0; i < samples.length; i++) {
      const centered = (samples[i] - 128) / 128;
      sum += centered * centered;
    }

    const rms = Math.sqrt(sum / samples.length);
    return 20 * Math.log10(rms + 1e-10);
  }

  /**
   * Keep the last few seconds of levels, so the quietest recent moment can
   * stand in for the room.
   *
   * Even mid-sentence there are gaps — between words, at every stop consonant,
   * every time the speaker draws breath — and the quietest of them is the room
   * itself. That makes the estimate self-correcting: however wrong it is now,
   * one window from now it is right again.
   */
  private rememberLevel(db: number): void {
    this.recentLevels[this.recentLevelsIndex] = db;
    this.recentLevelsIndex = (this.recentLevelsIndex + 1) % this.recentLevels.length;

    if (this.recentLevelsFilled < this.recentLevels.length) {
      this.recentLevelsFilled++;
    }

    let quietest = Infinity;
    for (let i = 0; i < this.recentLevelsFilled; i++) {
      if (this.recentLevels[i] < quietest) quietest = this.recentLevels[i];
    }

    this.noiseFloorDb = quietest;
  }

  /**
   * Send the turn anyway when the level never comes back down.
   *
   * Endpointing can be defeated — a television behind you, a fan that ramps
   * up, a microphone with automatic gain fighting the room. Waiting forever
   * for a silence that is not coming is the worst possible answer, so past
   * this point the turn goes out as it is.
   */
  private enforceEndpointFailsafe(): void {
    if (!this.continuousActive || !this.speechDetected) return;

    const spokenFor = Date.now() - this.recordingStartedAt;
    if (spokenFor < this.config.endpointFailsafeMs) return;

    this.log('No silence found, sending the turn anyway', { spokenFor });
    this.stopRecording();
  }

  /** Periodic one-liner so a stuck microphone can be diagnosed from the console */
  private traceLevel(db: number, threshold: number, isSpeech: boolean): void {
    if (!this.config.debug) return;

    this.traceCounter++;
    if (this.traceCounter % 10 !== 0) return;

    this.log(
      `level ${db.toFixed(1)} dB | room ${this.noiseFloorDb.toFixed(1)} | ` +
        `bar ${threshold.toFixed(1)} | ${isSpeech ? 'VOICE' : 'quiet'}`
    );
  }

  /**
   * The level speech has to reach right now.
   *
   * Never below the configured absolute floor, so a silent room does not make
   * the microphone hair-trigger, and never below the room itself plus a
   * margin, so a noisy one does not hold the recording open forever.
   */
  private speechThresholdDb(): number {
    return Math.max(
      this.config.vadThreshold,
      this.noiseFloorDb + this.config.speechMarginDb
    );
  }


  /**
   * Promote a run of loud frames to "the user is talking".
   *
   * Announced once per recording so the caller can stop the tutor mid-sentence
   * the moment it happens.
   */
  private confirmSpeech(): void {
    if (this.speechDetected) return;

    const sustainedMs = this.aboveThresholdChecks * VAD_CHECK_INTERVAL_MS;
    if (sustainedMs < this.config.speechConfirmMs) return;

    this.speechDetected = true;
    this.log('Speech detected', { level: this.lastAudioLevel });

    // The length cap measures the utterance, not the silence before it
    if (this.continuousActive) {
      this.recordingStartedAt = Date.now();
      this.startMaxDurationTimer();
      this.armIdleTimeout();
    }

    if (this.events.onSpeechStart) {
      this.events.onSpeechStart();
    }
  }

  /**
   * Drop everything but the last few slices while waiting for speech.
   *
   * The first slice carries the container header, so it is always kept:
   * without it the survivors cannot be decoded.
   */
  private trimToPreRoll(): void {
    const keep = Math.max(1, this.config.preRollSlices);

    // header + the most recent `keep` slices
    while (this.audioChunks.length > keep + 1) {
      this.audioChunks.splice(1, 1);
    }
  }

  /** Requirement 1.8: an open microphone does not stay open forever */
  private armIdleTimeout(): void {
    this.clearIdleTimeout();

    this.idleTimer = setTimeout(() => {
      this.log('No speech for the whole continuous timeout, closing');
      this.stopContinuous();

      if (this.events.onContinuousTimeout) {
        this.events.onContinuousTimeout();
      }
    }, this.config.continuousTimeout);
  }

  private clearIdleTimeout(): void {
    if (this.idleTimer) {
      clearTimeout(this.idleTimer);
      this.idleTimer = null;
    }
  }

  private startMaxDurationTimer(): void {
    if (this.maxDurationTimer) {
      clearTimeout(this.maxDurationTimer);
    }

    this.maxDurationTimer = setTimeout(() => {
      this.log('Maximum recording duration reached');
      if (this.events.onMaxDurationReached) {
        this.events.onMaxDurationReached();
      }
      this.stopRecording();
    }, this.config.maxRecordingDuration);
  }

  /**
   * Put the microphone back to listening after an utterance was handed over.
   *
   * Deferred by a tick because this runs inside the recorder's own `onstop`,
   * where starting a new recorder on the same stream is not yet safe.
   */
  private rearmIfContinuous(): void {
    if (!this.continuousActive) return;

    // `isRecording` is only checked on the deferred pass: this runs from
    // inside `stopRecording`, which has not cleared the flag yet.
    setTimeout(() => {
      if (!this.continuousActive || this.isRecording) return;

      this.startRecording().catch((error) => {
        this.log('Failed to re-open the microphone', error, 'error');
      });
    }, 0);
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

        // An open microphone spends most of its time in silence. Cutting the
        // recording there would ship a turn nobody spoke, so it is only cut
        // once the recording has something in it.
        if (this.speechDetected || !this.continuousActive) {
          this.stopRecording();
        }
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

    // Silence that was never interrupted by a voice: the microphone was simply
    // left open. Transcribing it would answer a question nobody asked.
    if (this.continuousActive && !this.speechDetected) {
      this.log('No speech in this recording, discarding');
      this.audioChunks = [];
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
