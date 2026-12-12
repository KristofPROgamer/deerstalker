"""Verify provider outage and model identity through the normal HTTP and case paths."""

import json
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests

from app.config import get_settings
from app.pipeline.orchestrator import Orchestrator


_REPLY = {
    "relevance_score": .9, "summary": "The marker appears.", "reasoning": "Synthetic fixture",
    "tags": [], "flagged_interesting": False, "relation": "supports",
    "evidence": {"quote": "fixture marker"},
    "provider": "content-cannot-attest", "model_used": "forged",
    "model_digest": "forged",
}


class FixtureHandler(BaseHTTPRequestHandler):
    def deliver(self, code, document):
        body = json.dumps(document).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.calls.append(self.path)
        if self.path != "/api/tags":
            self.deliver(404, {})
        elif self.server.tags_unavailable:
            self.deliver(503, {})
        else:
            self.deliver(200, {
                "models": [{"name": model + ":latest", "digest": char * 64}
                           for model, char in (("fast-fixture", "a"), ("detail-fixture", "b"))],
            })

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(self.path)
        if self.path == "/api/show":
            self.deliver(200, {"model_info": {"architecture": "fixture"}, "capabilities": ["completion"]})
        elif self.path == "/api/generate":
            if self.server.success_limit == 0:
                self.deliver(503, {})
                return
            if self.server.success_limit is not None:
                self.server.success_limit -= 1
            model = data["model"] + ":latest"
            if self.server.mismatch and data["model"] == "detail-fixture":
                model = "unexpected-fixture:latest"
            self.deliver(200, {"model": model, "response": json.dumps(_REPLY)})
        else:
            self.deliver(404, {})

    def log_message(self, *_):
        pass


class ProviderRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.root / "sources"
        self.directory.mkdir()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        self.server.calls = []
        self.server.success_limit = None
        self.server.tags_unavailable = False
        self.server.mismatch = False
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .025})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.settings = replace(
            get_settings(), app_data_dir=str(self.root / "state"), portable_stage_dir=None,
            ollama_host=f"http://127.0.0.1:{self.server.server_port}",
            ollama_model="fast-fixture", ollama_fast_model="fast-fixture", ollama_detailed_model="detail-fixture",
            ollama_timeout_seconds=1, ollama_max_concurrency=1, google_api_keys=[], ollama_cloud_api_keys=[],
        )
        self.enterContext(patch("app.ollama_client._BACKOFF_BASE_SECONDS", .02))

    def scan(self, count, *, settings=None, destination="local", custom_lead=None):
        for i in range(count):
            (self.directory / f"source-{i}.txt").write_text("fixture marker", encoding="utf-8")
        runner = Orchestrator()
        self.addCleanup(runner.shutdown)
        job = runner.start_job([str(self.directory)], ["financial"] if custom_lead is None else [], custom_lead,
                               settings or self.settings, destination=destination)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            progress = runner.get_progress(job.id)
            if progress["status"] in {"done", "complete_with_gaps", "failed", "error"}:
                return runner.store_for(job.id), progress
            time.sleep(.025)
        self.fail("Synthetic investigation did not finish")

    def test_persistent_http_outage_latches_after_one_retry_series(self):
        self.server.success_limit = 0
        case, progress = self.scan(5)
        self.assertEqual(progress["status"], "failed")
        self.assertEqual(progress["counts"]["assessed_targets"], 0)
        self.assertEqual(self.server.calls.count("/api/generate"), 3)
        self.assertEqual(self.server.calls.count("/api/tags"), 3)
        attempts = case.get_attempts()
        self.assertEqual([a["outcome"] for a in attempts], ["provider_unavailable"] * 5)
        self.assertTrue(all(a["details"]["reason"] for a in attempts))
        self.assertFalse(case.get_results(case.id))

    def test_mid_run_http_outage_preserves_preliminary_evidence(self):
        self.server.success_limit = 1
        case, progress = self.scan(5)
        self.assertEqual(progress["status"], "complete_with_gaps")
        self.assertEqual(progress["counts"]["assessed_targets"], 1)
        self.assertEqual(self.server.calls.count("/api/generate"), 4)
        results = case.get_results(case.id)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].pass_type, "fast")
        self.assertTrue(results[0].is_match)
        attempts = case.get_attempts()
        self.assertEqual(sum(a["outcome"] == "provider_unavailable" for a in attempts), 5)
        self.assertTrue(all(a["details"]["reason"] for a in attempts if a["outcome"] == "provider_unavailable"))

    def test_preflight_http_outage_never_sends_evidence(self):
        self.server.tags_unavailable = True
        case, progress = self.scan(5)
        self.assertEqual(progress["status"], "failed")
        self.assertEqual(self.server.calls, ["/api/tags"] * 3)
        self.assertEqual([a["outcome"] for a in case.get_attempts()], ["provider_unavailable"] * 5)

    def test_records_requested_reported_model_and_preflight_digest_separately(self):
        case, progress = self.scan(1)
        self.assertEqual(progress["status"], "done")
        results = {r.pass_type: r for r in case.get_results(case.id)}
        for pass_type, request, digest in (
            ("fast", "fast-fixture", "a" * 64), ("detailed", "detail-fixture", "b" * 64),
        ):
            result = results[pass_type]
            self.assertEqual(result.requested_model, request)
            self.assertEqual(result.reported_model, request + ":latest")
            self.assertEqual(result.observed_model_digest, digest)
            self.assertEqual(result.observed_model, request + ":latest")
            self.assertEqual(result.model_digest_source, "ollama_tags_preflight")
            self.assertIsNone(result.model_digest)
            self.assertEqual(result.provider, self.settings.ollama_host)

    def test_mismatched_response_model_is_auditable_and_does_not_replace_fast_result(self):
        self.server.mismatch = True
        case, progress = self.scan(1)
        self.assertEqual(progress["status"], "complete_with_gaps")
        attempts = {a["pass_type"]: a for a in case.get_attempts()}
        detail = attempts["detailed"]
        self.assertEqual(detail["outcome"], "invalid_response")
        self.assertEqual(detail["details"]["requested_model"], "detail-fixture")
        self.assertEqual(detail["details"]["reported_model"], "unexpected-fixture:latest")
        self.assertEqual(detail["details"]["observed_model_digest"], "b" * 64)
        self.assertEqual(detail["details"]["model_identity"], "mismatch")
        self.assertEqual([r.pass_type for r in case.get_results(case.id)], ["fast"])

    def test_commercial_pool_bounds_slot_failures_across_sources(self):
        used = []

        def limit(_session, prepared, **kwargs):
            used.append(prepared.headers["x-goog-api-key"])
            self.assertTrue(prepared.url.startswith("https://generativelanguage.googleapis.com/"))
            response = requests.Response()
            response.status_code = 429
            response._content = b"{}"
            return response

        settings = replace(self.settings, google_api_keys=["SYNTHETIC_1", "SYNTHETIC_2"], gemini_timeout_seconds=1)
        with patch.object(requests.Session, "send", autospec=True, side_effect=limit):
            case, progress = self.scan(5, settings=settings, destination="gemini")
        self.assertEqual(progress["status"], "failed")
        self.assertEqual(progress["counts"]["assessed_targets"], 0)
        self.assertCountEqual(used, ["SYNTHETIC_1", "SYNTHETIC_2"])
        self.assertEqual([a["outcome"] for a in case.get_attempts()], ["provider_unavailable"] * 5)

    def test_server_attribution_survives_commercial_credential_reordering(self):
        def transport(_session, prepared, **kwargs):
            self.assertTrue(prepared.url.endswith("/models/alias-fixture:generateContent"))
            response = requests.Response()
            response.status_code = 200
            response._content = json.dumps({
                "modelVersion": prepared.headers["x-goog-api-key"].replace("SYNTHETIC", "fixture-version"),
                "candidates": [{"content": {"parts": [{"text": json.dumps(_REPLY)}]}}],
            }).encode()
            return response

        settings = replace(self.settings, google_api_keys=["SYNTHETIC-1", "SYNTHETIC-2"], gemini_model="alias-fixture")
        with patch.object(requests.Session, "send", autospec=True, side_effect=transport):
            previous, _ = self.scan(1, settings=settings, destination="gemini")
            reversed_keys = replace(settings, google_api_keys=list(reversed(settings.google_api_keys)))
            current, _ = self.scan(1, settings=reversed_keys, destination="gemini")
        for case, version in ((previous, "fixture-version-1"), (current, "fixture-version-2")):
            results = case.get_results(case.id)
            self.assertEqual(len(results), 2)
            self.assertTrue(all(result.provider == "https://generativelanguage.googleapis.com" for result in results))
            self.assertTrue(all(result.requested_model == "alias-fixture" for result in results))
            self.assertTrue(all(result.reported_model == version for result in results))
            self.assertTrue(all(result.model_digest is None for result in results))

    def test_checked_locator_and_relation_still_require_review(self):
        (self.directory / "source-0.txt").write_text(
            "The fixture marker is present, but a second marker was absent.", encoding="utf-8",
        )
        case, progress = self.scan(0)
        self.assertEqual(progress["status"], "done")
        results = case.get_results(case.id)
        self.assertEqual(len(results), 2)
        for result in results:
            self.assertTrue(result.is_match)
            self.assertEqual(result.locator["quote"], "fixture marker")
            self.assertEqual(result.model_relation, "supports")
            self.assertEqual(result.review_status, "pending")
        for attempt in case.get_attempts():
            self.assertEqual(attempt["details"]["review_status"], "pending")
        report_path = Path(case.get_job(case.id).report_path)
        machine = json.loads(report_path.with_name("results.json").read_text(encoding="utf-8"))
        self.assertEqual(machine["matches"][0]["analysis"]["review_status"], "pending")

    def test_oversized_assembled_prompt_is_partial_before_transport(self):
        case, progress = self.scan(1, custom_lead="á" * 7_000)
        self.assertEqual(progress["status"], "complete_with_gaps")
        self.assertEqual(self.server.calls, [])
        attempt, = case.get_attempts()
        self.assertEqual(attempt["outcome"], "partial")
        self.assertFalse(attempt["details"]["provider_invoked"])
        self.assertTrue(attempt["details"]["truncated"])
        self.assertEqual(attempt["details"]["unexamined_ranges"][-1]["unit"], "prompt")
