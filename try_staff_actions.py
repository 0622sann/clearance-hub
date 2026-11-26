import os
import sys

from dotenv import load_dotenv

from app import clearance, db, store

load_dotenv()
conn = db.connect(os.environ.get("HUB_DB_PATH", "hub.db"))


def show(title, sid):
    status = clearance.compute_student_status(conn, sid)
    print(f"{title}: overall {status['overall']}")
    for o in status["offices"]:
        extra = f"   [by {o['by']}]" if "by" in o else ""
        print(f"    {o['office']:<10} {o['status']:<8} {o['reason']}{extra}")


if len(sys.argv) > 1 and sys.argv[1] == "after":          # python try_staff_actions.py after
    row = conn.execute("SELECT student_id FROM staff_actions ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        sys.exit("No staff actions found - run python try_staff_actions.py first")
    show("After the new import", row["student_id"])
    sys.exit(0)

# a student who is on HOLD only because of Accounting
target = next((s["student_id"] for s in clearance.compute_all(conn)
               if [o["office"] for o in s["offices"] if o["status"] == "HOLD"] == ["ACCOUNTING"]), None)
if target is None:
    sys.exit("No student is held only by Accounting - run python run_import.py first")

print("Student:", target, "\n")
show("1. Before", target)
store.record_staff_action(conn, target, "ACCOUNTING", "SIGNOFF", "staff", "paid cash at the cashier")
show("\n2. Staff sign off Accounting", target)
store.record_staff_action(conn, target, "LIBRARY", "HOLD", "staff", "book returned damaged, pending review")
show("\n3. Staff put a hold on the Library", target)
store.record_staff_action(conn, target, "LIBRARY", "SIGNOFF", "staff", "damage fee settled")
show("\n4. Staff sign off the Library", target)
print("\nThe Accounting sign-off now lasts only until the next Accounting import.")