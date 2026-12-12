import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

from app.config import get_settings
from app.db import Store
from app.pipeline.orchestrator import Orchestrator


TERMINAL = {"done", "cancelled", "error", "interrupted", "complete_with_gaps", "failed"}
DOCUMENTS = ("manifest.json", "coverage.json", "results.json", "REPORT.md")


class FixtureModel:
    def generate_text(self, *, system, prompt, model):
        if "unparsed" in prompt:
            return {"_parse_error": True}
        return {
            "relevance_score": .9, "summary": "The marker appears in the source",
            "reasoning": "A literal marker is present", "tags": [],
            "flagged_interesting": False, "relation": "supports",
            "evidence": {"quote": "ALPHA marker"},
        }


def wait(orchestrator, job_id):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        progress = orchestrator.get_progress(job_id)
        if progress["status"] in TERMINAL:
            return progress
        time.sleep(.025)
    raise TimeoutError(job_id)


def exit_at_publication(root, step, name):
    from app import output

    root = Path(root)
    settings = replace(get_settings(), app_data_dir=str(root / "state"))
    orch = Orchestrator(client=FixtureModel())
    store = orch.store_for_settings(settings)
    if step == "prepare":
        publish = output._publish

        def checkpoint(path, content):
            publish(path, content)
            if path.name == name:
                os._exit(79)

        output._publish = checkpoint
    elif step in {"promote_before", "promote_after"}:
        promote = output._promote_file

        def checkpoint(staged, destination):
            if step == "promote_before" and destination.name == name:
                os._exit(79)
            promote(staged, destination)
            if step == "promote_after" and destination.name == name:
                os._exit(79)

        output._promote_file = checkpoint
    else:
        from app.case_store import CaseStore

        operation = CaseStore.finish_publication if step == "finish" else CaseStore.commit_publication

        def checkpoint(*args):
            if step == "before_commit":
                os._exit(79)
            operation(*args)
            os._exit(79)

        if step == "finish":
            CaseStore.finish_publication = checkpoint
        else:
            CaseStore.commit_publication = checkpoint

    with store.desktop_owner():
        job = orch.start_job([str(root / "source")], [], "Find marker ALPHA", settings)
        wait(orch, job.id)
    raise RuntimeError("The checkpoint was not reached")


class PublicationRecoveryTest(unittest.TestCase):
    def checkpoint(self, folder, step, name):
        source = folder / "source"
        source.mkdir(parents=True)
        (source / "ordinary.txt").write_text("ALPHA marker", encoding="utf-8")
        code = ("from tests.test_publication_recovery import exit_at_publication; "
                "import sys; exit_at_publication(*sys.argv[1:])")
        process = subprocess.run([sys.executable, "-c", code, str(folder), step, name],
                                 check=False, timeout=40, capture_output=True, text=True)
        self.assertEqual(process.returncode, 79, process.stdout + process.stderr)
        return Store(folder / "state" / "deerstalker.db")

    def verify_after_restart(self, store, expected):
        with store.desktop_owner():
            store.reconcile_interrupted()
            self.assertEqual(store.reconcile_interrupted(), 0)
        [job] = store.list_cases()["cases"]
        self.assertEqual(job["status"], expected)
        folder = Path(job["output_folder"])
        case = store.for_case(job["id"])
        copies = case.get_exports()
        self.assertEqual(len(copies), 1)
        expected_digest = hashlib.sha256(b"ALPHA marker").hexdigest()
        self.assertEqual(hashlib.sha256(Path(copies[0]["path"]).read_bytes()).hexdigest(), expected_digest)
        if expected == "interrupted":
            self.assertEqual(job["report_status"], "missing")
            self.assertFalse(any((folder / name).exists() for name in DOCUMENTS))
        else:
            self.assertEqual(job["report_status"], "available")
            self.assertTrue(all((folder / name).is_file() for name in DOCUMENTS))
            machine = json.loads((folder / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(machine["job"]["id"], job["id"])
            self.assertEqual(machine["job"]["status"], job["status"])
            self.assertEqual(machine["job"]["counts"], job["counts"])
            self.assertIn("- Status: done", (folder / "REPORT.md").read_text(encoding="utf-8"))
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest, machine["matches"])

    def test_interrupted_preparation_never_publishes_case_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in DOCUMENTS:
                with self.subTest(name=name):
                    self.verify_after_restart(self.checkpoint(root / name, "prepare", name), "interrupted")
            self.verify_after_restart(self.checkpoint(root / "db", "before_commit", ""), "interrupted")

    def test_committed_report_generation_replays_after_forced_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for step in ("promote_before", "promote_after"):
                for name in DOCUMENTS:
                    with self.subTest(step=step, name=name):
                        self.verify_after_restart(self.checkpoint(root / step / name, step, name), "done")
            for step in ("commit", "finish"):
                with self.subTest(step=step):
                    self.verify_after_restart(self.checkpoint(root / step, step, ""), "done")

    def test_restart_reanalyzes_source_with_missing_or_changed_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "one.txt").write_text("ALPHA marker", encoding="utf-8")
            (source / "two.txt").write_text("ALPHA marker", encoding="utf-8")
            (source / "unparsed.txt").write_text("unparsed", encoding="utf-8")
            settings = replace(get_settings(), app_data_dir=str(root / "state"))
            orch = Orchestrator(client=FixtureModel())
            original = orch.start_job([str(source)], [], "Find marker ALPHA", settings)
            self.assertEqual(wait(orch, original.id)["status"], "complete_with_gaps")
            copies = orch.store_for(original.id).get_exports()
            self.assertEqual(len(copies), 2)
            Path(copies[0]["path"]).unlink()
            Path(copies[1]["path"]).write_text("CORRUPTED!!", encoding="utf-8")
            restarted = orch.restart(original.id, settings)
            progress = wait(orch, restarted.id)
            self.assertEqual(progress["counts"]["copied"], 2)
            with Path(progress["report_path"]).with_name("manifest.json").open(encoding="utf-8") as manifest:
                self.assertEqual(len(json.load(manifest)), 2)

    def test_denied_promotion_keeps_the_journal_until_the_next_start(self):
        from app import api, output
        from tests.test_case_store import local_api

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "ordinary.txt").write_text("ALPHA marker", encoding="utf-8")
            settings = replace(get_settings(), app_data_dir=str(root / "state"))
            orch = Orchestrator(client=FixtureModel())
            store = orch.store_for_settings(settings)
            promote = output._promote_file
            readers = []
            windows_errors = []

            def unavailable_report(staged, destination):
                if destination.name == "REPORT.md":
                    if os.name != "nt":
                        raise PermissionError("Temporary sharing violation")
                    if not readers:
                        import win32con
                        import win32file

                        readers.append(win32file.CreateFile(
                            str(staged), win32con.GENERIC_READ, win32con.FILE_SHARE_READ,
                            None, win32con.OPEN_EXISTING, win32con.FILE_ATTRIBUTE_NORMAL, None,
                        ))
                try:
                    promote(staged, destination)
                except PermissionError as exc:
                    windows_errors.append(exc.winerror)
                    raise

            try:
                with (
                    patch.object(output, "_promote_file", side_effect=unavailable_report),
                    patch.object(api, "orchestrator", orch),
                    local_api() as request,
                ):
                    with store.desktop_owner():
                        job = orch.start_job([str(source)], [], "Find marker ALPHA", settings)
                        for _ in range(200):
                            progress = orch.get_progress(job.id)
                            if progress["publication_pending"]:
                                break
                            time.sleep(.025)
                        self.assertTrue(progress["publication_pending"])
                        self.assertIsNone(progress["report_path"])
                        orch.cancel(job.id)
                        self.assertEqual(orch.get_progress(job.id)["status"], "exporting")
                        self.assertEqual(store.reconcile_interrupted(), 0)
                        self.assertFalse((Path(job.output_folder) / "REPORT.md").exists())
                        promoted = Path(job.output_folder) / "results.json"
                        self.assertTrue(promoted.is_file())
                        promoted_digest = hashlib.sha256(promoted.read_bytes()).hexdigest()
                        status = request(f"/api/scan/{job.id}/progress")
                        self.assertTrue(status.json()["publication_pending"])
                        self.assertEqual(request(f"/api/scan/{job.id}/report").status_code, 404)
                        retry_path = f"/api/scan/{job.id}/retry-publication"
                        self.assertEqual(request(retry_path, method="POST").status_code, 503)
                        if os.name == "nt":
                            self.assertEqual(windows_errors, [32, 32, 32])
            finally:
                for reader in readers:
                    reader.Close()
            with patch.object(api, "orchestrator", orch), local_api() as request:
                first = request(retry_path, method="POST")
                self.assertEqual(first.status_code, 200)
                self.assertEqual(first.json(), request(retry_path, method="POST").json())
                self.assertEqual(request(f"/api/scan/{job.id}/report").status_code, 200)
            self.assertEqual(hashlib.sha256(promoted.read_bytes()).hexdigest(), promoted_digest)
            self.verify_after_restart(store, "done")

    def test_copy_budget_is_shared_across_portable_batches_and_final_output(self):
        from app import portable_devices as phone
        from tests.test_staging import Item, Shell

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()

            def evidence(kib):
                return b"ALPHA marker " + b"x" * (kib * 1024 - len(b"ALPHA marker "))

            local = evidence(424)
            (source / "local.txt").write_bytes(local)
            items = [Item("first.txt", evidence(600)), Item("second.txt", evidence(500))]
            files = [(item, item.Name, "Synthetic/" + item.Name) for item in items]
            shell = Shell(items)
            stage = phone._stage_batches

            def separate_batches(shell, folder, root, title, staging, limit, callback, **kwargs):
                return stage(shell, folder, root, title, staging, 650 * 1024, callback, **kwargs)

            settings = replace(get_settings(), app_data_dir=str(root / "state"), max_case_copy_mb=1,
                               portable_stage_dir=str(root / "staging"), ollama_max_concurrency=1)
            orch = Orchestrator(client=FixtureModel())
            with (
                patch.object(phone, "_shell_session", return_value=contextlib.nullcontext(shell)),
                patch.object(phone, "_find_storage_folder", return_value=object()),
                patch.object(phone, "_iter_source_files", return_value=files),
                patch.object(phone, "_copy_completed", side_effect=shell.complete_copy),
                patch.object(phone, "_stage_batches", side_effect=separate_batches),
            ):
                job = orch.start_job([str(source), phone.encode_root("synthetic-phone")], [], "Find marker ALPHA", settings)
                progress = wait(orch, job.id)
            orch.shutdown()
            self.assertEqual(progress["status"], "complete_with_gaps")
            self.assertEqual(progress["counts"]["copied"], 2)
            self.assertEqual(progress["counts"]["copy_bytes"], 1024 ** 2)
            self.assertEqual(progress["counts"]["copy_errors"], 1)
            self.assertFalse(list((root / "staging").iterdir()))
            report = Path(progress["report_path"])
            rows = json.loads(report.with_name("manifest.json").read_text(encoding="utf-8"))
            by_name = {Path(row["file"]["display_path"]).name: row for row in rows}
            self.assertEqual(Path(by_name["first.txt"]["copied_path"]).read_bytes(), items[0].data)
            self.assertEqual(Path(by_name["local.txt"]["copied_path"]).read_bytes(), local)
            self.assertIsNone(by_name["second.txt"]["copied_path"])
            self.assertIn("case copy budget", by_name["second.txt"]["copy_error"])
            self.assertIn(by_name["second.txt"]["copy_error"], report.read_text(encoding="utf-8"))
            exports = orch.store_for(job.id).get_exports()
            self.assertEqual(len(exports), 3)
            self.assertEqual([row["error"] for row in exports if row["error"]], [by_name["second.txt"]["copy_error"]])

    def test_locked_legacy_reports_are_archived_after_the_next_restart(self):
        from tests.test_case_store import case

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deerstalker.db"
            first = Store(path)
            _, legacy = case(first, "old-partial", status="exporting")
            folder = Path(legacy.output_folder)
            folder.mkdir(parents=True)
            manifest = folder / "manifest.json"
            results = folder / "results.json"
            report = folder / "REPORT.md"
            manifest.write_text("[]", encoding="utf-8")
            results.write_text(json.dumps({
                "job": {**legacy.to_dict(), "status": "done", "report_path": str(report)},
                "matches": [],
            }), encoding="utf-8")
            report.write_text(f"# Deerstalker Investigation Report\n\n- Job ID: `{legacy.id}`\n\n- Status: done\n",
                              encoding="utf-8")
            originals = {file.name: file.read_bytes() for file in (manifest, results, report)}
            unknown = folder / "operator-note.txt"
            unknown.write_text("ordinary note", encoding="utf-8")
            rename = os.rename

            def blocked(source, target):
                if Path(source) == report:
                    raise PermissionError("old report has an open reader")
                return rename(source, target)

            with patch("os.rename", side_effect=blocked), first.desktop_owner():
                self.assertEqual(first.reconcile_interrupted(), 1)
            self.assertTrue(report.is_file())
            second = Store(path)
            with second.desktop_owner():
                self.assertEqual(second.reconcile_interrupted(), 0)
                self.assertEqual(second.reconcile_interrupted(), 0)
            self.assertEqual(second.for_case(legacy.id).get_job(legacy.id).status, "interrupted")
            self.assertEqual(unknown.read_text(encoding="utf-8"), "ordinary note")
            for name, content in originals.items():
                self.assertFalse((folder / name).exists())
                self.assertEqual((folder / ".abandoned-publication" / name).read_bytes(), content)
            paths = second.for_case(legacy.id).retention_preview()["files"]
            self.assertEqual({Path(item).name for item in paths}, set(originals))
