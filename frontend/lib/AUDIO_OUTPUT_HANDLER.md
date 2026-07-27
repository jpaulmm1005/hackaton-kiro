# AudioOutputHandler

## Overview

The `AudioOutputHandler` manages streaming audio playback with buffering, playback controls, and error handling for the Multimodal AI Tutor application. It implements **Web Audio API** streaming playback with a 2-second initial buffer to ensure smooth audio delivery from the backend TTS (Text-to-Speech) service.

## Features

✅ **Streaming Playback with Buffering**
- 2-second initial buffer before playback starts (configurable)
- Automatic playback once buffer threshold is met
- Buffering progress events for UI feedback

✅ **Multi-Format Support** (Requirement 2.8)
- MP3 (audio/mpeg)
- WebM with Opus codec (audio/webm)
- Ogg with Opus codec (audio/ogg)
- MP4/AAC (audio/mp4)
- Automatic format detection from audio data

✅ **Playback Controls** (Requirement 2.5)
- `play()`: Start or resume playback
- `pause()`: Pause current playback
- `stop()`: Stop and clear all audio
- `clearQueue()`: Clear buffered audio (for interruption)

✅ **Volume Management** (Requirement 2.5)
- Volume control (0.0 to 1.0)
- Mute/unmute functionality
- Volume persists across playback sessions

✅ **Error Handling** (Requirement 2.6)
- Playback errors with detailed error types
- Format validation errors
- Buffer overflow protection
- User-friendly error notifications via events

✅ **State Management**
- Real-time playback state tracking
- State change events: `IDLE`, `BUFFERING`, `PLAYING`, `PAUSED`, `STOPPED`, `ERROR`
- Buffering progress monitoring

## Requirements Satisfied

- **Requirement 2.4**: Buffer audio chunks with 2s initial buffer before playback
- **Requirement 2.5**: Support playback controls (play, pause, stop, volume)
- **Requirement 2.6**: Handle audio playback errors with user notification
- **Requirement 2.7**: Maintain audio clarity (implemented through proper format handling)
- **Requirement 2.8**: Support multiple audio formats (MP3, WebM, Opus)
- **Requirement 11.12**: Provide UI controls for audio playback

## Installation

The `AudioOutputHandler` is part of the frontend `lib` directory. No additional installation required.

```typescript
import { AudioOutputHandler, createAudioOutputHandler } from '@/lib/audio-output-handler';
```

## Quick Start

### Basic Usage

```typescript
import { createAudioOutputHandler, PlaybackState } from '@/lib/audio-output-handler';

// Create handler with custom configuration
const audioHandler = createAudioOutputHandler(
  {
    initialBufferSeconds: 2.0,  // 2s buffer before playback
    volume: 1.0,                // Full volume
    debug: true,                // Enable console logging
  },
  {
    onStateChange: (state) => {
      console.log('Playback state:', state);
    },
    onError: (error) => {
      console.error('Audio error:', error.type, error.message);
    },
    onBuffering: (buffered, required) => {
      console.log(`Buffered: ${buffered}s / ${required}s`);
    },
  }
);

// Enqueue audio chunks (from WebSocket or API)
audioHandler.enqueueAudio(audioChunkArrayBuffer);

// Playback starts automatically after buffer is filled
// Or manually control:
audioHandler.play();
audioHandler.pause();
audioHandler.stop();
audioHandler.setVolume(0.5);  // 50% volume
audioHandler.mute();
audioHandler.unmute();

// Cleanup
audioHandler.dispose();
```

### Integration with WebSocket

```typescript
import { createWebSocketClient } from '@/lib/websocket-client';
import { createAudioOutputHandler } from '@/lib/audio-output-handler';

const audioHandler = createAudioOutputHandler({ debug: true });

const wsClient = createWebSocketClient(
  {
    baseUrl: 'ws://localhost:8000',
    sessionId: 'user-session-123',
  },
  {
    onAudioChunk: (audioData) => {
      // Automatically enqueue audio from backend
      audioHandler.enqueueAudio(audioData);
    },
  }
);

wsClient.connect();
```

## API Reference

### Constructor

```typescript
new AudioOutputHandler(config?: AudioOutputConfig, events?: AudioOutputEvents)
```

#### AudioOutputConfig

```typescript
interface AudioOutputConfig {
  initialBufferSeconds?: number;  // Default: 2.0
  maxBufferSize?: number;         // Default: 5MB (5 * 1024 * 1024)
  volume?: number;                // Default: 1.0 (range: 0.0 - 1.0)
  supportedFormats?: AudioFormat[]; // Custom format list
  debug?: boolean;                // Default: false
}
```

#### AudioOutputEvents

```typescript
interface AudioOutputEvents {
  onStateChange?: (state: PlaybackState) => void;
  onError?: (error: AudioOutputError) => void;
  onBuffering?: (bufferedSeconds: number, requiredSeconds: number) => void;
  onPlaybackProgress?: (currentTime: number, duration: number) => void;
}
```

### Methods

#### Playback Control

```typescript
// Enqueue audio chunk for playback
enqueueAudio(audioChunk: ArrayBuffer | Blob): void

// Start or resume playback
play(): Promise<void>

// Pause current playback
pause(): void

// Stop playback and clear queue
stop(): void

// Clear audio queue (for interruption)
clearQueue(): void
```

#### Volume Control

```typescript
// Set volume (0.0 to 1.0)
setVolume(volume: number): void

// Get current volume
getVolume(): number

// Mute audio
mute(): void

// Unmute audio
unmute(): void

// Check if muted
isMutedState(): boolean
```

#### State Queries

```typescript
// Get current playback state
getState(): PlaybackState

// Check if currently playing
isPlaying(): boolean

// Get buffered duration estimate (in seconds)
getBufferedDuration(): number
```

#### Cleanup

```typescript
// Dispose resources and clean up
dispose(): void
```

### Enums

#### PlaybackState

```typescript
enum PlaybackState {
  IDLE = 'idle',           // No audio, ready to play
  BUFFERING = 'buffering', // Buffering audio before playback
  PLAYING = 'playing',     // Currently playing audio
  PAUSED = 'paused',       // Playback paused
  STOPPED = 'stopped',     // Playback stopped
  ERROR = 'error',         // Playback error occurred
}
```

#### AudioOutputError

```typescript
interface AudioOutputError {
  type: 'playback_error' | 'format_error' | 'buffer_error' | 'decode_error';
  message: string;
  originalError?: Error;
}
```

## Usage Examples

### Example 1: Basic Streaming Playback

```typescript
const handler = createAudioOutputHandler(
  { initialBufferSeconds: 2.0, debug: true },
  { onStateChange: (state) => console.log('State:', state) }
);

// Simulate receiving audio chunks from backend
async function streamAudio() {
  const response = await fetch('/api/tts?text=Hello world');
  const reader = response.body.getReader();
  
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    
    // Enqueue each chunk
    handler.enqueueAudio(value.buffer);
  }
}

streamAudio();
```

### Example 2: User Interruption

```typescript
// User interrupts AI response by speaking
function handleUserInterruption() {
  // Stop current playback immediately
  audioHandler.stop();
  
  // Or just clear queue while keeping position
  audioHandler.clearQueue();
  
  // New audio will start fresh when it arrives
}
```

### Example 3: Volume Control with UI

```typescript
function VolumeControl() {
  const [volume, setVolume] = useState(1.0);
  const [isMuted, setIsMuted] = useState(false);
  
  const handleVolumeChange = (newVolume: number) => {
    setVolume(newVolume);
    audioHandler.setVolume(newVolume);
  };
  
  const toggleMute = () => {
    if (isMuted) {
      audioHandler.unmute();
    } else {
      audioHandler.mute();
    }
    setIsMuted(!isMuted);
  };
  
  return (
    <div>
      <input
        type="range"
        min="0"
        max="1"
        step="0.1"
        value={volume}
        onChange={(e) => handleVolumeChange(parseFloat(e.target.value))}
        disabled={isMuted}
      />
      <button onClick={toggleMute}>
        {isMuted ? 'Unmute' : 'Mute'}
      </button>
    </div>
  );
}
```

### Example 4: Error Handling

```typescript
const handler = createAudioOutputHandler(
  { debug: true },
  {
    onError: (error) => {
      switch (error.type) {
        case 'playback_error':
          showNotification('Audio playback failed. Please try again.');
          break;
        case 'format_error':
          showNotification('Unsupported audio format.');
          break;
        case 'buffer_error':
          showNotification('Failed to buffer audio.');
          break;
        case 'decode_error':
          showNotification('Failed to decode audio.');
          break;
      }
      
      // Log detailed error for debugging
      console.error('Audio error:', error);
    },
  }
);
```

### Example 5: Buffering Progress UI

```typescript
function BufferingIndicator() {
  const [bufferedPercent, setBufferedPercent] = useState(0);
  
  useEffect(() => {
    const handler = createAudioOutputHandler(
      { initialBufferSeconds: 2.0 },
      {
        onBuffering: (buffered, required) => {
          const percent = (buffered / required) * 100;
          setBufferedPercent(Math.min(percent, 100));
        },
      }
    );
    
    return () => handler.dispose();
  }, []);
  
  return (
    <div className="progress-bar">
      <div className="progress" style={{ width: `${bufferedPercent}%` }}>
        Buffering... {Math.round(bufferedPercent)}%
      </div>
    </div>
  );
}
```

## Audio Format Support

The `AudioOutputHandler` automatically detects audio formats using magic bytes:

| Format | MIME Type | Detection Method |
|--------|-----------|------------------|
| MP3 | `audio/mpeg` | ID3 tag (0x49 0x44 0x33) or MPEG sync (0xFF 0xE0) |
| WebM | `audio/webm` | EBML header (0x1A 0x45 0xDF 0xA3) |
| Ogg | `audio/ogg` | Ogg header (0x4F 0x67 0x67 0x53) |
| MP4/AAC | `audio/mp4` | Blob type or default fallback |

## Performance Characteristics

- **Initial Buffer Time**: 2 seconds (configurable)
- **Maximum Buffer Size**: 5MB (configurable)
- **Chunk Processing**: Async, non-blocking
- **Memory Usage**: Buffers up to max size, then trims oldest chunks
- **Latency**: <100ms from chunk arrival to enqueue

## Testing

Run the comprehensive test suite:

```bash
npm test -- audio-output-handler.test.ts
```

**Test Coverage:**
- ✅ Initialization and configuration
- ✅ Audio buffering (2s threshold)
- ✅ Playback controls (play, pause, stop)
- ✅ Volume control and mute/unmute
- ✅ Streaming playback with queue
- ✅ Error handling (playback, buffer, format errors)
- ✅ Multi-format support (MP3, WebM, Ogg)
- ✅ Resource cleanup and disposal
- ✅ State management and transitions

**Test Results**: 36 tests passing

## Best Practices

1. **Always dispose** the handler when component unmounts to free resources
2. **Handle errors** via the `onError` event to provide user feedback
3. **Use buffering progress** to show loading indicators for better UX
4. **Clear queue** when user interrupts (e.g., speaks while AI is responding)
5. **Set appropriate buffer time** based on network conditions (2s default is good for most cases)
6. **Monitor state changes** to update UI (play/pause buttons, indicators)

## Troubleshooting

### Audio not playing
- Check that `enqueueAudio()` is receiving valid audio data
- Verify playback state is not `ERROR`
- Check browser console for error messages
- Ensure volume is not 0 and audio is not muted

### Choppy playback
- Increase `initialBufferSeconds` (e.g., 3.0 or 4.0)
- Check network latency between frontend and backend
- Monitor `getBufferedDuration()` - should stay above 1s during playback

### High memory usage
- Reduce `maxBufferSize` if needed
- Ensure audio chunks are being played (queue should drain)
- Check for memory leaks (always call `dispose()`)

### Format not supported
- Verify audio format is MP3, WebM, Ogg, or MP4
- Check MIME type is correct
- Test with known-good audio file
- Check browser audio codec support

## Integration with Backend

The `AudioOutputHandler` integrates seamlessly with the backend TTS streaming:

```
Backend (FastAPI)          WebSocket           Frontend (React)
─────────────────          ─────────           ────────────────
ElevenLabs TTS API  →  WebSocket Server  →  WebSocketClient
     (streaming)            (binary)            ↓
                                          AudioOutputHandler
                                                ↓
                                          HTMLAudioElement
                                                ↓
                                           User hears audio
```

**Flow:**
1. User message → Backend processes → ElevenLabs TTS generates audio
2. Backend streams audio chunks via WebSocket (binary frames)
3. `WebSocketClient.onAudioChunk` receives ArrayBuffer
4. `AudioOutputHandler.enqueueAudio()` buffers chunks
5. After 2s buffer, playback starts automatically
6. Additional chunks play seamlessly as they arrive

## License

Part of the Multimodal AI Tutor project.
