"""Memory-only RPC handlers for the GPU runtime and its coordinating router.

The router can provision direct channels but receives no case or task bodies.
The worker accepts one bounded generation at a time, including during cancellation.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from .wire import Channel, connect


_TASK = re.compile(r"[a-f0-9]{32}")
_HASH = re.compile(r"[a-f0-9]{64}")
_LEASE = 120
_CACHE_BYTES = 16 * 1024**2
_IMAGE_BYTES = 4 * 1024**2
_RESULT_BYTES = 64 * 1024
_MAX_WORKERS = 16


def _error(reason):
    return {"ok": False, "error": reason}


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _bounded(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def _health(info):
    # Never relay unknown fields from a worker, such as a transport credential.
    model, gpu = info["model"], info["gpu"]
    if not (isinstance(model, str) and 1 <= len(model) <= 128 and model.isprintable()
            and _matches(_HASH, info["digest"]) and type(info["vision"]) is bool
            and _bounded(info["context"], 512, 2**21)
            and isinstance(gpu, str) and len(gpu) <= 128 and gpu.isprintable()):
        raise ValueError("Invalid worker capabilities")
    return {k: info[k] for k in ("model", "digest", "vision", "context", "gpu")}


@dataclass
class _Attempt:
    fingerprint: bytes
    deadline: float
    state: str = "running"
    result: dict | None = None


class Worker:
    """Single-slot worker. All accepted task outcomes stay on this runtime only."""
    def __init__(self, peer, engine):
        self.peer = peer
        self.engine = engine
        self.info = _health(engine.health())
        # Admission and session handover share this lock. Waiting for a result
        # releases it completely, so cancellation and revocation can still run.
        self._session_guard = self._cv = threading.Condition()
        self._closed = threading.Event()
        self._secret = self._grant = None
        self._generation = 0
        self._expires = 0.0
        self._active = None
        self._tasks = {}
        self._images = {}
        self._cleaner = threading.Thread(target=self._reap, daemon=True)
        self._cleaner.start()

    def _reap(self):
        while not self._closed.wait(2):
            with self._cv:
                self._sweep(time.monotonic())

    def _sweep(self, now):
        if self._grant and now >= self._expires:
            self._grant = None
            self._images.clear()
            active = self._tasks.get(self._active)
            if active and active.state == "running":
                active.state, active.deadline = "cancelled", now + _LEASE
                self._cv.notify_all()
        for key, entry in tuple(self._images.items()):
            if now >= entry[0]:
                del self._images[key]
        for key, task in tuple(self._tasks.items()):
            if now < task.deadline:
                continue
            if task.state == "running":
                task.state = "failed"
                task.deadline = now + _LEASE
                self._cv.notify_all()
            elif key != self._active:
                del self._tasks[key]

    def _invalidate(self):
        self._grant = None
        self.peer._drop_delegate()
        self._images.clear()
        for task in self._tasks.values():
            task.state, task.result = "cancelled", None
        self._tasks.clear()
        # A running generation keeps the slot until the engine actually stops.
        self._cv.notify_all()

    def _reset_session(self):
        with self._cv:
            self._invalidate()
            self._secret = None
            self._generation = 0

    def _authorize(self, msg, now):
        # A separate, router-only random key is bound at first enrollment.
        # The desktop's delegated worker credential cannot extend its grant.
        secret, generation = msg.get("secret"), msg.get("generation", 0)
        if not _matches(_HASH, secret) or not _bounded(generation, 0, 2**53):
            return _error("invalid")
        if self._secret is None:
            self._secret = secret
        elif not secrets.compare_digest(self._secret, secret):
            return _error("expired")
        if generation < self._generation:
            return _error("expired")
        if generation > self._generation or msg["op"] == "revoke":
            self._invalidate()
            self._generation = generation
        if msg["op"] == "revoke":
            # A probe already queued for this desktop cannot reissue a grant.
            self._generation = generation + 1
            return {"ok": True}
        status = self._status()
        if not status["ok"]:
            return status
        if not self._grant:
            self._grant = secrets.token_hex(32)
        self._expires = now + _LEASE
        return dict(status, grant=self._grant, ttl=_LEASE, delegated_key=self.peer._delegate_key())

    def _status(self):
        try:
            if _health(self.engine.health()) != self.info:
                return _error("unavailable")
        except Exception:
            return _error("unavailable")
        return dict(self.info, ok=True, ready=True, id=self.peer.id, name=self.peer.name,
                    busy=self._active is not None)

    def __call__(self, msg):
        if not isinstance(msg, dict):
            return _error("invalid")
        with self._cv:
            if self._closed.is_set():
                return _error("unavailable")
            now = time.monotonic()
            self._sweep(now)
            op = msg.get("op")
            if op == "health":
                return self._status()
            if op in ("grant", "revoke"):
                return self._authorize(msg, now)
            token = msg.get("grant")
            if not self._grant or not _matches(_HASH, token) or not secrets.compare_digest(self._grant, token):
                return _error("expired")
            if op == "clear":
                scope = msg.get("cache_scope")
                if not _matches(_TASK, scope):
                    return _error("invalid")
                for key in tuple(self._images):
                    if key[0] == scope:
                        del self._images[key]
                return {"ok": True, "state": "cleared"}
            key = msg.get("task")
            wait = msg.get("wait_ms", 0)
            if (not _matches(_TASK, key) or not _bounded(wait, 0, 5000)
                    or op not in ("submit", "status", "cancel", "ack")):
                return _error("invalid")
            if op == "submit":
                issue = self._submit(key, msg, now)
                if issue:
                    return _error(issue)
            task = self._tasks.get(key)
            if task is None:
                return {"ok": True, "state": "missing", "task": key}
            if op == "cancel":
                if task.state != "acked":
                    task.state, task.result = "cancelled", None
                    task.deadline = now + _LEASE
                    self._cv.notify_all()
            elif op == "ack":
                if task.state == "running":
                    return _error("busy")
                task.state, task.result = "acked", None
                task.deadline = now + _LEASE
            elif wait and task.state == "running":
                self._cv.wait_for(lambda: task.state != "running", wait / 1000)
                self._sweep(time.monotonic())
                if token != self._grant:
                    # The engine may have already run. Reserve "expired" for
                    # requests rejected before admission, which can be retried.
                    return _error("uncertain")
            return dict(task.result or {}, ok=True, state=task.state, task=key, id=self.peer.id)

    def _submit(self, key, msg, now):
        if set(msg) - {"op", "task", "grant", "model", "digest", "prompt", "system", "timeout",
                       "images_b64", "image_key", "cache_scope", "wait_ms"}:
            return "invalid"
        system, prompt = msg.get("system"), msg.get("prompt")
        timeout = msg.get("timeout")
        if (not isinstance(system, str) or not isinstance(prompt, str) or not prompt
                or not _bounded(timeout, 1, 600) or self.info["model"] != msg.get("model")
                or self.info["digest"] != msg.get("digest")):
            return "invalid"
        try:
            size = len(system.encode()) + len(prompt.encode())
        except UnicodeError:
            return "invalid"
        images = msg.get("images_b64", [])
        if (size > 12000 or not isinstance(images, list) or len(images) > 16
                or any(not isinstance(i, str) or not i or not i.isascii() for i in images)
                or sum(map(len, images)) > _IMAGE_BYTES):
            return "invalid"
        scope, image_key = msg.get("cache_scope"), msg.get("image_key")
        if image_key is not None and (not _matches(_TASK, scope) or not _matches(_HASH, image_key)):
            return "invalid"
        if scope is not None and not _matches(_TASK, scope):
            return "invalid"
        if images:
            digest = hashlib.sha256(":".join(images).encode("ascii")).hexdigest()
            if image_key is not None and image_key != digest:
                return "invalid"
        else:
            digest = image_key
        fingerprint = hashlib.sha256(json.dumps(
            [system, prompt, scope, digest, self.info["digest"]], ensure_ascii=False
        ).encode()).digest()
        if key in self._tasks:
            return None if self._tasks[key].fingerprint == fingerprint else "conflict"
        if self._active or len(self._tasks) >= 4096 or sum(
                item.result is not None for item in self._tasks.values()) >= 32:
            return "busy"
        if not self._status()["ok"]:
            return "unavailable"
        if images:
            try:
                for encoded in images:
                    base64.b64decode(encoded, validate=True)
            except ValueError:
                return "invalid"
        elif image_key:
            entry = self._images.get((scope, image_key))
            if entry is None:
                return "cache_miss"
            images = entry[1]
        if images and not self.info["vision"]:
            return "invalid"
        if image_key:
            self._images.pop((scope, image_key), None)
            self._images[scope, image_key] = (now + _LEASE, images, sum(map(len, images)))
            while len(self._images) > 128 or sum(e[2] for e in self._images.values()) > _CACHE_BYTES:
                del self._images[next(iter(self._images))]
        self._tasks[key] = task = _Attempt(fingerprint, now + timeout)
        self._active = key
        data = dict(system=system, prompt=prompt, model=self.info["model"], digest=self.info["digest"],
                    images_b64=images, timeout=timeout)
        threading.Thread(target=self._execute, args=(task, data), daemon=True).start()
        return None

    def _execute(self, task, data):
        started = time.monotonic()
        try:
            result = self.engine.generate(data)
            if (not isinstance(result.get("response"), dict) or result.get("model") != self.info["model"]
                    or result.get("digest") != self.info["digest"]):
                raise ValueError("Invalid response identity")
            body = {k: result[k] for k in ("response", "model", "digest", "timings") if k in result}
            if len(json.dumps(body, allow_nan=False, ensure_ascii=False).encode()) > _RESULT_BYTES:
                raise ValueError("Reply too large")
            body["elapsed_ms"] = round((time.monotonic() - started) * 1000, 2)
        except Exception:
            body = None
        with self._cv:
            now = time.monotonic()
            self._sweep(now)
            self._active = None
            if task.state == "running" and not self._closed.is_set():
                if body is not None and now < task.deadline:
                    task.state, task.result = "done", body
                else:
                    task.state = "failed"
                task.deadline = now + _LEASE
            self._cv.notify_all()

    def close(self):
        with self._cv:
            self._closed.set()
            self._reset_session()
        self._cleaner.join(timeout=1)


class Router:
    """Organize worker channels and issue temporary single-desktop capacity."""
    def __init__(self, peer, codes, *, timeout=8):
        self.peer, self.timeout = peer, timeout
        self._session_guard = self._lock = threading.RLock()
        self._workers = {}
        self._closed = False
        self._generation = 0
        self._executor = ThreadPoolExecutor(max_workers=_MAX_WORKERS)
        try:
            self.add_codes(codes)
        except Exception:
            self.close()
            raise

    def add_codes(self, codes):
        codes = list(codes)
        if not 1 <= len(codes) <= _MAX_WORKERS or len(set(codes)) != len(codes):
            raise ValueError("Supply unique worker codes")
        with self._lock:
            if self._closed:
                raise ValueError("Router is closed")
        pending = [self._executor.submit(connect, code, "worker", timeout=self.timeout) for code in codes]
        enrolled = []
        for future in as_completed(pending):
            try:
                enrolled.append(future.result())
            except Exception:
                continue
        if not enrolled:
            raise ValueError("No compatible worker paired. Check invitations and tunnels.")
        with self._lock:
            names = {cred["name"] for cred in enrolled}
            if self._closed or len(names) != len(enrolled) or len(set(self._workers) | names) > _MAX_WORKERS:
                raise ValueError("Check worker names and pool capacity")
            kept = [item[0] for name, item in self._workers.items() if name not in names]
            for field in ("id", "url"):
                peers = kept + enrolled
                if len({c[field] for c in peers}) != len(peers):
                    raise ValueError("Workers require distinct identities and endpoints")
            for cred in enrolled:
                name = cred["name"]
                if name in self._workers:
                    self._revoke(self._workers[name])
                    self._workers[name][1].close()
                self._workers[name] = cred, Channel(cred), secrets.token_hex(32)
        return sorted(names)

    def _revoke(self, item):
        _, channel, secret = item
        try:
            channel.call({"op": "revoke", "secret": secret, "generation": self._generation},
                         timeout=min(self.timeout, 2))
        except Exception:
            # Unreachable workers expire their grants. A future contact carries
            # the higher generation, which fences the old desktop first.
            pass

    def _reset_session(self):
        with self._lock:
            if self._generation and self._workers:
                with ThreadPoolExecutor(max_workers=len(self._workers)) as pool:
                    list(pool.map(self._revoke, self._workers.values()))
            self._generation += 1

    def _probe(self, item, generation):
        cred, channel, secret = item
        try:
            query = ({"op": "health"} if generation is None else
                     {"op": "grant", "secret": secret, "generation": generation})
            reply = channel.call(query, timeout=self.timeout)
            if reply.get("ok") is not True or reply.get("id") != cred["id"]:
                raise ValueError("Invalid worker identity")
            row = dict(_health(reply), id=cred["id"], name=cred["name"], ready=True,
                       busy=bool(reply.get("busy")))
            if generation is None:
                return row
            if (not _matches(_HASH, reply["delegated_key"]) or reply["delegated_key"] == cred["key"]
                    or not _matches(_HASH, reply["grant"]) or not _bounded(reply["ttl"], 10, _LEASE)):
                raise ValueError("Invalid lease")
            return dict(row, credential=dict(cred, key=reply["delegated_key"]),
                        grant=reply["grant"], ttl=reply["ttl"])
        except Exception:
            return dict(id=cred["id"], name=cred["name"], ready=False)

    def status(self):
        """Probe capabilities from the notebook without granting desktop access."""
        return self._collect(grant=False)

    def _collect(self, *, grant):
        with self._lock:
            if self._closed:
                return []
            generation = self._generation if grant else None
            futures = [self._executor.submit(self._probe, item, generation)
                       for item in self._workers.values()]
        workers = [f.result() for f in as_completed(futures)]
        return sorted(workers, key=lambda w: w["name"])

    def __call__(self, msg):
        if msg == {"op": "disconnect"}:
            self._reset_session()
            return {"ok": True}
        if msg != {"op": "pool"}:
            return _error("invalid")
        workers = self._collect(grant=True)
        if not workers:
            return _error("unavailable")
        return dict(ok=True, id=self.peer.id, workers=workers)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._reset_session()
            self._executor.shutdown(wait=False, cancel_futures=True)
            for _, channel, _ in self._workers.values():
                channel.close()
            self._workers.clear()
