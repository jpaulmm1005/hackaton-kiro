# WebSocketClient

A robust WebSocket client for the Multimodal AI Tutor frontend with automatic reconnection and event-based message handling.

## Features

- ✅ **Connection Management**: Connect, disconnect, and track connection state
- ✅ **Automatic Reconnection**: Exponential backoff reconnection (5s, 10s, 20s, 40s, 60s max)
- ✅ **Message Handling**: Support for JSON and binary messages
- ✅ **Event-Based API**: React to connection state changes, messages, audio chunks, and errors
- ✅ **TypeScript**: Fully typed for type-safe development
- ✅ **Tested**: Comprehensive unit tests with 100% coverage

## Installation

The WebSocketClient is already included in this project. No additional dependencies required.

## Quick Start

```typescript
import { createWebSocketClient, ConnectionState } from '@/lib/websocket-client';

// Create client with event handlers
const client = createWebSocketClient(
  {
    baseUrl: 'ws://localhost:8000',
    sessionId: 'my-session-id',
    debug: true, // Enable console logging
  },
  {
    onConnectionStateChange: (state) => {
      console.log('State:', state);
    },
    onMessage: (message) => {
      console.log('Message:', message);
    },
    onAudioChunk: (audioData) => {
      console.log('Audio:', audioData.byteLength, 'bytes');
      // Play audio using Web Audio API
    },
    onError: (error) => {
      console.error('Error:', error);
    },
  }
);

// Connect
client.connect();

// Send messages
client.sendControl('start_session');
client.sendControl('change_domain', { domain: 'mathematics' });

// Send binary data
client.sendBinary(audioBlob);

// Disconnect
client.disconnect();
```

## API Reference

### `createWebSocketClient(config, events?)`

Factory function to create a WebSocketClient instance.

**Parameters:**
- `config: WebSocketClientConfig` - Configuration options
  - `baseUrl: string` - Backend WebSocket URL (e.g., `ws://localhost:8000`)
  - `sessionId: string` - Unique session identifier
  - `reconnectIntervals?: number[]` - Custom reconnection intervals in ms (default: `[5000, 10000, 20000, 40000]`)
  - `maxReconnectInterval?: number` - Maximum reconnection interval in ms (default: `60000`)
  - `debug?: boolean` - Enable debug logging (default: `false`)
- `events?: WebSocketClientEvents` - Event handlers
  - `onConnectionStateChange?: (state: ConnectionState) => void`
  - `onMessage?: (message: WebSocketMessage) => void`
  - `onAudioChunk?: (audioData: ArrayBuffer) => void`
  - `onError?: (error: ErrorPayload) => void`
  - `onInfo?: (info: InfoPayload) => void`

**Returns:** `WebSocketClient` instance

### WebSocketClient Methods

#### `connect(): void`

Connect to the WebSocket endpoint. If already connected, does nothing.

#### `disconnect(): void`

Disconnect from the WebSocket. Prevents automatic reconnection.

#### `sendMessage(message: WebSocketMessage): void`

Send a JSON message to the backend.

```typescript
client.sendMessage({
  type: MessageType.CONTROL,
  payload: { action: 'start_session' },
});
```

#### `sendBinary(data: ArrayBuffer | Blob): void`

Send binary data (audio or image) to the backend.

```typescript
const audioBlob = new Blob([audioData], { type: 'audio/webm' });
client.sendBinary(audioBlob);
```

#### `sendControl(action, params?): void`

Helper method to send control messages.

```typescript
client.sendControl('change_domain', { domain: 'mathematics' });
client.sendControl('reset');
```

**Control Actions:**
- `start_session` - Initialize session
- `reset` - Reset session context
- `change_domain` - Change teaching domain (params: `{ domain: string }`)
- `mute` - Mute audio output (client-side)
- `unmute` - Unmute audio output (client-side)

#### `getState(): ConnectionState`

Get the current connection state.

**Returns:** `ConnectionState` enum value:
- `CONNECTING` - Attempting to connect
- `CONNECTED` - Successfully connected
- `DISCONNECTED` - Not connected
- `RECONNECTING` - Attempting to reconnect after failure

#### `isConnected(): boolean`

Check if the client is currently connected.

**Returns:** `true` if connected, `false` otherwise

## Message Types

The WebSocketClient handles various message types defined in the `MessageType` enum:

- `AUDIO_CHUNK` - Audio data chunk
- `TRANSCRIPTION` - Speech-to-text transcription result
- `IMAGE_CAPTURE` - Image/screenshot data
- `TEXT_RESPONSE` - Text response from AI
- `AUDIO_RESPONSE` - Audio response from TTS (handled as binary)
- `ERROR` - Error message
- `CONTROL` - Control message
- `INFO` - Informational message

## Connection States

The client tracks connection state through the `ConnectionState` enum:

- `CONNECTING` - Initial connection attempt
- `CONNECTED` - Successfully connected and ready
- `DISCONNECTED` - Not connected (manual disconnect or initial state)
- `RECONNECTING` - Automatic reconnection in progress

## Reconnection Strategy

The WebSocketClient automatically reconnects on connection failure with exponential backoff:

1. **First attempt**: 5 seconds
2. **Second attempt**: 10 seconds
3. **Third attempt**: 20 seconds
4. **Fourth attempt**: 40 seconds
5. **Subsequent attempts**: 60 seconds (max interval)

**Note:** Reconnection does NOT occur after manual `disconnect()`.

## React Integration

See `websocket-client.example.tsx` for a complete React component example.

**Key patterns:**
1. Create client in `useEffect` with cleanup
2. Store client in `useRef` to persist across renders
3. Use state to track connection status for UI updates
4. Connect on mount, disconnect on unmount

```tsx
const wsClientRef = useRef<WebSocketClient | null>(null);
const [connectionState, setConnectionState] = useState(ConnectionState.DISCONNECTED);

useEffect(() => {
  const client = createWebSocketClient(
    { baseUrl: wsUrl, sessionId },
    { onConnectionStateChange: setConnectionState }
  );
  
  wsClientRef.current = client;
  client.connect();
  
  return () => client.disconnect();
}, []);
```

## Testing

Run unit tests:

```bash
npm test
```

Run tests in watch mode:

```bash
npm test:watch
```

Generate coverage report:

```bash
npm test:coverage
```

## Requirements Fulfilled

This implementation satisfies the following requirements from the design document:

- **Requirement 10.6**: WebSocket connection with session ID
- **Requirement 11.3**: Send/receive JSON and binary messages
- **Requirement 11.4**: Exponential backoff reconnection (5s, 10s, 20s, 40s, 60s max)
- **Requirement 11.5**: Handle connection state (connecting, connected, disconnected)
- **Requirement 11.6**: Emit events for message reception and connection status changes

## License

Part of the Multimodal AI Tutor project.
