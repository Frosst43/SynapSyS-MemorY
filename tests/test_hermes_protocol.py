import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory.broker import BrokerDaemon, BrokerError
from synapsys_memory.cross_query import CrossQueryPolicy
from synapsys_memory.hermes_protocol import REQUIRED_FEATURES, require_broker


class HermesProtocolTests(unittest.TestCase):
    def test_requires_each_isolation_feature_and_major_version(self):
        features = list(REQUIRED_FEATURES)
        valid = dict(protocol=1, instance="a" * 32, features=features, cross_query_mode="owner-approved")
        for invalid in [None, {"protocol": True}, dict(valid, protocol=2),
                        dict(valid, protocol=True), dict(valid, features="project-grants"),
                        dict(valid, cross_query_mode="registered"), dict(valid, instance=""),
                        *(dict(valid, features=[x for x in features if x != missing])
                          for missing in features)]:
            with self.subTest(reply=invalid), patch(
                "synapsys_memory.hermes_protocol.owner_rpc", return_value=invalid
            ), self.assertRaises(BrokerError):
                require_broker(None, None, None)
        with patch("synapsys_memory.hermes_protocol.owner_rpc",
                   return_value=dict(valid, features=features + ["future"], future=42)):
            require_broker(None, None, None)

    @unittest.skipUnless(hasattr(os, "geteuid"), "Linux broker")
    def test_authenticates_the_configured_database_before_negotiating(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root / "owner.key"
            key.touch(mode=0o600)
            key.write_text("x" * 64)
            db, data, admin = (root / name for name in ("db", "data.sock", "admin.sock"))
            broker = BrokerDaemon(db, data, admin, admin_key=key.read_text(),
                                  cross_query_policy=CrossQueryPolicy.owner_approved())
            broker.start()
            try:
                instance = require_broker(db, admin, key)
                broker.stop()
                broker.start()
                self.assertNotEqual(instance, require_broker(db, admin, key))
                with self.assertRaises(PermissionError):
                    require_broker(root / "different.db", admin, key)
            finally:
                broker.stop()
