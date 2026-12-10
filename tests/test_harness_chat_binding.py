"""Owner-authorized late binding of a Harness chat, including live revocation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from synapsys_memory import harness


class ChatBindingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.registry = base / "owner" / "registry.json"
        self.origin = base / "General"
        self.origin.mkdir()
        self.target = base / "Proyecto ágil"
        self.target.mkdir()
        self.run_owner("init", "--socket", str(base / "data"), "--admin-socket", str(base / "admin"),
                       "--admin-key-file", str(base / "key"))
        self.enroll(self.target, "primero")

    def run_owner(self, op, *args):
        return harness.main([op, "--registry", str(self.registry), *map(str, args)])

    def enroll(self, target, name):
        return self.run_owner("register", "--workspace", target, "--space", "lab", "--project", name)

    def bind(self, session, target):
        return self.run_owner("bind-chat", "--session", session, "--workspace", self.origin,
                              "--project-workspace", target)

    def probe(self, session, folder=None):
        return self.run_owner("probe", "--workspace", folder or self.origin, "--session", session)

    def test_only_selected_chat_acquires_the_enrolled_project(self):
        self.assertEqual(self.probe("one"), 3)
        self.assertEqual(self.bind("one", self.target), 0)
        self.assertEqual(self.bind("one", self.target), 0)
        self.assertEqual(self.probe("one"), 0)
        self.assertEqual(self.probe("two"), 3)
        self.assertEqual(self.run_owner("probe", "--workspace", self.origin), 3)
        data = harness.load(self.registry)
        target = harness.project_for_chat(self.registry, data, str(self.origin), "one")
        self.assertEqual((target, data["projects"][target]["rights"]), (str(self.target), "read"))
        self.assertEqual(self.probe("one", self.target), 4)
        other = self.target.parent / "Otro"
        other.mkdir()
        self.enroll(other, "segundo")
        self.assertEqual(self.bind("one", other), 2)
        self.assertEqual(self.enroll(self.origin, "tercero"), 2)
        # Replacing the chat's source directory invalidates the signed pair.
        self.origin.rename(self.origin.with_name("anteriores"))
        self.origin.mkdir()
        self.assertEqual(self.probe("one"), 4)

    def test_revoke_only_this_chat_and_keep_history_pinned(self):
        self.bind("one", self.target)
        self.bind("two", self.target)
        client = harness.client_id(self.registry, str(self.target))
        grants = [{"client": client, "session": "harness-" + harness.chat_hint(s) + "-token"} for s in ("one", "two")]
        with patch.object(harness, "admin", side_effect=[grants, None]) as admin:
            self.assertEqual(self.run_owner("unbind-chat", "--workspace", self.origin, "--session", "one"), 0)
        self.assertEqual(admin.call_args.kwargs, {"session": grants[0]["session"]})
        self.assertEqual(self.probe("one"), 4)
        self.assertEqual(self.probe("two"), 0)
        with patch.object(harness, "admin", return_value=[]):
            self.run_owner("unregister", "--workspace", self.target)
        self.enroll(self.target, "reutilizado")
        self.assertEqual(self.probe("two"), 4)
        self.assertEqual(self.bind("two", self.target), 2)

    def test_panel_selection_must_match_the_reviewed_rights(self):
        entry = harness.load(self.registry)["projects"][str(self.target)]
        reviewed = harness.entry_digest(entry)
        with patch.object(harness, "admin", return_value=[]):
            self.run_owner("unregister", "--workspace", self.target)
        self.run_owner("register", "--workspace", self.target, "--space", "lab", "--project", "primero",
                       "--rights", "read,write")
        self.assertEqual(self.run_owner("bind-chat", "--session", "one", "--workspace", self.origin,
                                       "--project-workspace", self.target, "--expected-entry", reviewed), 2)
        self.assertEqual(self.probe("one"), 3)

    def test_direct_chat_stays_with_its_project_after_restart_and_reenrollment(self):
        def pins():
            return list(self.registry.parent.glob("harness-chat-pins-*.sqlite3"))

        def admin(_data, action, **_kwargs):
            return {"token": "synthetic-token"} if action == "grant" else []

        child = Mock()
        child.wait.return_value = child.poll.return_value = 0
        with (patch.object(harness, "admin", side_effect=admin),
              patch.object(harness.subprocess, "Popen", return_value=child),
              patch.object(harness.signal, "signal")):
            self.assertEqual(self.probe("original", self.target), 0)
            self.assertEqual(self.run_owner("serve", "--workspace", self.target), 0)
            self.assertEqual(pins(), [], "a probe or anonymous stdio caller must not create chat pins")
            self.assertEqual(self.run_owner("serve", "--workspace", self.target, "--session", "original"), 0)
            db, = pins()
            self.assertEqual(db.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.enroll(self.target, "primero"), 0)
            self.assertEqual(self.probe("original", self.target), 0)
            self.assertEqual(self.run_owner("unregister", "--workspace", self.target), 0)
            self.assertEqual(self.probe("original", self.target), 4)
            self.assertEqual(self.probe("fresh", self.target), 3)
            self.assertEqual(self.enroll(self.target, "reutilizado"), 0)
            self.assertEqual(self.probe("original", self.target), 4)
            self.assertEqual(self.run_owner("serve", "--workspace", self.target, "--session", "original"), 2)
            self.assertEqual(self.probe("fresh", self.target), 0)
            self.assertEqual(self.bind("original", self.target), 2)

    def test_existing_registry_and_protected_folder_remain_separate(self):
        self.assertNotIn("chats", json.loads(self.registry.read_text()))
        self.assertEqual(self.probe("direct", self.target), 0)
        sub = self.target / "sub"
        sub.mkdir()
        self.assertEqual(self.run_owner("bind-chat", "--workspace", sub, "--session", "nested",
                                       "--project-workspace", self.target), 2)
        self.assertEqual(self.probe("nested", sub), 4)


if __name__ == "__main__":
    unittest.main()
