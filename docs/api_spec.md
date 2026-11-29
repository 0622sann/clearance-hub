# Hub REST API Specification

Base URL (local): `http://127.0.0.1:8000`. All bodies are JSON. Interactive docs: `/docs`.
Machine-readable copy: `docs/openapi.json`.

## Conventions

- **Authentication:** `POST /login` returns a token. Send it as `Authorization: Bearer <token>`.
  Tokens last 30 minutes and are stored hashed on the server.
- **Roles:** `student` and `staff`. A staff account has an office, which sets what it may do:

  | Staff account | Office | Sign off or hold | Download the report | Look up students, verify slips |
  |---|---|---|---|---|
  | `staff_registrar` | REGISTRAR | no (403) | yes | yes |
  | `staff_library` | LIBRARY | Library only | no (403) | yes |
  | `staff_accounting` | ACCOUNTING | Accounting only | no (403) | yes |

  Login returns the office (`null` for students). The three office accounts are the only staff accounts the
  Hub creates. Each has its own page in the client. A staff account with no office gets no page.
  A refused action writes nothing to the audit log.
- **Check order on every protected endpoint:** token (401), then role (403), then input (422).
- **Errors:** `{"detail": "..."}`. Validation errors (422) list `loc`, `msg` and `type`; the rejected input
  is never echoed back.
- **Every response** carries `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`.
- **Input rules (allow-lists):** student ID `^\d{4}-\d{5}$`; username 3-32 characters of letters,
  digits, `.`, `_`, `-`; password 1-128 characters; office is `LIBRARY` or `ACCOUNTING`; hold reason
  3-200 characters; sign-off note up to 200 characters; report format is `csv` or `json`;
  unknown fields in a request body are rejected.

## Endpoint summary

| # | Method | Path | Role | Success | Errors |
|---|---|---|---|---|---|
| 1 | POST | `/login` | anyone | 200 | 401, 422 |
| 2 | POST | `/logout` | logged in | 204 | 401 |
| 3 | GET | `/me/status` | student | 200 | 401, 403 |
| 4 | GET | `/students/{student_id}/status` | staff, or that student | 200 | 401, 403, 404, 422 |
| 5 | POST | `/students/{student_id}/signoff` | staff (Library or Accounting account) | 201 | 401, 403, 404, 409, 422 |
| 6 | POST | `/students/{student_id}/hold` | staff (Library or Accounting account) | 201 | 401, 403, 404, 422 |
| 7 | GET | `/deadline` | logged in | 200 | 401, 503 |
| 8 | GET | `/reports/registrar?format=csv\|json` | staff (Registrar account) | 200 | 401, 403, 422 |
| 9 | GET | `/me/slip` | student | 200 | 401, 403, 409, 503 |
| 10 | POST | `/slips/verify` | staff | 200 | 401, 403, 422, 503 |

## 1. POST /login

Request: `{"username": "staff_library", "password": "..."}`

Response 200:

```json
{"token": "er556ZNK...", "expires_at": "2026-11-27T06:30:49+00:00",
 "username": "staff_library", "role": "staff", "student_id": null, "office": "LIBRARY"}
```

Errors: 401 `{"detail": "invalid username or password"}` (the same message for a wrong password, an
unknown user and a locked account); 422 for a malformed body. After 5 wrong passwords the account is
locked for 15 minutes.

## 2. POST /logout

No body. Response 204 (empty). The token stops working immediately.

## 3. GET /me/status

Response 200 (a student's own status):

```json
{"student_id": "2023-13093", "name": "Mendoza, Kevin", "program_code": "AGRI", "year_level": 4,
 "overall": "HOLD",
 "offices": [
   {"office": "REGISTRAR", "status": "CLEARED", "reason": "", "amount": ""},
   {"office": "LIBRARY", "status": "CLEARED", "reason": "Signed off by staff: book returned", "amount": "",
    "by": "staff", "at": "2026-11-27T06:00:50.088795+00:00"},
   {"office": "ACCOUNTING", "status": "HOLD", "reason": "Balance 3200.25", "amount": "3200.25"}]}
```

`by` and `at` appear only when a staff decision applies. A staff account gets 403, since it has no personal status.

## 4. GET /students/{student_id}/status

Same response as `/me/status`. Staff may ask for any student. A student may ask only for themselves.
Authorization is checked before the lookup, so a student gets 403 for any other ID, whether or not it
exists. Staff get 404 for an unknown student. A malformed ID gives 422.

## 5. POST /students/{student_id}/signoff

Request: `{"office": "LIBRARY", "note": "book returned"}` (`note` is optional).

Response 201: `{"action_id": 2, "status": { ...the student's updated status, as above... }}`

A sign-off counts only if it is newer than the latest import of that office. A sign-off for an office
with no imported data gives 409 `{"detail": "no ACCOUNTING data has been imported yet, so there is nothing to sign off"}`.
The staff name stored is the logged-in user; a `by` field in the body is rejected (422).

## 6. POST /students/{student_id}/hold

Request: `{"office": "ACCOUNTING", "reason": "cheque bounced"}`

Response 201:

```json
{"action_id": 3, "status": {"...": "...",
  "offices": [{"office": "ACCOUNTING", "status": "HOLD", "reason": "Staff hold: cheque bounced",
               "amount": "3200.25", "by": "staff", "at": "2026-11-27T06:00:50.097250+00:00"}]}}
```

A hold stays until staff sign off that office again, even after new imports.

## 7. GET /deadline

Response 200 (5 working days from 2026-11-23, skipping weekends and Philippine holidays):

```json
{"start_date": "2026-11-23", "working_days": 5, "deadline": "2026-12-01",
 "holidays_skipped": ["2026-11-30"], "source": "api"}
```

`source` is `api` when the holiday service answered and `cache` when the saved copy was used.
If neither is available the answer is 503 `{"detail": "holiday data is unavailable right now"}`.
The result is cached for 10 minutes.

## 8. GET /reports/registrar?format=csv|json

Response 200, `format=json` (default):

```json
{"generated_at": "2026-11-27T06:00:50+00:00", "count": 40,
 "rows": [{"student_id": "2023-***27", "program": "IS", "year_level": 4, "overall": "HOLD",
           "registrar": "CLEARED", "library": "CLEARED", "accounting": "HOLD"}]}
```

`format=csv` returns `text/csv` as a download (`clearance_report_YYYYMMDD.csv`):

```
student_id,program,year_level,overall,registrar,library,accounting
2023-***27,IS,4,HOLD,CLEARED,CLEARED,HOLD
```

IDs are masked (`2023-***27`). The report carries no names, e-mails, reasons or amounts. Rows are sorted
by the displayed values only, so the order does not reveal the hidden digits. Any format other than
`csv` or `json` gives 422.

## Error examples

| Status | When | Body |
|---|---|---|
| 401 | no token | `{"detail": "missing token"}` |
| 401 | expired token | `{"detail": "token expired"}` |
| 401 | wrong password | `{"detail": "invalid username or password"}` |
| 403 | student asks for another student | `{"detail": "you may only view your own clearance status"}` |
| 403 | student calls a staff endpoint | `{"detail": "your role is not allowed to do this"}` |
| 403 | office-limited staff acts on the other office | `{"detail": "your account may only act on the LIBRARY office"}` |
| 403 | Registrar account signs off or holds | `{"detail": "the Registrar account can only download the report"}` |
| 403 | Library or Accounting account asks for the report | `{"detail": "only the Registrar account may download the report"}` |
| 404 | staff ask for an unknown student | `{"detail": "student not found"}` |
| 409 | sign-off with nothing imported | `{"detail": "no LIBRARY data has been imported yet, so there is nothing to sign off"}` |
| 422 | bad student ID | `{"detail": [{"loc": ["path", "student_id"], "msg": "String should match pattern '^\\d{4}-\\d{5}$'", "type": "string_pattern_mismatch"}]}` |
| 503 | no holiday data at all | `{"detail": "holiday data is unavailable right now"}` |



## 9. GET /me/slip

Returns a signed clearance slip for a student whose every office is CLEARED.

Response 200:

```json
{"token": "eyJleHAiOjE3OTU4ODg2…", "issued_at": "2026-11-27T17:56:44+00:00",
 "expires_at": "2026-11-28T17:56:44+00:00", "qr_svg": "<svg width=\"57mm\" height=\"57mm\" …"}
```

The token is `base64url(payload).base64url(HMAC-SHA256)`. The payload holds only the student ID, issue
time, expiry, a random id and a version number: no name and no status. `qr_svg` is the token as an
inline SVG QR code. Slips last 24 hours (`SLIP_TTL_HOURS`) and are signed with `SLIP_HMAC_KEY`, a key
separate from the import-signing key.

Errors: 409 `{"detail": "a clearance slip is available only when every office is CLEARED"}`;
403 for staff accounts; 503 if no slip key is configured.

## 10. POST /slips/verify

Request (staff only): `{"token": "eyJleHAiOjE3OTU4ODg2…"}` (20 to 800 characters).

Response 200, always a verdict. A genuine slip for a student who is still cleared:

```json
{"valid": true, "reason": "ok", "student_id": "2023-24935", "name": "Reyes, Vincent",
 "program_code": "EDMATH", "issued_at": "2026-11-27T17:56:44+00:00",
 "expires_at": "2026-11-28T17:56:44+00:00"}
```

| `valid` | `reason` | Meaning | Student details in the response |
|---|---|---|---|
| true | `ok` | Genuine, unexpired, and the student is cleared right now | yes |
| false | `malformed` | Not a slip | no |
| false | `bad_signature` | Forged, edited, or signed with another key | no |
| false | `expired` | Genuine but past its expiry | yes |
| false | `no_longer_cleared` | Genuine, but the student has a hold now | yes |
| false | `unknown_student` | Genuine, but the Registrar no longer lists the student | no name |

Verification re-checks the student's live status, so a hold placed after the slip was issued
invalidates it immediately. The signature is checked before the payload is read. A request that is not
valid JSON, has extra fields, or a token of the wrong length gets 422. Students get 403.