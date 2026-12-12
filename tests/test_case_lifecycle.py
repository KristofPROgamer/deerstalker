"""Use disposable sources and real case stores at the lifecycle boundaries."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from dataclasses import replace
from unittest.mock import patch

from app import db, output
from app.config import get_settings
from app.extractors.text_docs import _decode_bytes, _read_capped_bytes
from app.ollama_client import OllamaUnavailableError
from app.pipeline.orchestrator import Orchestrator
from app.provider_reply import AdapterReply


TERMINAL = {"done", "cancelled", "complete_with_gaps", "error", "failed", "interrupted"}


def match(quote="fixture marker"):
    return {"relevance_score": 0.9, "tags": [], "summary": "Synthetic finding",
            "reasoning": "The marker appears in the supplied text.", "flagged_interesting": False,
            "relation": "supports", "evidence": {"quote": quote}}


class FixtureModel:
    def generate_text(self, *, system, prompt, model):
        return match()


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sources = self.root / "source"
        self.sources.mkdir()
        self.source = self.sources / "sample.txt"
        self.source.write_text("fixture marker", encoding="utf-8")
        self.settings = replace(get_settings(), app_data_dir=str(self.root / "state"),
                                portable_stage_dir=None, ollama_fast_model="test-fast",
                                ollama_detailed_model="test-detailed", ollama_max_concurrency=1)

    def start(self, client, leads=("financial",)):
        orchestrator = Orchestrator(client=client)
        job = orchestrator.start_job([str(self.sources)], list(leads), None, self.settings)
        return orchestrator, job, orchestrator.store_for(job.id)

    def poll(self, orchestrator, job):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            data = orchestrator.get_progress(job.id)
            if data["status"] in TERMINAL:
                return data
            time.sleep(.025)
        self.fail("Synthetic case did not settle")

    def test_strict_verdicts_preserve_preliminary_and_use_adapter_provenance(self):
        bad_replies = [
            dict(match(), relevance_score=float("inf")),
            dict(match(), flagged_interesting="false"),
            {k:v for k,v in match().items() if k != "reasoning"},
            {"_parse_error": True},
            match("fabricated quote"),
        ]
        for i, bad in enumerate(bad_replies):
            with self.subTest(i=i):
                class Model(FixtureModel):
                    def generate_text(self, *, system, prompt, model):
                        if model == "test-detailed":
                            return bad
                        return AdapterReply(dict(match(), _provider_used="forged"), provider="actual",
                                            model=model, digest="executor-digest")
                orchestrator, job, case = self.start(Model())
                state = self.poll(orchestrator, job)
                self.assertEqual(state["status"], "complete_with_gaps")
                self.assertEqual([a["outcome"] for a in case.get_attempts()], ["candidate_match", "invalid_response"])
                [result] = case.get_results(job.id)
                self.assertEqual((result.pass_type, result.provider, result.model_used, result.model_digest),
                                 ("fast", "actual", "test-fast", "executor-digest"))
                self.assertTrue(result.is_match)

                class InvalidAtFast(FixtureModel):
                    def generate_text(self, **kwargs):
                        return bad

                orchestrator, job, case = self.start(InvalidAtFast())
                self.assertEqual(self.poll(orchestrator, job)["status"], "complete_with_gaps")
                self.assertEqual([a["outcome"] for a in case.get_attempts()], ["invalid_response"])
                self.assertFalse(case.get_results(job.id))

    def test_bounded_and_deeper_coverage_use_checked_ranges(self):
        body = "opening material. " * 480 + "fixture marker"
        self.source.write_text(body, encoding="utf-8")

        class Model(FixtureModel):
            def generate_text(self, *, system, prompt, model):
                supplied = prompt.split("File content (text):\n", 1)[-1].split("Respond with ONLY", 1)[0]
                if "fixture marker" in supplied:
                    return match()
                return dict(match(), relation="absent", evidence={}, relevance_score=0.0)

        for mode, expected in (("bounded", 0), ("deeper", 1)):
            orchestrator = Orchestrator(client=Model())
            job = orchestrator.start_job([str(self.sources)], ["financial"], None, self.settings, coverage_mode=mode)
            self.assertEqual(self.poll(orchestrator, job)["counts"]["matched"], expected)
            case = orchestrator.store_for(job.id)
            if expected:
                [result] = [r for r in case.get_results(job.id) if r.is_match]
                locator = result.locator
                self.assertEqual(body[locator["start"]:locator["end"]], locator["quote"])
            self.assertTrue(any(a["details"]["truncated"] for a in case.get_attempts()))

    def test_locale_encodings_and_bounded_allocation(self):
        import codecs

        cases = [(b"saved", "saved", False), ("雪".encode(), "雪", False),
                 (codecs.BOM_UTF16_LE + "é".encode("utf-16-le"), "é", False),
                 (codecs.BOM_UTF16_BE + "é".encode("utf-16-be"), "é", False),
                 (b"complet\xe9", "completé", False), (b"ok\xe9", "oké", False),
                 (b"ok\xe9", "ok", True)]
        for data, expected, truncated in cases:
            with self.subTest(data=data, truncated=truncated):
                self.assertEqual(_decode_bytes(data, truncated)[0], expected)
        for value in (b"", b"x" * 511, b"x" * 512, b"x" * 513):
            self.source.write_bytes(value)
            self.assertEqual(_read_capped_bytes(self.source, 512), (value[:512], len(value) > 512))
        self.source.write_bytes(b"x" * 512)
        tracemalloc.start()
        try:
            self.assertEqual(_read_capped_bytes(self.source, 100*1024**2), (b"x" * 512, False))
            self.assertLess(tracemalloc.get_traced_memory()[1], 1024**2)
        finally:
            tracemalloc.stop()

    def test_provider_outage_bounds_calls_and_partial_lead_remains_visible(self):
        for i in range(4):
            (self.sources / f"source-{i}.txt").write_text("fixture marker", encoding="utf-8")

        class Offline:
            calls = 0
            def generate_text(self, **kwargs):
                self.calls += 1
                raise OllamaUnavailableError("synthetic disconnected provider")

        client = Offline()
        orchestrator, job, case = self.start(client)
        self.assertEqual(self.poll(orchestrator, job)["status"], "failed")
        self.assertEqual(client.calls, 1)
        self.assertEqual([a["outcome"] for a in case.get_attempts()], ["provider_unavailable"] * 5)
        self.assertFalse(case.get_results(job.id))

        class Partial(FixtureModel):
            def generate_text(self, *, system, prompt, model):
                if "Legal & Contracts" in system:
                    return {"_parse_error": True}
                return match()

        orchestrator, job, case = self.start(Partial(), ("financial", "legal"))
        state = self.poll(orchestrator, job)
        self.assertEqual(state["status"], "complete_with_gaps")
        self.assertEqual(state["counts"]["matched"], 5)
        self.assertEqual(sum(a["outcome"] == "invalid_response" for a in case.get_attempts()), 5)
        self.assertEqual(case.page_sources(lead="legal", analysis_pass="fast", outcome="invalid_response")["total"], 5)
        self.assertEqual(case.page_sources(lead="legal", analysis_pass="detailed")["total"], 0)
        self.assertEqual(case.page_sources(lead="financial", analysis_pass="detailed")["total"], 5)

    @unittest.skipUnless(os.name == "nt", "Windows exclusive source handle")
    def test_unavailable_root_and_locked_source_keep_scope_and_reason(self):
        import win32con
        import win32file

        locked = self.sources / "locked.txt"
        locked.write_text("fixture marker", encoding="utf-8")
        missing = self.root / "unavailable-tree"
        handle = win32file.CreateFile(str(locked), win32con.GENERIC_READ, 0, None,
                                      win32con.OPEN_EXISTING, win32con.FILE_ATTRIBUTE_NORMAL, None)
        try:
            orchestrator = Orchestrator(client=FixtureModel())
            job = orchestrator.start_job([str(self.sources), str(missing)], ["financial"], None, self.settings)
            state = self.poll(orchestrator, job)
        finally:
            handle.Close()
        case = orchestrator.store_for(job.id)
        self.assertEqual(state["status"], "complete_with_gaps")
        self.assertEqual(state["unknown_subtrees"], 1)
        self.assertEqual(state["counts"]["matched"], 1)
        attempts = case.get_attempts()
        self.assertEqual(sum(a["outcome"] == "unreadable" for a in attempts), 2)
        machine = json.loads((Path(job.output_folder) / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(machine["attempts"], attempts)

    def test_restart_reuses_scope_and_omits_finished_sources(self):
        (self.sources / "failed.txt").write_text("unfinished fixture marker", encoding="utf-8")

        class Intermittent(FixtureModel):
            failed = True
            def generate_text(self, *, system, prompt, model):
                if self.failed and "unfinished fixture" in prompt:
                    return {"_parse_error": True}
                return match()

        model = Intermittent()
        orchestrator, job, case = self.start(model)
        self.assertEqual(self.poll(orchestrator, job)["status"], "complete_with_gaps")
        original = case.page_sources()
        model.failed = False
        restarted = orchestrator.restart(job.id, self.settings)
        self.assertEqual(restarted.restart_of, job.id)
        self.assertEqual(self.poll(orchestrator, restarted)["status"], "done")
        resumed_case = orchestrator.store_for(restarted.id).page_sources()
        self.assertEqual([Path(item["file"]["display_path"]).name for item in resumed_case["items"]], ["failed.txt"])
        self.assertEqual(case.page_sources(), original)

    def test_changed_source_agrees_in_store_report_and_copy_manifest(self):
        for replacement in ("fixture chnged", "longer changed fixture"):
            self.source.write_text("fixture marker", encoding="utf-8")
            source = self.source
            original = source.stat()

            class Model(FixtureModel):
                def generate_text(self, *, system, prompt, model):
                    if model == "test-detailed":
                        source.write_text(replacement, encoding="utf-8")
                        os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
                    return match()

            orchestrator, job, case = self.start(Model())
            state = self.poll(orchestrator, job)
            self.assertEqual(state["status"], "complete_with_gaps")
            self.assertFalse(list((Path(self.settings.app_data_dir) / ".scratch-leases").glob("*.lease")))
            self.assertEqual(state["counts"]["copy_errors"], 1)
            self.assertEqual(state["counts"]["copied"], 0)
            [copy] = case.get_exports()
            self.assertIsNone(copy["path"])
            machine = json.loads((Path(job.output_folder) / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(machine["job"]["counts"], case.get_job(job.id).counts)
            self.assertEqual(machine["matches"][0]["copy_error"], copy["error"])
            self.assertIn(copy["error"], Path(state["report_path"]).read_text(encoding="utf-8"))

    def test_cancellation_drains_both_passes_and_export(self):
        for stage in ("fast_pass", "detailed_pass", "exporting"):
            with self.subTest(stage=stage):
                entered, release = threading.Event(), threading.Event()
                original_copy = output._copy_match

                def block():
                    entered.set()
                    if not release.wait(10):
                        raise TimeoutError("test release timed out")

                class Blocking(FixtureModel):
                    def generate_text(self, *, system, prompt, model):
                        if (stage == "fast_pass" and model == "test-fast"
                                or stage == "detailed_pass" and model == "test-detailed"):
                            block()
                        return match()

                def copy(*args, **kwargs):
                    if stage == "exporting":
                        block()
                    return original_copy(*args, **kwargs)

                with patch.object(output, "_copy_match", side_effect=copy):
                    orchestrator, job, case = self.start(Blocking())
                    try:
                        self.assertTrue(entered.wait(10))
                        orchestrator.cancel(job.id)
                        orchestrator.cancel(job.id)
                        self.assertEqual(orchestrator.get_progress(job.id)["status"], "cancel_requested")
                    finally:
                        release.set()
                    self.assertEqual(self.poll(orchestrator, job)["status"], "cancelled")
                    before = case.page_sources()
                    self.assertFalse(list((Path(self.settings.app_data_dir) / ".scratch-leases").glob("*.lease")))
                    orchestrator.shutdown()
                    reopened = db.Store(case.store.path).for_case(job.id).page_sources()
                    self.assertEqual(before, reopened)
                    self.assertFalse(before["job"]["report_path"])
                    self.assertTrue(before["items"][0]["preferred"])
                    self.assertEqual(before["job"]["counts"]["matched"], 1)

    def test_process_termination_in_each_phase_reopens_as_interrupted(self):
        code = """
import os, sys, time
from dataclasses import replace
from pathlib import Path
from tests.test_case_lifecycle import FixtureModel
from app import output, scanner
from app.config import get_settings
from app.pipeline.orchestrator import Orchestrator
root, state, marker, stage = map(Path, sys.argv[1:])
def checkpoint():
    marker.touch()
    while True:
        time.sleep(1)
class Fixture(FixtureModel):
    def generate_text(self, *, system, prompt, model):
        if stage.name in {model}:
            checkpoint()
        return super().generate_text(system=system,prompt=prompt,model=model)
if stage.name == "scanning":
    walk = scanner.walk
    def held(*args):
        checkpoint()
        yield from walk(*args)
    scanner.walk = held
if stage.name == "exporting":
    copy = output._copy_match
    def held(*args, **kwargs):
        checkpoint()
        return copy(*args, **kwargs)
    output._copy_match = held
settings = replace(get_settings(), app_data_dir=str(state), ollama_fast_model="fast_pass",
                   ollama_detailed_model="detailed_pass", ollama_max_concurrency=1)
orch = Orchestrator(client=Fixture())
with orch.store_for_settings(settings).desktop_owner():
    orch.start_job([str(root)], ["financial"], None, settings)
    while True:
        time.sleep(1)
"""
        for stage in ("scanning", "fast_pass", "detailed_pass", "exporting"):
            with self.subTest(stage=stage):
                marker = self.root / (stage + ".ready")
                state = self.root / (stage + "-state")
                process = subprocess.Popen([sys.executable, "-c", code, str(self.sources), str(state),
                                            str(marker), stage], stdout=subprocess.DEVNULL)
                try:
                    deadline = time.monotonic() + 30
                    while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(.025)
                    self.assertTrue(marker.exists(), f"{stage} checkpoint missing; child exit={process.poll()}")
                finally:
                    process.kill()
                    process.wait(10)
                store = db.Store(state / "deerstalker.db")
                with store.desktop_owner():
                    self.assertEqual(store.reconcile_interrupted(), 1)
                    self.assertEqual(store.reconcile_interrupted(), 0)
                [job] = store.list_cases()["cases"]
                self.assertEqual(job["status"], "interrupted")
                self.assertEqual(job["report_status"], "missing")
                if stage in ("detailed_pass", "exporting"):
                    self.assertTrue(store.for_case(job["id"]).get_results(job["id"]))
