/**
 * Integration tests for Screen Capture Module
 * Tests the complete flow: capture → compression → WebSocket transmission
 * 
 * Requirements: 3.1, 3.4, 11.3, 13.7
 */

import { ScreenCaptureModule, createScreenCapture } from './screen-capture';
import { WebSocketClient, MessageType } from './websocket-client';

// Mock WebSocket
class MockWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  readyState: number = MockWebSocket.CONNECTING;
  binaryType: string = 'arraybuffer';
  url: string;
  
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  private sentMessages: any[] = [];

  constructor(url: string) {
    this.url = url;
    setTimeout(() => {
      this.readyState = MockWebSocket.OPEN;
      if (this.onopen) {
        this.onopen(new Event('open'));
      }
    }, 10);
  }

  send(data: any): void {
    if (this.readyState !== MockWebSocket.OPEN) {
      throw new Error('WebSocket is not open');
    }
    this.sentMessages.push(data);
  }

  close(code?: number, reason?: string): void {
    this.readyState = MockWebSocket.CLOSED;
    if (this.onclose) {
      this.onclose(new CloseEvent('close', { code: code || 1000, reason: reason || '' }));
    }
  }

  getSentMessages(): any[] {
    return this.sentMessages;
  }
}

// Mock global WebSocket
(global as any).WebSocket = MockWebSocket;

// Mock navigator.mediaDevices.getDisplayMedia
const mockGetDisplayMedia = jest.fn();

// Mock canvas
const mockCanvasContext = {
  drawImage: jest.fn(),
};

const mockCanvas = {
  width: 1920,
  height: 1080,
  getContext: jest.fn(() => mockCanvasContext),
  toBlob: jest.fn((callback, format, quality) => {
    // Create mock blob based on format and quality
    const size = Math.floor((1920 * 1080 * quality) / 10);
    const blob = new Blob(['mock-image-data'.repeat(size / 15)], { type: format });
    setTimeout(() => callback(blob), 0);
  }),
};

beforeAll(() => {
  // Mock navigator.mediaDevices
  Object.defineProperty(global.navigator, 'mediaDevices', {
    writable: true,
    configurable: true,
    value: {
      getDisplayMedia: mockGetDisplayMedia,
    },
  });

  // Mock document.createElement
  const originalCreateElement = document.createElement.bind(document);
  jest.spyOn(document, 'createElement').mockImplementation((tagName: string) => {
    if (tagName === 'canvas') {
      return mockCanvas as any;
    }
    if (tagName === 'video') {
      const video: any = {
        srcObject: null,
        autoplay: false,
        onloadedmetadata: null,
        get videoWidth() { return 1920; },
        get videoHeight() { return 1080; },
      };
      setTimeout(() => {
        if (video.onloadedmetadata) {
          video.onloadedmetadata();
        }
      }, 0);
      return video;
    }
    return originalCreateElement(tagName);
  });

  // Mock Image constructor
  (global as any).Image = class {
    width = 1920;
    height = 1080;
    onload: any = null;
    onerror: any = null;
    private _src = '';

    get src() {
      return this._src;
    }

    set src(value: string) {
      this._src = value;
      setTimeout(() => {
        if (this.onload) {
          this.onload();
        }
      }, 0);
    }
  };

  // Mock URL methods
  (global as any).URL = {
    createObjectURL: jest.fn(() => 'mock-object-url'),
    revokeObjectURL: jest.fn(),
  };
});

beforeEach(() => {
  jest.clearAllMocks();
  
  // Setup default mock for getDisplayMedia
  mockGetDisplayMedia.mockResolvedValue({
    getTracks: () => [{
      stop: jest.fn(),
    }],
  });
});

describe('Screen Capture Integration Tests', () => {
  describe('Capture Trigger Timing (Requirement 11.3)', () => {
    it('should initiate capture within 500ms of button press', async () => {
      const capture = createScreenCapture();
      const onCaptureStart = jest.fn();
      (capture as any).events.onCaptureStart = onCaptureStart;
      
      const startTime = Date.now();
      const capturePromise = capture.captureFullScreen();
      
      // Should call onCaptureStart immediately
      expect(onCaptureStart).toHaveBeenCalled();
      const callTime = Date.now();
      expect(callTime - startTime).toBeLessThan(500);
      
      await capturePromise;
    });

    it('should respect throttle period between captures', async () => {
      const capture = createScreenCapture({ throttleMs: 1000 });
      
      // First capture
      await capture.captureFullScreen();
      
      // Immediate second capture should be throttled
      await expect(capture.captureFullScreen()).rejects.toThrow(/throttled/i);
    });

    it('should allow capture after throttle period expires', async () => {
      const capture = createScreenCapture({ throttleMs: 100 });
      
      // First capture
      await capture.captureFullScreen();
      
      // Wait for throttle period
      await new Promise(resolve => setTimeout(resolve, 150));
      
      // Second capture should work
      expect(capture.canCapture()).toBe(true);
    });
  });

  describe('Image Compression (Requirement 3.4)', () => {
    it('should compress images to under 5MB by default', async () => {
      const capture = createScreenCapture();
      
      const result = await capture.captureFullScreen();
      
      // Default max size is 5MB
      const maxSize = 5 * 1024 * 1024;
      expect(result.sizeBytes).toBeLessThanOrEqual(maxSize);
      expect(result.blob).toBeDefined();
    });

    it('should compress images to custom size limit', async () => {
      const customMaxSize = 2 * 1024 * 1024; // 2MB
      const capture = createScreenCapture({ maxSizeBytes: customMaxSize });
      
      const result = await capture.captureFullScreen();
      
      expect(result.sizeBytes).toBeLessThanOrEqual(customMaxSize);
    });

    it('should maintain reasonable image dimensions after compression', async () => {
      const capture = createScreenCapture({
        maxSizeBytes: 1 * 1024 * 1024,
        quality: 0.85,
      });
      
      const result = await capture.captureFullScreen();
      
      // Should have reasonable dimensions
      expect(result.width).toBeGreaterThan(0);
      expect(result.height).toBeGreaterThan(0);
      expect(result.format).toBe('image/jpeg');
    });

    it('should not compress if already under size limit', async () => {
      const capture = createScreenCapture({ maxSizeBytes: 100 * 1024 * 1024 });
      
      const result = await capture.captureFullScreen();
      
      expect(result.blob.size).toBeGreaterThan(0);
    });
  });

  describe('WebSocket Integration', () => {
    let wsClient: WebSocketClient;

    beforeEach(async () => {
      wsClient = new WebSocketClient({
        baseUrl: 'ws://localhost:8000',
        sessionId: 'test-session',
      });
      
      wsClient.connect();
      
      // Wait for connection
      await new Promise(resolve => setTimeout(resolve, 20));
    });

    afterEach(() => {
      wsClient.disconnect();
    });

    it('should send captured image via WebSocket as IMAGE_CAPTURE message', async () => {
      const capture = createScreenCapture();
      const result = await capture.captureFullScreen();
      
      // Convert blob to base64 (simulating what useScreenCapture does)
      const reader = new FileReader();
      const base64Promise = new Promise<string>((resolve) => {
        reader.onloadend = () => {
          const base64 = (reader.result as string).split(',')[1];
          resolve(base64);
        };
      });
      reader.readAsDataURL(result.blob);
      
      const base64Image = await base64Promise;
      
      // Send via WebSocket
      wsClient.sendMessage({
        type: MessageType.IMAGE_CAPTURE,
        payload: {
          image: base64Image,
          format: result.format,
          size: result.sizeBytes,
          timestamp: result.timestamp,
        },
      });
      
      // Verify message was sent
      const ws = (wsClient as any).ws as MockWebSocket;
      const messages = ws.getSentMessages();
      
      expect(messages.length).toBe(1);
      const parsed = JSON.parse(messages[0]);
      expect(parsed.type).toBe(MessageType.IMAGE_CAPTURE);
      expect(parsed.payload.image).toBe(base64Image);
      expect(parsed.payload.format).toBe(result.format);
      expect(parsed.payload.size).toBe(result.sizeBytes);
    });

    it('should capture successfully even when WebSocket is disconnected', async () => {
      // Disconnect WebSocket
      wsClient.disconnect();
      
      const capture = createScreenCapture();
      const result = await capture.captureFullScreen();
      
      // Capture should still work locally
      expect(result.blob).toBeDefined();
      expect(result.sizeBytes).toBeGreaterThan(0);
    });
  });

  describe('Privacy Notice (Requirement 13.7)', () => {
    it('should emit capture start event on first capture', async () => {
      const onCaptureStart = jest.fn();
      const capture = createScreenCapture({}, { onCaptureStart });
      
      // First capture should trigger event
      await capture.captureFullScreen();
      
      expect(onCaptureStart).toHaveBeenCalledTimes(1);
    });

    it('should emit capture start event on each capture', async () => {
      const onCaptureStart = jest.fn();
      const capture = createScreenCapture({ throttleMs: 100 }, { onCaptureStart });
      
      // First capture
      await capture.captureFullScreen();
      expect(onCaptureStart).toHaveBeenCalledTimes(1);
      
      // Wait for throttle
      await new Promise(resolve => setTimeout(resolve, 150));
      
      // Second capture
      await capture.captureFullScreen();
      expect(onCaptureStart).toHaveBeenCalledTimes(2);
    });
  });

  describe('Performance and Reliability', () => {
    it('should handle rapid capture attempts with throttling', async () => {
      const capture = createScreenCapture({ throttleMs: 1000 });
      const onThrottled = jest.fn();
      (capture as any).events.onThrottled = onThrottled;
      
      // First capture
      await capture.captureFullScreen();
      
      // Rapid attempts (should be throttled)
      const promises = [];
      for (let i = 0; i < 3; i++) {
        promises.push(
          capture.captureFullScreen().catch(err => err.message)
        );
      }
      
      const results = await Promise.all(promises);
      
      // All should be throttled
      expect(results.every(r => typeof r === 'string' && r.includes('throttled'))).toBe(true);
      expect(onThrottled).toHaveBeenCalled();
    });
  });

  describe('Error Handling', () => {
    it('should handle permission denied errors', async () => {
      const error = new Error('User cancelled');
      (error as any).name = 'NotAllowedError';
      mockGetDisplayMedia.mockRejectedValueOnce(error);
      
      const onCaptureError = jest.fn();
      const capture = createScreenCapture({}, { onCaptureError });
      
      await expect(capture.captureFullScreen()).rejects.toThrow(/permission denied/i);
      expect(onCaptureError).toHaveBeenCalled();
    });

    it('should prevent capture when already capturing', async () => {
      const capture = createScreenCapture();
      
      // Set isCapturing flag
      (capture as any).isCapturing = true;
      
      await expect(capture.captureFullScreen()).rejects.toThrow(/already in progress/i);
    });

    it('should recover from capture failure', async () => {
      mockGetDisplayMedia.mockRejectedValueOnce(new Error('Temporary failure'));
      
      const capture = createScreenCapture({ throttleMs: 100 });
      
      // First attempt fails
      await expect(capture.captureFullScreen()).rejects.toThrow();
      
      // Wait for throttle
      await new Promise(resolve => setTimeout(resolve, 150));
      
      // Second attempt should be allowed
      expect(capture.canCapture()).toBe(true);
    });
  });

  describe('Configuration Options', () => {
    it('should use custom throttle time', () => {
      const capture = createScreenCapture({ throttleMs: 5000 });
      
      const options = (capture as any).options;
      expect(options.throttleMs).toBe(5000);
    });

    it('should use custom max size', () => {
      const customSize = 2 * 1024 * 1024;
      const capture = createScreenCapture({ maxSizeBytes: customSize });
      
      const options = (capture as any).options;
      expect(options.maxSizeBytes).toBe(customSize);
    });

    it('should use custom format and quality', () => {
      const capture = createScreenCapture({
        format: 'image/png',
        quality: 0.95,
      });
      
      const options = (capture as any).options;
      expect(options.format).toBe('image/png');
      expect(options.quality).toBe(0.95);
    });

    it('should emit success event on successful capture', async () => {
      const onCaptureSuccess = jest.fn();
      const capture = createScreenCapture({}, { onCaptureSuccess });
      
      await capture.captureFullScreen();
      
      expect(onCaptureSuccess).toHaveBeenCalled();
      expect(onCaptureSuccess.mock.calls[0][0]).toHaveProperty('blob');
      expect(onCaptureSuccess.mock.calls[0][0]).toHaveProperty('width');
      expect(onCaptureSuccess.mock.calls[0][0]).toHaveProperty('height');
    });
  });
});
