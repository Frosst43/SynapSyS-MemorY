"""Exercise portable stdio with real JSON-RPC handshakes, without a model."""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import tempfile
import unittest

from synapsys_memory.broker import BrokerDaemon, admin_request
from synapsys_memory.portable import Binding


@unittest.skipUnless(importlib.util.find_spec("mcp"), "Optional MCP")
class ProtocolTests(unittest.TestCase):
    def test_wire(self):
        for version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as td:
                root = Path(td).resolve()
                key = secrets.token_urlsafe(48)
                data, admin = root / "data.sock", root / "admin.sock"
                with BrokerDaemon(root / "test.db", data, admin, admin_key=key):
                    owner = lambda action, **opts: admin_request(admin, key, action, **opts)
                    grant = owner("grant", session="test", space="demo", project="atlas",
                                  client="portable", rights="read,create")
                    token = root / "grant"
                    token.write_text(grant["token"])
                    token.chmod(0o600)
                    binding = Binding(data, token, "portable", "demo", "atlas", "read,create")
                    env = {"HOME": td, "PATH": os.defpath, "LANG": "C.UTF-8",
                           "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
                           "PYTHONDONTWRITEBYTECODE": "1"}
                    cmd = [sys.executable, "-B", "-m", "synapsys_memory.portable",
                           *binding.arguments()]
                    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          cwd=td, env=env, bufsize=0) as child:
                        try:
                            self.exercise(child, version, owner)
                        finally:
                            child.stdin.close()
                            try:
                                child.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                child.kill()
                                child.wait()
                        self.assertEqual(child.returncode, 0)

    def exercise(self, child, version, owner):
        def rpc(num, method, **params):
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if num is not None:
                message["id"] = num
            child.stdin.write(json.dumps(message).encode() + b"\n")
            if num is None:
                return
            self.assertTrue(select.select([child.stdout], [], [], 12)[0], method)
            reply = json.loads(child.stdout.readline())
            self.assertEqual(reply["id"], num)
            return reply["result"]

        init = rpc(1, "initialize", protocolVersion=version, capabilities={},
                   clientInfo={"name": "native-check", "version": "1"})
        self.assertEqual(init["protocolVersion"], version)
        rpc(None, "notifications/initialized")
        tools = {t["name"] for t in rpc(2, "tools/list")["tools"]}
        self.assertIn("memory_context", tools)
        self.assertIn("memory_remember", tools)
        self.assertNotIn("memory_update", tools)
        self.assertNotIn("memory_forget", tools)
        saved = rpc(3, "tools/call", name="memory_remember",
                    arguments={"body": "Atlas uses Vega", "kind": "summary"})
        self.assertFalse(saved.get("isError"))
        result = rpc(4, "tools/call", name="memory_context", arguments={})
        self.assertIn("Atlas uses Vega", json.dumps(result["content"]))
        bad = rpc(5, "tools/call", name="memory_recall",
                  arguments={"query": "Vega", "project": "boreal"})
        self.assertTrue(bad["isError"])
        self.assertTrue(owner("revoke", session="test")["revoked"])
        rejected = rpc(6, "tools/call", name="memory_context", arguments={})
        self.assertTrue(rejected["isError"])
        self.assertNotIn("Atlas uses Vega", json.dumps(rejected))
