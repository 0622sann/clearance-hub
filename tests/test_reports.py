import pytest

from app import reports


@pytest.mark.parametrize("student_id, masked", [
    ("2026-29417", "2026-***17"), ("2023-00001", "2023-***01"), ("2025-81367", "2025-***67")])
def test_ids_keep_the_year_and_last_two_digits(student_id, masked):
    assert reports.mask_student_id(student_id) == masked


@pytest.mark.parametrize("odd", ["", "abc", None, 12345, "2026-1234", "2026-29417 ", "2026-29417\n", "2026-29417-9", b"2026-29417"])
def test_anything_unexpected_is_hidden_completely(odd):
    assert reports.mask_student_id(odd) == "****-*****"


@pytest.mark.parametrize("value, safe", [
    ("=1+1", "'=1+1"), ("+x", "'+x"), ("-x", "'-x"), ("@SUM(A1)", "'@SUM(A1)"), ("  =x", "'  =x"),
    ("\t=cmd", "' =cmd"), ("fine", "fine"), (123, "123"), (None, "None"), ("a\nb", "a b"), ("IT", "IT")])
def test_cells_cannot_run_as_spreadsheet_formulas(value, safe):
    assert reports.csv_safe(value) == safe


def test_the_csv_has_the_header_and_windows_line_endings():
    rows = [{"student_id": "2026-***17", "program": "IT", "year_level": 2, "overall": "HOLD",
             "registrar": "CLEARED", "library": "HOLD", "accounting": "CLEARED"}]
    text = reports.to_csv(rows)
    assert text.splitlines()[0] == "student_id,program,year_level,overall,registrar,library,accounting"
    assert text.endswith("\r\n") and "2026-***17,IT,2,HOLD,CLEARED,HOLD,CLEARED" in text