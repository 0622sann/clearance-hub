import pytest
import requests

from app.registrar_client import (
    RegistrarAuthError,
    RegistrarBadRequest,
    RegistrarBadResponse,
    RegistrarClient,
    RegistrarNotFound,
    RegistrarUnavailable,
)


class FakeResponse:
    def __init__(self, status_code=200, data=None, headers=None, bad_json=False):
        self.status_code = status_code
        self._data = data
        self.headers = headers or {}
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("not json")
        return self._data


def fake_requests(monkeypatch, responses):
    """Replace requests.get so each call returns the next item (or raises it)."""
    queue = list(responses)
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr("app.registrar_client.requests.get", fake_get)
    return calls


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """Record sleeps instead of really sleeping, so tests run instantly."""
    recorded = []
    monkeypatch.setattr("app.registrar_client.time.sleep", recorded.append)
    return recorded


@pytest.fixture
def client():
    return RegistrarClient("http://fake/api/v1", "test-key")


def test_503_is_retried_and_retry_after_is_obeyed(monkeypatch, client, waits):
    calls = fake_requests(monkeypatch, [
        FakeResponse(503, headers={"Retry-After": "2"}),
        FakeResponse(200, {"ok": True}),
    ])
    assert client._get("/health") == {"ok": True}
    assert len(calls) == 2
    assert waits == [2.0]


def test_gives_up_after_three_failed_attempts(monkeypatch, client):
    calls = fake_requests(monkeypatch, [FakeResponse(503)] * 3)
    with pytest.raises(RegistrarUnavailable):
        client._get("/health")
    assert len(calls) == 3


def test_timeout_is_retried_then_reported_unavailable(monkeypatch, client):
    calls = fake_requests(monkeypatch, [requests.Timeout()] * 3)
    with pytest.raises(RegistrarUnavailable):
        client._get("/health")
    assert len(calls) == 3


def test_401_is_never_retried(monkeypatch, client):
    calls = fake_requests(monkeypatch, [FakeResponse(401)])
    with pytest.raises(RegistrarAuthError):
        client._get("/students")
    assert len(calls) == 1


def test_404_raises_not_found(monkeypatch, client):
    fake_requests(monkeypatch, [FakeResponse(404)])
    with pytest.raises(RegistrarNotFound):
        client.get_student("2099-00000")


def test_invalid_json_raises_bad_response(monkeypatch, client):
    fake_requests(monkeypatch, [FakeResponse(200, bad_json=True)])
    with pytest.raises(RegistrarBadResponse):
        client._get("/students")


def test_malformed_student_id_is_never_sent(monkeypatch, client):
    calls = fake_requests(monkeypatch, [])
    for bad_id in ["abc", "2023-1", "2023-12345' OR '1'='1"]:
        with pytest.raises(RegistrarBadRequest):
            client.get_student(bad_id)
    assert calls == []


def test_fetch_all_students_walks_every_page(monkeypatch, client):
    calls = fake_requests(monkeypatch, [
        FakeResponse(200, {"data": [{"student_id": "2023-00001"}], "has_next": True}),
        FakeResponse(200, {"data": [{"student_id": "2023-00002"}], "has_next": False}),
    ])
    students = client.fetch_all_students()
    assert [s["student_id"] for s in students] == ["2023-00001", "2023-00002"]
    assert len(calls) == 2


def test_huge_retry_after_is_capped(monkeypatch, client, waits):
    fake_requests(monkeypatch, [
        FakeResponse(503, headers={"Retry-After": "999"}),
        FakeResponse(200, {"ok": True}),
    ])
    client._get("/health")
    assert waits == [10.0]