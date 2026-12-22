"""Case-owned SQLite evidence and bounded, revision-pinned history reads."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import threading
import time
import uuid
from contextlib import contextmanager, closing, nullcontext
from pathlib import Path

from app import scratch
from app.models import AnalysisResult, FileRecord, ScanJob

SCHEMA_VERSION = 3
TERMINAL = frozenset({"done", "cancelled", "error", "interrupted", "complete_with_gaps", "failed"})
_SCHEMA = (
    """CREATE TABLE cases(id TEXT PRIMARY KEY, created_at REAL NOT NULL, status TEXT NOT NULL,
       revision INTEGER NOT NULL DEFAULT 0, matched INTEGER NOT NULL DEFAULT 0, doc TEXT NOT NULL)""",
    "CREATE INDEX cases_date ON cases(created_at DESC,id)",
    """CREATE TABLE case_versions(case_id TEXT NOT NULL REFERENCES cases ON DELETE CASCADE,
       rev INTEGER NOT NULL, doc TEXT NOT NULL, PRIMARY KEY(case_id, rev))""",
    """CREATE TABLE sources(seq INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases ON DELETE CASCADE,
       file_id TEXT NOT NULL, occurrence_id TEXT NOT NULL UNIQUE, parent_id TEXT, first_rev INTEGER NOT NULL,
       display_path TEXT NOT NULL, UNIQUE(case_id,file_id))""",
    "CREATE INDEX sources_page ON sources(case_id,seq,first_rev)",
    """CREATE TABLE source_versions(case_id TEXT NOT NULL, file_id TEXT NOT NULL, rev INTEGER NOT NULL,
       status TEXT NOT NULL, matched INTEGER NOT NULL, doc TEXT NOT NULL,
       PRIMARY KEY(case_id,file_id,rev), FOREIGN KEY(case_id,file_id) REFERENCES sources(case_id,file_id) ON DELETE CASCADE)""",
    """CREATE TABLE artifacts(case_id TEXT NOT NULL, file_id TEXT NOT NULL, id TEXT NOT NULL,
       lead TEXT NOT NULL, rank INTEGER NOT NULL, created REAL NOT NULL, rev INTEGER NOT NULL,
       positive INTEGER NOT NULL, doc TEXT NOT NULL, PRIMARY KEY(case_id,id),
       FOREIGN KEY(case_id,file_id) REFERENCES sources(case_id,file_id) ON DELETE CASCADE)""",
    "CREATE INDEX artifacts_source ON artifacts(case_id,file_id,lead,rank DESC,created DESC,id DESC)",
    "CREATE INDEX artifacts_pass ON artifacts(case_id,rank,file_id)",
    """CREATE TABLE winners(case_id TEXT NOT NULL,file_id TEXT NOT NULL,lead TEXT NOT NULL,id TEXT NOT NULL,
       rank INTEGER NOT NULL,created REAL NOT NULL,positive INTEGER NOT NULL,PRIMARY KEY(case_id,file_id,lead),
       FOREIGN KEY(case_id,id) REFERENCES artifacts(case_id,id) ON DELETE CASCADE)""",
    """CREATE TABLE attempts(seq INTEGER PRIMARY KEY AUTOINCREMENT,case_id TEXT NOT NULL,file_id TEXT NOT NULL,
       lead TEXT NOT NULL,pass_type TEXT NOT NULL,outcome TEXT NOT NULL,rev INTEGER NOT NULL,details TEXT NOT NULL,
       FOREIGN KEY(case_id,file_id) REFERENCES sources(case_id,file_id) ON DELETE CASCADE)""",
    "CREATE INDEX attempts_page ON attempts(case_id,seq,rev)",
    "CREATE INDEX attempts_source ON attempts(case_id,file_id,rev)",
    """CREATE TABLE exports(seq INTEGER PRIMARY KEY AUTOINCREMENT,case_id TEXT NOT NULL,file_id TEXT NOT NULL,
       lead TEXT NOT NULL,path TEXT,sha256 TEXT,error TEXT,rev INTEGER NOT NULL,
       FOREIGN KEY(case_id,file_id) REFERENCES sources(case_id,file_id) ON DELETE CASCADE)""",
    "CREATE INDEX exports_source ON exports(case_id,file_id,rev)",
    """CREATE TABLE removals(case_id TEXT PRIMARY KEY,folder TEXT NOT NULL,files TEXT NOT NULL)""",
)


_IDENTITY_SCHEMA = (
    """CREATE TABLE content_identity(case_id TEXT NOT NULL, file_id TEXT NOT NULL,
       sha256 TEXT NOT NULL CHECK(length(sha256)=64), first_rev INTEGER NOT NULL,
       PRIMARY KEY(case_id,file_id), FOREIGN KEY(case_id,file_id) REFERENCES sources(case_id,file_id) ON DELETE CASCADE)""",
    "CREATE INDEX content_group ON content_identity(case_id,sha256,first_rev)",
)


_PUBLICATION_SCHEMA = """CREATE TABLE IF NOT EXISTS report_publications(
    case_id TEXT PRIMARY KEY REFERENCES cases ON DELETE CASCADE,
    job_doc TEXT NOT NULL, digests TEXT NOT NULL)"""

# Additive extension, created only for an explicitly paired investigation. Old
# databases and local-only investigations need no migration or worker tables.
_AGENT_SCHEMA = """CREATE TABLE IF NOT EXISTS agent_dispatches(
    case_id TEXT NOT NULL, file_id TEXT NOT NULL, lead TEXT NOT NULL, pass_type TEXT NOT NULL,
    task TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL, generation INTEGER NOT NULL,
    workers TEXT NOT NULL, settled INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(case_id,file_id,lead,pass_type),
    FOREIGN KEY(case_id,file_id) REFERENCES sources(case_id,file_id) ON DELETE CASCADE)"""


def _occurrence(job_id, file_id):
    return uuid.uuid5(uuid.NAMESPACE_URL, job_id + "\0" + file_id).hex


def _report_status(job):
    if job.report_path and Path(job.report_path).is_file():
        return "available"
    return "missing" if job.status in TERMINAL else "pending"


class Store:
    """An explicit, reusable handle. Every transaction opens its own connection."""

    def __init__(self, path):
        self.path = Path(path).resolve()
        self._snapshot_capacity = threading.Condition()
        self._snapshot_bytes = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            # A RESERVED lock keeps the old case store stable through backup and migration.
            # DELETE journaling also works on older SQLite builds affected by the WAL reset bug.
            if conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                raise RuntimeError("Unable to acquire the rollback journal for migration")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                if version == SCHEMA_VERSION:
                    return
                if version == 2:
                    self._backup(3)
                    conn.execute(_PUBLICATION_SCHEMA)
                    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    return
                if version == 1:
                    self._backup(2)
                    for sql in _IDENTITY_SCHEMA:
                        conn.execute(sql)
                    conn.execute("""INSERT INTO content_identity SELECT case_id,file_id,
                        json_extract(doc,'$.observed_sha256'),min(rev) FROM source_versions
                        WHERE json_extract(doc,'$.observed_sha256') IS NOT NULL AND
                        json_extract(doc,'$.digest_ranges[0].whole')=1 GROUP BY case_id,file_id""")
                    conn.execute(_PUBLICATION_SCHEMA)
                    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    return
                if version != 0:
                    raise RuntimeError(f"Unknown evidence schema {version}")
                names = {r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )}
                if names and names != {"files", "jobs", "results", "job_files"}:
                    raise RuntimeError("Unrecognized database layout; migration was stopped")
                if names:
                    self._backup()
                for sql in _SCHEMA + _IDENTITY_SCHEMA + (_PUBLICATION_SCHEMA,):
                    conn.execute(sql)
                if names:
                    self._migrate_legacy(conn)
                if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise RuntimeError("Evidence relationships failed integrity verification")
                conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.create_function("casefold", 1, str.casefold, deterministic=True)
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def transaction(self, *, write=False):
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn

    def _backup(self, target_version=1):
        # A second reader includes committed WAL data without backing up from the writer transaction.
        backup = self.path.with_name(self.path.name + f".pre-v{target_version}-" + uuid.uuid4().hex + ".bak")
        partial = backup.with_suffix(".partial")
        try:
            with closing(self.connect()) as src, closing(sqlite3.connect(partial)) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("Legacy backup failed integrity verification")
            os.replace(partial, backup)
        finally:
            partial.unlink(missing_ok=True)

    def _migrate_legacy(self, conn):
        from app.db import _row_to_analysis_result, _row_to_file_record, _row_to_scan_job
        for row in conn.execute("SELECT * FROM jobs"):
            job = _row_to_scan_job(row)
            if hasattr(job, "destination_policy"):
                job.destination_policy = {"destination": "legacy_unknown"}
            self.for_case(job.id)._insert_job(conn, job)
        pairs = conn.execute("SELECT job_id,file_id FROM job_files UNION SELECT job_id,file_id FROM results")
        for job_id, file_id in pairs:
            row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
            if row:
                record = _row_to_file_record(row)
            else:
                record = FileRecord(id=file_id, path="", display_path=file_id, source_archive_id=None,
                                    ext="", size_bytes=0, mime_type=None, mtime=0, is_from_archive=False,
                                    status="error", error_message="Legacy source metadata unavailable")
            record.read_status = "legacy_unverified"
            record.coverage = {"reason": "Historical bytes and extraction coverage were not recorded"}
            self.for_case(job_id)._write_source(conn, record, 0)
        for row in conn.execute("SELECT * FROM results ORDER BY created_at,id"):
            result = _row_to_analysis_result(row)
            self.for_case(result.job_id)._insert_result(conn, result, 0)
        for old, new in (("jobs", "cases"), ("results", "artifacts")):
            if conn.execute(f"SELECT count(*) FROM {old}").fetchone()[0] != conn.execute(f"SELECT count(*) FROM {new}").fetchone()[0]:
                raise RuntimeError("Migration row count mismatch")
        # Retain unassociated catalog entries losslessly in the pre-migration backup.
        for table in ("job_files", "results", "files", "jobs"):
            conn.execute(f"DROP TABLE {table}")

    @contextmanager
    def desktop_owner(self):
        """Hold an OS-enforced, process-lifetime lock across recovery and desktop service."""
        lock_path = self.path.with_name(self.path.name + ".owner")
        with lock_path.open("a+b") as owner:
            if owner.seek(0, os.SEEK_END) == 0:
                owner.write(b"0")
                owner.flush()
            owner.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("Another desktop session owns this case store") from exc
            yield

    def reconcile_interrupted(self):
        """Call once after the desktop has exclusive ownership of this store."""
        from app.log import logger
        from app.output import archive_legacy_partial_publication, discard_preparation

        with self.transaction() as conn:
            pending = {row[0] for row in conn.execute("SELECT case_id FROM report_publications")}
        recovered = 0
        for case_id in sorted(pending):
            try:
                self.for_case(case_id).finish_publication()
                recovered += 1
            except (OSError, ValueError):
                logger.warning("Prepared report could not be published during recovery")

        with self.transaction(write=True) as conn:
            placeholders = ",".join("?" for _ in TERMINAL)
            rows = conn.execute(f"""SELECT * FROM cases WHERE status NOT IN ({placeholders})
                                 OR (status='interrupted' AND json_extract(doc,'$.report_path') IS NULL)""",
                                tuple(TERMINAL)).fetchall()
            for row in rows:
                if row["id"] in pending:
                    continue
                job = ScanJob.from_json(row["doc"])
                if job.status in {"exporting", "cancel_requested", "interrupted"}:
                    try:
                        discard_preparation(job)
                        archive_legacy_partial_publication(job)
                    except (OSError, ValueError):
                        logger.warning("Uncommitted report files could not be reconciled")
                if job.status == "interrupted":
                    continue
                job.status = "interrupted"
                job.report_path = None
                self.for_case(job.id)._update_job(conn, job, row)
                recovered += 1
            return recovered

    def for_case(self, job_id):
        return CaseStore(self, job_id)

    def contains_case(self, job_id):
        with self.transaction() as conn:
            return conn.execute(
                "SELECT 1 FROM cases WHERE id=? UNION ALL SELECT 1 FROM removals WHERE case_id=? LIMIT 1",
                (job_id, job_id),
            ).fetchone() is not None

    @contextmanager
    def reserve_snapshot(self, size, limit, cancelled):
        deadline = time.monotonic() + 30
        with self._snapshot_capacity:
            while self._snapshot_bytes + size > limit:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or (cancelled is not None and cancelled.is_set()):
                    raise ValueError("Shared analysis snapshot capacity is unavailable")
                self._snapshot_capacity.wait(min(remaining, 0.1))
            if cancelled is not None and cancelled.is_set():
                raise ValueError("Source read cancelled before snapshot")
            self._snapshot_bytes += size
        try:
            yield
        finally:
            with self._snapshot_capacity:
                self._snapshot_bytes -= size
                self._snapshot_capacity.notify_all()

    def retry_removals(self):
        with self.transaction() as conn:
            pending = conn.execute("""SELECT r.case_id,coalesce(c.revision,0) FROM removals r
                                      LEFT JOIN cases c ON c.id=r.case_id""").fetchall()
        for case_id, revision in pending:
            try:
                self.for_case(case_id).remove(revision)
            except KeyError:
                # Another retry may have finished the removal.
                continue

    def list_cases(self, limit=50, offset=0, *, q="", group="all"):
        predicates = []
        values = []
        query = q.strip().casefold()
        if query:
            predicates.append("""(instr(casefold(id), ?) > 0 OR EXISTS (
                SELECT 1 FROM json_each(cases.doc, '$.roots') AS root
                WHERE instr(casefold(root.value), ?) > 0))""")
            values.extend((query, query))
        if group in ("active", "history"):
            operator = "NOT IN" if group == "active" else "IN"
            placeholders = ",".join("?" for _ in TERMINAL)
            predicates.append(f"status {operator} ({placeholders})")
            values.extend(TERMINAL)
        where = " WHERE " + " AND ".join(predicates) if predicates else ""
        with self.transaction() as conn:
            total = conn.execute("SELECT count(*) FROM cases" + where, values).fetchone()[0]
            cases = []
            for row in conn.execute("SELECT * FROM cases" + where + " ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                                    (*values, limit, offset)):
                job = self.for_case(row["id"])._job(row)
                cases.append({**job.to_dict(), "report_status": _report_status(job)})
            pending = [{"case_id": row["case_id"], "revision": row["revision"], "files": json.loads(row["files"]), "roots": json.loads(row["roots"] or "[]")}
                       for row in conn.execute("""SELECT r.case_id,r.files,coalesce(c.revision,0) AS revision,
                            json_extract(c.doc,'$.roots') AS roots FROM removals r
                            LEFT JOIN cases c ON c.id=r.case_id ORDER BY r.case_id""")]
            return {"cases": cases, "total": total, "pending_removals": pending}


class CaseStore:
    def __init__(self, store, job_id):
        self.store = store
        self.id = job_id
        self._snapshot_root: Path | None = None

    def _check(self, job_id):
        if job_id != self.id:
            raise ValueError("Case identifier does not match the store handle")

    def _row(self, conn):
        return conn.execute("SELECT * FROM cases WHERE id=?", (self.id,)).fetchone()

    def _advance(self, conn):
        row = self._row(conn)
        if row is None:
            raise KeyError(self.id)
        if row["status"] in TERMINAL:
            raise RuntimeError("This case has already settled")
        revision = row["revision"] + 1
        conn.execute("UPDATE cases SET revision=? WHERE id=?", (revision, self.id))
        return revision

    def _job(self, row):
        job = ScanJob.from_json(row["doc"])
        job.counts["matched"] = row["matched"]
        return job

    def get_job(self, job_id):
        self._check(job_id)
        with self.store.transaction() as conn:
            row = self._row(conn)
            return self._job(row) if row else None

    def _insert_job(self, conn, job):
        self._check(job.id)
        conn.execute("INSERT INTO cases(id,created_at,status,doc) VALUES(?,?,?,?)",
                     (job.id, job.created_at, job.status, job.to_json()))
        conn.execute("INSERT INTO case_versions VALUES(?,?,?)", (job.id, 0, job.to_json()))

    def create_job(self, job):
        with self.store.transaction(write=True) as conn:
            if job.destination_policy.get("destination") in ("agents", "hybrid"):
                conn.execute(_AGENT_SCHEMA)
            self._insert_job(conn, job)

    def reserve_dispatch(self, file_id, lead, depth, fingerprint, worker, previous=None):
        """Fence the previous delivery before authorizing a replacement."""
        key = (self.id, file_id, lead or "", depth)
        task = uuid.uuid4().hex
        with self.store.transaction(write=True) as conn:
            if self._row(conn)["status"] in TERMINAL | {"cancel_requested"}:
                raise RuntimeError("Case closed before dispatch")
            row = conn.execute("""SELECT * FROM agent_dispatches WHERE case_id=? AND file_id=?
                                  AND lead=? AND pass_type=?""", key).fetchone()
            if row:
                if (row["settled"] or row["task"] != previous or row["fingerprint"] != fingerprint
                        or row["generation"] >= 2):
                    raise ValueError("Duplicate or conflicting dispatch")
                workers = [*json.loads(row["workers"]), worker]
                conn.execute("""UPDATE agent_dispatches SET task=?,generation=generation+1,workers=?
                                WHERE task=?""", (task, json.dumps(workers), previous))
            else:
                if previous is not None:
                    raise ValueError("No previous dispatch")
                conn.execute("INSERT INTO agent_dispatches VALUES (?,?,?,?,?,?,1,?,0)",
                             (*key, task, fingerprint, json.dumps([worker])))
        return task

    def _update_job(self, conn, job, old):
        stored = ScanJob.from_json(old["doc"])
        job = job.model_copy()
        for field in ("roots", "intent_ids", "custom_query", "output_folder", "created_at", "destination_policy"):
            if hasattr(stored, field):
                setattr(job, field, getattr(stored, field))
        job.counts = dict(job.counts, matched=old["matched"])
        for name in ("scanned", "source_errors", "observed_sources", "read_sources",
                     "assessed_sources", "assessed_targets", "successful_passes", "copy_bytes"):
            if name in stored.counts:
                job.counts[name] = stored.counts[name]
        job.counts["errored"] = max(job.counts.get("source_errors", 0), job.counts.get("errored", 0))
        job.counts["total"] = max(job.counts.get("observed_sources", 0), job.counts.get("total", 0))
        rev = self._advance(conn)
        conn.execute("UPDATE cases SET doc=?,status=? WHERE id=?", (job.to_json(), job.status, self.id))
        conn.execute("INSERT INTO case_versions VALUES(?,?,?)", (job.id, rev, job.to_json()))

    def update_job(self, job):
        self._check(job.id)
        with self.store.transaction(write=True) as conn:
            row = self._row(conn)
            if not row:
                raise KeyError(job.id)
            if row["status"] not in TERMINAL:
                self._update_job(conn, job, row)

    def commit_publication(self, job, digests):
        """Record a fully prepared generation while the case is still exporting."""
        self._check(job.id)
        with self.store.transaction(write=True) as conn:
            row = self._row(conn)
            if not row or row["status"] != "exporting" or job.status not in TERMINAL:
                raise RuntimeError("Only an exporting case can commit a terminal report")
            conn.execute("INSERT INTO report_publications VALUES (?,?,?)",
                         (self.id, job.to_json(), json.dumps(digests)))

    def has_committed_publication(self):
        with self.store.transaction() as conn:
            return conn.execute("SELECT 1 FROM report_publications WHERE case_id=?", (self.id,)).fetchone() is not None

    def finish_publication(self):
        """Promote all reports, then publish the terminal state and consume the journal."""
        from app.output import promote_publication

        with self.store.transaction() as conn:
            pending = conn.execute("SELECT * FROM report_publications WHERE case_id=?", (self.id,)).fetchone()
        if pending is None:
            return
        job = ScanJob.from_json(pending["job_doc"])
        promote_publication(job, json.loads(pending["digests"]))
        with self.store.transaction(write=True) as conn:
            self._update_job(conn, job, self._row(conn))
            conn.execute("DELETE FROM report_publications WHERE case_id=?", (self.id,))

    def _save_count_changes(self, conn, revision, **changes):
        row = self._row(conn)
        job = self._job(row)
        for key, delta in changes.items():
            job.counts[key] = job.counts.get(key, 0) + delta
        job.counts["total"] = max(job.counts.get("total", 0), job.counts.get("observed_sources", 0))
        job.counts["errored"] = max(job.counts.get("errored", 0), job.counts.get("source_errors", 0))
        doc = job.to_json()
        conn.execute("UPDATE cases SET doc=? WHERE id=?", (doc, self.id))
        conn.execute("""INSERT INTO case_versions VALUES(?,?,?) ON CONFLICT(case_id,rev)
                        DO UPDATE SET doc=excluded.doc""", (self.id, revision, doc))

    def _latest(self, conn, file_id):
        return conn.execute("""SELECT * FROM source_versions WHERE case_id=? AND file_id=?
                               ORDER BY rev DESC LIMIT 1""", (self.id, file_id)).fetchone()

    def _write_source(self, conn, record, rev):
        record.occurrence_id = _occurrence(self.id, record.id)
        previous = self._latest(conn, record.id)
        if previous is None:
            conn.execute("""INSERT INTO sources(case_id,file_id,occurrence_id,parent_id,first_rev,display_path)
                            VALUES(?,?,?,?,?,?)""",
                         (self.id, record.id, record.occurrence_id, record.source_archive_id, rev, record.display_path))
        else:
            previous_doc = FileRecord.from_json(previous["doc"])
            for field in ("path", "display_path", "size_bytes", "mtime", "source_archive_id", "ext", "is_from_archive"):
                if getattr(record, field) != getattr(previous_doc, field):
                    raise ValueError("A source occurrence cannot change its discovery identity")
            if previous_doc.observed_sha256 and previous_doc.observed_sha256 != record.observed_sha256:
                raise ValueError("An observed source digest cannot change")
        conn.execute("INSERT INTO source_versions VALUES(?,?,?,?,?,?)",
                     (self.id, record.id, rev, record.status, previous["matched"] if previous else 0, record.to_json()))

        newly_read = bool(record.observed_sha256 and not (previous and previous_doc.observed_sha256))
        if newly_read:
            whole = any(r.get("whole") is True and r.get("start") == 0 and r.get("end") == record.size_bytes
                        and r.get("sha256") == record.observed_sha256 for r in record.digest_ranges)
            if whole:
                conn.execute("INSERT INTO content_identity VALUES(?,?,?,?)", (self.id, record.id, record.observed_sha256, rev))

        if rev > 0:
            previous_status = previous["status"] if previous else None
            first_completed = previous_status == "pending" and record.status in {"fast_done", "detailed_done", "error"}
            first_error = False
            if record.error_message and record.status != "skipped":
                first_error = conn.execute("""SELECT 1 FROM source_versions WHERE case_id=? AND file_id=?
                    AND rev<? AND status!='skipped' AND json_extract(doc,'$.error_message') IS NOT NULL LIMIT 1""",
                    (self.id, record.id, rev)).fetchone() is None
            added = int(previous is None and record.status != "skipped") - int(previous_status == "pending" and record.status == "skipped")
            if added or first_completed or first_error or newly_read:
                self._save_count_changes(conn, rev, observed_sources=added, scanned=int(first_completed),
                                         source_errors=int(first_error), read_sources=int(newly_read))

    def upsert_file(self, record):
        with self.store.transaction(write=True) as conn:
            self._write_source(conn, record, self._advance(conn))

    def get_file(self, file_id):
        with self.store.transaction() as conn:
            row = self._latest(conn, file_id)
            return FileRecord.from_json(row["doc"]) if row else None

    def get_files_for_job(self, job_id):
        self._check(job_id)
        with self.store.transaction() as conn:
            rows = conn.execute("""SELECT v.doc FROM sources s JOIN source_versions v
                ON v.case_id=s.case_id AND v.file_id=s.file_id AND v.rev=(SELECT max(x.rev)
                FROM source_versions x WHERE x.case_id=s.case_id AND x.file_id=s.file_id)
                WHERE s.case_id=? ORDER BY s.display_path COLLATE NOCASE,s.file_id""", (self.id,))
            return [FileRecord.from_json(r[0]) for r in rows]

    def _insert_result(self, conn, result, rev):
        self._check(result.job_id)
        lead = result.intent_id or ""
        rank = int(result.pass_type == "detailed")
        positive = int(result.is_match)
        values = (self.id, result.file_id, result.id, lead, rank, result.created_at, rev, positive, result.to_json())
        conn.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?,?)", values)
        conn.execute("""INSERT INTO winners VALUES(?,?,?,?,?,?,?) ON CONFLICT(case_id,file_id,lead)
             DO UPDATE SET id=excluded.id,rank=excluded.rank,created=excluded.created,positive=excluded.positive
             WHERE (excluded.rank,excluded.created,excluded.id)>(winners.rank,winners.created,winners.id)""",
                     (self.id,result.file_id,lead,result.id,rank,result.created_at,positive))
        source = self._latest(conn, result.file_id)
        matched = conn.execute("SELECT max(positive) FROM winners WHERE case_id=? AND file_id=?",
                               (self.id, result.file_id)).fetchone()[0]
        if matched != source["matched"]:
            # The legacy migration builds its initial state at revision zero.
            conn.execute("""INSERT INTO source_versions VALUES(?,?,?,?,?,?) ON CONFLICT(case_id,file_id,rev)
                            DO UPDATE SET matched=excluded.matched""",
                         (self.id, result.file_id, rev, source["status"], matched, source["doc"]))
            conn.execute("UPDATE cases SET matched=matched+? WHERE id=?", (matched-source["matched"], self.id))
            self._save_count_changes(conn, rev)

    def upsert_result(self, result):
        self._check(result.job_id)
        with self.store.transaction(write=True) as conn:
            previous = conn.execute("SELECT doc FROM artifacts WHERE case_id=? AND id=?", (self.id,result.id)).fetchone()
            if previous:
                if previous[0] != result.to_json():
                    raise ValueError("Cannot replace a committed analysis artifact")
                return
            self._insert_result(conn, result, self._advance(conn))

    def matched_count(self):
        with self.store.transaction() as conn:
            return self._row(conn)["matched"]

    def get_results(self, job_id, intent_id=None):
        self._check(job_id)
        with self.store.transaction() as conn:
            sql = "SELECT doc FROM artifacts WHERE case_id=?"
            args = [self.id]
            if intent_id is not None:
                sql += " AND lead=?"
                args.append(intent_id)
            return [AnalysisResult.from_json(r[0]) for r in conn.execute(sql+" ORDER BY created,id", args)]

    def fast_results(self, file_ids=None):
        with self.store.transaction() as conn:
            sql = "SELECT doc FROM artifacts WHERE case_id=? AND rank=0"
            if file_ids is None:
                return [AnalysisResult.from_json(r[0]) for r in conn.execute(sql, (self.id,))]
            ids = sorted(file_ids)
            results = []
            for pos in range(0,len(ids),300):
                batch = ids[pos:pos+300]
                slots = ",".join("?" for _ in batch)
                results.extend(AnalysisResult.from_json(r[0]) for r in conn.execute(
                    sql+f" AND file_id IN ({slots})", [self.id,*batch]))
            return results

    def commit_attempt(self, file_id, intent_id, pass_type, outcome, details, result=None):
        """Publish the outcome and any corresponding accepted verdict in one transaction."""
        if result is not None and (result.file_id, result.intent_id, result.pass_type) != (file_id, intent_id, pass_type):
            raise ValueError("Attempt and verdict do not describe the same work")
        with self.store.transaction(write=True) as conn:
            if details and details.get("agent_task"):
                if result is not None and self._row(conn)["status"] == "cancel_requested":
                    raise InterruptedError("Cancelled before the worker reply was committed")
                changed = conn.execute("""UPDATE agent_dispatches SET settled=1 WHERE case_id=? AND
                    file_id=? AND lead=? AND pass_type=? AND task=? AND settled=0""",
                    (self.id, file_id, intent_id or "", pass_type, details["agent_task"]))
                if changed.rowcount != 1:
                    raise ValueError("Stale or duplicate agent reply")
            rev = self._advance(conn)
            if result is not None:
                existing_leads = conn.execute(
                    "SELECT lead FROM winners WHERE case_id=? AND file_id=?", (self.id, file_id)
                ).fetchall()
                self._insert_result(conn, result, rev)
                self._save_count_changes(conn, rev, assessed_sources=int(not existing_leads),
                                         assessed_targets=int(not any(row[0] == (intent_id or "") for row in existing_leads)),
                                         successful_passes=1)
            conn.execute("""INSERT INTO attempts(case_id,file_id,lead,pass_type,outcome,rev,details)
                            VALUES(?,?,?,?,?,?,?)""",
                         (self.id,file_id,intent_id or "",pass_type,outcome,rev,json.dumps(details or {})))

    def record_attempt(self, file_id, intent_id, pass_type, outcome, details=None):
        self.commit_attempt(file_id, intent_id, pass_type, outcome, details)

    def record_export(self, file_id, intent_id, path, sha256, error, *, size_bytes=0):
        with self.store.transaction(write=True) as conn:
            rev = self._advance(conn)
            spent = self._job(self._row(conn)).counts.get("copy_bytes", 0)
            charge = 0
            if size_bytes and path and sha256 and not error:
                exists = conn.execute("""SELECT 1 FROM exports WHERE case_id=? AND file_id=?
                                         AND path=? AND sha256=? AND error IS NULL LIMIT 1""",
                                      (self.id, file_id, path, sha256)).fetchone()
                if exists is None:
                    charge = size_bytes
            conn.execute("INSERT INTO exports(case_id,file_id,lead,path,sha256,error,rev) VALUES(?,?,?,?,?,?,?)",
                         (self.id,file_id,intent_id or "",path,sha256,error,rev))
            if charge:
                self._save_count_changes(conn, rev, copy_bytes=charge)
            return spent + charge

    @staticmethod
    def _child(row, kind):
        data = dict(row)
        data["intent_id"] = data.pop("lead") or None
        data.pop("case_id")
        if kind == "attempts":
            data["details"] = json.loads(data["details"])
        return data

    def get_attempts(self):
        with self.store.transaction() as conn:
            return [self._child(r,"attempts") for r in conn.execute(
                "SELECT * FROM attempts WHERE case_id=? ORDER BY seq", (self.id,))]

    def get_exports(self):
        with self.store.transaction() as conn:
            return [self._child(r,"exports") for r in conn.execute(
                "SELECT * FROM exports WHERE case_id=? ORDER BY seq", (self.id,))]


    @contextmanager
    def analysis_workspace(self, settings):
        """One crash-recoverable scratch lease shared by the workers of this case."""
        parent = self.store.path.parent / "tmp" / "analysis"
        with scratch.directory(settings, parent, "analysis") as root:
            self._snapshot_root = root
            try:
                yield root
            finally:
                self._snapshot_root = None

    @contextmanager
    def _snapshot(self, settings, suffix):
        # Standalone extraction receives the same guarantees as an orchestrated pass.
        scope = (nullcontext(self._snapshot_root) if self._snapshot_root is not None
                 else scratch.directory(settings, self.store.path.parent / "tmp" / "analysis", "analysis"))
        with scope as root:
            snapshot = root / (uuid.uuid4().hex + suffix)
            try:
                yield snapshot
            finally:
                snapshot.unlink(missing_ok=True)

    def extract(self, record, settings, detail_level, extractor, cancelled=None):
        """Hash and analyze the same private snapshot, with bounded scratch and chunk reads."""
        budget = settings.max_archive_total_mb * 1024 * 1024
        try:
            if record.size_bytes > budget:
                raise ValueError("Source exceeds the configured snapshot byte limit")
            source_path = Path(record.path)
            link_stat = source_path.lstat()
            blocked_attributes = 0x400 | 0x1000 | 0x40000 | 0x400000
            if (not stat.S_ISREG(link_stat.st_mode) or source_path.resolve() != source_path.absolute()
                    or getattr(link_stat, "st_file_attributes", 0) & blocked_attributes):
                raise ValueError("Source became a link, offline placeholder or unsupported object")
            with (
                self.store.reserve_snapshot(record.size_bytes, budget, cancelled),
                self._snapshot(settings, source_path.suffix) as snapshot,
            ):
                digest = hashlib.sha256()
                count = 0
                with open(record.path, "rb") as src, snapshot.open("xb") as dst:
                    before = os.fstat(src.fileno())
                    if not os.path.samestat(link_stat, before) or getattr(before, "st_file_attributes", 0) & blocked_attributes:
                        raise ValueError("Source changed during open")
                    if before.st_mtime != record.mtime:
                        raise ValueError("Source modification time changed since discovery")
                    if not stat.S_ISREG(before.st_mode) or before.st_size != record.size_bytes:
                        raise ValueError("Source changed since discovery")
                    while chunk := src.read(65536):
                        if cancelled is not None and cancelled.is_set():
                            raise ValueError("Source read cancelled during snapshot")
                        count += len(chunk)
                        if count > budget or count > record.size_bytes:
                            raise ValueError("Source grew during snapshot")
                        digest.update(chunk)
                        dst.write(chunk)
                    after = os.fstat(src.fileno())
                    if count != before.st_size or before.st_mtime_ns != after.st_mtime_ns:
                        raise ValueError("Source changed during snapshot")
                identity = digest.hexdigest()
                if record.observed_sha256 and identity != record.observed_sha256:
                    raise ValueError("Source digest changed after its first analysis")
                record.observed_sha256 = identity
                record.digest_ranges = [{"start": 0, "end": count, "sha256": identity, "whole": True}]
                if os.name == "nt":
                    snapshot.chmod(stat.S_IREAD)
                try:
                    payload = extractor(record.model_copy(update={"path": str(snapshot)}), settings, detail_level=detail_level)
                finally:
                    if os.name == "nt":
                        snapshot.chmod(stat.S_IWRITE)
        except (OSError, ValueError) as exc:
            record.read_status = "unreadable"
            record.coverage[detail_level] = {"reason": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
            self.upsert_file(record)
            raise
        record.extractor = extractor.__module__ + "." + extractor.__name__
        record.extractor_version = "1"
        status = "read"
        if payload.metadata.get("error"):
            status = "unreadable"
        elif payload.kind == "metadata_only":
            status = "metadata_only"
        elif payload.truncated:
            status = "partial"
        record.read_status = status
        details = {k: v for k,v in payload.metadata.items() if k in {
            "byte_range","bytes_read","page_count","sheet_count","slide_count","encoding",
            "encoding_fallback","pages_examined","unexamined_ranges","rows_examined","coverage"
        }}
        details.update({"kind": payload.kind, "status": status, "truncated": payload.truncated,
                        "text_characters": len(payload.text_excerpt or ""), "image_count": len(payload.images_b64)})
        if payload.text_excerpt:
            details["text_sha256"] = hashlib.sha256(payload.text_excerpt.encode("utf8")).hexdigest()
        if payload.images_b64:
            import base64
            details["image_sha256"] = [hashlib.sha256(base64.b64decode(image)).hexdigest() for image in payload.images_b64]
        if status == "metadata_only":
            details["reason"] = "Extractor provided metadata only"
        record.coverage[detail_level] = details
        self.upsert_file(record)
        return payload

    def _page_header(self, conn, revision):
        row = self._row(conn)
        if row is None:
            raise KeyError(self.id)
        revision = row["revision"] if revision is None else revision
        if not 0 <= revision <= row["revision"]:
            raise ValueError("Unknown case revision")
        saved = conn.execute("""SELECT doc FROM case_versions WHERE case_id=? AND rev<=?
                                ORDER BY rev DESC LIMIT 1""", (self.id,revision)).fetchone()
        job = ScanJob.from_json(saved[0])
        return {"job": job.to_dict(), "revision": revision, "report_status": _report_status(job)}

    def page_sources(self, *, limit=100, cursor=0, revision=None, q="", status=None, matched=None,
                     sha256=None, lead=None, analysis_pass=None, outcome=None):
        with self.store.transaction() as conn:
            header = self._page_header(conn, revision)
            rev = header["revision"]
            args = [rev,self.id,rev]
            joins = """ FROM sources s JOIN source_versions v ON v.case_id=s.case_id AND v.file_id=s.file_id
                AND v.rev=(SELECT max(x.rev) FROM source_versions x WHERE x.case_id=s.case_id AND x.file_id=s.file_id
                           AND x.rev<=?) WHERE s.case_id=? AND s.first_rev<=?"""
            if sha256:
                joins += """ AND s.file_id IN (SELECT file_id FROM content_identity
                            WHERE case_id=? AND sha256=? AND first_rev<=?)"""
                args.extend([self.id,sha256,rev])
            if q:
                joins += " AND instr(casefold(s.display_path),?)>0"
                args.append(q.casefold())
            if status:
                joins += " AND (v.status=? OR json_extract(v.doc,'$.read_status')=?)"
                args.extend([status,status])
            if matched is not None:
                joins += " AND v.matched=?"
                args.append(int(matched))
            if lead is not None or analysis_pass or outcome:
                attempts = "SELECT 1 FROM attempts a WHERE a.case_id=s.case_id AND a.file_id=s.file_id AND a.rev<=?"
                args.append(rev)
                for column, value in (("lead", lead), ("pass_type", analysis_pass), ("outcome", outcome)):
                    if value is not None:
                        attempts += f" AND a.{column}=?"
                        args.append(value)
                if outcome is None:
                    artifacts = "SELECT 1 FROM artifacts r WHERE r.case_id=s.case_id AND r.file_id=s.file_id AND r.rev<=?"
                    args.append(rev)
                    if lead is not None:
                        artifacts += " AND r.lead=?"
                        args.append(lead)
                    if analysis_pass is not None:
                        artifacts += " AND r.rank=?"
                        args.append(int(analysis_pass == "detailed"))
                    joins += f" AND (EXISTS ({attempts}) OR EXISTS ({artifacts}))"
                else:
                    joins += f" AND EXISTS ({attempts})"
            total = conn.execute("SELECT count(*)"+joins, args).fetchone()[0]
            rows = conn.execute("SELECT s.seq,s.file_id,v.doc"+joins+" AND s.seq>? ORDER BY s.seq LIMIT ?",
                                [*args,cursor,limit+1]).fetchall()
            batch = rows[:limit]
            ids = [row["file_id"] for row in batch]
            details = {fid: {"preferred": [], "attempts": [], "exports": [], "duplicate": None} for fid in ids}
            if ids:
                slots = ",".join("?" for _ in ids)
                args = [self.id,*ids,rev]
                group_sql = f"""SELECT i.file_id,i.sha256,(SELECT count(*) FROM content_identity other
                    WHERE other.case_id=i.case_id AND other.sha256=i.sha256 AND other.first_rev<=?) AS size
                    FROM content_identity i WHERE i.case_id=? AND i.file_id IN ({slots}) AND i.first_rev<=?"""
                for row in conn.execute(group_sql,[rev,*args]):
                    if row["size"] > 1:
                        details[row["file_id"]]["duplicate"] = {"sha256":row["sha256"],"count":row["size"]}
                clause = f" WHERE case_id=? AND file_id IN ({slots}) AND rev<=?"
                sql = ("SELECT file_id,doc FROM (SELECT file_id,doc,row_number() OVER "
                       "(PARTITION BY file_id,lead ORDER BY rank DESC,created DESC,id DESC) AS position "
                       "FROM artifacts"+clause+") WHERE position=1 ORDER BY file_id,position")
                for row in conn.execute(sql,args):
                    details[row["file_id"]]["preferred"].append(json.loads(row["doc"]))
                for kind in ("attempts","exports"):
                    for row in conn.execute("SELECT * FROM "+kind+clause+" ORDER BY seq",args):
                        details[row["file_id"]][kind].append(self._child(row,kind))
            items = [{"file": json.loads(row["doc"]), **details[row["file_id"]]} for row in batch]
            return {**header,"items": items,"total": total,"page_size":len(items),
                    "next_cursor":batch[-1]["seq"] if len(rows)>limit else None}

    def page_attempts(self, *, limit=100, cursor=0, revision=None):
        with self.store.transaction() as conn:
            header = self._page_header(conn,revision)
            args = [self.id,header["revision"]]
            total = conn.execute("SELECT count(*) FROM attempts WHERE case_id=? AND rev<=?",args).fetchone()[0]
            rows = conn.execute("SELECT * FROM attempts WHERE case_id=? AND rev<=? AND seq>? ORDER BY seq LIMIT ?",
                                [*args,cursor,limit+1]).fetchall()
            items = [self._child(row,"attempts") for row in rows[:limit]]
            return {**header,"items":items,"total":total,"page_size":len(items),
                    "next_cursor":items[-1]["seq"] if len(rows)>limit else None}

    def _owned_files(self, conn, job):
        """Remove only registered artifacts beneath the canonical case output folder."""
        from app.output import ABANDONED_PUBLICATION

        folder = self.store.path.parent / "output" / self.id
        if folder.parent != self.store.path.parent/"output" or Path(job.output_folder).absolute() != folder:
            return []
        names = {"REPORT.md","results.json","manifest.json","coverage.json",".staged_matches.json"}
        candidates = [folder / name for name in names]
        candidates.extend(folder / ABANDONED_PUBLICATION / name for name in {"REPORT.md", "results.json", "manifest.json"})
        candidates.extend(Path(r[0]) for r in conn.execute(
            "SELECT path FROM exports WHERE case_id=? AND error IS NULL AND path IS NOT NULL", (self.id,)))
        for row in conn.execute("""SELECT DISTINCT json_extract(doc,'$.locator.sha256') FROM artifacts
                WHERE case_id=? AND json_extract(doc,'$.locator.kind')='image'""", (self.id,)):
            digest = row[0]
            if isinstance(digest, str) and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
                candidates.append(folder / "evidence-images" / (digest + ".jpg"))
        files = []
        for candidate in sorted(set(candidates)):
            if candidate.is_absolute() and candidate.is_relative_to(folder) and candidate.resolve() == candidate and candidate.is_file():
                files.append(str(candidate))
        return files

    def retention_preview(self):
        with self.store.transaction() as conn:
            row = self._row(conn)
            if row is None:
                raise KeyError(self.id)
            job = self._job(row)
            pending = conn.execute("SELECT files FROM removals WHERE case_id=?", (self.id,)).fetchone()
            files = json.loads(pending["files"]) if pending else self._owned_files(conn, job)
            counts = {name:conn.execute(f"SELECT count(*) FROM {name} WHERE case_id=?", (self.id,)).fetchone()[0]
                      for name in ("sources","artifacts","attempts","exports")}
            return {"case_id":self.id,"revision":row["revision"],"eligible":job.status in TERMINAL,
                    "counts":counts,"files":files,"backups_retained":True,"cleanup_started":bool(pending)}

    def remove(self, revision):
        with self.store.transaction(write=True) as conn:
            row = self._row(conn)
            pending = conn.execute("SELECT * FROM removals WHERE case_id=?", (self.id,)).fetchone()
            if row and (row["revision"] != revision or row["status"] not in TERMINAL):
                raise ValueError("Case changed or is still running; refresh the removal preview")
            if pending:
                files, folder = json.loads(pending["files"]), pending["folder"]
            elif row:
                job = self._job(row)
                files = self._owned_files(conn,job)
                folder = str(self.store.path.parent / "output" / self.id)
                conn.execute("INSERT INTO removals VALUES(?,?,?)",(self.id,folder,json.dumps(files)))
            else:
                raise KeyError(self.id)
        errors = []
        for name in files:
            path = Path(name)
            try:
                if path.resolve() != path or not path.is_relative_to(folder):
                    raise ValueError("Owned path changed during removal")
                path.unlink(missing_ok=True)
            except (OSError, ValueError):
                errors.append(name)
        with self.store.transaction(write=True) as conn:
            if errors:
                conn.execute("UPDATE removals SET files=? WHERE case_id=?", (json.dumps(errors),self.id))
            else:
                conn.execute("DELETE FROM removals WHERE case_id=?", (self.id,))
                conn.execute("DELETE FROM cases WHERE id=?", (self.id,))
        return {"case_id": self.id,"removed":not errors,"cleanup_pending":errors}
