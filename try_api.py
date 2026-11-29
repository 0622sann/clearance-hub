import os

import requests
from dotenv import load_dotenv

from app import db

load_dotenv()
BASE = os.environ.get("HUB_URL", "http://127.0.0.1:8000")
staff_pw, student_pw = os.environ["SEED_STAFF_PASSWORD"], os.environ["SEED_STUDENT_PASSWORD"]

conn = db.connect(os.environ.get("HUB_DB_PATH", "hub.db"))
mine, theirs = [r["student_id"] for r in conn.execute("SELECT student_id FROM students ORDER BY student_id LIMIT 2")]


def call(label, method, path, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = requests.request(method, BASE + path, headers=headers, timeout=20, **kwargs)
    print(f"{response.status_code}  {label}")
    return response


staff = call("POST /login as staff_library", "POST", "/login", json={"username": "staff_library", "password": staff_pw}).json()["token"]
accounting = call("POST /login as staff_accounting", "POST", "/login", json={"username": "staff_accounting", "password": staff_pw}).json()["token"]
registrar = call("POST /login as staff_registrar", "POST", "/login", json={"username": "staff_registrar", "password": staff_pw}).json()["token"]
student = call(f"POST /login as student {mine}", "POST", "/login", json={"username": mine, "password": student_pw}).json()["token"]
call("POST /login with a wrong password", "POST", "/login", json={"username": "staff_library", "password": "wrong-password-1"})
call("GET /me/status without a token", "GET", "/me/status")

status = call("GET /me/status as the student", "GET", "/me/status", student).json()
print(f"      -> {status['name']}: overall {status['overall']}")
call(f"GET /students/{theirs}/status as the student (someone else)", "GET", f"/students/{theirs}/status", student)
call(f"GET /students/{theirs}/status as staff", "GET", f"/students/{theirs}/status", staff)
call("POST signoff ACCOUNTING as staff_library (wrong office)", "POST", f"/students/{mine}/signoff", staff, json={"office": "ACCOUNTING"})
call("POST signoff as the student (wrong role)", "POST", f"/students/{mine}/signoff", student, json={"office": "LIBRARY"})

held = [o for o in status["offices"] if o["status"] == "HOLD" and o["office"] in ("LIBRARY", "ACCOUNTING")]
if held:
    owner = staff if held[0]["office"] == "LIBRARY" else accounting      # each office signs off its own part
    done = call(f"POST signoff {held[0]['office']} as that office's staff", "POST", f"/students/{mine}/signoff", owner,
                json={"office": held[0]["office"], "note": "demo sign-off"}).json()
    print(f"      -> overall now {done['status']['overall']}")

deadline = call("GET /deadline", "GET", "/deadline", student)
if deadline.status_code == 200:
    d = deadline.json()
    print(f"      -> deadline {d['deadline']} (skipped {d['holidays_skipped']}, holidays from {d['source']})")

report = call("GET /reports/registrar?format=csv as staff_registrar", "GET", "/reports/registrar?format=csv", registrar)
print("      ->", report.text.splitlines()[0]); print("      ->", report.text.splitlines()[1])
call("GET /reports/registrar as staff_library (not allowed)", "GET", "/reports/registrar", staff)
call("GET /reports/registrar as the student (wrong role)", "GET", "/reports/registrar", student)
call("POST /logout", "POST", "/logout", student)
call("GET /me/status with the logged-out token", "GET", "/me/status", student)

