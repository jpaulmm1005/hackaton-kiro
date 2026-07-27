/**
 * Example usage of WebSocketClient in a React component
 * This demonstrates how to integrate the WebSocketClient into your app
 */

'use client';

import { useEffect, useState, useRef } from 'react';
import { 
  WebSocketClient, 
  ConnectionState, 
  MessageType, 
  createWebSocketClient 
} from './websocket-client';

export function WebSocketExample() {
  const [connectionState, setConnectionState] = useState<ConnectionState>(ConnectionState.DISCONNECTED);
  const [messages, setMessages] = useState<string[]>([]);
  const [audioChunks, setAudioChunks] = useState<number>(0);
  const wsClientRef = useRef<WebSocketClient | null>(null);

  useEffect(() => {
    // Get backend URL from environment variable
    const wsUrl = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000';
    
    // Generate or retrieve session ID
    const sessionId = 'demo-session-' + Date.now();

    // Create WebSocket client with event handlers
    const client = createWebSocketClient(
      {
        baseUrl: wsUrl,
        sessionId: sessionId,
        debug: true, // Enable console logging
      },
      {
        onConnectionStateChange: (state) => {
          console.log('Connection state changed:', state);
          setConnectionState(state);
        },
        onMessage: (message) => {
          console.log('Received message:', message);
          setMessages((prev) => [...prev, JSON.stringify(message)]);
        },
        onAudioChunk: (audioData) => {
          console.log('Received audio chunk:', audioData.byteLength, 'bytes');
          setAudioChunks((prev) => prev + 1);
          
          // TODO: Play audio chunk using Web Audio API or HTMLAudioElement
          // Example: playAudioChunk(audioData);
        },
        onError: (error) => {
          console.error('WebSocket error:', error);
          setMessages((prev) => [...prev, `ERROR: ${error.message}`]);
        },
        onInfo: (info) => {
          console.log('Info:', info);
          setMessages((prev) => [...prev, `INFO: ${info.message}`]);
        },
      }
    );

    wsClientRef.current = client;

    // Connect on mount
    client.connect();

    // Cleanup on unmount
    return () => {
      client.disconnect();
    };
  }, []);

  const handleSendTestMessage = () => {
    if (wsClientRef.current && wsClientRef.current.isConnected()) {
      wsClientRef.current.sendControl('start_session');
    }
  };

  const handleChangeDomain = (domain: string) => {
    if (wsClientRef.current && wsClientRef.current.isConnected()) {
      wsClientRef.current.sendControl('change_domain', { domain });
    }
  };

  const handleSendAudio = () => {
    if (wsClientRef.current && wsClientRef.current.isConnected()) {
      // Create dummy audio data for testing
      const audioData = new ArrayBuffer(1024);
      wsClientRef.current.sendBinary(audioData);
    }
  };

  const handleSendImage = () => {
    if (wsClientRef.current && wsClientRef.current.isConnected()) {
      // Create dummy image data for testing
      const imageData = new ArrayBuffer(50 * 1024); // 50KB
      wsClientRef.current.sendBinary(imageData);
    }
  };

  const handleDisconnect = () => {
    if (wsClientRef.current) {
      wsClientRef.current.disconnect();
    }
  };

  const handleReconnect = () => {
    if (wsClientRef.current) {
      wsClientRef.current.connect();
    }
  };

  return (
    <div style={{ padding: '20px', fontFamily: 'monospace' }}>
      <h1>WebSocket Client Example</h1>
      
      <div style={{ marginBottom: '20px' }}>
        <strong>Connection State:</strong>{' '}
        <span
          style={{
            color:
              connectionState === ConnectionState.CONNECTED
                ? 'green'
                : connectionState === ConnectionState.CONNECTING
                ? 'orange'
                : 'red',
          }}
        >
          {connectionState}
        </span>
      </div>

      <div style={{ marginBottom: '20px' }}>
        <strong>Audio Chunks Received:</strong> {audioChunks}
      </div>

      <div style={{ marginBottom: '20px' }}>
        <button
          onClick={handleSendTestMessage}
          disabled={connectionState !== ConnectionState.CONNECTED}
          style={{ marginRight: '10px' }}
        >
          Send Start Session
        </button>
        
        <button
          onClick={() => handleChangeDomain('mathematics')}
          disabled={connectionState !== ConnectionState.CONNECTED}
          style={{ marginRight: '10px' }}
        >
          Change to Math Domain
        </button>
        
        <button
          onClick={handleSendAudio}
          disabled={connectionState !== ConnectionState.CONNECTED}
          style={{ marginRight: '10px' }}
        >
          Send Audio (Test)
        </button>
        
        <button
          onClick={handleSendImage}
          disabled={connectionState !== ConnectionState.CONNECTED}
          style={{ marginRight: '10px' }}
        >
          Send Image (Test)
        </button>
        
        <button
          onClick={handleDisconnect}
          disabled={connectionState === ConnectionState.DISCONNECTED}
          style={{ marginRight: '10px' }}
        >
          Disconnect
        </button>
        
        <button
          onClick={handleReconnect}
          disabled={connectionState === ConnectionState.CONNECTED}
        >
          Reconnect
        </button>
      </div>

      <div>
        <h3>Messages:</h3>
        <div
          style={{
            border: '1px solid #ccc',
            padding: '10px',
            height: '300px',
            overflowY: 'auto',
            backgroundColor: '#f5f5f5',
          }}
        >
          {messages.length === 0 ? (
            <p>No messages yet...</p>
          ) : (
            messages.map((msg, idx) => (
              <div key={idx} style={{ marginBottom: '5px', fontSize: '12px' }}>
                {msg}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
