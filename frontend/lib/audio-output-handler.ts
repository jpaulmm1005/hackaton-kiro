/**
 * AudioOutputHandler for Multimodal AI Tutor
 * Handles streaming audio playback with buffering, playback controls, and error handling
 * 
 * Requirements: 2.4, 2.5, 2.6, 2.7, 2.8, 11.12
 */

export enum PlaybackState {
  IDLE = 'idle',
  BUFFERING = 'buffering',
  PLAYING = 'playing',
  PAUSED = 'paused',
  STOPPED = 'stopped',
  ERROR = 'error',
}

export interface AudioFormat {
  mimeType: string;
  codec?: string;
}

export interface AudioOutputConfig {
  initialBufferSeconds?: number; // Initial buffer before playback (default: 2s)
  maxBufferSize?: number; // Maximum buffer size in bytes (default: 5MB)
  volume?: number; // Volume level 0.0 to 1.0 (default: 1.0)
  supportedFormats?: AudioFormat[]; // Supported audio formats
  debug?: boolean;
}

export interface AudioOutputEvents {
  onStateChange?: (state: PlaybackState) => void;
  onError?: (error: AudioOutputError) => void;
  onBuffering?: (bufferedSeconds: number, requiredSeconds: number) => void;
  onPlaybackProgress?: (currentTime: number, duration: number) => void;
}

export interface AudioOutputError {
  type: 'playback_error' | 'format_error' | 'buffer_error' | 'decode_error';
  message: string;
  originalError?: Error;
}

/**
 * AudioOutputHandler manages streaming audio playback with buffering
 * 
 * Features:
 * - Streaming playback with 2s initial buffer
 * - Support for multiple audio formats (MP3, WebM, Opus)
 * - Playback controls (play, pause, stop, volume)
 * - Automatic format detection and fallback
 * - Error handling with user notification
 */
export class AudioOutputHandler {
  private config: Required<AudioOutputConfig>;
  private events: AudioOutputEvents;
  private currentState: PlaybackState = PlaybackState.IDLE;
  
  // Audio playback
  private audioContext: AudioContext | null = null;
  private audioQueue: Blob[] = [];
  private currentAudioElement: HTMLAudioElement | null = null;
  private audioElementQueue: HTMLAudioElement[] = [];
  
  // Buffering
  private bufferStartTime: number = 0;
  private totalBufferedBytes: number = 0;
  private isBuffering: boolean = false;
  private playbackStarted: boolean = false;
  
  // Volume and state
  private currentVolume: number = 1.0;
  private isMuted: boolean = false;
  
  // Supported formats (ordered by preference)
  private static readonly DEFAULT_FORMATS: AudioFormat[] = [
    { mimeType: 'audio/mpeg' }, // MP3
    { mimeType: 'audio/webm', codec: 'opus' }, // WebM Opus
    { mimeType: 'audio/ogg', codec: 'opus' }, // Ogg Opus
    { mimeType: 'audio/mp4' }, // MP4/AAC
  ];

  constructor(config: AudioOutputConfig = {}, events: AudioOutputEvents = {}) {
    this.config = {
      initialBufferSeconds: config.initialBufferSeconds ?? 2.0,
      maxBufferSize: config.maxBufferSize ?? 5 * 1024 * 1024, // 5MB
      volume: config.volume ?? 1.0,
      supportedFormats: config.supportedFormats ?? AudioOutputHandler.DEFAULT_FORMATS,
      debug: config.debug ?? false,
    };
    this.events = events;
    this.currentVolume = this.config.volume;
    
    this.log('AudioOutputHandler initialized', { 
      initialBufferSeconds: this.config.initialBufferSeconds,
      volume: this.currentVolume,
    });
  }

  /**
   * Enqueue audio chunk for playback
   * Implements buffering with 2s initial buffer before playback
   * Requirement: 2.4
   */
  enqueueAudio(audioChunk: ArrayBuffer | Blob): void {
    // Validate input
    if (!audioChunk) {
      this.handleError({
        type: 'buffer_error',
        message: 'Invalid audio chunk: null or undefined',
        originalError: new Error('Null audio chunk'),
      });
      return;
    }
    
    try {
      const blob = audioChunk instanceof Blob 
        ? audioChunk 
        : new Blob([audioChunk], { type: this.detectAudioFormat(audioChunk) });
      
      this.audioQueue.push(blob);
      this.totalBufferedBytes += blob.size;
      
      this.log('Enqueued audio chunk', { 
        size: blob.size, 
        queueLength: this.audioQueue.length,
        totalBuffered: this.totalBufferedBytes,
      });
      
      // Check if buffer is full
      if (this.totalBufferedBytes > this.config.maxBufferSize) {
        this.log('Buffer full, removing oldest chunks', null, 'warn');
        this.trimBuffer();
      }
      
      // Start buffering if not already
      if (!this.isBuffering && !this.playbackStarted) {
        this.startBuffering();
      }
      
      // Check if we have enough buffer to start playback
      this.checkBufferAndPlay();
      
    } catch (error) {
      this.handleError({
        type: 'buffer_error',
        message: 'Failed to enqueue audio chunk',
        originalError: error as Error,
      });
    }
  }

  /**
   * Start playback (manual trigger or after buffering)
   * Requirement: 2.5
   */
  async play(): Promise<void> {
    if (this.currentState === PlaybackState.PLAYING) {
      this.log('Already playing');
      return;
    }
    
    if (this.currentState === PlaybackState.PAUSED && this.currentAudioElement) {
      // Resume paused playback
      try {
        await this.currentAudioElement.play();
        this.updateState(PlaybackState.PLAYING);
      } catch (error) {
        this.handleError({
          type: 'playback_error',
          message: 'Failed to resume playback',
          originalError: error as Error,
        });
      }
      return;
    }
    
    // Start playback from queue
    if (this.audioQueue.length === 0) {
      this.log('No audio chunks in queue', null, 'warn');
      return;
    }
    
    this.playbackStarted = true;
    this.updateState(PlaybackState.PLAYING);
    await this.playNextChunk();
  }

  /**
   * Pause playback
   * Requirement: 2.5
   */
  pause(): void {
    if (this.currentState !== PlaybackState.PLAYING) {
      this.log('Cannot pause: not playing');
      return;
    }
    
    if (this.currentAudioElement) {
      this.currentAudioElement.pause();
      this.updateState(PlaybackState.PAUSED);
    }
  }

  /**
   * Stop playback and clear queue
   * Requirement: 2.5
   */
  stop(): void {
    this.log('Stopping playback');
    
    // Stop current playback
    if (this.currentAudioElement) {
      this.currentAudioElement.pause();
      this.currentAudioElement.src = '';
      this.currentAudioElement = null;
    }
    
    // Clear all audio elements
    this.audioElementQueue.forEach(element => {
      element.pause();
      element.src = '';
    });
    this.audioElementQueue = [];
    
    // Clear queue
    this.clearQueue();
    
    this.playbackStarted = false;
    this.updateState(PlaybackState.STOPPED);
  }

  /**
   * Clear audio queue (for interruption)
   * Requirement: 2.5
   */
  clearQueue(): void {
    this.log('Clearing audio queue');
    
    // Clear queue and reset buffering state first
    const hadAudio = this.audioQueue.length > 0;
    this.audioQueue = [];
    this.totalBufferedBytes = 0;
    this.isBuffering = false;
    this.bufferStartTime = 0;
    
    // If we cleared audio, ensure we're in stopped state
    if (hadAudio && this.currentState !== PlaybackState.PLAYING && this.currentState !== PlaybackState.STOPPED) {
      this.updateState(PlaybackState.IDLE);
    }
  }

  /**
   * Set volume (0.0 to 1.0)
   * Requirement: 2.5
   */
  setVolume(volume: number): void {
    if (volume < 0 || volume > 1) {
      this.log('Invalid volume value, clamping to [0, 1]', { volume }, 'warn');
      volume = Math.max(0, Math.min(1, volume));
    }
    
    this.currentVolume = volume;
    this.log('Volume set', { volume });
    
    // Update current playback volume
    if (this.currentAudioElement) {
      this.currentAudioElement.volume = this.isMuted ? 0 : volume;
    }
    
    // Update queued elements
    this.audioElementQueue.forEach(element => {
      element.volume = this.isMuted ? 0 : volume;
    });
  }

  /**
   * Get current volume
   */
  getVolume(): number {
    return this.currentVolume;
  }

  /**
   * Mute audio
   * Requirement: 2.5
   */
  mute(): void {
    this.isMuted = true;
    this.log('Muted');
    
    if (this.currentAudioElement) {
      this.currentAudioElement.volume = 0;
    }
    
    this.audioElementQueue.forEach(element => {
      element.volume = 0;
    });
  }

  /**
   * Unmute audio
   * Requirement: 2.5
   */
  unmute(): void {
    this.isMuted = false;
    this.log('Unmuted');
    
    if (this.currentAudioElement) {
      this.currentAudioElement.volume = this.currentVolume;
    }
    
    this.audioElementQueue.forEach(element => {
      element.volume = this.currentVolume;
    });
  }

  /**
   * Check if audio is muted
   */
  isMutedState(): boolean {
    return this.isMuted;
  }

  /**
   * Get current playback state
   */
  getState(): PlaybackState {
    return this.currentState;
  }

  /**
   * Check if currently playing
   */
  isPlaying(): boolean {
    return this.currentState === PlaybackState.PLAYING;
  }

  /**
   * Get buffered audio duration estimate (in seconds)
   */
  getBufferedDuration(): number {
    // Rough estimate: assume 128kbps bitrate for MP3
    const avgBitrate = 128 * 1024 / 8; // bytes per second
    return this.totalBufferedBytes / avgBitrate;
  }

  /**
   * Cleanup resources
   */
  dispose(): void {
    this.log('Disposing AudioOutputHandler');
    this.stop();
    
    if (this.audioContext) {
      this.audioContext.close();
      this.audioContext = null;
    }
  }

  // Private methods

  /**
   * Start buffering countdown
   */
  private startBuffering(): void {
    this.isBuffering = true;
    this.bufferStartTime = Date.now();
    this.updateState(PlaybackState.BUFFERING);
    
    this.log('Started buffering', { 
      requiredSeconds: this.config.initialBufferSeconds 
    });
  }

  /**
   * Check if buffer is ready and start playback
   * Requirement: 2.4 (2s initial buffer)
   */
  private checkBufferAndPlay(): void {
    if (!this.isBuffering || this.playbackStarted) {
      return;
    }
    
    const bufferedDuration = this.getBufferedDuration();
    const elapsedTime = (Date.now() - this.bufferStartTime) / 1000;
    
    this.log('Checking buffer', { 
      bufferedDuration, 
      required: this.config.initialBufferSeconds,
      elapsedTime,
    });
    
    // Emit buffering progress
    if (this.events.onBuffering) {
      this.events.onBuffering(bufferedDuration, this.config.initialBufferSeconds);
    }
    
    // Start playback if we have enough buffer OR if we've waited too long
    // BUT stay in BUFFERING state until we actually start playing
    if (bufferedDuration >= this.config.initialBufferSeconds || elapsedTime > 5.0) {
      this.log('Buffer ready, starting playback', { bufferedDuration });
      this.isBuffering = false;
      // Note: play() will transition to PLAYING state
      this.play();
    }
  }

  /**
   * Play next chunk from queue
   */
  private async playNextChunk(): Promise<void> {
    if (this.audioQueue.length === 0) {
      this.log('Queue empty, playback will resume when more chunks arrive');
      this.updateState(PlaybackState.IDLE);
      this.playbackStarted = false;
      return;
    }
    
    const chunk = this.audioQueue.shift();
    if (!chunk) return;
    
    this.totalBufferedBytes -= chunk.size;
    
    try {
      const audioElement = await this.createAudioElement(chunk);
      this.currentAudioElement = audioElement;
      this.audioElementQueue.push(audioElement);
      
      // Set up event handlers
      audioElement.onended = () => {
        this.log('Audio chunk finished playing');
        this.removeAudioElement(audioElement);
        
        // Play next chunk if available
        if (this.currentState === PlaybackState.PLAYING) {
          this.playNextChunk();
        }
      };
      
      audioElement.onerror = (event) => {
        this.log('Audio playback error', event, 'error');
        this.removeAudioElement(audioElement);
        
        this.handleError({
          type: 'playback_error',
          message: 'Audio playback failed',
          originalError: new Error('HTMLAudioElement error'),
        });
      };
      
      // Start playback
      await audioElement.play();
      this.log('Started playing chunk', { 
        duration: audioElement.duration,
        queueLength: this.audioQueue.length,
      });
      
    } catch (error) {
      this.handleError({
        type: 'playback_error',
        message: 'Failed to play audio chunk',
        originalError: error as Error,
      });
    }
  }

  /**
   * Create audio element from blob
   * Requirement: 2.8 (Support multiple audio formats)
   */
  private async createAudioElement(blob: Blob): Promise<HTMLAudioElement> {
    const audioElement = new Audio();
    audioElement.volume = this.isMuted ? 0 : this.currentVolume;
    audioElement.preload = 'auto';
    
    // Try to detect format and validate
    const format = this.detectFormatFromBlob(blob);
    if (!format) {
      throw new Error('Unsupported audio format');
    }
    
    this.log('Creating audio element', { format: format.mimeType });
    
    // Create object URL for the blob
    const url = URL.createObjectURL(blob);
    audioElement.src = url;
    
    // Wait for audio to be ready
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        reject(new Error('Audio loading timeout'));
      }, 10000); // 10s timeout
      
      audioElement.oncanplay = () => {
        clearTimeout(timeout);
        resolve(audioElement);
      };
      
      audioElement.onerror = () => {
        clearTimeout(timeout);
        URL.revokeObjectURL(url);
        reject(new Error('Failed to load audio'));
      };
    });
  }

  /**
   * Remove audio element and clean up
   */
  private removeAudioElement(audioElement: HTMLAudioElement): void {
    const index = this.audioElementQueue.indexOf(audioElement);
    if (index !== -1) {
      this.audioElementQueue.splice(index, 1);
    }
    
    // Clean up object URL
    if (audioElement.src) {
      URL.revokeObjectURL(audioElement.src);
    }
    
    if (this.currentAudioElement === audioElement) {
      this.currentAudioElement = null;
    }
  }

  /**
   * Trim buffer to max size
   */
  private trimBuffer(): void {
    while (this.totalBufferedBytes > this.config.maxBufferSize && this.audioQueue.length > 1) {
      const removed = this.audioQueue.shift();
      if (removed) {
        this.totalBufferedBytes -= removed.size;
        this.log('Removed old chunk from buffer', { 
          size: removed.size, 
          remainingBuffer: this.totalBufferedBytes 
        });
      }
    }
  }

  /**
   * Detect audio format from ArrayBuffer (basic heuristic)
   * Requirement: 2.8
   */
  private detectAudioFormat(buffer: ArrayBuffer): string {
    const view = new Uint8Array(buffer);
    
    // Check MP3 (ID3 tag or MPEG sync)
    if (view.length >= 3) {
      if (view[0] === 0x49 && view[1] === 0x44 && view[2] === 0x33) {
        return 'audio/mpeg'; // ID3 tag
      }
      if (view[0] === 0xFF && (view[1] & 0xE0) === 0xE0) {
        return 'audio/mpeg'; // MPEG sync
      }
    }
    
    // Check WebM
    if (view.length >= 4) {
      if (view[0] === 0x1A && view[1] === 0x45 && view[2] === 0xDF && view[3] === 0xA3) {
        return 'audio/webm';
      }
    }
    
    // Check Ogg
    if (view.length >= 4) {
      if (view[0] === 0x4F && view[1] === 0x67 && view[2] === 0x67 && view[3] === 0x53) {
        return 'audio/ogg';
      }
    }
    
    // Default to MP3
    return 'audio/mpeg';
  }

  /**
   * Detect format from Blob
   */
  private detectFormatFromBlob(blob: Blob): AudioFormat | null {
    // Check blob type first
    if (blob.type) {
      const format = this.config.supportedFormats.find(f => 
        blob.type.includes(f.mimeType)
      );
      if (format) return format;
    }
    
    // Default to first supported format (MP3)
    return this.config.supportedFormats[0] || null;
  }

  /**
   * Update playback state and notify listeners
   */
  private updateState(newState: PlaybackState): void {
    if (this.currentState !== newState) {
      this.currentState = newState;
      this.log('Playback state changed', { state: newState });
      
      if (this.events.onStateChange) {
        this.events.onStateChange(newState);
      }
    }
  }

  /**
   * Handle error and notify listeners
   * Requirement: 2.6
   */
  private handleError(error: AudioOutputError): void {
    this.log('Audio output error', error, 'error');
    this.updateState(PlaybackState.ERROR);
    
    if (this.events.onError) {
      this.events.onError(error);
    }
  }

  /**
   * Debug logging
   */
  private log(message: string, data?: any, level: 'log' | 'warn' | 'error' = 'log'): void {
    if (this.config.debug) {
      const prefix = '[AudioOutputHandler]';
      if (data) {
        console[level](prefix, message, data);
      } else {
        console[level](prefix, message);
      }
    }
  }
}

/**
 * Factory function to create an AudioOutputHandler instance
 */
export function createAudioOutputHandler(
  config?: AudioOutputConfig,
  events?: AudioOutputEvents
): AudioOutputHandler {
  return new AudioOutputHandler(config, events);
}
