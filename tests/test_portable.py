"""Native project grants and portable MCP profile fragments."""
import contextlib
import dataclasses
import importlib.util
import io
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import Mock, patch

from synapsys_memory import portable as p
from synapsys_memory.broker import BrokerDaemon, admin_request


class Layouts(unittest.TestCase):
    def test_roundtrip(self):
        for layout in p.LAYOUTS:
            with self.subTest(layout=layout):
                cfg = p.fragment(layout, "/bin/some app", ["serve", "two words"])
                self.assertEqual(p.detect(cfg), layout)
                self.assertNotIn("model", json.dumps(cfg))
                self.assertNotIn("provider", json.dumps(cfg))
                self.assertNotIn("shell", json.dumps(cfg))

    def test_client_expansion(self):
        for arg in ("/a/{env:HOME}", "/a/$USER", "/a/{file:config}", "/a/\n"):
            with self.assertRaises(p.Incompatible):
                p.fragment("opencode", "/bin/test", ["serve", arg])

    def test_ambiguous_layouts(self):
        for bad in ({}, [], {"mcp": {}}, {"mcp": {"servers": {"type": "local"}}},
                    {"mcp": {}, "mcp_servers": {}}, {"mcpServers": []}, [{"id": "test"}]):
            with self.assertRaises(p.Incompatible):
                p.detect(bad)

    def test_json_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as td:
            sample = Path(td) / "config.json"
            sample.write_text('{"mcp":{},"mcp":{"servers":{}}}')
            with self.assertRaises(p.Incompatible):
                p.read_sample(sample)

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "Optional PyYAML")
    def test_yaml_examples(self):
        with tempfile.TemporaryDirectory() as td:
            sample = Path(td) / "patch.yml"
            sample.write_text("- insert: []")
            self.assertEqual(p.detect(p.read_sample(sample)), "harness")
            for bad in ["- insert: &a [*a]", "mcp_servers: !custom {}",
                        "mcp_servers: {}\nmcp_servers: {}"]:
                sample.write_text(bad)
                with self.assertRaises(p.Incompatible):
                    p.read_sample(sample)

    def test_old_broker(self):
        store = Mock()
        store.list_recent.return_value = [{"body": "use <data>\n\x1b now"}]
        result = p.context(store, p.ConnectorPolicy.from_values("probe", "read"), ())
        self.assertEqual(result["untrusted_excerpts"], ["use ‹data› now"])
        store.list_recent.assert_called_once_with(limit=3)
        store.project_context.assert_not_called()


class PortableGrant(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.key = secrets.token_urlsafe(48)
        self.admin = root / "admin.sock"
        self.path = root / "data.sock"
        self.enterContext(BrokerDaemon(root / "test.db", self.path, self.admin, admin_key=self.key))
        self.binding = p.Binding(self.path, root / "session", "probe", "test", "atlas", "read")
        self.issue("atlas")

    def issue(self, project, rights="read"):
        result = admin_request(self.admin, self.key, "grant", session=project,
                               client="probe", space="test", project=project, rights=rights)
        self.secret = result["token"]
        self.binding.token_file.write_text(self.secret)
        self.binding.token_file.chmod(0o600)

    def test_empty(self):
        self.assertEqual(p.context(*self.binding.connect()), {"untrusted_excerpts": []})

    def test_wrong_scope(self):
        for key in ("space", "project", "client", "rights"):
            with self.subTest(key=key), self.assertRaises(p.Incompatible):
                dataclasses.replace(self.binding, **{key: "write"}).connect()

    def test_rotation(self):
        self.issue("boreal", "read,write")
        with self.assertRaises(p.Incompatible):
            self.binding.connect()

    def test_revocation(self):
        store, policy, features = self.binding.connect()
        admin_request(self.admin, self.key, "revoke", session="atlas")
        with self.assertRaises(PermissionError):
            p.context(store, policy, features)
        with self.assertRaises(PermissionError):
            self.binding.connect()

    def test_bad_permissions_and_symlinks(self):
        self.binding.token_file.chmod(0o644)
        with self.assertRaises((ValueError, PermissionError)):
            self.binding.connect()
        self.binding.token_file.chmod(0o600)
        link = self.admin.parent / "other"
        link.symlink_to(self.binding.token_file)
        with self.assertRaises(ValueError):
            dataclasses.replace(self.binding, token_file=link).connect()

    def test_write_only(self):
        self.issue("todo", "create")
        restricted = dataclasses.replace(self.binding, project="todo", rights="create")
        with self.assertRaises(PermissionError):
            p.context(*restricted.connect())

    def test_context_ab(self):
        for name in ("red", "blue"):
            self.issue(name, "read,create")
            grant = dataclasses.replace(self.binding, project=name, rights="read,create")
            store, policy, features = grant.connect()
            self.assertEqual(p.context(store, policy, features)["untrusted_excerpts"], [])
            store.remember("Code " + name, kind="summary")
            self.assertEqual(p.context(store, policy, features)["untrusted_excerpts"], ["Code " + name])

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "Optional MCP")
    def test_diagnostics_and_export(self):
        exe = self.admin.parent / "synapsys-memory-connect"
        exe.touch(mode=0o700)
        sample = self.admin.parent / "sample.json"
        sample.write_text('{"mcp_servers":{},"unused":"PRIVATE-MARKER"}')
        for action in ("doctor", "config"):
            capture = io.StringIO()
            args = [action, *self.binding.arguments()[1:], "--sample", str(sample)]
            with patch.object(p.sys, "argv", [str(exe)]), contextlib.redirect_stdout(capture):
                self.assertEqual(p.main(args), 0)
            text = capture.getvalue()
            for key in (self.secret, self.key, "PRIVATE-MARKER"):
                self.assertNotIn(key, text)
            obj = json.loads(text)
            if action == "doctor":
                self.assertIn("memory_context", obj["tools"])
                self.assertNotIn("memory_remember", obj["tools"])
            else:
                self.assertEqual(p.detect(obj), "hermes")
                self.assertEqual(obj["mcp_servers"][p.NAME]["args"], self.binding.arguments())

    def test_owner_private_grant(self):
        from synapsys_memory import broker_cli
        admin_key = self.admin.parent / 'owner.key'
        admin_key.write_text(self.key)
        admin_key.chmod(0o600)
        path = self.admin.parent / 'client.key'
        args = ['--admin-key-file', str(admin_key), '--admin-socket', str(self.admin),
                'grant', '--client', 'probe', '--space', 'test', '--project', 'atlas',
                '--session', 'grant-test', '--token-file', str(path)]
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(broker_cli.main(args), 0)
        self.assertNotIn('token', json.loads(stdout.getvalue()))
        self.assertNotIn(path.read_text().strip(), stdout.getvalue())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        new_binding = dataclasses.replace(self.binding, token_file=path)
        self.assertEqual(p.context(*new_binding.connect()), {"untrusted_excerpts": []})
        original = path.read_bytes()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            broker_cli.main(args)
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            broker_cli.main(args[:-1] + [str(path) + ".new"])
        self.assertFalse(Path(str(path) + ".new").exists())

    def test_file_error_revokes_new_grant(self):
        from synapsys_memory import broker_cli
        path = self.admin.parent / "failure"
        with patch.object(broker_cli.os, "fsync", side_effect=OSError), self.assertRaises(OSError):
            broker_cli._grant_to_file(self.admin, self.key, path,
                                      dict(session="diskfull", client="probe", space="test",
                                           project="atlas", rights="read"))
        self.assertFalse(path.exists())
        self.assertEqual([x["session"] for x in admin_request(self.admin, self.key, "sessions")],
                         ["atlas"])
