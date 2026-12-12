"""Archive and portable-source regression checks using disposable stores and a synthetic shell."""

import contextlib
import hashlib
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import warnings
import zipfile

from app import archives, portable_devices as phone
from app.config import Settings
from app.log import logger
from app.models import FileRecord
from app.pipeline.orchestrator import Orchestrator
from tests.test_end_to_end import FixedModel


def record(path):
    return FileRecord(id="top-" + path.stem, path=str(path), display_path=str(path), source_archive_id=None,
                      ext=path.suffix, size_bytes=path.stat().st_size, mime_type=None, mtime=path.stat().st_mtime,
                      is_from_archive=False, status="pending", error_message=None)


class Item:
    IsFolder = False
    def __init__(self, name, data, size=None):
        self.Name = name
        self.data = data
        self.Size = len(data) if size is None else size


class Shell:
    def __init__(self, items, copying=None):
        self.items = items
        self.copies = []
        self.copying = copying

    def complete_copy(self, item, destination, cancelled=None):
        if self.copying:
            self.copying(item, destination.parent)
        self.copies.append((item.Name, destination.parent))
        destination.write_bytes(item.data)


class StagingTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = self.root / "private-case-data"
        self.store.mkdir()
        self.staging = self.root / "reserved-stage"
        self.staging.mkdir()
        self.settings = Settings.load(None)
        self.settings.app_data_dir = str(self.store)
        self.settings.portable_stage_dir = str(self.staging)
        self.settings.ollama_max_concurrency = 1

    def test_archive_collisions_and_per_case_reservations(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for name in ("one", "two"):
                p = self.root / (name + ".zip")
                with zipfile.ZipFile(p, "w") as archive:
                    for member, value in (("CASE.txt", b"AAA"), ("case.txt", b"bbb"), ("CASE.txt", b"CCC")):
                        archive.writestr(member, value)
        shared = archives.ExtractionBudget(10)
        other = archives.ExtractionBudget(12)
        with archives.extract_archive(record(self.root / "one.zip"), self.settings, budget=shared) as first:
            self.assertEqual(len({entry.id for entry in first}), 3)
            self.assertEqual([Path(entry.path).read_bytes() for entry in first], [b"AAA", b"bbb", b"CCC"])
            with archives.extract_archive(record(self.root / "two.zip"), self.settings, budget=shared) as second:
                self.assertTrue(all(entry.status == "error" for entry in second))
                self.assertEqual(shared.remaining, 1)
            with archives.extract_archive(record(self.root / "two.zip"), self.settings, budget=other) as separate:
                self.assertTrue(all(entry.path for entry in separate))
            self.assertEqual(other.remaining, 12)
            self.assertTrue(all(Path(entry.path).is_file() for entry in first))
        self.assertEqual(shared.remaining, 10)
        self.assertEqual(list((self.store / "tmp").iterdir()), [])

    def test_duplicate_archive_entries_export_their_own_bytes(self):
        inputs = self.root / "archive-input"
        inputs.mkdir()
        archive_path = inputs / "source.zip"
        names = ["same.txt", "SAME.txt", "same.txt"]
        data = [f"local investigation note {i}".encode() for i in range(len(names))]
        with warnings.catch_warnings(), zipfile.ZipFile(archive_path, "w") as archive:
            warnings.simplefilter("ignore", UserWarning)
            for name, value in zip(names, data):
                archive.writestr(name, value)
        orchestrator = Orchestrator(client=FixedModel())
        job = orchestrator.start_job([str(inputs)], ["work_docs"], None, self.settings)
        until = time.monotonic() + 30
        while time.monotonic() < until:
            progress = orchestrator.get_progress(job.id)
            if progress["status"] in {"done", "error", "cancelled", "failed", "complete_with_gaps"}:
                break
            time.sleep(.025)
        self.assertEqual(progress["status"], "done")
        matches = json.loads(Path(progress["report_path"]).with_name("results.json").read_text(encoding="utf-8"))["matches"]
        self.assertEqual(len(matches), 3)
        parent_ids = {row["file"]["source_archive_id"] for row in matches}
        self.assertEqual(len(parent_ids), 1)
        parent = parent_ids.pop()
        by_id = {row["file"]["id"]: row for row in matches}
        for index, value in enumerate(data):
            row = by_id[archives._member_id(parent, index)]
            self.assertEqual(Path(row["copied_path"]).read_bytes(), value)
            self.assertEqual(row["sha256"], hashlib.sha256(value).hexdigest())
            self.assertIsNone(row["copy_error"])

        # Reopen the store with the original archive gone. No path, including
        # an offline or disconnected original, is reopened by evidence paging.
        from app.case_store import Store
        archive_path.unlink()
        fresh = Store(self.store / "deerstalker.db").for_case(job.id)
        with patch("builtins.open", side_effect=AssertionError("unexpected source open")), \
             patch("io.open", side_effect=AssertionError("unexpected source open")):
            retained = fresh.page_sources()
        saved = {entry["file"]["id"]: entry for entry in retained["items"]}
        for fid, match in by_id.items():
            self.assertEqual(saved[fid]["file"]["observed_sha256"], match["sha256"])
            self.assertTrue(saved[fid]["preferred"])

    def test_phone_partial_and_oversize_never_become_inputs(self):
        items = [Item("partial.txt", b"four", 10), Item("huge.txt", b"", 40), Item("ok.txt", b"valid")]
        shell = Shell(items)
        events = []
        files = [(item, item.Name, item.Name) for item in items]
        with (
            patch.object(phone, "_iter_source_files", return_value=files),
            patch.object(phone, "_copy_completed", side_effect=shell.complete_copy),
        ):
            batches = list(phone._stage_batches(shell, object(), "synthetic-root", "sample", self.staging, 16,
                                                lambda name, *rest: events.append(name)))
        rows = [r for batch in batches for r in batch.records]
        self.assertEqual([r.status for r in rows], ["error", "error", "pending"])
        self.assertIn("differs from its declared source size", rows[0].error_message)
        self.assertIn("limit", rows[1].error_message)
        self.assertEqual([name for name, _ in shell.copies], ["partial.txt", "ok.txt"])
        self.assertEqual(events.count("staged"), 1)
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_two_phone_batches_and_local_source_preserve_copy_bytes(self):
        local = self.root / "inputs"
        local.mkdir()
        content = {"local.txt": b"local investigation note L", "alpha.txt": b"local investigation note A",
                   "beta.txt": b"local investigation note B"}
        (local / "local.txt").write_bytes(content["local.txt"])
        items = [Item(name, content[name]) for name in ("alpha.txt", "beta.txt")]
        transfer, resume = threading.Event(), threading.Event()
        previous = []
        cleanup_observations = []
        def copying(item, directory):
            if previous:
                cleanup_observations.append(not previous[-1].exists())
            previous.append(directory.parent)
            if item is items[0]:
                transfer.set()
                if not resume.wait(10):
                    raise RuntimeError("test did not release the transfer")
        shell = Shell(items, copying)
        sentinel = self.staging / "another-case"
        sentinel.mkdir()
        sentinel_file = sentinel / "owned.txt"
        sentinel_file.write_bytes(b"untouched")
        normal_stage = phone._stage_batches
        def small_batches(shell, folder, root, title, staging, limit, callback, **kwargs):
            return normal_stage(shell, folder, root, title, staging, 32, callback, **kwargs)
        files = [(item, item.Name, "Synthetic/" + item.Name) for item in items]
        with patch.object(phone, "_shell_session", return_value=contextlib.nullcontext(shell)), \
             patch.object(phone, "_find_storage_folder", return_value=object()), \
             patch.object(phone, "_iter_source_files", return_value=files), \
             patch.object(phone, "_copy_completed", side_effect=shell.complete_copy), \
             patch.object(phone, "_stage_batches", side_effect=small_batches):
            orchestrator = Orchestrator(client=FixedModel())
            job = orchestrator.start_job([str(local), phone.encode_root("synthetic-phone")], ["work_docs"],
                                         None, self.settings)
            try:
                self.assertTrue(transfer.wait(10))
                progress = orchestrator.get_progress(job.id)
                self.assertEqual(progress["counts"]["portable_indexed"], 1)
                self.assertEqual(progress["counts"]["portable_copying"], 1)
            finally:
                resume.set()
            until = time.monotonic() + 30
            while time.monotonic() < until:
                progress = orchestrator.get_progress(job.id)
                if progress["status"] in {"done", "error", "failed", "cancelled", "complete_with_gaps"}:
                    break
                time.sleep(.025)
        self.assertEqual(progress["status"], "done")
        self.assertEqual(progress["counts"]["portable_staged"], 2)
        self.assertEqual(cleanup_observations, [True])
        self.assertEqual(sentinel_file.read_bytes(), b"untouched")
        self.assertEqual(list(self.staging.iterdir()), [sentinel])
        matches = json.loads(Path(progress["report_path"]).with_name("results.json").read_text(encoding="utf-8"))["matches"]
        self.assertEqual(len(matches), 3)
        seen = set()
        for match in matches:
            name = Path(match["file"]["display_path"]).name
            self.assertIsNone(match["copy_error"])
            self.assertEqual(Path(match["copied_path"]).read_bytes(), content[name])
            self.assertEqual(match["sha256"], hashlib.sha256(content[name]).hexdigest())
            seen.add(name)
        self.assertEqual(seen, set(content))

    def test_nested_parent_and_unexamined_member_records(self):
        import io
        nested = io.BytesIO()
        with zipfile.ZipFile(nested, "w") as archive:
            archive.writestr("note.txt", "safe evidence")
        source = self.root / "source.zip"
        link = zipfile.ZipInfo("shortcut")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("nested.zip", nested.getvalue())
            archive.writestr("../blocked.txt", "blocked")
            archive.writestr(link, "../elsewhere")
        with archives.extract_archive(record(source), self.settings, budget=archives.ExtractionBudget(32768)) as rows:
            self.assertEqual(len(rows), 4)
            parent, child, traversal, symlink = rows
            self.assertEqual(parent.status, "skipped")
            self.assertEqual(parent.observed_sha256, hashlib.sha256(nested.getvalue()).hexdigest())
            self.assertEqual(child.source_archive_id, parent.id)
            self.assertEqual(parent.source_archive_id, record(source).id)
            self.assertEqual([r.status for r in (traversal, symlink)], ["error", "error"])
            self.assertIn("boundary", traversal.error_message)
            self.assertIn("link", symlink.error_message)
            self.assertFalse(traversal.path or symlink.path)
        corrupt = self.root / "broken.zip"
        corrupt.write_bytes(b"synthetic unreadable archive")
        with archives.extract_archive(record(corrupt), self.settings, budget=archives.ExtractionBudget(1024)) as rows:
            self.assertEqual(len(rows), 1)
            self.assertIn("members unexamined", rows[0].error_message)
            self.assertEqual(rows[0].source_archive_id, record(corrupt).id)

    @unittest.skipUnless(os.name == "nt", "Windows junctions")
    def test_junction_outside_root_never_becomes_normal_source(self):
        import _winapi
        from app import scanner
        inputs = self.root / "scope"
        inputs.mkdir()
        (inputs / "included.txt").write_text("inside", encoding="utf-8")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "never_read.txt").write_text("outside", encoding="utf-8")
        link = inputs / "junction"
        _winapi.CreateJunction(str(outside), str(link))
        try:
            rows = list(scanner.walk(str(inputs), self.settings))
            self.assertEqual([Path(r.path).name for r in rows if r.status == "pending"], ["included.txt"])
            self.assertTrue(any("link" in (r.error_message or "") for r in rows))
            root_gap = list(scanner.walk(str(link), self.settings))
            self.assertEqual(len(root_gap), 1)
            self.assertEqual(root_gap[0].status, "error")
        finally:
            link.rmdir()

    @unittest.skipUnless(os.name == "nt", "Windows file attributes")
    def test_offline_file_is_excluded_before_open(self):
        import win32api
        import win32con
        from app import scanner
        inputs = self.root / "offline-check"
        inputs.mkdir()
        source = inputs / "sample.txt"
        source.write_text("synthetic cloud placeholder", encoding="utf-8")
        original = win32api.GetFileAttributes(str(source))
        try:
            win32api.SetFileAttributes(str(source), original | win32con.FILE_ATTRIBUTE_OFFLINE)
            self.assertTrue(win32api.GetFileAttributes(str(source)) & win32con.FILE_ATTRIBUTE_OFFLINE)
            with patch("builtins.open", side_effect=AssertionError("unexpected source read")), \
                 patch("io.open", side_effect=AssertionError("unexpected source read")):
                rows = list(scanner.walk(str(inputs), self.settings))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].status, "error")
            self.assertIn("excluded", rows[0].error_message)
        finally:
            win32api.SetFileAttributes(str(source), original)

    def test_restart_reclaims_only_abandoned_owned_scratch(self):
        from app.scratch import directory, recover
        fake_user_dir = self.staging / "deerstalker-work-unrelated"
        fake_user_dir.mkdir()
        marker = fake_user_dir / "private"
        marker.write_text("protected", encoding="ascii")
        program = (
            "from app.scratch import directory; from app.config import Settings; import os, sys; "
            "s=Settings.load(None); ctx=directory(s, sys.argv[1], 'phone'); p=ctx.__enter__(); "
            "(p/'partial.txt').write_text('partial'); os._exit(23)"
        )
        with directory(self.settings, self.staging, "phone") as live:
            child = subprocess.run([sys.executable, "-c", program, str(self.staging)],
                                   env=dict(os.environ, APP_DATA_DIR=str(self.store)), timeout=20)
            self.assertEqual(child.returncode, 23)
            self.assertEqual(recover(self.settings), 1)
            self.assertTrue(live.exists())
            self.assertEqual(marker.read_text(encoding="ascii"), "protected")
        self.assertEqual(recover(self.settings), 0)
        self.assertEqual(list(self.staging.iterdir()), [fake_user_dir])

    def test_native_decoder_deadline_and_retry(self):
        from app.extractors import bounded_parser
        from app.extractors.media_binary import extract_any
        from PIL import Image
        image = self.root / "source.png"
        Image.new("RGB", (37, 19), (20, 50, 120)).save(image)
        with patch.object(bounded_parser, "PARSER_SECONDS", 0.001):
            expired = extract_any(record(image), self.settings)
        self.assertEqual(expired.kind, "metadata_only")
        self.assertIn("error", expired.metadata)
        retry = extract_any(record(image), self.settings)
        self.assertEqual(retry.kind, "image")
        self.assertEqual(len(retry.images_b64), 1)

    def test_routine_log_keeps_metrics_private_inputs_out(self):
        log = next(h for h in logger.handlers if isinstance(h, logging.FileHandler))
        token = "SYNTHETIC-EVIDENCE-NAME"
        try:
            raise OSError(token)
        except OSError:
            logger.exception("portable copy failed: batch=%d file=%s", 73, token)
        log.flush()
        saved = Path(log.baseFilename).read_text(encoding="utf8")
        self.assertNotIn(token, saved)
        self.assertIn("batch=73", saved)
