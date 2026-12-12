"""Verify standalone review, source identity and file retention with disposable cases."""

import json
import os
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from app import db
from app.pipeline import analysis
from app.pipeline.orchestrator import Orchestrator
from tests import test_case_lifecycle as lifecycle


class AuditCaseRegressions(unittest.TestCase):
    setUp = lifecycle.LifecycleTests.setUp
    start = lifecycle.LifecycleTests.start
    poll = lifecycle.LifecycleTests.poll

    def test_detached_outputs_name_every_gap_and_keep_raw_attempts(self):
        broken = self.sources / "broken-scope.pdf"
        broken.write_bytes(b"synthetic unreadable PDF")
        unsupported = self.sources / "unsupported-scope.unlisted"
        unsupported.write_text("synthetic bytes", encoding="utf-8")
        missing = self.root / "missing-subtree"
        orchestrator = Orchestrator(client=lifecycle.FixtureModel())
        job = orchestrator.start_job([str(self.sources), str(missing)], ["financial"], None, self.settings)
        self.addCleanup(orchestrator.shutdown)
        progress = self.poll(orchestrator, job)
        self.assertEqual(progress["status"], "complete_with_gaps")
        self.assertEqual(progress["counts"]["unknown_subtrees"], 1)
        folder = Path(job.output_folder)
        report = (folder/"REPORT.md").read_text(encoding="utf-8")
        for path in (broken, unsupported, missing):
            self.assertIn(path.name, report)
        machine = json.loads((folder/"results.json").read_text(encoding="utf-8"))
        coverage = json.loads((folder/"coverage.json").read_text(encoding="utf-8"))
        self.assertEqual(machine["sources"], coverage["sources"])
        self.assertEqual(machine["attempts"], orchestrator.store_for(job.id).get_attempts())
        by_name = {Path(row["display_path"]).name: row for row in coverage["sources"]}
        self.assertEqual(set(by_name), {"sample.txt", broken.name, unsupported.name, missing.name})
        self.assertEqual(by_name[broken.name]["attempts"][0]["outcome"], "unreadable")
        self.assertEqual(by_name[unsupported.name]["attempts"][0]["outcome"], "unsupported")
        self.assertTrue(by_name[missing.name]["unknown_subtree_size"])
        counts = progress["counts"]
        self.assertEqual((counts["assessed_sources"], counts["assessed_targets"], counts["successful_passes"]), (1, 1, 2))
        self.assertEqual(counts, machine["job"]["counts"])

    @unittest.skipUnless(os.name == "nt", "Windows path aliases")
    def test_case_insensitive_alias_produces_one_occurrence(self):
        alias = self.sources.with_name(self.sources.name.upper())
        if not alias.is_dir():
            self.skipTest("The temporary directory uses case-sensitive paths")
        runner = Orchestrator(client=lifecycle.FixtureModel())
        job = runner.start_job([str(self.sources), str(alias)], ["financial"], None, self.settings)
        self.addCleanup(runner.shutdown)
        self.assertEqual(self.poll(runner, job)["counts"]["total"], 1)
        self.assertEqual(len(runner.store_for(job.id).get_files_for_job(job.id)), 1)

    def test_retention_can_resume_after_reader_releases_an_artifact(self):
        runner, job, case = self.start(lifecycle.FixtureModel())
        self.addCleanup(runner.shutdown)
        self.assertEqual(self.poll(runner, job)["status"], "done")
        preview = case.retention_preview()
        locked = Path(case.get_exports()[0]["path"])
        unlink = Path.unlink

        def sharing_violation(path, *args, **kwargs):
            if path == locked:
                raise PermissionError("fixture reader still open")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", sharing_violation):
            result = case.remove(preview["revision"])
            self.assertFalse(result["removed"])
            self.assertEqual(result["cleanup_pending"], [str(locked)])
            self.assertEqual(case.retention_preview()["files"], [str(locked)])
            self.assertEqual(case.store.list_cases()["cases"][0]["id"], job.id)
        reopened = db.Store(case.store.path)
        reopened.retry_removals()
        self.assertFalse(locked.exists())
        self.assertEqual(reopened.list_cases()["total"], 0)

    def test_active_case_limit_rejects_without_creating_a_record(self):
        entered = threading.Event()
        release = threading.Event()

        class HeldModel(lifecycle.FixtureModel):
            def generate_text(self, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("test failed to release model")
                return super().generate_text(**kwargs)

        self.settings.max_active_cases = 1
        runner, job, case = self.start(HeldModel())
        try:
            self.assertTrue(entered.wait(5))
            with self.assertRaisesRegex(RuntimeError, "case limit"):
                runner.start_job([str(self.sources)], ["financial"], None, self.settings)
            self.assertEqual(case.store.list_cases()["total"], 1)
        finally:
            release.set()
            self.poll(runner, job)
            runner.shutdown()
        self.assertNotIn(job.id, runner._case_stores)
        self.assertEqual(runner.store_for(job.id).get_job(job.id).status, "done")

    def test_accented_case_lookup_ignores_capitalization(self):
        self.source.rename(self.sources / "ÁRVÍZ.txt")
        runner, job, case = self.start(lifecycle.FixtureModel())
        self.addCleanup(runner.shutdown)
        self.assertEqual(self.poll(runner, job)["status"], "done")
        result = case.page_sources(q="árvíz")
        self.assertEqual(result["total"], 1)
        self.assertIn("ÁRVÍZ.txt", result["items"][0]["file"]["display_path"])

    def test_whole_image_candidate_is_reviewable_and_invalid_region_abstains(self):
        from PIL import Image

        self.source.unlink()
        Image.new("RGB", (32, 32), "white").save(self.sources / "surface.png")

        class VisualModel:
            def generate_vision(self, *, system, prompt, images_b64, model):
                result = lifecycle.match()
                result["evidence"] = {"image": 1}
                if model == "test-detailed":
                    result["evidence"]["box"] = [-1, 0, 1, 1]
                return result

        runner, job, case = self.start(VisualModel())
        self.addCleanup(runner.shutdown)
        self.assertEqual(self.poll(runner, job)["status"], "complete_with_gaps")
        preliminary, = case.get_results(job.id)
        self.assertEqual(preliminary.locator["scope"], "whole_image")
        self.assertIsNone(preliminary.locator["box"])
        self.assertEqual(preliminary.review_status, "pending")
        self.assertEqual([attempt["outcome"] for attempt in case.get_attempts()],
                         ["candidate_match", "invalid_response"])
        self.assertTrue((Path(job.output_folder) / "evidence-images" /
                         (preliminary.locator["sha256"] + ".jpg")).is_file())

    def test_simultaneous_cases_share_snapshot_capacity(self):
        size = 640 * 1024
        self.source.write_bytes(b"fixture marker" + b" " * (size - len(b"fixture marker")))
        self.settings.max_archive_total_mb = 1
        first_extractor = threading.Event()
        second_extractor = threading.Event()
        release = threading.Event()
        calls = 0
        guard = threading.Lock()
        original_extract = analysis.extract_any

        def held_extract(record, settings, detail_level):
            nonlocal calls
            with guard:
                calls += 1
                first = calls == 1
            if first:
                first_extractor.set()
                if not release.wait(5):
                    raise TimeoutError("test failed to release snapshot")
            else:
                second_extractor.set()
            return original_extract(record, settings, detail_level=detail_level)

        runner = Orchestrator(client=lifecycle.FixtureModel())
        self.addCleanup(runner.shutdown)
        with patch.object(analysis, "extract_any", held_extract):
            first = runner.start_job([str(self.sources)], ["financial"], None, self.settings)
            try:
                self.assertTrue(first_extractor.wait(5))
                second = runner.start_job([str(self.sources)], ["financial"], None, self.settings)
                self.assertFalse(second_extractor.wait(.6), "Two snapshots exceeded the 1 MiB shared limit")
                runner.cancel(second.id)
            finally:
                release.set()
            self.assertEqual(self.poll(runner, first)["counts"]["matched"], 1)
            self.assertEqual(self.poll(runner, second)["status"], "cancelled")
            third = runner.start_job([str(self.sources)], ["financial"], None, self.settings)
            self.assertEqual(self.poll(runner, third)["counts"]["matched"], 1)
