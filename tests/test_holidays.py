import json

import pytest
import requests

from app.holidays import HolidayError, get_holidays


class FakeResponse:
    def __init__(self, data=None, status=200, bad_json=False):
        self._data, self.status, self._bad_json = data, status, bad_json

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def json(self):
        if self._bad_json:
            raise ValueError("not json")
        return self._data


def fake_api(monkeypatch, answer):
    def fake_get(url, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr("app.holidays.requests.get", fake_get)


GOOD = [{"date": "2026-11-30", "name": "Bonifacio Day"}]


def test_api_success_returns_dates_and_writes_cache(monkeypatch, tmp_path):
    fake_api(monkeypatch, FakeResponse(GOOD))
    holidays, source = get_holidays(2026, cache_dir=tmp_path)
    assert source == "api" and len(holidays) == 1
    assert (tmp_path / "holidays_2026.json").exists()


def test_api_down_falls_back_to_cache(monkeypatch, tmp_path):
    fake_api(monkeypatch, FakeResponse(GOOD))
    get_holidays(2026, cache_dir=tmp_path)
    fake_api(monkeypatch, requests.ConnectionError())
    holidays, source = get_holidays(2026, cache_dir=tmp_path)
    assert source == "cache" and len(holidays) == 1


def test_api_down_and_no_cache_raises_error(monkeypatch, tmp_path):
    fake_api(monkeypatch, requests.Timeout())
    with pytest.raises(HolidayError):
        get_holidays(2026, cache_dir=tmp_path)


def test_bad_data_never_overwrites_a_good_cache(monkeypatch, tmp_path):
    fake_api(monkeypatch, FakeResponse(GOOD))
    get_holidays(2026, cache_dir=tmp_path)
    fake_api(monkeypatch, FakeResponse([{"name": "no date field"}]))
    _, source = get_holidays(2026, cache_dir=tmp_path)
    assert source == "cache"
    saved = json.loads((tmp_path / "holidays_2026.json").read_text(encoding="utf-8"))
    assert saved == GOOD


def test_server_error_status_uses_cache(monkeypatch, tmp_path):
    fake_api(monkeypatch, FakeResponse(GOOD))
    get_holidays(2026, cache_dir=tmp_path)
    fake_api(monkeypatch, FakeResponse(status=500))
    assert get_holidays(2026, cache_dir=tmp_path)[1] == "cache"


def test_unreadable_cache_raises_error(monkeypatch, tmp_path):
    (tmp_path / "holidays_2026.json").write_text("{{{ not json", encoding="utf-8")
    fake_api(monkeypatch, requests.ConnectionError())
    with pytest.raises(HolidayError):
        get_holidays(2026, cache_dir=tmp_path)


@pytest.mark.parametrize("bad_year", [1999, 2101, "2026", "2026/../../x", None])
def test_invalid_year_is_rejected_before_any_request(monkeypatch, tmp_path, bad_year):
    fake_api(monkeypatch, AssertionError("must not call the API"))
    with pytest.raises(ValueError):
        get_holidays(bad_year, cache_dir=tmp_path)