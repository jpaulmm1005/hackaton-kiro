# Multimodal AI Tutor

A real-time educational assistant that combines audio conversation, visual context understanding, and natural voice interaction. The system enables students to ask questions verbally while the tutor analyzes their screen content to provide contextual, domain-specific guidance.

## Features

- **Bidirectional Audio**: Natural voice conversation with <3s speech-to-text and <2s text-to-speech latency
- **Visual Context Understanding**: On-demand screen capture with OCR, equation recognition, and design analysis
- **Domain Specialization**: Mathematics, language learning, and design feedback
- **Conversational Memory**: Context window maintaining 20 conversation turns with visual references
- **Real-Time Performance**: <5s total response latency for 95% of interactions

## Tech Stack

### Frontend
- Next.js 16 (React 19) with TypeScript
- Tailwind CSS v4 for styling
- Web Audio API for audio capture/playback
- WebSocket for real-time communication

### Backend
- FastAPI (Python 3.10+, 3.11 recommended and used in deployment)
- Redis for session management
- Groq (Whisper large-v3-turbo) for speech-to-text
- Groq (Llama 3.3 70B) for tutor responses
- ElevenLabs for text-to-speech
- Gemini 2.5 Flash for visual analysis; Claude 3.5 Sonnet for the design domain

Every provider on the main path runs on a free tier, so a full demo costs
nothing. Groq and Gemini both speak the OpenAI wire protocol, so switching back
to OpenAI is a matter of two environment variables.

## Prerequisites

- Node.js 18+ and npm
- Python 3.11+
- Redis (optional — the backend falls back to in-memory sessions)
- API Keys (all free, no credit card):
  - Groq — <https://console.groq.com/keys>
  - Google Gemini — <https://aistudio.google.com/apikey>
  - ElevenLabs — <https://elevenlabs.io/app/settings/api-keys>
  - Anthropic — optional, design domain only

## Installation

### 1. Clone the repository

```bash
cd "d:\Hackaton Kiro"
```

### 2. Backend Setup

```bash
cd backend

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment variables
cp .env.template .env
# Edit .env and add your API keys
```

### 3. Frontend Setup

```bash
cd frontend

# Install dependencies
npm install

# Configure environment variables
cp .env.local.template .env.local
# Edit .env.local if needed (default: ws://localhost:8000)
```

### 4. Redis Setup

**Option A: Local Redis (Windows)**
```bash
# Install via Chocolatey
choco install redis-64

# Start Redis
redis-server
```

**Option B: Redis Cloud**
- Sign up at https://redis.com/try-free/
- Create a free database
- Update `REDIS_URL` in backend/.env

## Running the Application

### Terminal 1: Start Redis (if running locally)
```bash
redis-server
```

### Terminal 2: Start Backend
```bash
cd backend
venv\Scripts\activate  # Windows
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Backend will be available at: http://localhost:8000

### Terminal 3: Start Frontend
```bash
cd frontend
npm run dev
```

Frontend will be available at: http://localhost:3000

## Configuration

### Backend Environment Variables (`.env`)

```env
# API Keys
GROQ_API_KEY=gsk_...
GEMINI_API_KEY=AIza...
ELEVENLABS_API_KEY=sk_...
# ANTHROPIC_API_KEY=sk-ant-...   # optional, design domain only

# Redis
REDIS_URL=redis://localhost:6379

# Performance
MAX_CONCURRENT_SESSIONS=100
SESSION_TTL_MINUTES=30

# Cost Limits
DAILY_COST_LIMIT=5.0
COST_WARNING_THRESHOLD=4.5
```

### Frontend Environment Variables (`.env.local`)

```env
# Backend WebSocket URL (wss:// when the page is served over HTTPS)
NEXT_PUBLIC_WS_URL=ws://localhost:8000

# Must match ACCESS_TOKEN in the backend. Empty locally, required in production.
NEXT_PUBLIC_ACCESS_TOKEN=

# Debug mode
NEXT_PUBLIC_DEBUG_MODE=true
```

## Routes

| Route | What it is |
| --- | --- |
| `/` | Redirects to `/tutor` |
| `/tutor` | The tutor interface: push-to-talk, "Show This", domain picker, mute, reset |
| `/capture-demo` | Screen-capture-only debug page, kept from an early task |

## Project Structure

```
.
├── backend/
│   ├── main.py                 # FastAPI entry point
│   ├── config.py               # Configuration management
│   ├── models.py               # Pydantic data models
│   ├── redis_client.py         # Redis connection
│   ├── session_manager.py      # Session state management
│   ├── audio_processor.py      # Whisper transcription
│   ├── audio_output_processor.py  # ElevenLabs streaming TTS
│   ├── audio_cache.py          # Phrase cache (cost optimization)
│   ├── vision_processor.py     # GPT-4V and Claude image analysis
│   ├── tutor_agent.py          # Domain-specific response generation
│   ├── error_handling.py       # Retries, error logging, session preservation
│   ├── latency_monitor.py      # Progress indicator + timeout watchdog
│   ├── rate_limiter.py         # Per-service request limits
│   ├── cost_tracker.py         # API usage and daily budget tracking
│   ├── privacy.py              # In-memory media, consent, approved endpoints
│   ├── conftest.py             # Test fixtures (in-memory Redis, live-API skip)
│   ├── render.yaml             # Render deployment blueprint
│   ├── requirements.txt        # Python dependencies
│   └── .env.template           # Environment template
│
├── frontend/
│   ├── app/                    # Next.js app directory
│   ├── public/                 # Static assets
│   ├── .env.local              # Frontend environment
│   └── package.json            # Node dependencies
│
└── README.md                   # This file
```

## API Endpoints

### REST Endpoints

- `GET /` - Root endpoint
- `GET /health` - Health check

### WebSocket Endpoint

- `WS /ws/{session_id}` - Real-time communication

## Development

### Running Tests

**Backend:**
```bash
cd backend
pytest
```

Tests run without Redis and without API keys: `conftest.py` swaps in an
in-memory Redis (`fakeredis`) and skips the tests that call real paid APIs.
Once real keys are set in `.env`, run those too:

```bash
cd backend
pytest -m live_api
```

**Frontend:**
```bash
cd frontend
npm test
```

### Code Quality

**Backend:**
```bash
# Format code
black .

# Lint
flake8 .

# Type checking
mypy .
```

**Frontend:**
```bash
# Lint
npm run lint

# Format
npm run format
```

## Deployment

### Frontend (Vercel)
1. Connect repository to Vercel
2. Set environment variable: `NEXT_PUBLIC_WS_URL`
3. Deploy

### Backend (Railway/Render)
1. Connect repository to Railway/Render
2. Add Redis addon
3. Set environment variables
4. Deploy

## Troubleshooting

### Redis Connection Issues
- Ensure Redis is running: `redis-cli ping` (should return PONG)
- Check REDIS_URL in .env

### WebSocket Connection Failed
- Verify backend is running on port 8000
- Check NEXT_PUBLIC_WS_URL in frontend/.env.local
- Ensure CORS settings in main.py include frontend URL

### API Key Errors
- Verify all API keys are set in backend/.env
- Check API key format (Groq: gsk_..., Gemini: AIza..., ElevenLabs: sk_...)
- On Gemini, a 429 usually means the project has billing enabled and left the
  free tier, not that you exceeded the quota

## License

MIT License - see LICENSE file for details

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make changes and test
4. Submit a pull request

## Support

For issues and questions, please create an issue in the repository.
