"""Daily Briefing service combining greeting, weather, calendar, reminders, and news."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.core.personality import get_greeting
from backend.integrations.base import utc_now_iso
from backend.integrations.calendar import CalendarService
from backend.integrations.news import NewsService
from backend.integrations.reminders import ReminderService
from backend.integrations.weather import WeatherService


@dataclass(frozen=True)
class DailyBriefing:
    greeting: str
    summary_text: str
    weather: dict[str, Any] | None = None
    calendar: dict[str, Any] | None = None
    reminders: dict[str, Any] | None = None
    news: dict[str, Any] | None = None
    unavailable_sections: list[str] = field(default_factory=list)
    generated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "greeting": self.greeting,
            "summary_text": self.summary_text,
            "weather": self.weather,
            "calendar": self.calendar,
            "reminders": self.reminders,
            "news": self.news,
            "unavailable_sections": self.unavailable_sections,
            "generated_at": self.generated_at,
        }


class DailyBriefingService:
    """Composes an honest, fault-tolerant daily briefing from live integrations."""

    def __init__(
        self,
        *,
        weather_service: WeatherService,
        news_service: NewsService,
        calendar_service: CalendarService,
        reminder_service: ReminderService,
    ) -> None:
        self._weather = weather_service
        self._news = news_service
        self._calendar = calendar_service
        self._reminders = reminder_service

    def generate(
        self,
        *,
        city: str | None = None,
        news_category: str = "technology",
        user_name: str | None = None,
        include_weather: bool = True,
        include_calendar: bool = True,
        include_reminders: bool = True,
        include_news: bool = True,
    ) -> DailyBriefing:
        greeting = get_greeting(user_name=user_name)
        parts = [greeting, "Here is your briefing for today."]
        unavailable: list[str] = []

        weather_data: dict[str, Any] | None = None
        if include_weather:
            report = self._weather.get_weather(city)
            weather_data = report.to_dict()
            if report.success:
                parts.append(report.to_speech_summary())
            else:
                unavailable.append("weather")
                parts.append("Weather information could not be retrieved right now.")

        calendar_data: dict[str, Any] | None = None
        if include_calendar:
            events = self._calendar.list_events_for_day(0)
            calendar_data = {"count": len(events), "events": [e.to_dict() for e in events]}
            if events:
                titles = ", ".join(e.title for e in events[:3])
                parts.append(f"You have {len(events)} scheduled event(s) today: {titles}.")
            else:
                parts.append("You have no scheduled events on your calendar today.")

        reminders_data: dict[str, Any] | None = None
        if include_reminders:
            pending = self._reminders.list_pending()
            missed = [r for r in pending if r.status == "missed"]
            reminders_data = {
                "count": len(pending),
                "missed_count": len(missed),
                "reminders": [r.to_dict() for r in pending[:5]],
            }
            if pending:
                msg = f"You have {len(pending)} pending reminder(s)"
                if missed:
                    msg += f", including {len(missed)} missed"
                parts.append(msg + ".")
            else:
                parts.append("You have no pending reminders.")

        news_data: dict[str, Any] | None = None
        if include_news:
            news_report = self._news.get_headlines(news_category, limit=3)
            news_data = news_report.to_dict()
            if news_report.success and news_report.articles:
                parts.append(news_report.to_speech_summary(max_items=3))
            else:
                unavailable.append("news")
                parts.append(f"Live {news_category} news could not be retrieved right now.")

        return DailyBriefing(
            greeting=greeting,
            summary_text=" ".join(parts),
            weather=weather_data,
            calendar=calendar_data,
            reminders=reminders_data,
            news=news_data,
            unavailable_sections=unavailable,
        )
