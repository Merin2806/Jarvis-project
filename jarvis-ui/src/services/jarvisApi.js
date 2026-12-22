const RAW_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export const API_BASE_URL = RAW_BASE_URL.replace(/\/+$/, "");
export const SSE_EVENTS_URL = `${API_BASE_URL}/events`;

async function request(path, options = {}) {
  const url = `${API_BASE_URL}${path}`;
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json();
  }

  if (!response.ok) {
    const detail =
      (data && (data.detail || data.message || data.error)) ||
      `Request failed (${response.status})`;
    const err = new Error(detail);
    err.status = response.status;
    throw err;
  }
  return data;
}

export const jarvisApi = {
  getHealth: () => request("/api/health"),
  getStatus: () => request("/api/status"),
  sendMessage: (text, { speak = false, stream = true } = {}) =>
    request("/api/message", {
      method: "POST",
      body: JSON.stringify({ text, speak, stream }),
    }),
  triggerListen: () => request("/api/listen", { method: "POST" }),
  stopSpeaking: () => request("/api/stop", { method: "POST" }),
  resolveConfirmation: (confirmationId, approve, speak = false) =>
    request("/api/confirm", {
      method: "POST",
      body: JSON.stringify({
        confirmation_id: confirmationId,
        approve,
        speak,
      }),
    }),
  getActiveConversation: () => request("/api/conversations/active"),
  resetConversation: () =>
    request("/api/conversations/reset", { method: "POST" }),
  newConversation: (title = "New Conversation", persist = null) =>
    request("/api/conversations/new", {
      method: "POST",
      body: JSON.stringify({ title, persist }),
    }),
  getSettings: () => request("/api/settings"),
  updateSettings: (updates) =>
    request("/api/settings", {
      method: "PUT",
      body: JSON.stringify(updates),
    }),
  getVoices: () => request("/api/voices"),
  getMicrophones: () => request("/api/microphones"),
  getLanguages: () => request("/api/languages"),
  getMemories: () => request("/api/memories"),
  deleteMemory: (memoryId) =>
    request(`/api/memories/${memoryId}`, { method: "DELETE" }),
  getLlmStatus: () => request("/api/llm/status"),
};
