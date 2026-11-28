import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import CLIENT_DIR, Settings, create_app

FORBIDDEN_IN_JS = ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                   "localStorage"]


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(str(tmp_path / "hub.db"), date(2026, 11, 23), 5)),
                      raise_server_exceptions=False)


def client_files(*suffixes):
    return [p for p in CLIENT_DIR.rglob("*") if p.is_file() and p.suffix in suffixes]


# ---------- serving ----------

def test_the_login_page_is_served_with_a_strict_security_policy(client):
    response = client.get("/app/")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
    policy = response.headers["content-security-policy"]
    assert "script-src 'self'" in policy and "frame-ancestors 'none'" in policy and "default-src 'self'" in policy
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy
    assert response.headers["x-frame-options"] == "DENY" and response.headers["cache-control"] == "no-store"


def test_the_root_address_redirects_to_the_client(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code in (302, 307) and response.headers["location"].endswith("/app/")


def test_scripts_are_served_as_javascript_so_browsers_accept_them(client):
    for name in ("main.js", "api.js", "dom.js", "student.js", "staff.js"):
        response = client.get(f"/app/js/{name}")
        assert response.status_code == 200 and "javascript" in response.headers["content-type"], name


def test_the_stylesheet_is_served_as_css(client):
    assert "text/css" in client.get("/app/style.css").headers["content-type"]


@pytest.mark.parametrize("path", ["/app/..%2fhub.db", "/app/%2e%2e/hub.db", "/app/js/..%2f..%2fapp%2fapi.py",
                                  "/app/../app/api.py", "/app/nope.html", "/app/js/"])
def test_the_client_folder_cannot_be_escaped_and_nothing_else_is_served(client, path):
    response = client.get(path)
    assert response.status_code == 404 and "create_app" not in response.text


def test_the_api_docs_page_is_not_given_the_strict_policy(client):
    assert client.get("/docs").status_code == 200
    assert "content-security-policy" not in client.get("/docs").headers


def test_the_client_does_not_change_the_documented_api(client):
    spec = client.get("/openapi.json").json()
    assert not any(path.startswith("/app") or path == "/" for path in spec["paths"])


# ---------- what the client files may and may not contain ----------

@pytest.mark.parametrize("path", client_files(".html", ".js", ".css"), ids=lambda p: p.name)
def test_no_client_file_loads_anything_from_another_site(path):
    assert not re.search(r"https?://", path.read_text(encoding="utf-8")), path.name


def test_the_page_has_no_inline_script_style_or_event_handler():
    html = (CLIENT_DIR / "index.html").read_text(encoding="utf-8")
    for script in re.findall(r"<script\b[^>]*>", html):
        assert "src=" in script
    assert "</script>" not in re.sub(r"<script\b[^>]*src=[^>]*></script>", "", html)
    assert not re.search(r"\son[a-z]+\s*=", html) and 'style="' not in html


@pytest.mark.parametrize("path", client_files(".js"), ids=lambda p: p.name)
def test_scripts_never_build_html_from_strings_or_use_long_lived_storage(path):
    source = path.read_text(encoding="utf-8")
    for forbidden in FORBIDDEN_IN_JS:
        assert forbidden not in source, f"{path.name} contains {forbidden}"


def test_the_session_is_kept_in_session_storage_only():
    api = (CLIENT_DIR / "js" / "api.js").read_text(encoding="utf-8")
    assert "sessionStorage" in api


def test_the_page_declares_a_mobile_viewport_and_a_language():
    html = (CLIENT_DIR / "index.html").read_text(encoding="utf-8")
    assert 'name="viewport"' in html and "width=device-width" in html and '<html lang="en">' in html