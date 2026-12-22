"""Live weather intelligence powered by Open-Meteo (no API key required)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from backend.integrations.base import TTLCache, utc_now_iso

logger = logging.getLogger("jarvis.integrations.weather")

_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO Weather interpretation codes
_WMO_CONDITIONS: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def weather_code_to_text(code: int | None) -> str:
    if code is None:
        return "Unknown conditions"
    return _WMO_CONDITIONS.get(int(code), f"Weather code {code}")


@dataclass(frozen=True)
class WeatherReport:
    success: bool
    city: str
    country: str = ""
    timezone: str = "Asia/Kolkata"
    temperature_c: float | None = None
    feels_like_c: float | None = None
    condition: str = ""
    humidity_pct: float | None = None
    wind_kmh: float | None = None
    rain_probability_pct: float | None = None
    sunrise: str | None = None
    sunset: str | None = None
    daily_forecast: list[dict[str, Any]] = field(default_factory=list)
    hourly_forecast: list[dict[str, Any]] = field(default_factory=list)
    updated_at: str = field(default_factory=utc_now_iso)
    cached: bool = False
    provider: str = "open-meteo"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "city": self.city,
            "country": self.country,
            "timezone": self.timezone,
            "temperature_c": self.temperature_c,
            "feels_like_c": self.feels_like_c,
            "condition": self.condition,
            "humidity_pct": self.humidity_pct,
            "wind_kmh": self.wind_kmh,
            "rain_probability_pct": self.rain_probability_pct,
            "sunrise": self.sunrise,
            "sunset": self.sunset,
            "daily_forecast": self.daily_forecast,
            "hourly_forecast": self.hourly_forecast,
            "updated_at": self.updated_at,
            "cached": self.cached,
            "provider": self.provider,
            "error": self.error,
        }

    def to_speech_summary(self, *, day_offset: int = 0) -> str:
        if not self.success:
            return self.error or f"Sorry, I could not retrieve weather data for {self.city}."
        freshness = " (cached)" if self.cached else ""
        if day_offset == 1 and len(self.daily_forecast) > 1:
            tomorrow = self.daily_forecast[1]
            return (
                f"Tomorrow in {self.city}{freshness}: {tomorrow.get('condition', 'forecast available')}, "
                f"high {tomorrow.get('temp_max_c')}°C, low {tomorrow.get('temp_min_c')}°C, "
                f"rain chance {tomorrow.get('rain_probability_pct', 0)}%."
            )
        parts = [f"In {self.city}{freshness}, it is currently {self.condition.lower()} at {self.temperature_c}°C"]
        if self.feels_like_c is not None:
            parts.append(f"(feels like {self.feels_like_c}°C)")
        details = []
        if self.humidity_pct is not None:
            details.append(f"humidity {int(self.humidity_pct)}%")
        if self.wind_kmh is not None:
            details.append(f"wind {self.wind_kmh} km/h")
        if self.rain_probability_pct is not None:
            details.append(f"rain chance {int(self.rain_probability_pct)}%")
        suffix = f" with {', '.join(details)}" if details else ""
        return " ".join(parts) + suffix + "."


class WeatherService:
    """Open-Meteo weather client with geocoding, forecasts, and honest cache metadata."""

    def __init__(
        self,
        *,
        default_city: str = "Mumbai",
        default_timezone: str = "Asia/Kolkata",
        cache_ttl_seconds: int = 600,
        timeout: float = 12.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._default_city = default_city
        self._default_timezone = default_timezone
        self._timeout = timeout
        self._client = client
        self._cache: TTLCache[WeatherReport] = TTLCache(ttl_seconds=cache_ttl_seconds)

    @property
    def default_city(self) -> str:
        return self._default_city

    @property
    def is_configured(self) -> bool:
        return True  # Open-Meteo requires no API key

    def _get_client(self) -> tuple[httpx.Client, bool]:
        if self._client is not None:
            return self._client, False
        return httpx.Client(timeout=self._timeout), True

    def get_weather(self, location: str | None = None, *, use_cache: bool = True) -> WeatherReport:
        city = (location or self._default_city).strip()
        if not city:
            return WeatherReport(success=False, city="", error="Please specify a city name.")

        cache_key = city.lower()
        if use_cache:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return WeatherReport(**{**cached.to_dict(), "cached": True})

        client, owns_client = self._get_client()
        try:
            geo_resp = client.get(_GEOCODE_URL, params={"name": city, "count": 1, "language": "en"})
            if geo_resp.status_code >= 400:
                return WeatherReport(
                    success=False,
                    city=city,
                    error=f"Weather geocoding service returned HTTP {geo_resp.status_code}.",
                )
            results = geo_resp.json().get("results") or []
            if not results:
                return WeatherReport(
                    success=False,
                    city=city,
                    error=f"Could not find location '{city}'. Please check the spelling.",
                )
            place = results[0]
            lat = place["latitude"]
            lon = place["longitude"]
            resolved_city = str(place.get("name", city))
            country = str(place.get("country", ""))
            tz = str(place.get("timezone", self._default_timezone))

            fc_resp = client.get(
                _FORECAST_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": (
                        "temperature_2m,relative_humidity_2m,apparent_temperature,"
                        "weather_code,wind_speed_10m"
                    ),
                    "hourly": "temperature_2m,precipitation_probability,weather_code",
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max,sunrise,sunset"
                    ),
                    "timezone": tz,
                    "forecast_days": 5,
                },
            )
            if fc_resp.status_code >= 400:
                return WeatherReport(
                    success=False,
                    city=resolved_city,
                    country=country,
                    error=f"Weather forecast service returned HTTP {fc_resp.status_code}.",
                )

            data = fc_resp.json()
            current = data.get("current") or {}
            daily = data.get("daily") or {}
            hourly = data.get("hourly") or {}

            daily_list: list[dict[str, Any]] = []
            dates = daily.get("time") or []
            for idx, day in enumerate(dates):
                daily_list.append(
                    {
                        "date": day,
                        "condition": weather_code_to_text((daily.get("weather_code") or [None] * len(dates))[idx]),
                        "temp_max_c": (daily.get("temperature_2m_max") or [None] * len(dates))[idx],
                        "temp_min_c": (daily.get("temperature_2m_min") or [None] * len(dates))[idx],
                        "rain_probability_pct": (daily.get("precipitation_probability_max") or [None] * len(dates))[idx],
                        "sunrise": (daily.get("sunrise") or [None] * len(dates))[idx],
                        "sunset": (daily.get("sunset") or [None] * len(dates))[idx],
                    }
                )

            hourly_list: list[dict[str, Any]] = []
            h_times = (hourly.get("time") or [])[:12]
            for idx, ts in enumerate(h_times):
                hourly_list.append(
                    {
                        "time": ts,
                        "temperature_c": (hourly.get("temperature_2m") or [None] * len(h_times))[idx],
                        "rain_probability_pct": (hourly.get("precipitation_probability") or [None] * len(h_times))[idx],
                        "condition": weather_code_to_text((hourly.get("weather_code") or [None] * len(h_times))[idx]),
                    }
                )

            today_meta = daily_list[0] if daily_list else {}
            report = WeatherReport(
                success=True,
                city=resolved_city,
                country=country,
                timezone=tz,
                temperature_c=current.get("temperature_2m"),
                feels_like_c=current.get("apparent_temperature"),
                condition=weather_code_to_text(current.get("weather_code")),
                humidity_pct=current.get("relative_humidity_2m"),
                wind_kmh=current.get("wind_speed_10m"),
                rain_probability_pct=today_meta.get("rain_probability_pct"),
                sunrise=today_meta.get("sunrise"),
                sunset=today_meta.get("sunset"),
                daily_forecast=daily_list,
                hourly_forecast=hourly_list,
                updated_at=utc_now_iso(),
                cached=False,
            )
            self._cache.set(cache_key, report)
            return report
        except httpx.TimeoutException:
            return WeatherReport(
                success=False,
                city=city,
                error="Weather request timed out. Please try again.",
            )
        except httpx.HTTPError as exc:
            logger.error("Open-Meteo HTTP error: %s", exc)
            return WeatherReport(
                success=False,
                city=city,
                error="Unable to reach weather service. Check your internet connection.",
            )
        except Exception as exc:
            logger.error("Weather parsing error: %s", exc)
            return WeatherReport(
                success=False,
                city=city,
                error=f"Unexpected weather data error: {exc}",
            )
        finally:
            if owns_client:
                client.close()
