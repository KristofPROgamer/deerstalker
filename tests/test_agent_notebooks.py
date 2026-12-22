"""Execute the cleared notebooks with synthetic GPU and tunnel boundaries."""
import atexit
import base64
from contextlib import redirect_stdout, closing
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agentkit import engine, host, wire
from tools import build_colab_notebooks as build


# Inject only the two unavailable services. Worker, router, grants, inner TLS,
# image transport and notebook subprocesses all run from the embedded sources.
_SIMULATE = r"""
import os
from contextlib import contextmanager
from agentkit import host
os.environ['DEERSTALKER_TEST_LOOPBACK'] = '1'
@contextmanager
def local(root, port, token, domain):
    assert token == 'synthetic-ngrok-token'
    yield 'http://127.0.0.1:' + str(port)
host._tunnel = local
if sys.argv[1] == 'worker':
    from agentkit import engine
    class Device:
        def __init__(self, root): pass
        def start(self, progress): progress('Synthetic GPU started')
        def close(self): pass
        def health(self):
            return dict(model=engine.MODEL, digest=engine.DIGEST, context=engine.CONTEXT, vision=True, gpu='fake GPU')
        def generate(self, message):
            return dict(model=engine.MODEL, digest=engine.DIGEST,
                        response={'received_image': message['images_b64'] == [engine._blue_png()]})
    engine.OllamaEngine = Device
host.main()
"""


class NotebookTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.capture = self.enterContext(redirect_stdout(io.StringIO()))

    def test_artifacts_match_and_have_no_stored_outputs(self):
        for role, filename in build.OUTPUTS.items():
            raw = (build.ROOT / filename).read_text(encoding="utf-8")
            self.assertTrue(raw == build.render(role), f"Regenerate {filename}")
            book = json.loads(raw)
            self.assertEqual(len({c["id"] for c in book["cells"]}), len(book["cells"]))
            self.assertTrue(book["metadata"]["colab"]["private_outputs"])
            self.assertNotIn("drive.mount(", raw)
            self.assertNotIn("synthetic-ngrok-token", raw)
            for cell in book["cells"]:
                if cell["cell_type"] == "code":
                    self.assertIsNone(cell["execution_count"])
                    self.assertEqual(cell["outputs"], [])
                    compile("".join(cell["source"]), filename, "exec")

    def test_bad_bundle_is_rejected_before_install(self):
        with self.assertRaisesRegex(RuntimeError, "sources changed"):
            exec(build._bundle("worker").replace("gemma3:4b", "invalid-tag"), {})

    def _run_notebook(self, role, worker_code=""):
        kernel = {}
        file = build.ROOT / build.OUTPUTS[role]
        cells = {c["id"]: "".join(c["source"]) for c in json.loads(file.read_bytes())["cells"]}
        real_start = subprocess.Popen
        real_tmp = tempfile.mkdtemp
        def private_temp(prefix, dir):
            return real_tmp(prefix=prefix, dir=self.home)
        def launch(args, **kw):
            self.assertNotIn("synthetic-ngrok-token", repr(args))
            self.assertNotIn("NGROK_AUTHTOKEN", kw["env"])
            if os.name == "nt":
                kw["env"]["SystemRoot"] = os.environ["SystemRoot"]
            args = list(args)
            idx = args.index("-c") + 1
            self.assertIn("run_module('agentkit.host'", args[idx])
            args[idx] = ("import sys; sys.path[:0]=['.', 'libs']; sys.path.extend("
                         + repr([p for p in sys.path if p]) + ")\n" + _SIMULATE)
            return real_start(args, **kw)
        def cleanup():
            atexit.unregister(kernel["_stop"])
            kernel["_stop"]()
        code = []
        def evaluate(js):
            code.append(re.search(r'field.value = "(DS1\.[A-Za-z0-9_=-]+)"', js)[1])
            return True
        modules = {
            "google.colab": SimpleNamespace(userdata=SimpleNamespace(get=lambda k: "synthetic-ngrok-token")),
            "google.colab.output": SimpleNamespace(eval_js=evaluate),
            "IPython.display": SimpleNamespace(HTML=lambda s:s, display=lambda s:None),
        }
        exec(cells["settings"], kernel)
        exec(cells["bundle"], kernel)
        with (patch.object(platform, "system", return_value="Linux"),
              patch.object(platform, "machine", return_value="x86_64"),
              patch.object(shutil, "which", return_value="synthetic-dpkg-deb"),
              patch.object(tempfile, "mkdtemp", side_effect=private_temp),
              patch.object(subprocess, "run") as installer):
            exec(cells["install"], kernel)
            self.assertIn("--require-hashes", installer.call_args.args[0])
            self.assertIn("--isolated", installer.call_args.args[0])
        self.addCleanup(cleanup)
        with (patch.dict(sys.modules, modules),
              patch("builtins.input", return_value="1"),
              patch("getpass.getpass", return_value=worker_code),
              patch.object(subprocess, "Popen", side_effect=launch)):
            for step in ("prepare", "tunnel", "controls"):
                exec(cells[step], kernel)
        self.assertNotIn("DS1.", self.capture.getvalue())
        self.assertNotIn("synthetic-ngrok-token", self.capture.getvalue())
        return kernel, code[0]

    def test_paired_notebook_subprocesses_and_image_transport(self):
        worker, invitation = self._run_notebook("worker")
        router, code = self._run_notebook("router", invitation)
        status, = router["_rpc"]("status")["workers"]
        self.assertEqual(set(status), {"name", "ready", "gpu", "model", "digest", "vision", "busy", "context"})
        with patch.dict(os.environ, {"DEERSTALKER_TEST_LOOPBACK": "1"}):
            with closing(wire.Channel(wire.connect(code, "router"))) as client:
                pool = client.call({"op": "pool"})
                row, = pool["workers"]
                self.assertTrue(row["ready"])
                with closing(wire.Channel(row["credential"])) as agent:
                    task = "a" * 32
                    reply = agent.call(dict(op="submit", task=task, prompt="Blue fixture", system="JSON only",
                                           grant=row["grant"], model=engine.MODEL, digest=engine.DIGEST,
                                           timeout=20, wait_ms=2500, images_b64=[engine._blue_png()]))
                    self.assertEqual(reply["state"], "done")
                    self.assertTrue(reply["response"]["received_image"])
                    ack = agent.call(dict(op="ack", grant=row["grant"], task=task))
                    self.assertEqual(ack["state"], "acked")
                fresh = worker["_rpc"]("invite")["code"]
                replacement, = router["_rpc"]("add", codes=[fresh, "invalid"])["workers"]
                self.assertEqual(status, replacement)
                self.assertIn("Paired 1 of 2 workers", self.capture.getvalue())
                renewed, = client.call({"op": "pool"})["workers"]
                self.assertTrue(renewed["ready"])
                self.assertNotEqual(row["grant"], renewed["grant"])
                self.assertNotEqual(row["credential"]["key"], renewed["credential"]["key"])
        for session in (router, worker):
            proc = session["SESSION"]
            session["_stop"]()
            self.assertEqual(proc.poll(), 0)
        self.assertFalse(any(b"synthetic-ngrok-token" in f.read_bytes()
                             for f in self.home.rglob("*") if f.is_file()))

    def test_status_uses_only_health_and_sanitizes_output(self):
        router = host.NotebookHost(self.home, "router", "test router")
        # A status check may not make a pool request that extends an existing grant.
        router.service = SimpleNamespace(status=lambda: [
            dict(name="worker", ready=True, grant="private", credential={"key": "private"})
        ])
        self.assertEqual(router.status(), [{"name": "worker", "ready": True}])
        router.close()

    def test_interrupted_invite_and_frontend_errors(self):
        kernel, _ = self._run_notebook("worker")
        proc = kernel["SESSION"]
        def display_failure(js):
            self.assertIn("DS1.", js)
            raise RuntimeError(js)
        with patch.dict(sys.modules, {
            "google.colab.output": SimpleNamespace(eval_js=display_failure),
            "IPython.display": SimpleNamespace(HTML=lambda s:s, display=lambda s:None),
        }):
            with self.assertRaisesRegex(RuntimeError, "private control") as caught:
                kernel["_pair"]()
            self.assertIsNone(caught.exception.__context__)
        self.assertNotIn("DS1.", self.capture.getvalue())
        with patch.object(proc.stdout, "readline", side_effect=KeyboardInterrupt):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                kernel["_rpc"]("invite")
        self.assertIsNone(kernel["SESSION"])
        self.assertEqual(proc.poll(), 0)
        (kernel["RUNTIME"] / "agentkit" / "wire.py").write_text("# simulated stale runtime")
        with self.assertRaisesRegex(RuntimeError, "source integrity"):
            kernel["_launch"]()

    def test_tunnel_process_receives_credential_only_in_environment(self):
        calls = []
        def connect(url, proto, pyngrok_config, **opts):
            self.assertEqual(os.environ["NGROK_AUTHTOKEN"], "synthetic-ngrok-token")
            self.assertIsNone(pyngrok_config.auth_token)
            self.assertFalse(opts["inspect"])
            self.assertEqual(opts["schemes"], ["https"])
            calls.append(url)
            return SimpleNamespace(public_url="https://synthetic.example")
        module = SimpleNamespace(conf=SimpleNamespace(PyngrokConfig=SimpleNamespace),
                                 ngrok=SimpleNamespace(connect=connect, kill=lambda **kwargs: calls.append("stopped")))
        with (patch.dict(sys.modules, {"pyngrok":module}), patch.dict(os.environ, {}, clear=True),
              patch.object(host, "_ngrok_binary", return_value="dummy")):
            with host._tunnel(self.home, 12345, "synthetic-ngrok-token", ""):
                self.assertNotIn("NGROK_AUTHTOKEN", os.environ)
        self.assertEqual(calls, ["http://127.0.0.1:12345", "stopped"])
        self.assertNotIn("synthetic-ngrok-token", (self.home / "ngrok.yml").read_text())

    def test_engine_rejects_mismatched_model_and_invalid_vision(self):
        adapter = engine.OllamaEngine(self.home)
        self.addCleanup(adapter.close)
        self.assertTrue(base64.b64decode(engine._blue_png()).startswith(b"\x89PNG"))
        with patch.object(adapter, "_request", return_value={"models": [{"name": engine.MODEL, "digest": "bad"}]}):
            with self.assertRaisesRegex(RuntimeError, "digest"):
                adapter._verify()
        for answer, image in (("green", 1), ("blue", True)):
            with patch.object(adapter, "generate", side_effect=[
                    {"response": {"answer": "PINE", "evidence": {"quote": "PINE"}}},
                    {"response": {"answer": answer, "evidence": {"image": image}}}]):
                with self.assertRaisesRegex(ValueError, "vision smoke"):
                    adapter.smoke(lambda _: None)

    def test_worker_warms_pinned_context_and_checks_gpu_residency(self):
        adapter = engine.OllamaEngine(self.home)
        self.addCleanup(adapter.close)
        calls = []

        def request(route, payload=None, timeout=None):
            if route == "version":
                return {"version": engine.OLLAMA_VERSION}
            if route == "tags":
                return {"models": [{"name": engine.MODEL, "digest": engine.DIGEST}]}
            if route == "show":
                return {"capabilities": ["completion", "vision"], "model_info": {"name": engine.MODEL}}
            if route == "ps":
                return {"models": [{"digest": engine.DIGEST, "size_vram": 4096 * 2**20}]}
            self.assertEqual(route, "generate")
            calls.append(payload)
            image = payload.get("images") == [engine._blue_png()]
            result = {"answer": "blue", "evidence": {"image": 1}} if image else {
                "answer": "PINE", "evidence": {"quote": "PINE"}}
            return {"model": engine.MODEL, "done": True, "response": json.dumps(result)}

        with (patch.object(adapter, "_request", side_effect=request),
              patch.object(engine, "_gpu", return_value=("synthetic GPU", 9000, 8000)),
              patch.object(shutil, "disk_usage", return_value=SimpleNamespace(free=20 * 1024**3)),
              patch.object(engine, "_install", return_value="synthetic"),
              patch.object(subprocess, "Popen") as process):
            process.return_value.poll.return_value = None
            adapter.start(lambda _: None)
            self.assertTrue(adapter.health()["vision"])
            self.assertEqual([p["options"]["num_ctx"] for p in calls], [engine.CONTEXT] * 3)
            self.assertEqual([p["options"]["temperature"] for p in calls[1:]], [0, 0])
            self.assertEqual(calls[0]["prompt"], "")
            self.assertNotIn("images", calls[1])
            self.assertEqual(calls[2]["images"], [engine._blue_png()])
            env = process.call_args.kwargs["env"]
            self.assertEqual(env["OLLAMA_NO_CLOUD"], "1")
            self.assertTrue(env["OLLAMA_HOST"].startswith("127.0.0.1:"))
            self.assertNotIn("NGROK_AUTHTOKEN", env)
