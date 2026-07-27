/**
 * Tests for the main page with "Show This" button integration
 * Requirements: 11.2, 11.3, 11.8
 */

import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import Home from './page';

// Mock the screen capture hook
jest.mock('@/lib/use-screen-capture', () => ({
  useScreenCapture: jest.fn(),
}));

// Mock WebSocket client
jest.mock('@/lib/websocket-client', () => ({
  ConnectionState: {
    CONNECTING: 'connecting',
    CONNECTED: 'connected',
    DISCONNECTED: 'disconnected',
    RECONNECTING: 'reconnecting',
  },
  createWebSocketClient: jest.fn(),
}));

describe('Home Page - Screen Capture Integration', () => {
  beforeEach(() => {
    jest.clearAllMocks();

    // Restore default implementations. clearAllMocks() only clears call data,
    // so without this a mockReturnValue set by one test leaks into the next.
    const { useScreenCapture } = require('@/lib/use-screen-capture');
    useScreenCapture.mockReturnValue({
      state: {
        isCapturing: false,
        lastCapture: null,
        error: null,
        throttleRemaining: 0,
        canCapture: true,
      },
      captureScreen: jest.fn(),
      captureRegion: jest.fn(),
      clearError: jest.fn(),
    });

    // The connected client reports its state through the callback, which is what
    // drives `connectionState` in the page and therefore the button's disabled state.
    const { createWebSocketClient } = require('@/lib/websocket-client');
    createWebSocketClient.mockImplementation((config: unknown, callbacks: any) => ({
      connect: jest.fn(() => callbacks?.onConnectionStateChange?.('connected')),
      disconnect: jest.fn(),
      sendMessage: jest.fn(),
      isConnected: jest.fn(() => true),
      getState: jest.fn(() => 'connected'),
    }));
  });

  it('renders the "Show This" button', () => {
    render(<Home />);
    
    const button = screen.getByRole('button', { name: /capture screen and send to ai tutor/i });
    expect(button).toBeInTheDocument();
    expect(button).toHaveTextContent('Show This');
  });

  it('displays page title and description', () => {
    render(<Home />);
    
    expect(screen.getByText('Multimodal AI Tutor')).toBeInTheDocument();
    expect(screen.getByText(/Capture your screen and get AI-powered tutoring assistance/i)).toBeInTheDocument();
  });

  it('shows connection status indicator', () => {
    render(<Home />);
    
    // Should show some connection status
    expect(screen.getByText(/Connected|Connecting|Disconnected/i)).toBeInTheDocument();
  });

  it('button is disabled when not connected', async () => {
    const { useScreenCapture } = require('@/lib/use-screen-capture');
    const { createWebSocketClient, ConnectionState } = require('@/lib/websocket-client');
    
    // Mock disconnected state
    createWebSocketClient.mockReturnValue({
      connect: jest.fn(),
      disconnect: jest.fn(),
      sendMessage: jest.fn(),
      isConnected: jest.fn(() => false),
      getState: jest.fn(() => ConnectionState.DISCONNECTED),
    });

    const { rerender } = render(<Home />);
    
    // Wait for state update
    await waitFor(() => {
      const button = screen.getByRole('button', { name: /capture screen and send to ai tutor/i });
      expect(button).toBeDisabled();
    });
  });

  it('calls captureScreen when button is clicked', async () => {
    const mockCaptureScreen = jest.fn();
    const { useScreenCapture } = require('@/lib/use-screen-capture');
    
    useScreenCapture.mockReturnValue({
      state: {
        isCapturing: false,
        lastCapture: null,
        error: null,
        throttleRemaining: 0,
        canCapture: true,
      },
      captureScreen: mockCaptureScreen,
      captureRegion: jest.fn(),
      clearError: jest.fn(),
    });

    render(<Home />);
    
    const button = screen.getByRole('button', { name: /capture screen and send to ai tutor/i });
    fireEvent.click(button);

    await waitFor(() => {
      expect(mockCaptureScreen).toHaveBeenCalledTimes(1);
    });
  });

  it('shows capturing state with spinner', () => {
    const { useScreenCapture } = require('@/lib/use-screen-capture');
    
    useScreenCapture.mockReturnValue({
      state: {
        isCapturing: true,
        lastCapture: null,
        error: null,
        throttleRemaining: 0,
        canCapture: false,
      },
      captureScreen: jest.fn(),
      captureRegion: jest.fn(),
      clearError: jest.fn(),
    });

    render(<Home />);
    
    const button = screen.getByRole('button', { name: /capture screen and send to ai tutor/i });
    expect(button).toHaveTextContent('Capturing...');
    expect(button).toBeDisabled();
  });

  it('displays success message after successful capture', () => {
    const { useScreenCapture } = require('@/lib/use-screen-capture');
    
    useScreenCapture.mockReturnValue({
      state: {
        isCapturing: false,
        lastCapture: {
          blob: new Blob(),
          width: 1920,
          height: 1080,
          format: 'image/jpeg',
          sizeBytes: 150000,
          timestamp: Date.now(),
        },
        error: null,
        throttleRemaining: 0,
        canCapture: true,
      },
      captureScreen: jest.fn(),
      captureRegion: jest.fn(),
      clearError: jest.fn(),
    });

    render(<Home />);
    
    expect(screen.getByText(/Screen captured successfully/i)).toBeInTheDocument();
    expect(screen.getByText(/146KB/)).toBeInTheDocument(); // 150000 / 1024 ≈ 146
  });

  it('displays error message when capture fails', () => {
    const mockClearError = jest.fn();
    const { useScreenCapture } = require('@/lib/use-screen-capture');
    
    useScreenCapture.mockReturnValue({
      state: {
        isCapturing: false,
        lastCapture: null,
        error: 'Screen capture permission denied',
        throttleRemaining: 0,
        canCapture: true,
      },
      captureScreen: jest.fn(),
      captureRegion: jest.fn(),
      clearError: mockClearError,
    });

    render(<Home />);
    
    expect(screen.getByText('Screen capture permission denied')).toBeInTheDocument();
    
    const dismissButton = screen.getByText('Dismiss');
    fireEvent.click(dismissButton);
    
    expect(mockClearError).toHaveBeenCalledTimes(1);
  });

  it('shows throttle timer when capture is throttled', () => {
    const { useScreenCapture } = require('@/lib/use-screen-capture');
    
    useScreenCapture.mockReturnValue({
      state: {
        isCapturing: false,
        lastCapture: null,
        error: null,
        throttleRemaining: 1500, // 1.5 seconds
        canCapture: false,
      },
      captureScreen: jest.fn(),
      captureRegion: jest.fn(),
      clearError: jest.fn(),
    });

    render(<Home />);
    
    expect(screen.getByText(/Wait 2s before next capture/i)).toBeInTheDocument();
  });

  it('displays session ID', () => {
    render(<Home />);
    
    expect(screen.getByText(/Session ID:/i)).toBeInTheDocument();
  });
});
