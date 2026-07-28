"""
Multimodal AI Tutor - FastAPI Backend
Main entry point for the WebSocket server and API endpoints
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional
import asyncio
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# Container signatures used to tell an audio frame from an image frame.
# Size alone cannot do this: an utterance recorded at the client's 32 kbps
# crosses any sensible byte threshold after ~2.5 seconds of speech.
_IMAGE_SIGNATURES = (
    b"\xff\xd8\xff",          # JPEG
    b"\x89PNG\r\n\x1a\n",     # PNG
    b"GIF87a",
    b"GIF89a",
)
_AUDIO_SIGNATURES = (
    b"\x1a\x45\xdf\xa3",      # WebM / Matroska (MediaRecorder default)
    b"OggS",                  # Ogg
    b"ID3",                   # MP3 with tag
    b"fLaC",
)

# Fallback for bytes that carry no recognizable header
_UNKNOWN_BINARY_IMAGE_THRESHOLD = 10240


def classify_binary_frame(data: bytes) -> str:
    """
    Decide whether a binary WebSocket frame is audio or an image.

    Real captures are identified by their container header. Headerless bytes
    fall back to the old size heuristic, which is only ever right by accident
    but keeps unsigned test fixtures behaving predictably.

    Returns:
        "audio" or "image"
    """
    if any(data.startswith(sig) for sig in _IMAGE_SIGNATURES):
        return "image"

    # RIFF is shared by WAV and WEBP; the form type at offset 8 disambiguates
    if data.startswith(b"RIFF") and len(data) >= 12:
        return "image" if data[8:12] == b"WEBP" else "audio"

    if any(data.startswith(sig) for sig in _AUDIO_SIGNATURES):
        return "audio"

    # MP4/M4A audio puts a size field before the 'ftyp' box
    if len(data) > 12 and data[4:8] == b"ftyp":
        return "audio"

    return "image" if len(data) > _UNKNOWN_BINARY_IMAGE_THRESHOLD else "audio"


def _verify_approved_endpoints():
    """
    Fail fast if a client is pointed at a host we are not allowed to send user
    data to, e.g. through an OPENAI_BASE_URL override (Requirements 13.5, 13.6).
    """
    from audio_output_processor import AudioOutputProcessor
    from privacy import assert_allowed_endpoint
    from tutor_agent import tutor_agent
    from vision_processor import VisionProcessor

    vision = VisionProcessor()
    for url in (
        str(tutor_agent.client.base_url),
        str(vision.openai_client.base_url),
        str(vision.anthropic_client.base_url),
        AudioOutputProcessor.BASE_URL,
    ):
        assert_allowed_endpoint(url)

    logger.info("All API clients point at approved endpoints")


async def _warm_up_providers() -> None:
    """
    Open a connection to each provider with a throwaway request.

    Failures are logged and swallowed: a cold first request is slow, but a
    warm-up that cannot reach the provider must not stop the app from starting.
    """
    from tutor_agent import tutor_agent
    from vision_processor import VisionProcessor

    async def _warm(name, coro):
        try:
            await coro
            logger.info(f"Warmed up {name}")
        except Exception as exc:
            logger.warning(f"Could not warm up {name}: {exc}")

    await asyncio.gather(
        _warm("Groq", tutor_agent.client.chat.completions.create(
            model=settings.tutor_model,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=1,
        )),
        _warm("Gemini", VisionProcessor().openai_client.chat.completions.create(
            model=settings.vision_model,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=1,
            reasoning_effort=settings.vision_reasoning_effort,
        )),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Connect shared resources on startup and release them on shutdown.

    Without this the first session operation would fail with
    "Redis client not connected".
    """
    from cost_tracker import cost_tracker
    from redis_client import redis_client

    _verify_approved_endpoints()

    try:
        await redis_client.connect()
    except Exception as exc:
        # The demo can still run without Redis; sessions just won't persist
        logger.error(f"Starting without Redis persistence: {exc}")

    # Log API usage and cost every 60 seconds (Requirement 15.7)
    await cost_tracker.start_reporting()

    # The first call to each provider pays TLS setup and a cold model: measured
    # at 38s against Gemini, which would blow the 4s analysis budget on the
    # demo's very first screen capture. Warm the connections in the background
    # so startup is not blocked (Requirement 14.1).
    asyncio.create_task(_warm_up_providers())

    yield

    await cost_tracker.stop_reporting()
    try:
        await redis_client.disconnect()
    except Exception as exc:
        logger.warning(f"Error closing Redis connection: {exc}")


app = FastAPI(title="Multimodal AI Tutor API", version="1.0.0", lifespan=lifespan)

# CORS configuration
from config import settings

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,  # set ALLOWED_ORIGINS in deployment
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    """Root endpoint"""
    return {"message": "Multimodal AI Tutor API", "version": "1.0.0"}


@app.get("/health")
async def health_check():
    """Health check endpoint for monitoring and platform restart policies"""
    from cost_tracker import cost_tracker
    from redis_client import redis_client

    redis_ok = False
    try:
        await redis_client.client.ping()
        # The in-memory stand-in also answers a ping, but reporting it as a
        # healthy Redis would hide that sessions are not being persisted
        redis_ok = not redis_client.is_fallback
    except Exception:
        redis_ok = False

    return {
        "status": "healthy" if redis_ok else "degraded",
        "service": "multimodal-ai-tutor",
        "version": "1.0.0",
        "redis": "connected" if redis_ok else ("in-memory-fallback" if redis_client.is_fallback else "unavailable"),
        "daily_cost_usd": round(cost_tracker.daily_cost, 4),
        "over_budget": cost_tracker.over_budget(),
    }


@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """
    WebSocket endpoint for real-time audio/visual communication
    
    Handles:
    - Session ID validation
    - Message routing by type (audio_chunk, image_capture, control)
    - Connection lifecycle (connect, disconnect, timeout)
    - Error handling and graceful degradation
    
    Args:
        websocket: WebSocket connection
        session_id: Unique session identifier
        
    Requirements: 1.8, 14.3, 10.6
    """
    from session_manager import session_manager
    from models import MessageType
    import base64
    import json
    import asyncio
    
    # Validate session_id
    if not session_id or len(session_id.strip()) == 0:
        await websocket.close(code=1008, reason="Invalid session ID")
        logger.warning("WebSocket connection rejected: invalid session ID")
        return

    # Optional shared-secret gate. Without it a public deployment lets anyone
    # spend the project's API budget, so ACCESS_TOKEN should always be set in
    # production; leaving it unset keeps local development frictionless.
    if settings.access_token:
        if websocket.query_params.get("token") != settings.access_token:
            await websocket.close(code=4001, reason="Invalid access token")
            logger.warning(f"WebSocket rejected for session {session_id}: bad access token")
            return

    # Accept connection
    await websocket.accept()
    logger.info(f"WebSocket connection established for session: {session_id}")
    
    # Get or create session
    try:
        session = await session_manager.get_or_create(session_id)
    except Exception as e:
        logger.error(f"Failed to create session {session_id}: {e}")
        await websocket.close(code=1011, reason="Session creation failed")
        return
    
    # Connection timeout task
    timeout_seconds = 30 * 60  # 30 minutes
    last_activity = asyncio.get_event_loop().time()
    
    async def check_timeout():
        """Check for inactivity timeout"""
        nonlocal last_activity
        while True:
            await asyncio.sleep(60)  # Check every minute
            current_time = asyncio.get_event_loop().time()
            if current_time - last_activity > timeout_seconds:
                logger.info(f"Session {session_id} timed out due to inactivity")
                await websocket.close(code=1000, reason="Session timeout")
                break
    
    # Start timeout checker
    timeout_task = asyncio.create_task(check_timeout())
    
    try:
        while True:
            # Update last activity time
            last_activity = asyncio.get_event_loop().time()
            
            # Receive messages (can be JSON or binary)
            data = await websocket.receive()
            
            if "text" in data:
                # JSON message - parse and route
                try:
                    message = json.loads(data["text"])
                    message_type = message.get("type")
                    payload = message.get("payload")
                    
                    logger.info(f"Received message type: {message_type} for session: {session_id}")
                    
                    # Route based on message type
                    if message_type == MessageType.CONTROL:
                        await handle_control_message(websocket, session_id, payload)
                    elif message_type == MessageType.AUDIO_VISUAL:
                        # Audio and screenshot in one turn, base64 encoded, so
                        # both can be processed in parallel (Req 6.3, 15.3)
                        await handle_combined_audio_visual_message(
                            websocket,
                            session_id,
                            base64.b64decode(payload["audio"]) if payload.get("audio") else None,
                            base64.b64decode(payload["image"]) if payload.get("image") else None,
                        )
                    elif message_type == MessageType.IMAGE_CAPTURE:
                        # A screenshot on its own, base64 encoded inside JSON.
                        # Clients that cannot correlate two binary frames use
                        # this instead of a raw frame.
                        image_b64 = payload.get("image") if isinstance(payload, dict) else payload
                        await handle_image_message(
                            websocket, session_id, base64.b64decode(image_b64)
                        )
                    elif message_type == MessageType.TRANSCRIPTION:
                        # Transcription from client (if doing client-side STT)
                        await handle_transcription_message(websocket, session_id, payload)
                    else:
                        logger.warning(f"Unknown message type: {message_type}")
                        await websocket.send_json({
                            "type": MessageType.ERROR,
                            "payload": {
                                "module": "websocket_router",
                                "error_type": "unknown_message_type",
                                "message": f"Tipo de mensaje desconocido: {message_type}"
                            }
                        })
                
                except json.JSONDecodeError as e:
                    logger.error(f"Failed to parse JSON message: {e}")
                    await websocket.send_json({
                        "type": MessageType.ERROR,
                        "payload": {
                            "module": "websocket_router",
                            "error_type": "json_parse_error",
                            "message": "El formato JSON no es válido"
                        }
                    })
                except Exception as e:
                    logger.error(f"Error handling text message: {e}")
                    await websocket.send_json({
                        "type": MessageType.ERROR,
                        "payload": {
                            "module": "websocket_router",
                            "error_type": "processing_error",
                            "message": str(e)
                        }
                    })
                
            elif "bytes" in data:
                # Binary data - determine if audio or image by size/header
                binary_data = data["bytes"]
                logger.info(f"Received binary data: {len(binary_data)} bytes for session: {session_id}")
                
                try:
                    # Route by container header, not by size: a spoken sentence
                    # outgrows any byte threshold long before it stops being audio
                    if classify_binary_frame(binary_data) == "image":
                        await handle_image_message(websocket, session_id, binary_data)
                    else:
                        await handle_audio_message(websocket, session_id, binary_data)
                except Exception as e:
                    logger.error(f"Error handling binary message: {e}")
                    await websocket.send_json({
                        "type": MessageType.ERROR,
                        "payload": {
                            "module": "websocket_router",
                            "error_type": "processing_error",
                            "message": str(e)
                        }
                    })
            
            # `websocket.receive()` only ever yields "text" or "bytes"; a
            # combined turn arrives as an audio_visual message on the text
            # branch above.

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected for session: {session_id}")
    except Exception as e:
        logger.error(f"WebSocket error for session {session_id}: {str(e)}")
        try:
            await websocket.close(code=1011, reason=str(e))
        except:
            pass
    finally:
        # Cancel timeout task
        timeout_task.cancel()

        # Release the session's data. Media buffers always go; transcripts stay
        # only if the user opted into session history (Requirements 13.2, 13.3)
        from privacy import close_session_data

        try:
            keep_history = bool(getattr(session, "history_consent", False))
            if keep_history:
                await session_manager.save(session)
            await close_session_data(session_id, keep_history=keep_history)
            logger.info(
                f"Session {session_id} closed (history {'kept' if keep_history else 'deleted'})"
            )
        except Exception as e:
            logger.error(f"Failed to clear session data on disconnect: {e}")


async def handle_control_message(websocket: WebSocket, session_id: str, payload: dict):
    """
    Handle control messages (start_session, reset, change_domain, mute, unmute)
    
    Args:
        websocket: WebSocket connection
        session_id: Session identifier
        payload: Control message payload with action and params
    """
    from session_manager import session_manager
    from models import MessageType, TeachingDomain
    from privacy import revoke_history_consent

    action = payload.get("action")
    params = payload.get("params", {})
    
    logger.info(f"Handling control action: {action} for session: {session_id}")
    
    try:
        if action == "start_session":
            # Initialize or reinitialize session
            session = await session_manager.get_or_create(session_id)
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": "Sesión iniciada",
                    "session_id": session_id,
                    "teaching_domain": session.teaching_domain
                }
            })
        
        elif action == "reset":
            # Clear session context
            await session_manager.cleanup(session_id)
            session = await session_manager.get_or_create(session_id)
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": "Sesión reiniciada",
                    "session_id": session_id
                }
            })
        
        elif action == "change_domain":
            # Update teaching domain
            domain_str = params.get("domain")
            if domain_str:
                try:
                    domain = TeachingDomain(domain_str)
                    await session_manager.update_teaching_domain(session_id, domain)
                    await websocket.send_json({
                        "type": MessageType.INFO,
                        "payload": {
                            "message": f"Cambiamos a {domain_str}",
                            "teaching_domain": domain_str
                        }
                    })
                except ValueError:
                    await websocket.send_json({
                        "type": MessageType.ERROR,
                        "payload": {
                            "module": "control_handler",
                            "error_type": "invalid_domain",
                            "message": f"Área de estudio no válida: {domain_str}"
                        }
                    })
            else:
                await websocket.send_json({
                    "type": MessageType.ERROR,
                    "payload": {
                        "module": "control_handler",
                        "error_type": "missing_parameter",
                        "message": "Falta indicar el área de estudio"
                    }
                })
        
        elif action == "set_language":
            # Target language and CEFR level for the language-learning domain.
            # Both feed the tutor prompt and the voice the answer is spoken in
            # (Requirements 2.7, 2.8, 8.5, 8.6, 8.7).
            from models import LanguageCode, ProficiencyLevel

            session = await session_manager.get_or_create(session_id)

            language_str = params.get("language")
            level_str = params.get("proficiency_level")

            try:
                if language_str:
                    session.target_language = LanguageCode(language_str)
                if level_str:
                    session.proficiency_level = ProficiencyLevel(level_str)
            except ValueError:
                await websocket.send_json({
                    "type": MessageType.ERROR,
                    "payload": {
                        "module": "control_handler",
                        "error_type": "invalid_language",
                        "message": (
                            f"Idioma o nivel no admitido: "
                            f"{language_str or ''} {level_str or ''}".strip()
                        ),
                    }
                })
                return

            await session_manager.save(session)

            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": f"Practicando en {session.target_language.value}"
                               if session.target_language else "Idioma sin definir",
                    "target_language": session.target_language.value
                                       if session.target_language else None,
                    "proficiency_level": session.proficiency_level.value
                                         if session.proficiency_level else None,
                }
            })

        elif action in ["mute", "unmute"]:
            # These are client-side actions, just acknowledge
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": "Audio silenciado" if action == "mute" else "Audio activado",
                    "action": action
                }
            })

        elif action == "set_visual_consent":
            # Response to the privacy notice shown before the first screenshot
            # (Requirements 13.7, 13.8)
            granted = bool(params.get("granted"))
            session = await session_manager.get_or_create(session_id)
            session.visual_consent = granted
            await session_manager.save(session)

            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": (
                        "Pantalla habilitada"
                        if granted
                        else "Pantalla deshabilitada. Hablar con Tino sigue funcionando."
                    ),
                    "visual_consent": granted,
                }
            })

        elif action == "set_screen_sharing":
            # The screen went away. Whatever was last seen on it is now a
            # photograph of somewhere the user no longer is, and the tutor was
            # still describing it as "your screen" minutes after they stopped
            # sharing. Forgetting is the only honest option.
            sharing = bool(params.get("sharing"))
            session = await session_manager.get_or_create(session_id)

            if not sharing:
                session.visual_analyses.clear()

            await session_manager.save(session)

            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": (
                        "Compartiendo pantalla"
                        if sharing
                        else "Dejaste de compartir. Tino ya no ve tu pantalla."
                    ),
                    "screen_sharing": sharing,
                }
            })

        elif action == "set_history_consent":
            # Optional 30-day session history (Requirements 13.9, 13.10, 13.11)
            granted = bool(params.get("granted"))
            session = await session_manager.get_or_create(session_id)
            session.history_consent = granted
            await session_manager.save(session)

            if not granted:
                # Withdrawing consent deletes stored transcripts right away
                await revoke_history_consent(session_id)

            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": (
                        "Guardaremos el historial por 30 días"
                        if granted
                        else "Historial eliminado"
                    ),
                    "history_consent": granted,
                }
            })


        else:
            await websocket.send_json({
                "type": MessageType.ERROR,
                "payload": {
                    "module": "control_handler",
                    "error_type": "unknown_action",
                    "message": f"Acción de control desconocida: {action}"
                }
            })
    
    except Exception as e:
        logger.error(f"Error handling control message: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "control_handler",
                "error_type": "processing_error",
                "message": str(e)
            }
        })


async def handle_audio_message(websocket: WebSocket, session_id: str, audio_data: bytes):
    """
    Handle audio chunk messages - complete audio-only interaction flow
    Flow: audio → transcription → agent response → TTS → audio playback
    
    Args:
        websocket: WebSocket connection
        session_id: Session identifier
        audio_data: Raw audio bytes
        
    Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 10.2, 10.3, 6.1, 6.2, 6.4, 6.5
    """
    from audio_processor import audio_processor
    from audio_cache import get_audio_phrase_cache
    from audio_output_processor import TTSError
    from tutor_agent import tutor_agent
    from session_manager import session_manager
    from models import MessageType, ConversationTurn
    from latency_monitor import LatencyWatchdog
    from error_handling import send_error, preserve_session
    from rate_limiter import RateLimitQueueFull
    import time

    logger.info(f"Processing audio chunk for session: {session_id} ({len(audio_data)} bytes)")

    # Track latency for performance monitoring (Requirement 6.2: <3s for audio-only)
    start_time = time.time()

    try:
        # The watchdog notifies the client at 3s and reports a timeout at 10s
        # while the work below is still running (Requirements 6.4, 6.5)
        async with LatencyWatchdog(
            websocket,
            module="audio_handler",
            progress_after=3.0,
            session_id=session_id,
        ) as watchdog:
            # Get session
            session = await session_manager.get_or_create(session_id)

            # Step 1: Process audio through AudioProcessor (transcription)
            transcript = await audio_processor.process(websocket, audio_data, session)

            if not transcript:
                logger.warning(f"Audio processing returned no transcript for session: {session_id}")
                return

            logger.info(f"Audio transcribed successfully: '{transcript[:100]}...'")

            if watchdog.timed_out:
                return

            # Step 2: Generate response using TutorAgentCore
            try:
                logger.info(f"Generating tutor response for session: {session_id}")
                response_text = await tutor_agent.generate_response(
                    user_input=transcript,
                    session=session,
                    visual_analysis=None  # No visual context for audio-only
                )
                logger.info(f"Tutor response generated: '{response_text[:100]}...'")

            except Exception as e:
                logger.error(f"Failed to generate tutor response: {e}")
                await preserve_session(session_id)
                await send_error(
                    websocket,
                    module="tutor_agent",
                    error=e,
                    session_id=session_id,
                    text_fallback="Disculpa, tuve un problema al generar la respuesta. Inténtalo de nuevo."
                )
                return

            if watchdog.timed_out:
                return

        # Step 3: Convert response to speech using AudioOutputProcessor.
        # The watchdog is released here on purpose: from this point on the user
        # receives audio, so a "still working" notice would be misleading.
        try:
            # Route through the phrase cache so repeated tutor lines are only
            # synthesized once (Requirements 15.3, 15.4). It falls back to a
            # live TTS call on a cache miss or when Redis is unavailable.
            audio_output = get_audio_phrase_cache()

            # Get target language from session for TTS
            language = session.target_language.value if session.target_language else None

            logger.info(f"Streaming TTS audio for session: {session_id}")

            # Send info message that audio is being generated
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": "Generando la respuesta en audio…",
                    "text": response_text
                }
            })

            # Stream audio chunks to client
            chunk_count = 0
            async for audio_chunk in audio_output.get_or_generate(
                text=response_text,
                language=language
            ):
                # Send audio chunk as binary data
                await websocket.send_bytes(audio_chunk)
                chunk_count += 1
            
            await websocket.send_json({"type": MessageType.AUDIO_COMPLETE, "payload": {}})
            logger.info(f"Audio response completed: {chunk_count} chunks sent for session: {session_id}")
        
        except TTSError as e:
            # TTS failed - send text fallback (Requirement 2.9)
            logger.error(f"TTS generation failed: {e}")
            await send_error(
                websocket,
                module="audio_output_processor",
                error=e,
                session_id=session_id,
                text_fallback=response_text,
                message="No se pudo generar la voz. Te mostramos la respuesta escrita."
            )

        # Step 4: Save conversation turn to session context
        try:
            from datetime import datetime
            conversation_turn = ConversationTurn(
                user_message=transcript,
                agent_response=response_text,
                timestamp=datetime.utcnow()
            )
            session.add_turn(conversation_turn)
            await session_manager.save(session)
            
            logger.info(f"Conversation turn saved to session: {session_id}")
        
        except Exception as e:
            logger.error(f"Failed to save conversation turn: {e}")
            # Don't fail the request, just log the error
        
        # Calculate total latency
        total_latency = time.time() - start_time
        logger.info(f"Audio-only interaction completed in {total_latency:.2f}s for session: {session_id}")
        
        # Log performance warning if latency target not met (Requirement 6.2: <3s target)
        if total_latency > 3.0:
            logger.warning(
                f"Audio-only latency exceeded target: {total_latency:.2f}s > 3.0s "
                f"for session: {session_id}"
            )
    
    except RateLimitQueueFull as e:
        # Too many requests already waiting: tell the user how long (Req 10.5)
        await send_error(
            websocket,
            module="rate_limiter",
            error=e,
            session_id=session_id,
            message=f"Too many requests right now. Try again in about {e.estimated_wait:.0f}s."
        )

    except Exception as e:
        logger.error(f"Error in audio message handler: {e}", exc_info=True)
        # Critical failure: keep the session around for 24h (Requirement 10.7)
        await preserve_session(session_id)
        await send_error(websocket, module="audio_handler", error=e, session_id=session_id)


async def handle_image_message(websocket: WebSocket, session_id: str, image_data: bytes):
    """
    Handle image capture messages - route to vision processor
    
    Args:
        websocket: WebSocket connection
        session_id: Session identifier
        image_data: Raw image bytes
        
    Requirements: 4.1, 4.2, 4.3, 4.4, 4.7, 4.9
    """
    from models import MessageType
    from vision_processor import (
        VisionProcessor, 
        InvalidImageFormatError, 
        ImageQualityError,
        CompressionError,
        AnalysisTimeoutError,
        AnalysisError
    )
    from session_manager import session_manager
    from privacy import media_store
    import asyncio

    logger.info(f"Processing image capture for session: {session_id} ({len(image_data)} bytes)")

    session = None

    try:
        # Get session to determine domain
        session = await session_manager.get_or_create(session_id)
        domain = session.teaching_domain.value

        # Visual features stay off until the user accepts the privacy notice
        # (Requirements 13.7, 13.8)
        if not session.visual_consent:
            await websocket.send_json({
                "type": MessageType.ERROR,
                "payload": {
                    "module": "privacy",
                    "error_type": "visual_consent_required",
                    "message": (
                        "Compartir pantalla está desactivado. Acepta el aviso de "
                        "privacidad para mostrarle tu pantalla al tutor."
                    )
                }
            })
            return

        # Keep the image in memory only, for at most 60s (Requirements 13.1, 13.4)
        media_store.store(session_id, "image", image_data)

        # Send processing notification
        await websocket.send_json({
            "type": MessageType.INFO,
            "payload": {
                "message": "Procesando la imagen…",
                "status": "analyzing"
            }
        })
        
        # Create vision processor
        vision_processor = VisionProcessor()
        
        # Process image: validate, compress, and analyze
        visual_ref_id, visual_analysis, analysis_text = await vision_processor.process_image_for_analysis(
            image_data,
            domain=domain
        )
        
        # Store analysis in session
        await session_manager.store_visual_analysis(session_id, visual_ref_id, analysis_text)
        
        # Send analysis result back to client
        await websocket.send_json({
            "type": MessageType.INFO,
            "payload": {
                "message": "Imagen analizada",
                "status": "completed",
                "visual_ref_id": visual_ref_id,
                "content_types": visual_analysis.content_types,
                "mathematical_expressions": visual_analysis.mathematical_expressions,
                "extracted_text": visual_analysis.extracted_text,
                "analysis": analysis_text
            }
        })
        
        logger.info(
            f"Image analysis completed for session {session_id}: "
            f"ref_id={visual_ref_id}, types={visual_analysis.content_types}"
        )
    
    except InvalidImageFormatError as e:
        # Requirement 4.8 - unsupported format error
        logger.warning(f"Invalid image format for session {session_id}: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "vision_processor",
                "error_type": "invalid_image_format",
                "message": str(e)
            }
        })
    
    except ImageQualityError as e:
        # Requirement 4.6 - image quality too low
        logger.warning(f"Image quality too low for session {session_id}: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "vision_processor",
                "error_type": "image_quality_error",
                "message": str(e)
            }
        })
    
    except CompressionError as e:
        # Compression failed
        logger.error(f"Image compression failed for session {session_id}: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "vision_processor",
                "error_type": "compression_error",
                "message": str(e)
            }
        })
    
    except AnalysisTimeoutError as e:
        # Requirement 4.7 - analysis timeout (>4s)
        logger.error(f"Analysis timeout for session {session_id}: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "vision_processor",
                "error_type": "analysis_timeout",
                "message": str(e)
            }
        })
    
    except AnalysisError as e:
        # General analysis error
        logger.error(f"Analysis failed for session {session_id}: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "vision_processor",
                "error_type": "analysis_error",
                "message": str(e)
            }
        })
    
    except Exception as e:
        logger.error(f"Unexpected error in image message handler: {e}", exc_info=True)
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "vision_processor",
                "error_type": "unexpected_error",
                "message": "Ocurrió un error inesperado. Inténtalo de nuevo."
            }
        })
    
    finally:
        # Update session last activity. `session` stays None when the lookup
        # itself failed, and there is nothing to save in that case.
        #
        # Re-read first: this copy was fetched before the analysis ran, and
        # `store_visual_analysis` has since written the result. Saving the old
        # object put the session back to how it looked before the screenshot,
        # so a spoken follow-up found no visual context and the tutor answered
        # that it cannot see the screen.
        if session is not None:
            try:
                await session_manager.save(
                    await session_manager.get_or_create(session_id)
                )
            except Exception as e:
                logger.error(f"Failed to save session after image processing: {e}")


async def handle_transcription_message(websocket: WebSocket, session_id: str, payload: str):
    """
    Handle transcription messages (if client does STT)
    
    Args:
        websocket: WebSocket connection
        session_id: Session identifier
        payload: Transcription text
    """
    from datetime import datetime

    from models import MessageType, ConversationTurn
    from audio_cache import get_audio_phrase_cache
    from audio_output_processor import TTSError
    from error_handling import send_error, preserve_session
    from session_manager import session_manager
    from tutor_agent import tutor_agent

    logger.info(f"Processing transcription for session: {session_id}")

    transcript = payload if isinstance(payload, str) else str(payload or "")
    if not transcript.strip():
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "transcription_handler",
                "error_type": "empty_transcription",
                "message": "No llegó ningún texto que responder."
            }
        })
        return

    # Get session to determine language and conversation context
    session = None
    try:
        session = await session_manager.get_or_create(session_id)
        language = session.target_language.value if session.target_language else None
    except Exception as e:
        logger.error(f"Failed to get session: {e}")
        language = "en"

    # Same path an audio turn takes, minus the transcription step
    try:
        response_text = await tutor_agent.generate_response(
            user_input=transcript,
            session=session or await session_manager.get_or_create(session_id),
            visual_analysis=None,
        )
    except Exception as e:
        logger.error(f"Failed to generate tutor response: {e}")
        await preserve_session(session_id)
        await send_error(websocket, module="tutor_agent", error=e, session_id=session_id)
        return

    try:
        audio_processor = get_audio_phrase_cache()

        # Send acknowledgment that processing started
        await websocket.send_json({
            "type": MessageType.INFO,
            "payload": {
                "message": "Generando la respuesta en audio…",
                "text": response_text
            }
        })

        # Stream TTS audio back to client
        async for audio_chunk in audio_processor.get_or_generate(
            text=response_text,
            language=language
        ):
            # Send audio chunk as binary data
            await websocket.send_bytes(audio_chunk)

        await websocket.send_json({"type": MessageType.AUDIO_COMPLETE, "payload": {}})
        logger.info(f"Audio response completed for session: {session_id}")

        if session is not None:
            session.add_turn(ConversationTurn(
                user_message=transcript,
                agent_response=response_text,
                timestamp=datetime.utcnow(),
            ))
            await session_manager.save(session)

    except TTSError as e:
        # TTS failed - send text fallback
        logger.error(f"TTS generation failed: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "audio_output_processor",
                "error_type": "tts_failure",
                "message": "No se pudo generar la voz. Te mostramos la respuesta escrita.",
                "text_fallback": response_text
            }
        })
    
    except Exception as e:
        logger.error(f"Error in transcription handling: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "transcription_handler",
                "error_type": "processing_error",
                "message": str(e)
            }
        })


async def handle_combined_audio_visual_message(
    websocket: WebSocket,
    session_id: str, 
    audio_data: Optional[bytes],
    image_data: Optional[bytes]
):
    """
    Handle combined audio+visual message with parallel processing
    Implements Requirement 6.3: <5s latency for audio-visual interaction
    
    This function processes audio transcription and image analysis in parallel,
    then generates a unified response using the TutorAgentCore with both contexts.
    
    Args:
        websocket: WebSocket connection
        session_id: Session identifier
        audio_data: Raw audio bytes (optional)
        image_data: Raw image bytes (optional)
        
    Requirements: 6.1, 6.3, 6.4, 6.5, 15.3 (parallel processing optimization)
    """
    import asyncio
    import time
    from models import MessageType, ConversationTurn
    from audio_processor import audio_processor
    from vision_processor import VisionProcessor, InvalidImageFormatError, ImageQualityError, AnalysisError
    from tutor_agent import tutor_agent
    from audio_cache import get_audio_phrase_cache
    from audio_output_processor import TTSError
    from session_manager import session_manager
    from latency_monitor import LatencyWatchdog
    from error_handling import send_error, preserve_session
    from privacy import media_store
    from rate_limiter import RateLimitQueueFull

    logger.info(
        f"Processing combined audio-visual for session {session_id}: "
        f"audio={len(audio_data) if audio_data else 0}B, image={len(image_data) if image_data else 0}B"
    )

    # Track latency for performance monitoring (Requirement 6.3: <5s for audio-visual)
    start_time = time.time()

    # Audio-visual gets a longer grace period than audio-only before we tell the
    # user we're still working; the timeout stays at 10s (Requirements 6.4, 6.5)
    watchdog = LatencyWatchdog(
        websocket,
        module="combined_handler",
        progress_after=5.0,
        progress_status="generating_response",
        session_id=session_id,
    )
    await watchdog.start()

    try:
        # Get session
        session = await session_manager.get_or_create(session_id)
        domain = session.teaching_domain.value

        # The image half of the turn needs the same consent as a plain
        # screenshot; without it we carry on with audio only (Req 13.7, 13.8)
        if image_data and not session.visual_consent:
            logger.info(f"Dropping image for session {session_id}: no visual consent")
            await websocket.send_json({
                "type": MessageType.ERROR,
                "payload": {
                    "module": "privacy",
                    "error_type": "visual_consent_required",
                    "message": (
                        "Compartir pantalla está desactivado; respondemos solo con "
                        "el audio. Acepta el aviso de privacidad para mostrarla."
                    )
                }
            })
            image_data = None

        if image_data:
            # In-memory only, for at most 60s (Requirements 13.1, 13.4)
            media_store.store(session_id, "image", image_data)

        # Parallel processing tasks (Requirement 15.3)
        transcript_task = None
        vision_task = None
        
        # Create tasks for parallel execution
        if audio_data:
            transcript_task = asyncio.create_task(
                audio_processor.process(websocket, audio_data, session)
            )
        
        if image_data:
            vision_processor = VisionProcessor()
            vision_task = asyncio.create_task(
                vision_processor.process_image_for_analysis(image_data, domain=domain)
            )
        
        # Wait for both tasks to complete in parallel
        transcript = None
        visual_ref_id = None
        visual_analysis = None
        analysis_text = None
        
        # Gather results (runs in parallel, waits for both)
        try:
            results = await asyncio.gather(
                transcript_task if transcript_task else asyncio.sleep(0),
                vision_task if vision_task else asyncio.sleep(0),
                return_exceptions=True
            )
            
            # Extract results
            if transcript_task:
                if isinstance(results[0], Exception):
                    raise results[0]
                transcript = results[0]
            
            if vision_task:
                if isinstance(results[1], Exception):
                    raise results[1]
                visual_ref_id, visual_analysis, analysis_text = results[1]
                
                # Store visual analysis in session
                await session_manager.store_visual_analysis(session_id, visual_ref_id, analysis_text)
                
                logger.info(f"Visual analysis completed: ref_id={visual_ref_id}")
        
        except (InvalidImageFormatError, ImageQualityError, AnalysisError) as e:
            # Vision processing failed, but continue with audio if available
            logger.warning(f"Vision processing failed: {e}")
            await websocket.send_json({
                "type": MessageType.ERROR,
                "payload": {
                    "module": "vision_processor",
                    "error_type": type(e).__name__,
                    "message": str(e)
                }
            })
            # Continue with audio-only processing
        
        # Check if we have any input
        if not transcript and not analysis_text:
            logger.error("No transcript or visual analysis available")
            await websocket.send_json({
                "type": MessageType.ERROR,
                "payload": {
                    "module": "combined_handler",
                    "error_type": "no_input",
                    "message": "No pudimos procesar el audio o la imagen"
                }
            })
            return
        
        # The watchdog already told the client about the delay; if we blew past
        # the 10s ceiling there is no point in spending tokens on a response
        if watchdog.timed_out:
            return

        # Generate unified response using TutorAgentCore with both contexts
        user_input = transcript or "Please analyze this image."

        # A capture arrived but could not be described — the vision service was
        # rate limited, or the frame was unreadable. Say so instead of passing
        # nothing: with no visual context at all the tutor answers that it is a
        # model and cannot see screens, while the user is watching it share.
        if image_data and not analysis_text:
            analysis_text = (
                "The learner is sharing their screen right now, but this "
                "capture could not be read. Acknowledge that you can see their "
                "screen, say the last capture did not come through, and ask "
                "them to describe it or to ask again."
            )

        try:
            response_text = await tutor_agent.generate_response(
                user_input=user_input,
                session=session,
                visual_analysis=analysis_text
            )
            logger.info(f"Unified response generated: '{response_text[:100]}...'")
        
        except Exception as e:
            logger.error(f"Failed to generate tutor response: {e}")
            await preserve_session(session_id)
            await send_error(websocket, module="tutor_agent", error=e, session_id=session_id)
            return

        # From here on the user starts receiving audio, so the "still working"
        # notice would only be noise
        await watchdog.stop()

        # Generate TTS audio response, reusing cached phrases (Req 15.3, 15.4)
        try:
            audio_output = get_audio_phrase_cache()
            language = session.target_language.value if session.target_language else None
            
            logger.info(f"Streaming TTS audio for session: {session_id}")
            
            # Send info with text response
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": "Generando la respuesta en audio…",
                    "text": response_text,
                    "visual_ref_id": visual_ref_id if visual_ref_id else None
                }
            })
            
            # Stream audio chunks
            chunk_count = 0
            async for audio_chunk in audio_output.get_or_generate(
                text=response_text,
                language=language
            ):
                await websocket.send_bytes(audio_chunk)
                chunk_count += 1
            
            await websocket.send_json({"type": MessageType.AUDIO_COMPLETE, "payload": {}})
            logger.info(f"Audio response completed: {chunk_count} chunks sent")
        
        except TTSError as e:
            # TTS failed - send text fallback
            logger.error(f"TTS generation failed: {e}")
            await send_error(
                websocket,
                module="audio_output_processor",
                error=e,
                session_id=session_id,
                text_fallback=response_text,
                message="No se pudo generar la voz. Te mostramos la respuesta escrita."
            )

        # Save conversation turn
        try:
            from datetime import datetime
            conversation_turn = ConversationTurn(
                user_message=user_input,
                agent_response=response_text,
                timestamp=datetime.utcnow(),
                visual_ref_id=visual_ref_id
            )
            session.add_turn(conversation_turn)
            await session_manager.save(session)
            
            logger.info(f"Conversation turn saved to session: {session_id}")
        
        except Exception as e:
            logger.error(f"Failed to save conversation turn: {e}")
        
        # Calculate total latency
        total_latency = time.time() - start_time
        logger.info(
            f"Audio-visual interaction completed in {total_latency:.2f}s for session: {session_id}"
        )
        
        # Log performance warning if latency target not met (Requirement 6.3: <5s target)
        if total_latency > 5.0:
            logger.warning(
                f"Audio-visual latency exceeded target: {total_latency:.2f}s > 5.0s "
                f"for session: {session_id}"
            )
    
    except RateLimitQueueFull as e:
        # Too many requests already waiting: tell the user how long (Req 10.5)
        await send_error(
            websocket,
            module="rate_limiter",
            error=e,
            session_id=session_id,
            message=f"Too many requests right now. Try again in about {e.estimated_wait:.0f}s."
        )

    except Exception as e:
        logger.error(f"Error in combined audio-visual handler: {e}", exc_info=True)
        # Critical failure: keep the session around for 24h (Requirement 10.7)
        await preserve_session(session_id)
        await send_error(websocket, module="combined_handler", error=e, session_id=session_id)

    finally:
        await watchdog.stop()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
