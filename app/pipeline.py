"""R1: process the drop folder in one run.

Order of work (this order is deliberate):
  1. verify every data file: size, manifest signature, file hash, replay
     -> bad files go to quarantine/ straight away (no network needed for that)
  2. sync the Registrar masterlist
     -> if this fails, NOTHING is imported and the verified files stay where they are
  3. import each verified file, then move it to archive/
A timestamped log is written for every run.
"""
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app import clearance, store
from app.manifest import ManifestError, ManifestMissing, ReplayDetected, verify_file
from app.registrar_client import RegistrarError
from importers.accounting import AccountingFileError, map_accounting
from importers.common import write_reject_log
from importers.library import LibraryFileError, map_library

# file extension -> (source named in the manifest, importer, error that importer raises)
IMPORTERS = {
    ".xml": ("library", map_library, LibraryFileError),
    ".csv": ("accounting", map_accounting, AccountingFileError),
}
MAX_FILE_BYTES = 10 * 1024 * 1024


@dataclass
class Settings:
    drop_dir: Path
    archive_dir: Path
    quarantine_dir: Path
    log_dir: Path
    hmac_key: str


@dataclass
class RunReport:
    imported: list = field(default_factory=list)      # file names imported and archived
    quarantined: list = field(default_factory=list)   # (file name, reason)
    waiting: list = field(default_factory=list)       # left in place on purpose
    ignored: list = field(default_factory=list)       # not our kind of file
    students_synced: int = 0
    overall: dict = field(default_factory=dict)       # CLEARED / HOLD counts after the run
    error: str = ""
    log_file: str = ""

    @property
    def ok(self):
        return not self.error and not self.quarantined


class FileRejected(Exception):
    """A file failed a check that is not about its manifest."""


class RunLog:
    """A plain text log, one timestamped line per event."""

    def __init__(self, path, echo=False):
        self.path = Path(path)
        self.echo = echo

    def _write(self, level, message):
        text = re.sub(r"[\x00-\x1f\x7f]", " ", str(message))      # no log-line injection
        line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} {level:<7} {text}"
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self.echo:
            print(line)

    def info(self, message):
        self._write("INFO", message)

    def warning(self, message):
        self._write("WARNING", message)

    def error(self, message):
        self._write("ERROR", message)


def _move_pair(path, target_dir, stamp):
    """Move a data file and its manifest together; never overwrite anything."""
    target_dir.mkdir(parents=True, exist_ok=True)
    sources = [p for p in (path, Path(str(path) + ".manifest.json")) if p.exists()]
    prefix, n = stamp, 0
    while any((target_dir / f"{prefix}_{p.name}").exists() for p in sources):
        n += 1
        prefix = f"{stamp}-{n}"
    moved = []
    for src in sources:
        dest = target_dir / f"{prefix}_{src.name}"
        shutil.move(str(src), str(dest))
        moved.append(dest)
    return moved


def _quarantine(path, settings, stamp, reason, log, report):
    moved = _move_pair(path, settings.quarantine_dir, stamp)
    if moved:
        reason_file = moved[0].with_name(moved[0].name + ".reason.txt")
        reason_file.write_text(reason + "\n", encoding="utf-8")
    report.quarantined.append((path.name, reason))
    log.error(f"{path.name}: QUARANTINED - {reason}")


def _discover(settings, log, report):
    """List the data files to process (oldest name first); note everything else."""
    files = []
    for path in sorted(Path(settings.drop_dir).iterdir()):
        if path.is_symlink() or not path.is_file():
            continue
        if path.name.startswith("."):                  # .gitkeep and other hidden files are not ours
            continue
        if path.name.endswith(".manifest.json"):
            data_file = path.with_name(path.name[: -len(".manifest.json")])
            if not data_file.exists():
                log.warning(f"{path.name}: manifest without a data file, left in place")
            continue
        if path.suffix.lower() in IMPORTERS:
            files.append(path)
        else:
            log.warning(f"{path.name}: ignored (only .xml and .csv files are processed)")
            report.ignored.append(path.name)
    return files


def _verify(path, settings, seen):
    if path.stat().st_size > MAX_FILE_BYTES:
        raise FileRejected("file is larger than the allowed size")
    manifest = verify_file(path, settings.hmac_key, seen)
    source, mapper, file_error = IMPORTERS[path.suffix.lower()]
    if manifest["source"] != source:
        raise FileRejected(f"manifest says '{manifest['source']}' but a {path.suffix.lower()} "
                           f"file must be '{source}'")
    return path, manifest, mapper, file_error


def run_import(settings, conn, seen, registrar_client, now=None, echo=False):
    now = now or datetime.now()
    stamp = now.strftime("%Y%m%dT%H%M%S")
    Path(settings.log_dir).mkdir(parents=True, exist_ok=True)
    log_path = Path(settings.log_dir) / f"import_{stamp}.log"
    log = RunLog(log_path, echo=echo)
    report = RunReport(log_file=str(log_path))
    log.info("run started")

    # 1. verify everything before trusting anything
    verified = []
    for path in _discover(settings, log, report):
        try:
            verified.append(_verify(path, settings, seen))
        except ManifestMissing:
            log.warning(f"{path.name}: no manifest yet, left in place for the next run")
            report.waiting.append(path.name)
        except (ManifestError, FileRejected) as exc:
            _quarantine(path, settings, stamp, f"{type(exc).__name__}: {exc}", log, report)

    # 2. the Registrar is the master record
    try:
        students = registrar_client.fetch_all_students()
        store.sync_students(conn, students)
    except (RegistrarError, ValueError) as exc:
        report.error = f"Registrar sync failed: {exc}"
        log.error(report.error)
        log.error("nothing was imported; verified files stay in the drop folder for the next run")
        return report
    report.students_synced = len(students)
    registrar = {s["student_id"]: s for s in students}
    log.info(f"synced {len(students)} students from the Registrar")

    # 3. import, then archive (oldest file name first, so the newest file wins)
    for path, manifest, mapper, file_error in verified:
        try:
            result = mapper(path, registrar)
        except file_error as exc:
            _quarantine(path, settings, stamp, f"unreadable file: {exc}", log, report)
            continue
        processed = len(result.records) + result.rejected_records
        if processed != manifest["record_count"]:
            _quarantine(path, settings, stamp,
                        f"record count mismatch: manifest says {manifest['record_count']}, "
                        f"file has {processed}", log, report)
            continue

        store.save_import(conn, manifest, result)
        try:
            seen.record(manifest)
        except ReplayDetected:
            log.warning(f"{path.name}: nonce was already recorded by another run")
        write_reject_log(result.rejects, Path(settings.log_dir) / "reject_log.csv", warnings=result.warnings)
        moved = _move_pair(path, settings.archive_dir, stamp)
        report.imported.append(path.name)
        log.info(f"{path.name}: accepted {len(result.records)}, rejected {result.rejected_records}, "
                 f"warnings {len(result.warnings)}; archived as {moved[0].name if moved else '?'}")

    report.overall = dict(Counter(s["overall"] for s in clearance.compute_all(conn)))
    log.info(f"run finished: {len(report.imported)} imported, {len(report.quarantined)} quarantined, "
             f"{len(report.waiting)} waiting; overall {report.overall}")
    return report