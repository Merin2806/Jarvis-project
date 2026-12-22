import { useEffect, useState } from "react";
import { jarvisApi } from "../services/jarvisApi";

const NEWS_CATEGORIES = [
  "top",
  "india",
  "maharashtra",
  "mumbai",
  "world",
  "technology",
  "ai",
  "science",
  "business",
  "sports",
];

function formatLocal(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString([], {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export default function IntelligencePanel({ activeTab, connected, refreshKey }) {
  const [weather, setWeather] = useState(null);
  const [cityInput, setCityInput] = useState("");
  const [news, setNews] = useState(null);
  const [newsCategory, setNewsCategory] = useState("top");
  const [events, setEvents] = useState([]);
  const [calStatus, setCalStatus] = useState(null);
  const [eventTitle, setEventTitle] = useState("");
  const [eventTime, setEventTime] = useState("");
  const [reminders, setReminders] = useState([]);
  const [remTitle, setRemTitle] = useState("");
  const [remDue, setRemDue] = useState("");
  const [remRecur, setRemRecur] = useState("");
  const [briefing, setBriefing] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  const loadTab = async (tab, opts = {}) => {
    if (!connected) return;
    setLoading(true);
    setError(null);
    try {
      if (tab === "weather") {
        const res = await jarvisApi.getWeather(opts.city ?? cityInput, Boolean(opts.refresh));
        setWeather(res);
      } else if (tab === "news") {
        const cat = opts.category ?? newsCategory;
        const res = await jarvisApi.getNews(cat, 5, Boolean(opts.refresh));
        setNews(res);
      } else if (tab === "calendar") {
        const [list, st] = await Promise.all([jarvisApi.getCalendar(), jarvisApi.getCalendarStatus()]);
        setEvents(list.events || []);
        setCalStatus(st);
      } else if (tab === "reminders") {
        const res = await jarvisApi.getReminders();
        setReminders(res.reminders || []);
      } else if (tab === "briefing") {
        const res = await jarvisApi.getBriefing(cityInput, "technology");
        setBriefing(res);
      }
    } catch (err) {
      setError(err.message || "Failed to load data.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!connected || activeTab === "chat") return;
    loadTab(activeTab);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, connected, refreshKey]);

  const handleWeatherSubmit = (e) => {
    e.preventDefault();
    loadTab("weather", { city: cityInput.trim(), refresh: true });
  };

  const handleAddEvent = async (e) => {
    e.preventDefault();
    if (!eventTitle.trim() || !eventTime.trim()) return;
    try {
      await jarvisApi.createCalendarEvent({ title: eventTitle.trim(), start_at: eventTime.trim() });
      setEventTitle("");
      setEventTime("");
      loadTab("calendar");
    } catch (err) {
      setError(err.message);
    }
  };

  const handleDeleteEvent = async (id) => {
    if (!window.confirm("Delete this calendar event?")) return;
    try {
      await jarvisApi.deleteCalendarEvent(id);
      loadTab("calendar");
    } catch (err) {
      setError(err.message);
    }
  };

  const handleAddReminder = async (e) => {
    e.preventDefault();
    if (!remTitle.trim() || !remDue.trim()) return;
    try {
      await jarvisApi.createReminder({
        title: remTitle.trim(),
        due_at: remDue.trim(),
        recurrence_rule: remRecur || null,
      });
      setRemTitle("");
      setRemDue("");
      setRemRecur("");
      loadTab("reminders");
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="intel-body">
      {error && <p className="panel-error">{error}</p>}
      {loading && <p className="empty-hint">Fetching live data...</p>}

      {activeTab === "weather" && (
        <div className="intel-section">
          <form className="intel-inline-form" onSubmit={handleWeatherSubmit}>
            <input
              className="chat-input"
              placeholder="City (default: Mumbai)"
              value={cityInput}
              onChange={(e) => setCityInput(e.target.value)}
            />
            <button type="submit" className="hud-send-btn">Go</button>
          </form>
          {weather && !weather.success && <p className="hint-warn">{weather.error}</p>}
          {weather && weather.success && (
            <div className="intel-card">
              <div className="intel-card-title">
                {weather.city}{weather.country ? `, ${weather.country}` : ""}
              </div>
              <div className="weather-temp">{weather.temperature_c}°C</div>
              <p className="intel-meta">
                {weather.condition} · Feels like {weather.feels_like_c}°C
              </p>
              <p className="intel-meta">
                Humidity {weather.humidity_pct}% · Wind {weather.wind_kmh} km/h · Rain {weather.rain_probability_pct ?? 0}%
              </p>
              <p className="intel-timestamp">
                Updated: {formatLocal(weather.updated_at)} {weather.cached ? "(cached)" : "(live)"}
              </p>
              {weather.daily_forecast?.length > 0 && (
                <ul className="intel-mini-list">
                  {weather.daily_forecast.slice(0, 4).map((d) => (
                    <li key={d.date}>
                      <span>{d.date}</span>
                      <span>{d.condition} · {d.temp_min_c}°/{d.temp_max_c}°C</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}

      {activeTab === "news" && (
        <div className="intel-section">
          <div className="intel-inline-form">
            <select
              className="chat-input"
              value={newsCategory}
              onChange={(e) => {
                setNewsCategory(e.target.value);
                loadTab("news", { category: e.target.value });
              }}
            >
              {NEWS_CATEGORIES.map((c) => (
                <option key={c} value={c}>{c.toUpperCase()}</option>
              ))}
            </select>
            <button type="button" className="hud-mini-btn" onClick={() => loadTab("news", { refresh: true })}>
              Refresh
            </button>
          </div>
          {news && !news.success && <p className="hint-warn">{news.error}</p>}
          {news && news.success && (
            <>
              <p className="intel-timestamp">
                {news.provider.toUpperCase()} · Updated {formatLocal(news.updated_at)} {news.cached ? "(cached)" : "(live)"}
              </p>
              <ul className="intel-card-list">
                {news.articles.map((a, i) => (
                  <li key={`${a.url}-${i}`} className="intel-card">
                    <a href={a.url} target="_blank" rel="noreferrer" className="news-link">
                      {a.headline}
                    </a>
                    <p className="intel-meta">{a.source} · {a.published_at}</p>
                    {a.summary && <p className="intel-summary">{a.summary}</p>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}

      {activeTab === "calendar" && (
        <div className="intel-section">
          {calStatus && (
            <p className="intel-timestamp">
              Local active · Google OAuth: {calStatus.google?.connected ? "Connected" : "Not connected"}
            </p>
          )}
          <form className="intel-stack-form" onSubmit={handleAddEvent}>
            <input className="chat-input" placeholder="Event title" value={eventTitle} onChange={(e) => setEventTitle(e.target.value)} />
            <input className="chat-input" placeholder="e.g. tomorrow at 10 AM" value={eventTime} onChange={(e) => setEventTime(e.target.value)} />
            <button type="submit" className="hud-send-btn">Add Event</button>
          </form>
          {events.length === 0 ? (
            <p className="empty-hint">No calendar events scheduled.</p>
          ) : (
            <ul className="intel-card-list">
              {events.map((ev) => (
                <li key={ev.id} className="intel-card row-between">
                  <div>
                    <div className="intel-card-title">{ev.title}</div>
                    <p className="intel-meta">{formatLocal(ev.start_at)}</p>
                  </div>
                  <button type="button" className="hud-mini-btn danger" onClick={() => handleDeleteEvent(ev.id)}>
                    Delete
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {activeTab === "reminders" && (
        <div className="intel-section">
          <form className="intel-stack-form" onSubmit={handleAddReminder}>
            <input className="chat-input" placeholder="Reminder title" value={remTitle} onChange={(e) => setRemTitle(e.target.value)} />
            <div className="intel-inline-form">
              <input className="chat-input" placeholder="e.g. at 8 PM or in 20 min" value={remDue} onChange={(e) => setRemDue(e.target.value)} />
              <select className="chat-input" value={remRecur} onChange={(e) => setRemRecur(e.target.value)}>
                <option value="">Once</option>
                <option value="daily">Daily</option>
                <option value="weekdays">Weekdays</option>
                <option value="weekly">Weekly</option>
                <option value="monthly">Monthly</option>
              </select>
            </div>
            <button type="submit" className="hud-send-btn">Add Reminder</button>
          </form>
          {reminders.length === 0 ? (
            <p className="empty-hint">No reminders yet.</p>
          ) : (
            <ul className="intel-card-list">
              {reminders.map((r) => (
                <li key={r.id} className="intel-card">
                  <div className="intel-card-title">
                    {r.title} <span className={`rem-badge status-${r.status}`}>{r.status}</span>
                  </div>
                  <p className="intel-meta">
                    {formatLocal(r.due_at)}{r.recurrence_rule ? ` · ${r.recurrence_rule}` : ""}
                  </p>
                  <div className="rem-actions">
                    {r.status !== "completed" && (
                      <>
                        <button type="button" className="hud-mini-btn" onClick={() => jarvisApi.completeReminder(r.id).then(() => loadTab("reminders"))}>
                          Complete
                        </button>
                        <button type="button" className="hud-mini-btn" onClick={() => jarvisApi.snoozeReminder(r.id, 15).then(() => loadTab("reminders"))}>
                          Snooze 15m
                        </button>
                      </>
                    )}
                    <button type="button" className="hud-mini-btn danger" onClick={() => jarvisApi.deleteReminder(r.id).then(() => loadTab("reminders"))}>
                      Delete
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {activeTab === "briefing" && (
        <div className="intel-section">
          <button type="button" className="hud-send-btn" onClick={() => loadTab("briefing")}>
            Refresh Briefing
          </button>
          {briefing && (
            <div className="intel-card">
              <div className="intel-card-title">Daily Briefing</div>
              <p className="intel-summary">{briefing.summary_text}</p>
              {briefing.unavailable_sections?.length > 0 && (
                <p className="hint-warn">
                  Unavailable: {briefing.unavailable_sections.join(", ")}
                </p>
              )}
              <p className="intel-timestamp">Generated {formatLocal(briefing.generated_at)}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
