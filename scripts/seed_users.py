"""Create the three office staff accounts and one student account per student in the database.

    python scripts/seed_users.py

Passwords come from SEED_STAFF_PASSWORD and SEED_STUDENT_PASSWORD in your .env.
Student usernames are their student IDs. Existing accounts are left alone, except the old
unrestricted account named staff (no office), which is removed. Its past sign-offs and holds stay
in the audit log as text.
Run it after run_import.py has loaded the students.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from app import auth, db

load_dotenv()
staff_password = os.environ.get("SEED_STAFF_PASSWORD", "")
student_password = os.environ.get("SEED_STUDENT_PASSWORD", "")
for name, value in (("SEED_STAFF_PASSWORD", staff_password), ("SEED_STUDENT_PASSWORD", student_password)):
    if not value or value == "change-me":
        sys.exit(f"{name} is missing or still a placeholder in your .env file")

conn = db.connect(os.environ.get("HUB_DB_PATH", "hub.db"))
student_ids = [row["student_id"] for row in conn.execute("SELECT student_id FROM students ORDER BY student_id")]
if not student_ids:
    sys.exit("There are no students in the database yet - run python run_import.py first")


def ensure(username, password, role, student_id=None, office=None):
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        return False
    auth.create_user(conn, username, password, role, student_id=student_id, office=office)
    return True


# One account per office, so each office's sign-offs and holds are recorded under its own name.
created = [ensure("staff_registrar", staff_password, "staff", office="REGISTRAR"),
           ensure("staff_library", staff_password, "staff", office="LIBRARY"),
           ensure("staff_accounting", staff_password, "staff", office="ACCOUNTING")]

# The old shared account could act on every office. Remove it (its login sessions go with it).
with conn:
    removed = conn.execute("DELETE FROM users WHERE username = 'staff' AND role = 'staff' AND office IS NULL").rowcount
if removed:
    print("Removed the old unrestricted account 'staff'.")
created += [ensure(sid, student_password, "student", sid) for sid in student_ids]
print(f"Created {sum(created)} account(s), left {len(created) - sum(created)} existing one(s) alone.")
print("Staff usernames: staff_registrar, staff_library, staff_accounting | student usernames are the student IDs.")