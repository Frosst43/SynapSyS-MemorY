"""Regression coverage for policy identities, queue cost and search deadlines."""

import secrets
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request
from synapsys_memory.cross_query import CrossQueryPolicy, PROTECTED_ROOTS
from synapsys_memory.store import MemoryStore, read_approved_bodies


class CrossQueryInvariants(unittest.TestCase):
    def test_reserved_projects_have_one_canonical_spelling(self):
        for root in PROTECTED_ROOTS:
            with self.subTest(root=root):
                projects = [{"space": "lab", "project": root, "root": root}]
                data = {"version": 1, "projects": projects, "allow": []}
                CrossQueryPolicy.from_dict(data)
                projects.append({"space": "lab", "project": root.lower(), "root": root})
                with self.assertRaises(ValueError):
                    CrossQueryPolicy.from_dict(data)

    def test_embedded_policy_validates_and_freezes_the_same_registry(self):
        roots = {("lab", "A"): "fixture", ("lab", "B"): "fixture", ("lab", "C"): "other"}
        wrong_pairs = [{("lab", "B", "C")}, {("lab", "B", "unknown")}, {("lab", "B", "B")}]
        for pairs in wrong_pairs:
            with self.subTest(pairs=pairs), self.assertRaises(ValueError):
                CrossQueryPolicy(roots, pairs)
        pairs = {("lab", "B", "A")}
        policy = CrossQueryPolicy(roots, pairs)
        roots["lab", "B"] = "other"
        pairs.clear()
        self.assertTrue(policy.allows("lab", "B", "A"))
        self.assertFalse(policy.allows("lab", "B", "C"))

    def test_ordinary_operations_never_sweep_the_authorization_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data, admin = root / "data.sock", root / "admin.sock"
            policy = CrossQueryPolicy({("lab", "B"): "fixture", ("lab", "A"): "fixture"},
                                      {("lab", "B", "A")})
            key = secrets.token_urlsafe(48)
            with BrokerDaemon(root / "test.db", data, admin, admin_key=key,
                              cross_query_policy=policy) as broker:
                options = {"project": "B", "space": "lab", "client": "test", "rights": "read"}
                live = BrokerClient(data, admin_request(admin, key, "grant", session="one",
                                                        **options)["token"])
                retired = BrokerClient(data, admin_request(admin, key, "grant", session="two",
                                                           **options)["token"])
                admin_request(admin, key, "revoke", session="two")
                with patch.object(broker._cross, "prune", wraps=broker._cross.prune) as prune:
                    self.assertEqual("B", live.profile()["project"])
                    with self.assertRaises(PermissionError):
                        retired.profile()
                    prune.assert_not_called()
                    self.assertEqual("pending", live.cross_query_request("A", "formato")["state"])
                    prune.assert_called_once()
                with patch("synapsys_memory.broker.time") as clock:
                    clock.monotonic.side_effect = time.monotonic
                    clock.time.return_value = time.time() + 2000
                    with self.assertRaises(PermissionError):
                        live.profile()
                # Returning the wall clock to its previous setting must not
                # resurrect the expired session or its pending request.
                with self.assertRaises(PermissionError):
                    live.profile()
                self.assertEqual([], admin_request(admin, key, "cross_query_list"))

    def test_source_record_that_expires_during_search_is_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            with MemoryStore(path, space="lab", project="A") as store:
                expires = store.remember("marcador temporal", ttl_days=1)["memory"]["expires_ms"]
                store.remember("marcador estable")
            with patch("synapsys_memory.store._now_ms", side_effect=[expires - 1, expires]):
                self.assertEqual(["marcador estable"], read_approved_bodies(
                    path, space="lab", project="A", query="marcador", limit=2))

    def test_search_discards_late_sql_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            with MemoryStore(path, space="lab", project="A") as store:
                store.remember("marcador local")
            with patch("synapsys_memory.store.time") as clock:
                clock.time.side_effect = time.time
                first_tick = iter([1.0])
                clock.monotonic.side_effect = lambda: next(first_tick, 4.0)
                with self.assertRaises((TimeoutError, sqlite3.OperationalError)) as caught:
                    read_approved_bodies(path, space="lab", project="A", query="marcador", limit=1)
                if isinstance(caught.exception, sqlite3.OperationalError):
                    self.assertEqual(sqlite3.SQLITE_INTERRUPT, caught.exception.sqlite_errorcode)
