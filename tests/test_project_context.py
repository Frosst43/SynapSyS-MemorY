"""Project handoff, scoped broker authorization and MCP capability negotiation."""

import asyncio
from importlib.util import find_spec
from pathlib import Path
import secrets
import socket
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import mcp_server
from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request, request
from synapsys_memory.policy import ConnectorPolicy
from synapsys_memory.store import MemoryConflictError


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED") or hasattr(socket.socket, "getpeereid"),
                     "Unix broker requires kernel peer credentials")
class ProjectContextBrokerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="symem-context-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.data = root / "data.sock"
        self.admin = root / "admin.sock"
        self.key = secrets.token_urlsafe(48)
        broker = BrokerDaemon(root / "memory.db", self.data, self.admin, admin_key=self.key)
        broker.start()
        self.addCleanup(broker.stop)

    def token(self, session, project, rights):
        return admin_request(self.admin, self.key, "grant", session=session, client="harness",
                             space="lab", project=project, rights=rights)["token"]

    @unittest.skipUnless(find_spec("mcp"), "Optional MCP SDK unavailable")
    def test_legacy_update_preserves_title_without_overwriting_a_concurrent_edit(self):
        client = BrokerClient(self.data, self.token("editor", "alfa", "read,write"))
        row = client.remember("original body", title="custom title")["memory"]
        args = {"id": row["id"], "body": "corrected body", "expected_revision": row["revision"]}
        policy = ConnectorPolicy.from_values("harness", "read,write")
        # A context feature cannot stand in for support for preserving titles.
        server = mcp_server.make_server(client, policy, features=["project-context"])
        with patch.object(client, "update", wraps=client.update) as update:
            asyncio.run(server.call_tool("memory_update", args))
        self.assertEqual(update.call_args.kwargs["title"], "custom title")
        self.assertEqual(client.get(row["id"])["title"], "custom title")

        real_update = client.update
        def intervene(uid, **kwargs):
            real_update(uid, title="concurrent title", body="concurrent body", expected_revision=2)
            return real_update(uid, **kwargs)

        with patch.object(client, "update", side_effect=intervene), self.assertRaises(MemoryConflictError):
            asyncio.run(server.call_tool("memory_update", {**args, "expected_revision": 2}))
        self.assertEqual(client.get(row["id"])["body"], "concurrent body")
        self.assertEqual(client.get(row["id"])["title"], "concurrent title")

    @unittest.skipUnless(find_spec("mcp"), "Optional MCP SDK unavailable")
    def test_update_only_handles_titles_without_a_read_for_both_broker_versions(self):
        owner = BrokerClient(self.data, self.token("owner", "alfa", "read,write"))
        row = owner.remember("original body", title="custom title")["memory"]
        client = BrokerClient(self.data, self.token("editor", "alfa", "update"))
        policy = ConnectorPolicy.from_values("harness", "update")
        args = {"id": row["id"], "body": "private example", "expected_revision": 1}
        features = client.profile()["features"]
        self.assertIn("update-preserve-title", features)
        self.assertNotIn("project-context", features)
        with patch.object(client, "get") as get:
            old = mcp_server.make_server(client, policy)
            with self.assertRaisesRegex(ValueError, "requiere indicar title") as error:
                asyncio.run(old.call_tool("memory_update", args))
            self.assertNotIn(args["body"], str(error.exception))
            self.assertNotIn(args["id"], str(error.exception))
            self.assertEqual(owner.get(row["id"])["revision"], 1)
            asyncio.run(old.call_tool("memory_update", {**args, "title": "explicit title"}))
            new = mcp_server.make_server(client, policy, features=features)
            asyncio.run(new.call_tool("memory_update", {**args, "body": "another correction", "expected_revision": 2}))
            get.assert_not_called()
        result = owner.get(row["id"])
        self.assertEqual((result["title"], result["revision"]), ("explicit title", 3))

    def test_only_read_grant_can_view_its_project(self):
        author = BrokerClient(self.data, self.token("write-a", "alfa", "create"))
        memory = author.remember("alfa decision", kind="decision")
        self.assertNotIn("project-context", author.profile()["features"])
        with self.assertRaises(PermissionError):
            author.project_context()
        reader_token = self.token("read-a", "alfa", "read")
        reader = BrokerClient(self.data, reader_token)
        self.assertIn("project-context", reader.profile()["features"])
        self.assertEqual(reader.project_context()["items"][0]["id"], memory["id"])
        other = BrokerClient(self.data, self.token("read-b", "beta", "read"))
        self.assertEqual(other.project_context(), {"items": []})
        with self.assertRaises(PermissionError):
            request(self.data, {"token": reader_token, "action": "context", "args": {"project": "beta"}})
        with self.assertRaises(ValueError):
            request(self.data, {"token": reader_token, "action": "context", "args": {"limit": 999}})

    @unittest.skipUnless(find_spec("mcp"), "Optional MCP SDK unavailable")
    def test_stdio_catalog_negotiates_context_with_new_and_older_brokers(self):
        from mcp.server.fastmcp import FastMCP

        def catalog(token):
            with patch.object(FastMCP, "run", autospec=True) as run, \
                    patch.object(mcp_server, "_configure_logging"):
                mcp_server.run_broker_stdio(str(self.data), token)
            server = run.call_args.args[0]
            return {tool.name: tool for tool in asyncio.run(server.list_tools())}, server.instructions

        token = self.token("reader", "alfa", "read")
        tools, _ = catalog(token)
        self.assertEqual(tools["memory_context"].inputSchema.get("properties", {}), {})
        write_tools, _ = catalog(self.token("writer", "alfa", "create"))
        self.assertNotIn("memory_context", write_tools)
        with patch.object(BrokerClient, "profile", return_value={"client": "old", "rights": ["read"]}):
            old_tools, old_guide = catalog(token)
        self.assertEqual(set(old_tools), set(tools) - {"memory_context"})
        self.assertNotIn("memory_context", old_guide)
        self.assertIn("memory_recent con limit=3", old_guide)
