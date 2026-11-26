import csv
import json
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import db, pipeline
from app.manifest import SeenManifests, sign
from app.pipeline import Settings, run_import
from app.registrar_client import RegistrarUnavailable

ROOT = Path(__file__).resolve().parent.parent
STARTER = ROOT / "starter_data"
KEY = "pipeline-test-key-not-a-real-secret"       # dummy value used only by the tests
LIB, ACC = "library_export_2026-11-20.xml", "accounting_balances_2026-11-20.csv"
NOW = datetime(2026, 11, 24, 9, 0, 0)


def starter_students():
    data = json.loads((ROOT / "mock_registrar" / "registrar_students.json").read_text(encoding="utf-8"))
    return data["students"]


class FakeRegistrar:
    def __init__(self, students=None, error=None):
        self.students = starter_students() if students is None else students
        self.error = error

    def fetch_all_students(self):
        if self.error:
            raise self.error
        return self.students


@pytest.fixture
def env(tmp_path):
    settings = Settings(drop_dir=tmp_path / "drop", archive_dir=tmp_path / "archive",
                        quarantine_dir=tmp_path / "quarantine", log_dir=tmp_path / "logs", hmac_key=KEY)
    settings.drop_dir.mkdir()
    conn = db.connect(tmp_path / "hub.db")
    yield SimpleNamespace(settings=settings, conn=conn, seen=SeenManifests(tmp_path / "hub.db"), tmp=tmp_path)
    conn.close()


def drop(env, name, content=None, key=KEY, source=None, count=None, nonce=None):
    """Put a data file and a correctly signed manifest into the drop folder."""
    content = (STARTER / name).read_bytes() if content is None else content
    path = env.settings.drop_dir / name
    path.write_bytes(content)
    if source is None:
        source = "library" if name.endswith(".xml") else "accounting"
    if count is None:
        count = content.count(b"<borrower ") if name.endswith(".xml") else max(len(content.splitlines()) - 1, 0)
    manifest = {"file": name, "source": source, "sha256": __import__("hashlib").sha256(content).hexdigest(),
                "record_count": count, "created_at": "2026-11-20T22:00:00+08:00",
                "nonce": nonce or secrets.token_hex(16)}
    manifest["signature"] = sign(manifest, key)
    Path(str(path) + ".manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def run(env, registrar=None, now=NOW):
    return run_import(env.settings, env.conn, env.seen, registrar or FakeRegistrar(), now=now)


def names(folder):
    return sorted(p.name for p in Path(folder).iterdir()) if Path(folder).exists() else []


def count(env, sql):
    return env.conn.execute(sql).fetchone()[0]


# ---------- the normal run ----------

def test_genuine_files_are_imported_and_archived(env):
    drop(env, LIB)
    drop(env, ACC)
    report = run(env)
    assert report.ok and sorted(report.imported) == [ACC, LIB]
    assert names(env.settings.drop_dir) == []                       # the drop folder is empty again
    assert count(env, "SELECT COUNT(*) FROM clearance WHERE office = 'LIBRARY'") == 25
    assert count(env, "SELECT COUNT(*) FROM clearance WHERE office = 'ACCOUNTING'") == 40
    assert count(env, "SELECT COUNT(*) FROM import_log") == 2
    assert report.overall == {"HOLD": 29, "CLEARED": 11}


def test_archive_keeps_each_manifest_with_its_file_and_stamps_the_names(env):
    drop(env, LIB)
    run(env)
    assert names(env.settings.archive_dir) == [f"20261124T090000_{LIB}", f"20261124T090000_{LIB}.manifest.json"]


def test_every_run_writes_a_timestamped_log(env):
    drop(env, LIB)
    report = run(env)
    log = Path(report.log_file)
    assert log.name == "import_20261124T090000.log"
    lines = log.read_text(encoding="utf-8").splitlines()
    assert all(re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", line) for line in lines)
    text = "\n".join(lines)
    assert "run started" in text and "accepted 25, rejected 4" in text and "run finished" in text


def test_rejects_and_warnings_reach_the_reject_log(env):
    drop(env, LIB)
    drop(env, ACC)
    run(env)
    rows = list(csv.DictReader((env.settings.log_dir / "reject_log.csv").open(newline="", encoding="utf-8")))
    outcomes = {}
    for row in rows:
        outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    assert outcomes == {"REJECTED": 13, "ACCEPTED_WITH_WARNING": 3}


def test_empty_drop_folder_is_fine(env):
    report = run(env)
    assert report.ok and report.imported == [] and report.students_synced == 40


def test_files_are_processed_oldest_name_first_so_the_newest_wins(env):
    text = (STARTER / LIB).read_text(encoding="utf-8")
    two = "".join(re.findall(r"<borrower .*?</borrower>", text, re.S)[:2])
    older = f'<?xml version="1.0" encoding="UTF-8"?><borrowers>{two}</borrowers>'.encode()
    drop(env, "library_export_2026-11-19.xml", content=older)
    drop(env, LIB)
    run(env)
    assert count(env, "SELECT COUNT(*) FROM clearance WHERE office = 'LIBRARY'") == 25
    order = [r["source_file"] for r in env.conn.execute("SELECT source_file FROM import_log ORDER BY id")]
    assert order == ["library_export_2026-11-19.xml", LIB]


def test_a_newer_file_replaces_the_old_and_same_name_files_never_collide(env):
    drop(env, LIB)
    run(env)
    text = (STARTER / LIB).read_text(encoding="utf-8")
    two = "".join(re.findall(r"<borrower .*?</borrower>", text, re.S)[:2])
    drop(env, LIB, content=f'<?xml version="1.0" encoding="UTF-8"?><borrowers>{two}</borrowers>'.encode())
    run(env)                                                        # same second, same file name
    assert count(env, "SELECT COUNT(*) FROM clearance WHERE office = 'LIBRARY'") == 2
    assert len(names(env.settings.archive_dir)) == 4                # both copies were kept


# ---------- bad files ----------

def test_tampered_file_is_quarantined_and_the_genuine_one_still_imports(env):
    drop(env, LIB)
    path = drop(env, ACC)
    path.write_bytes(path.read_bytes().replace(b"Navarro", b"Navarra", 1))     # changed AFTER signing
    report = run(env)
    assert not report.ok and report.imported == [LIB]
    assert [name for name, _ in report.quarantined] == [ACC]
    assert count(env, "SELECT COUNT(*) FROM clearance WHERE office = 'ACCOUNTING'") == 0
    quarantined = names(env.settings.quarantine_dir)
    assert len(quarantined) == 3 and any(n.endswith(".reason.txt") for n in quarantined)
    reason = next(p for p in env.settings.quarantine_dir.iterdir() if p.name.endswith(".reason.txt"))
    assert "FileAltered" in reason.read_text(encoding="utf-8")


def test_replayed_files_are_quarantined_and_change_nothing(env):
    drop(env, LIB)
    run(env)
    for archived in env.settings.archive_dir.iterdir():              # an attacker re-sends the old files
        original = archived.name.split("_", 1)[1]
        shutil.copyfile(archived, env.settings.drop_dir / original)
    report = run(env, now=datetime(2026, 11, 25, 9, 0, 0))
    assert [name for name, _ in report.quarantined] == [LIB]
    assert "ReplayDetected" in report.quarantined[0][1]
    assert count(env, "SELECT COUNT(*) FROM import_log") == 1


def test_file_signed_with_the_wrong_key_is_quarantined(env):
    drop(env, LIB, key="someone-elses-key")
    report = run(env)
    assert "SignatureInvalid" in report.quarantined[0][1]
    assert count(env, "SELECT COUNT(*) FROM clearance") == 0


def test_manifest_source_must_match_the_file_type(env):
    drop(env, LIB, source="accounting")
    report = run(env)
    assert report.quarantined and "must be 'library'" in report.quarantined[0][1]


def test_wrong_record_count_is_quarantined_and_nothing_is_stored(env):
    drop(env, LIB, count=30)
    report = run(env)
    assert "record count mismatch" in report.quarantined[0][1]
    assert count(env, "SELECT COUNT(*) FROM clearance") == 0
    assert count(env, "SELECT COUNT(*) FROM import_log") == 0


def test_oversized_file_is_quarantined(env, monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_FILE_BYTES", 100)
    drop(env, LIB)
    report = run(env)
    assert "larger than the allowed size" in report.quarantined[0][1]


def test_unreadable_xml_is_quarantined_but_the_other_file_imports(env):
    bomb = b'<?xml version="1.0"?><!DOCTYPE b [<!ENTITY a "boom">]><borrowers>&a;</borrowers>'
    drop(env, LIB, content=bomb, count=0)
    drop(env, ACC)
    report = run(env)
    assert report.imported == [ACC]
    assert "unreadable file" in report.quarantined[0][1]


# ---------- files that are left alone ----------

def test_file_without_a_manifest_waits_and_imports_when_the_manifest_arrives(env):
    path = env.settings.drop_dir / LIB
    path.write_bytes((STARTER / LIB).read_bytes())
    first = run(env)
    assert first.ok and first.waiting == [LIB] and first.imported == []
    assert (env.settings.drop_dir / LIB).exists() and names(env.settings.quarantine_dir) == []
    drop(env, LIB)                                                   # the manifest arrives
    second = run(env, now=datetime(2026, 11, 25, 9, 0, 0))
    assert second.imported == [LIB]


def test_unrecognised_files_are_ignored_and_left_in_place(env):
    (env.settings.drop_dir / "notes.txt").write_text("hello", encoding="utf-8")
    (env.settings.drop_dir / "run.exe").write_bytes(b"MZ")
    report = run(env)
    assert report.ok and sorted(report.ignored) == ["notes.txt", "run.exe"]
    assert names(env.settings.drop_dir) == ["notes.txt", "run.exe"]


def test_manifest_without_a_data_file_is_left_alone(env):
    path = drop(env, LIB)
    path.unlink()
    report = run(env)
    assert report.ok and names(env.settings.drop_dir) == [f"{LIB}.manifest.json"]
    assert "manifest without a data file" in Path(report.log_file).read_text(encoding="utf-8")


# ---------- the Registrar is down ----------

def test_registrar_down_imports_nothing_and_keeps_the_files(env):
    drop(env, LIB)
    report = run(env, registrar=FakeRegistrar(error=RegistrarUnavailable("down")))
    assert not report.ok and "Registrar sync failed" in report.error
    assert (env.settings.drop_dir / LIB).exists() and names(env.settings.archive_dir) == []
    assert count(env, "SELECT COUNT(*) FROM clearance") == 0
    again = run(env, now=datetime(2026, 11, 25, 9, 0, 0))          # the Registrar is back: same files work
    assert again.ok and again.imported == [LIB]


def test_registrar_down_still_quarantines_tampered_files(env):
    path = drop(env, ACC)
    path.write_bytes(path.read_bytes() + b"x")
    report = run(env, registrar=FakeRegistrar(error=RegistrarUnavailable("down")))
    assert report.error and [name for name, _ in report.quarantined] == [ACC]


def test_empty_registrar_list_aborts_the_run(env):
    drop(env, LIB)
    report = run(env, registrar=FakeRegistrar(students=[]))
    assert "Registrar sync failed" in report.error
    assert (env.settings.drop_dir / LIB).exists() and count(env, "SELECT COUNT(*) FROM students") == 0


def test_hidden_files_like_gitkeep_are_skipped_without_a_warning(env):
    (env.settings.drop_dir / ".gitkeep").write_text("", encoding="utf-8")
    report = run(env)
    assert report.ok and report.ignored == []
    assert ".gitkeep" not in Path(report.log_file).read_text(encoding="utf-8")