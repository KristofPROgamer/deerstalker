"""Regression cases for case isolation, migration, revision paging and retention."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing, contextmanager
from dataclasses import replace
from unittest.mock import patch

import requests
import uvicorn
from app.desktop_session import OwnedDesktop

from app import api, db
from app.config import get_settings
from app.models import AnalysisResult, FileRecord, ScanJob
from app.pipeline.orchestrator import Orchestrator


@contextmanager
def local_api():
    with socket.socket() as sock, requests.Session() as session:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        owned = OwnedDesktop(api.app, port)
        server = uvicorn.Server(uvicorn.Config(owned, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        try:
            while not server.started and time.monotonic() < deadline:
                time.sleep(.01)
            if not server.started:
                raise RuntimeError("Local API did not start")
            session.trust_env = False
            session.headers["Authorization"] = "Bearer " + owned.token
            yield lambda path, method="GET", **kwargs: session.request(
                method, f"http://127.0.0.1:{port}"+path, timeout=10, **kwargs)
        finally:
            server.should_exit = True
            thread.join(10)


def case(store, case_id="synthetic", status="scanning", *, roots=None):
    handle = store.for_case(case_id)
    job = ScanJob(id=case_id, roots=roots if roots is not None else ["synthetic-root"], intent_ids=["financial"], custom_query=None,
                  status=status, counts=dict(total=0, scanned=0, matched=0, errored=0),
                  output_folder=str(store.path.parent/"output"/case_id), report_path=None, created_at=1)
    handle.create_job(job)
    return handle, job


def source(index):
    fid = f"synthetic-{index:04}"
    return FileRecord(id=fid, path=fid+".txt", display_path=fid+".txt", source_archive_id=None,
                      ext=".txt", size_bytes=0, mime_type="text/plain", mtime=1,
                      is_from_archive=False, status="pending", error_message=None)


def verdict(case_id, record, *, detailed=False, match=True):
    stage = "detailed" if detailed else "fast"
    return AnalysisResult(id=record.id+"-"+stage,file_id=record.id,job_id=case_id,pass_type=stage,
                          intent_id="financial", relevance_score=1 if match else 0, summary="synthetic",
                          reasoning="synthetic", flagged_interesting=False, model_used="fixture", created_at=1)


class StoreChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_library_search_filters_before_pagination(self):
        store = db.Store(self.root / "library.db")
        case(store, "alpha", "done")
        case(store, "bravo", "fast_pass", roots=["First folder", "Árvíztűrő"])
        case(store, "charlie", "interrupted", roots=["Árvíztűrő"])
        self.assertEqual(store.list_cases(limit=1)["cases"][0]["id"], "alpha")
        results = store.list_cases(limit=1, q="ÁRVÍZTŰRŐ")
        self.assertEqual((results["total"], results["cases"][0]["id"]), (2, "bravo"))
        self.assertEqual(store.list_cases(q="árvíztűrő", group="history")["cases"][0]["id"], "charlie")
        self.assertEqual(store.list_cases(q="BRAVO", group="active")["total"], 1)
        self.assertEqual(store.list_cases(q="bravo", group="history")["total"], 0)

    def test_interrupted_migration_and_restored_known_ids(self):
        original = self.root / "original.db"
        db.init_db(str(original))
        record = source(1)
        job = ScanJob(id="known-case",roots=[],intent_ids=[],custom_query=None,status="done",counts={},
                      output_folder="old-output",report_path=None,created_at=1)
        result = verdict(job.id,record)
        db.create_job(job)
        db.upsert_file(record)
        db.link_file_to_job(job.id,record.id)
        db.upsert_result(result)

        target = self.root / "test-copy.db"
        with sqlite3.connect(original) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
        src.close()
        code = ("import os,sys; from app.db import Store; "
                "Store._migrate_legacy=lambda self, conn: os._exit(79); Store(sys.argv[1])")
        interrupted = subprocess.run([sys.executable,"-c",code,str(target)], capture_output=True)
        self.assertEqual(interrupted.returncode,79,interrupted.stderr)
        with closing(sqlite3.connect(target)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],0)
            self.assertEqual(conn.execute("SELECT id FROM results").fetchall(),[(result.id,)])
            self.assertEqual(conn.execute("SELECT count(*) FROM sqlite_master WHERE name='cases'").fetchone()[0],0)
        restored = self.root / "restored.db"
        shutil.copyfile(next(self.root.glob("test-copy.db.pre-v1-*.bak")),restored)
        with closing(sqlite3.connect(restored)) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(conn.execute("SELECT id FROM jobs").fetchall(),[(job.id,)])
            self.assertEqual(conn.execute("SELECT file_id FROM job_files").fetchall(),[(record.id,)])
        for candidate in (target,restored):
            store = db.Store(candidate)
            with store.transaction() as conn:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(),[])
            hist = store.for_case(job.id)
            self.assertEqual(hist.get_results(job.id),[result])
            obs = hist.get_file(record.id)
            self.assertEqual(obs.read_status,"legacy_unverified")
            self.assertIsNone(obs.observed_sha256)
            self.assertEqual(hist.get_job(job.id).status,"done")
            self.assertEqual(hist.get_job(job.id).destination_policy,{"destination":"legacy_unknown"})

    def test_frozen_pages_survive_updates_and_additions(self):
        store = db.Store(self.root/"cases.db")
        handle, job = case(store)
        # Seed one transaction. Each externally visible change has a distinct revision.
        fixtures = [source(index) for index in range(2500)]
        with store.transaction(write=True) as conn:
            for index, record in enumerate(fixtures,1):
                handle._write_source(conn,record,2*index-1)
                handle._insert_result(conn,verdict(job.id,record),2*index)
            conn.execute("UPDATE cases SET revision=? WHERE id=?", (5000,job.id))
        orchestrator = Orchestrator(store=store)
        with patch.object(api,"orchestrator",orchestrator), local_api() as get:
            response=get("/api/cases/synthetic/sources",params={"matched":True})
            self.assertEqual(response.status_code,200,response.text[:300])
            page=response.json()
            first_bytes=len(response.content)
            revision=page["revision"]
            self.assertEqual(len(page["items"]),100)
            ids = [row["file"]["id"] for row in page["items"]]
            handle.upsert_file(source(3000))
            handle.upsert_result(verdict(job.id,fixtures[1500], detailed=True, match=False))
            while page["next_cursor"] is not None:
                page=get("/api/cases/synthetic/sources",params={"matched":True,
                              "revision":revision,"cursor":page["next_cursor"]}).json()
                self.assertEqual(page["total"],2500)
                ids.extend(item["file"]["id"] for item in page["items"])
            self.assertEqual(ids,[f.id for f in fixtures])
            current=get("/api/cases/synthetic/sources",params={"matched":True}).json()
            self.assertEqual(current["total"],2499)
            found=get("/api/cases/synthetic/sources",params={"q":"synthetic-2499"}).json()
            self.assertEqual([x["file"]["id"] for x in found["items"]],[fixtures[-1].id])
            missing_report=get("/api/scan/synthetic/report")
            self.assertEqual(missing_report.status_code,404)
        with store.transaction() as conn:
            plan=[row[3] for row in conn.execute(
                "EXPLAIN QUERY PLAN SELECT seq FROM sources WHERE case_id=? AND seq>? AND first_rev<=? ORDER BY seq LIMIT ?",
                (job.id,0,revision,100))]
        self.assertTrue(any("sources_page" in row for row in plan),plan)
        print(json.dumps({"frozen_revision":revision,"frozen_ids":len(ids),"first_page_bytes":first_bytes,
                          "new_matched":current["total"],"page_query_plan":plan}))

    def test_exact_duplicates_are_case_owned_and_revision_pinned(self):
        store = db.Store(self.root/"cases.db")
        handle, job = case(store)
        other, _ = case(store, "another")
        data = b"frozen exact duplicate"
        digest = hashlib.sha256(data).hexdigest()
        records = [source(i) for i in range(3)]
        for record in records:
            record.size_bytes = len(data)
            record.observed_sha256 = digest
            record.digest_ranges = [{"start":0, "end":len(data), "sha256":digest, "whole":True}]
        handle.upsert_file(records[0])
        frozen = handle.page_sources(sha256=digest)
        other.upsert_file(records[1].model_copy(deep=True))
        handle.upsert_file(records[1])
        records[2].digest_ranges[0]["whole"] = False
        handle.upsert_file(records[2])
        self.assertEqual(handle.page_sources(revision=frozen["revision"],sha256=digest),frozen)
        self.assertIsNone(frozen["items"][0]["duplicate"])
        self.assertIsNone(other.page_sources()["items"][0]["duplicate"])
        current = handle.page_sources(sha256=digest)
        self.assertEqual(current["total"],2)
        self.assertEqual([x["file"]["id"] for x in current["items"]],[r.id for r in records[:2]])
        self.assertTrue(all(x["duplicate"]=={"count":2,"sha256":digest} for x in current["items"]))

    def test_version_one_identity_upgrade_and_preupgrade_backup(self):
        path = self.root/"cases.db"
        store = db.Store(path)
        handle, job = case(store)
        record = source(9)
        digest = hashlib.sha256(b"").hexdigest()
        record.observed_sha256 = digest
        record.digest_ranges = [{"start":0,"end":0,"whole":True,"sha256":digest}]
        handle.upsert_file(record)
        with store.transaction(write=True) as conn:
            conn.execute("DROP TABLE content_identity")
            conn.execute("PRAGMA user_version=1")
        restored = db.Store(path).for_case(job.id)
        self.assertEqual(restored.page_sources(sha256=digest)["total"],1)
        backup = next(self.root.glob("cases.db.pre-v2-*.bak"))
        with closing(sqlite3.connect(backup)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT id FROM cases").fetchone()[0],job.id)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_source_transition_and_counts_share_one_revision(self):
        handle, job = case(db.Store(self.root/"cases.db"))
        record = source(1)
        handle.upsert_file(record)
        revision = handle.page_sources()["revision"]
        record.status = "fast_done"
        record.error_message = "One selected lead was unavailable"
        handle.upsert_file(record)
        new = handle.page_sources()
        self.assertEqual(new["job"]["counts"]["scanned"],1)
        self.assertEqual(new["job"]["counts"]["source_errors"],1)
        old = handle.page_sources(revision=revision)
        self.assertEqual(old["items"][0]["file"]["status"],"pending")
        self.assertEqual(old["job"]["counts"]["scanned"],0)
        record.status = "error"
        handle.upsert_file(record)
        self.assertEqual(handle.get_job(job.id).counts["source_errors"],1)
        self.assertEqual(handle.get_job(job.id).counts["scanned"],1)

    def test_owner_crash_release_and_atomic_attempt(self):
        store = db.Store(self.root/"cases.db")
        handle, job = case(store)
        record = source(1)
        handle.upsert_file(record)
        result = verdict(job.id,record)
        old = handle.page_sources()["revision"]
        with self.assertRaises(TypeError):
            handle.commit_attempt(record.id,"financial","fast","verified_match",{"invalid":object()},result)
        self.assertEqual(handle.page_sources()["revision"],old)
        self.assertEqual(handle.get_results(job.id),[])
        handle.commit_attempt(record.id,"financial","fast","verified_match",{},result)
        page = handle.page_sources()
        self.assertEqual(page["items"][0]["attempts"][0]["rev"],page["revision"])
        self.assertTrue(page["items"][0]["preferred"])
        self.assertFalse(handle.page_sources(revision=old)["items"][0]["attempts"])
        token = self.root/"ready"
        code = """from app.db import Store
import sys,time,pathlib,os
with Store(sys.argv[1]).desktop_owner():
    token=pathlib.Path(sys.argv[2])
    token.touch()
    deadline=time.monotonic()+15
    while token.exists() and time.monotonic()<deadline:
        time.sleep(.01)
    os._exit(79)
"""
        process = subprocess.Popen([sys.executable,"-c",code,str(store.path),str(token)])
        try:
            deadline = time.monotonic()+10
            while not token.exists() and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertTrue(token.exists())
            with self.assertRaises(RuntimeError), store.desktop_owner():
                self.fail("Second owner acquired the lock")
        finally:
            token.unlink(missing_ok=True)
            self.assertEqual(process.wait(20),79)
        with store.desktop_owner():
            self.assertEqual(store.reconcile_interrupted(),1)
            self.assertEqual(store.reconcile_interrupted(),0)
        self.assertEqual(handle.get_job(job.id).status,"interrupted")
        self.assertEqual(len(handle.get_results(job.id)),1)
        with self.assertRaises(RuntimeError):
            handle.upsert_file(record)

    def test_removal_preserves_other_cases_and_untracked_files(self):
        store = db.Store(self.root/"cases.db")
        a,job = case(store,"a")
        b,other = case(store,"b")
        record = source(1)
        a.upsert_file(record)
        b.upsert_file(record)
        for obj in (job,other):
            Path(obj.output_folder).mkdir(parents=True)
            (Path(obj.output_folder)/"REPORT.md").write_text("synthetic")
        unrelated = Path(job.output_folder)/"keep.txt"
        unrelated.write_text("owner added after export")
        derivative = b"synthetic reviewed image bytes"
        digest = hashlib.sha256(derivative).hexdigest()
        image_directory = Path(job.output_folder)/"evidence-images"
        image_directory.mkdir()
        tracked = image_directory/(digest+".jpg")
        tracked.write_bytes(derivative)
        untracked = image_directory/("0"*64+".jpg")
        untracked.write_bytes(b"other artifact")
        result = verdict(job.id,record)
        result.locator = {"kind":"image","sha256":digest,"image":1,"box":[0,0,1,1]}
        a.upsert_result(result)
        a.record_export(record.id,None,str(Path(other.output_folder)/"REPORT.md"),None,None)
        self.assertFalse(a.retention_preview()["eligible"])
        job.status = "done"
        a.update_job(job)
        preview = a.retention_preview()
        self.assertEqual(set(preview["files"]),{str(Path(job.output_folder)/"REPORT.md"),str(tracked)})
        self.assertTrue(a.remove(preview["revision"])["removed"])
        with self.assertRaises(KeyError):
            a.page_sources(revision=preview["revision"])
        self.assertTrue((Path(other.output_folder)/"REPORT.md").is_file())
        self.assertTrue(unrelated.is_file())
        self.assertTrue(untracked.is_file())
        self.assertFalse(tracked.exists())
        self.assertEqual(b.get_file(record.id).id,record.id)

    def test_orchestrators_keep_changed_path_and_overlapping_stores_isolated(self):
        from tests.test_end_to_end import FixedModel
        source_dir=self.root/"scope"
        source_dir.mkdir()
        path=source_dir/"same.txt"
        path.write_bytes(b"x"*512)
        entered,release=threading.Event(),threading.Event()

        class Held(FixedModel):
            def generate_text(self,*args,**kwargs):
                entered.set()
                if not release.wait(20):
                    raise RuntimeError("Test release deadline")
                return super().generate_text(*args,**kwargs)

        left,right=(Orchestrator(client=model) for model in (Held(),FixedModel()))
        a_settings=replace(get_settings(),app_data_dir=str(self.root/"A"))
        b_settings=replace(get_settings(),app_data_dir=str(self.root/"B"))

        def settled(orch,job):
            start=time.monotonic()
            while time.monotonic()-start<20:
                state=orch.get_progress(job.id)
                if state["status"] in {"done","complete_with_gaps","error","failed"}:
                    self.assertIn(state["status"],{"done","complete_with_gaps"},state)
                    return
                time.sleep(.025)
            self.fail("Synthetic case did not settle")

        a=left.start_job([str(source_dir)],["financial"],None,a_settings)
        try:
            self.assertTrue(entered.wait(10))
            b=right.start_job([str(source_dir)],["financial"],None,b_settings)
            settled(right,b)
        finally:
            release.set()
        settled(left,a)
        handle=left.store_for(a.id)
        original=handle.get_files_for_job(a.id)[0]
        self.assertEqual(original.observed_sha256, hashlib.sha256(b"x"*512).hexdigest())
        first=handle.page_sources()
        self.assertEqual(len(first["items"][0]["preferred"]),1)
        path.write_bytes(b"synthetic changed!")
        c=left.start_job([str(source_dir)],["financial"],None,a_settings)
        settled(left,c)
        path.unlink()
        self.assertEqual(handle.page_sources(),first)
        later=left.store_for(c.id).get_files_for_job(c.id)[0]
        self.assertEqual(later.id,original.id)
        self.assertNotEqual(later.occurrence_id,original.occurrence_id)
        self.assertNotEqual(later.observed_sha256,original.observed_sha256)
        self.assertIsNone(left.store_for_settings(a_settings).for_case(b.id).get_job(b.id))
        self.assertIsNone(right.store_for_settings(b_settings).for_case(a.id).get_job(a.id))


if __name__ == "__main__":
    unittest.main()
