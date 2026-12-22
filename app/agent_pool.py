"""Session-only pairing and shared capacity for explicitly approved GPU cases."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from app.destinations import case_policy, model_name
from app.provider_errors import AgentInputTooLarge, ProviderOutageError, ProviderUnavailableError

try:
    from agentkit import wire
except ImportError:  # Existing installations must still support local-only cases.
    wire = None


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Slot:
    def __init__(self, info, credential=None):
        self.info = info
        self.id = info["id"]
        self.channel = wire.Channel(credential) if credential else None
        self.control = wire.Channel(credential) if credential else None
        self.identity = _fingerprint([info, credential])
        self.grant = ""
        self.expires = self.cooldown = 0.0
        self.ready = True
        self.busy = False
        self.elapsed = {}
        self.completed = self.errors = self.bytes = self.failures = 0
        self.cached = {}
        self.rtt = 0.0

    def snapshot(self):
        return dict(self.info, ready=self.ready, busy=self.busy,
                    completed=self.completed, errors=self.errors, bytes_sent=self.bytes,
                    elapsed_ms=round(sum(self.elapsed.values()) * 1000 / max(len(self.elapsed), 1)))

    def score(self, kind, nbytes, cache, uplink):
        transfer = 0 if self.channel is None or cache in self.cached else nbytes / uplink
        return self.elapsed.get(kind, 1.0) + self.rtt + transfer

    def close(self):
        if self.channel:
            self.channel.close()
            self.control.close()
        self.cached.clear()
        self.grant = ""


class AgentPool:
    """Hold only public identities in case policy. Keys and grants die with the desktop."""
    def __init__(self):
        self.cv = threading.Condition()
        self._changes = threading.Lock()
        self.router = None
        self.name = self.router_id = self.id = ""
        self.slots = {}
        self.local = {}
        self.active = set()
        self.waiting = []
        self.retries = 0
        self.uplink = 2_500_000.0
        self._refresh_at = 0.0
        self._renewing = False
        self._roster = ()
        self._retired = []
        self._offline = []
        self._prepared = 0

    def status(self, case=None):
        with self.cv:
            slots = case.slots if case else self._roster
            workers = [s.snapshot() for s in slots]
            if not case:
                workers += self._offline
            return dict(available=wire is not None, connected=self.router is not None,
                        reason="" if wire else "Install the paired GPU dependencies in the private runtime.",
                        id=self.id, name=self.name, workers=workers, retries=self.retries,
                        bytes_sent=sum(s.bytes for s in slots), active_cases=len(self.active),
                        queued=len(self.waiting))

    def connect(self, code):
        if not wire:
            raise ValueError("Install the paired GPU dependencies in the private runtime.")
        with self._changes:
            with self.cv:
                if self.active:
                    raise ValueError("Finish the active GPU investigations first.")
            channel = None
            try:
                cred = wire.connect(code.strip(), "router")
                channel = wire.Channel(cred)
                peers = self._fetch(channel, cred["id"])
            except Exception:
                if channel:
                    channel.close()
                raise ValueError("Could not verify the router. Check its tunnel and get a fresh router code.") from None
            self._reset()
            with self.cv:
                self.router, self.router_id, self.name = channel, cred["id"], cred["name"]
                self._apply(*peers)
            return self.status()

    def _reset(self):
        with self.cv:
            if self.active:
                raise ValueError("Finish the active GPU investigations first.")
            closing = [self.router, *self.slots.values(), *self._retired]
            self.slots.clear()
            self.local.clear()
            self._retired = []
            self._offline = []
            self._roster = ()
            self.router = None
            self.name = self.id = self.router_id = ""
            self.retries = 0
        for item in closing:
            if item:
                if item is closing[0]:
                    try:
                        item.call({"op": "disconnect"}, timeout=4)
                    except wire.WireError:
                        pass
                item.close()

    def disconnect(self):
        with self._changes:
            self._reset()
        return self.status()

    @staticmethod
    def _probe(row, issued):
        cred = row["credential"]
        if (cred["role"] != "worker" or cred["id"] != row["id"] or cred["name"] != row["name"]
                or not re.fullmatch("[0-9a-f]{64}", row["grant"])
                or type(row["ttl"]) is not int or not 10 <= row["ttl"] <= 120):
            raise ValueError("Invalid worker grant")
        info = {k: row[k] for k in ("id", "name", "model", "digest", "gpu", "context", "vision")}
        if (not re.fullmatch("[a-f0-9]{64}", info["digest"]) or type(info["vision"]) is not bool
                or type(info["context"]) is not int or not 512 <= info["context"] <= 2**21
                or not isinstance(info["gpu"], str) or len(info["gpu"]) > 128):
            raise ValueError("Invalid worker capabilities")
        model_name(info["model"], local=True)
        slot = Slot(info, cred)
        try:
            start = time.monotonic()
            reply = slot.channel.call({"op": "health"}, timeout=6)
            if reply.get("ok") is not True or any(reply.get(k) != v for k, v in info.items()):
                raise ValueError("Direct worker identity mismatch")
            slot.rtt = min(0.5, (time.monotonic()-start)/2)
            slot.grant = row["grant"]
            # A different agent's slow probe may already have consumed part of the grant.
            slot.expires = issued + row["ttl"] - 5
            if slot.expires <= time.monotonic():
                raise ValueError("Worker grant expired during pairing")
            return slot
        except Exception:
            slot.close()
            return None

    def _fetch(self, channel, router_id):
        issued = time.monotonic()
        response = channel.call({"op": "pool"}, timeout=14)
        rows = response.get("workers")
        if (response.get("ok") is not True or response.get("id") != router_id
                or not isinstance(rows, list) or not 1 <= len(rows) <= 16):
            raise ValueError("Invalid pool")
        for field in ("id", "name"):
            if len({r[field] for r in rows}) != len(rows):
                raise ValueError("Duplicate worker")
        ready = [r for r in rows if r.get("ready") is True]
        if len({r["credential"]["url"] for r in ready}) != len(ready):
            raise ValueError("Duplicate endpoint")
        with ThreadPoolExecutor(max_workers=8) as probes:
            slots = [slot for slot in probes.map(lambda row: self._probe(row, issued), ready) if slot]
        ids = {s.id for s in slots}
        offline = [dict(id=str(r["id"])[:32], name=str(r["name"])[:64], ready=False, busy=False,
                        vision=False, gpu="", model="", digest="", context=0, completed=0,
                        errors=0, elapsed_ms=0, bytes_sent=0) for r in rows if r["id"] not in ids]
        return slots, offline

    def _apply(self, slots, offline):
        self._offline = offline
        current = {}
        for incoming in slots:
            existing = self.slots.get(incoming.id)
            if existing and existing.identity == incoming.identity:
                if existing.grant != incoming.grant:
                    existing.cached.clear()
                existing.grant, existing.expires = incoming.grant, incoming.expires
                existing.ready = True
                existing.failures = 0
                self._retired.append(incoming)
                incoming = existing
            current[incoming.id] = incoming
        for old in self.slots.values():
            if current.get(old.id) is not old:
                old.ready = False
                self._retired.append(old)
        self.slots = current
        self._roster = tuple(sorted(current.values(), key=lambda s: s.id))
        self.id = _fingerprint([self.router_id, [s.identity for s in self._roster]])
        self._refresh_at = min((s.expires - 30 for s in self._roster), default=time.monotonic()+10)
        self.cv.notify_all()

    def _cleanup(self):
        with self.cv:
            old, self._retired = self._retired, []
        for slot in old:
            if slot.busy:
                with self.cv:
                    self._retired.append(slot)
            else:
                slot.close()

    def refresh(self, *, automatic=False):
        with self._changes:
            if not self.router:
                if automatic:
                    return
                raise ValueError("Pair a router first.")
            if automatic and time.monotonic() < self._refresh_at:
                return
            try:
                peers = self._fetch(self.router, self.router_id)
            except Exception:
                self._refresh_at = time.monotonic() + 10
                if automatic:
                    return  # Existing grants remain usable until actual expiry.
                raise ValueError("Router refresh failed. Check the router and agent tunnels.") from None
            with self.cv:
                self._apply(*peers)
            self._cleanup()
        return self.status()

    def _renew(self):
        try:
            self.refresh(automatic=True)
        finally:
            with self.cv:
                self._renewing = False
                self.cv.notify_all()

    def renew_if_due(self, slots):
        """Overlap roster probes with inference while existing grants are valid."""
        with self.cv:
            now = time.monotonic()
            if now < self._refresh_at:
                return
            if all(s.expires > now + 8 for s in slots if s.channel and s.ready):
                if not self._renewing:
                    self._renewing = True
                    threading.Thread(target=self._renew, name="agent-refresh", daemon=True).start()
                return
        self.refresh(automatic=True)

    def policy(self, settings, destination, pool_id):
        with self.cv:
            if not self._roster or not pool_id or pool_id != self.id or not any(s.ready for s in self._roster):
                raise ValueError("Review and select the current pool of GPU agents before starting.")
            local = case_policy(settings)
            models = {s.info["model"] for s in self._roster}
            fast, detailed = local.fast_model, local.detailed_model
            if len(models) == 1 and destination == "agents":
                fast = detailed = next(iter(models))
            if models != {fast, detailed}:
                raise ValueError("The paired models must match the selected pass models.")
            for tag in models:
                if len({s.info["digest"] for s in self._roster if s.info["model"] == tag}) != 1:
                    raise ValueError("Workers disagree on the model digest.")
            return dict(destination=destination, recipient="router:" + self.router_id,
                        fast_model=fast, detailed_model=detailed, pool_id=self.id,
                        agents=json.dumps([s.info for s in self._roster], sort_keys=True),
                        local_origin=local.recipient if destination == "hybrid" else "")

    def bind(self, job, settings, cancelled):
        from app.agent_client import AgentCase
        with self._changes, self.cv:
            policy = job.destination_policy
            if policy != self.policy(settings, policy["destination"], policy["pool_id"]):
                raise ValueError("GPU pool changed. Review the current recipients.")
            slots = list(self._roster)
            if policy["destination"] == "hybrid":
                for i in range(min(settings.ollama_max_concurrency, 8)):
                    key = (settings.ollama_host, i)
                    if key not in self.local:
                        info = dict(id=f"local-{i}", name=f"This computer {i+1}", gpu="Local Ollama",
                                    vision=True, model=policy["fast_model"], digest="", context=0)
                        self.local[key] = Slot(info)
                    if not self.active:
                        self.local[key].ready = True
                    slots.append(self.local[key])
            client = AgentCase(self, slots, job, settings, cancelled)
            self.active.add(job.id)
            return client

    @contextmanager
    def prepared(self, size, cancelled):
        """One process-wide budget for sampled data waiting on a slot."""
        with self.cv:
            while self._prepared + size > 32*1024**2 and not cancelled.is_set():
                self.cv.wait(.1)
            if cancelled.is_set():
                raise InterruptedError()
            self._prepared += size
        try:
            yield
        finally:
            with self.cv:
                self._prepared -= size
                self.cv.notify_all()

    def acquire(self, client, model, kind, nbytes, cache, excluded, deadline, required_context):
        self.renew_if_due(client.slots)
        ticket = object()
        with self.cv:
            self.waiting.append(ticket)
            try:
                while True:
                    now = time.monotonic()
                    if client.cancelled.is_set():
                        raise InterruptedError()
                    if now >= deadline:
                        raise TimeoutError("Agent queue deadline")
                    healthy = [s for s in client.slots if s.ready and (not s.channel or s.expires > now)]
                    if not healthy:
                        raise ProviderOutageError("Approved worker pool unavailable")
                    compatible = [s for s in healthy if s.id not in excluded
                                  and (not s.channel or s.info["model"] == model)
                                  and (not kind[0] or s.info["vision"])]
                    eligible = [s for s in compatible if not s.channel or s.info["context"] >= required_context]
                    if compatible and not eligible:
                        raise AgentInputTooLarge()
                    if not eligible:
                        raise ProviderUnavailableError("No compatible worker available")
                    idle = [s for s in eligible if not s.busy and s.cooldown <= now]
                    if idle and self.waiting[0] is ticket:
                        slot = min(idle, key=lambda s: s.score(kind, nbytes, cache, self.uplink))
                        slot.busy = True
                        return slot
                    if not idle and self.waiting[0] is ticket and len(self.waiting)>1:
                        self.waiting.append(self.waiting.pop(0))
                    self.cv.wait(.05)
            finally:
                self.waiting.remove(ticket)
                self.cv.notify_all()
