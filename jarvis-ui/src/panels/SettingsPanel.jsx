import { useEffect, useState } from "react";
import { jarvisApi } from "../services/jarvisApi";

export default function SettingsPanel({ open, onClose, onSave, busy }) {
  const [settings, setSettings] = useState(null);
  const [voices, setVoices] = useState([]);
  const [mics, setMics] = useState([]);
  const [languages, setLanguages] = useState([]);
  const [memories, setMemories] = useState([]);
  const [wakeWordInfo, setWakeWordInfo] = useState(null);
  const [llmInfo, setLlmInfo] = useState(null);
  const [loadError, setLoadError] = useState(null);

  useEffect(() => {
    if (!open) return;
    let active = true;

    Promise.all([
      jarvisApi.getSettings(),
      jarvisApi.getVoices(),
      jarvisApi.getMicrophones(),
      jarvisApi.getLanguages(),
      jarvisApi.getMemories(),
      jarvisApi.getStatus(),
      jarvisApi.getLlmStatus(),
    ])
      .then(([cfg, vRes, mRes, lRes, memRes, stRes, llmRes]) => {
        if (!active) return;
        setLoadError(null);
        setSettings(cfg);
        setVoices(vRes.voices || []);
        setMics(mRes.microphones || []);
        setLanguages(lRes.languages || []);
        setMemories(memRes.memories || []);
        setWakeWordInfo(stRes.wake_word || null);
        setLlmInfo(llmRes);
      })
      .catch((err) => {
        if (!active) return;
        setLoadError(err.message || "Unable to load settings from backend.");
      });

    return () => {
      active = false;
    };
  }, [open]);

  if (!open) return null;

  const updateField = (key, value) => {
    setSettings((prev) => ({ ...prev, [key]: value }));
  };

  const handleSave = async (e) => {
    e.preventDefault();
    if (!settings) return;
    const payload = {
      tts_rate: Number(settings.tts_rate),
      tts_volume: Number(settings.tts_volume),
      tts_voice: settings.tts_voice || "",
      stt_mode: settings.stt_mode || "auto",
      offline_stt_provider: settings.offline_stt_provider || "faster-whisper",
      whisper_model: settings.whisper_model || "base",
      stt_language: settings.stt_language,
      mic_index: settings.mic_index === "" || settings.mic_index === null ? null : Number(settings.mic_index),
      wake_word_enabled: Boolean(settings.wake_word_enabled),
      wake_word: settings.wake_word,
      wake_word_threshold: Number(settings.wake_word_threshold ?? 0.5),
      wake_word_timeout: Number(settings.wake_word_timeout ?? 8),
      llm_provider: settings.llm_provider,
      memory_enabled: Boolean(settings.memory_enabled),
      weather_default_city: settings.weather_default_city || "Mumbai",
      desktop_notifications_enabled: Boolean(settings.desktop_notifications_enabled),
      voice_notifications_enabled: Boolean(settings.voice_notifications_enabled),
    };
    await onSave(payload);
    onClose();
  };

  const handleDeleteMemory = async (id) => {
    try {
      await jarvisApi.deleteMemory(id);
      setMemories((prev) => prev.filter((m) => m.id !== id));
    } catch (err) {
      setLoadError(err.message);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Settings">
      <div className="hud-panel settings-modal">
        <div className="panel-header">
          <h2>SYSTEM CONFIGURATION</h2>
          <button type="button" className="hud-mini-btn" onClick={onClose}>
            Close
          </button>
        </div>

        {loadError && <p className="panel-error">{loadError}</p>}

        {!settings ? (
          <p className="empty-hint">Loading backend configuration...</p>
        ) : (
          <form className="settings-form" onSubmit={handleSave}>
            <div className="settings-grid">
              <label>
                <span>AI Provider</span>
                <select
                  value={settings.llm_provider}
                  onChange={(e) => updateField("llm_provider", e.target.value)}
                >
                  <option value="gemini">Gemini ({settings.gemini_model})</option>
                  <option value="ollama">Ollama ({settings.ollama_model})</option>
                  <option value="none">Disabled (Commands Only)</option>
                </select>
                {llmInfo && (
                  <small className={llmInfo.available ? "hint-ok" : "hint-warn"}>
                    {llmInfo.message}
                  </small>
                )}
              </label>

              <label>
                <span>Recognition Language</span>
                <select
                  value={settings.stt_language}
                  onChange={(e) => updateField("stt_language", e.target.value)}
                >
                  {languages.map((lang) => (
                    <option key={lang.code} value={lang.code}>
                      {lang.label} ({lang.code})
                    </option>
                  ))}
                </select>
              </label>

              <label>
                <span>Voice</span>
                <select
                  value={settings.tts_voice || ""}
                  onChange={(e) => updateField("tts_voice", e.target.value)}
                >
                  <option value="">Automatic (British Male / English)</option>
                  {voices.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                <span>Microphone</span>
                <select
                  value={settings.mic_index ?? ""}
                  onChange={(e) => updateField("mic_index", e.target.value)}
                >
                  <option value="">System Default</option>
                  {mics.map((m) => (
                    <option key={m.index} value={m.index}>
                      {m.name} (#{m.index})
                    </option>
                  ))}
                </select>
              </label>

              <label>
                <span>Speech Rate: {settings.tts_rate} WPM</span>
                <input
                  type="range"
                  min="90"
                  max="260"
                  value={settings.tts_rate}
                  onChange={(e) => updateField("tts_rate", e.target.value)}
                />
              </label>

              <label>
                <span>STT Mode</span>
                <select
                  value={settings.stt_mode || "auto"}
                  onChange={(e) => updateField("stt_mode", e.target.value)}
                >
                  <option value="auto">Auto (Online → Offline fallback)</option>
                  <option value="online">Online Only (Google)</option>
                  <option value="offline">Offline Only (Local Whisper)</option>
                </select>
                {settings.stt_status && (
                  <small className={settings.stt_status.offline_ready ? "hint-ok" : "hint-warn"}>
                    Offline: {settings.stt_status.offline?.message}
                  </small>
                )}
              </label>

              <label>
                <span>Offline STT Engine</span>
                <select
                  value={settings.offline_stt_provider || "faster-whisper"}
                  onChange={(e) => updateField("offline_stt_provider", e.target.value)}
                >
                  <option value="faster-whisper">faster-whisper</option>
                  <option value="openai-whisper">openai-whisper (local cache)</option>
                </select>
              </label>

              <label>
                <span>Whisper Model Size</span>
                <select
                  value={settings.whisper_model || "base"}
                  onChange={(e) => updateField("whisper_model", e.target.value)}
                >
                  <option value="tiny">tiny (fastest)</option>
                  <option value="base">base (balanced)</option>
                  <option value="small">small (higher accuracy)</option>
                  <option value="medium">medium (heaviest)</option>
                </select>
              </label>

              <label>
                <span>Default Weather City</span>
                <input
                  type="text"
                  className="chat-input"
                  value={settings.weather_default_city || "Mumbai"}
                  onChange={(e) => updateField("weather_default_city", e.target.value)}
                />
              </label>

              <label>
                <span>Wake-Word Threshold: {Number(settings.wake_word_threshold ?? 0.5).toFixed(2)}</span>
                <input
                  type="range"
                  min="0.1"
                  max="0.95"
                  step="0.05"
                  value={settings.wake_word_threshold ?? 0.5}
                  onChange={(e) => updateField("wake_word_threshold", e.target.value)}
                />
              </label>

              <label>
                <span>Volume: {Math.round(Number(settings.tts_volume) * 100)}%</span>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  value={settings.tts_volume}
                  onChange={(e) => updateField("tts_volume", e.target.value)}
                />
              </label>
            </div>

            <div className="settings-toggles">
              <label className="inline-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(settings.wake_word_enabled)}
                  onChange={(e) => updateField("wake_word_enabled", e.target.checked)}
                />
                <span>Enable Wake Word (&ldquo;{settings.wake_word}&rdquo;)</span>
              </label>
              {wakeWordInfo && !wakeWordInfo.available && (
                <small className="hint-warn">{wakeWordInfo.message}</small>
              )}

              <label className="inline-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(settings.memory_enabled)}
                  onChange={(e) => updateField("memory_enabled", e.target.checked)}
                />
                <span>Enable Persistent SQLite Memory</span>
              </label>

              <label className="inline-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(settings.desktop_notifications_enabled)}
                  onChange={(e) => updateField("desktop_notifications_enabled", e.target.checked)}
                />
                <span>Enable Desktop Notifications</span>
              </label>

              <label className="inline-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(settings.voice_notifications_enabled)}
                  onChange={(e) => updateField("voice_notifications_enabled", e.target.checked)}
                />
                <span>Enable Voice Reminder Alerts</span>
              </label>
            </div>

            <div className="memories-section">
              <h3>SAVED MEMORIES ({memories.length})</h3>
              {memories.length === 0 ? (
                <p className="empty-hint">No saved memories yet.</p>
              ) : (
                <ul className="memory-list">
                  {memories.map((m) => (
                    <li key={m.id}>
                      <span>{m.memory_content}</span>
                      <button
                        type="button"
                        className="hud-mini-btn danger"
                        onClick={() => handleDeleteMemory(m.id)}
                      >
                        Forget
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="modal-actions">
              <button type="button" className="hud-mini-btn" onClick={onClose}>
                Cancel
              </button>
              <button type="submit" className="hud-send-btn" disabled={busy}>
                Save Settings
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
