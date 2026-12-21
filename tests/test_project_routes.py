"""One-shot linked reads and owner-selected note destinations, without a model."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import approvals
from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerClient, BrokerDaemon
from synapsys_memory.cross_query import CrossQueryPolicy
from synapsys_memory.desktop_links import _paths
from synapsys_memory.desktop_stdio import catalog, verified_scope
from synapsys_memory.portable import Binding
from synapsys_memory.profile_edit import ProfileError
from synapsys_memory.store import MemoryStore


class Routes(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db, data, admin, key = [self.home / x for x in ("db", "data.sock", "admin.sock", "key")]
        key.write_text("z" * 60)
        key.chmod(0o600)
        self.daemon = self.enterContext(BrokerDaemon(db, data, admin, admin_key=key.read_text(),
                            cross_query_policy=CrossQueryPolicy.owner_approved()))
        self.panel = PanelClient(db, admin, key)
        self.addCleanup(self.panel.close)
        self.assertEqual(self.panel.refresh(), "online")
        self.rpc = self.panel._rpc
        self.clients = {}
        for project in ("atlas", "boreal", "extra"):
            g = self.rpc("grant", session=project, client="hermes", space="demo",
                         project=project, rights="read", ttl_seconds=300)
            self.clients[project] = BrokerClient(data, g["token"])
            with MemoryStore(db, space="demo", project=project) as store:
                store.remember("marcador " + project)
        self.a, self.b = self.clients["atlas"], self.clients["boreal"]
        for a,b in (("atlas", "boreal"), ("boreal", "atlas")):
            self.rpc("review_link", session=a, target_session=b, routing=True)

    def send(self, client, op="choose_note", dest="", text="Nota compartida"):
        return client._op("propose", destination=dest, operation=op, text=text)["request_id"]

    def decide(self, rid, accepted=True, dest=None):
        view = self.panel.review_next()
        self.assertEqual(view["request_id"], rid)
        self.panel.review_decide(rid, view["review_key"], accepted, dest)

    def poll(self, client, rid):
        return client._op("proposal_poll", request_id=rid)

    def test_interleaved_choices_bound_to_each_session(self):
        one = self.send(self.a, text="Origen naranja")
        two = self.send(self.b, text="Origen cereza")
        self.assertRaises(PermissionError, self.poll, self.b, one)
        self.assertRaises(PermissionError, self.decide, one)
        self.assertRaises(PermissionError, self.decide, one, True, "extra")
        self.decide(one, True, "boreal")
        self.decide(two, True, "atlas")
        self.assertFalse(self.a.recall("cereza"))
        self.assertEqual(self.poll(self.b, two)["project"], "atlas")
        self.assertEqual(self.poll(self.a, one)["project"], "boreal")
        self.assertTrue(self.a.recall("cereza"))
        self.assertFalse(self.a.recall("naranja"))
        self.assertTrue(self.b.recall("naranja"))
        self.assertFalse(self.b.recall("cereza"))
        self.assertRaises(PermissionError, self.poll, self.a, one)

    def test_current_project_requires_selection_and_cannot_retarget_fixed_note(self):
        rid = self.send(self.a)
        self.decide(rid, True, "atlas")
        self.assertEqual(self.poll(self.a, rid)["project"], "atlas")
        rid = self.send(self.a, "note", "boreal")
        self.assertRaises(PermissionError, self.decide, rid, True, "atlas")
        self.decide(rid, False)
        self.assertEqual(self.poll(self.a, rid), {"state":"cancelled"})
        self.assertFalse(self.b.recall("compartida"))

    def test_cancel_or_expire_reads_nothing(self):
        with patch.object(approvals, "read_approved_bodies") as search:
            rid = self.send(self.a, "linked_read", "boreal", "marcador")
            self.assertEqual(self.poll(self.a, rid), {"state":"pending"})
            self.decide(rid, False)
            self.assertEqual(self.poll(self.a, rid), {"state":"cancelled"})
            with patch.object(approvals, "TTL", -1):
                rid = self.send(self.a, "linked_read", "boreal", "marcador")
            self.assertRaises(PermissionError, self.poll, self.a, rid)
            self.assertIsNone(self.panel.review_next())
            search.assert_not_called()

    def test_read_only_other_project_once(self):
        self.assertRaises(PermissionError, self.send, self.a, "linked_read", "extra", "marcador")
        rid = self.send(self.a, "linked_read", "boreal", "marcador")
        self.decide(rid)
        result = self.poll(self.a, rid)
        self.assertEqual(result, {"state":"read", "source_project":"boreal",
                                  "extracts":["marcador boreal"]})
        self.assertRaises(PermissionError, self.poll, self.a, rid)
        self.assertFalse(self.a.recall("boreal"))

    def test_policy_rechecked_on_delivery(self):
        rid = self.send(self.a, "linked_read", "boreal", "marcador")
        self.decide(rid)
        self.daemon._cross.policy = CrossQueryPolicy.disabled()
        self.assertRaises(PermissionError, self.poll, self.a, rid)
        self.assertNotIn("memory_linked_recall", catalog(self.a.profile()["features"]))
        self.assertRaises(PermissionError, self.send, self.a, "linked_read", "boreal", "marcador")

    def test_revoke_after_selection_prevents_write(self):
        rid = self.send(self.a)
        self.decide(rid, True, "atlas")
        self.rpc("revoke", session="boreal")
        self.assertRaises(PermissionError, self.poll, self.a, rid)
        self.assertFalse(self.a.recall("compartida"))
        self.assertNotIn("linked_project", self.a.profile())

    def test_legacy_pair_or_single_has_no_new_rights(self):
        self.rpc("review_unlink", session="atlas")
        self.rpc("review_link", session="atlas", target_session="boreal")
        for client in (self.a, self.clients["extra"]):
            self.assertNotIn("memory_project_note", catalog(client.profile()["features"]))
            self.assertRaises(PermissionError, self.send, client)
            self.assertRaises(PermissionError, self.send, client, "linked_read", "boreal", "marcador")

    def test_authorized_scope_and_reserved_general_space(self):
        binding = Binding(self.panel.data_socket, self.home/"unused", "hermes", "demo", "atlas", "read")
        scope = verified_scope(self.a, binding)
        self.assertEqual(scope["linked_project"], "boreal")
        self.assertEqual(scope["project"], "atlas")
        self.assertRaises(PermissionError, verified_scope, self.b, binding)
        self.assertRaises(PermissionError, self.a._op, "context", project="boreal")
        self.assertRaises(PermissionError, self.a.remember, "no")
        opts = dict(layout="hermes", profiles=["profile"], projects=["general"], space="memory-general",
                    folders=[""], ttl=1800)
        self.assertRaises(ProfileError, _paths, opts, self.home)
