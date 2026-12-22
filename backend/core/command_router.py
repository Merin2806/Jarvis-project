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
from backend.integrations.email import EmailService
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
        if re.search(r"\b(what(?:'s|\s+is)\s+the\s+time|current\s+time|tell\s+me\s+the\s+time)\b", stripped) or stripped == "time":
            return RouteDecision(matched=True, tool_name="get_time")
        if re.search(r"\b(what(?:'s|\s+is)\s+(?:the\s+|today's\s+)?date|current\s+date|today's\s+date|tell\s+me\s+the\s+date)\b", stripped) or stripped == "date":
            return RouteDecision(matched=True, tool_name="get_date")

        return RouteDecision(matched=False)
