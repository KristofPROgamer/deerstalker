"""Loopback-only tests of the exact paired WebSocket and inner TLS transport."""
import base64
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import logging
import socket
import ssl
import threading
import time
import unittest
from unittest.mock import patch

from websockets.exceptions import ConnectionClosed

from agentkit import wire


def changed(code, **fields):
    body = json.loads(base64.urlsafe_b64decode(code[4:]))
    body.update(fields)
    return "DS1." + base64.urlsafe_b64encode(json.dumps(body).encode()).decode()


class WireTests(unittest.TestCase):
    def test_https_endpoint_uses_verified_outer_tls_and_pinned_inner_session(self):
        # Stand in for a tunnel's outer TLS terminator on a loopback-only port.
        # Trust this fixture certificate exclusively within this test.
        server, cert = wire._certificate("agent.example")
        outer = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        outer.load_verify_locations(cadata=base64.b64decode(cert))
        peer = wire.Peer("worker", "Synthetic")
        with patch.object(wire, "_serve", partial(wire._serve, ssl=server)):
            listener = wire.serve(peer, lambda msg: {"size": len(msg["images_b64"][0])})
        self.addCleanup(listener.close)
        address = socket.getaddrinfo("127.0.0.1", listener.port, type=socket.SOCK_STREAM)
        with (patch.object(wire, "_addresses", return_value=address),
              patch.object(wire, "ipaddress") as ips,
              patch.object(wire, "_dial", partial(wire._dial, ssl=outer))):
            ips.ip_address.return_value.is_global = True
            ips.ip_address.return_value.is_multicast = False
            with self.assertRaises(wire.WireError):
                wire.connect(peer.invite("https://wrong.example"), "worker")
            code = peer.invite("https://agent.example")
            client = self.channel(wire.connect(code, "worker"))
            data = base64.b64encode(b"synthetic" * 10000).decode()
            self.assertEqual(client.call({"images_b64": [data]}), {"size": len(data)})

    def listener(self, handler, role="worker", name="Synthetic"):
        peer = wire.Peer(role, name)
        listener = wire.serve(peer, handler)
        self.addCleanup(listener.close)
        return peer, f"http://127.0.0.1:{listener.port}"

    def channel(self, credential):
        channel = wire.Channel(credential)
        self.addCleanup(channel.close)
        return channel

    def test_pending_expired_superseded_tampered_and_single_use_invitations(self):
        peer, origin = self.listener(lambda x: x)
        with patch.object(wire, "_INVITE_SECONDS", -1):
            expired = peer.invite(origin)
        with self.assertRaises(wire.WireError):
            wire.connect(expired, "worker")
        older = peer.invite(origin)
        code = peer.invite(origin)
        for invalid, role in [(older, "worker"), (code, "router"),
                              (changed(code, name="Different"), "worker"),
                              (changed(code, key="a"*64), "worker"),
                              (changed(code, role="router"), "router"),
                              (changed(code, v=True), "worker"), (code + "x"*4096, "worker")]:
            with self.assertRaises(wire.WireError):
                wire.connect(invalid, role)
        cred = wire.connect(code, "worker")
        self.assertNotEqual(cred["key"], json.loads(base64.urlsafe_b64decode(code[4:]))["key"])
        with self.assertRaises(wire.WireError):
            wire.connect(code, "worker")
        self.assertEqual(self.channel(cred).call({"n": 123}), {"n": 123})

    def test_racing_enrollments_have_one_winner_and_revoke_revokes_open_streams(self):
        peer, origin = self.listener(lambda x: x)
        code = peer.invite(origin)

        def redeem(_):
            try:
                return wire.connect(code, "worker")
            except wire.WireError:
                return None

        with ThreadPoolExecutor(4) as threads:
            results = list(threads.map(redeem, range(4)))
        [credential] = [cred for cred in results if cred]
        channel = self.channel(credential)
        channel.call({"first": True})
        peer.revoke()
        with self.assertRaises(wire.WireError):
            channel.call({"again": True})
        with self.assertRaises(wire.WireError):
            self.channel(credential).call({"op": "health"})

    def test_wrong_runtime_and_credential_are_rejected_before_application_call(self):
        received = []
        peer, origin = self.listener(received.append)
        _, other = self.listener(received.append)
        credential = wire.connect(peer.invite(origin), "worker")
        for replacement in [dict(url=other), dict(key="b"*64), dict(id="c"*32)]:
            channel = self.channel(dict(credential, **replacement))
            with self.assertRaises(wire.WireError):
                channel.call({"sensitive": "never sent"})
        self.assertEqual(received, [])

    def test_listener_shutdown_closes_idle_connections(self):
        peer = wire.Peer("worker", "Synthetic")
        listener = wire.serve(peer, lambda msg: msg)
        try:
            cred = wire.connect(peer.invite(f"http://127.0.0.1:{listener.port}"), "worker")
            client = self.channel(cred)
            client.call({"op": "health"})
        finally:
            listener.close()
        with self.assertRaises(ConnectionClosed):
            client._stream.ws.recv(timeout=1)

    def test_idle_socket_closure_reauthenticates_before_first_new_send(self):
        requests = []

        def handle(message):
            requests.append(message["op"])
            return {"ok": True}

        peer, origin = self.listener(handle)
        client = self.channel(wire.connect(peer.invite(origin), "worker"))
        client.call({"op": "health"})
        # Retain the cached stream just as a remote idle close does.
        old = client._stream
        old.ws.close()
        self.assertTrue(client.call({"op": "submit"})["ok"])
        self.assertIsNot(client._stream, old)
        client._stream.ws.close()
        peer.revoke()
        with self.assertRaises(wire.WireError):
            client.call({"op": "submit"})
        self.assertEqual(requests, ["health", "submit"])

    def test_binary_transfer_preserves_bytes_and_reuses_authenticated_stream(self):
        peer, origin = self.listener(lambda x: x)
        credential = wire.connect(peer.invite(origin), "worker")
        channel = self.channel(credential)
        image = bytes(range(256)) * (3 * 4096)
        payload = {"prompt": "Az ősz", "images_b64": [base64.b64encode(image).decode()]}
        self.assertLess(len(wire._pack(payload)), len(image) + 128)
        self.assertEqual(channel.call(payload), payload)
        self.assertEqual(base64.b64decode(payload["images_b64"][0]), image)
        first = channel._stream
        with ThreadPoolExecutor(4) as threads:
            tasks = [{"n": i} for i in range(12)]
            self.assertEqual(list(threads.map(channel.call, tasks)), tasks)
        self.assertIs(first, channel._stream)
        channel.close()
        self.assertEqual(channel.call({"op": "status"}), {"op": "status"})
        self.assertIsNot(first, channel._stream)

    def test_incomplete_response_does_not_replay_and_redacts_errors(self):
        history = []
        secret = "PRIVATE-CONTENT-MARKER"

        def handle(message):
            history.append(message["op"])
            if message["op"] == "submit":
                raise ValueError(secret)
            return {"state": "done"}

        peer, origin = self.listener(handle)
        credential = wire.connect(peer.invite(origin), "worker")
        channel = self.channel(credential)
        with self.assertNoLogs(wire._LOGGER, level=logging.WARNING):
            with self.assertRaises(wire.WireError) as error:
                channel.call({"op": "submit", "prompt": secret})
        self.assertNotIn(secret, str(error.exception))
        self.assertNotIn(credential["key"], str(error.exception))
        self.assertEqual(channel.call({"op": "status"}), {"state": "done"})
        self.assertEqual(history, ["submit", "status"])

    def test_rpc_deadline_and_revocation_during_work(self):
        entered, release = threading.Event(), threading.Event()

        def handle(message):
            entered.set()
            release.wait(2)
            return {"late": True}

        peer, origin = self.listener(handle)
        credential = wire.connect(peer.invite(origin), "worker")
        channel = self.channel(credential)
        with ThreadPoolExecutor(1) as threads:
            pending = threads.submit(channel.call, {"op": "submit"}, 2)
            try:
                self.assertTrue(entered.wait(1))
                with self.assertRaises(wire.WireError):
                    channel.call({"op": "status"}, timeout=.01)
                peer.revoke()
            finally:
                release.set()
            with self.assertRaises(wire.WireError):
                pending.result(timeout=3)
        release.clear()
        channel = self.channel(wire.connect(peer.invite(origin), "worker"))
        start = time.monotonic()
        try:
            with self.assertRaises(wire.WireError):
                channel.call({"op": "status"}, timeout=.1)
            self.assertLess(time.monotonic()-start, 1.5)
        finally:
            release.set()

    def test_only_checked_origins_and_valid_bounded_payloads(self):
        for url in ["http://localhost:5000", "http://example.org", "https://peer.example/path",
                    "https://user:token@peer.example", "wss://peer.example:8080", "https://peer.example?x=1",
                    "https://peer.example#client", "https://host", "http://0.0.0.0:1234"]:
            with self.assertRaises(wire.WireError):
                wire._origin(url)
        self.assertEqual(wire._origin("wss://PEER.example:443/"), "https://peer.example")
        with patch.object(wire, "_addresses", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 443)),
        ]), patch.object(wire, "_dial") as dial:
            with self.assertRaises(wire.WireError):
                wire._open("https://peer.example", time.monotonic()+1)
            dial.assert_not_called()
        for raw in [b'{"op":"a","op":"b"}', b'{"value":NaN}', b'{"value":1e9999}', b'[]']:
            with self.assertRaises(wire.WireError):
                wire._json(raw)
        for too_large in [{"x": "a"*wire._JSON_BYTES}, {"images_b64": ["a" * (4*1024**2 + 1)]}]:
            with self.assertRaises(wire.WireError):
                wire._pack(too_large)
        for raw in [b'{"images_b64":[true]}', b'{"images_b64":[-1]}', b'{"images_b64":[3]}', b'{}']:
            with self.assertRaises(wire.WireError):
                wire._unpack(wire._U32.pack(len(raw))+raw+b"x")


if __name__ == "__main__":
    unittest.main()
