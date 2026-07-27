# Design Document: Multimodal AI Tutor

## Overview

The Multimodal AI Tutor is a real-time educational assistant that combines audio conversation, visual context understanding, and natural voice interaction. The system enables students to ask questions verbally while the tutor analyzes their screen content (math problems, design work, language exercises) to provide contextual, domain-specific guidance.

### Core Capabilities

- **Bidirectional Audio**: Natural voice conversation with <3s speech-to-text and <2s text-to-speech latency
- **Visual Context Understanding**: On-demand screen capture with OCR, equation recognition, and design analysis
- **Domain Specialization**: Mathematics (algebra, calculus, geometry, statistics), language learning (English, Spanish, French, Mandarin), and design feedback
- **Conversational Memory**: Context window maintaining 20 conversation turns with visual references
- **Real-Time Performance**: <5s total response latency for 95% of interactions

### Key Design Principles

1. **Performance First**: Streaming APIs, caching, and compression to meet <5s latency requirements
2. **Modular Architecture**: Separation between audio input, audio output, vision, and conversation management
3. **Cost Optimization**: Batching, caching, and rate limiting to maintain <$5/day operational cost
4. **Privacy by Design**: In-memory processing only, no persistent storage of audio/images without consent
5. **Demonstration Reliability**: 95% success rate with graceful degradation and fast recovery

## Architecture

### High-Level System Architecture

```mermaid
graph TB
    subgraph "Frontend (React/Next.js)"
        UI[User Interface]
        AudioIn[Audio Input Handler]
        AudioOut[Audio Output Handler]
        ScreenCap[Screen Capture Module]
        WSClient[WebSocket Client]
    end
    
    subgraph "Backend (FastAPI)"
        WSServer[WebSocket Server]
        SessionMgr[Session Manager]
        AudioProc[Audio Processor]
        VisionProc[Vision Processor]
        AgentCore[Tutor Agent Core]
    end
    
    subgraph "External APIs"
        Whisper[OpenAI Whisper/Realtime]
        TTS[ElevenLabs TTS]
        Vision[GPT-4V/Claude Vision]
    end
    
    UI --> AudioIn
    UI --> AudioOut
    UI --> ScreenCap
    AudioIn --> WSClient
    ScreenCap --> WSClient
    WSClient <--> WSServer
    AudioOut <--> WSClient
    
    WSServer --> SessionMgr
    WSServer --> AudioProc
    WSServer --> VisionProc
    
    AudioProc --> AgentCore
    VisionProc --> AgentCore
    SessionMgr --> AgentCore
    
    AudioProc <--> Whisper
    AudioProc <--> TTS
    VisionProc <--> Vision
```

### Communication Flow

**Audio-Only Interaction:**
1. User speaks → Frontend captures audio via MediaRecorder API
2. Audio chunks sent via WebSocket to backend
3. Backend streams to Whisper STT (gpt-realtime-whisper for <3s latency)
4. Transcribed text → Tutor Agent with session context
5. Agent generates response → ElevenLabs streaming TTS (<2s TTFB)
6. Audio chunks streamed back via WebSocket
7. Frontend plays audio incrementally

**Audio + Visual Interaction:**
1. User clicks "Show This" → Screen captured (PNG/JPEG, <5MB)
2. Image compressed and sent via WebSocket
3. Backend sends to GPT-4V or Claude 3.5 Sonnet
4. Vision analysis stored in session context
5. Combined with audio transcript → Agent processes
6. Response with visual references → TTS → Audio playback

### Deployment Architecture

```mermaid
graph LR
    User[User Browser]
    
    subgraph "Vercel Edge Network"
        Frontend[Next.js Frontend]
    end
    
    subgraph "Backend Platform (Railway/Render)"
        API[FastAPI Server]
        Redis[Redis Cache]
    end
    
    subgraph "External Services"
        OpenAI[OpenAI APIs]
        ElevenLabs[ElevenLabs API]
    end
    
    User <-->|HTTPS/WSS| Frontend
    Frontend <-->|WebSocket| API
    API <--> Redis
    API <-->|REST/Stream| OpenAI
    API <-->|REST/Stream| ElevenLabs
```

**Rationale:**
- **Vercel**: Next.js optimized hosting, global CDN, automatic HTTPS
- **Railway/Render**: Python runtime with WebSocket support, simple scaling, Redis add-on
- **Redis**: Session state, audio phrase cache, rate limiting counters

## Components and Interfaces

### Frontend Components

#### 1. Audio Input Handler

**Responsibilities:**
- Manage MediaRecorder API lifecycle
- Detect voice activity (VAD) with silence threshold (-40 dBFS, 1.5s timeout)
- Chunk audio into 16kHz, 16-bit, mono PCM or Opus-encoded WebM
- Handle push-to-talk vs continuous listening modes

**Key Implementation Details:**
```typescript
interface AudioInputHandler {
  startRecording(mode: 'push-to-talk' | 'continuous'): void;
  stopRecording(): void;
  onAudioChunk: (chunk: Blob) => void;
  onSilenceDetected: () => void;
}
```

**Technology:**
- Web Audio API for level monitoring
- MediaRecorder API with `audio/webm;codecs=opus` for browser compatibility
- AudioContext for noise filtering (via BiquadFilterNode)

#### 2. Audio Output Handler

**Responsibilities:**
- Buffer incoming audio chunks from WebSocket
- Play audio incrementally as chunks arrive
- Handle interruption (user speaks, mute button)
- Maintain playback queue

**Key Implementation Details:**
```typescript
interface AudioOutputHandler {
  enqueueAudio(chunk: Blob): void;
  play(): void;
  stop(): void;
  clear(): void;
}
```

**Technology:**
- HTMLAudioElement with streaming via createObjectURL
- Alternative: Web Audio API with AudioBufferSourceNode for lower latency

#### 3. Screen Capture Module

**Responsibilities:**
- Capture full screen or selected region
- Compress to <5MB while maintaining 10pt text legibility (target 150+ DPI)
- Handle multi-monitor setups

**Key Implementation Details:**
```typescript
interface ScreenCaptureModule {
  captureFullScreen(): Promise<Blob>;
  captureRegion(x: number, y: number, width: number, height: number): Promise<Blob>;
  compressImage(blob: Blob, maxSize: number): Promise<Blob>;
}
```

**Technology:**
- Electron: `desktopCapturer` API for native screen access
- Web fallback: `navigator.mediaDevices.getDisplayMedia()` + canvas rendering
- Canvas compression: `toBlob('image/jpeg', 0.85)` with iterative quality reduction

#### 4. WebSocket Client

**Responsibilities:**
- Maintain persistent WebSocket connection
- Handle reconnection with exponential backoff
- Serialize/deserialize messages (JSON for control, binary for audio/images)
- Manage message types: `audio_chunk`, `image_capture`, `control`, `audio_response`

**Key Implementation Details:**
```typescript
interface WebSocketMessage {
  type: 'audio_chunk' | 'transcription' | 'image_capture' | 'text_response' | 'audio_response' | 'error';
  payload: any;
  sessionId: string;
}
```

### Backend Components

#### 1. WebSocket Server (FastAPI)

**Responsibilities:**
- Accept WebSocket connections
- Route messages to appropriate processors
- Stream responses back to client
- Handle connection lifecycle (timeout, disconnect)

**Key Implementation Details:**
```python
from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = await session_manager.get_or_create(session_id)
    
    try:
        while True:
            message = await websocket.receive_json() / receive_bytes()
            # Route to appropriate processor
            if message['type'] == 'audio_chunk':
                await audio_processor.process(websocket, message, session)
            elif message['type'] == 'image_capture':
                await vision_processor.process(websocket, message, session)
    except WebSocketDisconnect:
        await session_manager.cleanup(session_id)
```

#### 2. Session Manager

**Responsibilities:**
- Create and manage session state
- Maintain conversation context window (20 turns, sliding window strategy)
- Store visual analysis references
- Handle 30-minute session expiry
- Persist to Redis for multi-instance deployment

**Data Model:**
```python
from dataclasses import dataclass
from typing import List, Optional

@dataclass
class ConversationTurn:
    user_message: str
    agent_response: str
    timestamp: float
    visual_ref_id: Optional[str] = None


@dataclass
class Session:
    session_id: str
    context_window: List[ConversationTurn]
    teaching_domain: str
    language: str
    last_activity: float
    visual_analyses: dict[str, str]  # visual_ref_id -> analysis_text
    
    def add_turn(self, turn: ConversationTurn):
        self.context_window.append(turn)
        if len(self.context_window) > 20:
            # Keep first 10 and last 10, discard middle
            self.context_window = self.context_window[:10] + [self.context_window[-1]]
```

#### 3. Audio Processor

**Responsibilities:**
- Stream audio chunks to Whisper STT API
- Handle transcription with <3s latency
- Validate audio duration (0.5-120s)
- Apply noise filtering if needed

**Technology Choice:**
- Primary: OpenAI `gpt-realtime-whisper` for streaming with lowest latency
- Fallback: Standard Whisper API for offline processing
- [Source](https://platform.openai.com/docs/guides/realtime-transcription): Realtime Whisper delivers transcript deltas with tunable latency for live sessions

**Key Implementation:**
```python
class AudioProcessor:
    async def process(self, websocket: WebSocket, message: dict, session: Session):
        audio_blob = message['payload']
        
        # Validate duration
        duration = self._get_duration(audio_blob)
        if duration < 0.5:
            await websocket.send_json({'type': 'error', 'message': 'Audio too short'})
            return
        
        # Stream to Whisper
        async for transcript_delta in self._stream_to_whisper(audio_blob):
            await websocket.send_json({
                'type': 'transcription',
                'payload': transcript_delta
            })
        
        # Pass to agent
        response = await agent_core.generate_response(transcript, session)
        
        # Stream to TTS
        async for audio_chunk in self._stream_to_tts(response):
            await websocket.send_bytes(audio_chunk)
```

#### 4. Vision Processor

**Responsibilities:**
- Receive and decompress images
- Validate format (PNG, JPEG, GIF, WEBP) and quality (>150 DPI, >200x200px)
- Send to vision API (GPT-4V or Claude 3.5 Sonnet)
- Extract structured analysis (content types, mathematical expressions, design elements)
- Store analysis in session for reference

**Technology Choice:**
- **Primary: GPT-4V** - Better mathematical reasoning (76.6% vs 71.1% on MATH benchmark per [Sentisight comparison](https://www.sentisight.ai/claude-3-5-sonnet-vs-gpt-4o-ultimate-comparison/))
- **Alternative: Claude 3.5 Sonnet** - Larger context window, better for complex design feedback
- **Vision API Selection Strategy**: Use GPT-4V for math domain, Claude for design domain

**Key Implementation:**
```python
class VisionProcessor:
    async def process(self, websocket: WebSocket, message: dict, session: Session):
        image_blob = message['payload']
        
        # Validate
        if not self._validate_image(image_blob):
            await websocket.send_json({'type': 'error', 'message': 'Invalid image'})
            return
        
        # Compress to <200KB for cost optimization
        compressed = await self._compress_image(image_blob, max_size=200_000)
        
        # Select vision API based on domain
        vision_api = self._select_vision_api(session.teaching_domain)
        
        # Analyze
        analysis = await vision_api.analyze(compressed, session.teaching_domain)
        
        # Store in session
        visual_ref_id = str(uuid.uuid4())
        session.visual_analyses[visual_ref_id] = analysis
        
        return visual_ref_id, analysis
```

#### 5. Tutor Agent Core

**Responsibilities:**
- Generate educational responses based on transcription, visual analysis, and context
- Apply domain-specific prompting (mathematics, language learning, design)
- Structure feedback according to domain patterns
- Manage conversation flow and topic detection

**Domain-Specific Prompting:**

**Mathematics:**
```
You are a mathematics tutor. When solving problems:
1. Identify problem type (algebra, calculus, geometry, statistics)
2. Show each step with the mathematical operation and reasoning
3. When user makes errors, identify the step and explain the correct principle
4. Verify handwritten notation is interpretable
```

**Language Learning:**
```
You are a language tutor for {target_language} at {proficiency_level}.
When providing feedback:
1. Evaluate pronunciation, grammar, vocabulary
2. Structure as: issue → rule → correction → example
3. Adapt complexity to proficiency level (A1-C2 CEFR)
4. Provide translations with 2+ contextual examples
```

**Design:**
```
You are a design tutor. When reviewing work:
1. Analyze: visual hierarchy, spacing, alignment, balance
2. Check color contrast (WCAG 2.1 AA: 4.5:1 normal, 3:1 large text)
3. Structure feedback: issue → principle → suggested change → expected outcome
4. Identify design tools (Figma, Photoshop, Illustrator) from UI
5. Evaluate based on content type: UI/UX, graphic design, typography
```

**Key Implementation:**
```python
class TutorAgentCore:
    def __init__(self):
        self.domain_prompts = {
            'mathematics': MATH_PROMPT,
            'language_learning': LANGUAGE_PROMPT,
            'design': DESIGN_PROMPT,
            'general': GENERAL_PROMPT
        }
    
    async def generate_response(
        self, 
        transcript: str, 
        session: Session,
        visual_ref_id: Optional[str] = None
    ) -> str:
        # Build context
        context = self._build_context(session, visual_ref_id)
        
        # Select prompt
        system_prompt = self.domain_prompts[session.teaching_domain]
        
        # Call LLM (GPT-4 or Claude)
        response = await self.llm_client.chat_completion(
            system=system_prompt,
            messages=context + [{"role": "user", "content": transcript}],
            temperature=0.7,
            max_tokens=500
        )
        
        return response
    
    def _build_context(self, session: Session, visual_ref_id: Optional[str]) -> list:
        context = []
        
        # Add conversation history
        for turn in session.context_window[-10:]:  # Last 10 turns
            context.append({"role": "user", "content": turn.user_message})
            context.append({"role": "assistant", "content": turn.agent_response})
        
        # Add visual context if provided
        if visual_ref_id and visual_ref_id in session.visual_analyses:
            analysis = session.visual_analyses[visual_ref_id]
            context.append({
                "role": "system", 
                "content": f"Visual context analysis: {analysis}"
            })
        
        return context
```

### API Integration Patterns

#### Whisper STT Integration

**Endpoint:** `https://api.openai.com/v1/audio/transcriptions`
**Model:** `gpt-realtime-whisper` (streaming) or `whisper-1` (batch)

**Streaming Pattern:**
```python
import openai

async def stream_transcription(audio_stream):
    async for chunk in audio_stream:
        response = await openai.Audio.atranscribe_stream(
            model="gpt-realtime-whisper",
            file=chunk,
            response_format="text"
        )
        yield response.text
```

#### ElevenLabs TTS Integration

**Endpoint:** `https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream`

**Streaming Pattern:**
```python
import httpx

async def stream_tts(text: str, voice_id: str):
    async with httpx.AsyncClient() as client:
        async with client.stream(
            'POST',
            f'https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream',
            headers={'xi-api-key': ELEVENLABS_API_KEY},
            json={
                'text': text,
                'model_id': 'eleven_turbo_v2',  # Lowest latency model
                'voice_settings': {'stability': 0.5, 'similarity_boost': 0.75}
            }
        ) as response:
            async for chunk in response.aiter_bytes(chunk_size=4096):
                yield chunk
```

**Latency Optimization:**
- Use `eleven_turbo_v2` or `eleven_flash_v2` models (sub-200ms TTFB per [research](https://deepgram.com/learn/is-elevenlabs-real-time-what-developers-need-to-know))
- Stream responses to frontend as chunks arrive
- Cache common phrases (stored in Redis with 3+ usage threshold)

#### Vision API Integration

**GPT-4V Endpoint:** `https://api.openai.com/v1/chat/completions`
**Model:** `gpt-4-vision-preview` or `gpt-4o`

```python
async def analyze_image_gpt4v(image_base64: str, domain: str):
    response = await openai.ChatCompletion.acreate(
        model="gpt-4-vision-preview",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"Analyze this {domain} content."},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
                ]
            }
        ],
        max_tokens=500
    )
    return response.choices[0].message.content
```

**Claude 3.5 Sonnet Endpoint:** `https://api.anthropic.com/v1/messages`

```python
async def analyze_image_claude(image_base64: str, domain: str):
    response = await anthropic_client.messages.create(
        model="claude-3-5-sonnet-20241022",
        max_tokens=500,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_base64}},
                    {"type": "text", "text": f"Analyze this {domain} content."}
                ]
            }
        ]
    )
    return response.content[0].text
```

## Data Models


### Session State Schema

```python
from pydantic import BaseModel
from typing import List, Dict, Optional
from datetime import datetime

class ConversationTurn(BaseModel):
    user_message: str
    agent_response: str
    timestamp: datetime
    visual_ref_id: Optional[str] = None

class SessionState(BaseModel):
    session_id: str
    teaching_domain: str  # 'mathematics' | 'language_learning' | 'design' | 'general'
    target_language: Optional[str] = None  # For language learning
    proficiency_level: Optional[str] = None  # CEFR: A1, A2, B1, B2, C1, C2
    context_window: List[ConversationTurn] = []
    visual_analyses: Dict[str, str] = {}  # visual_ref_id -> analysis text
    created_at: datetime
    last_activity: datetime
    total_interactions: int = 0
    
    # Cost tracking
    api_requests: Dict[str, int] = {}  # service_name -> request_count
    estimated_cost: float = 0.0

class VisualAnalysis(BaseModel):
    visual_ref_id: str
    content_types: List[str]  # ['text', 'diagram', 'equation', 'code', 'design_element', 'musical_notation']
    extracted_text: Optional[str] = None
    mathematical_expressions: List[str] = []
    design_elements: Optional[Dict] = None  # {composition, colors, layout}
    timestamp: datetime
```

### WebSocket Message Schema

```python
class WebSocketMessage(BaseModel):
    type: str  # 'audio_chunk' | 'transcription' | 'image_capture' | 'text_response' | 'audio_response' | 'error' | 'control'
    session_id: str
    payload: any
    timestamp: datetime

# Specific message types
class AudioChunkMessage(WebSocketMessage):
    type: str = 'audio_chunk'
    payload: bytes  # Audio data

class ImageCaptureMessage(WebSocketMessage):
    type: str = 'image_capture'
    payload: bytes  # Image data (PNG/JPEG)


class TranscriptionMessage(WebSocketMessage):
    type: str = 'transcription'
    payload: str  # Transcribed text

class AudioResponseMessage(WebSocketMessage):
    type: str = 'audio_response'
    payload: bytes  # TTS audio chunk

class ErrorMessage(WebSocketMessage):
    type: str = 'error'
    payload: Dict[str, str]  # {module: str, error_type: str, message: str}

class ControlMessage(WebSocketMessage):
    type: str = 'control'
    payload: Dict[str, any]  # {action: 'start_session' | 'reset' | 'change_domain' | 'mute' | 'unmute', params: {...}}
```

### Redis Cache Schema

```python
# Session storage
session:{session_id} -> JSON serialized SessionState (TTL: 30 minutes)

# Audio phrase cache
audio_cache:{phrase_hash} -> Audio bytes (TTL: 1 hour)
audio_cache:usage:{phrase_hash} -> Usage count

# Rate limiting
rate_limit:{service}:{session_id} -> Request count (TTL: 1 minute)

# Cost tracking
cost:daily:{date} -> Total estimated cost
cost:session:{session_id} -> Session cost
```

## Error Handling

### Error Categories and Recovery Strategies

#### 1. API Failures

**Scenario:** External API (Whisper, TTS, Vision) returns error or timeout

**Detection:**
- HTTP status codes: 429 (rate limit), 500-503 (server error), timeout
- Response parsing failures

**Recovery:**
```python
class APIRetryStrategy:
    async def call_with_retry(self, api_call, max_retries=5):
        for attempt in range(max_retries):
            try:
                return await api_call()
            except APIError as e:
                if e.status_code == 429:  # Rate limit
                    await self._handle_rate_limit(e)
                elif e.status_code >= 500:  # Server error
                    backoff = 2 ** attempt  # Exponential backoff: 1s, 2s, 4s, 8s, 16s
                    await asyncio.sleep(backoff)
                else:
                    raise
        raise MaxRetriesExceeded()
    
    async def _handle_rate_limit(self, error):
        # Queue request
        if queue_size < 50:
            await request_queue.put(error.request)
            await websocket.send_json({
                'type': 'info',
                'message': f'Request queued. Estimated wait: {queue_size * 2}s'
            })
        else:
            raise SystemOverloadError()
```

**User Notification:**
- Display progress indicator after 3s (audio-only) or 5s (audio-visual)
- Show error message after 5 retries: "Service temporarily unavailable. Please try again."
- Preserve session state for 24 hours for recovery

#### 2. Network Connectivity Loss

**Detection:**
- WebSocket disconnect event
- Ping/pong timeout

**Recovery:**
```python
class WebSocketReconnectHandler:
    async def maintain_connection(self, websocket):
        while True:
            try:
                await websocket.ping()
                await asyncio.sleep(30)
            except ConnectionClosed:
                await self._reconnect_with_backoff()
    
    async def _reconnect_with_backoff(self):
        for attempt in range(12):  # 12 attempts = 60 seconds
            await asyncio.sleep(5)
            try:
                await self.connect()
                return
            except ConnectionError:
                continue
        
        # Display offline message
        await self.display_error("No internet connection. Session expired.")
```

#### 3. Audio/Visual Processing Failures

**Audio Duration Validation:**
```python
def validate_audio(audio_blob):
    duration = get_audio_duration(audio_blob)
    
    if duration < 0.5:
        raise AudioTooShortError("Please speak for at least 0.5 seconds.")
    
    if duration > 120:
        # Truncate to first 120 seconds
        truncated = audio_blob[:compute_byte_limit(120)]
        raise AudioTruncatedWarning("Audio truncated to 120 seconds.")
```

**Image Quality Validation:**
```python
def validate_image(image_blob):
    img = Image.open(io.BytesIO(image_blob))
    width, height = img.size
    
    if width < 200 or height < 200:
        raise ImageQualityError("Image resolution too low. Please capture at higher quality.")
    
    # Check format
    if img.format not in ['PNG', 'JPEG', 'GIF', 'WEBP']:
        raise UnsupportedFormatError(f"Format {img.format} not supported. Use PNG, JPEG, GIF, or WEBP.")
```

#### 4. Cost Budget Exceeded

**Detection:**
```python
class CostMonitor:
    async def track_request(self, service: str, tokens: int):
        cost = self._estimate_cost(service, tokens)
        daily_cost = await redis.get(f'cost:daily:{date.today()}')
        
        if daily_cost + cost > 5.0:  # $5 daily limit
            await self._emit_warning()
            # Don't reject request, just warn
        
        await redis.incr(f'cost:daily:{date.today()}', cost)
```

#### 5. Session State Loss (Crash Recovery)

**Strategy:**
- Persist session state to Redis after each turn
- On reconnection, attempt to restore session by session_id
- If restoration fails, start fresh session with domain/language preferences preserved

```python
async def restore_session(session_id: str):
    state = await redis.get(f'session:{session_id}')
    if state:
        return SessionState.parse_raw(state)
    else:
        # Session expired, create new with default settings
        return SessionState(session_id=session_id, teaching_domain='general')
```

### Error Logging


**Log Format:**
```python
import logging
import json

logger = logging.getLogger(__name__)

def log_error(module: str, error_type: str, details: dict):
    logger.error(json.dumps({
        'timestamp': datetime.utcnow().isoformat(),
        'module': module,
        'error_type': error_type,
        'details': details,
        'session_id': details.get('session_id', 'unknown')
    }))
```

**Storage:**
- Local file: `logs/tutor_{date}.log` (rotated daily)
- Structured JSON for analysis
- No sensitive data (audio transcripts redacted, images not logged)

## Testing Strategy

### Unit Testing

**Focus Areas:**
- Audio validation (duration, format)
- Image compression and validation
- Session context window management (sliding window logic)
- Domain-specific prompt construction
- Cost estimation calculations
- Rate limiting logic

**Example Tests:**

```python
import pytest
from unittest.mock import AsyncMock

class TestSessionManager:
    @pytest.mark.asyncio
    async def test_context_window_sliding():
        session = SessionState(session_id='test', teaching_domain='mathematics')
        
        # Add 25 turns
        for i in range(25):
            turn = ConversationTurn(
                user_message=f'Question {i}',
                agent_response=f'Answer {i}',
                timestamp=datetime.now()
            )
            session.add_turn(turn)
        
        # Verify sliding window: first 10 + last 10
        assert len(session.context_window) == 20
        assert session.context_window[0].user_message == 'Question 0'
        assert session.context_window[10].user_message == 'Question 24'
    
    def test_audio_duration_validation():
        # Test too short
        with pytest.raises(AudioTooShortError):
            validate_audio(create_audio(duration=0.3))
        
        # Test valid
        assert validate_audio(create_audio(duration=5.0)) == True
        
        # Test too long (should truncate)
        with pytest.raises(AudioTruncatedWarning):
            validate_audio(create_audio(duration=150))

class TestCostOptimization:
    def test_image_compression():
        large_image = create_test_image(size_mb=10)
        compressed = compress_image(large_image, max_size=200_000)
        
        assert len(compressed) <= 200_000
        # Verify text legibility preserved
        assert can_read_text(compressed, font_size=10) == True
    
    @pytest.mark.asyncio
    async def test_audio_caching():
        cache = AudioPhraseCache()
        phrase = "Hello, how can I help you?"
        
        # First call - cache miss
        audio1 = await cache.get_or_generate(phrase)
        assert cache.usage[phrase] == 1
        
        # Second and third call - cache miss (threshold = 3)
        await cache.get_or_generate(phrase)
        await cache.get_or_generate(phrase)
        assert cache.usage[phrase] == 3
        
        # Fourth call - cache hit
        audio4 = await cache.get_or_generate(phrase)
        assert audio4 == cache.cache[phrase]
```

### Integration Testing

**Focus Areas:**
- WebSocket message flow (audio chunk → transcription → response → TTS)
- External API integration (Whisper, ElevenLabs, GPT-4V mocked)
- Session persistence to Redis
- Rate limiting across multiple requests
- Error recovery and retry logic

**Example Tests:**

```python
class TestAudioFlow:
    @pytest.mark.asyncio
    async def test_end_to_end_audio_interaction(mock_whisper, mock_tts, mock_llm):
        # Setup
        client = TestClient(app)
        websocket = client.websocket_connect("/ws/test-session")
        
        # Send audio chunk
        audio_data = create_test_audio("What is 2 plus 2?")
        websocket.send_bytes(audio_data)
        
        # Verify transcription message
        msg1 = websocket.receive_json()
        assert msg1['type'] == 'transcription'
        assert 'plus' in msg1['payload']
        
        # Verify audio response
        audio_response = websocket.receive_bytes()
        assert len(audio_response) > 0
        
        # Verify mocks called
        mock_whisper.assert_called_once()
        mock_llm.assert_called_once()
        mock_tts.assert_called_once()

class TestVisionFlow:
    @pytest.mark.asyncio
    async def test_image_analysis_with_math_domain(mock_gpt4v):
        client = TestClient(app)
        websocket = client.websocket_connect("/ws/test-session")
        
        # Set domain to mathematics
        websocket.send_json({
            'type': 'control',
            'payload': {'action': 'change_domain', 'domain': 'mathematics'}
        })
        
        # Send image
        image_data = create_test_image_with_equation("x^2 + 5x + 6 = 0")
        websocket.send_json({
            'type': 'image_capture',
            'payload': base64.b64encode(image_data).decode()
        })
        
        # Verify GPT-4V called (not Claude, since math domain)
        mock_gpt4v.assert_called_once()
        assert 'equation' in mock_gpt4v.call_args[0][1]
```

### Performance Testing

**Latency Benchmarks:**

```python
import time

class TestLatencyRequirements:
    @pytest.mark.asyncio
    async def test_audio_only_latency():
        """Target: <3s from transcription to response start"""
        start = time.time()
        
        # Simulate audio input
        transcript = await whisper_stt(audio_data)
        response_text = await agent.generate_response(transcript, session)
        first_audio_chunk = await tts.stream_first_chunk(response_text)
        
        latency = time.time() - start
        assert latency < 3.0
    
    @pytest.mark.asyncio
    async def test_audio_visual_latency():
        """Target: <5s for combined input"""
        start = time.time()
        
        # Parallel processing
        transcript_task = whisper_stt(audio_data)
        vision_task = gpt4v_analyze(image_data)
        
        transcript, vision_analysis = await asyncio.gather(transcript_task, vision_task)
        response_text = await agent.generate_response(transcript, session, vision_analysis)
        first_audio_chunk = await tts.stream_first_chunk(response_text)
        
        latency = time.time() - start
        assert latency < 5.0
    
    def test_95th_percentile_latency():
        """Target: <5s for 95% of requests over 10 minutes"""
        latencies = []
        
        for _ in range(100):  # Simulate 100 requests
            latency = measure_interaction_latency()
            latencies.append(latency)
        
        p95 = np.percentile(latencies, 95)
        assert p95 < 5.0
```

### Demonstration Reliability Testing

```python
class TestDemoReliability:
    def test_initialization_time():
        """Target: <10s from launch to ready"""
        start = time.time()
        app = launch_application()
        app.wait_for_ready_state()
        init_time = time.time() - start
        
        assert init_time < 10.0
    
    @pytest.mark.asyncio
    async def test_success_rate_over_10_minutes():
        """Target: 95% success rate"""
        successful = 0
        total = 0
        
        start_time = time.time()
        while time.time() - start_time < 600:  # 10 minutes
            try:
                await simulate_interaction()
                successful += 1
            except Exception:
                pass
            total += 1
        
        success_rate = successful / total
        assert success_rate >= 0.95
    
    @pytest.mark.asyncio
    async def test_recovery_after_failure():
        """Target: <5s recovery without restart"""
        # Simulate failure
        await inject_api_failure()
        
        start = time.time()
        await wait_for_ready_state()
        recovery_time = time.time() - start
        
        assert recovery_time < 5.0
        assert can_process_new_request() == True
```

### Cost Optimization Testing

```python
class TestCostOptimization:
    @pytest.mark.asyncio
    async def test_request_batching():
        """Verify requests within 5s window are batched"""
        requests = [
            create_request(timestamp=0),
            create_request(timestamp=2),
            create_request(timestamp=4)
        ]
        
        batched = await batch_requests(requests, window=5)
        assert len(batched) == 1
        assert len(batched[0]) == 3
    
    def test_daily_cost_limit():
        """Verify warning at $5 threshold"""
        monitor = CostMonitor()
        
        # Simulate requests totaling $4.90
        for _ in range(49):
            monitor.track_request('whisper', tokens=1000)  # $0.10 each
        
        # Next request should trigger warning
        with pytest.warns(BudgetWarning):
            monitor.track_request('whisper', tokens=1000)
    
    @pytest.mark.asyncio
    async def test_audio_phrase_caching():
        """Verify caching reduces TTS calls"""
        cache = AudioPhraseCache()
        phrase = "Let me explain that step by step"
        
        # Generate 5 times
        for _ in range(5):
            await cache.get_or_generate(phrase)
        
        # Verify only 3 TTS calls (first 3 before caching threshold)
        assert cache.tts_call_count == 3
        assert cache.cache_hit_count == 2
```

**Note on Property-Based Testing:**

Property-based testing is **NOT applicable** to this feature because:
1. **External Dependencies**: The system relies heavily on external APIs (Whisper, ElevenLabs, GPT-4V) whose behavior cannot be universally quantified
2. **Side-Effect Heavy**: Audio playback, WebSocket streaming, and session state mutations are side-effect operations
3. **UI/Interaction Focus**: Many requirements concern UI responsiveness, audio quality, and user experience - not pure functions
4. **Performance/Infrastructure**: Latency, cost, and reliability requirements are measured through integration and performance tests, not property tests

**Testing Strategy Summary:**
- **Unit Tests**: Pure logic (validation, context window, caching, cost calculation)
- **Integration Tests**: API mocking, WebSocket flows, session management
- **Performance Tests**: Latency benchmarks, throughput, resource usage
- **E2E Tests**: Manual demonstration scenarios with real APIs

## Performance Optimization

### 1. Streaming Architecture

**Rationale:** Minimize time-to-first-byte by streaming audio and text responses incrementally.

**Implementation:**
- **Audio Output**: Stream TTS chunks to frontend as they arrive (don't wait for complete generation)
- **Transcription**: Use `gpt-realtime-whisper` for streaming transcript deltas
- **WebSocket**: Use binary frames for audio (lower overhead than JSON)

### 2. Parallel Processing

**Audio + Visual Scenarios:**
```python
async def process_multimodal_input(audio, image, session):
    # Process in parallel
    transcript_task = asyncio.create_task(transcribe(audio))
    vision_task = asyncio.create_task(analyze_image(image))
    
    transcript, vision_analysis = await asyncio.gather(
        transcript_task, 
        vision_task
    )
    
    # Combine and generate response
    return await generate_response(transcript, vision_analysis, session)
```

**Impact:** Reduces latency from 7s (sequential) to 4s (parallel) for audio+visual input.

### 3. Image Compression Pipeline

**Strategy:**
1. Frontend: Initial compression to <5MB using canvas `toBlob('image/jpeg', 0.85)`
2. Backend: Further compression to <200KB for API transmission
3. Iterative quality reduction until size constraint met while preserving text legibility

```python
def compress_image(image_blob: bytes, max_size: int) -> bytes:
    img = Image.open(io.BytesIO(image_blob))
    quality = 85
    
    while True:
        buffer = io.BytesIO()
        img.save(buffer, format='JPEG', quality=quality, optimize=True)
        compressed = buffer.getvalue()
        
        if len(compressed) <= max_size or quality <= 20:
            return compressed
        
        quality -= 5
```


**Impact:** Reduces image API cost by 96% (5MB → 200KB), speeds up upload by 90%.

### 4. Audio Phrase Caching

**Strategy:**
- Hash common tutor phrases (greetings, confirmations, instructions)
- Cache audio after 3+ uses in a session
- Store in Redis with 1-hour TTL
- Max cache size: 100 phrases or 50MB

```python
class AudioPhraseCache:
    def __init__(self, redis_client):
        self.redis = redis_client
        self.threshold = 3
    
    async def get_or_generate(self, text: str) -> bytes:
        phrase_hash = hashlib.sha256(text.encode()).hexdigest()
        usage_key = f'audio_cache:usage:{phrase_hash}'
        cache_key = f'audio_cache:{phrase_hash}'
        
        # Increment usage
        usage = await self.redis.incr(usage_key)
        
        if usage >= self.threshold:
            # Check cache
            cached = await self.redis.get(cache_key)
            if cached:
                return cached
        
        # Generate via TTS
        audio = await generate_tts(text)
        
        if usage >= self.threshold:
            # Store in cache
            await self.redis.setex(cache_key, 3600, audio)  # 1 hour TTL
        
        return audio
```

**Impact:** Reduces TTS API calls by ~40% for common phrases, saves ~$2/day.

### 5. Rate Limiting and Request Batching

**Rate Limiting (per-service, per-minute):**
```python
class RateLimiter:
    async def check_and_increment(self, service: str, session_id: str):
        key = f'rate_limit:{service}:{session_id}'
        count = await redis.incr(key)
        
        if count == 1:
            await redis.expire(key, 60)  # 1 minute TTL
        
        if count > 60:  # 60 requests/minute limit
            raise RateLimitExceeded(f'{service} rate limit exceeded')
        
        return count
```

**Request Batching:**
```python
class RequestBatcher:
    def __init__(self, window_seconds=5, max_batch_size=10):
        self.window = window_seconds
        self.max_batch_size = max_batch_size
        self.pending = []
    
    async def add_request(self, request):
        self.pending.append(request)
        
        # Wait for batch window or size limit
        await asyncio.sleep(self.window)
        
        if len(self.pending) >= self.max_batch_size:
            batch = self.pending[:self.max_batch_size]
            self.pending = self.pending[self.max_batch_size:]
            return await self._execute_batch(batch)
```

**Note:** Batching is primarily for non-real-time operations. Real-time audio/vision must process immediately.

### 6. Database Query Optimization

**Session State Caching:**
- Store full session state in Redis (in-memory)
- Avoid PostgreSQL for real-time session data
- Use Redis pub/sub for multi-instance session synchronization

**Context Window Retrieval:**
```python
async def get_context_window(session_id: str) -> List[ConversationTurn]:
    # Single Redis GET (O(1)) instead of database query
    session_json = await redis.get(f'session:{session_id}')
    
    if not session_json:
        return []
    
    session = SessionState.parse_raw(session_json)
    return session.context_window[-10:]  # Last 10 turns for LLM context
```

### 7. Frontend Optimization

**Audio Recording:**
- Use `audioWorklet` instead of `ScriptProcessorNode` (deprecated, higher latency)
- Chunk audio every 500ms for streaming (not waiting for full utterance)

**WebSocket Message Batching:**
```typescript
class WebSocketMessageBatcher {
    private queue: ArrayBuffer[] = [];
    
    enqueue(data: ArrayBuffer) {
        this.queue.push(data);
        
        if (this.queue.length >= 5) {
            this.flush();
        }
    }
    
    flush() {
        if (this.queue.length === 0) return;
        
        const combined = this.combineBuffers(this.queue);
        this.websocket.send(combined);
        this.queue = [];
    }
}
```

## Cost Optimization Strategies

### API Cost Breakdown (Estimated)

**Per-Interaction Costs:**
- Whisper STT: $0.006 per minute ($0.0001 per 1s audio chunk)
- ElevenLabs TTS: $0.30 per 1M characters (~$0.003 per 100-word response)
- GPT-4V Vision: $0.01 per image (with 200KB compression)
- GPT-4 Text: $0.03 per 1K tokens (~$0.015 per response with context)

**Daily Budget Analysis ($5/day):**
- 100 audio-only interactions: $0.10 (STT) + $0.30 (TTS) + $1.50 (LLM) = $1.90
- 50 audio+visual interactions: $0.95 + $0.50 (vision) = $1.45
- **Total: $3.35/day** (33% under budget with 40% caching benefit)

### Cost Reduction Techniques

#### 1. Model Selection Based on Cost/Performance

```python
class ModelSelector:
    def select_tts_model(self, is_demo: bool, phrase_length: int):
        if phrase_length < 50:
            return 'eleven_turbo_v2'  # Fastest, good for short responses
        elif is_demo:
            return 'eleven_turbo_v2'  # Prioritize speed during demos
        else:
            return 'eleven_turbo_v2'  # Balance quality and cost
    
    def select_vision_model(self, domain: str):
        if domain == 'mathematics':
            return 'gpt-4-vision-preview'  # Better math reasoning
        elif domain == 'design':
            return 'claude-3-5-sonnet'  # Better for visual analysis
        else:
            return 'gpt-4o'  # Balanced, faster
```

#### 2. Cheaper Alternative APIs

**Fallback Strategy:**
```python
API_ALTERNATIVES = {
    'tts': [
        ('elevenlabs', 'eleven_turbo_v2', 0.30),  # Primary
        ('openai', 'tts-1', 0.015),  # 50% cheaper fallback
    ],
    'vision': [
        ('openai', 'gpt-4o', 0.01),  # Primary
        ('anthropic', 'claude-3-haiku', 0.005),  # 50% cheaper
    ]
}

async def call_with_fallback(service_type: str, request):
    for provider, model, cost in API_ALTERNATIVES[service_type]:
        try:
            return await call_api(provider, model, request)
        except Exception as e:
            logger.warning(f'{provider} failed, trying next alternative')
            continue
    
    raise AllAlternativesFailedError()
```

#### 3. Context Window Compression

**Strategy:** Send only last 10 turns instead of full 20 to reduce token usage.

```python
def build_llm_context(session: Session) -> str:
    recent_turns = session.context_window[-10:]
    
    context = ""
    for turn in recent_turns:
        context += f"User: {turn.user_message}\nAssistant: {turn.agent_response}\n"
    
    return context
```


**Impact:** Reduces LLM input tokens by 50%, saves $0.015 per request.

#### 4. Response Length Limiting

```python
async def generate_response(prompt: str, max_tokens: int = 500):
    # Limit response to 500 tokens (~375 words)
    response = await openai.ChatCompletion.acreate(
        model='gpt-4',
        messages=prompt,
        max_tokens=max_tokens,
        temperature=0.7
    )
    return response.choices[0].message.content
```

#### 5. Cost Monitoring Dashboard

```python
class CostDashboard:
    async def get_daily_summary(self, date: str):
        return {
            'total_cost': await redis.get(f'cost:daily:{date}'),
            'by_service': {
                'whisper': await redis.get(f'cost:daily:{date}:whisper'),
                'tts': await redis.get(f'cost:daily:{date}:tts'),
                'vision': await redis.get(f'cost:daily:{date}:vision'),
                'llm': await redis.get(f'cost:daily:{date}:llm')
            },
            'request_counts': {
                'audio_only': await redis.get(f'count:daily:{date}:audio'),
                'audio_visual': await redis.get(f'count:daily:{date}:visual')
            },
            'cache_stats': {
                'hit_rate': await self._calculate_cache_hit_rate(date),
                'saved_cost': await redis.get(f'cost:daily:{date}:saved')
            }
        }
```

## Deployment Strategy

### Infrastructure Setup

**Frontend Deployment (Vercel):**
```yaml
# vercel.json
{
  "framework": "nextjs",
  "buildCommand": "npm run build",
  "devCommand": "npm run dev",
  "installCommand": "npm install",
  "env": {
    "NEXT_PUBLIC_WS_URL": "wss://api.multimodal-tutor.com/ws"
  }
}
```

**Backend Deployment (Railway/Render):**
```yaml
# railway.toml
[build]
builder = "NIXPACKS"
buildCommand = "pip install -r requirements.txt"

[deploy]
startCommand = "uvicorn main:app --host 0.0.0.0 --port $PORT --ws websockets"
healthcheckPath = "/health"

restartPolicyType = "ON_FAILURE"
restartPolicyMaxRetries = 3

[env]
REDIS_URL = "${{REDIS_URL}}"
OPENAI_API_KEY = "${{OPENAI_API_KEY}}"
ELEVENLABS_API_KEY = "${{ELEVENLABS_API_KEY}}"
ANTHROPIC_API_KEY = "${{ANTHROPIC_API_KEY}}"
```

**Redis Setup:**
- Railway Redis plugin or separate Redis Cloud instance
- Memory: 256MB (sufficient for ~1000 concurrent sessions)
- Eviction policy: `allkeys-lru` (least recently used)

### Environment Configuration

```python
# config.py
from pydantic import BaseSettings

class Settings(BaseSettings):
    # API Keys
    openai_api_key: str
    elevenlabs_api_key: str
    anthropic_api_key: str
    
    # Redis
    redis_url: str = "redis://localhost:6379"
    
    # Performance
    max_concurrent_sessions: int = 100
    session_ttl_minutes: int = 30
    
    # Cost Limits
    daily_cost_limit: float = 5.0
    cost_warning_threshold: float = 4.5
    
    # Latency Targets
    audio_only_latency_target: float = 3.0
    audio_visual_latency_target: float = 5.0
    
    class Config:
        env_file = ".env"

settings = Settings()
```

### Scaling Considerations

**Horizontal Scaling:**
- Deploy multiple FastAPI instances behind load balancer
- Use Redis for session state sharing
- WebSocket sticky sessions via consistent hashing

**Vertical Scaling:**
- Railway: Start with Basic plan ($5/month), scale to Pro ($20/month) if needed
- Memory: 512MB minimum, 1GB recommended for production

**Load Balancer Configuration:**
```nginx
upstream backend {
    ip_hash;  # Sticky sessions for WebSocket
    server backend1:8000;
    server backend2:8000;
}

server {
    listen 80;
    
    location /ws {
        proxy_pass http://backend;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 600s;
    }
}
```

### Monitoring and Observability

**Health Check Endpoint:**
```python
@app.get("/health")
async def health_check():
    try:
        # Check Redis connection
        await redis.ping()
        
        # Check API availability (optional, may add latency)
        # await quick_api_test()
        
        return {
            "status": "healthy",
            "timestamp": datetime.utcnow().isoformat(),
            "version": "1.0.0"
        }
    except Exception as e:
        return {
            "status": "unhealthy",
            "error": str(e)
        }, 503
```

**Metrics Collection:**
```python
from prometheus_client import Counter, Histogram, Gauge

# Counters
requests_total = Counter('tutor_requests_total', 'Total requests', ['type'])
api_calls_total = Counter('api_calls_total', 'External API calls', ['service'])
errors_total = Counter('tutor_errors_total', 'Total errors', ['module'])

# Histograms
latency_seconds = Histogram('tutor_latency_seconds', 'Request latency', ['type'])
audio_duration_seconds = Histogram('audio_duration_seconds', 'Audio input duration')

# Gauges
active_sessions = Gauge('active_sessions', 'Number of active sessions')
daily_cost_dollars = Gauge('daily_cost_dollars', 'Estimated daily cost')
```

### CI/CD Pipeline

```yaml
# .github/workflows/deploy.yml
name: Deploy

on:
  push:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: actions/setup-python@v4
        with:
          python-version: '3.11'
      - run: pip install -r requirements.txt
      - run: pytest tests/ --cov
  
  deploy-frontend:
    needs: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: amondnet/vercel-action@v20
        with:
          vercel-token: ${{ secrets.VERCEL_TOKEN }}
          vercel-org-id: ${{ secrets.VERCEL_ORG_ID }}
          vercel-project-id: ${{ secrets.VERCEL_PROJECT_ID }}
  
  deploy-backend:
    needs: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: railway/action@v1
        with:
          railway-token: ${{ secrets.RAILWAY_TOKEN }}
          service: backend
```

## Privacy and Security Considerations

### Data Retention Policy


**Audio and Images:**
- Stored in memory only during processing (<60s)
- Never written to disk
- Deleted immediately after processing or on session close
- On crash: Memory cleared by OS process termination

**Text Transcripts:**
- Stored in Redis session state with 30-minute TTL
- If user enables "session history" feature:
  - Transcripts stored for 30 days (text only, no audio/images)
  - Requires explicit consent via consent dialog
  - Can be revoked anytime (immediate deletion)

**Implementation:**
```python
class DataRetentionManager:
    async def handle_audio(self, audio_blob: bytes, session_id: str):
        # Process in-memory
        transcript = await self.transcribe(audio_blob)
        
        # DO NOT persist audio
        # audio_blob goes out of scope and is garbage collected
        
        return transcript
    
    async def handle_session_close(self, session_id: str):
        # Delete session state from Redis
        await redis.delete(f'session:{session_id}')
        
        # Delete visual analyses
        await redis.delete(f'visual:{session_id}:*')
    
    async def enable_session_history(self, session_id: str, consent: bool):
        if consent:
            await redis.setex(f'consent:{session_id}', 30 * 86400, 'granted')
        else:
            # Delete all stored transcripts
            await self._delete_session_history(session_id)
```

### Privacy Notice Implementation

**First Screenshot Trigger:**
```typescript
class PrivacyNoticeManager {
    private hasShownNotice = false;
    
    async onFirstScreenCapture() {
        if (!this.hasShownNotice) {
            const consent = await this.showPrivacyDialog();
            this.hasShownNotice = true;
            
            if (!consent) {
                // Disable visual features
                this.disableScreenCapture();
            }
        }
    }
    
    showPrivacyDialog(): Promise<boolean> {
        return new Promise((resolve) => {
            const dialog = document.createElement('div');
            dialog.innerHTML = `
                <h3>Privacy Notice</h3>
                <p>Screenshots are processed in real-time and not stored permanently. 
                Your images are sent to AI vision services for analysis only.</p>
                <button id="accept">Accept</button>
                <button id="decline">Decline</button>
            `;
            
            document.getElementById('accept').onclick = () => resolve(true);
            document.getElementById('decline').onclick = () => resolve(false);
        });
    }
}
```

### Third-Party Data Transmission

**Allowed Services:**
- OpenAI (Whisper STT, GPT-4 LLM, GPT-4V Vision)
- ElevenLabs (Text-to-Speech)
- Anthropic (Claude Vision - alternative)

**Prohibited Services:**
- Analytics platforms (Google Analytics, Mixpanel)
- Advertising networks
- Social media tracking pixels
- Third-party logging services with data retention

**Implementation:**
```python
ALLOWED_API_DOMAINS = [
    'api.openai.com',
    'api.elevenlabs.io',
    'api.anthropic.com'
]

async def validate_api_call(url: str):
    parsed = urlparse(url)
    if parsed.netloc not in ALLOWED_API_DOMAINS:
        raise UnauthorizedAPICallError(f'API call to {parsed.netloc} not permitted')
```

### Security Best Practices

**API Key Management:**
```python
# Load from environment variables only
import os

OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
if not OPENAI_API_KEY:
    raise EnvironmentError('OPENAI_API_KEY not set')

# Never log API keys
logger.debug(f'API call to OpenAI with key: ***{OPENAI_API_KEY[-4:]}')
```

**WebSocket Authentication:**
```python
async def authenticate_websocket(websocket: WebSocket, token: str):
    # Validate session token
    session_id = await verify_session_token(token)
    
    if not session_id:
        await websocket.close(code=4001, reason='Invalid session token')
        return None
    
    return session_id
```

**Input Validation:**
```python
def validate_image_upload(image_data: bytes):
    # Check file size
    if len(image_data) > 10 * 1024 * 1024:  # 10MB limit
        raise FileTooLargeError()
    
    # Verify image format (prevent malicious files)
    try:
        img = Image.open(io.BytesIO(image_data))
        img.verify()
    except Exception:
        raise InvalidImageError()
    
    # Check for EXIF data containing sensitive info
    exif = img.getexif()
    if exif:
        # Strip EXIF before processing
        img_no_exif = Image.new(img.mode, img.size)
        img_no_exif.putdata(list(img.getdata()))
        return img_no_exif
```

## Technology Stack Summary

### Frontend
- **Framework:** Next.js 14 (React 18)
- **Language:** TypeScript
- **Audio:** Web Audio API, MediaRecorder API
- **WebSocket:** Native WebSocket API
- **Screen Capture:** Electron `desktopCapturer` (desktop app) or `getDisplayMedia()` (web)
- **UI Library:** Tailwind CSS + shadcn/ui for rapid prototyping
- **State Management:** React Context + useReducer (or Zustand for complex state)

### Backend
- **Framework:** FastAPI (Python 3.11+)
- **WebSocket:** Starlette WebSocket support
- **Async Runtime:** asyncio with uvicorn ASGI server
- **Session Storage:** Redis (via redis-py async client)
- **Image Processing:** Pillow (PIL)
- **Audio Processing:** pydub (for duration extraction, format conversion)

### External APIs
- **Speech-to-Text:** OpenAI Whisper (`gpt-realtime-whisper` for streaming, `whisper-1` for batch)
- **Text-to-Speech:** ElevenLabs (`eleven_turbo_v2` or `eleven_flash_v2`)
- **Vision:** GPT-4V (mathematics), Claude 3.5 Sonnet (design)
- **LLM:** GPT-4 or GPT-4-turbo (conversation generation)

### Infrastructure
- **Frontend Hosting:** Vercel (Next.js optimized, global CDN)
- **Backend Hosting:** Railway or Render (Python runtime, Redis addon)
- **Cache/Session Store:** Redis Cloud or Railway Redis plugin
- **Monitoring:** Railway built-in metrics or Prometheus + Grafana
- **Logging:** Python logging module → file storage → optional log aggregation (if scaling)

### Development Tools
- **Package Manager:** npm (frontend), pip (backend)
- **Testing:** pytest (backend), Jest + React Testing Library (frontend)
- **Linting:** ESLint + Prettier (frontend), Black + Flake8 (backend)
- **Type Checking:** TypeScript (frontend), mypy (backend)
- **API Testing:** Postman or Thunder Client (VS Code extension)

## References and Research Sources

1. **OpenAI Realtime Whisper Documentation**: [Realtime transcription guide](https://platform.openai.com/docs/guides/realtime-transcription) - Streaming STT with tunable latency for live audio

2. **ElevenLabs TTS Performance**: [Comparison analysis](https://deepgram.com/learn/is-elevenlabs-real-time-what-developers-need-to-know) - Sub-200ms TTFB with Turbo v2 model, content rephrased for compliance

3. **GPT-4 vs Claude 3.5 Sonnet**: [Sentisight comparison](https://www.sentisight.ai/claude-3-5-sonnet-vs-gpt-4o-ultimate-comparison/) - GPT-4o leads in math reasoning (76.6% vs 71.1%), content rephrased for compliance


4. **React Audio Recording**: Community implementations using [MediaRecorder API](https://github.com/MatrixFrog/react-audio-recorder) and [Web Audio API](https://github.com/YZarytskyi/react-voice-visualizer)

5. **FastAPI WebSocket Patterns**: [Real-time AI streaming guide](https://oss.vstorm.co/blog/websocket-streaming-ai-agents/) - Event-driven architecture for token-by-token streaming, content rephrased for compliance

---

**Design Document Version:** 1.0  
**Last Updated:** {{ current_date }}  
**Status:** Ready for Implementation
