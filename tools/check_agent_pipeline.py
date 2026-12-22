"""Exercise the desktop, router, encrypted channels and workers on disposable loopback cases.

Run with python -m tools.check_agent_pipeline --out <new-directory>. The default
uses simulated service time. --real-model uses the installed Gemma weights in
a separate temporary Ollama profile, with no model downloads or tunnels.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import statistics
import subprocess
import tempfile
import threading
import time
import zipfile

from agentkit import wire
from agentkit.engine import DIGEST, MODEL, CONTEXT, OllamaEngine
from agentkit.services import Router, Worker


class Detector:
    def __init__(self, delay):
        self.delay = delay
        self.lock = threading.Lock()
        self.peak = self.active = self.calls = 0

    def health(self):
        return dict(model=MODEL, digest=DIGEST, gpu="Simulated delay", vision=True, context=CONTEXT)

    def generate(self, message):
        value = (self.generate_vision(**message) if message.get("images_b64")
                 else self.generate_text(**message))
        return dict(response=value, model=MODEL, digest=DIGEST)

    def generate_vision(self, *, images_b64, **_):
        from PIL import Image
        with Image.open(io.BytesIO(base64.b64decode(images_b64[0]))) as frame:
            red, _, blue = frame.convert("RGB").getpixel((5, 5))
        value = self.generate_text(prompt="QUILL-582" if red > blue else "ordinary")
        if red > blue:
            value["evidence"] = {"image": 1}
        return value

    def generate_text(self, *, prompt, **_):
        with self.lock:
            self.active += 1
            self.calls += 1
            self.peak = max(self.active, self.peak)
        try:
            time.sleep(self.delay)
            found = "QUILL-582" in prompt
            return dict(relevance_score=.91 if found else .01, tags=[], summary="Synthetic check",
                        reasoning="Marker check", flagged_interesting=False,
                        evidence={"quote":"QUILL-582"} if found else {},
                        relation="supports" if found else "absent")
        finally:
            with self.lock:
                self.active -= 1


def pair(stack, orch, engines):
    def host(role, name, build):
        peer = wire.Peer(role, name)
        service = build(peer)
        stack.callback(service.close)
        listener = wire.serve(peer, service)
        stack.callback(listener.close)
        return peer.invite(f"http://127.0.0.1:{listener.port}")
    workers = [host("worker", f"gpu-{n}", lambda p: Worker(p, eng))
               for n, eng in enumerate(engines)]
    invitation = host("router", "lab", lambda p: Router(p, workers))
    connected = orch.agents.connect(invitation)
    assert sum(w["ready"] for w in connected["workers"]) == len(workers)
    return connected["id"]


def start_model(root, stack):
    """Only copy published model files whose SHA-256 agrees with the pinned manifest."""
    source = Path(os.environ.get("OLLAMA_MODELS", Path.home()/".ollama"/"models"))
    target = root/"models"
    manifest = Path("manifests-v2/ollama.com/library/gemma3/4b")
    data = (source/manifest).read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Local model differs from the notebook pin")
    doc = json.loads(data)
    for name in (manifest, Path("manifests/registry.ollama.ai/library/gemma3/4b")):
        (target/name).parent.mkdir(parents=True, exist_ok=True)
        if (source/name).is_file():
            shutil.copyfile(source/name, target/name)
    (target/"blobs").mkdir()
    for digest in [DIGEST, *[x["digest"].split(":")[-1] for x in [doc["config"], *doc["layers"]]]]:
        relative = Path("blobs")/("sha256-"+digest)
        shutil.copyfile(source/relative, target/relative)
        with (target/relative).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("Model file failed verification")
    engine = OllamaEngine(root)
    stack.callback(engine.close)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{sock.getsockname()[1]}"
    engine.origin = "http://" + address
    env = {k: os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR","TEMP","TMP") if k in os.environ}
    env.update(HOME=str(root), USERPROFILE=str(root), OLLAMA_HOST=address, OLLAMA_MODELS=str(target),
               OLLAMA_NO_CLOUD="1", OLLAMA_CONTEXT_LENGTH=str(CONTEXT), OLLAMA_NUM_PARALLEL="1")
    engine.process = subprocess.Popen([shutil.which("ollama"), "serve"], cwd=root, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(80):
        try:
            version = engine._request("version")["version"]
            break
        except ConnectionError:
            time.sleep(.25)
        except OSError:
            time.sleep(.25)
    else:
        raise TimeoutError("Isolated Ollama startup")
    engine._verify()
    engine.smoke(print)
    resident = next(m for m in engine._request("ps")["models"] if m.get("digest") == DIGEST)
    engine.gpu = "Local Gemma test"
    engine.ready = True
    return engine, dict(version=version, digest=DIGEST, size_vram=resident.get("size_vram"))


def fixtures(path, count, real, mixed=False):
    path.mkdir()
    if mixed:
        from docx import Document
        from PIL import Image
        truth = {}
        with zipfile.ZipFile(path/"bundle.zip", "w") as archive:
            for n in range(count):
                group = n * 8 // count
                extension = "png" if group in (4, 5) else "docx" if group == 6 else "txt"
                name = f"source-{n:04}.{extension}"
                truth[name] = n % 4 == 0
                marker = "QUILL-582" if truth[name] else "ordinary"
                if extension == "docx":
                    doc = Document()
                    doc.add_paragraph(f"Item {n} {marker}")
                    doc.save(path/name)
                elif extension == "png":
                    Image.new("RGB", (192,192), (255,n%256,0) if truth[name] else (0,n%256,255)).save(path/name)
                elif group == 7:
                    archive.writestr(name, f"Archived item {n} {marker}")
                else:
                    (path/name).write_text(f"Item {n} {marker}")
        return "Find project markers and red swatches.", truth
    if not real:
        truth = {}
        for n in range(count):
            name = f"source-{n:04}.txt"
            truth[name] = n % 4 == 0
            (path / name).write_bytes((b"QUILL-582" if truth[name] else b"ordinary").ljust(512))
        return "Look for the project reference.", truth
    from PIL import Image, ImageDraw
    for name, body in {"a":"Packing inspection complete. On the box: one red triangle.",
                       "b":"Packing inspection complete. On the box: one blue circle.",
                       "c":"A red triangle was requested but is explicitly absent. The box displays a green square.",
                       "d":"The seal was stamped with a crimson three-sided polygon."}.items():
        (path / f"{name}.txt").write_text(body)
    for name in ("e","f"):
        image = Image.new("RGB", (192,192), "white")
        draw = ImageDraw.Draw(image)
        if name == "e":
            draw.polygon([(96,16),(16,176),(176,176)], fill="red")
        else:
            draw.ellipse([16,16,176,176], fill="blue")
        image.save(path / f"{name}.png")
    return ("Find files that depict a red triangle or affirm that a red triangle is present. "
            "Reject mentions of an absent triangle and other colours or shapes.",
            {p.name:p.stem in "ade" for p in path.iterdir()})


def scan(root, settings, folder, query, truth, engine, workers, real):
    from app.pipeline.orchestrator import Orchestrator
    with ExitStack() as stack:
        orch = Orchestrator(client=engine if not workers and not real else None)
        start = time.perf_counter()
        pool_id = pair(stack, orch, [engine]*workers) if workers else None
        stack.callback(orch.shutdown)
        ready = time.perf_counter()
        job = orch.start_job([str(folder)], [], query, replace(settings, app_data_dir=str(root)),
                             "agents" if workers else "local", pool_id=pool_id)
        store = orch.store_for(job.id)
        first = None
        while True:
            state = orch.get_progress(job.id)
            if first is None and state["counts"].get("assessed_targets"):
                first = time.perf_counter()-ready
            if state["status"] in ("done","complete_with_gaps","failed","error","interrupted","cancelled"):
                break
            if time.perf_counter()-ready > 900:
                raise TimeoutError("Case timed out")
            time.sleep(.015)
        elapsed = time.perf_counter()-ready
        report = json.loads((Path(job.output_folder)/"results.json").read_text("utf8"))
        sources = {r.id:Path(r.display_path).name for r in store.get_files_for_job(job.id)
                   if r.status != "skipped"}
        decisions = {sources[r["file_id"]]:r["affirmative"] for r in report["preferred"]}
        copies = {}
        for item in report["matches"]:
            name = sources[item["analysis"]["file_id"]]
            digest = hashlib.sha256(Path(item["copied_path"]).read_bytes()).hexdigest()
            if (folder/name).exists():
                body = (folder/name).read_bytes()
            else:
                with zipfile.ZipFile(folder/"bundle.zip") as archive:
                    body = archive.read(name)
            assert digest == item["sha256"] == hashlib.sha256(body).hexdigest()
            copies[name] = digest
        assert state["status"] == report["job"]["status"] and len(sources) == len(truth)
        assert sorted(copies) == sorted(k for k,v in decisions.items() if v)
        if not real:
            assert decisions == truth and state["status"] == "done", (state["status"],len(decisions))
            assert engine.calls == len(truth)+sum(truth.values())
        attempts = store.get_attempts()
        issues = [{"fixture": sources[a["file_id"]], "pass": a["pass_type"], "outcome": a["outcome"],
                   "reason": a["details"].get("reason")}
                  for a in attempts if a["outcome"] not in ("candidate_match", "explicit_negative")]
        timings = sorted(a["details"]["service_ms"] for a in attempts if "service_ms" in a["details"])
        return dict(workers=workers, sources=len(truth), status=state["status"], calls=len(attempts),
                    elapsed=round(elapsed,4), pairing=round(ready-start,4), first=first,
                    assessed_per_minute=round(state["counts"]["assessed_sources"]*60/elapsed,2),
                    peak=engine.peak if not real else None, copies=len(copies),
                    wrong=[k for k in truth if decisions.get(k)!=truth[k]],
                    gaps=state["counts"]["attempt_gaps"], issues=issues,
                    p95_ms=timings[int(.95*(len(timings)-1))] if timings else None,
                    bytes_sent=orch.agents.status()["bytes_sent"],
                    decisions=hashlib.sha256(json.dumps([decisions,copies],sort_keys=True).encode()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--real-model",action="store_true")
    parser.add_argument("--mixed",action="store_true",help="Include images, documents and ZIP members")
    parser.add_argument("--repeat",type=int,default=1)
    parser.add_argument("--size",type=int,default=24)
    parser.add_argument("--delay",type=float,default=.1)
    parser.add_argument("--workers",type=int,nargs="+",default=[0,1,3])
    args = parser.parse_args()
    if args.mixed and (args.real_model or args.size < 8 or args.size % 8):
        parser.error("--mixed uses the simulated detector and requires a size divisible by 8")
    if min(args.repeat, args.size) < 1 or args.delay < 0 or any(not 0 <= n <= 16 for n in args.workers):
        parser.error("Use positive counts, nonnegative delay and 0 to 16 workers")
    args.out.mkdir(parents=True, exist_ok=False)
    results = dict(real=args.real_model, mixed=args.mixed, runs=[], delay=None if args.real_model else args.delay)
    with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
        root = Path(work)
        for key in tuple(os.environ):
            if key.startswith(("GOOGLE_", "GEMINI_", "PORTABLE_", "OLLAMA_")) and key != "OLLAMA_MODELS":
                os.environ.pop(key)
        os.environ.update(APP_DATA_DIR=str(root/"logs"), PYTHON_DOTENV_DISABLED="1", OLLAMA_MODEL=MODEL)
        from app.config import get_settings
        stack.callback(logging.shutdown)
        settings = replace(get_settings(), ollama_max_concurrency=2)
        if args.real_model:
            engine, results["model"] = start_model(root, stack)
            settings = replace(settings, ollama_host=engine.origin, ollama_max_concurrency=1)
        folder = root/"sources"
        query, truth = fixtures(folder, args.size, args.real_model, args.mixed)
        results["fixture_sha256"] = hashlib.sha256(b"".join(
            hashlib.sha256(p.read_bytes()).digest() for p in sorted(folder.iterdir()))).hexdigest()
        modes = [0,1] if args.real_model else args.workers
        for n in range(args.repeat):
            for count in (modes if n%2==0 else reversed(modes)):
                if not args.real_model:
                    engine = Detector(args.delay)
                result = scan(root/f"case-{n}-{count}", settings, folder, query, truth, engine, count, args.real_model)
                print(result, flush=True)
                results["runs"].append(result)
                (args.out/"samples.json").write_text(json.dumps(results,indent=2))
        if not args.real_model:
            assert len({r["decisions"] for r in results["runs"]})==1
        results["medians"] = {k:statistics.median(r["elapsed"] for r in results["runs"]
                                                   if r["workers"]==k) for k in modes}
        print(results["medians"])
        (args.out/"samples.json").write_text(json.dumps(results,indent=2))


if __name__ == "__main__":
    main()
