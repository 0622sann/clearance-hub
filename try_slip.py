import html
import os

import requests
from dotenv import load_dotenv

from app import clearance, db

load_dotenv()
BASE = os.environ.get("HUB_URL", "http://127.0.0.1:8000")
staff_pw, student_pw = os.environ["SEED_STAFF_PASSWORD"], os.environ["SEED_STUDENT_PASSWORD"]

conn = db.connect(os.environ.get("HUB_DB_PATH", "hub.db"))
cleared = next((s["student_id"] for s in clearance.compute_all(conn) if s["overall"] == "CLEARED"), None)
if cleared is None:
    raise SystemExit("No student is cleared right now - run the import and remove old demo holds first")


def call(method, path, token=None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return requests.request(method, BASE + path, headers=headers, timeout=20, **kwargs)


def login(username, password):
    return call("POST", "/login", json={"username": username, "password": password}).json()["token"]


staff, student = login("staff_library", staff_pw), login(cleared, student_pw)
name = call("GET", "/me/status", student).json()["name"]
print(f"Student: {name} ({cleared})\n")

slip = call("GET", "/me/slip", student)
print(f"{slip.status_code}  GET /me/slip as the student")
slip = slip.json()
print(f"      -> token of {len(slip['token'])} characters, valid until {slip['expires_at']}")
page = f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Clearance slip</title>
<style>body{{font-family:system-ui,sans-serif;max-width:420px;margin:2rem auto;padding:0 1rem;text-align:center}}
svg{{width:100%;max-width:320px;height:auto}} code{{word-break:break-all;font-size:.7rem;display:block;margin-top:1rem}}</style>
<h2>DNSC Clearance Slip</h2><p>{html.escape(name)} ({html.escape(cleared)})</p>{slip['qr_svg']}
<p>Valid until {html.escape(slip['expires_at'])}</p><code>{html.escape(slip['token'])}</code>"""
with open("slip_demo.html", "w", encoding="utf-8") as f:
    f.write(page)
print("      -> saved slip_demo.html (open it in your browser and scan the code with your phone)\n")


def verify(label, token):
    body = call("POST", "/slips/verify", staff, json={"token": token}).json()
    shown = {k: v for k, v in body.items() if k in ("valid", "reason", "name")}
    print(f"POST /slips/verify {label:<34} -> {shown}")


verify("genuine slip", slip["token"])
flip = "A" if slip["token"][5] != "A" else "B"
verify("one character changed", slip["token"][:5] + flip + slip["token"][6:])
verify("made-up text", "x" * 60)

hold = call("POST", f"/students/{cleared}/hold", staff, json={"office": "LIBRARY", "reason": "demo: book not returned"})
print(f"\n{hold.status_code}  staff put a hold on the Library")
verify("same slip, after the hold", slip["token"])
print(f"{call('GET', '/me/slip', student).status_code}  GET /me/slip while on hold (no new slip)")

call("POST", f"/students/{cleared}/signoff", staff, json={"office": "LIBRARY", "note": "demo: returned"})
print("\n201  staff sign off the Library again")
verify("same slip, after the release", slip["token"])
print("\nPOST /slips/verify as the student:", call("POST", "/slips/verify", student, json={"token": slip["token"]}).status_code)