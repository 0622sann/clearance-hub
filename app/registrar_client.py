import re
import time

import requests

STUDENT_ID_RE = re.compile(r"\d{4}-\d{5}")
MAX_WAIT = 10  # never sleep longer than this, even if the server asks


class RegistrarError(Exception):
    """Base class: catching this catches any Registrar problem."""


class RegistrarAuthError(RegistrarError):
    """401: wrong or missing API key."""


class RegistrarNotFound(RegistrarError):
    """404: the student does not exist."""


class RegistrarBadRequest(RegistrarError):
    """400: we sent something invalid."""


class RegistrarUnavailable(RegistrarError):
    """Timeout, connection failure, or a 5xx that did not recover after retries."""


class RegistrarBadResponse(RegistrarError):
    """The Registrar said 200 but the body was not valid JSON."""


class RegistrarClient:
    def __init__(self, base_url, api_key, timeout=5, max_retries=3):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries

    def _get(self, path, params=None):
        problem = "unknown problem"
        for attempt in range(1, self.max_retries + 1):
            try:
                response = requests.get(
                    f"{self.base_url}{path}",
                    params=params,
                    headers={"X-API-Key": self.api_key},
                    timeout=self.timeout,
                )
            except (requests.Timeout, requests.ConnectionError):
                problem = "Registrar did not respond"
                self._pause(attempt, None)
                continue  # try again

            code = response.status_code
            if code == 200:
                try:
                    return response.json()
                except ValueError as exc:
                    raise RegistrarBadResponse("Registrar returned invalid JSON") from exc
            if code == 401:
                raise RegistrarAuthError("Registrar rejected the API key")
            if code == 404:
                raise RegistrarNotFound(f"Not found: {path}")
            if code == 400:
                raise RegistrarBadRequest(f"Bad request: {path}")
            if code >= 500:
                problem = f"Registrar server error {code}"
                self._pause(attempt, response.headers.get("Retry-After"))
                continue  # try again
            raise RegistrarError(f"Unexpected status {code}")

        raise RegistrarUnavailable(f"{problem} (gave up after {self.max_retries} attempts)")

    def _pause(self, attempt, retry_after):
        """Wait before the next attempt. Skip the wait after the last attempt."""
        if attempt == self.max_retries:
            return
        try:
            wait = float(retry_after) if retry_after is not None else 2 ** (attempt - 1)
        except ValueError:
            wait = 2 ** (attempt - 1)
        time.sleep(min(wait, MAX_WAIT))

    def fetch_page(self, page=1, size=20):
        return self._get("/students", params={"page": page, "size": size})

    def fetch_all_students(self, size=20):
        students = []
        page = 1
        while True:
            body = self.fetch_page(page, size)
            students.extend(body["data"])
            if not body["has_next"]:
                return students
            page += 1

    def get_student(self, student_id):
        if not STUDENT_ID_RE.fullmatch(student_id):
            raise RegistrarBadRequest(f"Invalid student ID: {student_id!r}")
        return self._get(f"/students/{student_id}")