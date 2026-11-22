import re

import requests

STUDENT_ID_RE = re.compile(r"\d{4}-\d{5}")


class RegistrarError(Exception):
    """Base class: catching this catches any Registrar problem."""


class RegistrarAuthError(RegistrarError):
    """401: wrong or missing API key."""


class RegistrarNotFound(RegistrarError):
    """404: the student does not exist."""


class RegistrarBadRequest(RegistrarError):
    """400: we sent something invalid."""


class RegistrarUnavailable(RegistrarError):
    """Timeout, connection failure, or a 5xx server error."""


class RegistrarBadResponse(RegistrarError):
    """The Registrar said 200 but the body was not valid JSON."""


class RegistrarClient:
    def __init__(self, base_url, api_key, timeout=5):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _get(self, path, params=None):
        try:
            response = requests.get(
                f"{self.base_url}{path}",
                params=params,
                headers={"X-API-Key": self.api_key},
                timeout=self.timeout,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise RegistrarUnavailable("Registrar did not respond") from exc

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
            raise RegistrarUnavailable(f"Registrar server error {code}")
        raise RegistrarError(f"Unexpected status {code}")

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