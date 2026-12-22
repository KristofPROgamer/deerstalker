"""Single-use pairing and persistent, sequential RPC over an untrusted HTTPS tunnel.

The outer WebSocket ends at the tunnel provider. A second TLS 1.3 connection
between Python peers authenticates the certificate in the private pairing
code and encrypts all application messages. Never log codes or credentials.
"""
from __future__ import annotations

import base64
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import struct
import tempfile
import threading
import time
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from websockets.protocol import State
from websockets.sync.client import connect as _dial
from websockets.sync.server import serve as _serve

_PATH = "/deerstalker/v1"
_INVITE_SECONDS = 600
_JSON_BYTES = 256 * 1024
_IMAGE_BYTES = 3 * 1024**2
_PAYLOAD = _JSON_BYTES + _IMAGE_BYTES + 4
_U32 = struct.Struct("!I")
_LOCAL = set()
_LOCK = threading.Lock()
_RESOLVERS = threading.BoundedSemaphore(16)
_LOGGER = logging.Logger("agentkit.wire")
_LOGGER.addHandler(logging.NullHandler())
_WS = dict(compression=None, close_timeout=0.5, max_size=4 * 1024**2,
           max_queue=1, logger=_LOGGER)


class WireError(RuntimeError):
    """Redacted error. A failed RPC may have been accepted by its peer."""


def _check(condition):
    if not condition:
        raise WireError("Invalid agent connection or message")


def _left(end):
    remaining = end - time.monotonic()
    if not 0 < remaining < 86400:
        raise WireError("Agent deadline expired")
    return remaining


def _object(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs))
    return obj


def _float(value):
    number = float(value)
    _check(math.isfinite(number))
    return number


def _json(raw):
    _check(0 < len(raw) <= _JSON_BYTES)
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                     parse_float=_float, parse_constant=_float)
    _check(isinstance(obj, dict))
    return obj


def _pack(message):
    """Length-prefixed JSON followed by raw image bytes. Never mutate the caller."""
    _check(isinstance(message, dict))
    images = []
    if "images_b64" in message:
        values = message["images_b64"]
        _check(isinstance(values, list) and len(values) <= 64)
        _check(all(isinstance(x, str) for x in values) and sum(map(len, values)) <= 4 * 1024**2)
        images = [base64.b64decode(x, validate=True) for x in values]
        message = dict(message, images_b64=list(map(len, images)))
    raw = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    _check(len(raw) <= _JSON_BYTES)
    return b"".join([_U32.pack(len(raw)), raw, *images])


def _unpack(data):
    start = _U32.unpack_from(data)[0] + 4
    _check(start <= len(data) <= start + _IMAGE_BYTES)
    obj = _json(data[4:start])
    if "images_b64" in obj:
        sizes = obj["images_b64"]
        _check(isinstance(sizes, list) and len(sizes) <= 64)
        images = []
        for size in sizes:
            _check(type(size) is int and 0 <= size <= len(data) - start)
            images.append(base64.b64encode(data[start:start + size]).decode("ascii"))
            start += size
        _check(sum(map(len, images)) <= 4 * 1024**2)
        obj["images_b64"] = images
    _check(start == len(data))
    return obj


def _origin(url):
    _check(isinstance(url, str) and len(url) <= 300 and url.isascii())
    _check(re.fullmatch(r"(?:https?|wss?)://[\w.\[\]:-]+/?", url))
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise WireError("Invalid agent endpoint") from None
    if parts.scheme in {"http", "ws"}:
        _check(host in {"127.0.0.1", "::1"} and port)
        return f"http://{'[::1]' if host == '::1' else host}:{port}"
    _check(host and port in (None, 443) and "." in host and
           all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
               for part in host.split(".")))
    return "https://" + host


def _addresses(parts, end):
    """Keep normal resolver delays within the pairing deadline."""
    host, port = parts.hostname, parts.port or 443
    if parts.scheme == "http":
        return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_NUMERICHOST)
    _check(_RESOLVERS.acquire(timeout=_left(end)))
    ready = threading.Event()
    result = []

    def resolve():
        try:
            result.extend(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except OSError:
            pass
        finally:
            _RESOLVERS.release()
            ready.set()
    threading.Thread(target=resolve, daemon=True).start()
    _check(ready.wait(_left(end)))
    return result


def _open(url, end):
    parts = urlsplit(_origin(url))
    local = parts.scheme == "http"
    if local:
        with _LOCK:
            _check(url in _LOCAL or os.getenv("DEERSTALKER_TEST_LOOPBACK") == "1")
    # Resolve once and connect the checked address. Passing an existing socket
    # also prevents websockets from following redirects to a different host.
    for family, kind, proto, _, addr in _addresses(parts, end):
        ip = ipaddress.ip_address(addr[0])
        if not local and (not ip.is_global or ip.is_multicast):
            continue
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(_left(end))
            sock.connect(addr)
            sock.settimeout(None)
        except OSError:
            sock.close()
            continue
        except BaseException:
            sock.close()
            raise
        try:
            return _dial(("ws://" if local else "wss://") + parts.netloc + _PATH,
                         sock=sock, proxy=None, open_timeout=_left(end), legacy=True, **_WS)
        except BaseException:
            sock.close()
            raise
    raise WireError("Agent endpoint unavailable")


def _certificate(hostname):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=10)).not_valid_after(now + timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.num_tickets = 0
    # SSLContext requires filenames. Load once and unlink before serving.
    with tempfile.TemporaryDirectory(prefix="deerstalker-tls-") as folder:
        path = Path(folder) / "runtime.pem"
        path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM))
        ctx.load_cert_chain(path)
    return ctx, base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()


class _Stream:
    """Length-delimited messages inside a standard TLS stream over binary WS."""

    def __init__(self, ws, ctx, end, hostname=None):
        self.ws = ws
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = ctx.wrap_bio(self.incoming, self.outgoing, server_side=hostname is None,
                                server_hostname=hostname)
        self._read_tls(self.tls.do_handshake, end)

    def _flush(self):
        if self.outgoing.pending:
            self.ws.send(self.outgoing.read())

    def _read_tls(self, operation, end):
        while True:
            try:
                result = operation()
            except ssl.SSLWantReadError:
                self._flush()
                frame = self.ws.recv(timeout=_left(end))
                _check(isinstance(frame, bytes) and frame)
                self.incoming.write(frame)
            else:
                self._flush()
                return result

    def _read_exact(self, size, end):
        data = bytearray()
        while len(data) < size:
            part = self._read_tls(lambda: self.tls.read(min(16384, size - len(data))), end)
            _check(part)
            data.extend(part)
        return data

    def receive(self, end, maximum=_PAYLOAD):
        size = _U32.unpack(self._read_exact(4, end))[0]
        _check(4 <= size <= maximum)
        return _unpack(self._read_exact(size, end))

    def send(self, message, end=None):
        body = _pack(message)
        _check(self.tls.write(_U32.pack(len(body)) + body) == len(body) + 4)
        # A WebSocket read timeout cannot interrupt a blocked sendall. Shut
        # down that socket rather than changing the timeout of its reader.
        sock = self.ws.socket

        def interrupt():
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

        guard = threading.Timer(_left(end) if end is not None else 10, interrupt)
        guard.daemon = True
        guard.start()
        try:
            self._flush()
        finally:
            guard.cancel()


def _proof(key, challenge, peer, enrolling):
    binding = [peer[k] for k in ("v", "url", "role", "id", "name", "cert")]
    data = json.dumps([challenge, enrolling, binding], separators=(",", ":")).encode()
    return hmac.new(bytes.fromhex(key), data, hashlib.sha256).hexdigest()


def _identity(role, name):
    _check(role in ("router", "worker"))
    _check(isinstance(name, str) and name.isprintable() and 0 < len(name.strip()) <= len(name) <= 64)


class Peer:
    """A fresh runtime identity with one pending invitation and revocable sessions."""

    def __init__(self, role, name):
        _identity(role, name)
        self.role, self.name, self.id = role, name, secrets.token_hex(16)
        self._ctx, self._cert = _certificate(f"{role}.{self.id}.invalid")
        self._lock = threading.Lock()
        self._invite = None
        self._sessions = {}
        self._delegate = None

    def _binding(self, url):
        return dict(v=1, id=self.id, role=self.role, name=self.name, cert=self._cert, url=url)

    def invite(self, url):
        url = _origin(url)
        key = secrets.token_hex(32)
        with self._lock:
            self._invite = (key, time.monotonic() + _INVITE_SECONDS, url)
        data = json.dumps(dict(self._binding(url), key=key), separators=(",", ":")).encode()
        return "DS1." + base64.urlsafe_b64encode(data).decode()

    def revoke(self):
        with self._lock:
            self._invite = None
            self._sessions.clear()
            self._delegate = None

    def _delegate_key(self):
        """One renewable desktop session, separate from the router key."""
        with self._lock:
            if not self._sessions:
                return None
            if self._delegate is None:
                self._delegate = secrets.token_hex(32)
                self._sessions[self._delegate] = next(iter(self._sessions.values()))
            return self._delegate

    def _drop_delegate(self):
        with self._lock:
            self._sessions.pop(self._delegate, None)
            self._delegate = None

    def _authenticate(self, challenge, auth):
        enroll, proof = auth.get("enroll"), auth.get("proof")
        _check(type(enroll) is bool and isinstance(proof, str) and len(proof) == 64)
        with self._lock:
            now = time.monotonic()
            if enroll:
                _check(self._invite)
                token, expiry, url = self._invite
                _check(now < expiry and hmac.compare_digest(
                    proof, _proof(token, challenge, self._binding(url), True)))
                self._invite = None
                key = secrets.token_hex(32)
                # Redeeming a fresh invitation is an explicit handover.
                self._sessions.clear()
                self._delegate = None
                self._sessions[key] = (now + 86400, url)
                return key, {"key": key}
            for key, (expiry, url) in self._sessions.items():
                if now < expiry and hmac.compare_digest(proof, _proof(key, challenge, self._binding(url), False)):
                    return key, {"ready": True}
        raise WireError("Agent authentication failed")

    def _current(self, key, *, disconnect=False):
        with self._lock:
            _check(self._sessions.get(key, (0,))[0] > time.monotonic())
            if disconnect:
                del self._sessions[key]
            return key == self._delegate


def _validate(credential):
    _check(isinstance(credential, dict) and set(credential) == {"v", "id", "role", "name", "cert", "url", "key"})
    _identity(credential["role"], credential["name"])
    _check(type(credential["v"]) is int and credential["v"] == 1)
    _check(all(isinstance(credential[k], str) for k in ("id", "key", "cert")))
    _check(re.fullmatch("[0-9a-f]{32}", credential["id"]) and re.fullmatch("[0-9a-f]{64}", credential["key"]))
    _check(len(credential["cert"]) <= 2048 and _origin(credential["url"]) == credential["url"])


def _login(credential, end, enrolling):
    _validate(credential)
    hostname = f"{credential['role']}.{credential['id']}.invalid"
    raw = base64.b64decode(credential["cert"], validate=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cadata=raw)
    ws = _open(credential["url"], end)
    try:
        stream = _Stream(ws, ctx, end, hostname)
        _check(hmac.compare_digest(raw, stream.tls.getpeercert(binary_form=True)))
        challenge = stream.receive(end, 1024)["challenge"]
        _check(isinstance(challenge, str) and re.fullmatch("[0-9a-f]{64}", challenge))
        stream.send(dict(enroll=enrolling, proof=_proof(credential["key"], challenge, credential, enrolling)), end)
        return stream, stream.receive(end, 1024)
    except BaseException:
        ws.close()
        raise


def connect(code, expected_role, *, timeout=10):
    """Redeem the invitation once. Only exchange the returned secret over paired channels."""
    try:
        _check(isinstance(code, str) and len(code) <= 4096 and code.startswith("DS1."))
        raw = base64.b64decode(code[4:], altchars=b"-_", validate=True)
        credential = _json(raw)
        _check(credential["role"] == expected_role)
        stream, reply = _login(credential, time.monotonic() + timeout, True)
        stream.ws.close()
        credential["key"] = reply["key"]
        _validate(credential)
        return credential
    except Exception:
        raise WireError("Could not pair. Check the role, endpoint and fresh setup code.") from None


class Channel:
    """One outstanding call at a time. Never replay a request after a disconnect."""

    def __init__(self, credential):
        _validate(credential)
        self._credential = dict(credential)
        self._lock = threading.Lock()
        self._stream = None

    def call(self, message, timeout=10):
        end = time.monotonic() + timeout
        if not self._lock.acquire(timeout=_left(end)):
            raise WireError("Agent channel busy")
        try:
            # The tunnel or the listener may have closed an idle connection.
            # Reconnect only before attempting to send this request.
            current = self._stream
            if current is not None and current.ws.state is not State.OPEN:
                self.close()
            if self._stream is None:
                self._stream, reply = _login(self._credential, end, False)
                _check(reply.get("ready") is True)
            stream = self._stream
            stream.send(message, end)
            return stream.receive(end)
        except Exception:
            self.close()
            raise WireError("Agent request failed or timed out. Check task status before retrying.") from None
        finally:
            self._lock.release()

    def close(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            with contextlib.suppress(Exception):
                stream.ws.close()


def serve(peer, handler, host="127.0.0.1", port=0):
    """Serve the encrypted agent protocol on a private loopback endpoint."""
    _check(host in {"127.0.0.1", "::1"})
    capacity = threading.BoundedSemaphore(32)
    # Validate session membership inside the same critical section used by
    # the service for admission. A stale router must never bind its secret
    # after a worker has already handed over to the next router.
    guard = getattr(handler, "_session_guard", contextlib.nullcontext())

    def session(ws):
        if ws.request.path != _PATH or not capacity.acquire(blocking=False):
            return
        try:
            end = time.monotonic() + 10
            stream = _Stream(ws, peer._ctx, end)
            challenge = secrets.token_hex(32)
            stream.send({"challenge": challenge}, end)
            auth = stream.receive(end, 1024)
            with guard:
                key, reply = peer._authenticate(challenge, auth)
                if auth["enroll"]:
                    reset = getattr(handler, "_reset_session", None)
                    if reset is not None:
                        reset()
            stream.send(reply, end)
            if auth["enroll"]:
                return
            while True:
                message = stream.receive(time.monotonic() + 900)
                with guard:
                    delegated = peer._current(key)
                    if delegated and message.get("op") in ("grant", "revoke"):
                        result = {"ok": False, "error": "expired"}
                    else:
                        result = handler(message)
                    disconnect = (peer.role == "router" and message == {"op": "disconnect"}
                                  and result.get("ok") is True)
                    peer._current(key, disconnect=disconnect)
                stream.send(result)
                if disconnect:
                    return
        except Exception:
            # Never include a handler exception, request or credential in a close frame.
            return
        finally:
            capacity.release()

    server = _serve(session, host=host, port=port, origins=[None], server_header=None,
                    open_timeout=5, **_WS)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    bound = server.socket.getsockname()[1]
    origin = f"http://{'[::1]' if host == '::1' else host}:{bound}"
    with _LOCK:
        _LOCAL.add(origin)

    class Listener:
        port = bound

        def close(self):
            with _LOCK:
                _LOCAL.discard(origin)
            peer.revoke()
            server.shutdown()
            thread.join(timeout=2)

    return Listener()
