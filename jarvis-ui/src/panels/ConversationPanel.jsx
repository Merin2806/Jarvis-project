import { useEffect, useRef, useState } from "react";
import MessageBubble from "../components/MessageBubble";

export default function ConversationPanel({
  messages,
  streamingText,
  onSend,
  onReset,
  onStopSpeaking,
  isSpeaking,
  busy,
  connected,
}) {
  const [input, setInput] = useState("");
  const [speakReplies, setSpeakReplies] = useState(false);
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy || !connected) return;
    setInput("");
    try {
      await onSend(trimmed, { speak: speakReplies, stream: true });
    } catch {
      // Error surfaced via parent banner
    }
  };

  return (
    <aside className="hud-panel conversation-panel" aria-label="Conversation">
      <div className="panel-header">
        <h2>COMMS LOG</h2>
        <div className="panel-header-actions">
          {isSpeaking && (
            <button type="button" className="hud-mini-btn danger" onClick={onStopSpeaking}>
              Stop
            </button>
          )}
          <button
            type="button"
            className="hud-mini-btn"
            onClick={onReset}
            disabled={busy || !connected}
            title="Start a new conversation"
          >
            New Chat
          </button>
        </div>
      </div>

      <div className="conversation-messages">
        {messages.length === 0 && !streamingText && (
          <p className="empty-hint">
            Type a message or click <strong>Speak</strong> to begin.
          </p>
        )}
        {messages.map((msg, idx) => (
          <MessageBubble key={`${msg.timestamp}-${idx}`} message={msg} />
        ))}
        {streamingText && (
          <MessageBubble
            message={{
              role: "assistant",
              content: streamingText,
              timestamp: new Date().toISOString(),
            }}
          />
        )}
        <div ref={bottomRef} />
      </div>

      <form className="chat-form" onSubmit={handleSubmit}>
        <label className="speak-toggle" title="Read responses aloud">
          <input
            type="checkbox"
            checked={speakReplies}
            onChange={(e) => setSpeakReplies(e.target.checked)}
          />
          <span>Voice reply</span>
        </label>
        <div className="chat-input-row">
          <input
            type="text"
            className="chat-input"
            placeholder={connected ? "Ask J.A.R.V.I.S. or issue a command..." : "Waiting for backend..."}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={busy || !connected}
          />
          <button type="submit" className="hud-send-btn" disabled={busy || !connected || !input.trim()}>
            Send
          </button>
        </div>
      </form>
    </aside>
  );
}
