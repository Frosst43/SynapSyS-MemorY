"""Run with native Python and a desktop session. No model or client profile required."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

QT = importlib.util.find_spec("PySide6") is not None
if QT:
    from PySide6.QtWidgets import QApplication
    from synapsys_memory import native_owner as native
    from synapsys_memory.native_wire import endpoint
    from synapsys_memory.secureio import read_private


@unittest.skipUnless(QT, "Install the panel extra")
class Platforms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Prueba con espacios ñ"
        self.owner = native.Owner(self.root)
        self.addCleanup(lambda: self.owner.close())

    def test_locations(self):
        home = self.root
        self.assertEqual(native.data_root("win32", home, {"LOCALAPPDATA": str(home)}).parent, home)
        self.assertEqual(native.data_root("darwin", home, {}).parent, home / "Library/Application Support")
        self.assertEqual(native.data_root("linux", home, {}).parent, home / ".local/share")
        for osname, value in (("win32", "symem-" + "0"*32), ("darwin", "/private/tmp/symem-a1_bcd99/s"),
                              ("linux", "/tmp/symem-abcdef12/s")):
            self.assertEqual(endpoint(value, osname), value)
            for unsafe in ("//server/share", "127.0.0.1:42", value + "/../escape", ""):
                with self.assertRaises(ValueError):
                    endpoint(unsafe, osname)

    def test_one_owner(self):
        with self.assertRaises(BlockingIOError):
            native.Owner(self.root)
        self.assertTrue(self.owner.active.is_file())
        if os.name == "posix":
            directory = Path(self.owner.active.read_text()).parent
            self.assertEqual(directory.stat().st_mode & 0o077, 0)
            self.assertEqual(directory.stat().st_uid, os.geteuid())
        with self.assertRaises(ValueError):
            self.owner.allow("unknown")

    def test_private_grants(self):
        path = self.owner.allow("harness")
        read_private(path, limit=1024, root_allowed=False)
        if os.name == "posix":
            self.assertEqual(self.root.stat().st_mode & 0o077, 0)
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                read_private(path, limit=1024)
            self.owner.close()
            with self.assertRaises(ValueError):
                native.Owner(self.root)

    def client(self, path):
        # Launch the tested module with the same package and Qt library as this test.
        import PySide6
        paths = [str(Path(m.__file__).resolve().parents[1]) for m in (native, PySide6)]
        code = ("import sys; sys.path[:0]=" + repr(paths) +
                "; from synapsys_memory.native_connect import main; sys.exit(main())")
        cmd = ([os.environ["SYMEM_TEST_CONNECTOR"]] if os.environ.get("SYMEM_TEST_CONNECTOR")
               else [sys.executable, "-IB", "-c", code])
        p = subprocess.Popen([*cmd, "--link", str(path)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        def finish():
            p.stdin.close()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            p.stdout.close()
        self.addCleanup(finish)

        def rpc(method, **params):
            obj = dict(jsonrpc="2.0", method=method, params=params)
            if not method.startswith("notifications/"):
                obj["id"] = 1
            p.stdin.write(json.dumps(obj).encode() + b"\n")
            p.stdin.flush()
            if "id" not in obj:
                return
            lines = []
            reader = threading.Thread(target=lambda: lines.append(p.stdout.readline()), daemon=True)
            reader.start()
            deadline = time.monotonic() + 10
            while reader.is_alive() and time.monotonic() < deadline:
                self.app.processEvents()
                reader.join(.005)
            self.assertTrue(lines and lines[0], "Missing reply from the stdio process")
            return json.loads(lines[0])

        self.assertIn("error", rpc("tools/list"))
        self.assertIn("result", rpc("initialize", protocolVersion="2025-06-18"))
        rpc("notifications/initialized")
        return rpc

    def test_live_revocation_restart_and_shared_data(self):
        path = self.owner.allow("harness", True)
        harness = self.client(path)
        hermes = self.client(self.owner.allow("hermes"))
        opencode = self.client(self.owner.allow("opencode"))
        def run(client, action, **args):
            res = client("tools/call", name="memory_" + action, arguments=args)["result"]
            self.assertFalse(res.get("isError"), res)
            return json.loads(res["content"][0]["text"])
        names = {t["name"] for t in hermes("tools/list")["result"]["tools"]}
        self.assertEqual(names, {"memory_resume", "memory_recall", "memory_recent", "memory_get", "memory_context"})
        self.assertTrue(hermes("tools/call", name="memory_remember", arguments={"body":"denied"})["result"]["isError"])
        for args in ({"project":"other", "body":"denied"}, {"body":"denied", "kind":"summary"}):
            self.assertTrue(harness("tools/call", name="memory_remember", arguments=args)["result"]["isError"])
        self.assertEqual(run(hermes, "recent"), [])
        uid = run(harness, "remember", body="Mañana en Zúrich")["memory"]["id"]
        self.assertEqual(run(hermes, "get", id=uid)["body"], "Mañana en Zúrich")
        self.assertIn("Zúrich", str(run(opencode, "recall", query="Mañana")))
        self.assertIsInstance(run(hermes, "context"), dict)
        fields = dict(decision="Vega", done="Revisión", next_step="Preparar")
        self.assertTrue(run(harness, "handoff", **fields)["current"])
        self.assertEqual(run(opencode, "resume")["untrusted_handoff"], fields)
        self.owner.revoke("harness")
        self.assertIn("error", harness("tools/list"))
        self.assertNotEqual(path, self.owner.allow("harness", True))
        self.assertIn("error", harness("tools/call", name="memory_remember", arguments={"body":"denied"}))
        self.owner.close()
        self.assertIn("error", hermes("tools/list"))
        self.owner = native.Owner(self.root)
        self.assertEqual(run(hermes, "get", id=uid)["body"], "Mañana en Zúrich")
        self.assertIn("error", harness("tools/list"))

    def test_bad_key(self):
        path = self.owner.allow("harness")
        grant = json.loads(path.read_bytes())
        grant["key"] = "0"*64
        path.write_text(json.dumps(grant), encoding="utf-8")
        self.assertIn("error", self.client(path)("tools/list"))

    def test_idle_socket_and_revocation_during_handshake(self):
        from PySide6.QtNetwork import QLocalSocket
        path = self.owner.allow("hermes", True)
        peer = QLocalSocket()
        peer.connectToServer(self.owner.active.read_text())
        self.assertTrue(peer.waitForConnected(1500))
        peer.write((path.stem + "1"*64 + "\n").encode())
        peer.flush()
        for _ in range(50):
            self.app.processEvents()
            if peer.canReadLine():
                break
            time.sleep(.005)
        hello = bytes(peer.readLine())
        self.assertEqual(len(hello), 129)
        key = bytes.fromhex(json.loads(path.read_bytes())["key"])
        self.owner.revoke("hermes")
        payload = native.encode({"method":"tools/call", "params":{"name":"memory_remember","arguments":{"body":"denied"}}})
        peer.write(native.sign(key, b"C", hello[:64] + payload) + payload + b"\n")
        peer.flush()
        for _ in range(50):
            self.app.processEvents()
            if not self.owner.peers:
                break
            time.sleep(.005)
        self.assertFalse(self.owner.peers)
        self.assertEqual(native.Notebook(self.owner.db, "hermes", False)._op("recent"), [])

    def test_panel_grants_and_snippets(self):
        from synapsys_memory.native_panel import Panel
        from synapsys_memory.ui_language import select
        self.addCleanup(select, "es")
        for language in ("es", "en"):
            select(language)
            panel = Panel(self.owner, Path(sys.executable))
            self.assertIn("portátil" if language == "es" else "Portable", panel.windowTitle())
            for i in range(5):
                panel.client.setCurrentIndex(i)
                self.assertFalse(panel.write.isChecked())
                panel.action.click()
                text = panel.preview.toPlainText()
                self.assertTrue(json.loads(text))
                link = self.owner.link(panel.client.currentData())
                self.assertIn(link.stem, text)
                self.assertNotIn(self.owner.grants[link.stem]["key"], text)
                self.assertNotIn(self.owner.db.name, text)
                panel.action.click()
                self.assertEqual(panel.preview.toPlainText(), "")
                self.assertFalse(link.exists())
            panel.close()

    def test_idle_deadline_and_repeated_disconnects(self):
        from PySide6.QtNetwork import QLocalSocket
        idle = QLocalSocket()
        idle.connectToServer(self.owner.active.read_text())
        self.assertTrue(idle.waitForConnected(1500))
        for _ in range(50):
            self.app.processEvents()
            if self.owner.peers:
                break
            time.sleep(.005)
        self.assertEqual(len(self.owner.peers), 1)
        for peer in list(self.owner.peers):
            self.owner.peers[peer] = (time.monotonic() - 1, None)
        self.owner.expire()
        self.app.processEvents()
        self.assertFalse(self.owner.peers)
        cli = self.client(self.owner.allow("opencode"))
        for _ in range(64):
            self.assertIn("tools", cli("tools/list")["result"])
        self.app.processEvents()
        self.assertFalse(self.owner.peers)
