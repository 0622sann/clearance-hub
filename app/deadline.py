from datetime import timedelta

from app.holidays import get_holidays


def is_working_day(day, holidays):
    """Monday to Friday, and not a public holiday."""
    return day.weekday() < 5 and day not in holidays


def add_working_days(start, n, holidays):
    """Return the date that is n working days after start."""
    if not isinstance(n, int) or not 1 <= n <= 60:
        raise ValueError("n must be a whole number from 1 to 60")
    day = start
    counted = 0
    while counted < n:
        day += timedelta(days=1)
        if is_working_day(day, holidays):
            counted += 1
    return day


def clearance_deadline(start, n, get=get_holidays):
    """Deadline = n working days after start, using holidays for this year AND next
    (the count can run past 31 December). Returns (deadline, source)."""
    holidays, sources = set(), set()
    for year in (start.year, start.year + 1):
        days, source = get(year)
        holidays |= days
        sources.add(source)
    return add_working_days(start, n, holidays), ("cache" if "cache" in sources else "api")