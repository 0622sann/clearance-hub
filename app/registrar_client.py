import requests


class RegistrarClient:
    def __init__(self, base_url, api_key, timeout=5):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def fetch_page(self, page=1, size=20):
        response = requests.get(
            f"{self.base_url}/students",
            params={"page": page, "size": size},
            headers={"X-API-Key": self.api_key},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def fetch_all_students(self, size=20):
        students = []
        page = 1
        while True:
            body = self.fetch_page(page, size)
            students.extend(body["data"])
            if not body["has_next"]:
                return students
            page += 1