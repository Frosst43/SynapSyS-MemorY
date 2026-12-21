"""Single local owner. Only this process opens the standalone notebook."""
import asyncio
import hmac
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

from PySide6.QtCore import QObject, QLockFile, QTimer, Slot
from PySide6.QtNetwork import QLocalServer

from .client_layout import LAYOUTS
from .native_wire import LIMIT, REPLY, checked_hex, encode, endpoint, sign
from .secureio import canonical_path, _sqlite_directory, read_private, reserve_private, strict_json_loads
from .store import MemoryStore
from .tool_contract import call, catalog


def data_root(platform, home, env):
    if platform == "win32":
        base = Path(env["LOCALAPPDATA"])
    elif platform == "darwin":
        base = home / "Library" / "Application Support"
    elif platform.startswith("linux"):
        base = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share")
    else:
        raise ValueError
    if not base.is_absolute():
        raise ValueError
    return base / "SynapSyS-MemorY-Native"


def private_write(path, data):
    reserve_private(path, exclusive=True)
    try:
        path.write_bytes(data)
        if read_private(path, limit=1024, root_allowed=False) != data:
            raise PermissionError
    except Exception:
        path.unlink(missing_ok=True)
        raise


class Notebook:
    def __init__(self, path, client, write):
        self.path, self.client, self.write = path, client, write
        self.tools = catalog({"project-context"}, general=True)
        if not write:
            for name in ("memory_remember", "memory_handoff"):
                self.tools.pop(name)

    def _op(self, action, **args):
        with MemoryStore(self.path, space="memory-general", project="general", actor=self.client) as store:
            if action == "get":
                return store.get(args["id"])
            if action == "context":
                return store.project_context()
            if action == "recent":
                return store.list_recent(**args)
            if action == "recall":
                return store.recall(**args)
            if action == "remember" and self.write:
                return store.remember(source=self.client, **args)
            raise PermissionError

    def run(self, request):
        if request["method"] == "tools/list":
            return {"tools": list(self.tools.values())}
        if request["method"] != "tools/call":
            raise ValueError
        data = asyncio.run(call(self, self.tools, request["params"]))
        return {"content": [{"type": "text", "text": encode(data).decode()}]}


class Owner(QObject):
    def __init__(self, root=None):
        super().__init__()
        self.root = canonical_path(root or data_root(sys.platform, Path.home(), os.environ))
        _sqlite_directory(self.root, create=True)
        if os.name != "nt" and self.root.stat().st_mode & 0o077:
            raise PermissionError
        self.lock = QLockFile(str(self.root / "panel.lock"))
        self.lock.setStaleLockTime(0)
        if not self.lock.tryLock(0):
            raise BlockingIOError
        self.db = self.root / "notebook.sqlite3"
        self.active = self.root / "active"
        self.published = False
        self.grants = {}
        self.peers = {}
        self.expiry = QTimer(self)
        self.expiry.timeout.connect(self.expire)
        self.expiry.start(500)
        self.server = QLocalServer()
        self.directory = None
        try:
            if self.active.exists():
                read_private(self.active, limit=128, root_allowed=False)
                self.active.unlink()
            with MemoryStore(self.db, space="memory-general", project="general"):
                pass
            for path in self.root.glob("*.grant"):
                grant = strict_json_loads(read_private(path, limit=1024, root_allowed=False))
                checked_hex(path.stem)
                checked_hex(grant["key"])
                if (grant["client"] not in LAYOUTS or type(grant["write"]) is not bool
                        or self.link(grant["client"])):
                    raise ValueError
                self.grants[path.stem] = grant
            if os.name == "nt":
                name = "symem-" + secrets.token_hex(16)
            else:
                self.directory = tempfile.TemporaryDirectory(prefix="symem-", dir=Path("/tmp").resolve())
                name = str(Path(self.directory.name) / "s")
            self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
            self.server.newConnection.connect(self.accept)
            if not self.server.listen(endpoint(name, sys.platform)):
                raise ConnectionError
            private_write(self.active, name.encode())
            self.published = True
        except Exception:
            self.close()
            raise

    def link(self, client):
        for uid, grant in self.grants.items():
            if grant["client"] == client:
                return self.root / (uid + ".grant")

    def allow(self, client, write=False):
        if client not in LAYOUTS or type(write) is not bool or self.link(client) or not self.lock.isLocked():
            raise ValueError
        uid = secrets.token_hex(32)
        grant = dict(client=client, write=write, key=secrets.token_hex(32))
        path = self.root / (uid + ".grant")
        private_write(path, encode(grant))
        self.grants[uid] = grant
        return path

    def revoke(self, client):
        path = self.link(client)
        if path is None or not self.lock.isLocked():
            raise ValueError
        path.unlink(missing_ok=True)
        del self.grants[path.stem]

    def accept(self):
        while self.server.hasPendingConnections():
            peer = self.server.nextPendingConnection()
            if len(self.peers) >= 16:
                peer.abort()
                peer.deleteLater()
                continue
            # Keep all Python state on the owner. Never capture the socket in
            # closures held by its own signals or by a child timer.
            self.peers[peer] = (time.monotonic() + 8, None)
            peer.setReadBufferSize(LIMIT + 66)
            peer.disconnected.connect(self.drop)
            peer.readyRead.connect(self.on_ready)
            self.receive(peer)

    @Slot()
    def expire(self):
        for peer, (deadline, _) in list(self.peers.items()):
            if time.monotonic() >= deadline:
                peer.abort()

    @Slot()
    def drop(self):
        peer = self.sender()
        if peer in self.peers:
            self.peers.pop(peer)
            peer.deleteLater()

    @Slot()
    def on_ready(self):
        self.receive(self.sender())

    def receive(self, peer):
        if peer not in self.peers:
            return
        try:
            if peer.bytesAvailable() > LIMIT + 65:
                raise ValueError
            if not peer.canReadLine():
                return
            data = bytes(peer.readLine())[:-1]
            if peer.bytesAvailable():
                raise ValueError
            deadline, session = self.peers[peer]
            if session is None:
                if len(data) != 128:
                    raise ValueError
                uid = checked_hex(data[:64].decode())
                nonce = data[64:]
                key = bytes.fromhex(self.grants[uid]["key"])
                challenge = secrets.token_hex(32).encode()
                self.peers[peer] = deadline, (uid, nonce, challenge)
                peer.write(challenge + sign(key, b"S", nonce + challenge) + b"\n")
                return
            uid, nonce, challenge = session
            grant = self.grants[uid]  # Re-check after the challenge, including concurrent revocation.
            key = bytes.fromhex(grant["key"])
            if not hmac.compare_digest(data[:64], sign(key, b"C", challenge + data[64:])):
                raise PermissionError
            notebook = Notebook(self.db, grant["client"], grant["write"])
            try:
                reply = encode(notebook.run(strict_json_loads(data[64:])))
                if len(reply) + 65 > REPLY:
                    raise ValueError
            except Exception:
                reply = encode({"isError": True, "content": [{"type": "text", "text": "Request rejected"}]})
            peer.write(sign(key, b"R", nonce + reply) + reply + b"\n")
            peer.disconnectFromServer()
        except Exception:
            peer.abort()

    def close(self):
        if self.lock.isLocked():
            self.expiry.stop()
            self.server.close()
            for peer in list(self.peers):
                peer.abort()
            self.grants.clear()
            if self.directory:
                self.directory.cleanup()
            try:
                if self.published and not self.active.is_symlink() and self.active.is_file():
                    self.active.unlink()
            finally:
                self.lock.unlock()
