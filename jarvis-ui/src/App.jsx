import { useCallback, useEffect, useState } from "react";
import JarvisCircle from "./components/JarvisCircle";
import StatusIndicator from "./components/StatusIndicator";
import MicrophoneIndicator from "./components/MicrophoneIndicator";
import ConversationPanel from "./panels/ConversationPanel";
import IntelligencePanel from "./panels/IntelligencePanel";
import SettingsPanel from "./panels/SettingsPanel";
import ConfirmationPanel from "./panels/ConfirmationPanel";
import { useJarvisEvents } from "./hooks/useJarvisEvents";
import { useJarvisApi } from "./hooks/useJarvisApi";
import { jarvisApi } from "./services/jarvisApi";
import "./App.css";

const SIDE_TABS = [
  { id: "chat", label: "Comms" },
  { id: "weather", label: "Weather" },
  { id: "news", label: "News" },
  { id: "calendar", label: "Calendar" },
  { id: "reminders", label: "Reminders" },
  { id: "briefing", label: "Briefing" },
];

function App() {
  const [messages, setMessages] = useState([]);
  const [streamingText, setStreamingText] = useState("");
  const [micStatus, setMicStatus] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [activeTab, setActiveTab] = useState("chat");
  const [intelRefreshKey, setIntelRefreshKey] = useState(0);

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

  const handleIntelEvent = useCallback(() => {
    setIntelRefreshKey((k) => k + 1);
  }, []);

  const {
    connected,
    assistantState,
    statusMessage,
    userQuery,
    pendingConfirmation,
    clearPendingConfirmation,
    lastError,
    notification,
    clearNotification,
    offlineActive,
  } = useJarvisEvents({
    onMessage: handleMessageEvent,
    onStreamChunk: handleStreamChunk,
    onIntelEvent: handleIntelEvent,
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
          {offlineActive && <span className="offline-chip">OFFLINE STT</span>}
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

      {notification && (
        <div className="hud-notif-banner" role="status">
          <span>
            <strong>{notification.title}:</strong> {notification.message}
          </span>
          <button type="button" className="hud-mini-btn" onClick={clearNotification}>
            Dismiss
          </button>
        </div>
      )}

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

        <div className="hud-side-column">
          <nav className="side-tab-bar" aria-label="Intelligence Panels">
            {SIDE_TABS.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`side-tab-btn ${activeTab === t.id ? "active" : ""}`}
                onClick={() => setActiveTab(t.id)}
              >
                {t.label}
              </button>
            ))}
          </nav>

          {activeTab === "chat" ? (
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
          ) : (
            <aside className="hud-panel intel-panel" aria-label={activeTab}>
              <div className="panel-header">
                <h2>{activeTab.toUpperCase()}</h2>
              </div>
              <IntelligencePanel
                activeTab={activeTab}
                connected={connected}
                refreshKey={intelRefreshKey}
              />
            </aside>
          )}
        </div>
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
