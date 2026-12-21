"""Temporary native configuration fixtures. No client or provider required."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import desktop_links as links
from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerDaemon, BrokerClient
from synapsys_memory.desktop_stdio import catalog, call
from synapsys_memory.portable import fragment
from synapsys_memory.profile_edit import FILES, ProfileError, insert, read


class Links(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folders = [self.home / "a", self.home / "b"]
        for p in self.folders:
            p.mkdir(mode=0o700)
        key = self.home / "key"
        key.write_text("y" * 64)
        key.chmod(0o600)
        db, data, adm = [self.home / p for p in ("db", "data.sock", "admin.sock")]
        self.enterContext(BrokerDaemon(db, data, adm, admin_key=key.read_text()))
        self.owner = PanelClient(db, adm, key)
        self.addCleanup(self.owner.close)
        self.enterContext(patch.object(links, "_entry", return_value=Path("/usr/bin/true")))
        self.opt = dict(layout="hermes", profiles=list(map(str, self.folders)), folders=["", ""],
                        space="demo", projects=["atlas", "boreal"], ttl=1800)

    def manage(self, action, **kw):
        return links.manage(self.owner, action, options=self.opt, **kw)

    def install(self):
        return self.manage("apply", checked=self.manage("preview"))["id"]

    def test_lossless_profiles(self):
        for layout, before in [
                ("harness", b"# comment\n- id: existing\n  disabled: true\n"),
                ("hermes", b"model: abc\nmcp_servers:\n  other: {command: cmd} # keep\n"),
                ("opencode", b'{"providers": {}, "mcp": {"servers":{"foo":{"type":"local"}}}}'),
                ("opencode-flat", b'{"mcp":{"foo":{"type":"local"}}}')]:
            with self.subTest(layout=layout):
                self.opt["layout"] = layout
                path = self.folders[0] / FILES[layout]
                path.write_bytes(before)
                idx = self.install()
                self.assertIn(b"synapsys_memory", read(path))
                self.assertTrue(self.manage("list")[0]["active"])
                token = (links.location(self.owner) / idx / "session-1.token").read_text().strip()
                self.assertNotIn(token.encode(), read(path))
                client = BrokerClient(self.owner.data_socket, token)
                self.assertEqual(client.profile()["project"], "atlas")
                self.assertRaises(ProfileError, self.manage, "preview")
                self.manage("remove", identifier=idx)
                self.assertRaises(PermissionError, client.profile)
                self.assertEqual(path.read_bytes(), before)
                self.assertFalse((self.folders[1] / path.name).exists())
                self.assertEqual(self.manage("list"), [])

    def test_single(self):
        for k in ("profiles", "projects", "folders"):
            self.opt[k] = self.opt[k][:1]
        idx = self.install()
        s, = self.owner._rpc("sessions")
        self.assertEqual(s["rights"], ["read"])
        self.assertNotIn("memory_propose", catalog([]))
        self.manage("remove", identifier=idx)

    def test_conflict_after_save(self):
        idx = self.install()
        p = self.folders[1] / "config.yaml"
        new = p.read_bytes() + b"\n# my edit\n"
        p.write_bytes(new)
        self.assertRaises(ProfileError, self.manage, "remove", identifier=idx)
        self.assertEqual(p.read_bytes(), new)
        self.assertEqual(self.owner._rpc("sessions"), [])

    def test_changed_after_review(self):
        check = self.manage("preview")
        p = self.folders[1] / "config.yaml"
        p.write_text("model: edited")
        self.assertRaises(ProfileError, self.manage, "apply", checked=check)
        self.assertEqual(p.read_text(), "model: edited")
        self.assertEqual(self.owner._rpc("sessions"), [])

    def test_rollback(self):
        real = links.write
        def fail(path, old, new):
            if path.parent == self.folders[1]:
                raise OSError()
            real(path, old, new)
        with patch.object(links, "write", fail):
            self.assertRaises(OSError, self.install)
        self.assertFalse((self.folders[0] / "config.yaml").exists())
        self.assertEqual(self.owner._rpc("sessions"), [])
        self.assertEqual(self.manage("list"), [])

    def test_symlinks(self):
        (self.folders[0] / "config.yaml").symlink_to(self.home / "key")
        self.assertRaises(ValueError, self.install)

    def test_same_profile(self):
        self.opt["profiles"][1] = self.opt["profiles"][0]
        self.assertRaises(ProfileError, self.install)

    def test_invalid_profiles(self):
        for layout, raw in [("hermes", b"a: z\na: x"), ("hermes", b"a: &q [1]\nb: *q"),
                            ("opencode", b'{"a":1,"a":2}'), ("opencode", b'{"mcp":{"foo":{"type":"local"}}}'),
                            ("opencode-flat", b'{"mcp":{"servers":{}}}'),
                            ("harness", b"- id: synapsys-memory-harness\n")]:
            with self.subTest(layout=layout):
                self.assertRaises(ProfileError, insert, raw, layout, fragment(layout, "/bin/true", []))

    def test_no_escalation(self):
        for name, args in [("memory_recent", {"limit": False}), ("memory_get", {"id": "x", "project": "y"}),
                           ("memory_remember", {"body": "bad"}), ("memory_propose", {})]:
            with self.assertRaises((ValueError, KeyError)):
                asyncio.run(call(None, catalog([]), dict(name=name, arguments=args)))

    def test_wire_without_sdk(self):
        import select
        import subprocess
        import sys
        from synapsys_memory.desktop_stdio import VERSIONS
        from synapsys_memory.store import MemoryStore
        for k in ("profiles", "projects", "folders"):
            self.opt[k] = self.opt[k][:1]
        with MemoryStore(self.owner.db_path, space="demo", project="atlas") as db:
            uid = db.remember("naranja atlas")["memory"]["id"]
        idx = self.install()
        cfg = json.loads((self.folders[0] / "config.yaml").read_text())
        args = cfg["mcp_servers"]["synapsys_memory"]["args"]
        code = ("import sys; sys.path.insert(0,sys.argv.pop(1));sys.modules['mcp']=None;"
                "from synapsys_memory.desktop_stdio import main;sys.exit(main())")
        cmd = [sys.executable, "-IB", "-c", code, str(Path(__file__).resolve().parents[1] / "src"), *args]
        for version in VERSIONS:
            with self.subTest(version=version), subprocess.Popen(
                    cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=self.home, bufsize=0) as child:
                def rpc(num, method, **params):
                    req = dict(jsonrpc="2.0", method=method, params=params)
                    if num is not None:
                        req["id"] = num
                    child.stdin.write(json.dumps(req).encode() + b"\n")
                    if num is None:
                        return
                    self.assertTrue(select.select([child.stdout], [], [], 5)[0])
                    answer = json.loads(child.stdout.readline())
                    self.assertEqual(answer["id"], num)
                    return answer["result"]
                try:
                    data = rpc(1, "initialize", protocolVersion=version)
                    self.assertEqual(data["protocolVersion"], version)
                    rpc(None, "notifications/initialized")
                    self.assertEqual({t["name"] for t in rpc(2, "tools/list")["tools"]},
                                     {"memory_get", "memory_context", "memory_recall", "memory_recent"})
                    for num, (op, params) in enumerate([("context", {}), ("get", {"id": uid}),
                            ("recall", {"query": "naranja"}), ("recent", {})], 3):
                        answer = rpc(num, "tools/call", name="memory_" + op, arguments=params)
                        self.assertFalse(answer["isError"])
                        self.assertIn("naranja", str(answer))
                    for num, name in enumerate(("memory_get", "memory_propose", "memory_forget"), 7):
                        denied = rpc(num, "tools/call", name=name, arguments={"project": "boreal", "id": uid})
                        self.assertTrue(denied["isError"])
                        self.assertNotIn("naranja", str(denied))
                finally:
                    child.stdin.close()
                    try:
                        child.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                self.assertEqual(child.returncode, 0)
        self.manage("remove", identifier=idx)
