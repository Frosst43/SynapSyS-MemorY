"""One-shot broker decisions with two real temporary sessions."""
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request
from synapsys_memory.store import MemoryStore, MemoryConflictError
from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.pair import pair


class Approvals(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "target"
        self.folder.mkdir(mode=0o700)
        self.file = self.folder / "plan.txt"
        self.file.write_text("one\ntwo\n")
        self.file.chmod(0o600)
        self.db = self.root / "temp.db"
        self.key = secrets.token_hex(32)
        self.keyfile = self.root / "key"
        self.keyfile.write_text(self.key)
        self.keyfile.chmod(0o600)
        self.admin = self.root / "admin.sock"
        self.data = self.root / "data.sock"
        self.broker = self.enterContext(BrokerDaemon(self.db, self.data, self.admin, admin_key=self.key))
        self.a, self.b = self.issue("a"), self.issue("b")
        self.owner("review_link", session="a", target_session="b", folder=str(self.folder))

    def owner(self, op, **args):
        return admin_request(self.admin, self.key, op, **args)

    def issue(self, name, space="demo", rights="read"):
        grant = self.owner("grant", session=name, client="client", space=space,
                           project=name, rights=rights)
        return BrokerClient(self.data, grant["token"])

    def submit(self, op="note", **kw):
        if not kw:
            kw = dict(text="One note")
        result = self.a._op("propose", operation=op, destination="b", **kw)
        self.assertNotIn("review_key", result)
        self.view = self.owner("review_next")
        self.assertEqual(self.view["request_id"], result["request_id"])
        self.req = dict(request_id=result["request_id"])
        self.assertEqual(self.poll(), {"state":"pending"})

    def decide(self, accept=True):
        return self.owner("review_decide", **self.req, review_key=self.view["review_key"], accept=accept)

    def poll(self):
        return self.a._op("proposal_poll", **self.req)

    def test_create_once(self):
        self.submit()
        self.assertEqual(self.b.list_recent(), [])
        self.decide()
        with self.assertRaises(PermissionError):
            self.decide()
        self.assertEqual(self.b.list_recent(), [])
        self.assertEqual(self.poll()["state"], "created")
        with self.assertRaises(PermissionError):
            self.poll()
        self.assertEqual([x["body"] for x in self.b.list_recent()], ["One note"])
        self.assertFalse(self.a.list_recent())
        with self.assertRaises(PermissionError):
            self.a.remember("unconfirmed")

    def test_denial_and_client_cancellation(self):
        self.submit()
        self.decide(False)
        self.assertEqual(self.poll()["state"], "cancelled")
        self.submit()
        self.decide()
        self.a._op("proposal_cancel", **self.req)
        with self.assertRaises(PermissionError):
            self.poll()
        self.assertEqual(self.b.list_recent(), [])

    def test_wrong_owner_and_scope(self):
        self.submit()
        for call in (lambda: self.owner("review_decide", **self.req, review_key="x", accept=True),
                     lambda: self.b._op("proposal_poll", **self.req),
                     lambda: self.a._op("review_decide", **self.req, accept=True),
                     lambda: self.a._op("propose", destination="b", operation="note", text="other"),
                     lambda: self.decide(1)):
            with self.assertRaises(PermissionError):
                call()
        self.assertEqual(self.poll()["state"], "pending")

    def test_expiry(self):
        self.submit()
        self.decide()
        self.broker._reviews.pending["a"].deadline = 0
        with self.assertRaises(PermissionError):
            self.poll()
        self.assertFalse(self.b.list_recent())

    def test_revoke_reissue(self):
        self.submit()
        self.decide()
        self.owner("revoke", session="b")
        self.b = self.issue("b")
        with self.assertRaises(PermissionError):
            self.poll()
        self.assertFalse(self.b.list_recent())
        self.assertNotIn("owner-review-v1", self.a.profile()["features"])

    def test_source_switch(self):
        self.submit()
        self.owner("switch", session="a", client="client", space="demo", project="c", rights="read")
        self.assertIsNone(self.owner("review_next"))
        with self.assertRaises(PermissionError):
            self.decide()

    def test_unlink(self):
        self.submit()
        self.decide()
        self.owner("review_unlink", session="a")
        with self.assertRaises(PermissionError):
            self.poll()
        self.assertFalse(self.b.list_recent())

    def test_file_denied_changed_and_applied(self):
        self.submit("edit", filename="plan.txt", text="after")
        self.decide(False)
        self.assertEqual(self.poll()["state"], "cancelled")
        self.assertEqual(self.file.read_text(), "one\ntwo\n")
        self.submit("edit", filename="plan.txt", text="after")
        self.decide()
        self.file.write_text("outside")
        with self.assertRaises(PermissionError):
            self.poll()
        self.assertEqual(self.file.read_text(), "outside")
        self.submit("edit", filename="plan.txt", text="after")
        self.decide()
        self.assertEqual(self.poll()["state"], "edited")
        self.assertEqual(self.file.read_text(), "after")

    def test_paths_and_commands(self):
        (self.folder/"link.txt").symlink_to(self.file)
        for name in ("../plan.txt", "/etc/passwd", "link.txt", "a;ls.txt", "script.py", ".env"):
            with self.assertRaises((PermissionError, ValueError, RuntimeError)):
                self.submit("edit", filename=name, text="new")
        with self.assertRaises(PermissionError):
            self.submit("shell", text="echo nope")
        with self.assertRaises(ValueError):
            self.a._op("propose", operation="count_lines", destination="b",
                       filename="plan.txt", argv=["other"])
        self.assertIsNone(self.owner("review_next"))

    def test_count(self):
        with patch("synapsys_memory.approvals.subprocess.run") as child:
            self.submit("count_lines", filename="plan.txt")
            self.decide(False)
            self.poll()
            child.assert_not_called()
        self.submit("count_lines", filename="plan.txt")
        self.decide()
        self.assertEqual(self.poll(), {"state":"counted","lines":2})
        self.assertEqual(self.file.read_text(), "one\ntwo\n")

    def test_record_revision(self):
        with MemoryStore(self.db, space="demo", project="b") as store:
            uid = store.remember("initial")["memory"]["id"]
            self.submit("update", memory_id=uid, text="new")
            self.decide()
            store.update(uid, body="other", expected_revision=1)
            with self.assertRaises(MemoryConflictError):
                self.poll()
            self.assertEqual(store.get(uid)["body"], "other")
            self.submit("update", memory_id=uid, text="new")
            self.decide()
            self.assertEqual(self.poll()["state"], "updated")
            self.assertEqual(store.get(uid)["body"], "new")

    def test_link_permissions(self):
        self.issue("c", space="elsewhere")
        self.issue("d", rights="read,write")
        for target in ("b","c","d"):
            with self.assertRaises(PermissionError):
                self.owner("review_link", session="b", target_session=target)
        with self.assertRaises(PermissionError):
            self.a._op("propose", destination="c", operation="note", text="no")

    def test_pair(self):
        owner = PanelClient(self.db,self.admin,self.keyfile)
        for layout in ("harness", "hermes", "opencode"):
            path = self.root / layout
            records = pair(owner, Path("/usr/bin/python3"), path, layout, "demo",
                           ("atlas","boreal"), (None,self.folder), 900)
            for i, record in enumerate(records,1):
                token = path / f"session-{i}.token"
                self.assertEqual(token.stat().st_mode & 0o777, 0o600)
                self.assertNotIn(token.read_text().strip(), Path(record["config"]).read_text())
                client = BrokerClient(self.data, token.read_text().strip())
                self.assertIn("owner-review-v1", client.profile()["features"])
            with self.assertRaises(FileExistsError):
                pair(owner, Path("/usr/bin/python3"), path, layout, "demo",
                     ("atlas","boreal"), (None,self.folder), 900)
