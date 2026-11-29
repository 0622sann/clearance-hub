"""R8 evidence: the web client talks ONLY to documented Hub API endpoints.

Every (method, path) the client code can call must match a real endpoint in the
API's documented (OpenAPI) description, and nothing else in the client may reach
the network or a database.
"""
import re
from datetime import date
from pathlib import Path

from app.api import Settings, create_app

# Route shapes do not depend on the database, so a throwaway Settings is enough.
app = create_app(Settings(":memory:", date(2026, 11, 23), 5))

CLIENT_JS = Path(__file__).resolve().parent.parent / "client" / "js"

# json("POST", "/login", ...)  or  send("GET", `/students/${enc(id)}/status`, ...)
CALL = re.compile(r'\b(?:json|send)\(\s*"(GET|POST|PUT|PATCH|DELETE)"\s*,\s*([`"])(.+?)\2')


def _shape(path: str) -> str:
    """'/students/${enc(id)}/status?x=${y}' or '/students/{student_id}/status' -> '/students/{}/status'."""
    path = path.split("?")[0]
    path = re.sub(r"\$\{[^}]*\}", "{}", path)
    return re.sub(r"\{[^}]*\}", "{}", path)


def _client_calls():
    found = set()
    for call in CALL.finditer((CLIENT_JS / "api.js").read_text(encoding="utf-8")):
        found.add((call.group(1), _shape(call.group(3))))
    return found


def _api_routes():
    """The documented API: every (method, path) in the app's OpenAPI document."""
    routes = set()
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if method.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                routes.add((method.upper(), _shape(path)))
    return routes


def test_client_makes_some_calls():
    # guards against the pattern silently matching nothing
    assert len(_client_calls()) >= 8


def test_every_client_call_is_a_real_api_endpoint():
    unknown = _client_calls() - _api_routes()
    assert not unknown, f"client calls endpoints the API does not have: {sorted(unknown)}"


def test_only_api_js_touches_the_network():
    for js in CLIENT_JS.glob("*.js"):
        if js.name == "api.js":
            continue
        text = js.read_text(encoding="utf-8")
        for banned in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource",
                       "sendBeacon", "indexedDB", "openDatabase"):
            assert banned not in text, f"{js.name} uses {banned}; all calls must go through api.js"


def test_api_js_only_fetches_relative_hub_paths():
    text = (CLIENT_JS / "api.js").read_text(encoding="utf-8")
    assert len(re.findall(r"\bfetch\(", text)) == 1      # one single door to the network
    assert not re.search(r"https?://", text)               # never an outside host