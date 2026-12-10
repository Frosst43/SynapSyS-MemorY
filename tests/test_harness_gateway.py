import asyncio
from contextlib import asynccontextmanager, closing
import hmac
import importlib.util
import json
import os
from pathlib import Path
import secrets
import socket
import site
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import venv

from synapsys_memory import harness, harness_gateway
from synapsys_memory.broker import BrokerDaemon, admin_request


@unittest.skipUnless(sys.platform.startswith("linux"), "Unix owner bridge on Linux")
class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Owner workers use Python isolated mode. Stage only the candidate
        # sources and the runner's installed libraries in a private environment.
        env = tempfile.TemporaryDirectory()
        cls.addClassCleanup(env.cleanup)
        path = Path(env.name)
        venv.EnvBuilder(with_pip=False).create(path)
        cls.python = str(path / "bin/python")
        src = str(Path(__file__).resolve().parents[1] / "src")
        site_dir = next((path / "lib").glob("python*/site-packages"))
        (site_dir / "candidate.pth").write_text("\n".join([src, *site.getsitepackages()]) + "\n")

    def setUp(self):
        clean = tempfile.TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        root = Path(clean.name)
        self.workspace = root / "Project A"
        self.workspace.mkdir()
        owner = root / "owner"
        owner.mkdir(mode=0o700)
        self.bridge = root / "exposed" / "bridge.sock"
        self.registry = owner / "registry.json"
        self.key = secrets.token_hex(32)
        key_file = owner / "key"
        key_file.touch(mode=0o600)
        key_file.write_text(self.key)
        self.admin_socket = owner / "admin.sock"
        self.broker = self.start_broker()
        harness.main(["init", "--registry", str(self.registry), "--admin-socket", str(self.admin_socket),
                      "--admin-key-file", str(key_file), "--socket", str(owner / "data.sock")])
        self.configure("register", "--space", "lab", "--project", "alpha", "--rights", "read,write")
        self.signing_key = secrets.token_bytes(32)
        self.signing_file = owner / "signing-key"
        self.signing_file.touch(mode=0o600)
        self.signing_file.write_bytes(self.signing_key)
        self.start()
        self.addCleanup(self.stop)

    def start_broker(self):
        owner = self.registry.parent
        return self.enterContext(BrokerDaemon(owner / "memory.db", owner / "data.sock",
                                              self.admin_socket, admin_key=self.key))

    def start(self):
        self.proc = subprocess.Popen(
            [self.python, "-I", "-c",
             "from synapsys_memory import harness_gateway as g; "
             "g.MAX_CONNECTIONS = 1; raise SystemExit(g.gateway_main())", "--registry",
             str(self.registry), "--socket", str(self.bridge), "--host-key-file", str(self.signing_file)],
            env={"PATH": os.defpath, "LANG": "C.UTF-8"})
        deadline = time.monotonic() + 5
        while not self.bridge.exists() and self.proc.poll() is None and time.monotonic() < deadline:
            time.sleep(.025)
        self.assertTrue(self.bridge.exists(), "gateway did not start")

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=10)

    def configure(self, operation, *more):
        status = harness.main([operation, "--registry", str(self.registry),
                               "--workspace", str(self.workspace), *more])
        self.assertEqual(status, 0)

    def proof(self, op, workspace, session="", read_only=False, offset=0):
        stamp = str(int(time.time()) + offset)
        nonce = secrets.token_hex(16)
        raw = "\0".join((op, str(workspace), session, "1" if read_only else "0", stamp, nonce)).encode()
        return f"{stamp}.{nonce}.{hmac.digest(self.signing_key, raw, 'sha256').hex()}"

    def probe(self, workspace, proof=None):
        if proof is None:
            proof = self.proof("probe", workspace)
        with patch.dict(os.environ, {"SYMEM_HARNESS_PROOF": proof}):
            return harness_gateway.client_main(["probe", "--workspace", str(workspace),
                                                "--registry", str(self.bridge)])

    def wire_status(self, data):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(3)
            sock.connect(str(self.bridge))
            raw = json.dumps(data).encode()
            sock.sendall(len(raw).to_bytes(2, "big") + raw)
            return sock.recv(1)

    def test_only_authentic_fresh_unused_host_proofs_are_accepted(self):
        probe = self.proof("probe", self.workspace)
        self.assertEqual(self.probe(self.workspace, ""), 2)
        self.assertEqual(self.probe(self.workspace, self.proof("probe", self.workspace, offset=-60)), 2)
        self.assertEqual(self.probe(self.workspace.parent, probe), 2)
        serve = self.proof("serve", self.workspace, "first", True)
        for session, readonly in [("other", True), ("first", False)]:
            self.assertEqual(self.wire_status({"op": "serve", "workspace": str(self.workspace), "proof": serve,
                                              "session": session, "read_only": readonly}), b"\x02")
        self.assertEqual(self.probe(self.workspace, probe), 0)
        self.assertEqual(self.probe(self.workspace, probe), 2)
        self.stop()
        self.start()
        self.assertEqual(self.probe(self.workspace, probe), 2)

    def test_disposable_sdk_discovery_never_connects_to_gateway(self):
        response = subprocess.run(
            [self.python, "-I", "-c",
             "from synapsys_memory.harness_gateway import client_main; raise SystemExit(client_main())",
             "serve", "--registry", str(self.bridge.parent / "absent.sock"),
             "--workspace", str(self.workspace), "--session", "test"],
            env={"PATH": os.defpath}, input=json.dumps({"jsonrpc": "2.0", "id": 0,
                 "method": "server/discover", "params": {"_meta": {}}}) + "\n",
            text=True, capture_output=True, timeout=4)
        self.assertEqual(response.returncode, 0)
        self.assertEqual(json.loads(response.stdout)["error"]["code"], -32601)

    def test_capacity_denies_new_proofs_until_a_spent_nonce_expires(self):
        state = self.registry.parent / "harness-used-proofs.sqlite3"
        with closing(sqlite3.connect(state)) as nonce_db, nonce_db:
            nonce_db.executemany("INSERT INTO used_nonces VALUES (?, ?)",
                                 ((n.to_bytes(16, "big"), int(time.time()) + 45)
                                  for n in range(harness_gateway.MAX_NONCES)))
            nonce_db.commit()
            self.assertEqual(self.probe(self.workspace), 2)
            nonce_db.execute("UPDATE used_nonces SET expires=0 WHERE nonce=?", (bytes(16),))
        self.assertEqual(self.probe(self.workspace), 0)

    def test_socket_contract_and_registration(self):
        self.assertEqual(self.bridge.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.bridge.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.probe(self.workspace), 0)
        self.assertEqual(self.probe(self.workspace.parent), 4)
        self.configure("unregister")
        self.assertEqual(self.probe(self.workspace), 3)
        for data in ({"op": "register", "workspace": str(self.workspace)},
                     {"op": "serve", "workspace": str(self.workspace), "session": "x", "read_only": 0},
                     {"op": "probe", "workspace": str(self.workspace), "registry": str(self.registry)}):
            with self.subTest(data=data):
                data["proof"] = self.proof("probe", self.workspace)
                self.assertEqual(self.wire_status(data), b"\x02")

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
    def test_open_project_leaves_room_for_probes_and_recovers_after_broker_restart(self):
        def established():
            sock = self.enterContext(socket.socket(socket.AF_UNIX))
            sock.settimeout(8)
            sock.connect(str(self.bridge))
            raw = json.dumps({"op": "serve", "workspace": str(self.workspace), "session": "chat",
                              "read_only": True, "proof": self.proof("serve", self.workspace, "chat", True)}).encode()
            sock.sendall(len(raw).to_bytes(2, "big") + raw)
            self.assertEqual(sock.recv(1), b"\x00")
            pipe = self.enterContext(sock.makefile("rb"))
            sock.sendall(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                                "clientInfo": {"name": "regression", "version": "1"}}}).encode() + b"\n")
            self.assertIn("serverInfo", json.loads(pipe.readline())["result"])
            return pipe

        previous = established()
        other_workspace = self.workspace.with_name("General")
        other_workspace.mkdir()
        self.assertEqual(self.probe(other_workspace), 3)
        busy = {"op": "serve", "workspace": str(self.workspace), "session": "second", "read_only": False,
                "proof": self.proof("serve", self.workspace, "second")}
        self.assertEqual(self.wire_status(busy), b"\x02")
        before, = admin_request(self.admin_socket, self.key, "sessions")
        self.broker.stop()
        self.start_broker()
        # EOF is what triggers the native MCP client's reconnect. No tool
        # request or write needs to be replayed to detect the stale grant.
        self.assertEqual(previous.readline(), b"")
        established()
        after, = admin_request(self.admin_socket, self.key, "sessions")
        self.assertNotEqual(before["session"], after["session"])
        self.assertEqual((after["project"], after["rights"]), ("alpha", ["read"]))

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
    def test_real_mcp_catalog_close_and_unregister(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        @asynccontextmanager
        async def open_session():
            params = StdioServerParameters(
                command=self.python,
                args=["-I", "-c", "from synapsys_memory.harness_gateway import client_main; raise SystemExit(client_main())",
                      "serve", "--registry", str(self.bridge), "--workspace", str(self.workspace),
                      "--session", "test", "--read-only"],
                env={"PATH": os.defpath, "LANG": "C.UTF-8",
                     "SYMEM_HARNESS_PROOF": self.proof("serve", self.workspace, "test", True)})
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session

        def grants():
            return admin_request(self.admin_socket, self.key, "sessions")

        async def verify():
            async with open_session() as mcp:
                catalog = {tool.name for tool in (await mcp.list_tools()).tools}
                self.assertIn("memory_recall", catalog)
                self.assertFalse({"memory_remember", "memory_update", "memory_forget"} & catalog)
                self.assertEqual(len(grants()), 1)
            deadline = time.monotonic() + 5
            while grants() and time.monotonic() < deadline:
                await asyncio.sleep(.025)
            self.assertEqual(grants(), [])
            async with open_session() as mcp:
                self.configure("unregister")
                self.assertEqual(self.probe(self.workspace), 3)
                response = await mcp.call_tool("memory_stats", {})
                self.assertTrue(response.isError)
                self.assertEqual(grants(), [])

        asyncio.run(asyncio.wait_for(verify(), 25))
