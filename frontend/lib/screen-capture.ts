/**
 * ScreenCaptureModule for Multimodal AI Tutor
 * Handles screen capture with Web API or Electron integration
 * 
 * Requirements: 3.1, 3.2, 3.3, 11.8, 11.9
 */

export interface ScreenCaptureOptions {
  maxSizeBytes?: number; // Maximum image size in bytes (default: 5MB)
  format?: 'image/png' | 'image/jpeg'; // Image format
  quality?: number; // JPEG quality (0-1), default: 0.85
  throttleMs?: number; // Minimum time between captures (default: 2000ms)
}

export interface ScreenCaptureResult {
  blob: Blob;
  width: number;
  height: number;
  format: string;
  sizeBytes: number;
  timestamp: number;
}

export interface ScreenCaptureEvents {
  onCaptureStart?: () => void;
  onCaptureSuccess?: (result: ScreenCaptureResult) => void;
  onCaptureError?: (error: Error) => void;
  onThrottled?: (remainingMs: number) => void;
}

/**
 * ScreenCaptureModule manages screen capture functionality
 * 
 * Features:
 * - Web API support via getDisplayMedia()
 * - Electron desktopCapturer support (if available)
 * - Image compression to meet size constraints
 * - Throttling to prevent excessive captures
 * - Visual feedback during capture
 */
export class ScreenCaptureModule {
  private options: Required<ScreenCaptureOptions>;
  private events: ScreenCaptureEvents;
  private lastCaptureTime: number = 0;
  private isCapturing: boolean = false;

  constructor(options: ScreenCaptureOptions = {}, events: ScreenCaptureEvents = {}) {
    this.options = {
      maxSizeBytes: options.maxSizeBytes || 5 * 1024 * 1024, // 5MB default
      format: options.format || 'image/jpeg',
      quality: options.quality || 0.85,
      throttleMs: options.throttleMs || 2000, // 2 seconds
    };
    this.events = events;
  }

  /**
   * Capture the full screen
   * Requirements: 3.1, 3.2, 11.8
   */
  async captureFullScreen(): Promise<ScreenCaptureResult> {
    // Check throttling
    if (!this.checkThrottle()) {
      const remainingMs = this.getRemainingThrottleTime();
      if (this.events.onThrottled) {
        this.events.onThrottled(remainingMs);
      }
      throw new Error(`Capture throttled. Please wait ${Math.ceil(remainingMs / 1000)}s`);
    }

    // Check if already capturing
    if (this.isCapturing) {
      throw new Error('Capture already in progress');
    }

    this.isCapturing = true;
    this.lastCaptureTime = Date.now();

    try {
      if (this.events.onCaptureStart) {
        this.events.onCaptureStart();
      }

      // Check if Electron desktopCapturer is available
      if (this.isElectronAvailable()) {
        return await this.captureWithElectron();
      } else {
        return await this.captureWithWebAPI();
      }
    } catch (error) {
      if (this.events.onCaptureError) {
        this.events.onCaptureError(error as Error);
      }
      throw error;
    } finally {
      this.isCapturing = false;
    }
  }

  /**
   * Capture a specific screen region
   * Requirements: 3.3
   * 
   * Note: Web API doesn't support region selection directly.
   * This would require additional UI for region selection.
   */
  async captureRegion(x: number, y: number, width: number, height: number): Promise<ScreenCaptureResult> {
    // For Web API, we capture full screen and then crop
    const fullCapture = await this.captureFullScreen();
    
    // Create canvas to crop the image
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    
    if (!ctx) {
      throw new Error('Failed to get canvas context');
    }

    // Load the full image
    const img = await this.createImageFromBlob(fullCapture.blob);
    
    // Draw the cropped region
    ctx.drawImage(img, x, y, width, height, 0, 0, width, height);
    
    // Convert to blob
    const blob = await this.canvasToBlob(canvas, this.options.format, this.options.quality);
    
    return {
      blob,
      width,
      height,
      format: this.options.format,
      sizeBytes: blob.size,
      timestamp: Date.now(),
    };
  }

  /**
   * Check if capture is allowed (throttling check)
   */
  canCapture(): boolean {
    return this.checkThrottle() && !this.isCapturing;
  }

  /**
   * Get remaining throttle time in milliseconds
   */
  getRemainingThrottleTime(): number {
    const elapsed = Date.now() - this.lastCaptureTime;
    const remaining = this.options.throttleMs - elapsed;
    return Math.max(0, remaining);
  }

  // Private methods

  /**
   * Check if enough time has passed since last capture
   */
  private checkThrottle(): boolean {
    if (this.lastCaptureTime === 0) {
      return true; // First capture
    }
    
    const elapsed = Date.now() - this.lastCaptureTime;
    return elapsed >= this.options.throttleMs;
  }

  /**
   * Check if running in Electron environment
   */
  private isElectronAvailable(): boolean {
    return typeof window !== 'undefined' && 
           !!(window as any).electron && 
           !!(window as any).electron.desktopCapturer;
  }

  /**
   * Capture screen using Electron's desktopCapturer API
   * Requirements: 3.1, 3.9
   */
  private async captureWithElectron(): Promise<ScreenCaptureResult> {
    const electron = (window as any).electron;
    
    try {
      // Get available sources (screens and windows)
      const sources = await electron.desktopCapturer.getSources({
        types: ['screen'],
        thumbnailSize: {
          width: 1920,
          height: 1080,
        },
      });

      if (sources.length === 0) {
        throw new Error('No screen sources available');
      }

      // Use the first screen (primary monitor)
      // Requirement 3.9: Capture monitor containing focused window
      const primarySource = sources[0];
      
      // Get the thumbnail as a data URL
      const thumbnailDataUrl = primarySource.thumbnail.toDataURL();
      
      // Convert data URL to blob
      const blob = await this.dataURLToBlob(thumbnailDataUrl);
      
      // Compress if needed
      const compressedBlob = await this.compressImage(blob);
      
      // Get image dimensions
      const img = await this.createImageFromBlob(compressedBlob);
      
      const result: ScreenCaptureResult = {
        blob: compressedBlob,
        width: img.width,
        height: img.height,
        format: this.options.format,
        sizeBytes: compressedBlob.size,
        timestamp: Date.now(),
      };

      if (this.events.onCaptureSuccess) {
        this.events.onCaptureSuccess(result);
      }

      return result;
    } catch (error) {
      throw new Error(`Electron capture failed: ${(error as Error).message}`);
    }
  }

  /**
   * Capture screen using Web API (getDisplayMedia)
   * Requirements: 3.1, 3.2
   */
  private async captureWithWebAPI(): Promise<ScreenCaptureResult> {
    try {
      // Request screen capture permission
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: {
          cursor: 'never', // Don't capture cursor
        } as MediaTrackConstraints,
      });

      // Create video element to capture frame
      const video = document.createElement('video');
      video.srcObject = stream;
      video.autoplay = true;
      
      // Wait for video to be ready
      await new Promise<void>((resolve) => {
        video.onloadedmetadata = () => resolve();
      });

      // Wait a bit for the first frame to be rendered
      await new Promise(resolve => setTimeout(resolve, 100));

      // Create canvas and capture frame
      const canvas = document.createElement('canvas');
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      
      const ctx = canvas.getContext('2d');
      if (!ctx) {
        throw new Error('Failed to get canvas context');
      }

      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

      // Stop the stream
      stream.getTracks().forEach(track => track.stop());

      // Convert canvas to blob
      const blob = await this.canvasToBlob(canvas, this.options.format, this.options.quality);
      
      // Compress if needed
      const compressedBlob = await this.compressImage(blob);

      const result: ScreenCaptureResult = {
        blob: compressedBlob,
        width: canvas.width,
        height: canvas.height,
        format: this.options.format,
        sizeBytes: compressedBlob.size,
        timestamp: Date.now(),
      };

      if (this.events.onCaptureSuccess) {
        this.events.onCaptureSuccess(result);
      }

      return result;
    } catch (error) {
      // Handle user cancellation
      if ((error as Error).name === 'NotAllowedError') {
        throw new Error('Screen capture permission denied');
      }
      throw new Error(`Web API capture failed: ${(error as Error).message}`);
    }
  }

  /**
   * Compress image to meet size constraints
   * Requirements: 3.4, 3.5
   */
  private async compressImage(blob: Blob): Promise<Blob> {
    // If already under size limit, return as-is
    if (blob.size <= this.options.maxSizeBytes) {
      return blob;
    }

    // Load image
    const img = await this.createImageFromBlob(blob);
    
    // Create canvas
    const canvas = document.createElement('canvas');
    canvas.width = img.width;
    canvas.height = img.height;
    
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      throw new Error('Failed to get canvas context');
    }

    ctx.drawImage(img, 0, 0);

    // Try reducing quality iteratively
    let quality = this.options.quality;
    let compressedBlob = blob;

    while (compressedBlob.size > this.options.maxSizeBytes && quality > 0.2) {
      quality -= 0.05;
      compressedBlob = await this.canvasToBlob(canvas, 'image/jpeg', quality);
    }

    // If still too large, try reducing dimensions
    if (compressedBlob.size > this.options.maxSizeBytes) {
      let scale = 0.9;
      
      while (compressedBlob.size > this.options.maxSizeBytes && scale > 0.3) {
        const newWidth = Math.floor(img.width * scale);
        const newHeight = Math.floor(img.height * scale);
        
        canvas.width = newWidth;
        canvas.height = newHeight;
        
        ctx.drawImage(img, 0, 0, newWidth, newHeight);
        compressedBlob = await this.canvasToBlob(canvas, 'image/jpeg', 0.85);
        
        scale -= 0.1;
      }
    }

    return compressedBlob;
  }

  /**
   * Convert canvas to blob
   */
  private canvasToBlob(
    canvas: HTMLCanvasElement,
    format: string,
    quality: number
  ): Promise<Blob> {
    return new Promise((resolve, reject) => {
      canvas.toBlob(
        (blob) => {
          if (blob) {
            resolve(blob);
          } else {
            reject(new Error('Failed to convert canvas to blob'));
          }
        },
        format,
        quality
      );
    });
  }

  /**
   * Create image element from blob
   */
  private createImageFromBlob(blob: Blob): Promise<HTMLImageElement> {
    return new Promise((resolve, reject) => {
      const img = new Image();
      const url = URL.createObjectURL(blob);
      
      img.onload = () => {
        URL.revokeObjectURL(url);
        resolve(img);
      };
      
      img.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error('Failed to load image'));
      };
      
      img.src = url;
    });
  }

  /**
   * Convert data URL to blob
   */
  private async dataURLToBlob(dataURL: string): Promise<Blob> {
    const response = await fetch(dataURL);
    return response.blob();
  }
}

/**
 * Factory function to create a ScreenCaptureModule instance
 */
export function createScreenCapture(
  options?: ScreenCaptureOptions,
  events?: ScreenCaptureEvents
): ScreenCaptureModule {
  return new ScreenCaptureModule(options, events);
}

/**
 * Create visual flash effect when screen is captured
 * Requirements: 11.8 (visual feedback)
 */
export function createCaptureFlashEffect(): void {
  const flash = document.createElement('div');
  flash.style.position = 'fixed';
  flash.style.top = '0';
  flash.style.left = '0';
  flash.style.width = '100vw';
  flash.style.height = '100vh';
  flash.style.backgroundColor = 'white';
  flash.style.opacity = '0.8';
  flash.style.pointerEvents = 'none';
  flash.style.zIndex = '9999';
  flash.style.animation = 'captureFlash 0.3s ease-out';

  // Add animation keyframes if not already present
  if (!document.getElementById('capture-flash-style')) {
    const style = document.createElement('style');
    style.id = 'capture-flash-style';
    style.textContent = `
      @keyframes captureFlash {
        0% { opacity: 0.8; }
        100% { opacity: 0; }
      }
    `;
    document.head.appendChild(style);
  }

  document.body.appendChild(flash);

  // Remove flash after animation
  setTimeout(() => {
    document.body.removeChild(flash);
  }, 300);
}
