from datetime import date

import pytest

from app.deadline import add_working_days, clearance_deadline

BONIFACIO = {date(2026, 11, 30)}


def test_weekend_is_skipped():
    assert add_working_days(date(2026, 11, 20), 1, set()) == date(2026, 11, 23)


def test_starting_on_a_sunday():
    assert add_working_days(date(2026, 11, 22), 1, set()) == date(2026, 11, 23)


def test_holiday_is_skipped():
    assert add_working_days(date(2026, 11, 27), 2, BONIFACIO) == date(2026, 12, 2)


def test_holiday_moves_the_deadline_by_one_day():
    with_holiday = add_working_days(date(2026, 11, 23), 5, BONIFACIO)
    without = add_working_days(date(2026, 11, 23), 5, set())
    assert (with_holiday - without).days == 1


@pytest.mark.parametrize("bad_n", [0, -3, 61, "5", 2.5, None])
def test_invalid_number_of_days_is_rejected(bad_n):
    with pytest.raises(ValueError):
        add_working_days(date(2026, 11, 23), bad_n, set())


def test_deadline_crosses_into_next_year():
    holidays_by_year = {
        2026: ({date(2026, 12, 30), date(2026, 12, 31)}, "api"),
        2027: ({date(2027, 1, 1)}, "api"),
    }
    deadline, source = clearance_deadline(date(2026, 12, 29), 3, get=lambda y: holidays_by_year[y])
    assert deadline == date(2027, 1, 6)
    assert source == "api"


def test_source_says_cache_if_any_year_came_from_cache():
    answers = {2026: (set(), "api"), 2027: (set(), "cache")}
    _, source = clearance_deadline(date(2026, 11, 23), 5, get=lambda y: answers[y])
    assert source == "cache"