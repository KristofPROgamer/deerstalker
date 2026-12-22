"""Direct GPU dispatch, with a durable desktop fence for each source/lead/pass."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from agentkit.wire import WireError
from app.agent_pool import _fingerprint
from app.ollama_client import OllamaClient
from app.pipeline.analysis import admission
from app.provider_errors import ProviderOutageError, ProviderUnavailableError
from app.provider_reply import AdapterReply


class _Rejected(Exception):
    """The worker definitively declined a task or reported a failed execution."""


class _Unknown(Exception):
    """Acceptance could not be established. Never blindly repeat this request."""


class AgentCase:
    def __init__(self, pool, slots, job, settings, cancelled):
        self.pool, self.slots, self.job = pool, slots, job
        self.settings, self.cancelled = settings, cancelled
        self.scope = secrets.token_hex(16)
        self.slot_count = len(slots)
        self._acks = ThreadPoolExecutor(max_workers=min(len(slots), 4), thread_name_prefix="agent-receipt")
        self._ack_budget = threading.BoundedSemaphore(2 * len(slots) + 2)
        self._used = set()
        self._pending = {}
        self._digests = {s.info["model"]: s.info["digest"] for s in slots if s.channel}
        self.local = (OllamaClient(settings, hybrid_digests=self._digests)
                      if job.destination_policy["destination"] == "hybrid" else None)

    def _signal(self, slot, op, **args):
        try:
            slot.control.call(dict(op=op, grant=slot.grant, **args), timeout=3)
        except WireError:
            pass  # The worker expires every entry even with a lost final acknowledgement.

    def acknowledge(self, details):
        """Called only once the final result or gap has been durably committed."""
        with self.pool.cv:
            slot = self._pending.pop(details.get("agent_task"), None)
        if slot:
            self._ack_budget.acquire()
            future = self._acks.submit(self._signal, slot, "ack", task=details["agent_task"])
            future.add_done_callback(lambda _: self._ack_budget.release())

    def close(self):
        try:
            for slot in self._used:
                self._acks.submit(self._signal, slot, "clear", cache_scope=self.scope)
            self._acks.shutdown(wait=True)
        finally:
            with self.pool.cv:
                for slot in self.slots:
                    for key in tuple(slot.cached):
                        if key[0] == self.scope:
                            slot.cached.pop(key, None)
                self.pool.active.discard(self.job.id)
                self.pool.cv.notify_all()

    def _loopback(self, system, prompt, model, images):
        with admission(self.settings.ollama_host, self.settings.ollama_max_concurrency,
                       self.settings.ollama_timeout_seconds, self.cancelled):
            try:
                reply = (self.local.generate_vision(system=system, prompt=prompt, model=model, images_b64=images)
                         if images else self.local.generate_text(system=system, prompt=prompt, model=model))
            except ProviderOutageError as exc:
                raise _Unknown("local_reply_lost") from exc
            except ValueError as exc:
                raise _Rejected("local_unavailable") from exc
        if reply.observed_model_digest != self._digests[model]:
            raise _Unknown("local_model_changed")
        return reply

    def _remote(self, slot, details, system, prompt, model, images, cache, deadline):
        task = details["agent_task"]
        request = dict(op="submit", task=task, prompt=prompt, system=system, model=model,
                       digest=slot.info["digest"])
        text_bytes = len((system + prompt).encode())
        img_bytes = sum(len(img) // 4 * 3 - img[-2:].count("=") for img in images)
        if images:
            request.update(cache_scope=self.scope, image_key=cache[1])
            with self.pool.cv:
                self._used.add(slot)
                if cache not in slot.cached:
                    request["images_b64"] = images

        recovered = False
        backoff = .1
        waiting_for_slot = False
        while True:
            remaining = deadline - time.monotonic()
            if self.cancelled.is_set() or remaining <= 0:
                if waiting_for_slot and not self.cancelled.is_set():
                    raise _Rejected("busy")
                self._signal(slot, "cancel", task=task)
                if self.cancelled.is_set():
                    raise InterruptedError()
                raise _Unknown("deadline")
            self.pool.renew_if_due([slot])
            if not slot.ready or time.monotonic() >= slot.expires:
                raise _Unknown("grant_expired")
            if waiting_for_slot:
                if self.cancelled.wait(min(remaining, backoff)):
                    raise InterruptedError()
                backoff = min(backoff * 2, 1)
                try:
                    check = slot.control.call({"op": "health"}, timeout=min(remaining, 3))
                except WireError:
                    raise _Rejected("unavailable") from None
                if check.get("ok") is not True or check.get("id") != slot.id:
                    raise _Rejected("unavailable")
                waiting_for_slot = check.get("busy") is not False
                continue
            request.update(grant=slot.grant, wait_ms=min(int(remaining * 1000), 1200))
            if request["op"] == "submit":
                request["timeout"] = max(1, min(600, int(remaining)))
                size = text_bytes + (img_bytes if request.get("images_b64") else 0)
                with self.pool.cv:
                    slot.bytes += size
                details["upload_bytes"] = details.get("upload_bytes", 0) + size
            try:
                answer = slot.channel.call(request, timeout=min(remaining, 8))
            except WireError:
                if recovered:
                    raise _Unknown("contact_lost") from None
                # A dropped reply is different from a rejected request.
                recovered = True
                details["queried_after_disconnect"] = True
                request = dict(op="status", task=task)
                continue
            if answer.get("ok") is not True:
                reason = answer.get("error")
                if request["op"] == "submit":
                    if reason == "cache_miss" and images and "images_b64" not in request:
                        request["images_b64"] = images
                        continue
                    if reason == "busy" and remaining > backoff:
                        # The previous generation may still be winding down after
                        # cancellation. A busy reply guarantees no acceptance.
                        waiting_for_slot = True
                        continue
                    if reason in ("busy", "unavailable", "invalid", "expired"):
                        raise _Rejected(reason)
                raise _Unknown("worker_rejected_status")
            state = answer.get("state")
            if state == "missing" and recovered:
                raise _Unknown("no_acceptance_record")
            if answer.get("task") != task or answer.get("id") != slot.id:
                raise _Unknown("identity_mismatch")
            if state == "running":
                request = dict(op="status", task=task)
                continue
            if state == "failed":
                self._signal(slot, "ack", task=task)
                raise _Rejected("failed")
            if (state != "done" or answer.get("model") != model or answer.get("digest") != slot.info["digest"]
                    or not isinstance(answer.get("response"), dict)):
                raise _Unknown("invalid_reply")
            with self.pool.cv:
                self._pending[task] = slot
                if images:
                    if len(slot.cached) >= 128:
                        del slot.cached[next(iter(slot.cached))]
                    slot.cached[cache] = True
            reported = answer.get("elapsed_ms")
            if type(reported) in (float, int) and 0 <= reported <= 600000:
                details["worker_elapsed_ms"] = reported
            timings = answer.get("timings")
            if isinstance(timings, dict):
                details["generation"] = {k: v for k, v in timings.items()
                    if k in {"load_duration", "prompt_eval_count", "prompt_eval_duration",
                             "eval_count", "eval_duration", "total_duration"} and type(v) is int and v >= 0}
            return AdapterReply(answer["response"], provider=f"agent:{slot.id}",
                                requested_model=model, reported_model=answer["model"], model=model,
                                observed_model=slot.info["model"], observed_model_digest=answer["digest"],
                                model_digest_source="worker_ollama_tags_preflight",
                                model_identity="worker_reported")

    def dispatch(self, store, record, lead, depth, details, system, prompt, model, images):
        start = time.monotonic()
        deadline = start + min(self.settings.ollama_timeout_seconds, 600)
        digest = hashlib.sha256(":".join(images).encode("ascii")).hexdigest() if images else ""
        cache = (self.scope, digest) if images else None
        fingerprint = _fingerprint([self.job.destination_policy, record.observed_sha256, model,
                                    depth, system, prompt, digest])
        kind = (bool(images), depth)
        excluded = set()
        text_bytes = len((system+prompt).encode())
        size = text_bytes + sum(map(len, images))
        required_context = text_bytes + 1024 * len(images) + 1152
        for attempt in range(2):
            slot = self.pool.acquire(self, model, kind, size, cache, excluded, deadline, required_context)
            try:
                if self.cancelled.is_set():
                    raise InterruptedError()
                task = store.reserve_dispatch(record.id, lead, depth, fingerprint, slot.id,
                                              previous=details.get("agent_task"))
                details.update(agent_task=task, provider_invoked=True, runtime_id=slot.id,
                               agent_name=slot.info["name"], input_fingerprint=fingerprint)
                details.setdefault("dispatches", []).append({"runtime":slot.id, "task":task})
                issued = time.monotonic()
                details["queue_ms"] = round((issued - start) * 1000, 2)
                if slot.channel is None:
                    result = self._loopback(system, prompt, model, images)
                else:
                    result = self._remote(slot, details, system, prompt, model, images, cache, deadline)
                if self.cancelled.is_set():
                    raise InterruptedError()
                duration = time.monotonic()-issued
                details["service_ms"] = round(duration*1000, 2)
                with self.pool.cv:
                    slot.completed += 1
                    slot.failures = 0
                    service = details.get("worker_elapsed_ms", duration * 1000) / 1000
                    slot.elapsed[kind] = .75 * slot.elapsed.get(kind, service) + .25 * service
                    transfer = duration - service - slot.rtt
                    upload = details.get("upload_bytes", 0)
                    if upload > 32768 and transfer > 0.001:
                        self.pool.uplink = .75*self.pool.uplink + .25*min(1e9, upload/transfer)
                return result
            except (_Rejected, _Unknown) as exc:
                details["dispatches"][-1]["error"] = str(exc)
                excluded.add(slot.id)
                with self.pool.cv:
                    slot.errors += 1
                    if str(exc) == "failed":
                        slot.failures += 1
                    if str(exc) in ("busy", "invalid", "failed") and slot.failures < 2:
                        slot.cooldown = time.monotonic() + .25
                    else:
                        slot.ready = False
                    if not any(s.ready for s in self.slots):
                        raise ProviderOutageError("No healthy agent remains") from None
                    if isinstance(exc, _Unknown) or attempt or len(self.slots) == 1:
                        raise ProviderUnavailableError("Agent could not complete the task") from None
                    self.pool.retries += 1
            finally:
                with self.pool.cv:
                    slot.busy = False
                    self.pool.cv.notify_all()
