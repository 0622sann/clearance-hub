# DNSC e-Clearance Hub

A small system for IT312 that gives each student one clearance status per office (Registrar, Library, Accounting / Cashier) and overall. It pulls the official student list from the Registrar API, imports the Library XML and Accounting CSV exports, and serves a secured REST API with a mobile-friendly web client and a signed QR clearance slip.

Track A (assigned case). All student, Library and Accounting data is synthetic, and the Registrar is the provided mock server.

## What it does

- Verifies each import file against an HMAC-signed manifest, quarantines tampered or replayed files, and logs every run.
- Maps the Library XML and Accounting CSV to one clearance record and logs every rejected record with a reason (`logs/reject_log.csv`).
- Computes each office's status (CLEARED or HOLD with a reason) and the overall status.
- Sets the clearance deadline from the Nager.Date public holidays API, skipping weekends and Philippine holidays.
- Serves a REST API (10 endpoints, see `docs/api_spec.md`) with a web client at `/app/`.
- Gives each cleared student a signed QR slip that staff can verify.
- Downloads the Registrar report as CSV or JSON, with masked student IDs.

## Requirements

- Python 3 and `pip`
- Windows Command Prompt commands are shown. On macOS or Linux use `source venv/bin/activate` and `/` in paths.

## Setup

1. Create and activate a virtual environment, then install the packages:

   ```
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Create your settings file. Copy `.env.example` to `.env`, then replace every `change-me` with your own value:

   ```
   copy .env.example .env
   ```

   Make a random key for each `*_HMAC_KEY` and for the API key with:

   ```
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

   Never commit `.env`. It is listed in `.gitignore`.

## Settings (names only)

Set these in `.env`. The file `.env.example` lists them with placeholder values.

| Setting | Required | Purpose |
|---|---|---|
| `IMPORT_HMAC_KEY` | yes | Key that signs and checks import manifests |
| `REGISTRAR_API_KEY` | yes | API key for the Registrar API |
| `REGISTRAR_BASE_URL` | yes | Base URL of the Registrar API (the mock runs at `http://127.0.0.1:8001/api/v1`) |
| `SEED_STAFF_PASSWORD` | yes | Password given to the three staff accounts when they are created |
| `SEED_STUDENT_PASSWORD` | yes | Password given to the student accounts when they are created |
| `SLIP_HMAC_KEY` | yes | Key that signs clearance slips (at least 32 characters) |
| `CLEARANCE_START_DATE` | yes | First day of the clearance period, for example `2026-11-23` |
| `CLEARANCE_WORKING_DAYS` | no | Working days allowed for clearance (default 5) |
| `SLIP_TTL_HOURS` | no | Hours a slip stays valid (default 24) |
| `HUB_DB_PATH` | no | Database file (default `hub.db`) |
| `HUB_HOST`, `HUB_PORT` | no | Where the server listens (default `127.0.0.1` and `8000`) |

## Run it

Use separate Command Prompt windows, each in the project folder with `(venv)` active.

1. Start the mock Registrar and leave it running:

   ```
   python run_mock_registrar.py
   ```

2. Put signed sample files in the drop folder, then import them. The import also syncs the student list from the Registrar:

   ```
   python scripts\prepare_demo.py
   python run_import.py
   ```

   Exit code 0 means success, and 1 means a file was quarantined or the Registrar failed. Logs are written to `logs\`, processed files go to `archive\` and rejected files to `quarantine\`.

3. Create the accounts (run this after the first import, because students come from the Registrar):

   ```
   python scripts\seed_users.py
   ```

4. Start the Hub and leave it running:

   ```
   python run_server.py
   ```

   - Web client: `http://127.0.0.1:8000/app/`
   - Interactive API documentation: `http://127.0.0.1:8000/docs`

## Accounts

Passwords come from `.env`. They are never written in this repository.

| Account | Username | Password setting | What it can do |
|---|---|---|---|
| Student | the student's ID, for example `2026-12345` | `SEED_STUDENT_PASSWORD` | See own status, deadline and QR slip |
| Registrar staff | `staff_registrar` | `SEED_STAFF_PASSWORD` | Look up students, verify slips, download the CSV and JSON report |
| Library staff | `staff_library` | `SEED_STAFF_PASSWORD` | Look up students, verify slips, place holds and sign off the Library only |
| Accounting staff | `staff_accounting` | `SEED_STAFF_PASSWORD` | Look up students, verify slips, place holds and sign off the Accounting only |

There are two roles, `student` and `staff`. Each staff account belongs to one office, and the server refuses actions outside it. Each account has its own page in the web client.

## Tests and checks

```
python -m pytest -q
python scripts\check_secrets.py
```

The second command checks the tracked files and the Git history for the values in your `.env`. Run it before every push, and push only if it prints `PASS`.

## Security notes

- **Secrets.** All keys and passwords are read from `.env`, which is never committed. `.env.example` lists the setting names with placeholder values only.
- **Passwords and tokens.** Passwords are stored as salted PBKDF2 hashes. Login tokens expire and are stored hashed. Repeated wrong passwords lock the account for a short time.
- **Input.** Every request body, query parameter and imported file is checked against an allow-list. All database queries are parameterized.
- **Import files.** Each file needs a valid HMAC-signed manifest. Tampered files and files that were already imported are rejected.
- **Reports.** Student IDs in the report are masked.

### HTTPS

The demo runs the Hub on plain HTTP at `http://127.0.0.1:8000`, which only the same computer can reach. Plain HTTP is acceptable for that local demo only. Deployed anywhere else, the Hub must be served over HTTPS, because logins, bearer tokens and clearance slips would otherwise be readable on the network.

Deployment plan:

- Put a reverse proxy (for example Nginx or Caddy) in front of the Hub. The proxy holds the TLS certificate (for example a free Let's Encrypt one), serves port 443, redirects port 80 to HTTPS, and forwards requests to the Hub on `127.0.0.1`.
- Keep the Hub itself on `127.0.0.1` (leave `HUB_HOST` unset), so it can only be reached through the proxy.
- Add the `Strict-Transport-Security` header at the proxy, so browsers refuse to fall back to HTTP.
- A cloud host that provides HTTPS automatically is an alternative.

To test from a phone on the same Wi-Fi, set `HUB_HOST=0.0.0.0` temporarily. That is plain HTTP, so use only your own private network, and remove the setting afterwards.

## Documentation

- `docs/api_spec.md` and `docs/openapi.json`: the API specification
- `docs/mapping_spec.md`: field mapping and reject reasons
- `mock_registrar/`: the provided mock Registrar
- `starter_data/` and `tamper_tests/`: sample files from the starter kit

## Not included

- A scheduled daily HOLD summary (R2) is not built. It is optional for the individual track.
- No admin role and no Student Affairs source.
