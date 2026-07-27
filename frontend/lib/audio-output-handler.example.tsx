/**
 * Example usage of AudioOutputHandler with WebSocketClient
 * Demonstrates streaming audio playback from backend TTS responses
 */

'use client';

import { useEffect, useRef, useState } from 'react';
import { WebSocketClient, MessageType, createWebSocketClient } from './websocket-client';
import { AudioOutputHandler, PlaybackState, createAudioOutputHandler } from './audio-output-handler';

export function AudioPlaybackExample() {
  const [playbackState, setPlaybackState] = useState<PlaybackState>(PlaybackState.IDLE);
  const [volume, setVolume] = useState(1.0);
  const [isMuted, setIsMuted] = useState(false);
  const [bufferedDuration, setBufferedDuration] = useState(0);
  const [error, setError] = useState<string | null>(null);
  
  const wsClient = useRef<WebSocketClient | null>(null);
  const audioHandler = useRef<AudioOutputHandler | null>(null);

  useEffect(() => {
    // Initialize audio output handler
    audioHandler.current = createAudioOutputHandler(
      {
        initialBufferSeconds: 2.0,
        volume: 1.0,
        debug: true,
      },
      {
        onStateChange: (state) => {
          console.log('Playback state changed:', state);
          setPlaybackState(state);
        },
        onError: (err) => {
          console.error('Audio output error:', err);
          setError(`${err.type}: ${err.message}`);
        },
        onBuffering: (buffered, required) => {
          console.log(`Buffering: ${buffered.toFixed(1)}s / ${required}s`);
          setBufferedDuration(buffered);
        },
      }
    );

    // Initialize WebSocket client
    wsClient.current = createWebSocketClient(
      {
        baseUrl: process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000',
        sessionId: `demo-session-${Date.now()}`,
        debug: true,
      },
      {
        onAudioChunk: (audioData) => {
          // Received audio chunk from backend, enqueue for playback
          if (audioHandler.current) {
            audioHandler.current.enqueueAudio(audioData);
          }
        },
        onError: (err) => {
          console.error('WebSocket error:', err);
          setError(`WebSocket: ${err.message}`);
        },
      }
    );

    // Connect to backend
    wsClient.current.connect();

    // Cleanup on unmount
    return () => {
      if (audioHandler.current) {
        audioHandler.current.dispose();
      }
      if (wsClient.current) {
        wsClient.current.disconnect();
      }
    };
  }, []);

  const handlePlay = () => {
    audioHandler.current?.play();
  };

  const handlePause = () => {
    audioHandler.current?.pause();
  };

  const handleStop = () => {
    audioHandler.current?.stop();
  };

  const handleVolumeChange = (newVolume: number) => {
    setVolume(newVolume);
    audioHandler.current?.setVolume(newVolume);
  };

  const handleToggleMute = () => {
    if (isMuted) {
      audioHandler.current?.unmute();
    } else {
      audioHandler.current?.mute();
    }
    setIsMuted(!isMuted);
  };

  const handleClearQueue = () => {
    audioHandler.current?.clearQueue();
  };

  // Simulate receiving audio response (for demo purposes)
  const handleTestAudio = async () => {
    // In a real app, this would come from the backend via WebSocket
    // Here we simulate by creating a test audio blob
    const response = await fetch('/path/to/test-audio.mp3');
    const audioBlob = await response.blob();
    audioHandler.current?.enqueueAudio(audioBlob);
  };

  return (
    <div className="p-6 max-w-2xl mx-auto">
      <h2 className="text-2xl font-bold mb-4">Audio Output Handler Demo</h2>

      {/* Playback State */}
      <div className="mb-4 p-4 bg-gray-100 rounded">
        <h3 className="font-semibold mb-2">Playback State</h3>
        <div className="flex items-center gap-4">
          <span className="text-lg">
            State: <strong className="text-blue-600">{playbackState}</strong>
          </span>
          {playbackState === PlaybackState.BUFFERING && (
            <span className="text-sm text-gray-600">
              Buffered: {bufferedDuration.toFixed(1)}s
            </span>
          )}
        </div>
      </div>

      {/* Error Display */}
      {error && (
        <div className="mb-4 p-4 bg-red-100 border border-red-400 rounded text-red-700">
          <strong>Error:</strong> {error}
          <button
            onClick={() => setError(null)}
            className="ml-4 text-sm underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Playback Controls */}
      <div className="mb-4">
        <h3 className="font-semibold mb-2">Playback Controls</h3>
        <div className="flex gap-2 flex-wrap">
          <button
            onClick={handlePlay}
            disabled={playbackState === PlaybackState.PLAYING}
            className="px-4 py-2 bg-green-500 text-white rounded hover:bg-green-600 disabled:bg-gray-400"
          >
            Play
          </button>
          <button
            onClick={handlePause}
            disabled={playbackState !== PlaybackState.PLAYING}
            className="px-4 py-2 bg-yellow-500 text-white rounded hover:bg-yellow-600 disabled:bg-gray-400"
          >
            Pause
          </button>
          <button
            onClick={handleStop}
            className="px-4 py-2 bg-red-500 text-white rounded hover:bg-red-600"
          >
            Stop
          </button>
          <button
            onClick={handleClearQueue}
            className="px-4 py-2 bg-orange-500 text-white rounded hover:bg-orange-600"
          >
            Clear Queue
          </button>
        </div>
      </div>

      {/* Volume Control */}
      <div className="mb-4">
        <h3 className="font-semibold mb-2">Volume Control</h3>
        <div className="flex items-center gap-4">
          <input
            type="range"
            min="0"
            max="1"
            step="0.1"
            value={volume}
            onChange={(e) => handleVolumeChange(parseFloat(e.target.value))}
            className="flex-1"
            disabled={isMuted}
          />
          <span className="text-sm w-12">{Math.round(volume * 100)}%</span>
          <button
            onClick={handleToggleMute}
            className={`px-4 py-2 rounded ${
              isMuted
                ? 'bg-red-500 hover:bg-red-600'
                : 'bg-blue-500 hover:bg-blue-600'
            } text-white`}
          >
            {isMuted ? 'Unmute' : 'Mute'}
          </button>
        </div>
      </div>

      {/* Test Audio */}
      <div className="mb-4">
        <h3 className="font-semibold mb-2">Test Audio</h3>
        <button
          onClick={handleTestAudio}
          className="px-4 py-2 bg-purple-500 text-white rounded hover:bg-purple-600"
        >
          Load Test Audio
        </button>
        <p className="text-sm text-gray-600 mt-2">
          In production, audio chunks arrive automatically via WebSocket from the backend TTS service.
        </p>
      </div>

      {/* Status Information */}
      <div className="p-4 bg-gray-50 rounded">
        <h3 className="font-semibold mb-2">Status</h3>
        <ul className="text-sm space-y-1">
          <li>
            <strong>Buffered Duration:</strong> {bufferedDuration.toFixed(2)}s
          </li>
          <li>
            <strong>Volume:</strong> {Math.round(volume * 100)}%
          </li>
          <li>
            <strong>Muted:</strong> {isMuted ? 'Yes' : 'No'}
          </li>
          <li>
            <strong>WebSocket:</strong>{' '}
            {wsClient.current?.isConnected() ? 'Connected' : 'Disconnected'}
          </li>
        </ul>
      </div>

      {/* Feature List */}
      <div className="mt-6 p-4 bg-blue-50 rounded">
        <h3 className="font-semibold mb-2">Features</h3>
        <ul className="text-sm space-y-1 list-disc list-inside">
          <li>✅ Streaming audio playback with 2s initial buffer</li>
          <li>✅ Support for MP3, WebM/Opus, Ogg/Opus formats</li>
          <li>✅ Playback controls (play, pause, stop)</li>
          <li>✅ Volume control (0-100%)</li>
          <li>✅ Mute/unmute functionality</li>
          <li>✅ Queue management and interruption</li>
          <li>✅ Automatic format detection</li>
          <li>✅ Error handling with user notification</li>
          <li>✅ Real-time playback state tracking</li>
        </ul>
      </div>
    </div>
  );
}

/**
 * Integration with WebSocket for real-time streaming:
 * 
 * Backend sends audio chunks via WebSocket:
 * - Type: 'audio_response'
 * - Payload: ArrayBuffer with audio data (MP3, WebM, etc.)
 * 
 * Frontend receives and queues:
 * 1. WebSocketClient.onAudioChunk receives ArrayBuffer
 * 2. AudioOutputHandler.enqueueAudio adds to buffer
 * 3. After 2s buffer, playback starts automatically
 * 4. Subsequent chunks play seamlessly
 * 
 * User controls:
 * - Mute button: stops audio without clearing queue
 * - Stop button: stops and clears queue
 * - Interrupt: user speaks -> clearQueue() -> new response starts fresh
 */
