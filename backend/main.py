"""
Multimodal AI Tutor - FastAPI Backend
Main entry point for the WebSocket server and API endpoints
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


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
        redis_ok = True
    except Exception:
        redis_ok = False

    return {
        "status": "healthy" if redis_ok else "degraded",
        "service": "multimodal-ai-tutor",
        "version": "1.0.0",
        "redis": "connected" if redis_ok else "unavailable",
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
                                "message": f"Unknown message type: {message_type}"
                            }
                        })
                
                except json.JSONDecodeError as e:
                    logger.error(f"Failed to parse JSON message: {e}")
                    await websocket.send_json({
                        "type": MessageType.ERROR,
                        "payload": {
                            "module": "websocket_router",
                            "error_type": "json_parse_error",
                            "message": "Invalid JSON format"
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
                    # Route binary data based on size heuristic
                    # Images are typically larger (>10KB), audio chunks smaller
                    if len(binary_data) > 10240:  # > 10KB, likely an image
                        await handle_image_message(websocket, session_id, binary_data)
                    else:
                        # Likely an audio chunk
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
                    "message": "Session started",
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
                    "message": "Session reset",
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
                            "message": f"Domain changed to {domain_str}",
                            "teaching_domain": domain_str
                        }
                    })
                except ValueError:
                    await websocket.send_json({
                        "type": MessageType.ERROR,
                        "payload": {
                            "module": "control_handler",
                            "error_type": "invalid_domain",
                            "message": f"Invalid teaching domain: {domain_str}"
                        }
                    })
            else:
                await websocket.send_json({
                    "type": MessageType.ERROR,
                    "payload": {
                        "module": "control_handler",
                        "error_type": "missing_parameter",
                        "message": "Missing domain parameter"
                    }
                })
        
        elif action in ["mute", "unmute"]:
            # These are client-side actions, just acknowledge
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": f"Audio {action}d",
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
                        "Screen capture enabled"
                        if granted
                        else "Screen capture disabled. Audio tutoring still works."
                    ),
                    "visual_consent": granted,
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
                        "Session history will be kept for 30 days"
                        if granted
                        else "Session history deleted"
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
                    "message": f"Unknown control action: {action}"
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
    from audio_output_processor import get_audio_output_processor, TTSError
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
                    text_fallback="I apologize, but I encountered an error generating a response. Please try again."
                )
                return

            if watchdog.timed_out:
                return

        # Step 3: Convert response to speech using AudioOutputProcessor.
        # The watchdog is released here on purpose: from this point on the user
        # receives audio, so a "still working" notice would be misleading.
        try:
            audio_output = get_audio_output_processor()

            # Get target language from session for TTS
            language = session.target_language.value if session.target_language else "en"
            
            logger.info(f"Streaming TTS audio for session: {session_id}")
            
            # Send info message that audio is being generated
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": "Generating audio response...",
                    "text": response_text
                }
            })
            
            # Stream audio chunks to client
            chunk_count = 0
            async for audio_chunk in audio_output.generate_speech_with_retry(
                text=response_text,
                language=language
            ):
                # Send audio chunk as binary data
                await websocket.send_bytes(audio_chunk)
                chunk_count += 1
            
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
                message="Speech synthesis failed. Displaying text response."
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
                        "Screen capture is off. Accept the privacy notice to share "
                        "your screen with the tutor."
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
                "message": "Processing image...",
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
                "message": "Image analyzed successfully",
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
                "message": f"An unexpected error occurred: {str(e)}"
            }
        })
    
    finally:
        # Update session last activity
        try:
            await session_manager.save(session)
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
    from models import MessageType
    from audio_output_processor import get_audio_output_processor, TTSError
    from session_manager import session_manager
    
    logger.info(f"Processing transcription for session: {session_id}")
    
    # Get session to determine language
    try:
        session = await session_manager.get_or_create(session_id)
        language = session.target_language.value if session.target_language else "en"
    except Exception as e:
        logger.error(f"Failed to get session: {e}")
        language = "en"
    
    # TODO: Route to TutorAgentCore once implemented (Task 7.1)
    # For now, generate a simple echo response for testing
    response_text = f"You said: {payload}"
    
    try:
        # Get audio output processor
        audio_processor = get_audio_output_processor()
        
        # Send acknowledgment that processing started
        await websocket.send_json({
            "type": MessageType.INFO,
            "payload": {
                "message": "Generating audio response...",
                "text": response_text
            }
        })
        
        # Stream TTS audio back to client
        async for audio_chunk in audio_processor.generate_speech_with_retry(
            text=response_text,
            language=language
        ):
            # Send audio chunk as binary data
            await websocket.send_bytes(audio_chunk)
        
        logger.info(f"Audio response completed for session: {session_id}")
    
    except TTSError as e:
        # TTS failed - send text fallback
        logger.error(f"TTS generation failed: {e}")
        await websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": "audio_output_processor",
                "error_type": "tts_failure",
                "message": "Speech synthesis failed. Displaying text response.",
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
    from audio_output_processor import get_audio_output_processor, TTSError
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
                        "Screen capture is off, answering from audio only. Accept "
                        "the privacy notice to share your screen."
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
                    "message": "Failed to process audio or image"
                }
            })
            return
        
        # The watchdog already told the client about the delay; if we blew past
        # the 10s ceiling there is no point in spending tokens on a response
        if watchdog.timed_out:
            return

        # Generate unified response using TutorAgentCore with both contexts
        user_input = transcript or "Please analyze this image."
        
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

        # Generate TTS audio response
        try:
            audio_output = get_audio_output_processor()
            language = session.target_language.value if session.target_language else "en"
            
            logger.info(f"Streaming TTS audio for session: {session_id}")
            
            # Send info with text response
            await websocket.send_json({
                "type": MessageType.INFO,
                "payload": {
                    "message": "Generating audio response...",
                    "text": response_text,
                    "visual_ref_id": visual_ref_id if visual_ref_id else None
                }
            })
            
            # Stream audio chunks
            chunk_count = 0
            async for audio_chunk in audio_output.generate_speech_with_retry(
                text=response_text,
                language=language
            ):
                await websocket.send_bytes(audio_chunk)
                chunk_count += 1
            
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
                message="Speech synthesis failed. Displaying text response."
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
