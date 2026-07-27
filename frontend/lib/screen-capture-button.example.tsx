/**
 * Example Screen Capture Button Component
 * Demonstrates integration of useScreenCapture hook with UI
 * 
 * Requirements: 11.2, 11.3, 11.8, 11.9
 */

'use client';

import { useScreenCapture } from './use-screen-capture';
import { WebSocketClient } from './websocket-client';

interface ScreenCaptureButtonProps {
  wsClient?: WebSocketClient;
  className?: string;
  disabled?: boolean;
}

/**
 * Example component showing "Show This" button with screen capture
 * 
 * Features:
 * - Visual feedback during capture
 * - Throttling indication
 * - Error display
 * - Success message
 * - Disabled state when throttled or capturing
 * 
 * Requirements: 11.2, 11.3, 11.8, 11.9
 */
export function ScreenCaptureButton({ 
  wsClient, 
  className = '',
  disabled = false 
}: ScreenCaptureButtonProps) {
  const { state, captureScreen, clearError } = useScreenCapture({
    wsClient,
    showFlashEffect: true,
    autoSendToBackend: true,
    throttleMs: 2000, // Max 1 capture per 2 seconds
  });

  const handleCapture = async () => {
    await captureScreen();
  };

  const isDisabled = disabled || !state.canCapture || state.isCapturing;

  return (
    <div className="flex flex-col items-center gap-2">
      {/* Main Capture Button */}
      <button
        onClick={handleCapture}
        disabled={isDisabled}
        className={`
          flex items-center gap-2 px-6 py-3 rounded-lg font-medium
          transition-all duration-200
          ${isDisabled 
            ? 'bg-gray-300 text-gray-500 cursor-not-allowed' 
            : 'bg-blue-600 text-white hover:bg-blue-700 active:bg-blue-800'
          }
          ${state.isCapturing ? 'animate-pulse' : ''}
          ${className}
        `}
        aria-label="Capture screen and send to AI tutor"
      >
        {state.isCapturing ? (
          <>
            <svg className="animate-spin h-5 w-5" viewBox="0 0 24 24">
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
              className="h-5 w-5" 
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
        <div className="text-sm text-amber-600 flex items-center gap-1">
          <svg className="h-4 w-4" fill="currentColor" viewBox="0 0 20 20">
            <path 
              fillRule="evenodd" 
              d="M10 18a8 8 0 100-16 8 8 0 000 16zm1-12a1 1 0 10-2 0v4a1 1 0 00.293.707l2.828 2.829a1 1 0 101.415-1.415L11 9.586V6z" 
              clipRule="evenodd" 
            />
          </svg>
          <span>Wait {Math.ceil(state.throttleRemaining / 1000)}s</span>
        </div>
      )}

      {/* Success Message */}
      {state.lastCapture && !state.error && (
        <div className="text-sm text-green-600 flex items-center gap-1">
          <svg className="h-4 w-4" fill="currentColor" viewBox="0 0 20 20">
            <path 
              fillRule="evenodd" 
              d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" 
              clipRule="evenodd" 
            />
          </svg>
          <span>
            Screen captured ({(state.lastCapture.sizeBytes / 1024).toFixed(0)}KB)
          </span>
        </div>
      )}

      {/* Error Message */}
      {state.error && (
        <div className="text-sm text-red-600 flex items-center gap-1">
          <svg className="h-4 w-4" fill="currentColor" viewBox="0 0 20 20">
            <path 
              fillRule="evenodd" 
              d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.707 7.293a1 1 0 00-1.414 1.414L8.586 10l-1.293 1.293a1 1 0 101.414 1.414L10 11.414l1.293 1.293a1 1 0 001.414-1.414L11.414 10l1.293-1.293a1 1 0 00-1.414-1.414L10 8.586 8.707 7.293z" 
              clipRule="evenodd" 
            />
          </svg>
          <span>{state.error}</span>
          <button
            onClick={clearError}
            className="ml-2 underline hover:no-underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Info Text */}
      <p className="text-xs text-gray-500 text-center max-w-xs">
        Captures your screen and sends it to the AI tutor for visual analysis.
        Maximum 1 capture every 2 seconds.
      </p>
    </div>
  );
}

/**
 * Minimal example for quick integration
 */
export function SimpleScreenCaptureButton({ wsClient }: { wsClient?: WebSocketClient }) {
  const { state, captureScreen } = useScreenCapture({
    wsClient,
    throttleMs: 2000,
  });

  return (
    <button
      onClick={captureScreen}
      disabled={!state.canCapture || state.isCapturing}
      className="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 disabled:bg-gray-400"
    >
      {state.isCapturing ? 'Capturing...' : 'Show This'}
    </button>
  );
}

/**
 * Example with region capture (advanced)
 */
export function RegionCaptureButton({ wsClient }: { wsClient?: WebSocketClient }) {
  const { state, captureRegion } = useScreenCapture({
    wsClient,
    throttleMs: 2000,
  });

  const handleRegionCapture = async () => {
    // Example: capture center 800x600 region
    const width = 800;
    const height = 600;
    const x = (window.innerWidth - width) / 2;
    const y = (window.innerHeight - height) / 2;
    
    await captureRegion(x, y, width, height);
  };

  return (
    <button
      onClick={handleRegionCapture}
      disabled={!state.canCapture || state.isCapturing}
      className="px-4 py-2 bg-purple-600 text-white rounded hover:bg-purple-700 disabled:bg-gray-400"
    >
      {state.isCapturing ? 'Capturing Region...' : 'Capture Region'}
    </button>
  );
}
