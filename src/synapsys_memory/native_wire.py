"""Local IPC shared by the standalone panel and its stdio connector."""
import hmac
import json
from pathlib import Path
import re
import secrets
import time

from PySide6.QtNetwork import QLocalSocket

from .secureio import read_private, strict_json_loads

LIMIT = 128 * 1024
REPLY = 2 * 1024 * 1024
HEX = re.compile(r"[a-f0-9]{64}")


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def sign(key, label, data):
    return hmac.digest(key, label + data, "sha256").hex().encode()


def checked_hex(value):
    if not HEX.fullmatch(value):
        raise ValueError
    return value


def endpoint(value, platform):
    pattern = r"symem-[a-f0-9]{32}" if platform == "win32" else r"/(?:private/)?tmp/symem-[a-z0-9_]{6,24}/s"
    if not re.fullmatch(pattern, value):
        raise ValueError
    return value


def exchange(path, request):
    """Authenticate the panel before sending data. Never reconnect under a new grant."""
    import sys
    path = Path(path)
    if not path.is_absolute() or path.suffix != ".grant":
        raise ValueError
    identity = checked_hex(path.stem).encode()
    grant = strict_json_loads(read_private(path, limit=1024, root_allowed=False))
    key = bytes.fromhex(checked_hex(grant["key"]))
    address = read_private(path.parent / "active", limit=128, root_allowed=False).decode("ascii")
    peer = QLocalSocket()
    peer.setReadBufferSize(REPLY + 1)
    deadline = time.monotonic() + 8

    def line(cap):
        while not peer.canReadLine():
            ms = int((deadline - time.monotonic()) * 1000)
            if ms < 1 or peer.bytesAvailable() > cap or not peer.waitForReadyRead(ms):
                raise ConnectionError
        data = bytes(peer.readLine())
        if len(data) > cap:
            raise ValueError
        return data[:-1]

    try:
        peer.connectToServer(endpoint(address, sys.platform))
        if not peer.waitForConnected(1500):
            raise ConnectionError
        nonce = secrets.token_hex(32).encode()
        peer.write(identity + nonce + b"\n")
        peer.flush()
        hello = line(129)
        challenge = hello[:64]
        if len(hello) != 128 or not hmac.compare_digest(hello[64:], sign(key, b"S", nonce + challenge)):
            raise PermissionError
        payload = encode(request)
        if len(payload) > LIMIT:
            raise ValueError
        peer.write(sign(key, b"C", challenge + payload) + payload + b"\n")
        peer.flush()
        reply = line(REPLY)
        if not hmac.compare_digest(reply[:64], sign(key, b"R", nonce + reply[64:])):
            raise PermissionError
        return strict_json_loads(reply[64:])
    finally:
        peer.abort()
