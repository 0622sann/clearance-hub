import json
import logging
from datetime import date
from pathlib import Path

import requests

log = logging.getLogger(__name__)

HOLIDAY_URL = "https://date.nager.at/api/v3/PublicHolidays/{year}/PH"
CACHE_DIR = Path("cache")


class HolidayError(Exception):
    """No holidays available: the API failed and there is no cached copy."""


def _parse(data):
    """Turn the API's list into a set of dates. Reject anything unexpected."""
    if not isinstance(data, list):
        raise ValueError("holiday data is not a list")
    return {date.fromisoformat(item["date"]) for item in data}


def _cache_file(year, cache_dir):
    return Path(cache_dir) / f"holidays_{year}.json"


def get_holidays(year, cache_dir=CACHE_DIR, timeout=10, url_template=HOLIDAY_URL):
    """Return (set_of_dates, source) where source is 'api' or 'cache'."""
    if not isinstance(year, int) or not 2000 <= year <= 2100:
        raise ValueError("year must be a whole number from 2000 to 2100")

    cache_file = _cache_file(year, cache_dir)
    try:
        response = requests.get(url_template.format(year=year), timeout=timeout)
        response.raise_for_status()
        raw = response.json()
        holidays = _parse(raw)
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        log.warning("Holiday API failed for %s (%s); trying cache", year, type(exc).__name__)
        if not cache_file.exists():
            raise HolidayError(f"Holiday API failed and no cache for {year}") from exc
        try:
            cached = _parse(json.loads(cache_file.read_text(encoding="utf-8")))
        except (ValueError, KeyError, TypeError) as cache_exc:
            raise HolidayError(f"Holiday API failed and cache for {year} is unreadable") from cache_exc
        log.warning("Using cached holidays for %s", year)
        return cached, "cache"

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(raw), encoding="utf-8")  # save only after a good parse
    return holidays, "api"