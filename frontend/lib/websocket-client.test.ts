/**
 * Unit tests for WebSocketClient
 * Tests connection management, message handling, and reconnection logic
 */

import { WebSocketClient, ConnectionState, MessageType, WebSocketClientEvents } from './websocket-client';

// Mock WebSocket
class MockWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  readyState: number = MockWebSocket.CONNECTING;
  binaryType: string = 'arraybuffer';
  url: string;
  
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  private sentMessages: any[] = [];

  constructor(url: string) {
    this.url = url;
    // Simulate connection after a short delay
    setTimeout(() => {
      this.readyState = MockWebSocket.OPEN;
      if (this.onopen) {
        this.onopen(new Event('open'));
      }
    }, 10);
  }

  send(data: any): void {
    if (this.readyState !== MockWebSocket.OPEN) {
      throw new Error('WebSocket is not open');
    }
    this.sentMessages.push(data);
  }

  close(code?: number, reason?: string): void {
    this.readyState = MockWebSocket.CLOSED;
    if (this.onclose) {
      this.onclose(new CloseEvent('close', { code: code || 1000, reason: reason || '' }));
    }
  }

  // Test helper methods
  simulateMessage(data: string | ArrayBuffer): void {
    if (this.onmessage) {
      this.onmessage(new MessageEvent('message', { data }));
    }
  }

  simulateError(): void {
    if (this.onerror) {
      this.onerror(new Event('error'));
    }
  }

  getSentMessages(): any[] {
    return this.sentMessages;
  }
}

// Mock global WebSocket
(global as any).WebSocket = MockWebSocket;

describe('WebSocketClient', () => {
  let client: WebSocketClient;
  let events: WebSocketClientEvents;
  let stateChanges: ConnectionState[];
  let receivedMessages: any[];
  let receivedAudioChunks: ArrayBuffer[];
  let receivedErrors: any[];
  let receivedInfo: any[];

  beforeEach(() => {
    stateChanges = [];
    receivedMessages = [];
    receivedAudioChunks = [];
    receivedErrors = [];
    receivedInfo = [];

    events = {
      onConnectionStateChange: (state) => stateChanges.push(state),
      onMessage: (message) => receivedMessages.push(message),
      onAudioChunk: (data) => receivedAudioChunks.push(data),
      onError: (error) => receivedErrors.push(error),
      onInfo: (info) => receivedInfo.push(info),
    };

    jest.useFakeTimers();
  });

  afterEach(() => {
    if (client) {
      client.disconnect();
    }
    jest.useRealTimers();
  });

  describe('Connection Management', () => {
    test('should connect to WebSocket endpoint with session ID', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
          debug: true,
        },
        events
      );

      client.connect();

      // Should transition to CONNECTING state
      expect(stateChanges).toContain(ConnectionState.CONNECTING);
    });

    test('should transition to CONNECTED state when connection opens', async () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      client.connect();

      // Wait for connection to open (mocked delay)
      jest.advanceTimersByTime(20);

      expect(stateChanges).toContain(ConnectionState.CONNECTED);
      expect(client.isConnected()).toBe(true);
      expect(client.getState()).toBe(ConnectionState.CONNECTED);
    });

    test('should not connect if already connected', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      client.connect();
      jest.advanceTimersByTime(20);

      stateChanges = []; // Clear state changes

      client.connect(); // Try to connect again

      // Should not have additional state changes
      expect(stateChanges.length).toBe(0);
    });

    test('should disconnect and transition to DISCONNECTED state', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      client.connect();
      jest.advanceTimersByTime(20);

      stateChanges = []; // Clear state changes

      client.disconnect();

      expect(stateChanges).toContain(ConnectionState.DISCONNECTED);
      expect(client.isConnected()).toBe(false);
    });
  });

  describe('Message Handling', () => {
    beforeEach(() => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      client.connect();
      jest.advanceTimersByTime(20); // Wait for connection
    });

    test('should send JSON messages', () => {
      client.sendMessage({
        type: MessageType.CONTROL,
        payload: { action: 'start_session' },
      });

      const ws = (client as any).ws as MockWebSocket;
      const sentMessages = ws.getSentMessages();

      expect(sentMessages.length).toBe(1);
      
      const parsed = JSON.parse(sentMessages[0]);
      expect(parsed.type).toBe(MessageType.CONTROL);
      expect(parsed.payload.action).toBe('start_session');
    });

    test('should send binary data', () => {
      const binaryData = new ArrayBuffer(1024);
      client.sendBinary(binaryData);

      const ws = (client as any).ws as MockWebSocket;
      const sentMessages = ws.getSentMessages();

      expect(sentMessages.length).toBe(1);
      expect(sentMessages[0]).toBe(binaryData);
    });

    test('should receive JSON messages', () => {
      const ws = (client as any).ws as MockWebSocket;
      
      const message = {
        type: MessageType.INFO,
        payload: { message: 'Session started' },
      };

      ws.simulateMessage(JSON.stringify(message));

      expect(receivedMessages.length).toBe(1);
      expect(receivedMessages[0].type).toBe(MessageType.INFO);
      expect(receivedInfo.length).toBe(1);
      expect(receivedInfo[0].message).toBe('Session started');
    });

    test('should receive binary audio chunks', () => {
      const ws = (client as any).ws as MockWebSocket;
      
      const audioData = new ArrayBuffer(4096);
      ws.simulateMessage(audioData);

      expect(receivedAudioChunks.length).toBe(1);
      expect(receivedAudioChunks[0].byteLength).toBe(4096);
    });

    test('should handle error messages', () => {
      const ws = (client as any).ws as MockWebSocket;
      
      const errorMessage = {
        type: MessageType.ERROR,
        payload: {
          module: 'audio_processor',
          error_type: 'transcription_failed',
          message: 'Audio transcription failed',
        },
      };

      ws.simulateMessage(JSON.stringify(errorMessage));

      expect(receivedErrors.length).toBe(1);
      expect(receivedErrors[0].module).toBe('audio_processor');
      expect(receivedErrors[0].error_type).toBe('transcription_failed');
    });

    test('should send control messages with helper method', () => {
      client.sendControl('change_domain', { domain: 'mathematics' });

      const ws = (client as any).ws as MockWebSocket;
      const sentMessages = ws.getSentMessages();

      expect(sentMessages.length).toBe(1);
      
      const parsed = JSON.parse(sentMessages[0]);
      expect(parsed.type).toBe(MessageType.CONTROL);
      expect(parsed.payload.action).toBe('change_domain');
      expect(parsed.payload.params.domain).toBe('mathematics');
    });
  });

  describe('Reconnection Logic', () => {
    test('should attempt reconnection with exponential backoff (5s, 10s, 20s, 40s, 60s max)', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
          reconnectIntervals: [5000, 10000, 20000, 40000],
          maxReconnectInterval: 60000,
        },
        events
      );

      client.connect();
      jest.advanceTimersByTime(20); // Initial connection

      stateChanges = []; // Clear state changes

      // Simulate connection close (not manual disconnect)
      const ws = (client as any).ws as MockWebSocket;
      ws.close(1006, 'Connection lost');

      // Should transition to RECONNECTING
      expect(stateChanges).toContain(ConnectionState.RECONNECTING);

      // First reconnect attempt after 5s
      jest.advanceTimersByTime(5000);
      expect(stateChanges.filter(s => s === ConnectionState.CONNECTING).length).toBe(1);

      // Simulate failure again
      const ws2 = (client as any).ws as MockWebSocket;
      ws2.close(1006, 'Connection lost');

      // Second reconnect attempt after 10s
      jest.advanceTimersByTime(10000);
      expect(stateChanges.filter(s => s === ConnectionState.CONNECTING).length).toBe(2);

      // Simulate failure again
      const ws3 = (client as any).ws as MockWebSocket;
      ws3.close(1006, 'Connection lost');

      // Third reconnect attempt after 20s
      jest.advanceTimersByTime(20000);
      expect(stateChanges.filter(s => s === ConnectionState.CONNECTING).length).toBe(3);

      // Simulate failure again
      const ws4 = (client as any).ws as MockWebSocket;
      ws4.close(1006, 'Connection lost');

      // Fourth reconnect attempt after 40s
      jest.advanceTimersByTime(40000);
      expect(stateChanges.filter(s => s === ConnectionState.CONNECTING).length).toBe(4);

      // Simulate failure again
      const ws5 = (client as any).ws as MockWebSocket;
      ws5.close(1006, 'Connection lost');

      // Fifth reconnect attempt should use max interval (60s)
      jest.advanceTimersByTime(60000);
      expect(stateChanges.filter(s => s === ConnectionState.CONNECTING).length).toBe(5);
    });

    test('should not reconnect after manual disconnect', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      client.connect();
      jest.advanceTimersByTime(20);

      stateChanges = [];

      client.disconnect();

      // Should transition to DISCONNECTED, not RECONNECTING
      expect(stateChanges).toContain(ConnectionState.DISCONNECTED);
      expect(stateChanges).not.toContain(ConnectionState.RECONNECTING);

      // Advance time and verify no reconnection attempts
      jest.advanceTimersByTime(10000);
      expect(stateChanges.filter(s => s === ConnectionState.CONNECTING).length).toBe(0);
    });

    test('should reset reconnection counter after successful connection', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
          reconnectIntervals: [5000, 10000],
        },
        events
      );

      client.connect();
      jest.advanceTimersByTime(20);

      // Simulate connection failure
      const ws1 = (client as any).ws as MockWebSocket;
      ws1.close(1006, 'Connection lost');

      // First reconnect after 5s
      jest.advanceTimersByTime(5000);
      jest.advanceTimersByTime(20); // Wait for connection

      stateChanges = [];

      // Simulate another failure
      const ws2 = (client as any).ws as MockWebSocket;
      ws2.close(1006, 'Connection lost');

      // Should reset to first interval (5s) since previous connection succeeded
      jest.advanceTimersByTime(5000);
      expect(stateChanges).toContain(ConnectionState.CONNECTING);
    });
  });

  describe('Connection State', () => {
    test('should emit connection state changes', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      expect(stateChanges.length).toBe(0);

      client.connect();
      expect(stateChanges).toContain(ConnectionState.CONNECTING);

      jest.advanceTimersByTime(20);
      expect(stateChanges).toContain(ConnectionState.CONNECTED);

      client.disconnect();
      expect(stateChanges).toContain(ConnectionState.DISCONNECTED);
    });

    test('should provide current connection state', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      expect(client.getState()).toBe(ConnectionState.DISCONNECTED);

      client.connect();
      expect(client.getState()).toBe(ConnectionState.CONNECTING);

      jest.advanceTimersByTime(20);
      expect(client.getState()).toBe(ConnectionState.CONNECTED);
      expect(client.isConnected()).toBe(true);

      client.disconnect();
      expect(client.getState()).toBe(ConnectionState.DISCONNECTED);
      expect(client.isConnected()).toBe(false);
    });
  });

  describe('Error Handling', () => {
    test('should not send messages when disconnected', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      // Try to send without connecting
      client.sendMessage({
        type: MessageType.CONTROL,
        payload: { action: 'start_session' },
      });

      // Should not throw, just log warning (no messages sent)
      expect((client as any).ws).toBeNull();
    });

    test('should handle invalid JSON messages gracefully', () => {
      client = new WebSocketClient(
        {
          baseUrl: 'ws://localhost:8000',
          sessionId: 'test-session-123',
        },
        events
      );

      client.connect();
      jest.advanceTimersByTime(20);

      const ws = (client as any).ws as MockWebSocket;
      
      // Send invalid JSON
      ws.simulateMessage('{ invalid json }');

      // Should not crash, message should not be received
      expect(receivedMessages.length).toBe(0);
    });
  });
});
