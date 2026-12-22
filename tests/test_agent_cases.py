"""Exercise encrypted GPU dispatch all the way through real case publication."""
from contextlib import ExitStack, nullcontext
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

from agentkit.engine import DIGEST, MODEL
from agentkit.wire import WireError
from app import api
from app.config import get_settings
from app.pipeline.orchestrator import Orchestrator
from app.provider_reply import AdapterReply
from tools.check_agent_pipeline import Detector, pair


class AgentCases(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.base/"private-root-canary"
        self.folder.mkdir()
        self.config = replace(get_settings(), app_data_dir=str(self.base/"store"), ollama_model=MODEL,
                              ollama_fast_model=None, ollama_detailed_model=None, ollama_max_concurrency=1,
                              ollama_timeout_seconds=12, google_api_keys=[], ollama_cloud_api_keys=[])
        self.orch = Orchestrator()
        self.pool = self.orch.agents
        self.stack = self.enterContext(ExitStack())

    def bind(self, *engines):
        self.pool_id = pair(self.stack, self.orch, engines)
        self.stack.callback(self.orch.shutdown)
        return self.pool._roster

    def start(self, mode="agents", intents=(), query="Find the project marker.", coverage="bounded"):
        return self.orch.start_job([str(self.folder)], list(intents), query, self.config, mode,
                                   coverage, pool_id=self.pool_id)

    def settle(self, job):
        deadline = time.monotonic() + 30
        while job.id in self.orch._jobs:
            if time.monotonic() > deadline:
                self.fail("Worker drain timed out")
            time.sleep(.015)
        return self.orch.store_for(job.id)

    def sources(self, n=1, marker="QUILL-582"):
        for i in range(n):
            (self.folder/f"filename-canary-{i}.txt").write_text(f"{marker} entry {i}", encoding="utf8")

    def test_three_distinct_slots_both_passes_two_leads_and_immutable_counts(self):
        self.sources(6)
        model = Detector(.09)
        original = model.generate
        barrier = threading.Barrier(3)
        seen = []
        def generate(msg):
            seen.append(msg)
            if len(seen) <= 3:
                barrier.wait(8)
            return original(msg)
        model.generate = generate
        self.bind(model, model, model)
        job = self.start(intents=["financial"])
        case = self.settle(job)
        saved = case.get_job(job.id)
        self.assertEqual(saved.status, "done")
        self.assertEqual(saved.counts["assessed_sources"], 6)
        self.assertEqual(saved.counts["assessed_targets"], 12)
        self.assertEqual(saved.counts["successful_passes"], 24)
        self.assertEqual(len(seen), 24)
        self.assertNotIn("canary",json.dumps(seen))
        attempts = case.get_attempts()
        self.assertEqual(len({row["details"]["runtime_id"] for row in attempts}),3)
        self.assertEqual(len({row["details"]["agent_task"] for row in attempts}),24)
        self.assertEqual(len(case.get_exports()),12)
        for entry in case.get_exports():
            self.assertEqual(hashlib.sha256(Path(entry["path"]).read_bytes()).hexdigest(),entry["sha256"])
        data = (Path(job.output_folder)/"results.json").read_text("utf8")
        self.assertNotIn('"credential"',data)
        self.assertNotIn('"grant"',data)
        item = attempts[0]
        with self.assertRaises((ValueError,RuntimeError)):
            case.commit_attempt(item["file_id"],item["intent_id"],item["pass_type"],
                                item["outcome"],item["details"])
        self.assertEqual(len(case.get_attempts()),24)
        with case.store.transaction() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM agent_dispatches WHERE settled=1").fetchone()[0],24)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())

    def test_lost_reply_status_only_and_no_duplicate_dispatch(self):
        self.sources()
        model = Detector(.01)
        slot, = self.bind(model)
        original = slot.channel.call
        operations = []
        def lose(msg, timeout):
            result = original(msg, timeout)
            operations.append(msg["op"])
            if len(operations) == 1:
                raise WireError("simulated lost reply")
            return result
        slot.channel.call = lose
        job = self.start()
        case = self.settle(job)
        self.assertEqual(case.get_job(job.id).status,"done")
        self.assertEqual(operations[:2],["submit","status"])
        self.assertEqual(model.calls,2)
        self.assertTrue(case.get_attempts()[0]["details"]["queried_after_disconnect"])

    def test_agent_restart_requires_review_and_local_case_never_contacts_pool(self):
        self.sources(marker="negative")
        model = Detector(0)
        self.orch = Orchestrator(client=model)
        self.pool = self.orch.agents
        slot, = self.bind(Detector(0))
        self.assertEqual(self.pool.refresh()["id"],self.pool_id)
        with patch.object(slot.channel,"call",side_effect=AssertionError), patch.object(
                self.pool.router,"call",side_effect=AssertionError):
            job = self.start("local")
            self.assertEqual(self.settle(job).get_job(job.id).status,"done")
            self.assertEqual(model.calls,1)
        with patch.object(api,"orchestrator",self.orch),patch.object(api,"settings",self.config):
            self.assertEqual({d["destination"] for d in api.get_destinations()["destinations"]},
                             {"local","agents","hybrid"})
            self.assertNotIn("credential",json.dumps(api.agent_status()))
            with self.assertRaises(api.HTTPException):
                api.start_scan(api.ScanRequest(roots=[str(self.folder)],destination="agents",
                                               custom_query="marker",pool_id="old-approval"))
        self.pool.disconnect()
        with self.assertRaises(ValueError):
            self.start()

    def test_explicit_worker_failure_reassigned_with_one_winner(self):
        self.sources()
        a, b = self.bind(Detector(.01), Detector(.01))
        a.rtt, b.rtt = 0, .2
        original = a.channel.call
        def decline(msg, timeout):
            if msg["op"]=="submit":
                return {"ok":False,"error":"unavailable"}
            return original(msg,timeout)
        a.channel.call = decline
        job = self.start()
        case = self.settle(job)
        self.assertEqual(case.get_job(job.id).status,"done")
        self.assertEqual(self.pool.retries,1)
        fast, detailed = case.get_attempts()
        self.assertEqual(len(fast["details"]["dispatches"]),2)
        self.assertEqual(fast["details"]["runtime_id"],b.id)
        self.assertEqual(detailed["details"]["runtime_id"],b.id)
        self.assertEqual(case.get_job(job.id).counts["successful_passes"],2)

    def test_all_down_is_bounded_and_gaps_visible(self):
        self.sources(5)
        slot, = self.bind(Detector(0))
        with patch.object(slot.channel,"call",side_effect=WireError("offline")) as call:
            job = self.start()
            case = self.settle(job)
        self.assertEqual(case.get_job(job.id).status,"failed")
        self.assertEqual(call.call_count,2)
        self.assertEqual(len(case.get_attempts()),5)
        self.assertEqual(case.get_job(job.id).counts["assessed_targets"],0)

    def test_checked_vision_cache_and_typed_invalid_verdict(self):
        Image.new("RGB",(80,80),"blue").save(self.folder/"filename-canary.png")
        model = Detector(0)
        def generate(msg):
            self.assertTrue(msg["images_b64"])
            value = model.generate_text(prompt="QUILL-582")
            value["evidence"] = {"image":1 if model.calls <= 2 else 200}
            return dict(response=value,model=MODEL,digest=DIGEST)
        model.generate = generate
        slot, = self.bind(model)
        original = slot.channel.call
        uploads=[]
        def record(msg, timeout):
            if msg["op"]=="submit":
                uploads.append(bool(msg.get("images_b64")))
            return original(msg,timeout)
        slot.channel.call = record
        job = self.start(intents=["financial"])
        case = self.settle(job)
        # A second lead can reuse its own pass's image. The detailed JPEG uses
        # different bytes and must be transferred and checked independently.
        self.assertEqual(uploads,[True,False,True,False])
        self.assertFalse(slot.cached)
        self.assertEqual([a["outcome"] for a in case.get_attempts()],
                         ["candidate_match"] * 2 + ["invalid_response"] * 2)
        self.assertEqual(case.get_job(job.id).status,"complete_with_gaps")
        self.assertEqual(case.get_results(job.id)[0].locator["image"],1)
        self.assertEqual(len(case.get_exports()),2)

    def test_cancellation_releases_capacity_and_fences_late_worker(self):
        self.sources(5)
        model = Detector(.05)
        running, release = threading.Event(),threading.Event()
        original = model.generate
        def blocked(message):
            running.set()
            release.wait(7)
            return original(message)
        model.generate = blocked
        self.bind(model)
        job = self.start()
        try:
            self.assertTrue(running.wait(10))
            with self.assertRaises(ValueError):
                self.pool.disconnect()
            self.assertIn("agent_stats",self.orch.get_progress(job.id))
            self.orch.cancel(job.id)
            self.orch.cancel(job.id)
            case = self.settle(job)
            self.assertEqual(case.get_job(job.id).status,"cancelled")
            self.assertEqual(self.pool.status()["active_cases"],0)
            self.assertEqual(self.pool._prepared,0)
        finally:
            release.set()
        time.sleep(.1)
        self.assertFalse(case.get_results(job.id))

    def test_hybrid_preserves_local_admission_cap_and_case_isolation(self):
        self.sources(4, marker="negative")
        self.bind(Detector(.08))
        local = Detector(.09)
        def reply(*args, **kwargs):
            return AdapterReply(local.generate_text(**kwargs), provider="local",model=MODEL,
                                observed_model=MODEL, observed_model_digest=DIGEST)
        with patch("app.ollama_client.OllamaClient.generate_text",side_effect=reply):
            a = self.start("hybrid")
            b = self.start("local")
            cases = [self.settle(j) for j in (a,b)]
        self.assertEqual(local.peak,1)
        for job, case in zip((a,b),cases):
            self.assertEqual(case.get_job(job.id).status,"done")
            self.assertEqual({r.job_id for r in case.get_results(job.id)},{job.id})
        self.assertEqual({r.provider for r in cases[1].get_results(b.id)},{"local"})
        self.assertEqual(len({r.provider for r in cases[0].get_results(a.id)}),2)

    def test_expired_slot_renews_and_busy_decline_reuses_same_task(self):
        self.sources(marker="negative")
        model = Detector(0)
        slot, = self.bind(model)
        slot.expires = self.pool._refresh_at = 0
        original = slot.channel.call
        tasks = []
        def delayed(msg, timeout):
            if msg["op"] == "submit":
                tasks.append(msg["task"])
                if len(tasks) == 1:
                    return {"ok":False, "error":"busy"}
            return original(msg, timeout)
        slot.channel.call = delayed
        job = self.start()
        case = self.settle(job)
        self.assertEqual(case.get_job(job.id).status, "done")
        self.assertEqual(tasks, [case.get_attempts()[0]["details"]["agent_task"]] * 2)
        self.assertEqual(model.calls, 1)

    def test_hybrid_timeout_is_not_replayed_on_another_worker(self):
        from requests import Timeout
        self.sources(marker="negative")
        remote = Detector(0)
        slot, = self.bind(remote)
        slot.rtt = .25
        with (patch("app.ollama_client.OllamaClient._check_dispatch", return_value=(MODEL, DIGEST)),
              patch("app.ollama_client.request_direct", side_effect=Timeout("lost")) as request):
            job = self.start("hybrid")
            case = self.settle(job)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(remote.calls, 0)
        self.assertFalse(case.get_results(job.id))
        details = case.get_attempts()[0]["details"]
        self.assertEqual(details["dispatches"][0]["error"], "local_reply_lost")

    def test_hybrid_wrong_local_model_blocked_before_generation(self):
        self.sources(marker="negative")
        remote = Detector(0)
        slot, = self.bind(remote)
        slot.rtt = .25
        with (patch("app.ollama_client.OllamaClient._check_dispatch", return_value=(MODEL, "0"*64)),
              patch("app.ollama_client.request_direct") as request):
            job = self.start("hybrid")
            case = self.settle(job)
        request.assert_not_called()
        self.assertEqual(remote.calls, 1)
        self.assertEqual(case.get_job(job.id).status, "done")
        self.assertEqual(len(case.get_attempts()[0]["details"]["dispatches"]), 2)

    def test_context_limit_stops_upload_and_reports_the_gap(self):
        self.sources()
        model = Detector(0)
        info = model.health()
        model.health = lambda: dict(info, context=1024)
        slot, = self.bind(model)
        job = self.start()
        case = self.settle(job)
        attempt, = case.get_attempts()
        self.assertEqual((model.calls, slot.bytes), (0,0))
        self.assertFalse(attempt["details"]["provider_invoked"])
        self.assertEqual(attempt["outcome"], "partial")
        self.assertIn("context", attempt["details"]["reason"])

    def test_shared_slots_during_slow_renewal_and_two_agent_cases(self):
        self.sources(4, marker="negative")
        model = Detector(.1)
        self.bind(model, model)
        entered, release = threading.Event(), threading.Event()
        original = self.pool._fetch
        def blocked(*args):
            entered.set()
            release.wait(5)
            return original(*args)
        with patch.object(self.pool,"_fetch", side_effect=blocked):
            self.pool._refresh_at = 0
            a = self.start()
            try:
                self.assertTrue(entered.wait(5))
                deadline = time.monotonic() + 3
                while model.calls < 2 and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertGreaterEqual(model.calls, 2)
            finally:
                release.set()
            b = self.start()
            for job in (a, b):
                case = self.settle(job)
                self.assertEqual(case.get_job(job.id).status, "done")
                self.assertEqual(len(case.get_attempts()), 4)
        self.assertEqual(model.peak, 2)
        self.assertEqual(self.pool._prepared, 0)

    def test_repeated_engine_failure_stops_dispatching(self):
        self.sources(7)
        model = Detector(0)
        self.bind(model)
        with patch.object(model, "generate", side_effect=RuntimeError("unavailable")) as generate:
            job = self.start()
            case = self.settle(job)
        self.assertEqual(generate.call_count, 2)
        self.assertEqual(case.get_job(job.id).status, "failed")
        self.assertEqual(len(case.get_attempts()), 7)

    def test_deeper_mode_keeps_tail_evidence_and_archive_copy(self):
        body = b"ordinary " * 1200 + b"QUILL-582"
        with zipfile.ZipFile(self.folder/"private-name.zip", "w") as archive:
            archive.writestr("nested/private-notes.txt", body)
        model = Detector(0)
        self.bind(model)
        job = self.start(coverage="deeper")
        case = self.settle(job)
        fast, detailed = case.get_attempts()
        self.assertEqual((fast["outcome"], detailed["outcome"]), ("partial", "candidate_match"))
        match, = case.get_exports()
        self.assertEqual(Path(match["path"]).read_bytes(), body)
        result, = [r for r in case.get_results(job.id) if r.pass_type == "detailed"]
        self.assertEqual(result.locator["start"], body.index(b"QUILL"))

    def test_two_simulated_phone_batches_preserved_before_cleanup(self):
        from app import portable_devices as phone
        from tests.test_staging import Item, Shell
        staging = self.base / "staging"
        staging.mkdir()
        self.config.portable_stage_dir = str(staging)
        items = [Item(name+".txt", b"QUILL-582 "+name.encode()) for name in ("alpha","beta")]
        shell = Shell(items)
        stage = phone._stage_batches
        def one(shell, folder, root, title, staging, limit, callback, **kwargs):
            return stage(shell, folder, root, title, staging, 16, callback, **kwargs)
        self.bind(Detector(.01))
        with (patch.object(phone,"_shell_session",return_value=nullcontext(shell)),
              patch.object(phone,"_find_storage_folder",return_value=object()),
              patch.object(phone,"_iter_source_files",return_value=[(i,i.Name,i.Name) for i in items]),
              patch.object(phone,"_copy_completed",side_effect=shell.complete_copy),
              patch.object(phone,"_stage_batches", side_effect=one)):
            job = self.orch.start_job([phone.encode_root("synthetic-phone")], [], "Find the marker",
                                      self.config, "agents", pool_id=self.pool_id)
            case = self.settle(job)
        self.assertEqual(case.get_job(job.id).status, "done")
        self.assertEqual(len(case.get_attempts()), 4)
        self.assertEqual({Path(m["path"]).read_bytes() for m in case.get_exports()}, {i.data for i in items})
        self.assertEqual(list(staging.iterdir()), [])
