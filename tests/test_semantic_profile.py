"""Semantic profile checks: host reformats must not revoke the link.

Regression tests for the RC15-6 incident where Harness rewrote
cordis.patch.yml (expanded YAML) and the byte-digest check in _maintain
revoked the session and deleted the token. Real edits to other settings
and tampering with the Memory entry must still fail closed.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerDaemon
from synapsys_memory.general import manage_general
from synapsys_memory.profile_edit import (
    ProfileError, canonical_data_digest, has_insert, insert, read, remove_insert,
)

ADDITION = [{"insert": [{"id": "synapsys-memory-stdio", "name": "/usr/bin/true",
                         "config": {"transport": "stdio", "serverName": "synapsys_memory",
                                    "command": "/usr/bin/true", "args": ["serve"]}}]}]
RAW = b"# old\n- id: client\n  config:\n    on: !!js \"some.code()\"\n"


def expand_entry(raw, addition):
    """Expand the compact inserted entry into block YAML, as Harness does."""
    lines = raw.decode().splitlines(keepends=True)
    idx = next(i for i in range(len(lines) - 1, -1, -1) if lines[i].strip())
    assert lines[idx].startswith("- {") and "synapsys-memory-stdio" in lines[idx]
    dumped = yaml.safe_dump(addition[0], sort_keys=False, default_flow_style=False,
                            width=10 ** 6).splitlines()
    # PyYAML writes sequences flush with their key; indent them so the
    # expanded entry stays a single top-level mapping.
    expanded = ["- " + dumped[0] + "\n"] + ["  " + line + "\n" for line in dumped[1:]]
    return ("".join(lines[:idx]) + "".join(expanded) + "".join(lines[idx + 1:])).encode()


class SemanticHelpers(unittest.TestCase):
    def test_has_insert_tolerates_expanded_yaml_and_remove_restores_bytes(self):
        inserted = insert(RAW, "harness", ADDITION)
        expanded = expand_entry(inserted, ADDITION)
        self.assertNotEqual(expanded, inserted)
        self.assertTrue(has_insert(expanded, ADDITION, cordis=True))
        self.assertEqual(remove_insert(expanded, ADDITION, cordis=True), RAW)

    def test_tampered_entry_is_detected(self):
        expanded = expand_entry(insert(RAW, "harness", ADDITION), ADDITION)
        tampered = expanded.replace(b"/usr/bin/true", b"/usr/bin/false", 1)
        self.assertFalse(has_insert(tampered, ADDITION, cordis=True))
        self.assertRaises(ProfileError, remove_insert, tampered, ADDITION, cordis=True)

    def test_missing_entry_is_detected(self):
        self.assertFalse(has_insert(RAW, ADDITION, cordis=True))
        self.assertRaises(ProfileError, remove_insert, RAW, ADDITION, cordis=True)

    def test_remove_insert_preserves_settings_after_the_entry(self):
        inserted = insert(RAW, "harness", ADDITION) + b"- id: later\n"
        self.assertEqual(remove_insert(inserted, ADDITION, cordis=True),
                         RAW + b"- id: later\n")

    def test_canonical_digest_ignores_order_and_whitespace(self):
        a = b"- id: x\n  a: 1\n  b: two\n"
        b = b"- b: two\n  a: 1\n  id: x\n"
        self.assertEqual(canonical_data_digest(a, cordis=True),
                         canonical_data_digest(b, cordis=True))
        self.assertNotEqual(canonical_data_digest(a, cordis=True),
                            canonical_data_digest(a.replace(b"a: 1", b"a: 2"), cordis=True))


class SemanticMaintain(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "XDG_CONFIG_HOME": "",
            "DSH_HOME": "", "HERMES_HOME": "", "OPENCODE_CONFIG": "", "OPENCODE_CONFIG_DIR": ""}))
        self.enterContext(patch("synapsys_memory.desktop_links._entry", return_value=Path("/usr/bin/true")))
        self.path = self.home / ".dsh/profiles/web/cordis.patch.yml"
        self.path.parent.mkdir(mode=0o700, parents=True)
        for parent in self.path.parents:
            if parent == self.home:
                break
            parent.chmod(0o700)
        self.path.write_bytes(RAW)
        self.path.chmod(0o600)
        self.db, self.data, self.admin, self.key = [self.home / n for n in
                                                    ("db", "data.sock", "admin.sock", "key")]
        self.key.write_text("x" * 64)
        self.key.chmod(0o600)
        self.owner = PanelClient(self.db, self.admin, self.key)
        self.addCleanup(self.owner.close)
        self.enterContext(BrokerDaemon(self.db, self.data, self.admin, admin_key=self.key.read_text()))

    def enable(self):
        return manage_general(self.owner, "on", manage_general(self.owner, "scan")[0])[0]

    def reformat(self, active):
        dest = self.home / ".db.general-links" / active["identifier"]
        addition = json.loads((dest / "profile-1.json").read_text())
        self.path.write_bytes(expand_entry(read(self.path), addition))

    def test_maintain_tolerates_reformatted_profile(self):
        active = self.enable()
        self.reformat(active)
        manage_general(self.owner, "maintain")
        self.assertTrue(manage_general(self.owner, "scan")[0]["active"])
        self.assertEqual(len(self.owner._rpc("sessions")), 1)

    def test_maintain_revokes_when_other_setting_changes(self):
        self.enable()
        self.path.write_bytes(read(self.path).replace(b"- id: client", b"- id: changed"))
        manage_general(self.owner, "maintain")
        self.assertFalse(manage_general(self.owner, "scan")[0]["active"])
        self.assertEqual(self.owner._rpc("sessions"), [])

    def test_maintain_revokes_when_entry_is_tampered(self):
        self.enable()
        self.path.write_bytes(read(self.path).replace(b"/usr/bin/true", b"/usr/bin/false"))
        manage_general(self.owner, "maintain")
        self.assertEqual(self.owner._rpc("sessions"), [])

    def test_off_removes_entry_after_reformat_and_restores_profile(self):
        active = self.enable()
        self.reformat(active)
        manage_general(self.owner, "off", active)
        self.assertEqual(self.path.read_bytes(), RAW)
        self.assertEqual(self.owner._rpc("sessions"), [])


if __name__ == "__main__":
    unittest.main()
