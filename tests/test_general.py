"""Temporary homes only. Discovery, consent, revocation and restart checks."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerDaemon, BrokerClient
from synapsys_memory.desktop_stdio import catalog, call
from synapsys_memory.discovery import discover
from synapsys_memory.general import manage_general
from synapsys_memory.profile_edit import ProfileError
from synapsys_memory.store import MemoryStore


class General(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "XDG_CONFIG_HOME": "",
            "DSH_HOME": "", "HERMES_HOME": "", "OPENCODE_CONFIG": "", "OPENCODE_CONFIG_DIR": ""}))
        self.enterContext(patch("synapsys_memory.desktop_links._entry", return_value=Path("/usr/bin/true")))
        self.paths = [self.home / x for x in (".dsh/profiles/web/cordis.patch.yml",
                      ".hermes/config.yaml", ".config/opencode/opencode.jsonc")]
        self.raw = [b'# old\n- id: client\n  config:\n    on: !!js "some.code()"\n',
                    b"model: existing\nmcp_servers:\n  old: {command: cmd}\n",
                    b'{"url":"https://test.invalid", /* a */"mcp": {"servers": { // b\n "other":{},},},}']
        for p, raw in zip(self.paths, self.raw):
            p.parent.mkdir(mode=0o700, parents=True)
            for parent in p.parents:
                if parent == self.home:
                    break
                parent.chmod(0o700)
            p.write_bytes(raw)
            p.chmod(0o600)
        self.db = self.home/"db"
        self.data = self.home/"data.sock"
        self.admin = self.home/"admin.sock"
        self.key = self.home/"key"
        self.key.write_text("x"*64)
        self.key.chmod(0o600)
        self.owner = PanelClient(self.db, self.admin, self.key)
        self.addCleanup(self.owner.close)
        self.start()

    def start(self):
        self.broker = self.enterContext(BrokerDaemon(self.db, self.data, self.admin, admin_key=self.key.read_text()))

    def run_op(self, action, item=None):
        return manage_general(self.owner, action, item)

    def handoff_client(self, i):
        info = self.run_op("on", self.run_op("scan")[i])[i]
        token = self.home / ".db.general-links" / info["identifier"] / "session-1.token"
        return BrokerClient(self.data, token.read_text().strip())

    @staticmethod
    def invoke(client, name="memory_resume", **args):
        return asyncio.run(call(client, catalog(["project-context"], general=True),
                                dict(name=name, arguments=args)))

    def test_handoff_across_assistants_and_restart(self):
        a, b, c = [self.handoff_client(i) for i in range(3)]
        data = dict(decision="Formato PDF", done="Portada", next_step="Índice")
        self.assertEqual(self.invoke(b)["status"], "empty")
        receipt = self.invoke(a, "memory_handoff", **data)
        self.assertTrue(receipt["created"] and receipt["current"])
        for i in range(5):
            self.invoke(c, "memory_remember", body=f"Nota normal {i}")
        for guest in (b, c):
            result = self.invoke(guest)
            self.assertEqual(result["untrusted_handoff"], data)
            self.assertEqual(result["source"], "mcp:harness")
            self.assertIn("No llames a más herramientas", result["guidance"])
            self.assertEqual(result["id"], receipt["id"])
        self.broker.stop()
        self.start()
        self.run_op("scan")
        self.assertRaises(PermissionError, self.invoke, b)
        refreshed = self.run_op("scan")[1]
        token = self.home / ".db.general-links" / refreshed["identifier"] / "session-1.token"
        fresh = BrokerClient(self.data, token.read_text().strip())
        self.assertEqual(self.invoke(fresh)["untrusted_handoff"], data)
        self.run_op("off", refreshed)
        self.assertRaises(PermissionError, self.invoke, fresh)
        self.assertRaises(PermissionError, self.invoke, fresh, "memory_handoff", **data)

    def test_handoff_dedup_never_promotes_old_state(self):
        client = self.handoff_client(0)
        data = dict(decision="uno", done="dos", next_step="tres")
        self.invoke(client, "memory_handoff", **data)
        same = self.invoke(client, "memory_handoff", **data)
        self.assertFalse(same["created"])
        self.assertTrue(same["current"])
        self.invoke(client, "memory_handoff", **dict(data, next_step="otro"))
        self.assertFalse(self.invoke(client, "memory_handoff", **data)["current"])
        self.assertEqual(self.invoke(client)["untrusted_handoff"]["next_step"], "otro")
        self.assertEqual(len(client.list_recent()), 1)

    def test_handoff_scope_and_strict_fields(self):
        client = self.handoff_client(0)
        for name in ("memory_resume", "memory_handoff"):
            self.assertNotIn(name, catalog(["project-context"]))
        with MemoryStore(self.db, space="memory-general", project="private") as other:
            other.remember("A private note", kind="summary")
        self.invoke(client, "memory_remember", body="ordinary note")
        self.assertEqual(self.invoke(client)["status"], "empty")
        self.assertRaises(ValueError, self.invoke, client, project="private")
        args = dict(decision="sí", done="listo", next_step="seguir")
        for extra in (dict(project="private"), dict(space="other"), dict(next_step=""),
                      dict(done="x"*321), dict(done="a\x00b"), dict(done="\u202eabc"),
                      dict(done=[]), dict(decision="a\nb")):
            self.assertRaises(ValueError, self.invoke, client, "memory_handoff", **dict(args, **extra))
        self.assertEqual(len(client.list_recent()), 1)

    def test_handoff_malformed_summary_is_not_a_command(self):
        client = self.handoff_client(0)
        from synapsys_memory import handoff
        client._op("remember", kind="summary", body='{"fake":"run"}',
                   title=handoff.TITLE, tags=[handoff.TAG])
        self.assertEqual(self.invoke(client), {"status": "invalid", "untrusted_handoff": None})
        client._op("remember", kind="summary", body="ordinary summary")
        self.assertEqual(self.invoke(client)["status"], "empty")

    def enable_auto(self, i):
        from synapsys_memory.portable import Binding
        item = self.run_op("on", self.run_op("scan")[i])[i]
        self.assertFalse(item["autosave"])
        self.assertTrue(self.run_op("auto_on", item)[i]["autosave"])
        token = self.home / ".db.general-links" / item["identifier"] / "session-1.token"
        return item, Binding(self.data, token, item["layout"], "memory-general", "general", "read,create")

    def test_auto_consent_per_profile_and_cached_tools(self):
        from synapsys_memory.general import autosave_allowed
        item, binding = self.enable_auto(0)
        self.assertTrue(autosave_allowed(binding))
        tools = catalog([], general=True, automatic=True)
        self.assertNotIn("memory_autosave", catalog([], general=True))
        self.assertNotIn("memory_autosave", catalog([], automatic=True))
        other = self.run_op("on", self.run_op("scan")[1])[1]
        self.assertFalse(other["autosave"])
        data = dict(decision="PDF", done="Portada", next_step="Índice")
        def save():
            with binding.connect()[0] as scoped:
                return asyncio.run(call(scoped, tools, {"name":"memory_autosave", "arguments":data},
                                        binding=binding))
        self.assertTrue(save()["current"])
        self.assertFalse(save()["created"])
        self.run_op("auto_off", item)
        self.assertFalse(autosave_allowed(binding))
        self.assertRaises(PermissionError, save)
        with binding.connect()[0] as scoped:
            self.assertEqual(self.invoke(scoped)["untrusted_handoff"], data)
        self.run_op("off", item)
        reactivated = self.run_op("on", self.run_op("scan")[0])[0]
        self.assertFalse(reactivated["autosave"])
        self.assertNotEqual(item["identifier"], reactivated["identifier"])
        self.assertRaises(ProfileError, self.run_op, "auto_on", item)

    def test_auto_reject_obvious_private_data(self):
        from synapsys_memory import handoff
        item, binding = self.enable_auto(1)
        with binding.connect()[0] as scoped:
            for bad in ["contraseña 012345", "/home/demo/notas", "a@example.org", "API_KEY=ficticia",
                        "Bearer abc", "https://foo:bar@localhost", "sk-ficticia123456"]:
                data = dict(decision="PDF", done=bad, next_step="Índice")
                self.assertRaises(ValueError, handoff.save, scoped, data, automatic=True)
            self.assertEqual(scoped.list_recent(), [])

    def test_auto_revocation_survives_immediate_restart(self):
        from synapsys_memory.general import autosave_allowed
        item, binding = self.enable_auto(2)
        sid, = self.broker._sessions
        self.owner._rpc("revoke", session=sid)
        self.broker.stop()
        self.start()
        self.run_op("maintain")
        self.assertFalse(autosave_allowed(binding))
        self.assertEqual(self.owner._rpc("sessions"), [])
        self.run_op("off", item)
        self.assertEqual(self.paths[2].read_bytes(), self.raw[2])

    def test_service_loop_renews_without_window_or_discovery(self):
        import threading
        from synapsys_memory.general import maintain_service, autosave_allowed
        item, binding = self.enable_auto(1)
        sid, = self.broker._sessions
        before = binding.token_file.read_bytes()
        self.broker._sessions[sid]["expires_at"] -= 86300
        class Tick(threading.Event):
            def wait(self, timeout=None):
                self.set()
        with patch("synapsys_memory.general.discover", side_effect=AssertionError):
            maintain_service(self.owner, Tick())
            self.assertNotEqual(before, binding.token_file.read_bytes())
            self.assertTrue(autosave_allowed(binding))
            self.broker.stop()
            self.start()
            maintain_service(self.owner, Tick())
            self.assertTrue(autosave_allowed(binding))
            self.assertEqual(len(self.owner._rpc("sessions")), 1)
            self.paths[1].write_text("config: modified")
            self.assertFalse(autosave_allowed(binding))
            maintain_service(self.owner, Tick())
            self.assertFalse(self.owner._rpc("sessions"))
            self.assertEqual(self.paths[1].read_text(), "config: modified")

    def test_discovery_does_not_change_anything(self):
        got = self.run_op("scan")
        self.assertEqual([x["client"] for x in got], ["harness", "hermes", "opencode"])
        self.assertFalse(any(x["problem"] or x["protect"] for x in got))
        self.assertEqual(self.owner._rpc("sessions"), [])
        self.assertFalse((self.home/".db.general-links").exists())
        self.assertEqual([p.read_bytes() for p in self.paths], self.raw)

    def test_each_toggle_and_shared_notes(self):
        tools = catalog([], general=True)
        for i in range(3):
            current = self.run_op("scan")[i]
            active = self.run_op("on", current)[i]
            self.assertTrue(active["active"])
            token = self.home / ".db.general-links" / active["identifier"] / "session-1.token"
            client = BrokerClient(self.data, token.read_text().strip())
            self.assertEqual(set(client.profile()["rights"]), {"read", "create"})
            self.assertNotIn(token.read_text().strip(), self.paths[i].read_text())
            self.assertRaises(PermissionError, client._op, "forget", id="x", expected_revision=1)
            self.assertRaises(PermissionError, client._op, "recent", project="other")
            if i == 0:
                asyncio.run(call(client, tools, dict(name="memory_remember", arguments={"body":"prueba naranja"})))
            self.assertEqual(client.list_recent()[0]["body"], "prueba naranja")
            self.run_op("off", active)
            self.assertRaises(PermissionError, client.profile)
            self.assertEqual(self.paths[i].read_bytes(), self.raw[i])
            self.assertFalse(self.paths[2].with_suffix(".json").exists())

    def test_restart_and_turn_off(self):
        active = self.run_op("on", self.run_op("scan")[1])[1]
        self.broker.stop()
        self.start()
        self.assertFalse(self.owner._rpc("sessions"))
        self.run_op("maintain")
        self.assertTrue(self.run_op("scan")[1]["active"])
        self.run_op("off", active)
        self.broker.stop()
        self.start()
        self.run_op("maintain")
        self.assertFalse(self.owner._rpc("sessions"))

    def test_no_regrant_on_revocation(self):
        self.run_op("on", self.run_op("scan")[1])
        session, = self.owner._rpc("sessions")
        self.owner._rpc("revoke", session=session["session"])
        self.run_op("maintain")
        self.assertFalse(self.run_op("scan")[1]["active"])
        self.assertEqual(self.owner._rpc("sessions"), [])

    def test_failed_or_changed_config(self):
        old = self.run_op("scan")[1]
        self.paths[1].write_text("a: b\n")
        self.assertRaises(ProfileError, self.run_op, "on", old)
        self.run_op("on", self.run_op("scan")[1])
        self.paths[1].write_text("changed: 1\n")
        self.run_op("maintain")
        self.assertFalse(self.owner._rpc("sessions"))
        self.assertEqual(self.paths[1].read_text(), "changed: 1\n")

    def test_detect_modes_and_duplicate(self):
        self.paths[2].write_text('{"mcp":{"existing":{"type":"local"}}}')
        self.assertEqual(discover()[2]["layout"], "opencode-flat")
        self.paths[2].with_suffix(".json").write_text("{}")
        self.assertTrue(discover()[2]["problem"])

    def test_no_unrequested_directory_changes(self):
        self.paths[2].parent.chmod(0o775)
        row = self.run_op("scan")[2]
        self.assertEqual(len(row["protect"]), 1)
        self.assertRaises(ProfileError, self.run_op, "on", row)
        self.assertEqual(self.paths[2].parent.stat().st_mode & 0o777, 0o775)
        active = self.run_op("protect_on", row)[2]
        self.assertTrue(active["active"])
        self.run_op("off", active)
        self.assertEqual(self.paths[2].parent.stat().st_mode & 0o777, 0o755)
        self.assertFalse(self.owner._rpc("sessions"))
        self.assertEqual(self.paths[2].read_bytes(), self.raw[2])

    def test_symlinks_and_overrides(self):
        alias = self.home / "other"
        alias.symlink_to(self.home/".hermes")
        self.assertFalse(any(x["client"]=="hermes" for x in discover(self.home, {"HERMES_HOME": str(alias)})))
        self.paths[1].unlink()
        self.paths[1].symlink_to(self.key)
        self.assertTrue(discover()[1]["problem"])

    def test_renew_only_general(self):
        active = self.run_op("on", self.run_op("scan")[0])[0]
        sid, = self.broker._sessions
        self.broker._sessions[sid]["expires_at"] -= 86300
        before = self.broker._sessions[sid]["token_hash"]
        self.run_op("maintain")
        self.assertNotEqual(before, self.broker._sessions[sid]["token_hash"])
        self.assertTrue(self.run_op("scan")[0]["active"])
        self.run_op("off", active)

    def test_selected_profile_only(self):
        second = self.home / ".hermes/profiles/test/config.yaml"
        second.parent.mkdir(parents=True, mode=0o700)
        second.parent.parent.chmod(0o700)
        second.write_text("model: synthetic")
        row = next(r for r in discover() if r["name"] == "test")
        self.run_op("on", row)
        self.assertIn("synapsys_memory", second.read_text())
        self.assertEqual(self.paths[1].read_bytes(), self.raw[1])

    @unittest.skipUnless(os.getenv("WAYLAND_DISPLAY") and __import__("importlib.util").util.find_spec("PySide6"),
                         "Native desktop required")
    def test_quick_switch(self):
        import time
        from PySide6.QtWidgets import QApplication
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        from synapsys_memory.admin_panel import AdminPanel, _apply_dark_theme
        app = QApplication.instance() or QApplication([])
        _apply_dark_theme(app)
        self.paths[2].parent.chmod(0o775)
        panel = AdminPanel(lambda: PanelClient(self.db,self.admin,self.key), poll_ms=0)
        panel.show()
        quick = panel.quick

        def wait(predicate):
            end = time.monotonic() + 6
            while time.monotonic() < end:
                app.processEvents()
                if predicate():
                    return
                time.sleep(.025)
            self.fail("Panel timeout")
        try:
            wait(lambda: panel.mode=="online" and not quick.pending)
            panel.tabs.setCurrentWidget(quick)
            wait(lambda: quick.isVisible() and not quick.pending)
            toggle = quick.rows["opencode"].toggle
            self.assertTrue(toggle.isEnabled())
            with patch.object(panel, "_confirm", return_value=False) as confirm:
                QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
                confirm.assert_called_once()
            self.assertFalse(toggle.isChecked())
            self.assertEqual(self.paths[2].parent.stat().st_mode & 0o777, 0o775)
            self.assertEqual(self.owner._rpc("sessions"), [])
            with patch.object(panel, "_confirm", return_value=True):
                QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
            wait(lambda: not quick.pending)
            self.assertTrue(toggle.isChecked(),quick.message.text())
            self.assertEqual(len(self.owner._rpc("sessions")),1)
            auto = quick.rows["opencode"].auto
            self.assertTrue(auto.isVisible())
            self.assertFalse(auto.isChecked())
            with patch.object(panel, "_confirm", return_value=False) as confirm:
                QTest.mouseClick(auto, Qt.MouseButton.LeftButton)
                confirm.assert_called_once()
            self.assertFalse(auto.isChecked())
            with patch.object(panel, "_confirm", return_value=True):
                QTest.mouseClick(auto, Qt.MouseButton.LeftButton)
            wait(lambda: not quick.pending)
            self.assertTrue(auto.isChecked())
            QTest.mouseClick(auto, Qt.MouseButton.LeftButton)
            wait(lambda: not quick.pending)
            self.assertFalse(auto.isChecked())
            QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
            wait(lambda: not quick.pending)
            self.assertFalse(toggle.isChecked())
            self.assertEqual(self.paths[2].read_bytes(), self.raw[2])
            self.assertEqual(self.owner._rpc("sessions"), [])
        finally:
            panel.close()
            wait(lambda: not panel._thread.isRunning())
            app.processEvents()

    def web_channel(self):
        import hmac
        item, binding = self.enable_auto(0)
        dest = binding.token_file.parent
        self.assertTrue(self.run_op("scan")[0]["workspace_handoffs"])
        config = json.loads((dest / "profile-1.json").read_text())[0]["insert"][0]
        self.assertTrue(config["name"].endswith("/workspace.mjs"))
        self.assertIn("--harness-projects", config["config"]["args"])
        secret = (dest / "workspace.key").read_bytes().strip()
        self.assertNotIn(secret, self.paths[0].read_bytes())

        def proof(project):
            mac = hmac.digest(secret, ("workspace-v1:" + project).encode(), "sha256").hex()
            return ".".join([dest.name, project, mac])

        def invoke(proof, name="memory_resume", **fields):
            with binding.connect()[0] as scoped:
                return asyncio.run(call(scoped, catalog([], general=True, automatic=True),
                                    dict(name=name, arguments=fields), binding=binding, workspace=proof))
        return item, binding, proof, invoke

    def test_workspace_handoffs_keep_other_project_and_general(self):
        item, binding, sign, invoke = self.web_channel()
        a, b = sign("a"*64), sign("b"*64)
        data = dict(decision="PDF", done="Portada", next_step="Índice")
        with binding.connect()[0] as client:
            general = self.invoke(client, "memory_handoff", **data)
            self.assertEqual(invoke(a)["status"], "empty")
            self.assertTrue(invoke(a, "memory_autosave", **data)["current"])
            self.assertEqual(invoke(b)["status"], "empty")
            second = invoke(b, "memory_handoff", **dict(data, done="Otro"))
            first = invoke(a, "memory_autosave", **dict(data, done="Nuevo"))
            self.assertEqual(invoke(b)["id"], second["id"])
            self.assertEqual(invoke(a)["id"], first["id"])
            self.assertEqual(self.invoke(client)["id"], general["id"])
            self.assertEqual(len(client.list_recent()), 1)
        self.broker.stop()
        self.start()
        self.run_op("maintain")
        self.assertEqual(invoke(a)["id"], first["id"])
        self.assertEqual(invoke(b)["id"], second["id"])
        self.run_op("off", item)
        self.assertEqual(self.paths[0].read_bytes(), self.raw[0])
        _, _, sign2, again = self.web_channel()
        self.assertEqual(again(sign2("a"*64))["id"], first["id"])
        self.assertRaises(PermissionError, again, a)

    def test_workspace_handoffs_fail_closed(self):
        from synapsys_memory.workspace_handoff import from_host
        item, binding, sign, invoke = self.web_channel()
        proof = sign("a"*64)
        data = dict(decision="PDF", done="Portada", next_step="Índice")
        with patch.dict(os.environ, {"SYMEM_WORKSPACE_PROOF": ""}):
            self.assertRaises(ValueError, from_host, binding)
        self.assertRaises(ValueError, invoke, proof, project="b")
        self.assertRaises(PermissionError, invoke, proof.replace("a"*64, "b"*64))
        self.assertRaises(PermissionError, invoke, "unknown")
        self.assertRaises(ValueError, invoke, proof, "memory_autosave", **dict(data, done="/home/demo/foo"))
        self.run_op("auto_off", item)
        self.assertRaises(PermissionError, invoke, proof, "memory_autosave", **data)
        with binding.connect()[0] as client:
            self.assertRaises(PermissionError, client._op, "workspace_handoff",
                              proof=proof, operation="memory_autosave", fields=data)
        self.assertEqual(invoke(proof)["status"], "empty")
        self.assertTrue(invoke(proof, "memory_handoff", **data)["current"])
        with self.handoff_client(1) as other:
            self.assertRaises(PermissionError, other._op, "workspace_handoff",
                              proof=proof, operation="memory_resume", fields={})
