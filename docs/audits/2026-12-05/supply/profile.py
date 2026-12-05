"""Verify a private runtime against public locks, downloaded artifacts, and SQLite vendor IDs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import ctypes
import hashlib
import importlib.metadata as md
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import sys
import tempfile
import threading
import time
import zipfile

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
REPO = ROOT / "deerstalker-implementation"
CACHE = ROOT / "audit-work/remediation-20261203/wp01"
PROFILE = str(sys.version_info.major) + str(sys.version_info.minor)
VENDOR_SOURCE = "2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76"
VENDOR_ZIP = "c2d09c8babb9399277055c057c97a53f1ffd7c5f11d0c1f2118ffdfa39f2daa4"

def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def lock_check(name, artifacts):
    path = REPO / "requirements" / name
    expected = [re.fullmatch(r"(\S+)==(\S+) --hash=sha256:([a-f0-9]{64})", line).groups()
                for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]
    downloaded = {hash_file(p): p.name for p in artifacts.iterdir() if p.is_file()}
    inventory = []
    for package, version, digest in expected:
        dist = md.distribution(package)
        notices = [p for p in dist.files or [] if any(s in p.name.lower() for s in ("license", "copying", "notice", "copyright"))]
        inventory.append({"package":package, "expected":version, "installed":dist.version, "version_ok":dist.version==version,
                          "archive":downloaded.get(digest), "sha256":digest,
                          "license_expression_or_label":str(dist.metadata.get("License-Expression") or dist.metadata.get("License") or "").split("\n")[0][:160],
                          "notice_files":[{"file":str(p), "sha256":hash_file(dist.locate_file(p))} for p in notices if dist.locate_file(p).is_file()]})
    return inventory

def exercise(path, journal):
    from app.case_store import Store
    from app.models import ScanJob
    store = Store(path)
    with closing(store.connect()) as conn:
        actual = conn.execute(f"pragma journal_mode={journal}").fetchone()[0]
    ready = threading.Barrier(4, timeout=15)
    finished = threading.Event()
    def writer(label):
        ready.wait()
        for i in range(72):
            job_id = f"{label}_{i:03}"
            row = ScanJob(id=job_id, roots=["synthetic-control"], intent_ids=["work_docs"], custom_query=None, status="done", counts={}, output_folder="", report_path=None, created_at=i)
            store.for_case(job_id).create_job(row)
    def reader():
        ready.wait()
        samples = []
        while not finished.is_set():
            samples.append(store.list_cases(limit=5)["total"])
            time.sleep(.002)
        return samples
    with ThreadPoolExecutor(max_workers=4) as pool:
        loads = [pool.submit(writer, x) for x in ("A","B","C")]
        reads = pool.submit(reader)
        try:
            for f in loads:
                f.result(timeout=90)
        finally:
            finished.set()
        counts = reads.result()
    with closing(Store(path).connect()) as conn:
        ids = sorted(row[0] for row in conn.execute("select id from cases"))
        actual_again = conn.execute("pragma journal_mode").fetchone()[0]
        return {"requested":journal, "actual_journal":actual, "reopened_journal":actual_again, "case_ids":len(ids),
                "all_original_ids":ids==sorted(f"{label}_{i:03}" for label in "ABC" for i in range(72)),
                "read_samples":counts, "monotone_reads":counts == sorted(counts),
                "check":conn.execute("pragma integrity_check").fetchone()[0],
                "foreign_key_errors":len(conn.execute("pragma foreign_key_check").fetchall())}

def main():
    sys.path.insert(0, str(REPO))
    with tempfile.TemporaryDirectory(dir=OUT) as scratch:
        os.environ.update(APP_DATA_DIR=scratch, PYTHON_DOTENV_DISABLED="1", GOOGLE_API_KEYS="", OLLAMA_API_KEYS="")
        os.chdir(OUT)
        app = lock_check(f"windows-x64-py{PROFILE}.lock", CACHE / f"wheels{PROFILE}")
        build = lock_check("windows-build.lock", CACHE / "build-wheels")
        zip_path = CACHE / "sqlite-dll-win-x64-3540100.zip"
        with zipfile.ZipFile(zip_path) as z:
            dll_bytes = z.read("sqlite3.dll")
        # Ask Windows for the path actually mapped in this interpreter.
        dll = ctypes.windll.kernel32
        dll.GetModuleHandleW.restype = ctypes.c_void_p
        dll.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
        buf = ctypes.create_unicode_buffer(32768)
        assert dll.GetModuleFileNameW(dll.GetModuleHandleW("sqlite3.dll"), buf, len(buf))
        loaded_path = Path(buf.value)
        with closing(sqlite3.connect(":memory:")) as conn:
            version, source = conn.execute("select sqlite_version(), sqlite_source_id()").fetchone()
            options = [r[0] for r in conn.execute("pragma compile_options")]
        doc = {"python":sys.version, "executable":sys.executable, "openssl":ssl.OPENSSL_VERSION, "admin":bool(ctypes.windll.shell32.IsUserAnAdmin()),
               "app_lock":app, "build_lock":build, "sqlite":{"version":version,"source_id":source, "loaded_path":str(loaded_path),
               "dll_sha256":hash_file(loaded_path),"zip_sha3":hashlib.sha3_256(zip_path.read_bytes()).hexdigest(),
               "loaded_matches_zip":loaded_path.read_bytes()==dll_bytes, "zip_matches_upstream":hashlib.sha3_256(zip_path.read_bytes()).hexdigest()==VENDOR_ZIP,
               "source_matches_upstream":source==VENDOR_SOURCE, "compile_options":options},
               "store":[exercise(Path(scratch) / f"{journal}.db",journal) for journal in ("delete","wal")]}
        (OUT / f"profile-{PROFILE}.json").write_text(json.dumps(doc,indent=2),encoding="utf-8")
        print(PROFILE, version, len(app), len(build), "missing archives", [p["package"] for p in app+build if not p["archive"]], "version mismatches", [p["package"] for p in app+build if not p["version_ok"]], "public identity",doc["sqlite"]["zip_matches_upstream"],doc["sqlite"]["source_matches_upstream"], "IDs", [r["case_ids"] for r in doc["store"]])
        import logging
        logging.shutdown()

if __name__ == "__main__":
    main()
