# Screen Capture Module

## Overview

The Screen Capture Module provides screen capture functionality for the Multimodal AI Tutor application with Web API and optional Electron support.

**Task:** 11.1 - Create ScreenCaptureModule with Electron or Web API

**Requirements:** 3.1, 3.2, 3.3, 11.8, 11.9

## Features

✅ **Screen Capture Button** - Trigger screen capture via button click  
✅ **Electron Screenshot API** - Uses `desktopCapturer` when available  
✅ **Web Screen Capture API** - Falls back to `getDisplayMedia()`  
✅ **PNG/JPEG Image Generation** - Configurable format and quality  
✅ **WebSocket Integration** - Sends captured images to backend  
✅ **Visual Feedback** - Flash animation and success/error messages  
✅ **Throttling** - Maximum 1 capture per 2 seconds (configurable)  
✅ **Image Compression** - Compresses to <5MB (configurable)  
✅ **Multi-Monitor Support** - Captures primary monitor or focused window screen

## Files

- `screen-capture.ts` - Core screen capture module
- `use-screen-capture.ts` - React hook for screen capture
- `screen-capture-button.example.tsx` - Example button component
- `screen-capture.test.ts` - Unit tests (20 tests, all passing)

## Usage

### Basic Usage with React Hook

```tsx
import { useScreenCapture } from './lib/use-screen-capture';
import { WebSocketClient } from './lib/websocket-client';

function MyComponent() {
  const wsClient = // ... your WebSocket client
  const { state, captureScreen } = useScreenCapture({
    wsClient,
    throttleMs: 2000,
    showFlashEffect: true,
  });

  return (
    <button 
      onClick={captureScreen}
      disabled={!state.canCapture || state.isCapturing}
    >
      {state.isCapturing ? 'Capturing...' : 'Show This'}
    </button>
  );
}
```

### Advanced Usage with Custom Options

```tsx
const { state, captureScreen, clearError } = useScreenCapture({
  wsClient: myWebSocketClient,
  maxSizeBytes: 3 * 1024 * 1024, // 3MB limit
  format: 'image/jpeg',
  quality: 0.9,
  throttleMs: 3000, // 3 second throttle
  showFlashEffect: true,
  autoSendToBackend: true,
});
```

### Using the Example Components

```tsx
import { ScreenCaptureButton, SimpleScreenCaptureButton } from './lib/screen-capture-button.example';

// Full-featured button with feedback
<ScreenCaptureButton wsClient={myWebSocketClient} />

// Simple button
<SimpleScreenCaptureButton wsClient={myWebSocketClient} />
```

### Direct Module Usage (Without React)

```typescript
import { createScreenCapture, createCaptureFlashEffect } from './lib/screen-capture';

const capture = createScreenCapture({
  maxSizeBytes: 5 * 1024 * 1024,
  format: 'image/jpeg',
  quality: 0.85,
  throttleMs: 2000,
}, {
  onCaptureStart: () => console.log('Capturing...'),
  onCaptureSuccess: (result) => {
    console.log('Captured:', result);
    createCaptureFlashEffect(); // Show flash animation
  },
  onCaptureError: (error) => console.error('Capture failed:', error),
  onThrottled: (remainingMs) => console.log(`Wait ${remainingMs}ms`),
});

// Trigger capture
capture.captureFullScreen();

// Check if can capture
if (capture.canCapture()) {
  capture.captureFullScreen();
}

// Get remaining throttle time
const remaining = capture.getRemainingThrottleTime();
```

## Configuration Options

### ScreenCaptureOptions

```typescript
interface ScreenCaptureOptions {
  maxSizeBytes?: number;        // Maximum image size (default: 5MB)
  format?: 'image/png' | 'image/jpeg';  // Image format (default: 'image/jpeg')
  quality?: number;             // JPEG quality 0-1 (default: 0.85)
  throttleMs?: number;          // Minimum time between captures (default: 2000ms)
}
```

### UseScreenCaptureOptions

```typescript
interface UseScreenCaptureOptions extends ScreenCaptureOptions {
  wsClient?: WebSocketClient;   // WebSocket client for sending images
  showFlashEffect?: boolean;    // Show flash animation (default: true)
  autoSendToBackend?: boolean;  // Auto-send via WebSocket (default: true)
}
```

## State Management

The `useScreenCapture` hook provides the following state:

```typescript
interface ScreenCaptureState {
  isCapturing: boolean;           // Currently capturing
  lastCapture: ScreenCaptureResult | null;  // Last capture result
  error: string | null;           // Error message
  throttleRemaining: number;      // Remaining throttle time (ms)
  canCapture: boolean;            // Can capture now
}
```

## Events

The screen capture module emits the following events:

- `onCaptureStart()` - Capture has started
- `onCaptureSuccess(result)` - Capture completed successfully
- `onCaptureError(error)` - Capture failed
- `onThrottled(remainingMs)` - Capture throttled

## Requirements Coverage

### Requirement 3.1: Capture Active Screen
- ✅ Captures screen within 1 second via `captureFullScreen()`
- ✅ Uses Web API `getDisplayMedia()` or Electron `desktopCapturer`

### Requirement 3.2: Full Screen Support
- ✅ Captures entire screen via `captureFullScreen()`

### Requirement 3.3: Region Capture
- ✅ Supports region capture via `captureRegion(x, y, width, height)`

### Requirement 11.8: Visual Feedback - Flash Animation
- ✅ Shows white flash animation on capture via `createCaptureFlashEffect()`
- ✅ Animation duration: 300ms

### Requirement 11.9: Visual Feedback - Success Message
- ✅ Displays success message with file size
- ✅ Displays error messages for failures
- ✅ Shows throttle timer when capture is throttled

## Throttling

The module enforces a minimum time between captures to prevent abuse:

- Default: 2000ms (2 seconds)
- Configurable via `throttleMs` option
- Displays countdown timer when throttled
- Emits `onThrottled` event with remaining time

## Image Compression

Images are automatically compressed to meet size constraints:

1. If under `maxSizeBytes`, no compression needed
2. Iteratively reduce quality from 0.85 to 0.2
3. If still too large, reduce dimensions by 10% increments
4. Maintains text legibility (min 10pt font)

## WebSocket Integration

When `autoSendToBackend` is enabled, captured images are automatically sent via WebSocket:

```typescript
// Message format
{
  type: 'image_capture',
  payload: {
    image: 'base64-encoded-string',
    format: 'image/jpeg',
    size: 245678,  // bytes
    timestamp: 1234567890
  }
}
```

## Multi-Monitor Support

### Electron
- Uses `desktopCapturer.getSources({ types: ['screen'] })`
- Captures primary monitor by default
- Supports multiple monitors

### Web API
- Uses `navigator.mediaDevices.getDisplayMedia()`
- User selects which screen/window to capture
- Browser handles multi-monitor selection

## Browser Compatibility

- **Chrome/Edge:** ✅ Full support via `getDisplayMedia()`
- **Firefox:** ✅ Full support
- **Safari:** ✅ Supported (requires user permission)
- **Electron:** ✅ Full support via `desktopCapturer`

## Testing

Run tests:

```bash
npm test -- screen-capture.test.ts
```

**Test Coverage:**
- ✅ 20 tests passing
- ✅ Throttling logic
- ✅ Event emission
- ✅ Image compression
- ✅ Configuration options
- ✅ Error handling
- ✅ Flash effect
- ✅ Multi-monitor detection

## Example Implementation

See `screen-capture-button.example.tsx` for complete example implementations:

1. **ScreenCaptureButton** - Full-featured button with all feedback
2. **SimpleScreenCaptureButton** - Minimal implementation
3. **RegionCaptureButton** - Region capture example

## Error Handling

The module handles the following errors gracefully:

- **Permission denied** - User declines screen share permission
- **Throttled** - Capture attempted too soon after previous capture
- **Already capturing** - Concurrent capture attempt
- **No screen sources** - No screens available (Electron)
- **API failure** - Browser API failure

## Performance

- **Capture time:** <1 second (requirement 3.1)
- **Compression:** Iterative, maintains quality
- **Memory:** Minimal, images held in memory briefly
- **Throttle check:** Every 100ms via interval

## Future Enhancements

- [ ] Custom region selection UI
- [ ] Screenshot annotations
- [ ] Multiple image formats (WebP, PNG)
- [ ] Clipboard integration
- [ ] Download captured images
- [ ] Capture history

## License

Part of the Multimodal AI Tutor project.
