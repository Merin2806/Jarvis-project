"""Weather integration interface (requires external API configuration)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WeatherResponse:
    configured: bool
    message: str


class WeatherService:
    """Placeholder interface for future weather API integration."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def get_weather(self, location: str) -> WeatherResponse:
        return WeatherResponse(
            configured=False,
            message=(
                f"Weather lookup for '{location}' is not configured yet. "
                "No live weather data was retrieved."
            ),
        )
