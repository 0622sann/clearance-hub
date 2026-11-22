import requests

response = requests.get("https://date.nager.at/api/v3/PublicHolidays/2026/PH", timeout=10)
print("Status:", response.status_code)

holidays = response.json()
print("Total holidays in 2026:", len(holidays))

for h in holidays:
    if h["date"] >= "2026-11-01":
        print(h["date"], "|", h["name"], "|", h["types"])