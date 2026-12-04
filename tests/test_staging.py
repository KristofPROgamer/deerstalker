"""Archive and portable-source regression checks using disposable stores and a synthetic shell."""

import contextlib
import hashlib
import json
import logging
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

    def NameSpace(self, folder):
        directory = Path(folder)
        shell = self
        class Target:
            def CopyHere(self, item, flags):
                if shell.copying:
                    shell.copying(item, directory)
                shell.copies.append((item.Name, directory))
                (directory / item.Name).write_bytes(item.data)
        return Target()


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

    def test_phone_partial_and_oversize_never_become_inputs(self):
        items = [Item("partial.txt", b"four", 10), Item("huge.txt", b"", 40), Item("ok.txt", b"valid")]
        shell = Shell(items)
        events = []
        files = [(item, item.Name, item.Name) for item in items]
        with patch.object(phone, "_iter_source_files", return_value=files), patch.object(phone, "_COPY_TIMEOUT_SECONDS", .15):
            batches = list(phone._stage_batches(shell, object(), "synthetic-root", "sample", self.staging, 16,
                                                lambda name, *rest: events.append(name)))
        rows = [r for batch in batches for r in batch.records]
        self.assertEqual([r.status for r in rows], ["error", "error", "pending"])
        self.assertIn("timed out", rows[0].error_message)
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
