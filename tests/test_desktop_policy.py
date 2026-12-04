"""Synthetic case policy, transport, configuration and desktop ownership checks."""
from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import requests

import main
from app import api
from app.config import Settings
from app.destinations import case_policy
from app.pipeline.orchestrator import Orchestrator
from app.pipeline.worker_pool import build_client


def response(payload, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(payload).encode()
    return result


class DesktopPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = replace(Settings.load(None), app_data_dir=str(Path(self.tmp.name, 'state')),
                                google_api_keys=["SYNTHETIC_G"], ollama_cloud_api_keys=["SYNTHETIC_O"],
                                ollama_fast_model="test-fast", ollama_detailed_model="test-detailed")
        self.calls = []
        self.show = {"model_info": {"architecture": "fixture"}, "capabilities": ["vision", "completion"]}
        self.tags = {"models": [{"name": name + ":latest", "digest": "fixture-digest"}
                                for name in ("test-fast", "test-detailed")]}
        self.redirect = False

    def transport(self, _session, request, **kwargs):
        self.calls.append((request, kwargs))
        self.assertFalse(kwargs["allow_redirects"])
        self.assertFalse(kwargs.get("proxies"))
        path = urlsplit(request.url).path
        if path == "/api/tags":
            return response(self.tags)
        if path == "/api/show":
            return response(self.show)
        if self.redirect:
            reply = response({}, 307)
            reply.headers["Location"] = "https://example.invalid/fixture"
            return reply
        if path == "/api/generate":
            model = json.loads(request.body)["model"]
            if not hasattr(self, "retried"):
                self.retried = True
                return response({}, 503)
            verdict = {"tags": [], "relevance_score": 0.9, "summary": "Fixture", "reasoning": "Marker",
                       "flagged_interesting": False, "relation": "supports", "evidence": {"quote": "SYNTHETIC_MARKER"}}
            return response({"model": model, "response": json.dumps(verdict)})
        raise AssertionError("Unexpected provider endpoint")

    def test_default_case_two_passes_retry_and_proxy(self):
        root = Path(self.tmp.name, "scope")
        root.mkdir()
        (root / "fixture.txt").write_text("SYNTHETIC_MARKER", "utf8")
        runner = Orchestrator()
        with patch.dict(os.environ, {"HTTP_PROXY": "http://example.invalid:9999", "NO_PROXY": ""}), patch.object(
            requests.Session, "send", autospec=True, side_effect=self.transport
        ):
            job = runner.start_job([str(root)], [], "SYNTHETIC_MARKER", self.settings)
            worker = runner._jobs[job.id].thread
            if worker is not None:
                worker.join(25)
                self.assertFalse(worker.is_alive())
        saved = runner.store_for(job.id).get_job(job.id)
        self.assertEqual(saved.status, "done")
        self.assertEqual(saved.destination_policy, case_policy(self.settings).to_dict())
        urls = [urlsplit(req.url) for req, _ in self.calls]
        self.assertTrue(urls)
        self.assertEqual({url.hostname for url in urls}, {"127.0.0.1"})
        calls = [json.loads(req.body) for req, _ in self.calls if req.url.endswith("/api/generate")]
        self.assertEqual([body["model"] for body in calls], ["test-fast", "test-fast", "test-detailed"])
        self.assertTrue(all("SYNTHETIC_MARKER" in str(body) for body in calls))
        self.assertTrue(all("Authorization" not in req.headers for req, _ in self.calls))
        self.assertEqual(len(runner.store_for(job.id).get_results(job.id)), 2)

    def test_authorized_provider_records_recipient(self):
        self.retried = True
        root = Path(self.tmp.name, "authorized")
        root.mkdir()
        (root / "fixture.txt").write_text("SYNTHETIC_MARKER", "utf8")
        runner = Orchestrator()
        with patch.object(requests.Session, "send", autospec=True, side_effect=self.transport):
            job = runner.start_job([str(root)], [], "SYNTHETIC_MARKER", self.settings, destination="ollama-cloud")
            worker = runner._jobs[job.id].thread
            if worker is not None:
                worker.join(25)
                self.assertFalse(worker.is_alive())
        handle = runner.store_for(job.id)
        self.assertEqual(handle.get_job(job.id).destination_policy["recipient"], "https://ollama.com")
        results = handle.get_results(job.id)
        self.assertEqual({r.pass_type for r in results}, {"fast", "detailed"})
        self.assertTrue(all(r.provider == "https://ollama.com" and r.model_used == self.settings.ollama_model
                            for r in results))
        self.assertEqual([urlsplit(r.url).hostname for r, _ in self.calls], ["ollama.com", "ollama.com"])
        self.assertTrue(all(r.headers["Authorization"] == "Bearer SYNTHETIC_O" for r, _ in self.calls))

    def test_reject_remote_model_unknown_capability_and_redirect(self):
        for bad in ["http://example.invalid", "http://user:pass@127.0.0.1", "http://localhost:23/path"]:
            with self.assertRaisesRegex(ValueError, "OLLAMA_HOST"):
                replace(self.settings, ollama_host=bad)
        with self.assertRaisesRegex(ValueError, "Local-only"):
            case_policy(replace(self.settings, ollama_fast_model="fixture:cloud"))
        client = build_client(self.settings)
        with patch.object(requests.Session, "send", autospec=True, side_effect=self.transport):
            self.tags = {"models": []}
            self.assertFalse(client.health_check())
            with self.assertRaisesRegex(ValueError, "test-fast"):
                client.generate_text("", "SYNTHETIC_MARKER", model="test-fast")
            self.tags = {"models": [{"name": "test-fast:latest", "digest": "fixture"}]}
            self.show["remote_host"] = "https://ollama.com"
            with self.assertRaisesRegex(ValueError, "local weights"):
                client.generate_text("", "SYNTHETIC_MARKER", model="test-fast")
            del self.show["remote_host"]
            self.show["capabilities"] = ["completion"]
            with self.assertRaisesRegex(ValueError, "vision"):
                client.generate_vision("", "SYNTHETIC_MARKER", ["abc"], model="test-fast")
            self.assertFalse(any(req.url.endswith("/api/generate") for req, _ in self.calls))
            self.redirect = True
            with self.assertRaisesRegex(ValueError, "redirect"):
                client.generate_text("", "SYNTHETIC_MARKER", model="test-fast")
        self.assertEqual({urlsplit(r.url).hostname for r, _ in self.calls}, {"127.0.0.1"})

    def test_healthy_busy_slot_waits_and_cancellation_interrupts(self):
        client = build_client(replace(self.settings, google_api_keys=["SYNTHETIC_G", "SYNTHETIC_G2"]), "gemini")
        import time
        client._slots[1].cooldown_until = time.monotonic() + 30
        entered, release = threading.Event(), threading.Event()
        outcomes = []
        def block(_):
            entered.set()
            release.wait(5)
            return "first"
        first = threading.Thread(target=lambda: outcomes.append(client._call_with_retry(block)))
        first.start()
        self.assertTrue(entered.wait(2))
        second = threading.Thread(target=lambda: outcomes.append(client._call_with_retry(lambda _: "second")))
        second.start()
        self.assertTrue(second.is_alive())
        release.set()
        first.join(3)
        second.join(3)
        self.assertCountEqual(outcomes, ["first", "second"])
        client.cancelled.set()
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            client._call_with_retry(lambda _: "unexpected")

    def test_daemon_start_uses_selected_loopback_and_excludes_commercial_keys(self):
        settings = replace(self.settings, ollama_host="http://127.0.0.1:19005")
        with patch.dict(os.environ, {"GOOGLE_API_KEYS": "dummy_secret", "OLLAMA_API_KEYS":"dummy_secret"}), patch.object(
            main.socket, "create_connection", side_effect=ConnectionRefusedError
        ) as connect, patch.object(main.shutil, "which", return_value="fixture-ollama.exe"), patch.object(
            main.subprocess, "Popen"
        ) as spawn:
            main.start_local_ollama(settings)
        connect.assert_called_once_with(("127.0.0.1",19005),timeout=.4)
        spawn.assert_called_once()
        env = spawn.call_args.kwargs["env"]
        self.assertEqual(env["OLLAMA_HOST"],settings.ollama_host)
        self.assertEqual(env["OLLAMA_NO_CLOUD"],"1")
        self.assertNotIn("GOOGLE_API_KEYS",env)
        self.assertNotIn("OLLAMA_API_KEYS",env)

    def test_config_contract(self):
        for key, value in (("APP_PORT", ""), ("APP_PORT", "65536"), ("MAX_FILE_READ_MB", "-1"),
                           ("OLLAMA_TIMEOUT_SECONDS", "private-value"), ("PORTABLE_STAGE_BATCH_GIB", "0")):
            with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError) as error:
                Settings.load(None)
            self.assertIn(key, str(error.exception))
            self.assertNotIn("private-value", str(error.exception))
        with patch.dict(os.environ, {"OLLAMA_API_KEYS": "dummy_secret,dummy_secret"}):
            settings = Settings.load(None)
            self.assertEqual(settings.ollama_cloud_api_keys, ["dummy_secret"])
            self.assertNotIn("dummy_secret", repr(settings))
        self.assertEqual(Settings.load(None).ollama_cloud_api_keys, [])

    def test_session_protects_reads_actions_and_origin(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server, thread = main.start_backend(replace(self.settings, app_port=port))
        self.addCleanup(main.stop_backend, server, thread)
        self.assertTrue(main.wait_for_backend(port, 5))
        base = f"http://127.0.0.1:{port}/api/"
        browser = requests.Session()
        self.addCleanup(browser.close)
        browser.trust_env = False
        for method, route in (("GET", "roots"), ("GET", "scan/fixture/results"), ("POST", "scan"),
                              ("POST", "choose-folder"), ("POST", "scan/fixture/cancel"), ("POST", "open-folder")):
            self.assertEqual(browser.request(method, base + route, timeout=3).status_code, 401)
        browser.headers["Authorization"] = "Bearer " + main._sessions[port].token
        self.assertEqual(browser.get(base + "health", timeout=3).json(), {"ready": True})
        self.assertEqual(browser.get(base + "health", headers={"Origin": "http://untrusted.invalid"}, timeout=3).status_code, 403)
        self.assertEqual(browser.get(base + "health", headers={"Host": "untrusted.invalid"}, timeout=3).status_code, 403)
        self.assertEqual(browser.post(base + "open-folder", json={"path": self.tmp.name}, timeout=3).status_code, 404)
        with patch.object(api, "_choose_local_folder", return_value=self.tmp.name):
            self.assertEqual(browser.post(base + "choose-folder", timeout=3).json()["root"]["path"], self.tmp.name)

    def test_socket_readiness_delay_and_teardown(self):
        with socket.socket() as foreign:
            foreign.bind(("127.0.0.1", 0))
            foreign.listen()
            port = foreign.getsockname()[1]
            settings = replace(self.settings, app_port=port)
            with self.assertRaisesRegex(RuntimeError, "APP_PORT"):
                main.start_backend(settings)
            self.assertFalse(main.wait_for_backend(port, 0.1))
        entered, release = threading.Event(), threading.Event()
        def slow():
            entered.set()
            release.wait(5)
            return []
        with patch.object(api.scanner, "list_roots", slow):
            server, thread = main.start_backend(settings)
            try:
                self.assertTrue(main.wait_for_backend(port, 5))
                self.assertFalse(entered.is_set())
                token = main._sessions[port].token
                with requests.Session() as session:
                    session.trust_env = False
                    request = threading.Thread(target=session.get, args=(f"http://127.0.0.1:{port}/api/roots",),
                                               kwargs={"headers": {"Authorization": "Bearer " + token}, "timeout": 5})
                    request.start()
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(main.wait_for_backend(port, 1))
                    release.set()
                    request.join(3)
            finally:
                release.set()
                main.stop_backend(server, thread)
            self.assertFalse(thread.is_alive())
            self.assertFalse(main.wait_for_backend(port, 0.1))
