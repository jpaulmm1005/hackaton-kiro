/**
 * useScreenCapture React Hook
 * Provides screen capture functionality with visual feedback and WebSocket integration
 * 
 * Requirements: 3.1, 3.2, 3.3, 11.8, 11.9
 */

import { useState, useCallback, useRef, useEffect } from 'react';
import { 
  ScreenCaptureModule, 
  createScreenCapture, 
  createCaptureFlashEffect,
  ScreenCaptureResult,
  ScreenCaptureOptions
} from './screen-capture';
import { WebSocketClient, MessageType } from './websocket-client';

export interface UseScreenCaptureOptions extends ScreenCaptureOptions {
  wsClient?: WebSocketClient;
  showFlashEffect?: boolean; // Show visual flash on capture (default: true)
  autoSendToBackend?: boolean; // Automatically send to backend via WebSocket (default: true)
}

export interface ScreenCaptureState {
  isCapturing: boolean;
  lastCapture: ScreenCaptureResult | null;
  error: string | null;
  throttleRemaining: number;
  canCapture: boolean;
}

export interface UseScreenCaptureReturn {
  state: ScreenCaptureState;
  captureScreen: () => Promise<void>;
  captureRegion: (x: number, y: number, width: number, height: number) => Promise<void>;
  clearError: () => void;
}

/**
 * React hook for screen capture functionality
 * 
 * Example usage:
 * ```tsx
 * const { state, captureScreen } = useScreenCapture({
 *   wsClient: myWebSocketClient,
 *   showFlashEffect: true,
 *   throttleMs: 2000
 * });
 * 
 * <button 
 *   onClick={captureScreen}
 *   disabled={!state.canCapture || state.isCapturing}
 * >
 *   {state.isCapturing ? 'Capturing...' : 'Show This'}
 * </button>
 * ```
 */
export function useScreenCapture(options: UseScreenCaptureOptions = {}): UseScreenCaptureReturn {
  const [state, setState] = useState<ScreenCaptureState>({
    isCapturing: false,
    lastCapture: null,
    error: null,
    throttleRemaining: 0,
    canCapture: true,
  });

  const captureModuleRef = useRef<ScreenCaptureModule | null>(null);
  const throttleIntervalRef = useRef<NodeJS.Timeout | null>(null);

  // Initialize capture module
  useEffect(() => {
    const {
      wsClient,
      showFlashEffect = true,
      autoSendToBackend = true,
      ...captureOptions
    } = options;

    captureModuleRef.current = createScreenCapture(captureOptions, {
      onCaptureStart: () => {
        setState(prev => ({ ...prev, isCapturing: true, error: null }));
      },
      onCaptureSuccess: async (result) => {
        setState(prev => ({ ...prev, lastCapture: result }));

        // Show flash effect
        if (showFlashEffect) {
          createCaptureFlashEffect();
        }

        // Send to backend via WebSocket
        if (autoSendToBackend && wsClient) {
          try {
            await sendImageToBackend(wsClient, result.blob);
          } catch (error) {
            setState(prev => ({
              ...prev,
              error: `Failed to send image: ${(error as Error).message}`,
            }));
          }
        }

        setState(prev => ({ ...prev, isCapturing: false }));
      },
      onCaptureError: (error) => {
        setState(prev => ({
          ...prev,
          isCapturing: false,
          error: error.message,
        }));
      },
      onThrottled: (remainingMs) => {
        setState(prev => ({
          ...prev,
          throttleRemaining: remainingMs,
          error: `Please wait ${Math.ceil(remainingMs / 1000)}s before capturing again`,
        }));
      },
    });

    // Start throttle check interval
    throttleIntervalRef.current = setInterval(() => {
      if (captureModuleRef.current) {
        const canCapture = captureModuleRef.current.canCapture();
        const remaining = captureModuleRef.current.getRemainingThrottleTime();
        
        setState(prev => ({
          ...prev,
          canCapture,
          throttleRemaining: remaining,
        }));
      }
    }, 100); // Check every 100ms

    return () => {
      if (throttleIntervalRef.current) {
        clearInterval(throttleIntervalRef.current);
      }
    };
  }, [options]);

  /**
   * Capture full screen
   * Requirements: 3.1, 3.2, 11.8
   */
  const captureScreen = useCallback(async () => {
    if (!captureModuleRef.current) {
      setState(prev => ({ ...prev, error: 'Screen capture module not initialized' }));
      return;
    }

    try {
      await captureModuleRef.current.captureFullScreen();
    } catch (error) {
      // Error already handled in onCaptureError callback
      console.error('Screen capture failed:', error);
    }
  }, []);

  /**
   * Capture specific region
   * Requirements: 3.3
   */
  const captureRegion = useCallback(async (
    x: number,
    y: number,
    width: number,
    height: number
  ) => {
    if (!captureModuleRef.current) {
      setState(prev => ({ ...prev, error: 'Screen capture module not initialized' }));
      return;
    }

    try {
      await captureModuleRef.current.captureRegion(x, y, width, height);
    } catch (error) {
      console.error('Region capture failed:', error);
    }
  }, []);

  /**
   * Clear error message
   */
  const clearError = useCallback(() => {
    setState(prev => ({ ...prev, error: null }));
  }, []);

  return {
    state,
    captureScreen,
    captureRegion,
    clearError,
  };
}

/**
 * Send captured image to backend via WebSocket
 * Requirements: 3.6
 */
async function sendImageToBackend(wsClient: WebSocketClient, imageBlob: Blob): Promise<void> {
  if (!wsClient.isConnected()) {
    throw new Error('WebSocket not connected');
  }

  // Convert blob to base64 for JSON transmission
  const base64Image = await blobToBase64(imageBlob);

  // Send as JSON message with image_capture type
  wsClient.sendMessage({
    type: MessageType.IMAGE_CAPTURE,
    payload: {
      image: base64Image,
      format: imageBlob.type,
      size: imageBlob.size,
      timestamp: Date.now(),
    },
  });
}

/**
 * Convert blob to base64 string
 */
function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    
    reader.onloadend = () => {
      if (typeof reader.result === 'string') {
        // Remove data URL prefix (e.g., "data:image/jpeg;base64,")
        const base64 = reader.result.split(',')[1];
        resolve(base64);
      } else {
        reject(new Error('Failed to convert blob to base64'));
      }
    };
    
    reader.onerror = () => {
      reject(new Error('FileReader error'));
    };
    
    reader.readAsDataURL(blob);
  });
}
