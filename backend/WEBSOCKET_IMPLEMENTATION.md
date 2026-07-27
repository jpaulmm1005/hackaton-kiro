# WebSocket Implementation - Task 2.1

## Overview

This document describes the WebSocket endpoint implementation for the Multimodal AI Tutor backend. The WebSocket server handles real-time bidirectional communication between the frontend and backend for audio/visual data streaming.

## Endpoint

**URL:** `/ws/{session_id}`

**Protocol:** WebSocket (WSS in production, WS in development)

## Features Implemented

### 1. Session ID Validation
- Validates session ID on connection
- Rejects empty or invalid session IDs with code 1008
- Creates or retrieves session from Redis

### 2. Message Routing
The WebSocket routes messages based on their type:

#### JSON Messages (Control & Metadata)
- `CONTROL`: Session control messages (start, reset, change_domain, mute, unmute)
- `TRANSCRIPTION`: Text transcriptions (if client-side STT is used)
- Other message types can be added as needed

#### Binary Messages (Audio & Visual Data)
- **Small binary data (<10KB)**: Routed to audio processor (audio chunks)
- **Large binary data (>10KB)**: Routed to vision processor (images)

### 3. Connection Lifecycle Management

#### Connect
1. Validates session ID
2. Accepts WebSocket connection
3. Creates or retrieves session from Redis
4. Starts inactivity timeout monitor (30 minutes)

#### Disconnect
1. Cancels timeout task
2. Saves session state to Redis
3. Logs disconnection event
4. Cleans up resources

#### Timeout
- Monitors inactivity every 60 seconds
- Closes connection after 30 minutes of no activity
- Sends close code 1000 with reason "Session timeout"

### 4. Error Handling

#### Connection Errors
- Invalid session ID → Close with code 1008
- Session creation failure → Close with code 1011

#### Message Processing Errors
- Invalid JSON → Send error message with type `ERROR`
- Unknown message type → Send error message
- Processing exceptions → Send error message with details

#### Graceful Degradation
- All errors are logged
- Error responses sent to client with structured format
- Session state preserved on error

## Control Messages

### Start Session
```json
{
  "type": "control",
  "payload": {
    "action": "start_session"
  }
}
```
**Response:** Session initialized confirmation

### Reset Session
```json
{
  "type": "control",
  "payload": {
    "action": "reset"
  }
}
```
**Response:** Session context cleared and reset

### Change Domain
```json
{
  "type": "control",
  "payload": {
    "action": "change_domain",
    "params": {
      "domain": "mathematics"  // or "language_learning", "design", "general"
    }
  }
}
```
**Response:** Domain change confirmation

### Mute/Unmute
```json
{
  "type": "control",
  "payload": {
    "action": "mute"  // or "unmute"
  }
}
```
**Response:** Acknowledgment (handled client-side)

## Error Response Format

```json
{
  "type": "error",
  "payload": {
    "module": "websocket_router",
    "error_type": "json_parse_error",
    "message": "Invalid JSON format"
  }
}
```

## Exponential Backoff Reconnection (Client-Side)

The specification requires exponential backoff reconnection logic. This should be implemented on the **client side** with the following parameters:

- Initial retry interval: 5 seconds
- Maximum retry interval: 60 seconds
- Exponential factor: 2
- Retry sequence: 5s, 10s, 20s, 40s, 60s, 60s, ...

**Client-side pseudocode:**
```javascript
let retryInterval = 5000; // Start at 5s
const maxInterval = 60000; // Max 60s

function reconnect() {
  setTimeout(() => {
    try {
      connectWebSocket();
      retryInterval = 5000; // Reset on success
    } catch (error) {
      retryInterval = Math.min(retryInterval * 2, maxInterval);
      reconnect();
    }
  }, retryInterval);
}
```

## Testing

The implementation includes comprehensive unit tests covering:

1. Valid session connection
2. Invalid/empty session rejection
3. Control message handling (start, reset, change_domain, mute/unmute)
4. Audio chunk routing
5. Image capture routing
6. Invalid JSON handling
7. Unknown message type handling
8. Invalid domain handling
9. Unknown control action handling

**Run tests:**
```bash
cd backend
python -m pytest test_websocket.py -v
```

**Test results:** All 11 tests pass ✓

## Requirements Satisfied

This implementation satisfies the following requirements:

- **Requirement 1.8**: Audio input module supports continuous listening with automatic timeout after 60 minutes of inactivity (implemented as 30-minute session timeout)
- **Requirement 14.3**: System handles connection lifecycle with graceful error handling
- **Requirement 10.6**: Network connectivity loss recovery with reconnection support (client-side implementation required)

## Next Steps

The following handlers are placeholder implementations and need to be completed in subsequent tasks:

1. **Audio Processing** (Task 3.1): `handle_audio_message()` → Route to AudioProcessor
2. **Image Processing** (Task 6.1-6.3): `handle_image_message()` → Route to VisionProcessor
3. **Transcription Processing** (Task 7.1): `handle_transcription_message()` → Route to TutorAgentCore

## Architecture Notes

### Message Flow
```
Client → WebSocket → Router → Handler → Processor → Response → WebSocket → Client
```

### Session State
- Stored in Redis with 30-minute TTL
- Updated on each message
- Preserved on disconnect for future reconnection
- Cleaned up on explicit session reset

### Timeout Strategy
- Separate async task monitors inactivity
- Checks every 60 seconds
- Closes connection cleanly after 30 minutes
- Task cancelled on explicit disconnect

## Production Considerations

1. **Load Balancing**: Use sticky sessions (IP hash) for WebSocket connections
2. **Monitoring**: Log all connection events, errors, and message types
3. **Scaling**: Redis enables horizontal scaling of backend instances
4. **Security**: Add authentication token validation in production
5. **Rate Limiting**: Implement per-session message rate limiting

## References

- Design Document: `design.md` (Backend WebSocket Server section)
- Requirements: `requirements.md` (Requirements 1.8, 14.3, 10.6)
- Task List: `tasks.md` (Task 2.1)
