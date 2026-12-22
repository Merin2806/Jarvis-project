import { useEffect, useRef, useState } from "react";
import { SSE_EVENTS_URL } from "../services/jarvisApi";

const RECONNECT_DELAY_MS = 2500;

const KNOWN_STATES = new Set([
  "idle",
  "wake_word_detected",
  "listening",
  "transcribing",
  "processing",
  "thinking",
  "speaking",
  "interrupted",
  "tool_executing",
  "confirmation_required",
  "error",
  "exit",
]);

function normalizeEvent(raw) {
  // Standardized Milestone 1.8 schema: { type, timestamp, data }
  if (raw && typeof raw.type === "string") {
    return {
      type: raw.type,
      timestamp: raw.timestamp || new Date().toISOString(),
      data: raw.data || {},
    };
  }
  // Backward compatibility with legacy { state, query, response }
  if (raw && typeof raw.state === "string") {
    return {
      type: raw.state,
      timestamp: new Date().toISOString(),
      data: raw,
    };
  }
  return null;
}

export function useJarvisEvents({ onMessage, onStreamChunk, onToolEvent, onIntelEvent } = {}) {
  const [connected, setConnected] = useState(false);
  const [assistantState, setAssistantState] = useState("idle");
  const [statusMessage, setStatusMessage] = useState("Jarvis is ready...");
  const [userQuery, setUserQuery] = useState("");
  const [pendingConfirmation, setPendingConfirmation] = useState(null);
  const [lastError, setLastError] = useState(null);
  const [notification, setNotification] = useState(null);
  const [offlineActive, setOfflineActive] = useState(false);

  const callbacksRef = useRef({ onMessage, onStreamChunk, onToolEvent, onIntelEvent });
  useEffect(() => {
    callbacksRef.current = { onMessage, onStreamChunk, onToolEvent, onIntelEvent };
  }, [onMessage, onStreamChunk, onToolEvent, onIntelEvent]);

  useEffect(() => {
    let source = null;
    let retryTimer = null;
    let unmounted = false;

    const connect = () => {
      if (unmounted) return;
      source = new EventSource(SSE_EVENTS_URL);

      source.onopen = () => {
        if (unmounted) return;
        setConnected(true);
        setLastError(null);
      };

      source.onmessage = (event) => {
        if (unmounted) return;
        let parsed = null;
        try {
          parsed = normalizeEvent(JSON.parse(event.data));
        } catch (err) {
          console.error("Failed to parse SSE event:", err);
          return;
        }
        if (!parsed) return;

        const { type, timestamp, data } = parsed;

        if (type === "message") {
          callbacksRef.current.onMessage?.({
            role: data.role || "assistant",
            content: data.content || "",
            timestamp,
            toolName: data.tool_name || null,
            error: Boolean(data.error),
          });
          return;
        }

        if (type === "stream_chunk") {
          callbacksRef.current.onStreamChunk?.(data.chunk || "");
          return;
        }

        if (type === "tool_completed") {
          setPendingConfirmation(null);
          callbacksRef.current.onToolEvent?.({
            toolName: data.tool_name,
            success: data.success,
            message: data.message,
            timestamp,
          });
          if (data.message) {
            setStatusMessage(data.message);
          }
          return;
        }

        if (type === "confirmation_required") {
          setAssistantState("confirmation_required");
          setPendingConfirmation(data);
          setStatusMessage(data.description || "Confirmation required.");
          return;
        }

        if (type === "warning") {
          setLastError(data.message || "Warning from backend.");
          return;
        }

        if (type === "stt_provider_changed") {
          setStatusMessage(data.message || `STT switched to ${data.provider}.`);
          setOfflineActive(data.mode === "offline");
          return;
        }

        if (type === "offline_mode_active") {
          setOfflineActive(Boolean(data.active));
          return;
        }

        if (type === "notification") {
          setNotification({ title: data.title, message: data.message, category: data.category, timestamp });
          return;
        }

        if (
          type === "weather_updated" ||
          type === "news_updated" ||
          type === "calendar_updated" ||
          type === "reminder_created" ||
          type === "reminder_due" ||
          type === "reminder_completed"
        ) {
          callbacksRef.current.onIntelEvent?.(type, data);
          if (type === "reminder_due") {
            setNotification({
              title: data.missed ? "Missed Reminder" : "Reminder Due",
              message: data.title || "",
              category: "reminder",
              timestamp,
            });
          }
          return;
        }

        if (KNOWN_STATES.has(type)) {
          setAssistantState(type);
        }

        if (type === "idle") {
          setStatusMessage(data.response || data.message || "Jarvis is ready...");
        } else if (type === "wake_word_detected") {
          setStatusMessage(data.message || "Wake word detected.");
        } else if (type === "listening") {
          setStatusMessage(data.message || "Listening...");
          setUserQuery("");
          setLastError(null);
        } else if (type === "transcribing") {
          setStatusMessage(data.message || "Transcribing...");
        } else if (type === "processing") {
          setUserQuery(data.query || "");
          setStatusMessage("Processing command...");
        } else if (type === "thinking") {
          if (data.query) setUserQuery(data.query);
          setStatusMessage(data.message || "Thinking...");
        } else if (type === "tool_executing") {
          setStatusMessage(`Executing ${data.tool_name || "tool"}...`);
        } else if (type === "speaking") {
          setStatusMessage(data.response || "Speaking...");
        } else if (type === "interrupted") {
          setStatusMessage("Speech interrupted.");
        } else if (type === "error") {
          const msg = data.message || "An unexpected error occurred.";
          setStatusMessage(msg);
          setLastError(msg);
        } else if (type === "exit") {
          setStatusMessage(data.response || "Jarvis signing off. Love you 3000.");
          setPendingConfirmation(null);
        }
      };

      source.onerror = () => {
        if (unmounted) return;
        setConnected(false);
        setAssistantState("offline");
        setStatusMessage("Backend disconnected — reconnecting...");
        source?.close();
        retryTimer = window.setTimeout(connect, RECONNECT_DELAY_MS);
      };
    };

    connect();

    return () => {
      unmounted = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      source?.close();
    };
  }, []);

  return {
    connected,
    assistantState,
    statusMessage,
    userQuery,
    pendingConfirmation,
    clearPendingConfirmation: () => setPendingConfirmation(null),
    lastError,
    notification,
    clearNotification: () => setNotification(null),
    offlineActive,
  };
}
