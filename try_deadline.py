from datetime import date

from app.deadline import add_working_days

holidays = {date(2026, 11, 30)}  # Bonifacio Day

print("1.", add_working_days(date(2026, 11, 20), 1, holidays))
print("2.", add_working_days(date(2026, 11, 22), 1, holidays))
print("3.", add_working_days(date(2026, 11, 27), 2, holidays))
print("4.", add_working_days(date(2026, 11, 23), 5, holidays))
print("5.", add_working_days(date(2026, 11, 23), 5, set()))