"""Private Ollama engine for the GPU notebook. No externally supplied HTTP target."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import struct
import subprocess
import tarfile
import tempfile
import time
import zlib

import requests


MODEL = "gemma3:4b"
DIGEST = "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7"
CONTEXT = 16384
OLLAMA_VERSION = "0.40.19"
_ARCHIVE = f"https://github.com/ollama/ollama/releases/download/v{OLLAMA_VERSION}/ollama-linux-amd64.tar.zst"
_SHA256 = "8eb99f9dd91c82f4c51a2c891415bfbdf07bd43f627d82514c47dfd613d2070f"
_REPLY_LIMIT = 128 * 1024


def _install(root, progress):
    """Fetch the exact prebuilt Linux release into a private, runtime-local directory."""
    import zstandard
    package = root / "ollama"
    executable = package / "bin" / "ollama"
    if executable.is_file() and (package / ".verified").read_text() == _SHA256:
        return executable
    if package.exists():
        raise RuntimeError("The runtime folder already contains a different installation")
    archive = root / "ollama.tar.zst"
    progress("Downloading the pinned Ollama Linux runtime")
    try:
        with requests.get(_ARCHIVE, stream=True, timeout=(15, 120)) as download:
            download.raise_for_status()
            checksum = hashlib.sha256()
            count = 0
            with archive.open("wb") as target:
                for chunk in download.iter_content(2**20):
                    count += len(chunk)
                    if count > 2 * 1024**3:
                        raise RuntimeError("Runtime package exceeds the size limit")
                    checksum.update(chunk)
                    target.write(chunk)
            if checksum.hexdigest() != _SHA256:
                raise RuntimeError("Runtime package integrity check failed")
        progress("Verified the release SHA-256. Unpacking the runtime")
        with tempfile.TemporaryDirectory(dir=root) as work:
            staging = Path(work, "unpacked")
            staging.mkdir()
            with archive.open("rb") as source, zstandard.ZstdDecompressor().stream_reader(source) as stream:
                with tarfile.open(fileobj=stream, mode="r|") as package_tar:
                    package_tar.extractall(staging, filter="data")
            if not (staging / "bin/ollama").is_file():
                raise RuntimeError("The package lacks the Ollama executable")
            (staging / ".verified").write_text(_SHA256)
            staging.rename(package)
    finally:
        archive.unlink(missing_ok=True)
    return executable


def _gpu():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("The GPU notebook needs Linux x86_64")
    rows = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
        text=True, timeout=15
    ).strip().splitlines()
    name, vram = rows[0].rsplit(",", 1)
    ram = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                   if line.startswith("MemAvailable:"))) // 1024
    if int(vram) < 6000 or ram < 2048:
        raise RuntimeError("Insufficient available VRAM or host RAM")
    return name.strip(), int(vram), ram


def _blue_png():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 128, 128, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress((b"\x00" + b"\x00\x00\xff" * 128) * 128))
    return base64.b64encode(data + chunk(b"IEND", b"")).decode()


class OllamaEngine:
    """Owns its loopback daemon. Every model call is preceded by a registry check."""

    def __init__(self, root):
        self.root = Path(root)
        self.http = requests.Session()
        self.http.trust_env = False
        self.http.headers.update({"Accept-Encoding": "identity"})
        self.process = None
        self.origin = None
        self.gpu = None
        self.ready = False

    def _request(self, route, payload=None, timeout=5):
        if self.process is None or self.process.poll() is not None:
            raise RuntimeError("Owned model server stopped")
        with self.http.request("GET" if payload is None else "POST", self.origin + "/api/" + route,
                               json=payload, timeout=timeout, allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                raise RuntimeError("Model endpoint unavailable")
            body = response.raw.read(_REPLY_LIMIT + 1)
            if len(body) > _REPLY_LIMIT:
                raise ValueError("Model endpoint exceeded reply budget")
            result = json.loads(body)
            if not isinstance(result, dict) or result.get("error"):
                raise ValueError("Model endpoint returned an error")
            return result

    def _verify(self):
        entry = next((e for e in self._request("tags")["models"] if e.get("name") == MODEL), {})
        if entry.get("digest") != DIGEST or entry.get("remote_host") or entry.get("remote_model"):
            raise RuntimeError("Installed model digest mismatch")
        spec = self._request("show", {"model": MODEL})
        if (spec.get("remote_host") or spec.get("remote_model") or not spec.get("model_info")
                or not {"completion", "vision"}.issubset(spec.get("capabilities", []))):
            raise RuntimeError("Missing local text or vision capability")

    def start(self, progress):
        if self.process is not None:
            raise RuntimeError("The engine owns an existing process")
        self.gpu, vram, ram = _gpu()
        disk = shutil.disk_usage(self.root).free // (1024**2)
        progress(f"{self.gpu} · {vram} MiB VRAM, {ram} MiB RAM and {disk} MiB disk free")
        if disk < 10240 and not (self.root / "models").exists():
            raise RuntimeError("Free at least 10 GiB of runtime storage")
        executable = _install(self.root, progress)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            host = "127.0.0.1:" + str(sock.getsockname()[1])
        self.origin = "http://" + host
        env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES")
               if k in os.environ}
        env.update(HOME=str(self.root), OLLAMA_HOST=host, OLLAMA_NO_CLOUD="1",
                   OLLAMA_MODELS=str(self.root / "models"), OLLAMA_CONTEXT_LENGTH=str(CONTEXT),
                   OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_LOADED_MODELS="1")
        self.process = subprocess.Popen([str(executable), "serve"], env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                version = self._request("version")
                break
            except requests.ConnectionError:
                time.sleep(.2)
        else:
            raise RuntimeError("Model server startup timed out")
        if version.get("version") != OLLAMA_VERSION:
            raise RuntimeError("Unexpected server version")
        if not any(item.get("name") == MODEL for item in self._request("tags")["models"]):
            progress(f"Downloading {MODEL} to runtime-local storage")
            pull = self._request("pull", {"model": MODEL, "stream": False}, timeout=1800)
            if pull.get("status") != "success":
                raise RuntimeError("Model pull failed")
        progress("Checking the model digest and text and image capabilities")
        self._verify()
        self._request("generate", dict(model=MODEL, prompt="", stream=False, keep_alive="20m",
                                       options={"num_ctx": CONTEXT}), timeout=180)
        resident = next((m for m in self._request("ps")["models"] if m.get("digest") == DIGEST), {})
        gpu_bytes = resident.get("size_vram", 0)
        if not gpu_bytes:
            raise RuntimeError("The pinned model did not load on the GPU")
        progress(f"GPU memory occupied by model: {gpu_bytes // 2**20} MiB of "
                 f"{resident.get('size', 0) // 2**20} MiB · {CONTEXT} token context")
        self.smoke(progress)
        self.ready = True

    def smoke(self, progress):
        for image in (False, True):
            kind = "vision" if image else "text"
            progress(f"Running a synthetic {kind} check")
            prompt = ("Which single colour fills image 1? Reply with a JSON object with the colour "
                      "in lowercase in field answer, and evidence containing image number 1."
                      if image else "Text: The code is PINE. Copy the four-letter code exactly "
                      "into field answer. In evidence, quote only those four letters.")
            prompt += (' Use the JSON format {"answer":"...", "evidence":{"image":1}}.'
                       if image else ' Use the JSON format {"answer":"...", "evidence":{"quote":"..."}}.')
            start = time.monotonic()
            reply = self.generate(dict(model=MODEL, digest=DIGEST, system="Answer in JSON.",
                                       prompt=prompt, images_b64=[_blue_png()] if image else [],
                                       timeout=120))["response"]
            if (reply.get("answer") != ("blue" if image else "PINE")
                    or (image and isinstance(reply.get("evidence"), dict)
                        and type(reply["evidence"].get("image")) is not int)
                    or reply.get("evidence") != ({"image": 1} if image else {"quote": "PINE"})):
                raise ValueError(f"{kind} smoke failed")
            progress(f"{kind.capitalize()} answer and evidence passed in {time.monotonic() - start:.2f} s")

    def health(self):
        if not self.ready or self.process.poll() is not None:
            raise RuntimeError("Model has not passed startup checks")
        return dict(model=MODEL, digest=DIGEST, context=CONTEXT, vision=True, gpu=self.gpu)

    def generate(self, message):
        if message["model"] != MODEL or message["digest"] != DIGEST:
            raise ValueError("Unapproved model")
        images = message["images_b64"]
        prompt = message["system"] + message["prompt"]
        # Conservative UTF-8 upper estimate plus visual tokens and output allowance.
        if len(prompt.encode()) + 1024 * len(images) + 1152 > CONTEXT:
            raise ValueError("Context limit reached")
        self._verify()
        payload = dict(model=MODEL, system=message["system"], prompt=message["prompt"],
                       stream=False, format="json", keep_alive="20m",
                       options={"num_ctx": CONTEXT, "num_predict": 1024, "temperature": 0})
        if images:
            payload["images"] = images
        envelope = self._request("generate", payload, timeout=message["timeout"])
        if (envelope.get("model") != MODEL or envelope.get("done") is not True
                or envelope.get("done_reason") == "length"):
            raise ValueError("Unexpected or unfinished model reply")
        body = json.loads(envelope["response"])
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        timings = {k: envelope[k] for k in ("load_duration", "prompt_eval_count", "prompt_eval_duration",
                                            "eval_count", "eval_duration", "total_duration")
                   if type(envelope.get(k)) is int and envelope[k] >= 0}
        return dict(response=body, model=envelope["model"], digest=DIGEST, timings=timings)

    def close(self):
        self.ready = False
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.http.close()
