const LABELS = {
  offline: "Offline",
  idle: "Idle",
  wake_word_detected: "Wake Word Detected",
  listening: "Listening",
  transcribing: "Transcribing",
  processing: "Processing",
  thinking: "Thinking",
  tool_executing: "Executing Tool",
  speaking: "Speaking",
  interrupted: "Interrupted",
  confirmation_required: "Waiting for Confirmation",
  error: "Error",
  exit: "Signed Off",
};

export default function StatusIndicator({ state, connected }) {
  const effectiveState = connected ? state : "offline";
  const label = LABELS[effectiveState] || effectiveState;

  return (
    <div className={`hud-status-pill state-${effectiveState}`} role="status" aria-live="polite">
      <span className="hud-status-dot" />
      <span className="hud-status-label">{label}</span>
    </div>
  );
}
