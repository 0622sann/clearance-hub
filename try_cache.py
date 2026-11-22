import logging
import shutil

from app.holidays import HolidayError, get_holidays

logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
BROKEN = "http://127.0.0.1:9/nothing/{year}"   # nothing listens here

shutil.rmtree("cache", ignore_errors=True)  # start clean

try:
    get_holidays(2026, url_template=BROKEN, timeout=2)
except HolidayError as e:
    print("1. No cache + API down ->", e)

holidays, source = get_holidays(2026)
print("2. API up ->", len(holidays), "holidays, source:", source)

holidays, source = get_holidays(2026, url_template=BROKEN, timeout=2)
print("3. API down, cache exists ->", len(holidays), "holidays, source:", source)