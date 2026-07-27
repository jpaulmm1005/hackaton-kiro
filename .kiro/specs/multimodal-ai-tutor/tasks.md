# Implementation Plan: Multimodal AI Tutor

## Overview

This implementation plan breaks down the multimodal AI tutor system into actionable development tasks. The system consists of a **Next.js/React (TypeScript) frontend** for user interaction and a **FastAPI (Python) backend** for audio/visual processing and AI orchestration. The focus is on achieving hackathon MVP: audio bidirectional communication, screen capture, and support for mathematics and language learning domains with <5s response latency and <$5/day operational cost.

**Tech Stack:**
- **Frontend:** Next.js 14 (React 18) + TypeScript + Tailwind CSS + Web Audio API
- **Backend:** FastAPI (Python 3.11+) + Redis + asyncio
- **APIs:** OpenAI Whisper (STT), ElevenLabs (TTS), GPT-4V (vision), GPT-4 (conversation)
- **Deployment:** Vercel (frontend), Railway/Render (backend), Redis Cloud

**MVP Scope for Hackathon Demo:**
- Audio bidirectional conversation with natural voice
- Screen capture with visual analysis
- Mathematics and Language Learning domains (minimum 2 domains)
- Session context management (20-turn window)
- <5s latency for 95% of interactions
- Basic error handling and recovery

## Tasks

- [x] 1. Project initialization and infrastructure setup
  - Initialize Next.js 14 frontend with TypeScript and Tailwind CSS
  - Create FastAPI backend project structure with uvicorn and WebSocket support
  - Set up Redis connection and session storage schema
  - Configure environment variables for API keys (OpenAI, ElevenLabs, Anthropic)
  - Create `.env.local` (frontend) and `.env` (backend) template files
  - _Requirements: 14.2, 14.3_

- [x] 2. Backend WebSocket server and session management
  - [x] 2.1 Implement FastAPI WebSocket endpoint `/ws/{session_id}`
    - Accept WebSocket connections with session ID validation
    - Route incoming messages by type (audio_chunk, image_capture, control)
    - Handle connection lifecycle (connect, disconnect, timeout)
    - Implement exponential backoff reconnection logic (5s intervals, max 60s)
    - _Requirements: 1.8, 14.3, 10.6_
  
  - [x] 2.2 Create session manager with Redis persistence
    - Implement `SessionState` Pydantic model (session_id, context_window, teaching_domain, visual_analyses)
    - Create `Session.add_turn()` with sliding window logic (retain first 10 + last 10 of 20 turns)
    - Implement 30-minute TTL with automatic cleanup after inactivity
    - Store visual analysis references for conversation context
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.7, 5.8, 4.9_
  
  - [x] 2.3 Write unit tests for session context window
    - Test sliding window behavior with 25 conversation turns
    - Test session expiry after 30 minutes inactivity
    - Test visual reference storage and retrieval
    - _Requirements: 5.3, 5.4, 5.8_

- [x] 3. Audio input processing and transcription
  - [x] 3.1 Implement audio validation and streaming to Whisper
    - Create `AudioProcessor` class with duration validation (0.5s-120s)
    - Integrate OpenAI Whisper API (`whisper-1` model)
    - Stream transcription results via WebSocket
    - Handle audio truncation for >120s inputs with user notification
    - Handle transcription errors with retry logic (5 attempts, exponential backoff)
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 10.2, 10.3_
  
  - [x] 3.2 Write unit tests for audio validation
    - Test audio duration validation (too short, valid, too long)
    - Test transcription error handling and retry logic
    - _Requirements: 1.4, 1.5, 1.6_

- [x] 4. Audio output generation with streaming TTS
  - [x] 4.1 Integrate ElevenLabs TTS with streaming
    - Create `AudioOutputProcessor` with ElevenLabs API integration (`eleven_turbo_v2` model)
    - Implement streaming audio generation (<2s TTFB)
    - Stream audio chunks via WebSocket as bytes
    - Handle empty responses with notification tone fallback
    - Implement TTS error handling with text fallback display
    - _Requirements: 2.1, 2.2, 2.3, 2.9_
  
  - [x] 4.2 Implement audio phrase caching with Redis
    - Create `AudioPhraseCache` class with usage tracking
    - Hash phrases (SHA256) and store audio bytes with 1-hour TTL
    - Cache phrases used 3+ times, max 100 phrases or 50MB
    - _Requirements: 15.3, 15.4_
  
  - [x] 4.3 Write integration tests for audio caching
    - Test cache miss and hit behavior
    - Test cache eviction at size/count limits
    - Test cost reduction from caching
    - _Requirements: 15.3, 15.4_

- [ ] 5. Checkpoint - Backend audio processing verification
  - Verify audio input validation works with test audio files
  - Verify Whisper transcription returns expected text
  - Verify ElevenLabs TTS generates audio chunks
  - Verify audio phrase caching reduces API calls
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Visual context capture and analysis
  - [x] 6.1 Implement image compression and validation
    - Create `VisionProcessor` class with image validation
    - Validate format (PNG, JPEG, GIF, WEBP), resolution (>150 DPI, >200x200px)
    - Compress images to <200KB using Pillow with iterative quality reduction
    - Preserve text legibility (10pt font minimum)
    - _Requirements: 3.4, 3.5, 4.6, 15.1_
  
  - [x] 6.2 Integrate GPT-4V for mathematics domain
    - Send compressed images to OpenAI GPT-4V API
    - Extract structured analysis (content types, mathematical expressions)
    - Store visual analysis with unique reference ID in session
    - Handle analysis timeout (>4s) with error notification
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.7, 4.9_
  
  - [x] 6.3 Integrate Claude 3.5 Sonnet for design domain
    - Send compressed images to Anthropic Claude API
    - Extract design analysis (composition, colors, layout)
    - Store visual analysis with unique reference ID in session
    - _Requirements: 4.1, 4.2, 4.5, 4.9_
  
  - [x] 6.4 Write unit tests for image compression
    - Test compression to <200KB while maintaining legibility
    - Test format validation (supported and unsupported formats)
    - Test resolution validation (below and above thresholds)
    - _Requirements: 3.4, 3.5, 4.6, 4.8, 15.1_

- [x] 7. Tutor agent core with domain-specific prompting
  - [x] 7.1 Create TutorAgentCore with LLM integration
    - Implement `generate_response()` with GPT-4 API integration
    - Build conversation context from session (last 10 turns + visual analysis)
    - Structure prompt with system message + context + user input
    - Limit responses to 500 tokens for cost optimization
    - _Requirements: 5.2, 6.1, 6.2, 15.9_
  
  - [x] 7.2 Implement mathematics domain prompting
    - Create mathematics system prompt with step-by-step problem solving
    - Identify problem types (algebra, calculus, geometry, statistics)
    - Show mathematical operations with reasoning for each step
    - Detect user errors and explain correct principles
    - Verify handwritten notation is interpretable, request clarification if not
    - _Requirements: 7.1, 7.2, 7.3, 7.5, 7.6, 7.7_
  
  - [x] 7.3 Implement language learning domain prompting
    - Create language learning system prompt with conversational practice
    - Evaluate pronunciation, grammar, vocabulary usage
    - Structure feedback as: issue → rule → correction → example
    - Classify proficiency (A1-C2 CEFR) and adapt complexity
    - Support English, Spanish, French, Mandarin target languages
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_
  
  - [x] 7.4 Write integration tests for domain prompting
    - Test mathematics problem-solving with sample equations
    - Test language learning feedback generation with sample speech
    - Verify domain-specific terminology and examples
    - _Requirements: 7.1, 7.2, 8.2, 8.3_

- [ ] 8. Checkpoint - Backend AI integration verification
  - Test visual analysis with mathematics screenshots (equations, diagrams)
  - Test visual analysis with design screenshots (UI mockups, compositions)
  - Test tutor agent response generation with mathematics prompts
  - Test tutor agent response generation with language learning prompts
  - Verify session context includes visual references
  - Ensure all tests pass, ask the user if questions arise.

- [x] 9. Frontend audio input handling
  - [x] 9.1 Create AudioInputHandler with MediaRecorder API
    - Implement microphone activation with 16kHz, 16-bit, mono PCM format
    - Implement voice activity detection (VAD) with -40 dBFS threshold, 1.5s timeout
    - Chunk audio every 500ms for streaming to backend
    - Support push-to-talk and continuous listening modes
    - Handle microphone permission errors with user-friendly messages
    - _Requirements: 1.1, 1.2, 1.8, 11.14, 11.15, 11.16_
  
  - [x] 9.2 Create WebSocketClient for message handling
    - Establish WebSocket connection to backend `/ws/{session_id}`
    - Send audio chunks as binary frames
    - Handle reconnection with exponential backoff (5s intervals, max 60s)
    - Serialize/deserialize JSON control messages
    - _Requirements: 10.6_
  
  - [x] 9.3 Write unit tests for audio input handler
    - Test microphone activation timing (<200ms)
    - Test VAD silence detection (1.5s timeout at -40 dBFS)
    - Test mode switching (push-to-talk ↔ continuous)
    - _Requirements: 1.2, 11.1, 11.14_

- [x] 10. Frontend audio output handling
  - [x] 10.1 Create AudioOutputHandler with streaming playback
    - Buffer incoming audio chunks from WebSocket
    - Play audio incrementally using HTMLAudioElement or Web Audio API
    - Handle user interruption (clear audio queue immediately)
    - Implement mute button functionality
    - _Requirements: 2.5, 11.7, 11.8, 11.9_
  
  - [x] 10.2 Write unit tests for audio output handler
    - Test audio chunk buffering and playback
    - Test interruption and queue clearing
    - Test mute/unmute functionality
    - _Requirements: 2.5, 11.7, 11.8_

- [x] 11. Frontend screen capture functionality
  - [x] 11.1 Create ScreenCaptureModule with Electron or Web API
    - Use `desktopCapturer` (Electron) or `getDisplayMedia()` (web)
    - Support full screen and selected region capture
    - Compress to <5MB using canvas `toBlob('image/jpeg', 0.85)`
    - Handle multi-monitor setups (capture focused window's monitor)
    - Display privacy notice on first screenshot capture
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.9, 13.7_
  
  - [x] 11.2 Wire "Show This" button to screen capture
    - Trigger capture within 500ms of button press
    - Send compressed image via WebSocket to backend
    - Display visual indicator during capture and transmission
    - Handle capture failure with retry and error display
    - _Requirements: 11.2, 11.3, 3.6, 3.7, 3.8_
  
  - [x] 11.3 Write integration tests for screen capture
    - Test capture trigger timing (<500ms)
    - Test image compression to <5MB
    - Test privacy notice display on first capture
    - _Requirements: 3.1, 3.4, 11.3, 13.7_

- [x] 12. Frontend UI components and controls
  - [x] 12.1 Create main tutor interface with Tailwind CSS
    - Design microphone button (push-to-talk) with 200ms activation
    - Design "Show This" button for screen capture
    - Create visual indicators (microphone active, processing, speaking)
    - Create mute button with immediate effect
    - Create session reset button with confirmation dialog
    - _Requirements: 11.1, 11.2, 11.4, 11.5, 11.6, 11.7, 11.10, 11.11, 11.12, 11.13_
  
  - [x] 12.2 Implement domain selection interface
    - Create domain picker with options: Mathematics, Language_Learning, Design, General
    - Allow mid-session domain switching with context preservation
    - Display domain transition message
    - Apply domain-specific terminology to UI labels
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8_
  
  - [x] 12.3 Write UI component tests
    - Test button activation timing (<200ms)
    - Test visual indicator state transitions
    - Test domain switching preserves session context
    - _Requirements: 11.1, 11.3, 12.6, 12.8_

- [ ] 13. Checkpoint - Frontend functionality verification
  - Test audio recording via push-to-talk button
  - Test continuous listening mode
  - Test screen capture via "Show This" button
  - Test audio playback from backend responses
  - Test mute and session reset functionality
  - Test domain selection and switching
  - Ensure all tests pass, ask the user if questions arise.

- [x] 14. End-to-end integration and error handling
  - [x] 14.1 Wire complete audio-only interaction flow
    - Connect frontend audio input → backend transcription → agent response → TTS → frontend playback
    - Measure latency (<3s for audio-only per Requirement 6.2)
    - Display progress indicator after 3s, error after 10s
    - _Requirements: 6.1, 6.2, 6.4, 6.5_
  
  - [x] 14.2 Wire complete audio-visual interaction flow
    - Connect frontend audio + image capture → backend parallel processing → agent response → frontend playback
    - Measure latency (<5s for audio-visual per Requirement 6.3)
    - Display progress indicator after 5s, error after 10s
    - _Requirements: 6.1, 6.3, 6.4, 6.5_
  
  - [x] 14.3 Implement comprehensive error handling
    - Handle API failures with retry (5 attempts, exponential backoff 1s-16s)
    - Handle rate limiting with request queue (max 50, display wait time)
    - Display clear error messages for module failures (audio, visual, agent)
    - Preserve session state for 24 hours on critical errors
    - Log errors to local file with timestamp, module, error type (no sensitive data)
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.7, 10.8_
  
  - [x] 14.4 Write end-to-end integration tests
    - Test audio-only interaction latency (<3s)
    - Test audio-visual interaction latency (<5s)
    - Test error recovery without application restart
    - Test 95% success rate over 10-minute window
    - _Requirements: 6.2, 6.3, 14.1, 14.5_

- [x] 15. Performance optimization and cost controls
  - [x] 15.1 Implement rate limiting for API requests
    - Limit to 60 requests/minute per API service
    - Delay requests at 50+ requests/minute
    - _Requirements: 15.5, 15.6_
  
  - [x] 15.2 Implement cost tracking and monitoring
    - Log API usage metrics (request count, token count, estimated cost) every 60s
    - Calculate cumulative cost per 24-hour period
    - Emit warning at $5 daily threshold
    - _Requirements: 15.7, 15.8_
  
  - [x] 15.3 Optimize parallel processing for audio-visual inputs
    - Process audio transcription and image analysis concurrently using asyncio
    - Reduce latency from ~7s (sequential) to ~4s (parallel)
    - _Requirements: 6.3_
  
  - [x] 15.4 Write performance tests
    - Test audio-only response latency (<3s for 95th percentile)
    - Test audio-visual response latency (<5s for 95th percentile)
    - Test cost optimization reduces daily spend to <$5
    - _Requirements: 6.1, 6.2, 6.3, 15.8_

- [x] 16. Privacy and data handling implementation
  - [x] 16.1 Implement in-memory-only data processing
    - Ensure audio and visual data stored in memory only (<60s per item)
    - Delete data on session close within 5 seconds
    - Delete data on abnormal termination
    - No disk writes for audio/images
    - _Requirements: 13.1, 13.2, 13.3, 13.4_
  
  - [x] 16.2 Implement privacy notice and consent management
    - Display privacy notice on first screenshot capture
    - Disable visual features if user declines
    - Implement optional session history with 30-day retention
    - Delete transcripts on consent revocation within 5 seconds
    - _Requirements: 13.7, 13.8, 13.9, 13.10, 13.11_
  
  - [x] 16.3 Restrict data transmission to approved APIs
    - Validate API calls to allowed domains (OpenAI, ElevenLabs, Anthropic)
    - Block analytics, advertising, and non-essential third-party services
    - _Requirements: 13.5, 13.6_

- [x] 17. Deployment preparation
  - [x] 17.1 Configure Vercel deployment for frontend
    - Create `vercel.json` with build and environment configuration
    - Set WebSocket URL to backend API endpoint
    - Test production build locally
    - _Requirements: 14.2, 14.3_
  
  - [x] 17.2 Configure Railway/Render deployment for backend
    - Create `railway.toml` or `render.yaml` with FastAPI startup command
    - Configure Redis connection and API key environment variables
    - Implement `/health` endpoint for service monitoring
    - Set up health checks and restart policies
    - _Requirements: 14.2, 14.3_
  
  - [x] 17.3 Set up Redis Cloud instance
    - Create Redis instance with 256MB memory
    - Configure eviction policy as `allkeys-lru`
    - Connect backend to Redis URL
    - _Requirements: 5.7, 5.8_

- [ ] 18. Final demonstration testing and tuning
  - [ ] 18.1 Conduct 10-minute demonstration reliability test
    - Test initialization time (<10s from launch to ready)
    - Test 95% success rate over 10 minutes
    - Test recovery after failure (<5s without restart)
    - Test fallback responses for slow API services (>15s)
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6_
  
  - [ ] 18.2 Optimize for hackathon demo scenarios
    - Prepare pre-cached common phrases for faster responses
    - Test mathematics domain with calculus and geometry examples
    - Test language learning domain with English and Spanish practice
    - Verify visual analysis works with handwritten equations and design mockups
    - _Requirements: 7.1, 7.2, 8.1, 8.2, 9.1, 9.2_
  
  - [ ] 18.3 Final cost verification
    - Run 100 audio-only interactions and measure cost (<$2)
    - Run 50 audio-visual interactions and measure cost (<$1.50)
    - Verify total daily cost under $5 with caching benefits
    - _Requirements: 15.1, 15.3, 15.4, 15.7, 15.8_

- [ ] 19. Checkpoint - Final demonstration readiness
  - Verify all core features work end-to-end
  - Verify latency targets met (<3s audio-only, <5s audio-visual)
  - Verify cost stays under $5/day budget
  - Verify error recovery works without restarts
  - Prepare hackathon demonstration script with 2 domains (math + language)
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- **MVP Focus:** Prioritize audio bidirectional communication, screen capture, mathematics domain, and language learning domain for hackathon demo
- **Tasks marked with `*` are optional** and can be skipped for faster MVP delivery
- **Cost Optimization:** Audio phrase caching (Task 4.2) is critical for staying under $5/day budget
- **Performance:** Parallel processing for audio-visual inputs (Task 15.3) is essential for <5s latency
- **Language Choice:** Frontend uses TypeScript/Next.js, Backend uses Python/FastAPI as specified in design
- **Testing Strategy:** Unit tests and integration tests are optional sub-tasks; focus on manual testing during hackathon if time-constrained
- **Deployment:** Railway recommended for backend due to built-in Redis addon and simple WebSocket support

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1", "2.2"] },
    { "id": 2, "tasks": ["2.3", "3.1", "4.1", "6.1"] },
    { "id": 3, "tasks": ["3.2", "4.2", "6.2", "6.3", "7.1"] },
    { "id": 4, "tasks": ["4.3", "6.4", "7.2", "7.3", "9.1", "9.2"] },
    { "id": 5, "tasks": ["7.4", "9.3", "10.1", "11.1"] },
    { "id": 6, "tasks": ["10.2", "11.2", "12.1"] },
    { "id": 7, "tasks": ["11.3", "12.2"] },
    { "id": 8, "tasks": ["12.3", "14.1", "14.2"] },
    { "id": 9, "tasks": ["14.3", "15.1", "15.2", "15.3", "16.1", "16.2", "16.3"] },
    { "id": 10, "tasks": ["14.4", "15.4", "17.1", "17.2", "17.3"] },
    { "id": 11, "tasks": ["18.1", "18.2"] },
    { "id": 12, "tasks": ["18.3"] }
  ]
}
```
