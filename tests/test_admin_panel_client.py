"""Owner panel integration tests. Every endpoint, key and record is disposable."""
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import unittest

from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request
from synapsys_memory.cross_query import CrossQueryPolicy
from synapsys_memory.store import MemoryConflictError


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Panel local de Linux")
class PanelClientTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="sym-panel-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db = self.base / "memory.db"
        self.data = self.base / "data.sock"
        self.admin = self.base / "admin.sock"
        self.key = secrets.token_urlsafe(48)
        self.keyfile = self.base / "owner.key"
        self.keyfile.touch(mode=0o600)
        self.keyfile.write_text(self.key + "\n")
        self.broker = BrokerDaemon(self.db, self.data, self.admin, admin_key=self.key,
                                   cross_query_policy=CrossQueryPolicy.owner_approved())
        self.addCleanup(self.broker.stop)
        self.panel = PanelClient(self.db, self.admin, self.keyfile)
        self.addCleanup(self.panel.close)

    def cli(self, project, space="lab"):
        token = admin_request(self.admin, self.key, "grant", session=space + "-" + project,
                              client="chat", space=space, project=project, rights="read,write")["token"]
        return BrokerClient(self.data, token)

    def test_owner_listing_scope_conflicts_and_audited_delete(self):
        self.broker.start()
        self.assertEqual(self.panel.refresh(), "online")
        self.assertEqual(self.panel.projects(), [])
        self.assertFalse(self.db.exists())
        a, b, foreign = self.cli("A"), self.cli("B"), self.cli("A", "other")
        row = a.remember("Encuentro sintético", title="Decisión")["memory"]
        b.remember("sólo B")
        foreign.remember("otro espacio")
        self.assertEqual(self.panel.projects(offset=1, limit=1),
                         [{"space": "lab", "project": "B", "count": 1}])
        self.assertEqual([x["id"] for x in self.panel.memories("lab", "A", query="ENCUENTRO")], [row["id"]])
        self.assertEqual(self.panel.get("lab", "A", row["id"]), row)
        self.assertIsNone(self.panel.get("lab", "B", row["id"]))
        self.assertFalse(self.panel.forget("other", "A", row["id"], 1))
        self.assertFalse(self.panel.forget("lab", "B", row["id"], 1))
        for bad in (None, True, 0, "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.panel.forget("lab", "A", row["id"], bad)
        with self.assertRaises(ValueError):
            admin_request(self.admin, self.key, "panel_forget", uid=row["id"], project="A", space="lab")
        new = a.update(row["id"], body="Contenido revisado", expected_revision=1)
        with self.assertRaises(MemoryConflictError):
            self.panel.forget("lab", "A", row["id"], 1)
        self.assertEqual(self.panel.get("lab", "A", row["id"]), new)
        self.assertTrue(self.panel.forget("lab", "A", row["id"], 2))
        audit = a.audit(row["id"])
        deletion = next(e for e in audit if e["action"] == "delete")
        self.assertEqual((deletion["actor"], deletion["revision"]), ("admin-panel", 2))
        self.assertEqual(len(foreign.list_recent()), 1)
        self.assertEqual(len(b.list_recent()), 1)
        with self.assertRaises(PermissionError):
            b.forget(row["id"], expected_revision=2)

    def test_admin_queue_digest_and_client_lifecycle(self):
        self.broker.start()
        a, b = self.cli("A"), self.cli("B")
        a.remember("formato JSONL")
        self.assertEqual(self.panel.refresh(), "online")
        rid = b.cross_query_request("A", "formato")["request_id"]
        [request] = self.panel.requests()
        self.assertEqual(request["request_id"], rid)
        review = self.panel.review(rid)
        self.assertEqual(review["query"], "formato")
        for action in ("panel_projects", "panel_memories", "panel_status", "panel_get",
                       "panel_forget", "cross_query_list", "cross_query_show", "cross_query_approve"):
            with self.subTest(action=action), self.assertRaises(PermissionError):
                b._op(action)
        with self.assertRaises(PermissionError):
            self.panel.approve(rid, "0" * 64)
        self.assertEqual(self.panel.approve(rid, review["review_digest"])["state"], "approved")
        self.assertEqual(b.cross_query_collect(rid), {"extracts": ["formato JSONL"]})
        for operation, state in ((self.panel.deny, "denied"), (self.panel.cancel, "cancelled")):
            rid = b.cross_query_request("A", "formato")["request_id"]
            self.assertEqual(operation(rid)["state"], state)
            with self.assertRaises(PermissionError):
                b.cross_query_collect(rid)
        self.panel.close()
        self.assertTrue(b.remember("El broker continúa")["created"])
        self.assertEqual(self.panel.refresh(), "online")

    def test_admin_approves_multi_destinations_with_origin_labels(self):
        self.broker.start()
        a, b = self.cli("A"), self.cli("B")
        a.remember("formato JSONL")
        self.assertEqual(self.panel.refresh(), "online")
        rid = b.cross_query_request_multi("formato")["request_id"]
        review = self.panel.review(rid)
        self.assertEqual("multi", review["kind"])
        # owner-approved: la base dice qué proyectos hay en el espacio.
        self.assertEqual(["A"], review["candidate_projects"])
        approved = self.panel.approve(rid, review["review_digest"], destinations=["A"],
                                      show_origin_labels=True)
        self.assertEqual("approved", approved["state"])
        result = b.cross_query_collect(rid)
        self.assertEqual([{"project": "A", "text": "formato JSONL"}], result["extracts"])

    def test_offline_snapshot_is_read_only_then_recovers(self):
        self.broker.start()
        a = self.cli("A")
        row = a.remember("Naranja")["memory"]
        self.broker.stop()
        self.assertEqual(self.panel.refresh(), "offline")
        self.assertEqual(self.panel.projects()[0]["count"], 1)
        self.assertEqual(self.panel.get("lab", "A", row["id"]), row)
        self.assertEqual(self.panel.memories("lab", "A", query="naranja")[0]["id"], row["id"])
        for call, args in ((self.panel.forget, ("lab", "A", row["id"], 1)),
                           (self.panel.requests, ()), (self.panel.review, ("demo",)),
                           (self.panel.approve, ("demo", "digest")), (self.panel.deny, ("demo",)),
                           (self.panel.cancel, ("demo",))):
            with self.subTest(op=call.__name__), self.assertRaises(PermissionError):
                call(*args)
        self.broker.start()
        self.assertEqual(self.panel.refresh(), "online")
        self.assertTrue(self.panel.forget("lab", "A", row["id"], 1))

    def test_endpoint_and_auth_errors_do_not_degrade_to_offline(self):
        self.broker.start()
        self.cli("A").remember("Dato privado de prueba")
        cases = [
            PanelClient(self.db, self.data, self.keyfile),
            PanelClient(self.db, self.base / "ausente.sock", self.keyfile),
            PanelClient(self.base / "otra.db", self.admin, self.keyfile),
            PanelClient(self.db, self.admin, self.base / "clave-ausente"),
        ]
        for panel in cases:
            self.addCleanup(panel.close)
            self.assertEqual(panel.refresh(), "error")
            with self.assertRaises(PermissionError):
                panel.projects()
        self.keyfile.write_text(secrets.token_urlsafe(60))
        self.assertEqual(self.panel.refresh(), "error")
        self.broker.stop()
        alias = self.base / "alias.sock"
        alias.symlink_to(self.admin)
        self.assertEqual(PanelClient(self.db, alias, self.keyfile).refresh(), "error")
        self.admin.write_text("archivo regular")
        self.admin.chmod(0o600)
        self.assertEqual(self.panel.refresh(), "error")

    def test_unverified_listener_never_receives_admin_key_or_payload(self):
        records = []
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(self.admin))
            self.admin.chmod(0o600)
            listener.listen(1)
            listener.settimeout(3)
            def responder():
                with listener.accept()[0] as peer:
                    peer.settimeout(3)
                    with peer.makefile("rb") as stream:
                        records.append(stream.readline())
                        peer.sendall(b'{"ok":true,"result":"unverified"}\n')
                        records.append(stream.readline())
            thread = threading.Thread(target=responder)
            thread.start()
            self.assertEqual(self.panel.refresh(), "error")
            thread.join(4)
            self.assertFalse(thread.is_alive())
        self.assertEqual(set(json.loads(records[0])), {"panel_hello"})
        self.assertEqual(records[1], b"")
        self.assertNotIn(self.key.encode(), b"".join(records))
