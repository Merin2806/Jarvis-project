import { useCallback, useState } from "react";
import { jarvisApi } from "../services/jarvisApi";

export function useJarvisApi() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const run = useCallback(async (fn) => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (err) {
      setError(err.message || "Backend request failed.");
      throw err;
    } finally {
      setBusy(false);
    }
  }, []);

  return {
    busy,
    error,
    clearError: () => setError(null),
    sendMessage: useCallback(
      (text, opts) => run(() => jarvisApi.sendMessage(text, opts)),
      [run]
    ),
    triggerListen: useCallback(() => run(() => jarvisApi.triggerListen()), [run]),
    stopSpeaking: useCallback(() => run(() => jarvisApi.stopSpeaking()), [run]),
    resetConversation: useCallback(
      () => run(() => jarvisApi.resetConversation()),
      [run]
    ),
    resolveConfirmation: useCallback(
      (id, approve, speak = false) =>
        run(() => jarvisApi.resolveConfirmation(id, approve, speak)),
      [run]
    ),
    updateSettings: useCallback(
      (updates) => run(() => jarvisApi.updateSettings(updates)),
      [run]
    ),
    deleteMemory: useCallback(
      (id) => run(() => jarvisApi.deleteMemory(id)),
      [run]
    ),
  };
}
