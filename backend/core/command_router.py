"""Extensible tool registry, intent router, argument validation, and confirmation manager."""

from __future__ import annotations

import datetime
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from backend.automation.applications import ApplicationLauncher, validate_url
from backend.automation.files import delete_file_safely
from backend.automation.music import MusicPlayer
from backend.automation.system_control import get_current_date_text, get_current_time_text
from backend.core.exceptions import ApplicationNotFoundError, JarvisError, MusicLibraryError
from backend.integrations.briefing import DailyBriefingService
from backend.integrations.calendar import CalendarService
from backend.integrations.email import EmailService
from backend.integrations.news import NewsService
from backend.integrations.reminders import ReminderService
from backend.integrations.weather import WeatherService
from backend.integrations.wikipedia_service import WikipediaService
from backend.memory.user_preferences import UserMemoryRepository

logger = logging.getLogger("jarvis.core.router")

ToolHandler = Callable[[dict[str, Any]], "ToolExecutionResult"]


@dataclass(frozen=True)
class ToolParameter:
    name: str
    param_type: str  # "str" | "int" | "bool"
    required: bool = True
    description: str = ""
    allowed_values: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    category: str  # "info" | "browser" | "app" | "music" | "control" | "memory" | "sensitive"
    handler: ToolHandler
    parameters: tuple[ToolParameter, ...] = ()
    requires_confirmation: bool = False
    confirmation_template: str | None = None


@dataclass(frozen=True)
class ToolExecutionResult:
    success: bool
    tool_name: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    should_exit: bool = False
    should_reset_conversation: bool = False
    should_stop_speaking: bool = False


@dataclass(frozen=True)
class PendingConfirmation:
    confirmation_id: str
    tool_name: str
    arguments: dict[str, Any]
    description: str
    created_at: datetime.datetime
    expires_at: datetime.datetime

    def is_expired(self, now: datetime.datetime | None = None) -> bool:
        current = now or datetime.datetime.now(datetime.timezone.utc)
        return current >= self.expires_at

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "confirmation_id": self.confirmation_id,
            "action": self.tool_name,
            "description": self.description,
            "arguments": self.arguments,
            "expires_at": self.expires_at.isoformat(),
        }


@dataclass(frozen=True)
class RouteDecision:
    matched: bool
    tool_name: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)


class ConfirmationStore:
    """Thread-safe store for expiring, single-use confirmation requests."""

    def __init__(self, ttl_seconds: int = 120) -> None:
        self._ttl_seconds = max(15, ttl_seconds)
        self._lock = threading.Lock()
        self._pending: dict[str, PendingConfirmation] = {}

    def create(self, tool_name: str, arguments: dict[str, Any], description: str) -> PendingConfirmation:
        now = datetime.datetime.now(datetime.timezone.utc)
        item = PendingConfirmation(
            confirmation_id=str(uuid.uuid4()),
            tool_name=tool_name,
            arguments=dict(arguments),
            description=description,
            created_at=now,
            expires_at=now + datetime.timedelta(seconds=self._ttl_seconds),
        )
        with self._lock:
            self._purge_expired_locked(now)
            self._pending[item.confirmation_id] = item
        return item

    def pop(self, confirmation_id: str) -> PendingConfirmation | None:
        now = datetime.datetime.now(datetime.timezone.utc)
        with self._lock:
            self._purge_expired_locked(now)
            item = self._pending.pop(confirmation_id, None)
            if item is None or item.is_expired(now):
                return None
            return item

    def list_pending(self) -> list[PendingConfirmation]:
        now = datetime.datetime.now(datetime.timezone.utc)
        with self._lock:
            self._purge_expired_locked(now)
            return list(self._pending.values())

    def _purge_expired_locked(self, now: datetime.datetime) -> None:
        expired = [cid for cid, item in self._pending.items() if item.is_expired(now)]
        for cid in expired:
            del self._pending[cid]


class ToolRegistry:
    """Central registry validating schemas and disallowing unknown arguments."""

    def __init__(self, *, confirmation_ttl_seconds: int = 120) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.confirmations = ConfirmationStore(ttl_seconds=confirmation_ttl_seconds)

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "category": t.category,
                "requires_confirmation": t.requires_confirmation,
                "parameters": [
                    {
                        "name": p.name,
                        "type": p.param_type,
                        "required": p.required,
                        "description": p.description,
                    }
                    for p in t.parameters
                ],
            }
            for t in sorted(self._tools.values(), key=lambda x: x.name)
        ]

    def validate_arguments(self, spec: ToolSpec, arguments: dict[str, Any]) -> dict[str, Any]:
        allowed_names = {p.name for p in spec.parameters}
        unexpected = set(arguments.keys()) - allowed_names
        if unexpected:
            raise JarvisError(
                f"Unexpected argument(s) for tool '{spec.name}': {', '.join(sorted(unexpected))}"
            )

        validated: dict[str, Any] = {}
        for param in spec.parameters:
            if param.name not in arguments or arguments[param.name] is None:
                if param.required:
                    raise JarvisError(
                        f"Missing required argument '{param.name}' for tool '{spec.name}'."
                    )
                continue

            value = arguments[param.name]
            if param.param_type == "str":
                if not isinstance(value, str) or not value.strip():
                    raise JarvisError(
                        f"Argument '{param.name}' for tool '{spec.name}' must be a non-empty string."
                    )
                value = value.strip()
            elif param.param_type == "int":
                if isinstance(value, bool) or not isinstance(value, int):
                    raise JarvisError(
                        f"Argument '{param.name}' for tool '{spec.name}' must be an integer."
                    )
            elif param.param_type == "bool":
                if not isinstance(value, bool):
                    raise JarvisError(
                        f"Argument '{param.name}' for tool '{spec.name}' must be a boolean."
                    )

            if param.allowed_values and str(value).lower() not in {
                v.lower() for v in param.allowed_values
            }:
                raise JarvisError(
                    f"Argument '{param.name}' must be one of: {', '.join(param.allowed_values)}"
                )

            validated[param.name] = value
        return validated

    def request_or_execute(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        confirmed: bool = False,
    ) -> ToolExecutionResult | PendingConfirmation:
        spec = self._tools.get(tool_name)
        if spec is None:
            return ToolExecutionResult(
                success=False,
                tool_name=tool_name,
                message=f"Unknown tool: {tool_name}",
            )

        try:
            validated = self.validate_arguments(spec, arguments or {})
        except JarvisError as exc:
            return ToolExecutionResult(
                success=False,
                tool_name=tool_name,
                message=exc.message,
            )

        if spec.requires_confirmation and not confirmed:
            template = spec.confirmation_template or f"I am about to execute '{spec.name}'. Shall I proceed?"
            try:
                description = template.format(**validated)
            except KeyError:
                description = template
            return self.confirmations.create(spec.name, validated, description)

        try:
            return spec.handler(validated)
        except JarvisError as exc:
            return ToolExecutionResult(
                success=False,
                tool_name=tool_name,
                message=exc.message,
            )
        except Exception as exc:
            logger.error("Tool '%s' raised unexpected error: %s", tool_name, exc)
            return ToolExecutionResult(
                success=False,
                tool_name=tool_name,
                message=f"An error occurred while executing '{tool_name}': {exc}",
            )

    def resolve_confirmation(self, confirmation_id: str, *, approve: bool) -> ToolExecutionResult:
        pending = self.confirmations.pop(confirmation_id)
        if pending is None:
            return ToolExecutionResult(
                success=False,
                tool_name="confirmation",
                message="That confirmation request is invalid or has expired. No action was taken.",
            )
        if not approve:
            return ToolExecutionResult(
                success=True,
                tool_name=pending.tool_name,
                message=f"Cancelled pending action '{pending.tool_name}'. No changes were made.",
                data={"cancelled": True},
            )
        result = self.request_or_execute(pending.tool_name, pending.arguments, confirmed=True)
        if isinstance(result, PendingConfirmation):  # pragma: no cover
            return ToolExecutionResult(
                success=False,
                tool_name=pending.tool_name,
                message="Confirmation resolution failed unexpectedly.",
            )
        return result


def build_default_registry(
    *,
    app_launcher: ApplicationLauncher,
    music_player: MusicPlayer,
    wikipedia_service: WikipediaService,
    email_service: EmailService | None = None,
    memory_repo: UserMemoryRepository | None = None,
    weather_service: WeatherService | None = None,
    news_service: NewsService | None = None,
    calendar_service: CalendarService | None = None,
    reminder_service: ReminderService | None = None,
    briefing_service: DailyBriefingService | None = None,
    on_clear_conversations: Callable[[], int] | None = None,
) -> ToolRegistry:
    """Register all migrated J.A.R.V.I.S. commands and guarded sensitive actions."""
    registry = ToolRegistry()
    emailer = email_service or EmailService()

    # --- Information tools ---
    registry.register(
        ToolSpec(
            name="get_time",
            description="Report the current local time.",
            category="info",
            handler=lambda _args: ToolExecutionResult(
                success=True,
                tool_name="get_time",
                message=get_current_time_text(),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="get_date",
            description="Report today's local date.",
            category="info",
            handler=lambda _args: ToolExecutionResult(
                success=True,
                tool_name="get_date",
                message=get_current_date_text(),
            ),
        )
    )

    def _wiki_handler(args: dict[str, Any]) -> ToolExecutionResult:
        res = wikipedia_service.search(args["query"])
        return ToolExecutionResult(
            success=res.success,
            tool_name="search_wikipedia",
            message=res.summary,
            data={"query": res.query, "title": res.title, "disambiguated": res.disambiguated},
        )

    registry.register(
        ToolSpec(
            name="search_wikipedia",
            description="Look up a concise summary on Wikipedia.",
            category="info",
            parameters=(ToolParameter("query", "str", True, "Topic or phrase to search"),),
            handler=_wiki_handler,
        )
    )

    # --- Browser tools ---
    def _open_url_handler(args: dict[str, Any]) -> ToolExecutionResult:
        try:
            safe_url = validate_url(args["url"])
            result = app_launcher.open_url(safe_url)
            label = args.get("label") or safe_url
            return ToolExecutionResult(
                success=result.success,
                tool_name="open_url",
                message=f"Opening {label}.",
                data={"url": safe_url},
            )
        except (ValueError, ApplicationNotFoundError) as exc:
            return ToolExecutionResult(
                success=False,
                tool_name="open_url",
                message=str(exc),
            )

    registry.register(
        ToolSpec(
            name="open_url",
            description="Open a validated http/https URL in the default browser.",
            category="browser",
            parameters=(
                ToolParameter("url", "str", True, "Target http/https URL"),
                ToolParameter("label", "str", False, "Friendly label"),
            ),
            handler=_open_url_handler,
        )
    )

    # --- Application tools ---
    def _open_app_handler(args: dict[str, Any]) -> ToolExecutionResult:
        try:
            result = app_launcher.launch(args["app_name"])
            return ToolExecutionResult(
                success=result.success,
                tool_name="open_application",
                message=result.message,
                data={"app_name": result.app_name, "target": result.target},
            )
        except ApplicationNotFoundError as exc:
            return ToolExecutionResult(
                success=False,
                tool_name="open_application",
                message=exc.message,
            )

    registry.register(
        ToolSpec(
            name="open_application",
            description="Launch a configured desktop application (e.g., Chrome, VS Code).",
            category="app",
            parameters=(ToolParameter("app_name", "str", True, "Application name or alias"),),
            handler=_open_app_handler,
        )
    )

    # --- Music tools ---
    def _play_music_handler(args: dict[str, Any]) -> ToolExecutionResult:
        try:
            result = music_player.play(args.get("track_name"))
            return ToolExecutionResult(
                success=result.success,
                tool_name="play_music",
                message=result.message,
                data={"track": result.track_name, "path": str(result.track_path)},
            )
        except MusicLibraryError as exc:
            return ToolExecutionResult(
                success=False,
                tool_name="play_music",
                message=exc.message,
            )

    registry.register(
        ToolSpec(
            name="play_music",
            description="Play a local audio track from the configured music directory.",
            category="music",
            parameters=(ToolParameter("track_name", "str", False, "Optional track name filter"),),
            handler=_play_music_handler,
        )
    )

    # --- Assistant controls ---
    registry.register(
        ToolSpec(
            name="stop_speaking",
            description="Stop active text-to-speech playback.",
            category="control",
            handler=lambda _args: ToolExecutionResult(
                success=True,
                tool_name="stop_speaking",
                message="Speech stopped.",
                should_stop_speaking=True,
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="reset_conversation",
            description="Start a new clean conversation session.",
            category="control",
            handler=lambda _args: ToolExecutionResult(
                success=True,
                tool_name="reset_conversation",
                message="Certainly. Starting a fresh conversation.",
                should_reset_conversation=True,
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="exit_assistant",
            description="Shut down the J.A.R.V.I.S. assistant gracefully.",
            category="control",
            handler=lambda _args: ToolExecutionResult(
                success=True,
                tool_name="exit_assistant",
                message="Jarvis signing off. Love you 3000.",
                should_exit=True,
            ),
        )
    )

    # --- Memory tools ---
    if memory_repo is not None:
        def _save_memory_handler(args: dict[str, Any]) -> ToolExecutionResult:
            record = memory_repo.save_memory(
                args["content"],
                memory_type=args.get("memory_type", "fact"),
            )
            return ToolExecutionResult(
                success=True,
                tool_name="save_memory",
                message=f"Very well. I will remember: {record.memory_content}",
                data={"id": record.id, "memory_content": record.memory_content},
            )

        def _list_memories_handler(_args: dict[str, Any]) -> ToolExecutionResult:
            items = memory_repo.list_memories(limit=20)
            if not items:
                return ToolExecutionResult(
                    success=True,
                    tool_name="list_memories",
                    message="I do not have any saved memories yet.",
                    data={"memories": []},
                )
            summary = "; ".join(f"{m.memory_content}" for m in items[:8])
            return ToolExecutionResult(
                success=True,
                tool_name="list_memories",
                message=f"Here is what I currently remember: {summary}.",
                data={
                    "memories": [
                        {
                            "id": m.id,
                            "memory_type": m.memory_type,
                            "memory_content": m.memory_content,
                            "importance": m.importance,
                        }
                        for m in items
                    ]
                },
            )

        def _clear_memories_handler(_args: dict[str, Any]) -> ToolExecutionResult:
            deleted = memory_repo.delete_all_memories()
            if on_clear_conversations is not None:
                on_clear_conversations()
            return ToolExecutionResult(
                success=True,
                tool_name="clear_all_memories",
                message=f"Cleared {deleted} saved memory record(s).",
                data={"deleted": deleted},
            )

        registry.register(
            ToolSpec(
                name="save_memory",
                description="Save a user-requested fact or preference to persistent memory.",
                category="memory",
                parameters=(
                    ToolParameter("content", "str", True, "Information to remember"),
                    ToolParameter("memory_type", "str", False, "Memory category"),
                ),
                handler=_save_memory_handler,
            )
        )
        registry.register(
            ToolSpec(
                name="list_memories",
                description="List what J.A.R.V.I.S. currently remembers.",
                category="memory",
                handler=_list_memories_handler,
            )
        )
        registry.register(
            ToolSpec(
                name="clear_all_memories",
                description="Delete all saved persistent memories (requires confirmation).",
                category="sensitive",
                requires_confirmation=True,
                confirmation_template="I am about to permanently delete all saved memories. Shall I proceed?",
                handler=_clear_memories_handler,
            )
        )

    # --- Sensitive / confirmation-gated tools ---
    def _delete_file_handler(args: dict[str, Any]) -> ToolExecutionResult:
        msg = delete_file_safely(args["path"])
        return ToolExecutionResult(
            success=True,
            tool_name="delete_file",
            message=msg,
            data={"path": args["path"]},
        )

    registry.register(
        ToolSpec(
            name="delete_file",
            description="Delete a specific file after explicit user confirmation.",
            category="sensitive",
            parameters=(ToolParameter("path", "str", True, "Target file path"),),
            requires_confirmation=True,
            confirmation_template="I am about to delete the file '{path}'. Shall I proceed?",
            handler=_delete_file_handler,
        )
    )

    def _send_email_handler(args: dict[str, Any]) -> ToolExecutionResult:
        res = emailer.send_email(args["recipient"], args.get("subject", ""), args["body"])
        return ToolExecutionResult(
            success=res.sent,
            tool_name="send_email",
            message=res.message,
            data={"configured": res.configured, "sent": res.sent},
        )

    registry.register(
        ToolSpec(
            name="send_email",
            description="Send an email (requires explicit user confirmation and SMTP config).",
            category="sensitive",
            parameters=(
                ToolParameter("recipient", "str", True, "Recipient email address"),
                ToolParameter("body", "str", True, "Email body text"),
                ToolParameter("subject", "str", False, "Email subject"),
            ),
            requires_confirmation=True,
            confirmation_template="I am about to send an email to '{recipient}'. Shall I proceed?",
            handler=_send_email_handler,
        )
    )

    # --- Real-time intelligence tools ---
    if weather_service is not None:
        def _weather_handler(args: dict[str, Any]) -> ToolExecutionResult:
            day_offset = int(args.get("day_offset", 0))
            report = weather_service.get_weather(args.get("city"))
            return ToolExecutionResult(
                success=report.success,
                tool_name="get_weather",
                message=report.to_speech_summary(day_offset=day_offset),
                data=report.to_dict(),
            )

        registry.register(
            ToolSpec(
                name="get_weather",
                description="Fetch live weather conditions and forecast via Open-Meteo.",
                category="info",
                parameters=(
                    ToolParameter("city", "str", False, "City name (defaults to configured city)"),
                    ToolParameter("day_offset", "int", False, "0 for today, 1 for tomorrow"),
                ),
                handler=_weather_handler,
            )
        )

    if news_service is not None:
        def _news_handler(args: dict[str, Any]) -> ToolExecutionResult:
            category = str(args.get("category", "top"))
            report = news_service.get_headlines(category, limit=5)
            return ToolExecutionResult(
                success=report.success,
                tool_name="get_news",
                message=report.to_speech_summary(max_items=4),
                data=report.to_dict(),
            )

        registry.register(
            ToolSpec(
                name="get_news",
                description="Fetch live news headlines by category.",
                category="info",
                parameters=(
                    ToolParameter("category", "str", False, "News category (top, india, maharashtra, mumbai, world, technology, ai, science, business, sports)"),
                ),
                handler=_news_handler,
            )
        )

    if calendar_service is not None:
        def _list_cal_handler(args: dict[str, Any]) -> ToolExecutionResult:
            day_offset = args.get("day_offset")
            if day_offset is not None:
                events = calendar_service.list_events_for_day(int(day_offset))
                label = "today" if int(day_offset) == 0 else "tomorrow" if int(day_offset) == 1 else f"day +{day_offset}"
            else:
                events = calendar_service.list_upcoming_events(limit=10).events or []
                label = "upcoming"
            if not events:
                return ToolExecutionResult(
                    success=True,
                    tool_name="list_calendar_events",
                    message=f"You have no {label} events on your calendar.",
                    data={"events": []},
                )
            summary = "; ".join(e.title for e in events[:5])
            return ToolExecutionResult(
                success=True,
                tool_name="list_calendar_events",
                message=f"You have {len(events)} {label} event(s): {summary}.",
                data={"events": [e.to_dict() for e in events]},
            )

        def _delete_cal_handler(args: dict[str, Any]) -> ToolExecutionResult:
            deleted = calendar_service.delete_event(int(args["event_id"]))
            return ToolExecutionResult(
                success=deleted,
                tool_name="delete_calendar_event",
                message="Calendar event deleted." if deleted else "Calendar event not found.",
                data={"deleted": deleted, "event_id": args["event_id"]},
            )

        registry.register(
            ToolSpec(
                name="list_calendar_events",
                description="List today's, tomorrow's, or upcoming calendar events.",
                category="info",
                parameters=(ToolParameter("day_offset", "int", False, "0 today, 1 tomorrow"),),
                handler=_list_cal_handler,
            )
        )
        registry.register(
            ToolSpec(
                name="delete_calendar_event",
                description="Delete a calendar event (requires confirmation).",
                category="sensitive",
                parameters=(ToolParameter("event_id", "int", True, "Event ID"),),
                requires_confirmation=True,
                confirmation_template="I am about to delete calendar event #{event_id}. Shall I proceed?",
                handler=_delete_cal_handler,
            )
        )

    if reminder_service is not None:
        def _create_rem_handler(args: dict[str, Any]) -> ToolExecutionResult:
            rem = reminder_service.create_reminder(
                title=args["title"],
                due_at=args["due_at"],
                recurrence_rule=args.get("recurrence_rule"),
            )
            when_str = reminder_service.format_due_local(rem)
            recur = f" ({rem.recurrence_rule})" if rem.recurrence_rule else ""
            return ToolExecutionResult(
                success=True,
                tool_name="create_reminder",
                message=f"Reminder set: '{rem.title}' for {when_str}{recur}.",
                data=rem.to_dict(),
            )

        def _list_rem_handler(_args: dict[str, Any]) -> ToolExecutionResult:
            items = reminder_service.list_pending()
            if not items:
                return ToolExecutionResult(
                    success=True,
                    tool_name="list_reminders",
                    message="You have no pending reminders.",
                    data={"reminders": []},
                )
            summary = "; ".join(
                f"{r.title} ({reminder_service.format_due_local(r)})" for r in items[:5]
            )
            return ToolExecutionResult(
                success=True,
                tool_name="list_reminders",
                message=f"You have {len(items)} pending reminder(s): {summary}.",
                data={"reminders": [r.to_dict() for r in items]},
            )

        def _complete_rem_handler(args: dict[str, Any]) -> ToolExecutionResult:
            match_text = args["query"].lower()
            for r in reminder_service.list_pending():
                if match_text in r.title.lower():
                    done = reminder_service.complete_reminder(r.id)
                    return ToolExecutionResult(
                        success=True,
                        tool_name="complete_reminder",
                        message=f"Marked reminder '{r.title}' as completed.",
                        data=done.to_dict() if done else {},
                    )
            return ToolExecutionResult(
                success=False,
                tool_name="complete_reminder",
                message=f"Could not find a pending reminder matching '{args['query']}'.",
            )

        def _snooze_rem_handler(args: dict[str, Any]) -> ToolExecutionResult:
            minutes = int(args.get("minutes", 15))
            items = reminder_service.list_pending()
            if not items:
                return ToolExecutionResult(
                    success=False,
                    tool_name="snooze_reminder",
                    message="There are no pending reminders to snooze.",
                )
            target = items[0]
            snoozed = reminder_service.snooze_reminder(target.id, minutes=minutes)
            return ToolExecutionResult(
                success=True,
                tool_name="snooze_reminder",
                message=f"Snoozed '{target.title}' for {minutes} minutes.",
                data=snoozed.to_dict() if snoozed else {},
            )

        registry.register(
            ToolSpec(
                name="create_reminder",
                description="Create a persistent reminder with optional recurrence.",
                category="info",
                parameters=(
                    ToolParameter("title", "str", True, "Reminder title"),
                    ToolParameter("due_at", "str", True, "Natural-language due date/time"),
                    ToolParameter("recurrence_rule", "str", False, "daily, weekly, weekdays, monthly"),
                ),
                handler=_create_rem_handler,
            )
        )
        registry.register(
            ToolSpec(
                name="list_reminders",
                description="List pending and missed reminders.",
                category="info",
                handler=_list_rem_handler,
            )
        )
        registry.register(
            ToolSpec(
                name="complete_reminder",
                description="Mark a matching pending reminder as completed.",
                category="info",
                parameters=(ToolParameter("query", "str", True, "Reminder title substring"),),
                handler=_complete_rem_handler,
            )
        )
        registry.register(
            ToolSpec(
                name="snooze_reminder",
                description="Snooze the most urgent reminder.",
                category="info",
                parameters=(ToolParameter("minutes", "int", False, "Snooze duration in minutes"),),
                handler=_snooze_rem_handler,
            )
        )

    if briefing_service is not None:
        def _briefing_handler(args: dict[str, Any]) -> ToolExecutionResult:
            brief = briefing_service.generate(city=args.get("city"))
            return ToolExecutionResult(
                success=True,
                tool_name="daily_briefing",
                message=brief.summary_text,
                data=brief.to_dict(),
            )

        registry.register(
            ToolSpec(
                name="daily_briefing",
                description="Generate a daily briefing combining weather, calendar, reminders, and news.",
                category="info",
                parameters=(ToolParameter("city", "str", False, "Optional city for weather"),),
                handler=_briefing_handler,
            )
        )

    return registry


class CommandRouter:
    """Routes natural-language commands to registered tools before falling back to the LLM."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    def route(self, text: str) -> RouteDecision:
        cleaned = " ".join((text or "").strip().lower().split())
        if not cleaned:
            return RouteDecision(matched=False)

        # Strip optional leading wake word for cleaner intent matching
        stripped = re.sub(r"^(?:hey\s+|hi\s+|hello\s+)?jarvis[\s,.:!?]*", "", cleaned).strip()
        if not stripped:
            stripped = cleaned

        # Exit / quit
        if re.search(r"\b(exit|quit|shut\s*down|sign\s*off|goodbye)\b", stripped):
            return RouteDecision(matched=True, tool_name="exit_assistant")

        # Stop speaking
        if re.search(r"\b(stop\s+speaking|stop\s+talking|be\s+quiet|silence|cancel\s+speech)\b", stripped):
            return RouteDecision(matched=True, tool_name="stop_speaking")

        # Reset conversation
        if re.search(r"\b(new\s+conversation|reset\s+conversation|start\s+over|clear\s+chat)\b", stripped):
            return RouteDecision(matched=True, tool_name="reset_conversation")

        # Memory commands
        if self.registry.get("save_memory"):
            mem_match = re.match(r"^(?:please\s+)?remember\s+(?:that\s+)?(.+)$", stripped)
            if mem_match:
                return RouteDecision(
                    matched=True,
                    tool_name="save_memory",
                    arguments={"content": mem_match.group(1).strip()},
                )
        if self.registry.get("list_memories") and re.search(
            r"\b(what\s+do\s+you\s+remember|list\s+memories|show\s+memories|my\s+memories)\b",
            stripped,
        ):
            return RouteDecision(matched=True, tool_name="list_memories")
        if self.registry.get("clear_all_memories") and re.search(
            r"\b(forget\s+everything|clear\s+all\s+memories|delete\s+all\s+memories)\b",
            stripped,
        ):
            return RouteDecision(matched=True, tool_name="clear_all_memories")

        # Sensitive file deletion (always routes through confirmation!)
        del_match = re.match(r"^(?:please\s+)?delete\s+(?:the\s+)?file\s+(.+)$", stripped)
        if del_match:
            return RouteDecision(
                matched=True,
                tool_name="delete_file",
                arguments={"path": del_match.group(1).strip().strip("\"'")},
            )

        # Daily briefing
        if self.registry.get("daily_briefing") and re.search(
            r"\b(daily\s+briefing|morning\s+briefing|my\s+briefing|give\s+me\s+(?:a|my)\s+briefing)\b",
            stripped,
        ):
            return RouteDecision(matched=True, tool_name="daily_briefing")

        # Reminders
        if self.registry.get("list_reminders") and re.search(
            r"\b(what\s+reminders|list\s+reminders|show\s+(?:my\s+)?reminders|my\s+reminders|pending\s+reminders)\b",
            stripped,
        ):
            return RouteDecision(matched=True, tool_name="list_reminders")

        if self.registry.get("snooze_reminder") and "snooze" in stripped:
            min_match = re.search(r"(\d+)\s*(?:minute|min)", stripped)
            minutes = int(min_match.group(1)) if min_match else 15
            return RouteDecision(matched=True, tool_name="snooze_reminder", arguments={"minutes": minutes})

        if self.registry.get("complete_reminder"):
            comp_match = re.search(r"\bmark\s+(?:my\s+)?(.+?)(?:\s+reminder)?\s+(?:as\s+)?(?:done|completed?)\b", stripped)
            if comp_match:
                return RouteDecision(
                    matched=True,
                    tool_name="complete_reminder",
                    arguments={"query": comp_match.group(1).strip()},
                )

        if self.registry.get("create_reminder"):
            rem_match = re.match(r"^(?:please\s+)?remind\s+me\s+(.+)$", stripped)
            if rem_match:
                body = rem_match.group(1).strip()
                recurrence = None
                if "every day" in body or "daily" in body:
                    recurrence = "daily"
                    body = re.sub(r"\b(every\s+day|daily)\b", " ", body).strip()
                elif "every weekday" in body or "weekdays" in body:
                    recurrence = "weekdays"
                    body = re.sub(r"\b(every\s+weekday|weekdays)\b", " ", body).strip()
                elif re.search(r"\bevery\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|week)\b", body):
                    recurrence = "weekly"
                elif "monthly" in body or "every month" in body:
                    recurrence = "monthly"

                time_match = re.search(
                    r"\b((?:tomorrow|today|next\s+\w+|every\s+\w+)\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm)?|"
                    r"at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?|"
                    r"in\s+\d+\s*(?:minutes?|mins?|hours?|hrs?)|"
                    r"tomorrow|every\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b",
                    body,
                )
                if time_match:
                    due_str = time_match.group(1).strip()
                    title = (body[: time_match.start()] + " " + body[time_match.end() :]).strip()
                    title = re.sub(r"^\s*to\s+", "", title).strip()
                    title = re.sub(r"\s+to\s*$", "", title).strip()
                    title = re.sub(r"\s+", " ", title).strip() or "Reminder"
                    args: dict[str, Any] = {"title": title, "due_at": due_str}
                    if recurrence:
                        args["recurrence_rule"] = recurrence
                    return RouteDecision(matched=True, tool_name="create_reminder", arguments=args)

        # Calendar queries
        if self.registry.get("list_calendar_events") and re.search(
            r"\b(calendar|meetings?|schedule|events?)\b",
            stripped,
        ):
            args = {}
            if "tomorrow" in stripped:
                args["day_offset"] = 1
            elif "today" in stripped:
                args["day_offset"] = 0
            return RouteDecision(matched=True, tool_name="list_calendar_events", arguments=args)

        # Weather
        if self.registry.get("get_weather") and re.search(r"\b(weather|temperature|forecast|rain)\b", stripped):
            args = {}
            if "tomorrow" in stripped:
                args["day_offset"] = 1
            city_match = re.search(r"\bin\s+([a-zA-Z][a-zA-Z\s]{1,30}?)(?:\s+(?:today|tomorrow|right now|now))?[?.!]*$", stripped)
            if city_match:
                args["city"] = city_match.group(1).strip()
            return RouteDecision(matched=True, tool_name="get_weather", arguments=args)

        # News
        if self.registry.get("get_news") and re.search(
            r"\b(news|headlines|latest\s+(?:tech|technology|ai|world|india|sports|business)\s+updates?|happening\s+in\s+the\s+world)\b",
            stripped,
        ):
            category = "top"
            for candidate in ("navi mumbai", "mumbai", "maharashtra", "india", "technology", "tech", "ai", "science", "business", "sports", "world"):
                if re.search(r"\b" + re.escape(candidate) + r"\b", stripped):
                    category = "technology" if candidate == "tech" else "mumbai" if candidate == "navi mumbai" else candidate
                    break
            return RouteDecision(matched=True, tool_name="get_news", arguments={"category": category})

        # Wikipedia
        if "wikipedia" in stripped:
            return RouteDecision(
                matched=True,
                tool_name="search_wikipedia",
                arguments={"query": stripped},
            )

        # Browser destinations (supports natural-language variants)
        if re.search(r"\b(youtube)\b", stripped) and re.search(
            r"\b(open|launch|go\s+to|take\s+me\s+to|watch|show|start)\b",
            stripped,
        ):
            return RouteDecision(
                matched=True,
                tool_name="open_url",
                arguments={"url": "https://www.youtube.com", "label": "YouTube"},
            )
        if re.search(r"\b(google)\b", stripped) and "chrome" not in stripped and re.search(
            r"\b(open|launch|go\s+to|take\s+me\s+to|show|start)\b",
            stripped,
        ):
            return RouteDecision(
                matched=True,
                tool_name="open_url",
                arguments={"url": "https://www.google.com", "label": "Google"},
            )

        # Desktop applications
        if re.search(r"\b(vs\s*code|v\s+s\s+code|visual\s+studio\s+code)\b", stripped) and re.search(
            r"\b(open|launch|start|run)\b",
            stripped,
        ):
            return RouteDecision(
                matched=True,
                tool_name="open_application",
                arguments={"app_name": "visual studio code"},
            )
        if re.search(r"\b(chrome|google\s+chrome)\b", stripped) and re.search(
            r"\b(open|launch|start|run)\b",
            stripped,
        ):
            return RouteDecision(
                matched=True,
                tool_name="open_application",
                arguments={"app_name": "google chrome"},
            )
        if re.search(r"\b(default\s+browser|browser)\b", stripped) and re.search(
            r"\b(open|launch|start)\b",
            stripped,
        ):
            return RouteDecision(
                matched=True,
                tool_name="open_application",
                arguments={"app_name": "default browser"},
            )

        # Music playback
        music_match = re.search(r"\bplay\s+(?:some\s+)?music(?:\s+(.+))?$", stripped)
        if music_match:
            args = {"track_name": music_match.group(1).strip()} if music_match.group(1) else {}
            return RouteDecision(matched=True, tool_name="play_music", arguments=args)

        # Time & Date (narrow enough not to hijack general LLM questions like "what time period was...")
        if re.search(
            r"\b(what(?:'s|\s+is)\s+the\s+time|what\s+time\s+is\s+it|current\s+time|tell\s+me\s+the\s+time)\b",
            stripped,
        ) or stripped == "time":
            return RouteDecision(matched=True, tool_name="get_time")
        if re.search(r"\b(what(?:'s|\s+is)\s+(?:the\s+|today's\s+)?date|current\s+date|today's\s+date|tell\s+me\s+the\s+date)\b", stripped) or stripped == "date":
            return RouteDecision(matched=True, tool_name="get_date")

        return RouteDecision(matched=False)
