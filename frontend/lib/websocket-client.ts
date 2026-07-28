/**
 * WebSocketClient for Multimodal AI Tutor
 * Handles WebSocket connection to backend with automatic reconnection
 * 
 * Requirements: 10.6, 11.3, 11.4, 11.5, 11.6
 */

export enum ConnectionState {
  CONNECTING = 'connecting',
  CONNECTED = 'connected',
  DISCONNECTED = 'disconnected',
  RECONNECTING = 'reconnecting',
}

export enum MessageType {
  AUDIO_CHUNK = 'audio_chunk',
  TRANSCRIPTION = 'transcription',
  IMAGE_CAPTURE = 'image_capture',
  TEXT_RESPONSE = 'text_response',
  AUDIO_RESPONSE = 'audio_response',
  ERROR = 'error',
  CONTROL = 'control',
  INFO = 'info',
  /** Audio and a screenshot in one turn, processed in parallel by the backend */
  AUDIO_VISUAL = 'audio_visual',
  /** The synthesised reply is fully sent; no more binary frames for this turn */
  AUDIO_COMPLETE = 'audio_complete',
}

/**
 * Encode a blob as base64 without the `data:` prefix.
 */
export function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const result = reader.result as string;
      resolve(result.slice(result.indexOf(',') + 1));
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

export interface WebSocketMessage {
  type: MessageType;
  payload: any;
  timestamp?: string;
}

export interface ErrorPayload {
  module: string;
  error_type: string;
  message: string;
  text_fallback?: string;
}

export interface ControlPayload {
  action:
    | 'start_session'
    | 'reset'
    | 'change_domain'
    | 'mute'
    | 'unmute'
    // Target language and CEFR level for the language-learning domain
    | 'set_language'
    // Privacy consent (Requirements 13.7, 13.8, 13.9)
    | 'set_visual_consent'
    | 'set_history_consent'
    // A screen started or stopped being shared, so the tutor knows whether it
    // still has eyes on anything
    | 'set_screen_sharing';
  params?: Record<string, any>;
}

export interface InfoPayload {
  message: string;
  status?: string;
  [key: string]: any;
}

/**
 * Event handlers for WebSocket events
 */
export interface WebSocketClientEvents {
  onConnectionStateChange?: (state: ConnectionState) => void;
  onMessage?: (message: WebSocketMessage) => void;
  onAudioChunk?: (audioData: ArrayBuffer) => void;
  onError?: (error: ErrorPayload) => void;
  onInfo?: (info: InfoPayload) => void;
  /** Every chunk of the current reply has arrived */
  onAudioComplete?: () => void;
}

/**
 * Configuration options for WebSocketClient
 */
export interface WebSocketClientConfig {
  baseUrl: string;
  sessionId: string;
  /**
   * Shared secret the backend expects when ACCESS_TOKEN is configured there.
   * Without it a deployed socket is open to anyone who finds the URL.
   */
  accessToken?: string;
  reconnectIntervals?: number[]; // Exponential backoff intervals in milliseconds
  maxReconnectInterval?: number; // Maximum interval between reconnection attempts
  debug?: boolean;
}

/**
 * WebSocketClient manages the WebSocket connection to the backend
 * 
 * Features:
 * - Automatic reconnection with exponential backoff
 * - Connection state management
 * - JSON and binary message handling
 * - Event-based message reception
 */
export class WebSocketClient {
  private ws: WebSocket | null = null;
  private config: Required<WebSocketClientConfig>;
  private events: WebSocketClientEvents;
  private currentState: ConnectionState = ConnectionState.DISCONNECTED;
  private reconnectAttempt: number = 0;
  private reconnectTimeout: NodeJS.Timeout | null = null;
  private isManualDisconnect: boolean = false;

  constructor(config: WebSocketClientConfig, events: WebSocketClientEvents = {}) {
    this.config = {
      baseUrl: config.baseUrl,
      sessionId: config.sessionId,
      accessToken: config.accessToken || '',
      reconnectIntervals: config.reconnectIntervals || [5000, 10000, 20000, 40000], // 5s, 10s, 20s, 40s
      maxReconnectInterval: config.maxReconnectInterval || 60000, // 60s max
      debug: config.debug || false,
    };
    this.events = events;
    
    this.log('WebSocketClient initialized', { sessionId: config.sessionId });
  }

  /**
   * Connect to WebSocket endpoint
   * Requirements: 11.3, 11.4
   */
  connect(): void {
    if (this.ws && (this.ws.readyState === WebSocket.CONNECTING || this.ws.readyState === WebSocket.OPEN)) {
      this.log('WebSocket already connected or connecting');
      return;
    }

    this.isManualDisconnect = false;
    this.updateState(ConnectionState.CONNECTING);

    const wsUrl = this.config.accessToken
      ? `${this.config.baseUrl}/ws/${this.config.sessionId}?token=${encodeURIComponent(this.config.accessToken)}`
      : `${this.config.baseUrl}/ws/${this.config.sessionId}`;
    // The token is deliberately kept out of the log line
    this.log('Connecting to WebSocket', { url: `${this.config.baseUrl}/ws/${this.config.sessionId}` });

    try {
      this.ws = new WebSocket(wsUrl);
      
      this.ws.binaryType = 'arraybuffer'; // Handle binary data as ArrayBuffer
      
      this.ws.onopen = this.handleOpen.bind(this);
      this.ws.onmessage = this.handleMessage.bind(this);
      this.ws.onerror = this.handleError.bind(this);
      this.ws.onclose = this.handleClose.bind(this);
    } catch (error) {
      this.log('Failed to create WebSocket connection', error, 'error');
      this.handleConnectionFailure();
    }
  }

  /**
   * Disconnect from WebSocket
   */
  disconnect(): void {
    this.log('Manually disconnecting WebSocket');
    this.isManualDisconnect = true;
    this.clearReconnectTimeout();
    
    if (this.ws) {
      this.ws.close(1000, 'Client disconnect');
      this.ws = null;
    }
    
    this.updateState(ConnectionState.DISCONNECTED);
  }

  /**
   * Send JSON message to backend
   * Requirement: 11.5
   */
  sendMessage(message: WebSocketMessage): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      this.log('Cannot send message: WebSocket not connected', null, 'warn');
      return;
    }

    try {
      const payload = JSON.stringify(message);
      this.ws.send(payload);
      this.log('Sent JSON message', { type: message.type });
    } catch (error) {
      this.log('Failed to send JSON message', error, 'error');
    }
  }

  /**
   * Send binary data to backend (audio or image)
   * Requirement: 11.5
   */
  sendBinary(data: ArrayBuffer | Blob): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      this.log('Cannot send binary: WebSocket not connected', null, 'warn');
      return;
    }

    try {
      this.ws.send(data);
      const size = data instanceof Blob ? data.size : data.byteLength;
      this.log('Sent binary data', { size });
    } catch (error) {
      this.log('Failed to send binary data', error, 'error');
    }
  }

  /**
   * Send control message to backend
   */
  sendControl(action: ControlPayload['action'], params?: Record<string, any>): void {
    this.sendMessage({
      type: MessageType.CONTROL,
      payload: { action, params },
    });
  }

  /**
   * Send a typed question.
   *
   * It takes the same path as a spoken one minus the transcription step, so
   * the answer comes back as speech either way.
   */
  sendText(text: string): void {
    this.sendMessage({
      type: MessageType.TRANSCRIPTION,
      payload: text,
    });
  }

  /**
   * Send an utterance together with a screenshot so the backend can analyze
   * both in parallel (Requirements 6.3, 15.3).
   *
   * Binary frames carry no metadata, so a combined turn travels as JSON with
   * base64 payloads instead of two separate frames the server cannot correlate.
   */
  async sendAudioVisual(audio: Blob, image: Blob): Promise<void> {
    const [audioBase64, imageBase64] = await Promise.all([
      blobToBase64(audio),
      blobToBase64(image),
    ]);

    this.sendMessage({
      type: MessageType.AUDIO_VISUAL,
      payload: { audio: audioBase64, image: imageBase64 },
    });
  }

  /**
   * Get current connection state
   */
  getState(): ConnectionState {
    return this.currentState;
  }

  /**
   * Check if connected
   */
  isConnected(): boolean {
    return this.currentState === ConnectionState.CONNECTED;
  }

  // Private methods

  private handleOpen(event: Event): void {
    this.log('WebSocket connected');
    this.reconnectAttempt = 0; // Reset reconnection counter
    this.updateState(ConnectionState.CONNECTED);
  }

  private handleMessage(event: MessageEvent): void {
    // Handle binary data (audio chunks)
    if (event.data instanceof ArrayBuffer) {
      this.log('Received binary data', { size: event.data.byteLength });
      
      if (this.events.onAudioChunk) {
        this.events.onAudioChunk(event.data);
      }
      return;
    }

    // Handle JSON messages
    if (typeof event.data === 'string') {
      try {
        const message = JSON.parse(event.data) as WebSocketMessage;
        this.log('Received JSON message', { type: message.type });

        // Emit generic message event
        if (this.events.onMessage) {
          this.events.onMessage(message);
        }

        // Emit specific events based on message type
        if (message.type === MessageType.ERROR && this.events.onError) {
          this.events.onError(message.payload as ErrorPayload);
        } else if (message.type === MessageType.INFO && this.events.onInfo) {
          this.events.onInfo(message.payload as InfoPayload);
        } else if (
          message.type === MessageType.AUDIO_COMPLETE &&
          this.events.onAudioComplete
        ) {
          this.events.onAudioComplete();
        }
      } catch (error) {
        this.log('Failed to parse JSON message', error, 'error');
      }
    }
  }

  private handleError(event: Event): void {
    this.log('WebSocket error', event, 'error');
  }

  private handleClose(event: CloseEvent): void {
    this.log('WebSocket closed', { code: event.code, reason: event.reason });
    
    this.ws = null;
    
    // Don't reconnect if it was a manual disconnect
    if (this.isManualDisconnect) {
      this.updateState(ConnectionState.DISCONNECTED);
      return;
    }

    // Attempt reconnection
    this.handleConnectionFailure();
  }

  /**
   * Handle connection failure and schedule reconnection
   * Implements exponential backoff: 5s, 10s, 20s, 40s, 60s (max)
   * Requirement: 11.4
   */
  private handleConnectionFailure(): void {
    this.updateState(ConnectionState.RECONNECTING);

    // Calculate reconnect delay with exponential backoff
    let delay: number;
    if (this.reconnectAttempt < this.config.reconnectIntervals.length) {
      delay = this.config.reconnectIntervals[this.reconnectAttempt];
    } else {
      delay = this.config.maxReconnectInterval;
    }

    this.log('Scheduling reconnection', { attempt: this.reconnectAttempt + 1, delayMs: delay });

    this.reconnectTimeout = setTimeout(() => {
      this.reconnectAttempt++;
      this.connect();
    }, delay);
  }

  private clearReconnectTimeout(): void {
    if (this.reconnectTimeout) {
      clearTimeout(this.reconnectTimeout);
      this.reconnectTimeout = null;
    }
  }

  private updateState(newState: ConnectionState): void {
    if (this.currentState !== newState) {
      this.currentState = newState;
      this.log('Connection state changed', { state: newState });
      
      if (this.events.onConnectionStateChange) {
        this.events.onConnectionStateChange(newState);
      }
    }
  }

  private log(message: string, data?: any, level: 'log' | 'warn' | 'error' = 'log'): void {
    if (this.config.debug) {
      const prefix = '[WebSocketClient]';
      if (data) {
        console[level](prefix, message, data);
      } else {
        console[level](prefix, message);
      }
    }
  }
}

/**
 * Factory function to create a WebSocketClient instance
 */
export function createWebSocketClient(
  config: WebSocketClientConfig,
  events?: WebSocketClientEvents
): WebSocketClient {
  return new WebSocketClient(config, events);
}
