import os

from dotenv import load_dotenv

from app import auth, db

load_dotenv()
conn = db.connect(os.environ.get("HUB_DB_PATH", "hub.db"))
staff_pw, student_pw = os.environ["SEED_STAFF_PASSWORD"], os.environ["SEED_STUDENT_PASSWORD"]
ids = [r["student_id"] for r in conn.execute("SELECT student_id FROM students ORDER BY student_id LIMIT 2")]
mine, theirs = ids

session = auth.login(conn, "staff_library", staff_pw)
print("1. staff login OK    | role:", session["role"], "| token expires:", session["expires_at"])
staff = auth.authenticate(conn, session["token"])
print("   token accepted    | user:", staff.username, staff.role)

session = auth.login(conn, mine, student_pw)
student = auth.authenticate(conn, session["token"])
print(f"2. student {mine} logged in | role: {student.role}")
auth.authorize_student_access(student, mine)
print("   may view their own status: yes")
try:
    auth.authorize_student_access(student, theirs)
except auth.Forbidden as exc:
    print(f"   may view {theirs}: BLOCKED ({exc})")
try:
    auth.require_role(student, "staff")
except auth.Forbidden as exc:
    print(f"   staff-only action: BLOCKED ({exc})")
auth.authorize_student_access(staff, theirs)
print(f"3. staff may view {theirs}: yes")

for attempt in ("wrong-password-123", staff_pw + "x"):
    try:
        auth.login(conn, "staff_library", attempt)
    except auth.LoginFailed as exc:
        print("4. bad password for staff_library:", exc)
try:
    auth.login(conn, "no.such.user", staff_pw)
except auth.LoginFailed as exc:
    print("   unknown user:          ", exc, "(same message)")

auth.logout(conn, session["token"])
try:
    auth.authenticate(conn, session["token"])
except auth.InvalidToken as exc:
    print("5. after logout the token is refused:", exc)
print("   stored hash starts with:", conn.execute("SELECT password_hash FROM users WHERE username='staff_library'").fetchone()[0][:28] + "...")