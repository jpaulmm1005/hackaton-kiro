/**
 * Unit tests for ScreenCaptureModule
 * Requirements: 3.1, 3.2, 3.3, 3.4, 11.8, 11.9
 */

import { ScreenCaptureModule, createScreenCapture, createCaptureFlashEffect } from './screen-capture';

// Mock browser APIs
const mockGetDisplayMedia = jest.fn();

// Setup global mocks
beforeEach(() => {
  // Mock navigator.mediaDevices.getDisplayMedia
  Object.defineProperty(global.navigator, 'mediaDevices', {
    writable: true,
    configurable: true,
    value: {
      getDisplayMedia: mockGetDisplayMedia,
    },
  });

  // Clear mocks before each test
  jest.clearAllMocks();
});

afterEach(() => {
  jest.clearAllMocks();
});

describe('ScreenCaptureModule', () => {
  describe('Throttling', () => {
    it('should allow first capture immediately', () => {
      const capture = createScreenCapture({ throttleMs: 2000 });
      expect(capture.canCapture()).toBe(true);
      expect(capture.getRemainingThrottleTime()).toBe(0);
    });

    it('should calculate remaining throttle time after capture attempt', () => {
      const capture = createScreenCapture({ throttleMs: 2000 });
      
      // Manually update last capture time by accessing private property
      (capture as any).lastCaptureTime = Date.now();
      
      const remaining = capture.getRemainingThrottleTime();
      expect(remaining).toBeGreaterThan(0);
      expect(remaining).toBeLessThanOrEqual(2000);
    });

    it('should prevent capture when throttled', () => {
      const capture = createScreenCapture({ throttleMs: 2000 });
      
      // Set last capture time to now
      (capture as any).lastCaptureTime = Date.now();
      
      expect(capture.canCapture()).toBe(false);
    });

    it('should allow capture after throttle period', () => {
      const capture = createScreenCapture({ throttleMs: 100 });
      
      // Set last capture time to 200ms ago
      (capture as any).lastCaptureTime = Date.now() - 200;
      
      expect(capture.canCapture()).toBe(true);
    });
  });

  describe('Capture Events', () => {
    it('should emit onThrottled when capture is throttled', async () => {
      const onThrottled = jest.fn();
      const capture = createScreenCapture(
        { throttleMs: 2000 },
        { onThrottled }
      );

      // Set last capture time to now
      (capture as any).lastCaptureTime = Date.now();

      // Try to capture - should be throttled
      try {
        await capture.captureFullScreen();
      } catch (error) {
        expect((error as Error).message).toMatch(/throttled/i);
      }
      
      expect(onThrottled).toHaveBeenCalled();
    });

    it('should emit onCaptureError on failure', async () => {
      const onCaptureError = jest.fn();
      const capture = createScreenCapture({}, { onCaptureError });

      mockGetDisplayMedia.mockRejectedValue(new Error('Permission denied'));

      try {
        await capture.captureFullScreen();
      } catch (error) {
        // Expected
      }
      
      expect(onCaptureError).toHaveBeenCalled();
    });

    it('should handle user cancellation (NotAllowedError)', async () => {
      const onCaptureError = jest.fn();
      const capture = createScreenCapture({}, { onCaptureError });

      const error = new Error('User cancelled');
      (error as any).name = 'NotAllowedError';
      mockGetDisplayMedia.mockRejectedValue(error);

      try {
        await capture.captureFullScreen();
      } catch (err) {
        expect((err as Error).message).toMatch(/permission denied/i);
      }
      
      expect(onCaptureError).toHaveBeenCalled();
    });
  });

  describe('Image Compression', () => {
    it('should not compress if already under size limit', async () => {
      const capture = createScreenCapture({
        maxSizeBytes: 10 * 1024 * 1024, // 10MB
      });

      // Create small blob (1MB)
      const smallBlob = new Blob(['x'.repeat(1024 * 1024)], { type: 'image/jpeg' });
      
      // Access private method via type assertion for testing
      const compressImage = (capture as any).compressImage.bind(capture);
      const result = await compressImage(smallBlob);

      expect(result).toBe(smallBlob); // Should return same blob
    });
  });

  describe('Factory Function', () => {
    it('should create ScreenCaptureModule instance', () => {
      const capture = createScreenCapture();
      expect(capture).toBeInstanceOf(ScreenCaptureModule);
    });

    it('should accept custom options', () => {
      const capture = createScreenCapture({
        maxSizeBytes: 1024 * 1024,
        format: 'image/png',
        quality: 0.9,
        throttleMs: 3000,
      });

      expect(capture).toBeInstanceOf(ScreenCaptureModule);
    });

    it('should use default options when none provided', () => {
      const capture = createScreenCapture();
      
      // Verify defaults by checking private options property
      const options = (capture as any).options;
      expect(options.maxSizeBytes).toBe(5 * 1024 * 1024); // 5MB
      expect(options.format).toBe('image/jpeg');
      expect(options.quality).toBe(0.85);
      expect(options.throttleMs).toBe(2000);
    });
  });

  describe('Flash Effect', () => {
    it('should create flash effect element', () => {
      const appendChild = jest.spyOn(document.body, 'appendChild');

      createCaptureFlashEffect();

      expect(appendChild).toHaveBeenCalled();
      
      const flashElement = appendChild.mock.calls[0][0] as HTMLElement;
      expect(flashElement.style.position).toBe('fixed');
      expect(flashElement.style.backgroundColor).toBe('white');
      
      appendChild.mockRestore();
    });

    it('should remove flash after animation', (done) => {
      const appendChild = jest.spyOn(document.body, 'appendChild');
      const removeChild = jest.spyOn(document.body, 'removeChild');

      createCaptureFlashEffect();

      expect(appendChild).toHaveBeenCalled();
      
      // Flash should be removed after 300ms
      setTimeout(() => {
        expect(removeChild).toHaveBeenCalled();
        appendChild.mockRestore();
        removeChild.mockRestore();
        done();
      }, 350);
    });
  });

  describe('Multiple Monitor Support', () => {
    it('should detect Electron environment when electron API is available', () => {
      // Check if window object exists in test environment
      if (typeof window === 'undefined') {
        // Skip test if no window object (Node environment)
        expect(true).toBe(true);
        return;
      }
      
      // Mock window.electron
      (window as any).electron = {
        desktopCapturer: {
          getSources: jest.fn(),
        },
      };

      const capture = createScreenCapture();
      const isElectron = (capture as any).isElectronAvailable();
      
      expect(isElectron).toBe(true);

      // Cleanup
      delete (window as any).electron;
    });

    it('should fallback to Web API when Electron not available', () => {
      const capture = createScreenCapture();
      const isElectron = (capture as any).isElectronAvailable();
      
      expect(isElectron).toBe(false);
    });
  });

  describe('Error Handling', () => {
    it('should prevent capture when already capturing', async () => {
      const capture = createScreenCapture();

      // Set isCapturing flag
      (capture as any).isCapturing = true;

      try {
        await capture.captureFullScreen();
        fail('Should have thrown error');
      } catch (err) {
        expect((err as Error).message).toMatch(/already in progress/i);
      }
    });

    it('should reset capturing state on error', async () => {
      const capture = createScreenCapture({ throttleMs: 100 });

      mockGetDisplayMedia.mockRejectedValue(new Error('Test error'));

      // Attempt capture (will fail)
      try {
        await capture.captureFullScreen();
      } catch (err) {
        // Expected
      }

      // Should reset isCapturing flag
      expect((capture as any).isCapturing).toBe(false);
    });
  });

  describe('Configuration', () => {
    it('should respect custom throttle time', () => {
      const capture = createScreenCapture({ throttleMs: 5000 });
      
      const options = (capture as any).options;
      expect(options.throttleMs).toBe(5000);
    });

    it('should respect custom max size', () => {
      const customSize = 2 * 1024 * 1024; // 2MB
      const capture = createScreenCapture({ maxSizeBytes: customSize });
      
      const options = (capture as any).options;
      expect(options.maxSizeBytes).toBe(customSize);
    });

    it('should respect custom format and quality', () => {
      const capture = createScreenCapture({
        format: 'image/png',
        quality: 0.95,
      });
      
      const options = (capture as any).options;
      expect(options.format).toBe('image/png');
      expect(options.quality).toBe(0.95);
    });
  });
});
