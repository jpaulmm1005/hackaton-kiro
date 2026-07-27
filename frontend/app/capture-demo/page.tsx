'use client';

import { useState, useEffect } from 'react';
import { useScreenCapture } from '@/lib/use-screen-capture';
import { WebSocketClient, createWebSocketClient, ConnectionState } from '@/lib/websocket-client';

/**
 * Main Tutor Interface Page
 * Requirements: 11.2, 11.3, 11.8, 11.9
 */
export default function Home() {
  const [wsClient, setWsClient] = useState<WebSocketClient | null>(null);
  const [connectionState, setConnectionState] = useState<ConnectionState>(ConnectionState.DISCONNECTED);
  const [sessionId] = useState(() => `session-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`);

  // Initialize WebSocket connection
  useEffect(() => {
    const wsUrl = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000';
    
    const client = createWebSocketClient(
      {
        baseUrl: wsUrl,
        sessionId,
        accessToken: process.env.NEXT_PUBLIC_ACCESS_TOKEN,
        debug: true,
      },
      {
        onConnectionStateChange: (state) => {
          setConnectionState(state);
        },
        onMessage: (message) => {
          console.log('Received message:', message);
        },
        onError: (error) => {
          console.error('WebSocket error:', error);
        },
        onInfo: (info) => {
          console.log('WebSocket info:', info);
        },
      }
    );

    setWsClient(client);
    client.connect();

    return () => {
      client.disconnect();
    };
  }, [sessionId]);

  // Screen capture hook
  const { state, captureScreen, clearError } = useScreenCapture({
    wsClient: wsClient || undefined,
    showFlashEffect: true,
    autoSendToBackend: true,
    throttleMs: 500, // 500ms as per requirement 11.3
  });

  const handleCapture = async () => {
    await captureScreen();
  };

  const isDisabled = !state.canCapture || state.isCapturing || connectionState !== ConnectionState.CONNECTED;

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-gradient-to-br from-slate-50 to-slate-100 dark:from-zinc-900 dark:to-black p-8">
      <main className="flex flex-col items-center justify-center gap-8 max-w-2xl w-full">
        {/* Header */}
        <div className="text-center space-y-4">
          <h1 className="text-4xl font-bold tracking-tight text-slate-900 dark:text-white">
            Multimodal AI Tutor
          </h1>
          <p className="text-lg text-slate-600 dark:text-slate-400">
            Capture your screen and get AI-powered tutoring assistance
          </p>
        </div>

        {/* Connection Status */}
        <div className="flex items-center gap-2 px-4 py-2 rounded-full bg-white dark:bg-zinc-800 shadow-sm">
          <div className={`w-2 h-2 rounded-full ${
            connectionState === ConnectionState.CONNECTED 
              ? 'bg-green-500' 
              : connectionState === ConnectionState.CONNECTING || connectionState === ConnectionState.RECONNECTING
              ? 'bg-yellow-500 animate-pulse'
              : 'bg-red-500'
          }`} />
          <span className="text-sm font-medium text-slate-700 dark:text-slate-300">
            {connectionState === ConnectionState.CONNECTED 
              ? 'Connected' 
              : connectionState === ConnectionState.CONNECTING
              ? 'Connecting...'
              : connectionState === ConnectionState.RECONNECTING
              ? 'Reconnecting...'
              : 'Disconnected'}
          </span>
        </div>

        {/* Screen Capture Section */}
        <div className="flex flex-col items-center gap-6 p-8 bg-white dark:bg-zinc-800 rounded-2xl shadow-lg w-full">
          {/* "Show This" Button */}
          <button
            onClick={handleCapture}
            disabled={isDisabled}
            className={`
              flex items-center justify-center gap-3 px-8 py-4 rounded-xl font-semibold text-lg
              transition-all duration-200 transform
              ${isDisabled 
                ? 'bg-slate-300 text-slate-500 cursor-not-allowed' 
                : 'bg-blue-600 text-white hover:bg-blue-700 active:scale-95 shadow-md hover:shadow-lg'
              }
              ${state.isCapturing ? 'animate-pulse' : ''}
              min-w-[200px]
            `}
            aria-label="Capture screen and send to AI tutor"
          >
            {state.isCapturing ? (
              <>
                <svg className="animate-spin h-6 w-6" viewBox="0 0 24 24">
                  <circle 
                    className="opacity-25" 
                    cx="12" 
                    cy="12" 
                    r="10" 
                    stroke="currentColor" 
                    strokeWidth="4"
                    fill="none"
                  />
                  <path 
                    className="opacity-75" 
                    fill="currentColor" 
                    d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                  />
                </svg>
                <span>Capturing...</span>
              </>
            ) : (
              <>
                <svg 
                  className="h-6 w-6" 
                  fill="none" 
                  stroke="currentColor" 
                  viewBox="0 0 24 24"
                >
                  <path 
                    strokeLinecap="round" 
                    strokeLinejoin="round" 
                    strokeWidth={2} 
                    d="M15 10l4.553-2.276A1 1 0 0121 8.618v6.764a1 1 0 01-1.447.894L15 14M5 18h8a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v8a2 2 0 002 2z" 
                  />
                </svg>
                <span>Show This</span>
              </>
            )}
          </button>

          {/* Throttle Timer */}
          {!state.canCapture && state.throttleRemaining > 0 && (
            <div className="flex items-center gap-2 px-4 py-2 bg-amber-50 dark:bg-amber-900/20 rounded-lg">
              <svg className="h-5 w-5 text-amber-600 dark:text-amber-400" fill="currentColor" viewBox="0 0 20 20">
                <path 
                  fillRule="evenodd" 
                  d="M10 18a8 8 0 100-16 8 8 0 000 16zm1-12a1 1 0 10-2 0v4a1 1 0 00.293.707l2.828 2.829a1 1 0 101.415-1.415L11 9.586V6z" 
                  clipRule="evenodd" 
                />
              </svg>
              <span className="text-sm font-medium text-amber-700 dark:text-amber-300">
                Wait {Math.ceil(state.throttleRemaining / 1000)}s before next capture
              </span>
            </div>
          )}

          {/* Success Message */}
          {state.lastCapture && !state.error && (
            <div className="flex items-center gap-2 px-4 py-2 bg-green-50 dark:bg-green-900/20 rounded-lg">
              <svg className="h-5 w-5 text-green-600 dark:text-green-400" fill="currentColor" viewBox="0 0 20 20">
                <path 
                  fillRule="evenodd" 
                  d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" 
                  clipRule="evenodd" 
                />
              </svg>
              <span className="text-sm font-medium text-green-700 dark:text-green-300">
                Screen captured successfully ({(state.lastCapture.sizeBytes / 1024).toFixed(0)}KB) and sent to AI tutor
              </span>
            </div>
          )}

          {/* Error Message */}
          {state.error && (
            <div className="flex items-center gap-2 px-4 py-2 bg-red-50 dark:bg-red-900/20 rounded-lg w-full">
              <svg className="h-5 w-5 text-red-600 dark:text-red-400 flex-shrink-0" fill="currentColor" viewBox="0 0 20 20">
                <path 
                  fillRule="evenodd" 
                  d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.707 7.293a1 1 0 00-1.414 1.414L8.586 10l-1.293 1.293a1 1 0 101.414 1.414L10 11.414l1.293 1.293a1 1 0 001.414-1.414L11.414 10l1.293-1.293a1 1 0 00-1.414-1.414L10 8.586 8.707 7.293z" 
                  clipRule="evenodd" 
                />
              </svg>
              <span className="text-sm font-medium text-red-700 dark:text-red-300 flex-1">
                {state.error}
              </span>
              <button
                onClick={clearError}
                className="text-sm font-medium text-red-700 dark:text-red-300 underline hover:no-underline"
              >
                Dismiss
              </button>
            </div>
          )}

          {/* Info Text */}
          <div className="text-center space-y-2">
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Click <strong>"Show This"</strong> to capture your screen
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-500">
              The image will be compressed and sent to the AI tutor for analysis
            </p>
          </div>
        </div>

        {/* Session Info */}
        <div className="text-center">
          <p className="text-xs text-slate-400 dark:text-slate-600 font-mono">
            Session ID: {sessionId.substring(0, 20)}...
          </p>
        </div>
      </main>
    </div>
  );
}
