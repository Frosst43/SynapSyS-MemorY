"""Only temporary desktop profiles and authenticated local sockets."""
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import connection_health as health, desktop_links, general
from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerClient, BrokerDaemon
from synapsys_memory.connector_events import FEATURE, outcome, report
from synapsys_memory.profile_edit import ProfileError


class Health(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, dict(HOME=str(self.home), DSH_HOME="", HERMES_HOME="",
            OPENCODE_CONFIG="", OPENCODE_CONFIG_DIR="", XDG_CONFIG_HOME="")))
        self.enterContext(patch.object(desktop_links, "_entry", return_value=Path("/usr/bin/true")))
        self.paths = [self.home / x for x in (".dsh/cordis.patch.yml", ".hermes/config.yaml",
                                               ".config/opencode/opencode.jsonc")]
        self.initial = [b"- id: userSetting\n", b"model: userSetting\n",
                        b'{"theme":"userSetting", /* keep me */ "mcp":{"servers":{}}}']
        for path, data in zip(self.paths, self.initial):
            path.parent.mkdir(parents=True, mode=0o700)
            path.write_bytes(data)
            path.chmod(0o600)
        self.db, self.data, self.admin, self.key = [self.home / name for name in
                                                    ("db", "data.sock", "admin.sock", "key")]
        self.key.write_text("k"*64)
        self.key.chmod(0o600)
        self.owner = PanelClient(self.db, self.admin, self.key)
        self.addCleanup(self.owner.close)
        self.start()

    def start(self):
        self.broker = self.enterContext(BrokerDaemon(self.db, self.data, self.admin,
                                                     admin_key=self.key.read_text()))
        self.assertEqual(self.owner.refresh(), "online")

    def snapshot(self):
        return health.inspect(self.owner)

    def enable(self, index):
        item = general.manage_general(self.owner, "scan")[index]
        entry = general.manage_general(self.owner, "on", item)[index]
        dest = self.home / ".db.general-links" / entry["identifier"]
        sid, = json.loads((dest / "link.json").read_text())["sessions"]
        return dest, sid, BrokerClient(self.data, (dest / "session-1.token").read_text().strip())

    def test_scans_and_profile_checks_do_not_simulate_calls(self):
        self.assertEqual([x["state"] for x in self.snapshot()], ["detected"]*3)
        self.assertFalse((self.home/".db.general-links").exists())
        for i in range(3):
            _, _, client = self.enable(i)
            self.assertIn(FEATURE, client.profile()["features"])
            client.list_recent()
        for _ in range(2):
            rows = self.snapshot()
            self.assertEqual([x["state"] for x in rows], ["valid"]*3)
            self.assertFalse(any(x["last"] for x in rows))
        self.assertNotIn(str(self.home), str(rows))

    def test_bounded_metadata_and_private_owner_channel(self):
        _, _, client = self.enable(1)
        self.enable(2)
        report(client, "memory_recall", "ok")
        report(client, "memory_recent", "error")
        for args in [dict(tool="sensitive", status="ok"),
                     dict(tool="memory_recall", status="sensitive"),
                     dict(tool="memory_get", status="ok", text="sensitive")]:
            self.assertRaises(ValueError, client._op, "desktop_event", **args)
        self.assertRaises(PermissionError, client._op, "panel_connection")
        rows = self.snapshot()
        event = rows[1]["last"]
        self.assertEqual(set(event), {"tool", "status", "at"})
        self.assertEqual((event["tool"], event["status"]), ("memory_recent", "error"))
        self.assertIsNone(rows[2]["last"])
        for secret in ("userSetting", "sensitive", client._token, str(self.home)):
            self.assertNotIn(secret, str(rows))

    def test_expired_session_is_not_renewed_by_diagnostics(self):
        dest, sid, client = self.enable(0)
        report(client, "memory_context", "ok")
        with patch("synapsys_memory.broker.time.time", return_value=10**11):
            row = self.snapshot()[0]
        self.assertEqual(row["state"], "expired")
        self.assertIsNone(row["last"])
        self.assertEqual(self.owner._rpc("sessions"), [])

    def test_restart_does_not_invent_activity(self):
        _, _, client = self.enable(2)
        report(client, "memory_recent", "ok")
        self.broker.stop()
        self.start()
        self.assertEqual(self.snapshot()[2]["state"], "inactive")
        general.manage_general(self.owner, "maintain")
        self.assertEqual(self.snapshot()[2]["state"], "valid")
        self.assertIsNone(self.snapshot()[2]["last"])

    def test_exact_session_binding_and_corrupt_receipt(self):
        dest, _, client = self.enable(0)
        other, _, _ = self.enable(1)
        (dest / "session-1.token").write_bytes((other / "session-1.token").read_bytes())
        self.assertEqual(self.snapshot()[0]["state"], "invalid")
        (dest / "link.json").write_text("invalid")
        rows = self.snapshot()
        self.assertTrue(any(x["state"] == "invalid" for x in rows))
        self.assertTrue(any(x["client"] == "hermes" and x["state"] == "valid" for x in rows))

    def test_repair_keeps_other_settings_and_never_grants_access(self):
        for i, path in enumerate(self.paths):
            dest, sid, client = self.enable(i)
            path.write_bytes(path.read_bytes().replace(b"userSetting", b"otherSetting"))
            self.assertEqual(self.snapshot()[i]["state"], "changed")
            self.owner._rpc("revoke", session=sid)
            row = self.snapshot()[i]
            self.assertEqual(row["state"], "revoked")
            self.assertIsNone(row["last"])
            self.assertEqual(health.inspect(self.owner, row["repair"])[i]["state"], "detected")
            self.assertEqual(path.read_bytes(), self.initial[i].replace(b"userSetting", b"otherSetting"))
            self.assertFalse(dest.exists())
            general.manage_general(self.owner, "maintain")
            self.assertEqual(self.owner._rpc("sessions"), [])
            self.assertRaises(PermissionError, client.profile)
            self.assertRaises(ProfileError, health.cleanup, self.owner, row["repair"])

    def test_stale_repair_and_modified_entry_are_rejected(self):
        _, sid, _ = self.enable(1)
        self.owner._rpc("revoke", session=sid)
        ticket = self.snapshot()[1]["repair"]
        path = self.paths[1]
        changed = path.read_bytes() + b"# other edit\n"
        path.write_bytes(changed)
        self.assertRaises(ProfileError, health.cleanup, self.owner, ticket)
        self.assertEqual(path.read_bytes(), changed)
        path.write_bytes(changed.replace(b"/usr/bin/true", b"/usr/bin/false"))
        self.assertNotIn("repair", self.snapshot()[1])
        self.assertEqual(self.owner._rpc("sessions"), [])

    def test_project_pair_has_independent_diagnostics(self):
        folders = [self.home / key for key in ("atlas", "boreal")]
        for path in folders:
            path.mkdir(mode=0o700)
        opt = dict(layout="hermes", profiles=list(map(str, folders)), folders=["", ""],
                   space="demo", projects=["atlas", "boreal"], ttl=1800)
        preview = desktop_links.manage(self.owner, "preview", opt)
        res = desktop_links.manage(self.owner, "apply", opt, checked=preview)
        root = desktop_links.location(self.owner) / res["id"]
        client = BrokerClient(self.data, (root / "session-2.token").read_text().strip())
        report(client, "memory_context", "ok")
        rows = [x for x in self.snapshot() if x["scope"] == "project"]
        self.assertEqual([x["state"] for x in rows], ["valid"]*2)
        self.assertIsNone(rows[0]["last"])
        self.assertEqual(rows[1]["last"]["tool"], "memory_context")

    def test_result_classes(self):
        for result, expected in ((None, "empty"), ([], "empty"), ({"current": False}, "review"),
                                 ({"state":"cancelled"}, "cancelled"), ({"state":"expired"}, "expired"),
                                 ({"status":"ready"}, "ok"), ({"status":"invalid"}, "review")):
            self.assertEqual(outcome("memory_resume", result), expected)

    def test_stdio_reports_only_actual_tools_and_clears_after_rotation(self):
        dest, sid, client = self.enable(0)
        record = json.loads((dest / "profile-1.json").read_text())
        args = record[0]["insert"][0]["config"]["args"]
        code = ("import sys; sys.path.insert(0,sys.argv.pop(1)); "
                "from synapsys_memory.desktop_stdio import main; raise SystemExit(main())")
        command = [sys.executable, "-IB", "-c", code, str(Path(health.__file__).resolve().parents[1]), *args]
        with subprocess.Popen(command, cwd=self.home, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              bufsize=0) as child:
            def rpc(uid, method, **params):
                req = dict(method=method, params=params, jsonrpc="2.0")
                if uid is not None:
                    req["id"] = uid
                child.stdin.write(json.dumps(req).encode() + b"\n")
                if uid is not None:
                    self.assertTrue(select.select([child.stdout], [], [], 6)[0])
                    return json.loads(child.stdout.readline())["result"]
            try:
                rpc(1, "initialize", protocolVersion="2025-06-18")
                rpc(None, "notifications/initialized")
                rpc(2, "tools/list")
                rpc(3, "ping")
                self.assertIsNone(self.snapshot()[0]["last"])
                for n, args, expected in [(4, {"query":"private-value"}, "empty"),
                                          (5, {"query":42}, "error")]:
                    reply = rpc(n, "tools/call", name="memory_recall", arguments=args)
                    self.assertEqual(reply["isError"], expected == "error")
                    event = self.snapshot()[0]["last"]
                    self.assertEqual((event["tool"], event["status"]), ("memory_recall", expected))
                    self.assertNotIn("private-value", str(event))
            finally:
                child.stdin.close()
                try:
                    child.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    child.kill()
                    raise
        self.assertEqual(child.returncode, 0)
        rotated = self.owner._rpc("switch", session=sid, client="harness", rights="read,create",
                                  space="memory-general", project="general", ttl_seconds=3600)
        (dest / "session-1.token").write_text(rotated["token"])
        self.assertIsNone(self.snapshot()[0]["last"])
        self.assertRaises(PermissionError, client.profile)

    def test_disabled_connector_and_bad_marker_cannot_look_healthy(self):
        dest, _, _ = self.enable(1)
        with patch.object(desktop_links, "_entry", side_effect=ProfileError("missing")):
            self.assertEqual(self.snapshot()[1]["state"], "connector")
        (dest / "enabled.json").write_text("{}")
        self.assertEqual(self.snapshot()[1]["state"], "invalid")
        self.assertEqual(len(self.owner._rpc("sessions")), 1)
