export default function MicrophoneIndicator({
  micStatus,
  assistantState,
  onListen,
  onStopSpeaking,
  disabled,
}) {
  const available = micStatus ? micStatus.available : false;
  const listening = assistantState === "listening";
  const speaking = assistantState === "speaking";

  return (
    <div className="hud-mic-controls">
      <button
        type="button"
        className={`hud-action-btn mic-btn ${listening ? "active" : ""} ${!available ? "unavailable" : ""}`}
        onClick={onListen}
        disabled={disabled || !available || listening}
        title={micStatus?.message || "Microphone status unavailable"}
      >
        <span className="mic-dot" />
        {listening ? "Listening..." : available ? "Speak" : "Mic Unavailable"}
      </button>

      {speaking && (
        <button
          type="button"
          className="hud-action-btn stop-btn"
          onClick={onStopSpeaking}
        >
          Stop Speech
        </button>
      )}
    </div>
  );
}
