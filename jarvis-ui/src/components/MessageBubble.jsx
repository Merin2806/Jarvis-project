function formatTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

export default function MessageBubble({ message }) {
  const role = message.role || "assistant";
  const label = role === "user" ? "YOU" : message.toolName ? `TOOL · ${message.toolName}` : "J.A.R.V.I.S.";

  return (
    <div className={`msg-bubble msg-${role} ${message.error ? "msg-error" : ""}`}>
      <div className="msg-meta">
        <span className="msg-role">{label}</span>
        <span className="msg-time">{formatTime(message.timestamp)}</span>
      </div>
      <div className="msg-content">{message.content}</div>
    </div>
  );
}
