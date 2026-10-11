"""Open-Meteo forecast and deliberately simple project demand heuristics.

API documentation: https://open-meteo.com/en/docs
No API key is needed for the public non-commercial forecast endpoint.
"""

from datetime import date, timedelta
import json
import math
from time import monotonic
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen


WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
_cache: dict = {}


def _numbers(values: list) -> list[float]:
    result = [float(value) for value in values if value is not None]
    if not all(math.isfinite(value) for value in result):
        raise ValueError("Weather contains invalid numbers")
    return result


def get_weather(latitude: float | None, longitude: float | None,
                forecast_start: date) -> dict:
    if latitude is None or longitude is None:
        return {"status": "missing_location",
                "message": "Add pharmacy coordinates to enable weather adjustments."}
    key = (float(latitude), float(longitude), forecast_start.isoformat())
    cached = _cache.get(key)
    if cached and monotonic() - cached[0] < 1800:
        return dict(cached[1])
    params = urlencode({
        "latitude": latitude, "longitude": longitude,
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
        "timezone": "auto", "temperature_unit": "celsius",
        "precipitation_unit": "mm",
        "start_date": forecast_start.isoformat(),
        "end_date": (forecast_start + timedelta(days=6)).isoformat(),
    })
    try:
        with urlopen(f"{WEATHER_URL}?{params}", timeout=5) as response:
            payload = json.load(response)
        daily = payload["daily"]
        expected_dates = [(forecast_start + timedelta(days=i)).isoformat()
                          for i in range(7)]
        if daily["time"] != expected_dates:
            raise ValueError("Weather dates do not cover the forecast period")
        highs = _numbers(daily["temperature_2m_max"])
        lows = _numbers(daily["temperature_2m_min"])
        rain = _numbers(daily["precipitation_sum"])
        if not (len(highs) == len(lows) == len(rain) == 7):
            raise ValueError("Incomplete weather forecast")
        result = {
            "status": "available", "provider": "Open-Meteo",
            "provider_url": "https://open-meteo.com/",
            "message": "Weather adjustments are project demand heuristics, not medical advice.",
            "average_max_temperature_c": round(sum(highs) / 7, 1),
            "average_min_temperature_c": round(sum(lows) / 7, 1),
            "rainy_days": sum(value >= 1 for value in rain),
            "forecast_start": expected_dates[0], "forecast_end": expected_dates[-1],
        }
        # A small bounded cache avoids repeatedly calling the provider on refresh.
        if len(_cache) >= 128:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (monotonic(), result)
        return dict(result)
    except (URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        return {"status": "unavailable", "provider": "Open-Meteo",
                "message": "Weather is unavailable. Restocking uses the sales forecast unchanged."}


def weather_adjustment(category: str | None, weather: dict) -> tuple[float, str]:
    """Explicit, illustrative rules, never applied to prescription indications."""
    if weather.get("status") != "available":
        return 1.0, "No weather adjustment applied."
    normalized = (category or "").strip().lower()
    if normalized in {"ors", "oral rehydration", "oral rehydration salts"}:
        if weather["average_max_temperature_c"] >= 32:
            return 1.25, "ORS demand increased by 25%: average daily maximum temperature is at least 32°C."
    if normalized in {"cold/cough", "cold/cough medicines", "cold and cough", "cold", "cough"}:
        if weather["average_min_temperature_c"] <= 15:
            return 1.20, "Cold/cough demand increased by 20%: average daily minimum temperature is at most 15°C."
        if weather["rainy_days"] >= 3:
            return 1.10, "Cold/cough demand increased by 10%: at least 3 forecast days have 1 mm or more rain."
    return 1.0, "No category weather rule matched; the sales forecast is unchanged."
