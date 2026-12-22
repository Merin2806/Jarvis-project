"""Email integration interface (never sends email without explicit confirmation & SMTP config)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EmailResponse:
    configured: bool
    sent: bool
    message: str


class EmailService:
    """Email service interface preserving the commented-out stub from the original jarvis.py."""

    def __init__(self, smtp_host: str | None = None, sender: str | None = None) -> None:
        self._smtp_host = smtp_host
        self._sender = sender

    @property
    def is_configured(self) -> bool:
        return bool(self._smtp_host and self._sender)

    def send_email(self, recipient: str, subject: str, body: str) -> EmailResponse:
        if not self.is_configured:
            return EmailResponse(
                configured=False,
                sent=False,
                message=(
                    f"Email integration is not configured yet. No email was sent to {recipient}."
                ),
            )
        return EmailResponse(
            configured=True,
            sent=False,
            message=(
                "Email dispatch requires SMTP credentials and explicit confirmation "
                "and is disabled in this Phase 1 build."
            ),
        )
