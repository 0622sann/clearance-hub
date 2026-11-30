# Mapping Specification: DNSC e-Clearance Hub

## 1. Purpose
Every office sends data in its own format. Each source is mapped to one common
clearance record. Records that cannot be mapped are rejected and written to the
reject log with a reason.

## 2. Common clearance record

| Field | Meaning |
|---|---|
| student_id | Format NNNN-NNNNN; must exist in the Registrar masterlist |
| office | REGISTRAR, LIBRARY or ACCOUNTING |
| status | CLEARED or HOLD |
| reason | Why it is a HOLD (empty when CLEARED) |
| amount | Money owed, or empty |
| source_file | File the record came from |
| imported_at | Timestamp of the import |

Overall status: CLEARED only if every office is CLEARED, otherwise HOLD.

## 3. Registrar (JSON API) - master record
All other sources are matched against this list. Fields used: student_id,
last_name, first_name, middle_initial, program_code, year_level, email, status.

| Rule | Result |
|---|---|
| status = ENROLLED | REGISTRAR office: CLEARED |
| status is anything else (e.g. LOA) | REGISTRAR office: HOLD, reason "Not enrolled: LOA" |

## 4. Library (XML, nightly file)
Structure: root `borrowers`, one `borrower` per card (attribute `card`), with the
child tags name, studentNo, program, yearLevel, email, lastBorrowed,
unreturnedBooks, unpaidFines.

| Source field | Common field | Rule | Reject condition |
|---|---|---|---|
| studentNo | student_id | pattern NNNN-NNNNN | malformed (BAD_STUDENT_ID) or not in the Registrar (NOT_IN_REGISTRAR) |
| name | (validation only) | pattern `LAST, First M.` | any other format (BAD_NAME_FORMAT) |
| program | (validation only) | map to Registrar code, see section 5 | not in the map (UNKNOWN_PROGRAM) |
| lastBorrowed | (validation only) | MM/DD/YYYY, stored as YYYY-MM-DD | not a real date (BAD_DATE) |
| unreturnedBooks | reason | whole number, 0 or more | not a number or negative (BAD_NUMBER) |
| unpaidFines | amount | decimal, 0 or more | not a number or negative (NEGATIVE_AMOUNT / BAD_NUMBER) |
| whole record | | one record per student | later card for a student already imported (DUPLICATE) |

Limits (R11): unreturnedBooks is 0 to 9999; unpaidFines is at most 1,000,000.00; anything outside is BAD_NUMBER.

Status rule: HOLD if unreturnedBooks > 0 or unpaidFines > 0, else CLEARED.
HOLD reason examples: "2 unreturned books", "Unpaid fines 40.50".

## 5. Program code map (Library to Registrar)

| Library | Registrar |
|---|---|
| BSCRIM | CRIM |
| BSED-MATH | EDMATH |
| BSIT | IT |
| BSIS | IS |
| BSA | AGRI |

BSHM is not in the Registrar's programs, so it is rejected. The map was checked
against the 26 matched Library records and all agree with the Registrar.

## 6. Accounting (CSV, daily file)
Columns: StudentNo, Name, Term, Assessed, Paid, Balance, LastPaymentDate.

| Source field | Common field | Rule | Reject condition |
|---|---|---|---|
| StudentNo | student_id | pattern NNNN-NNNNN | malformed or not in the Registrar |
| Assessed, Paid | (validation only) | remove thousands commas, decimal 0 to 1,000,000.00 | negative (NEGATIVE_AMOUNT), or not numeric or out of range (BAD_NUMBER) |
| Balance | amount | remove thousands commas, decimal 0 to 1,000,000.00 | negative (NEGATIVE_AMOUNT), or not numeric or out of range (BAD_NUMBER) |
| LastPaymentDate | (validation only) | YYYY-MM-DD; EMPTY IS ALLOWED | not empty and not a real date (BAD_DATE) |
| whole row | | one row per student | later row for a student already imported (DUPLICATE) |

The header must match exactly, otherwise the whole file is refused. A row with the wrong number of columns is rejected as BAD_ROW. Blank lines are ignored. Amounts above 1,000,000.00 are rejected as BAD_NUMBER. The export date is read from the file name.

Amounts such as "10,450.50" are valid and are cleaned, not rejected.
Status rule: HOLD if Balance > 0, else CLEARED. HOLD reason: "Balance 3200.25".

## 7. Decisions

1. Student with no Library record: CLEARED, reason "No borrower record".
   Reason: the Library has nothing against them. 15 Registrar students are not
   in the Library file.
2. LOA student (2025-81367): the Registrar office is HOLD, reason "Not enrolled: LOA".
   Reason: a student on leave should not receive a clearance.
3. Payment date after the export date (3 rows): the row is ACCEPTED and a WARNING
   is written to the log. Reason: the balance decides clearance, and rejecting
   the row would lose a real balance.
   Accepted rows with a payment date after the export date are written to the log with the outcome ACCEPTED_WITH_WARNING.
4. Duplicates: the first record is kept, later ones are rejected.
5. Missing data fails closed. If no Library file has been imported yet, every
   student is on HOLD ("Library data not yet imported"); after an import, a
   student with no card is CLEARED ("No borrower record", see Decision 1). If no
   Accounting file has been imported yet, every student is on HOLD ("Accounting
   data not yet imported"); after an import, a student with no row is on HOLD
   ("No accounting record"). Reason: a missing file or a missing account must
   never produce a clearance.

## 8. Reject log format
One line per problem: timestamp, source file, record id (card number or
row-N for a CSV line), student_id, reason code, detail, outcome.

Reason codes: BAD_STUDENT_ID, NOT_IN_REGISTRAR, BAD_NAME_FORMAT, UNKNOWN_PROGRAM,
BAD_DATE, BAD_NUMBER, NEGATIVE_AMOUNT, DUPLICATE, BAD_ROW.

Warnings use the code FUTURE_PAYMENT_DATE. The last column, outcome, is
REJECTED or ACCEPTED_WITH_WARNING.

Values copied into the log are cleaned: control characters become spaces, text
is cut at 200 characters, and a leading = + - @ gets an apostrophe so
spreadsheets do not run it as a formula.

## 9. Expected results on the starter files
(To be confirmed when the importers exist.)

| File | Records | Accepted | Rejected |
|---|---|---|---|
| library_export_2026-11-20.xml | 29 | 25 | 4 (LIB-0026, 0027, 0028, 0029) |
| accounting_balances_2026-11-20.csv | 42 | 40 | 2 (2023-55555, and the last corrupted row) |

## 10. Overall status
Each student has three office statuses: REGISTRAR (HOLD unless ENROLLED), LIBRARY
and ACCOUNTING. The overall status is CLEARED only if all three are CLEARED. It is
computed when requested and never stored, so it cannot be out of date.