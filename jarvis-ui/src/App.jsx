import { useCallback, useEffect, useState } from "react";
import JarvisCircle from "./components/JarvisCircle";
import StatusIndicator from "./components/StatusIndicator";
import MicrophoneIndicator from "./components/MicrophoneIndicator";
import ConversationPanel from "./panels/ConversationPanel";
import SettingsPanel from "./panels/SettingsPanel";
import ConfirmationPanel from "./panels/ConfirmationPanel";
import { useJarvisEvents } from "./hooks/useJarvisEvents";
import { useJarvisApi } from "./hooks/useJarvisApi";
import { jarvisApi } from "./services/jarvisApi";
import "./App.css";

function App() {
  const [messages, setMessages] = useState([]);
  const [streamingText, setStreamingText] = useState("");
  const [micStatus, setMicStatus] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const handleMessageEvent = useCallback((msg) => {
    setStreamingText("");
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (last && last.role === msg.role && last.content === msg.content) {
        return prev;
      }
      return [...prev, msg];
    });
  }, []);

  const handleStreamChunk = useCallback((chunk) => {
    setStreamingText((prev) => prev + chunk);
  }, []);

  const {
    connected,
    assistantState,
    statusMessage,
    userQuery,
    pendingConfirmation,
    clearPendingConfirmation,
    lastError,
  } = useJarvisEvents({
    onMessage: handleMessageEvent,
    onStreamChunk: handleStreamChunk,
  });

  const api = useJarvisApi();

  useEffect(() => {
    if (!connected) return;
    let active = true;

    Promise.all([jarvisApi.getActiveConversation(), jarvisApi.getStatus()])
      .then(([conv, status]) => {
        if (!active) return;
        setMessages(
          (conv.messages || []).map((m) => ({
            role: m.role,
            content: m.content,
            timestamp: m.timestamp,
          }))
        );
        setMicStatus(status.microphone || null);
      })
      .catch(() => {
        // Handled via offline indicator
      });

    return () => {
      active = false;
    };
  }, [connected]);

  const handleReset = async () => {
    await api.resetConversation();
    setMessages([]);
    setStreamingText("");
  };

  const handleConfirm = async (id) => {
    await api.resolveConfirmation(id, true, false);
    clearPendingConfirmation();
  };

  const handleCancel = async (id) => {
    await api.resolveConfirmation(id, false, false);
    clearPendingConfirmation();
  };

  const handleSaveSettings = async (updates) => {
    await api.updateSettings(updates);
    const refreshed = await jarvisApi.getStatus();
    setMicStatus(refreshed.microphone || null);
  };

  const activeError = api.error || lastError;
  const effectiveState = connected ? assistantState : "offline";

  return (
    <div className="jarvis-app">
      <div className="nebula" />
      <div className="stars" />

      <header className="hud-topbar">
        <div className="brand-block">
          <span className="brand-title">J.A.R.V.I.S.</span>
          <span className="brand-subtitle">COMMAND INTERFACE</span>
        </div>

        <div className="topbar-controls">
          <StatusIndicator state={assistantState} connected={connected} />
          <MicrophoneIndicator
            micStatus={micStatus}
            assistantState={effectiveState}
            onListen={api.triggerListen}
            onStopSpeaking={api.stopSpeaking}
            disabled={api.busy || !connected}
          />
          <button
            type="button"
            className="hud-action-btn"
            onClick={() => setSettingsOpen(true)}
            disabled={!connected}
          >
            Settings
          </button>
        </div>
      </header>

      {activeError && (
        <div className="hud-error-banner" role="alert">
          <span>{activeError}</span>
          {api.error && (
            <button type="button" className="hud-mini-btn" onClick={api.clearError}>
              Dismiss
            </button>
          )}
        </div>
      )}

      <main className="hud-workspace">
        <section className="hud-reactor-column">
          <JarvisCircle
            state={effectiveState}
            statusMessage={statusMessage}
            userQuery={userQuery}
          />
        </section>

        <ConversationPanel
          messages={messages}
          streamingText={streamingText}
          onSend={api.sendMessage}
          onReset={handleReset}
          onStopSpeaking={api.stopSpeaking}
          isSpeaking={effectiveState === "speaking"}
          busy={api.busy}
          connected={connected}
        />
      </main>

      <SettingsPanel
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSave={handleSaveSettings}
        busy={api.busy}
      />

      <ConfirmationPanel
        pending={pendingConfirmation}
        onConfirm={handleConfirm}
        onCancel={handleCancel}
        busy={api.busy}
      />
    </div>
  );
}

export default App;
