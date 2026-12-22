"""Synthetic exercise of real router and worker channels on numeric loopback."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import threading
import time
import unittest
from unittest.mock import patch

from agentkit import services, wire


class Engine:
    def __init__(self):
        self.calls = []
        self.ready = True
        self.entered, self.release = threading.Event(), threading.Event()
        self.release.set()
        self.metadata = dict(model="fixture:1", digest="a"*64, gpu="Synthetic", vision=True, context=16384)
        self.reply = {"response": {"summary": "fixture"}, "model": "fixture:1", "digest": "a"*64}

    def health(self):
        if not self.ready:
            raise RuntimeError("PRIVATE")
        return dict(self.metadata, credential="PRIVATE")

    def generate(self, message):
        self.calls.append(message)
        self.entered.set()
        if not self.release.wait(3):
            raise TimeoutError("PRIVATE")
        return self.reply


def work(task="1"*32, **kwargs):
    return dict(dict(op="submit", task=task, prompt="sample", system="classify", images_b64=[],
                     timeout=5, model="fixture:1", digest="a"*64, wait_ms=1000), **kwargs)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.worker = services.Worker(wire.Peer("worker", "synthetic"), self.engine)
        self.addCleanup(self.worker.close)
        self.addCleanup(self.engine.release.set)
        self.token = self.worker({"op": "grant", "secret": "b"*64})["grant"]

    def invoke(self, msg):
        return self.worker(dict(msg, grant=self.token))

    def test_deadline_late_engine_reply_and_parallel_cancellation(self):
        self.engine.release.clear()
        request = work(wait_ms=0)
        self.assertEqual(self.invoke(request)["state"], "running")
        self.assertTrue(self.engine.entered.wait(1))
        self.assertEqual(self.invoke(request)["state"], "running")
        self.assertEqual(self.invoke(work("2"*32))["error"], "busy")
        self.assertEqual(self.invoke(work(prompt="changed"))["error"], "conflict")
        self.assertEqual(len(self.engine.calls), 1)
        self.assertEqual(self.invoke(dict(op="cancel", task=request["task"]))["state"], "cancelled")
        self.assertEqual(self.invoke(work("2"*32))["error"], "busy")
        self.engine.release.set()
        with self.worker._cv:
            self.assertTrue(self.worker._cv.wait_for(lambda: self.worker._active is None, 2))
        cancelled = self.invoke(dict(op="status", task=request["task"]))
        self.assertNotIn("response", cancelled)
        self.assertEqual(cancelled["state"], "cancelled")
        self.engine.release.clear()
        self.assertEqual(self.invoke(work("2"*32, wait_ms=0))["state"], "running")
        with self.worker._cv:
            self.worker._sweep(time.monotonic()+10)
        self.engine.release.set()
        with self.worker._cv:
            self.assertTrue(self.worker._cv.wait_for(lambda: self.worker._active is None, 2))
        failed = self.invoke(dict(op="status", task="2"*32))
        self.assertEqual(failed["state"], "failed")
        self.assertNotIn("response", failed)

    def test_repeat_and_ack_do_not_generate_again(self):
        result = self.invoke(work())
        self.assertEqual(result["response"], self.engine.reply["response"])
        self.assertEqual(self.invoke(work()), result)
        self.assertEqual(self.invoke(dict(op="status", task="1"*32)), result)
        self.assertEqual(self.invoke(dict(op="ack", task="1"*32))["state"], "acked")
        self.assertEqual(self.invoke(work())["state"], "acked")
        self.assertNotIn("response", self.invoke(work()))
        self.assertEqual(len(self.engine.calls), 1)

    def test_image_cache_scope_hash_eviction_and_clear(self):
        image = base64.b64encode(b"fixture bytes").decode()
        scope, other = "4"*32, "5"*32
        digest = hashlib.sha256(image.encode()).hexdigest()
        req = work(images_b64=[image], image_key=digest, cache_scope=scope)
        self.assertEqual(self.invoke(dict(req, image_key="f"*64))["error"], "invalid")
        self.assertEqual(self.invoke(req)["state"], "done")
        follow = work("2"*32, image_key=digest, cache_scope=scope)
        self.assertEqual(self.invoke(dict(follow, cache_scope=other))["error"], "cache_miss")
        self.assertEqual(self.invoke(follow)["state"], "done")
        self.assertEqual(self.engine.calls[-1]["images_b64"], [image])
        self.assertEqual(self.invoke(dict(op="clear", cache_scope=scope))["state"], "cleared")
        self.assertEqual(self.invoke(dict(follow, task="3"*32))["error"], "cache_miss")
        with patch.object(services, "_CACHE_BYTES", 1):
            self.assertEqual(self.invoke(dict(req, task="6"*32))["state"], "done")
            self.assertFalse(self.worker._images)
            self.assertEqual(self.invoke(dict(follow, task="7"*32))["error"], "cache_miss")

    def test_dead_or_changed_engine_and_invalid_work(self):
        self.assertNotIn("credential", self.worker({"op": "health"}))
        for bad in [work(prompt="é"*6001), work(timeout=True), work(model="other"),
                    work(digest="0"*64), work(task="arg"), work(wait_ms=5001),
                    work(images_b64=["*"]), work(images_b64=["eA=="]*17), work(images_b64=[""*0]),
                    work(path="PRIVATE"), work(prompt="\udfff")]:
            self.assertEqual(self.invoke(bad)["error"], "invalid")
        self.assertFalse(self.engine.calls)
        self.assertEqual(self.worker(dict(work(), grant="1"*64))["error"], "expired")
        self.assertEqual(self.worker(dict(op="grant", secret="a"*64))["error"], "expired")
        self.engine.ready = False
        self.assertEqual(self.worker({"op": "health"}), {"ok": False, "error": "unavailable"})
        self.assertEqual(self.invoke(work()), {"ok": False, "error": "unavailable"})
        self.engine.ready = True
        self.engine.metadata.update(digest="0"*64)
        self.assertEqual(self.worker(dict(op="grant", secret="b"*64))["error"], "unavailable")
        self.assertEqual(self.invoke(work()), {"ok": False, "error": "unavailable"})
        self.assertFalse(self.engine.calls)

    def test_expiry_during_accepted_submit_is_not_a_rejection(self):
        self.engine.release.clear()
        with ThreadPoolExecutor(1) as threads:
            pending = threads.submit(self.invoke, work(wait_ms=2000))
            try:
                self.assertTrue(self.engine.entered.wait(1))
                with self.worker._cv:
                    self.worker._expires = time.monotonic() - 1
                    self.worker._sweep(time.monotonic())
            finally:
                self.engine.release.set()
            self.assertEqual(pending.result(timeout=3), {"ok": False, "error": "uncertain"})
        self.token = self.worker(dict(op="grant", secret="b"*64))["grant"]
        self.assertEqual(self.invoke(work())["state"], "cancelled")
        self.assertEqual(len(self.engine.calls), 1)

    def test_revoke_fences_pending_grant_in_same_generation(self):
        grant = dict(op="grant", secret="b"*64, generation=4)
        self.assertTrue(self.worker(grant)["ok"])
        self.assertTrue(self.worker(dict(grant, op="revoke"))["ok"])
        self.assertEqual(self.worker(grant)["error"], "expired")
        self.assertIsNone(self.worker._grant)
        self.assertTrue(self.worker(dict(grant, generation=5))["ok"])

    def test_invalid_engine_results_are_not_assessments(self):
        baseline = self.engine.reply
        for index, bad in enumerate([{"digest": "e"*64}, {"response": []}, {"response": {"v": float("nan")}},
                                     {"model": "wrong"}, {"response": {"field": "a"*(64*1024)}},
                                     {"response": {"field": "\udfff"}}]):
            self.engine.reply = dict(baseline, **bad)
            result = self.invoke(work(str(index)*32))
            self.assertEqual(result["state"], "failed")
            self.assertNotIn("response", result)

    def test_expired_grant_and_cleanup(self):
        self.assertEqual(self.invoke(work())["state"], "done")
        with self.worker._cv:
            self.worker._sweep(time.monotonic()+2*services._LEASE)
        self.assertEqual(self.invoke(work())["error"], "expired")
        self.assertFalse(self.worker._tasks)
        self.worker.close()
        self.assertFalse(self.worker._cleaner.is_alive())
        self.assertEqual(self.worker(dict(op="health"))["error"], "unavailable")


class RouterTests(unittest.TestCase):
    def service(self, role, name, engine_or_codes):
        peer = wire.Peer(role, name)
        service = (services.Worker(peer, engine_or_codes) if role == "worker"
                   else services.Router(peer, engine_or_codes, timeout=1.5))
        listener = wire.serve(peer, service)
        self.addCleanup(listener.close)
        self.addCleanup(service.close)
        if role == "worker":
            self.addCleanup(engine_or_codes.release.set)
        return service, lambda: peer.invite(f"http://127.0.0.1:{listener.port}")

    def channel(self, credential):
        channel = wire.Channel(credential)
        self.addCleanup(channel.close)
        return channel

    def desktop(self, invite):
        return self.channel(wire.connect(invite(), "router"))

    def test_notebook_health_does_not_issue_grants_or_renew_after_disconnect(self):
        worker, invite = self.service("worker", "A", Engine())
        router, pair = self.service("router", "router", [invite()])
        [row] = router.status()
        self.assertTrue(row["ready"])
        self.assertFalse({"grant", "credential", "delegated_key", "secret"} & set(row))
        self.assertIsNone(worker._grant)
        desktop = self.desktop(pair)
        self.assertTrue(desktop.call({"op": "pool"})["workers"][0]["ready"])
        self.assertIsNotNone(worker._grant)
        self.assertEqual(router.status(), [row])
        self.assertTrue(desktop.call({"op": "disconnect"})["ok"])
        self.assertEqual(router.status(), [row])
        self.assertIsNone(worker._grant)

    def test_disconnect_fences_running_task_and_wakes_waiter(self):
        engine = Engine()
        worker, invite = self.service("worker", "A", engine)
        _, pair = self.service("router", "router", [invite()])
        desktop = self.desktop(pair)
        row = desktop.call({"op": "pool"})["workers"][0]
        agent = self.channel(row["credential"])
        engine.release.clear()
        with ThreadPoolExecutor(1) as threads:
            future = threads.submit(agent.call, work(grant=row["grant"], wait_ms=2500))
            try:
                self.assertTrue(engine.entered.wait(1))
                self.assertTrue(desktop.call({"op": "disconnect"})["ok"])
                with self.assertRaises(wire.WireError):
                    future.result(timeout=1)
                self.assertFalse(worker._tasks)
                self.assertIsNone(worker._grant)
            finally:
                engine.release.set()
        with worker._cv:
            self.assertTrue(worker._cv.wait_for(lambda: worker._active is None, 2))
        self.assertFalse(worker._tasks)

    def test_delayed_old_router_cannot_bind_secret_after_handover(self):
        worker, invite = self.service("worker", "A", Engine())
        old = self.channel(wire.connect(invite(), "worker"))
        entered, release = threading.Event(), threading.Event()
        original = services.Worker.__call__

        def delayed(service, msg):
            if msg.get("secret") == "a"*64:
                # The outer channel has authenticated but the service hasn't
                # accepted the old router's first grant yet.
                entered.set()
                release.wait(2)
            return original(service, msg)

        with patch.object(services.Worker, "__call__", delayed), ThreadPoolExecutor(2) as threads:
            pending = threads.submit(old.call, dict(op="grant", secret="a"*64))
            self.assertTrue(entered.wait(1))
            next_router = threads.submit(wire.connect, invite(), "worker")
            try:
                next_router.result(timeout=.2)
            except TimeoutError:
                pass  # The handover waits for the admitted operation.
            finally:
                release.set()
            fresh = self.channel(next_router.result(timeout=3))
            try:
                pending.result(timeout=3)
            except wire.WireError:
                pass  # The response may already have been fenced.
        self.assertTrue(fresh.call(dict(op="grant", secret="b"*64))["ok"])
        self.assertEqual(worker._secret, "b"*64)

    def test_renewal_and_new_desktop_fence_old_grants(self):
        engine = Engine()
        worker, invite = self.service("worker", "A", engine)
        router, pair = self.service("router", "router", [invite()])
        desktop = self.desktop(pair)
        pool = {"op": "pool"}
        original = desktop.call(pool)["workers"][0]
        self.assertEqual(original, desktop.call(pool)["workers"][0])
        self.assertNotEqual(original["credential"]["key"], router._workers["A"][0]["key"])
        agent = self.channel(original["credential"])
        self.assertFalse(agent.call({"op": "grant", "secret": "b"*64})["ok"])
        self.assertEqual(agent.call(work(grant=original["grant"]))["state"], "done")
        replacement = self.desktop(pair)
        fresh = replacement.call(pool)["workers"][0]
        self.assertNotEqual(fresh["grant"], original["grant"])
        self.assertNotEqual(fresh["credential"]["key"], original["credential"]["key"])
        for channel in [desktop, agent, self.channel(original["credential"])]:
            with self.assertRaises(wire.WireError):
                channel.call({"op": "health"})
        fresh_agent = self.channel(fresh["credential"])
        self.assertEqual(fresh_agent.call(work(grant=original["grant"]))["error"], "expired")
        self.assertEqual(fresh_agent.call(dict(op="status", grant=fresh["grant"], task="1"*32))["state"], "missing")
        self.assertTrue(replacement.call({"op": "disconnect"})["ok"])
        self.assertIsNone(worker._grant)
        for channel in [replacement, fresh_agent]:
            with self.assertRaises(wire.WireError):
                channel.call({"op": "health"})

    def test_repair_running_worker_to_new_router(self):
        engine = Engine()
        worker, invite = self.service("worker", "A", engine)
        old, pair = self.service("router", "old", [invite()])
        desktop = self.desktop(pair)
        row = desktop.call({"op": "pool"})["workers"][0]
        first = self.channel(row["credential"])
        engine.release.clear()
        self.assertEqual(first.call(work(grant=row["grant"], wait_ms=0))["state"], "running")
        new, pair2 = self.service("router", "new", [invite()])
        other = self.desktop(pair2)
        fresh = other.call({"op": "pool"})["workers"][0]
        self.assertTrue(fresh["busy"])
        self.assertFalse(desktop.call({"op": "pool"})["workers"][0]["ready"])
        with self.assertRaises(wire.WireError):
            first.call(dict(op="status", task="1"*32, grant=row["grant"]))
        engine.release.set()
        with worker._cv:
            self.assertTrue(worker._cv.wait_for(lambda: worker._active is None, 2))
        second = self.channel(fresh["credential"])
        self.assertEqual(second.call(dict(op="status", task="1"*32, grant=fresh["grant"]))["state"], "missing")
        self.assertEqual(second.call(work("2"*32, grant=fresh["grant"]))["state"], "done")

    def test_hot_replacement_and_partial_outage_keep_healthy_grants(self):
        a, b = Engine(), Engine()
        first, invite = self.service("worker", "A", a)
        _, invite_b = self.service("worker", "B", b)
        router, pair = self.service("router", "router", [invite(), invite_b()])
        desktop = self.desktop(pair)
        before = desktop.call({"op": "pool"})["workers"]
        a.ready = False
        rows = desktop.call({"op": "pool"})["workers"]
        self.assertFalse(rows[0]["ready"])
        self.assertNotIn("credential", rows[0])
        self.assertEqual(before[1], rows[1])
        _, new_code = self.service("worker", "A", Engine())
        router.add_codes([new_code()])
        after = desktop.call({"op": "pool"})["workers"]
        self.assertNotEqual(before[0]["id"], after[0]["id"])
        self.assertEqual(before[1], after[1])
        self.assertIsNone(first._grant)
        self.assertEqual(desktop.call({"op": "submit"})["error"], "invalid")

    def test_lost_submit_response_recovers_original_result(self):
        engine = Engine()
        engine.release.clear()
        _, invite = self.service("worker", "A", engine)
        _, pair = self.service("router", "router", [invite()])
        row = self.desktop(pair).call({"op": "pool"})["workers"][0]
        channel = self.channel(row["credential"])
        with ThreadPoolExecutor(1) as threads:
            pending = threads.submit(channel.call, work(grant=row["grant"], wait_ms=2000), .25)
            try:
                self.assertTrue(engine.entered.wait(1))
                with self.assertRaises(wire.WireError):
                    pending.result(timeout=3)
            finally:
                engine.release.set()
        result = channel.call(dict(op="status", grant=row["grant"], task="1"*32, wait_ms=1000))
        self.assertEqual(result["state"], "done")
        self.assertEqual(len(engine.calls), 1)


if __name__ == "__main__":
    unittest.main()
