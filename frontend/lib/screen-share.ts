/**
 * ScreenShareModule for Multimodal AI Tutor
 *
 * Holds a screen-sharing session open for as long as the user is presenting
 * and grabs a still from it whenever a turn needs one.
 *
 * This is the difference between showing someone your screen and mailing them
 * a photograph of it: `ScreenCaptureModule` opens the browser's picker, takes
 * one frame and tears the stream down, so every question about the same screen
 * asked for permission again. Here the picker is answered once, the user sees
 * what they are sharing the whole time, and each spoken turn carries the frame
 * that was on screen as they asked.
 *
 * Requirements: 3.1, 3.2, 3.4, 3.5, 11.8, 11.9
 */

export interface ScreenShareOptions {
  /** Longest edge of the captured still, in pixels (default: 1280) */
  maxWidth?: number;
  /** JPEG quality for the captured still (default: 0.8) */
  quality?: number;
  /** Hard cap on a still's size in bytes (default: 5MB) */
  maxSizeBytes?: number;
  /**
   * Frames per second requested from the display.
   *
   * Stills are all that ever leave the browser, so this only has to be smooth
   * enough for the user to recognise their own screen in the preview.
   */
  frameRate?: number;
  debug?: boolean;
}

export interface ScreenShareEvents {
  /** Sharing started; the stream is ready to be shown in a video element */
  onStart?: (stream: MediaStream) => void;
  /**
   * Sharing ended. `browser` means the user pressed the browser's own
   * "Stop sharing" bar rather than the button in this app, which the UI has to
   * follow or it will keep claiming to present a screen that is gone.
   */
  onStop?: (reason: 'app' | 'browser') => void;
  onError?: (error: Error) => void;
}

export class ScreenShareModule {
  private options: Required<ScreenShareOptions>;
  private events: ScreenShareEvents;

  private stream: MediaStream | null = null;

  /**
   * Off-document video used only as a frame source for `grabFrame`.
   *
   * The page shows the same stream in its own visible tile; drawing from that
   * element instead would tie frame grabbing to whatever the layout happens to
   * be doing, including being unmounted while the tutor is answering.
   */
  private video: HTMLVideoElement | null = null;

  private canvas: HTMLCanvasElement | null = null;

  constructor(options: ScreenShareOptions = {}, events: ScreenShareEvents = {}) {
    this.options = {
      maxWidth: options.maxWidth ?? 1280,
      quality: options.quality ?? 0.8,
      maxSizeBytes: options.maxSizeBytes ?? 5 * 1024 * 1024,
      frameRate: options.frameRate ?? 10,
      debug: options.debug ?? false,
    };
    this.events = events;
  }

  /**
   * Ask for a screen and keep it.
   *
   * Requirements: 3.1, 3.2
   */
  async start(): Promise<MediaStream> {
    if (this.stream) {
      this.log('Already sharing');
      return this.stream;
    }

    if (!navigator.mediaDevices?.getDisplayMedia) {
      const error = new Error('Screen sharing is not supported in this browser');
      this.events.onError?.(error);
      throw error;
    }

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getDisplayMedia({
        video: {
          frameRate: { ideal: this.options.frameRate, max: 15 },
        } as MediaTrackConstraints,
        audio: false,
      });
    } catch (error) {
      const failure =
        (error as Error).name === 'NotAllowedError'
          ? new Error('Screen sharing was not allowed')
          : new Error(`Could not start screen sharing: ${(error as Error).message}`);
      this.events.onError?.(failure);
      throw failure;
    }

    this.stream = stream;

    // The browser's own stop button ends the track without telling the app
    stream.getVideoTracks().forEach((track) => {
      track.addEventListener('ended', () => {
        this.log('Sharing ended from the browser');
        this.teardown();
        this.events.onStop?.('browser');
      });
    });

    try {
      await this.attachVideo(stream);
    } catch (error) {
      this.teardown();
      const failure = new Error(
        `Screen sharing started but no frames arrived: ${(error as Error).message}`
      );
      this.events.onError?.(failure);
      throw failure;
    }

    this.log('Sharing started');
    this.events.onStart?.(stream);

    return stream;
  }

  /** Stop sharing from inside the app */
  stop(): void {
    if (!this.stream) return;

    this.log('Sharing stopped from the app');
    this.teardown();
    this.events.onStop?.('app');
  }

  isSharing(): boolean {
    return this.stream !== null;
  }

  getStream(): MediaStream | null {
    return this.stream;
  }

  /**
   * Take the frame currently on the shared screen.
   *
   * Returns null when nothing is being shared, so a turn can go out as
   * audio-only instead of failing.
   *
   * Requirements: 3.4, 3.5 (size limits)
   */
  async grabFrame(): Promise<Blob | null> {
    const video = this.video;
    if (!this.stream || !video) {
      return null;
    }

    // Sharing is on but no picture is coming through. Said out loud rather
    // than returned as a quiet null, because from the user's side this looks
    // like the tutor going blind for no reason.
    if (!video.videoWidth) {
      console.warn(
        '[ScreenShare] Sharing is on but the video has no frames yet; ' +
          'this turn goes out without a picture.'
      );
      return null;
    }

    const scale = Math.min(1, this.options.maxWidth / video.videoWidth);
    const width = Math.round(video.videoWidth * scale);
    const height = Math.round(video.videoHeight * scale);

    const canvas = (this.canvas ??= document.createElement('canvas'));
    canvas.width = width;
    canvas.height = height;

    const context = canvas.getContext('2d');
    if (!context) {
      throw new Error('Failed to get canvas context');
    }

    context.drawImage(video, 0, 0, width, height);

    let quality = this.options.quality;
    let frame = await this.toBlob(canvas, quality);

    // A dense screen at full quality can still overshoot the limit
    while (frame.size > this.options.maxSizeBytes && quality > 0.3) {
      quality -= 0.1;
      frame = await this.toBlob(canvas, quality);
    }

    this.log('Frame captured', { width, height, bytes: frame.size });

    return frame;
  }

  dispose(): void {
    this.teardown();
  }

  // Private methods

  private async attachVideo(stream: MediaStream): Promise<void> {
    const video = document.createElement('video');
    video.srcObject = stream;
    video.muted = true;
    video.playsInline = true;

    // Kept in the document, one pixel and invisible.
    //
    // The whole point of sharing a screen is that the user is looking at some
    // other window while the tutor talks them through it — so this tab spends
    // the entire session in the background, where browsers are free to stop
    // driving media that is not in the page. Detached, it eventually handed
    // back frozen or empty frames and the tutor lost sight of the screen.
    video.style.position = 'fixed';
    video.style.top = '0';
    video.style.left = '0';
    video.style.width = '1px';
    video.style.height = '1px';
    video.style.opacity = '0';
    video.style.pointerEvents = 'none';
    video.setAttribute('aria-hidden', 'true');
    document.body.appendChild(video);

    this.video = video;

    await new Promise<void>((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('timed out')), 5000);

      video.onloadedmetadata = () => {
        clearTimeout(timeout);
        // Playback failing is not fatal: the element still decodes frames
        video.play().catch(() => undefined);
        resolve();
      };

      video.onerror = () => {
        clearTimeout(timeout);
        reject(new Error('video element failed'));
      };
    });
  }

  private teardown(): void {
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;

    if (this.video) {
      this.video.srcObject = null;
      this.video.remove();
      this.video = null;
    }
  }

  private toBlob(canvas: HTMLCanvasElement, quality: number): Promise<Blob> {
    return new Promise((resolve, reject) => {
      canvas.toBlob(
        (blob) => (blob ? resolve(blob) : reject(new Error('Failed to encode frame'))),
        'image/jpeg',
        quality
      );
    });
  }

  private log(message: string, data?: unknown): void {
    if (this.options.debug) {
      if (data) {
        console.log('[ScreenShare]', message, data);
      } else {
        console.log('[ScreenShare]', message);
      }
    }
  }
}

export function createScreenShare(
  options?: ScreenShareOptions,
  events?: ScreenShareEvents
): ScreenShareModule {
  return new ScreenShareModule(options, events);
}
