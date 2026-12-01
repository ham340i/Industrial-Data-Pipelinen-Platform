# AI contribution: 50% or more AI-generated
"""Synthetic PostgreSQL protocol peers for real-libpq boundary tests (#135).

No database emulation or customer data: only startup, SCRAM authentication,
intentional authentication refusal/FATAL errors and silent-session behavior.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import socket
import struct
from threading import Event, Thread
from types import TracebackType
from typing import Literal

from tests.test_postgres_connections import SYNTHETIC_SECRET

Mode = Literal["silent", "cleartext", "md5", "trust", "fatal"]


def _read_exact(peer: socket.socket, count: int) -> bytes:
    result = bytearray()
    while len(result) < count:
        chunk = peer.recv(count - len(result))
        if not chunk:
            raise EOFError
        result.extend(chunk)
    return bytes(result)


def _packet(peer: socket.socket) -> tuple[bytes, bytes]:
    kind = _read_exact(peer, 1)
    length = struct.unpack("!I", _read_exact(peer, 4))[0]
    if not 4 <= length <= 65536:
        raise ValueError("Invalid synthetic protocol frame length")
    return kind, _read_exact(peer, length - 4)


def _send(peer: socket.socket, kind: bytes, body: bytes) -> None:
    peer.sendall(kind + struct.pack("!I", len(body) + 4) + body)


def _auth(peer: socket.socket, code: int, body: bytes = b"") -> None:
    _send(peer, b"R", struct.pack("!I", code) + body)


def _fatal(peer: socket.socket, state: str, message: str) -> None:
    body = b"SFATAL\0VFATAL\0C" + state.encode() + b"\0M" + message.encode() + b"\0\0"
    _send(peer, b"E", body)


def _scram(peer: socket.socket, received: list[tuple[bytes, bytes]]) -> None:
    _auth(peer, 10, b"SCRAM-SHA-256\0\0")
    first = _packet(peer)
    received.append(first)
    mechanism, initial = first[1].split(b"\0", 1)
    if first[0] != b"p" or mechanism != b"SCRAM-SHA-256":
        raise ValueError("Expected SCRAM initial response")
    client_first = initial[4:]
    client_bare = client_first.split(b",", 2)[2]
    nonce = next(item[2:] for item in client_bare.split(b",") if item.startswith(b"r="))
    salt = b"synthetic-135-salt"
    server_first = b"r=" + nonce + b"SERVER135,s=" + base64.b64encode(salt) + b",i=4096"
    _auth(peer, 11, server_first)
    final = _packet(peer)
    received.append(final)
    client_final, proof = final[1].rsplit(b",p=", 1)
    auth_message = b",".join((client_bare, server_first, client_final))
    salted = hashlib.pbkdf2_hmac("sha256", SYNTHETIC_SECRET.encode(), salt, 4096)
    key = hmac.digest(salted, b"Client Key", "sha256")
    signature = hmac.digest(hashlib.sha256(key).digest(), auth_message, "sha256")
    expected = bytes(a ^ b for a, b in zip(key, signature, strict=True))
    if final[0] != b"p" or not hmac.compare_digest(base64.b64decode(proof), expected):
        raise ValueError("Synthetic SCRAM proof did not verify")
    server_key = hmac.digest(salted, b"Server Key", "sha256")
    server_proof = hmac.digest(server_key, auth_message, "sha256")
    _auth(peer, 12, b"v=" + base64.b64encode(server_proof))
    _auth(peer, 0)


class WireServer:
    def __init__(
        self,
        mode: Mode,
        *,
        state: str = "28000",
        message: str = "Authentication failed",
    ) -> None:
        self.mode, self.state, self.message = mode, state, message
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.listener.listen()
        self.listener.settimeout(0.1)
        self.connection: socket.socket | None = None
        self.stopping = Event()
        self.authenticated = Event()
        self.query_received = Event()
        self.disconnected = Event()
        self.received: list[tuple[bytes, bytes]] = []
        self.failures: list[Exception] = []
        self.thread = Thread(target=self._serve, daemon=True)

    def __enter__(self) -> WireServer:
        self.thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.stopping.set()
        self.listener.close()
        if self.connection is not None:
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # The tested driver may already have closed its session.
            self.connection.close()
        self.thread.join(timeout=3)
        assert not self.thread.is_alive(), "Synthetic PostgreSQL peer leaked a worker"
        if exc_type is None:
            assert not self.failures, "Synthetic PostgreSQL peer failed"

    def _serve(self) -> None:
        try:
            while not self.stopping.is_set():
                try:
                    peer, _ = self.listener.accept()
                except TimeoutError:
                    continue
                self.connection = peer
                peer.settimeout(5)
                self._session(peer)
                return
        except (EOFError, ConnectionError):
            self.disconnected.set()
        except OSError as exc:
            if not self.stopping.is_set():
                self.failures.append(exc)
        except Exception as exc:
            self.failures.append(exc)

    def _session(self, peer: socket.socket) -> None:
        length = struct.unpack("!I", _read_exact(peer, 4))[0]
        if not 8 <= length <= 65536:
            raise ValueError("Invalid synthetic startup frame")
        _read_exact(peer, length - 4)
        if self.mode == "fatal":
            _fatal(peer, self.state, self.message)
            return
        if self.mode in {"cleartext", "md5"}:
            _auth(
                peer,
                3 if self.mode == "cleartext" else 5,
                b"salt" if self.mode == "md5" else b"",
            )
            self.received.append(_packet(peer))
            _fatal(peer, "28P01", "password authentication failed")
            return
        if self.mode == "trust":
            _auth(peer, 0)
        else:
            _scram(peer, self.received)
        _send(peer, b"S", b"server_version\0" + b"17.0\0")
        _send(peer, b"S", b"client_encoding\0UTF8\0")
        _send(peer, b"S", b"standard_conforming_strings\0on\0")
        _send(peer, b"K", struct.pack("!II", 135, 135))
        _send(peer, b"Z", b"I")
        self.authenticated.set()
        while not self.stopping.is_set():
            self.received.append(_packet(peer))
            self.query_received.set()
