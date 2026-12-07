"""On-demand requests use synthetic projects and a private, temporary Unix broker."""

import secrets
import tempfile
import unittest
from pathlib import Path

from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request
from synapsys_memory.cross_query import CrossQueryPolicy


class OnDemandQueries(unittest.TestCase):
    def test_owner_mode_is_explicit_and_never_ignores_a_registry(self):
        source, recipient = "SYPcoin", "SynapSyS"
        self.assertFalse(CrossQueryPolicy.disabled().allows("lab", recipient, source))
        registered = CrossQueryPolicy({("lab", source): source, ("lab", recipient): recipient},
                                      frozenset())
        self.assertFalse(registered.allows("lab", recipient, source))
        with self.assertRaises(ValueError):
            CrossQueryPolicy(registered.roots, frozenset(), mode="owner-approved")
        with self.assertRaises(ValueError):
            CrossQueryPolicy({}, frozenset(), mode="unknown")

    def test_each_cross_root_request_needs_its_own_owner_approval(self):
        # These are symbolic reserved names in a new DB with generated credentials.
        source, recipient = "SYPcoin", "SynapSyS"
        query = "formato exportacion"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db, data, admin = root / "fixture.db", root / "data.sock", root / "admin.sock"
            key = secrets.token_urlsafe(48)
            with BrokerDaemon(db, data, admin, admin_key=key,
                              cross_query_policy=CrossQueryPolicy.owner_approved()):
                def owner(action, **kwargs):
                    return admin_request(admin, key, action, **kwargs)

                def client(session, project, space="lab"):
                    access = owner("grant", session=session, space=space, project=project,
                                   client="fixture", rights="read,write")
                    return BrokerClient(data, access["token"])

                b = client("b", recipient)
                other_b = client("b2", recipient)
                rid = b.cross_query_request(source, query, limit=1)["request_id"]
                with self.assertRaises(PermissionError):
                    b.cross_query_collect(rid)
                review = owner("cross_query_show", request_id=rid)
                self.assertEqual(("owner-approved", None, "lab", source, recipient, query, 1),
                                 tuple(review[k] for k in ("policy_mode", "root", "space",
                                       "source_project", "recipient_project", "query", "limit")))
                self.assertFalse(db.exists())
                owner("cross_query_approve", request_id=rid, review_digest=review["review_digest"])
                self.assertFalse(db.exists())
                a = client("a", source)
                expected = "Formato de exportacion acordado: JSONL."
                saved = a.remember(expected)["memory"]
                history = a.audit(saved["id"])
                foreign = client("a-other-space", source, space="other")
                foreign.remember("Formato de exportacion de otro espacio.", importance=5)

                with self.assertRaises(PermissionError):
                    other_b.cross_query_collect(rid)
                self.assertEqual({"extracts": [expected]}, b.cross_query_collect(rid))
                with self.assertRaises(PermissionError):
                    b.cross_query_collect(rid)

                next_id = b.cross_query_request(source, query)["request_id"]
                with self.assertRaises(PermissionError):
                    b.cross_query_collect(next_id)
                owner("cross_query_cancel", request_id=next_id)
                with self.assertRaises(PermissionError):
                    b.cross_query_collect(next_id)
                with self.assertRaises(PermissionError):
                    b.cross_query_request(recipient, query)
                self.assertIsNone(b.get(saved["id"]))
                self.assertEqual(0, b.stats()["count"])
                self.assertEqual(recipient, b.remember("Decision propia de B")["memory"]["project"])
                self.assertEqual(saved, a.get(saved["id"]))
                self.assertEqual(history, a.audit(saved["id"]))
