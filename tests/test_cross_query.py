"""One-shot cross-project authorization: real broker sockets, owner CLI and MCP.

All fixtures are temporary and contain synthetic data only. The optional
real stdio test is skipped when the declared MCP extra is not installed.
"""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import errno
import importlib.util
import json
import os
from pathlib import Path
import pty
import secrets
import select
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

from synapsys_memory import mcp_server
from synapsys_memory.broker import BrokerClient, BrokerDaemon, BrokerError, admin_request, request
from synapsys_memory.cross_query import (
    CrossQueryPolicy, MAX_PENDING, MAX_PER_CREDENTIAL, extracts_text, response_size,
)
from synapsys_memory.policy import ConnectorPolicy
from synapsys_memory.store import MemoryStore, read_approved_bodies

ROOT = Path(__file__).resolve().parents[1]
MCP_AVAILABLE = importlib.util.find_spec("mcp") is not None
QUERY = "\u00bfqu\u00e9 formato de exportaci\u00f3n se acord\u00f3?"
BODY = "Formato de exportacion acordado: JSONL."
SPACE = "private"
A = "proyecto-a"
B = "proyecto-b"


def policy_data():
    return {"version": 1,
            "projects": [{"space": SPACE, "project": name, "root": root} for name, root in (
                (A, "SynapSyS-MemorY"), (B, "SynapSyS-MemorY"),
                ("empty", "SynapSyS-MemorY"), ("sibling", "SynapSyS-MemorY"),
                ("foreign", "SYPcoin"))] + [
                    {"space": "other", "project": name, "root": "SynapSyS-MemorY"}
                    for name in (A, B)],
            "allow": [{"space": SPACE, "from": B, "to": name} for name in (A, "empty")]}


class FakeFastMCP:
    """Registration/call adapter test ONLY; not the MCP wire protocol."""
    def __init__(self, name, instructions):
        self.tools = {}
        self.options = {}

    def tool(self, **options):
        def register(func):
            self.tools[func.__name__] = func
            self.options[func.__name__] = options
            return func
        return register

    async def call_tool(self, name, arguments):
        return self.tools[name](**arguments)


def fake_mcp(store, rights="read,write"):
    modules = {name: types.ModuleType(name)
               for name in ("mcp", "mcp.server", "mcp.server.fastmcp")}
    modules["mcp.server.fastmcp"].FastMCP = FakeFastMCP
    modules["mcp.types"] = types.SimpleNamespace(ToolAnnotations=types.SimpleNamespace)
    with patch.dict(sys.modules, modules):
        return mcp_server.make_server(store, ConnectorPolicy.from_values("test", rights))


@unittest.skipUnless(hasattr(socket, "AF_UNIX"), "Requires Unix sockets")
class CrossQueryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="symem-cross-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db = self.base / "memory.db"
        self.data = self.base / "data.sock"
        self.admin_socket = self.base / "admin.sock"
        self.key = secrets.token_urlsafe(48)
        self.keyfile = self.base / "admin.key"
        self.keyfile.write_text(self.key + "\n", encoding="ascii")
        self.keyfile.chmod(0o600)
        self.policy = CrossQueryPolicy.from_dict(policy_data())
        self.broker = BrokerDaemon(self.db, self.data, self.admin_socket,
                                   admin_key=self.key, cross_query_policy=self.policy)
        self.broker.start()
        self.addCleanup(self.broker.stop)
        self.a, self.a_token = self.grant("A", A)
        self.b, self.b_token = self.grant("B", B)

    def admin(self, action, **args):
        return admin_request(self.admin_socket, self.key, action, **args)

    def grant(self, session, project=B, rights="read,write", space=SPACE, action="grant", **args):
        token = self.admin(action, session=session, project=project, client="test",
                           rights=rights, space=space, **args)["token"]
        return BrokerClient(self.data, token), token

    def pending(self, **opts):
        return self.b.cross_query_request(A, QUERY, **opts)["request_id"]

    def approve(self, rid):
        review = self.admin("cross_query_show", request_id=rid)
        return self.admin("cross_query_approve", request_id=rid,
                          review_digest=review["review_digest"])

    def cli_args(self, command, *args):
        return [sys.executable, "-m", "synapsys_memory.broker_cli", "--admin-socket",
                str(self.admin_socket), "--admin-key-file", str(self.keyfile), command, *args]

    @staticmethod
    def safe_env():
        return {"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONPATH": str(ROOT / "src"),
                "PYTHONDONTWRITEBYTECODE": "1"}

    def cli(self, command, *args, input_text=None):
        return subprocess.run(self.cli_args(command, *args), input=input_text, text=True,
                              capture_output=True, env=self.safe_env(), timeout=10)

    def approve_cli(self, rid, answer=None):
        """Real CLI on a PTY. Type only after reading the actual review prompt."""
        master, slave = pty.openpty()
        proc = None
        output = bytearray()
        sent = False
        try:
            proc = subprocess.Popen(self.cli_args("cross-query-approve", rid), stdin=slave,
                                    stdout=slave, stderr=slave, env=self.safe_env(), close_fds=True)
            os.close(slave)
            slave = None
            deadline = time.monotonic() + 10
            prompt = ("Escribe exactamente APPROVE " + rid + " para aprobar: ").encode("ascii")
            while time.monotonic() < deadline:
                if not select.select([master], [], [], 0.1)[0]:
                    if proc.poll() is not None:
                        break
                    continue
                try:
                    chunk = os.read(master, 8192)
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break  # Linux PTY master after last slave closes.
                    raise
                if not chunk:
                    break
                output.extend(chunk)
                if not sent and prompt in output:
                    os.write(master, (("APPROVE " + rid) if answer is None else answer).encode() + b"\n")
                    sent = True
            self.assertTrue(sent, output.decode("utf-8", errors="replace"))
            code = proc.wait(timeout=2)
            return code, output.decode("utf-8")
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            if slave is not None:
                os.close(slave)
            os.close(master)

    def test_complete_real_socket_cli_and_adapter_flow(self):
        saved = self.a.remember(BODY, title="PRIVATE_TITLE", tags=["PRIVATE_TAG"], kind="decision")["memory"]
        before_audit = self.a.audit(saved["id"])
        a_stats = self.a.stats()
        server = fake_mcp(self.b)
        self.assertIn("memory_cross_query_request", server.tools)
        self.assertFalse(server.options["memory_cross_query_collect"]["structured_output"])
        self.assertFalse(any("approve" in name or "admin" in name for name in server.tools))
        req = server.tools["memory_cross_query_request"](A, QUERY, 1, 1024, 120)
        rid = req["request_id"]
        self.assertEqual({"request_id", "state", "expires_at"}, set(req))
        self.assertEqual("pending", req["state"])
        with self.assertRaises(PermissionError):
            server.tools["memory_cross_query_collect"](rid)
        listing = self.cli("cross-query-list")
        self.assertEqual(0, listing.returncode, listing.stderr)
        view = json.loads(listing.stdout)[0]
        self.assertEqual((A, B, "B", QUERY, 1, 1024),
                         tuple(view[x] for x in ("source_project", "recipient_project", "session",
                                                 "query", "limit", "max_bytes")))
        self.assertIn("expires_at_utc", view)
        code, terminal = self.approve_cli(rid)
        self.assertEqual(0, code, terminal)
        self.assertIn("lo entregado puede permanecer", terminal)
        self.assertIn('"state": "approved"', terminal)
        result = json.loads(server.tools["memory_cross_query_collect"](rid))
        self.assertEqual({"extracts": [BODY]}, result)
        self.assertLessEqual(response_size(result["extracts"]), 1024)
        with self.assertRaises(PermissionError):
            server.tools["memory_cross_query_collect"](rid)
        self.assertEqual(0, self.b.stats()["count"])  # no automatic memory
        self.assertEqual([], server.tools["memory_recall"](QUERY))
        self.assertIsNone(self.b.get(saved["id"]))
        self.assertEqual([], self.b.audit(saved["id"]))
        self.assertEqual([], self.b.list_recent())
        self.assertIsNone(self.b.update(saved["id"], body="intrusion", expected_revision=1))
        with self.assertRaises(PermissionError):
            self.b.forget(saved["id"], expected_revision=1)
        for action, args in (("recall", {"query": QUERY}), ("stats", {}), ("recent", {}),
                             ("get", {"id": saved["id"]}), ("audit", {"id": saved["id"]}),
                             ("remember", {"body": "intrusion"}),
                             ("update", {"id": saved["id"], "body": "intrusion", "expected_revision": 1}),
                             ("forget", {"id": saved["id"], "expected_revision": 1})):
            with self.subTest(action=action), self.assertRaises(PermissionError):
                request(self.data, {"token": self.b_token, "action": action,
                                    "args": {**args, "project": A}})
        written = server.tools["memory_remember"]("Conclusion propia en B")
        self.assertEqual(B, written["memory"]["project"])
        self.assertEqual(B, self.b.profile()["project"])
        self.assertEqual(a_stats, self.a.stats())
        self.assertEqual(saved, self.a.get(saved["id"]))
        self.assertEqual(before_audit, self.a.audit(saved["id"]))
        second = self.pending()
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(second)

    def test_pending_never_opens_database_and_empty_approved_does_not_create_it(self):
        self.assertFalse(self.db.exists())
        with patch("synapsys_memory.broker.read_approved_bodies", side_effect=AssertionError("premature SQL")) as search:
            rid = self.pending()
            self.assertFalse(self.db.exists())
            self.admin("cross_query_list")
            self.approve(rid)
            search.assert_not_called()
        self.assertEqual({"extracts": []}, self.b.cross_query_collect(rid))
        self.assertFalse(self.db.exists())

    def test_denial_and_cancellation(self):
        rid = self.pending()
        result = self.cli("cross-query-deny", rid)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("denied", json.loads(result.stdout)["state"])
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(rid)
        with self.assertRaises(PermissionError):
            self.approve(rid)
        for approved in (False, True):
            rid = self.pending()
            if approved:
                self.approve(rid)
            result = self.cli("cross-query-cancel", rid)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual("cancelled", json.loads(result.stdout)["state"])
            with self.assertRaises(PermissionError):
                self.b.cross_query_collect(rid)
        self.assertEqual([], self.admin("cross_query_list"))

    def test_expiry_wall_clock_and_monotonic_rollback(self):
        for approved in (False, True):
            rid = self.pending(ttl_seconds=5)
            if approved:
                self.approve(rid)
            # Simulate wall-clock rollback plus an elapsed monotonic deadline.
            clock = types.SimpleNamespace(time=lambda: time.time() - 86400,
                                          monotonic=lambda: time.monotonic() + 6)
            with patch("synapsys_memory.cross_query.time", clock):
                with self.assertRaises(PermissionError):
                    self.b.cross_query_collect(rid)
                with self.assertRaises(PermissionError):
                    self.approve(rid)
            self.assertEqual([], self.admin("cross_query_list"))
        rid = self.pending(ttl_seconds=5)
        self.approve(rid)
        clock = types.SimpleNamespace(time=lambda: time.time() + 6, monotonic=time.monotonic)
        with patch("synapsys_memory.cross_query.time", clock):
            with self.assertRaises(PermissionError):
                self.b.cross_query_collect(rid)

    def test_expiry_during_search_discards_result_without_replay(self):
        rid = self.pending(ttl_seconds=5)
        self.approve(rid)
        clock = types.SimpleNamespace(time=time.time, monotonic=time.monotonic)
        def search(path, **kwargs):
            self.assertEqual(self.db, path)
            clock.monotonic = lambda: time.monotonic() + 6
            return [BODY]
        with patch("synapsys_memory.cross_query.time", clock), \
             patch("synapsys_memory.broker.read_approved_bodies", side_effect=search):
            with self.assertRaises(PermissionError):
                self.b.cross_query_collect(rid)
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(rid)

    def test_concurrent_collection_at_most_once(self):
        self.a.remember(BODY)
        rid = self.pending()
        self.approve(rid)
        start = threading.Barrier(2)
        def collect():
            start.wait(timeout=3)
            try:
                return self.b.cross_query_collect(rid)
            except PermissionError:
                return None
        with patch("synapsys_memory.broker.read_approved_bodies", wraps=read_approved_bodies) as search:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(collect) for _ in range(2)]
                results = [f.result(timeout=5) for f in futures]
            self.assertEqual(1, search.call_count)
        self.assertEqual(1, results.count({"extracts": [BODY]}))
        self.assertEqual(1, results.count(None))

    def test_immutable_query_limits_review_and_context(self):
        self.a.remember(BODY)
        self.a.remember("A secret unrelated to export", title="unrelated")
        rid = self.pending(limit=1, max_bytes=1024)
        review = self.admin("cross_query_show", request_id=rid)
        with self.assertRaises(PermissionError):
            self.admin("cross_query_approve", request_id=rid, review_digest="0" * 64)
        with self.assertRaises(ValueError):
            self.admin("cross_query_approve", request_id=rid,
                       review_digest=review["review_digest"], query="unrelated")
        self.approve(rid)
        for field, value in (("query", "unrelated"), ("limit", 5), ("max_bytes", 8192),
                             ("source_project", "foreign"), ("chat_id", "claimed")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                request(self.data, {"token": self.b_token, "action": "cross_query_collect",
                                    "args": {"request_id": rid, field: value}})
        with self.assertRaises(ValueError):
            request(self.data, {"token": self.b_token, "action": "cross_query_collect",
                                "args": {"request_id": rid}, "chat_id": "claimed"})
        self.assertEqual({"extracts": [BODY]}, self.b.cross_query_collect(rid))
        new = self.b.cross_query_request(A, "unrelated")["request_id"]
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(new)

    def test_other_session_same_uid_and_same_client_cannot_collect(self):
        self.a.remember(BODY)
        rid = self.pending()
        self.approve(rid)
        other, other_token = self.grant("B2")
        self.assertEqual(os.geteuid(), [s for s in self.admin("sessions") if s["session"] == "B2"][0]["peer_uid"])
        with self.assertRaises(PermissionError):
            other.cross_query_collect(rid)
        with self.assertRaises(PermissionError):
            request(self.data, {"token": other_token, "action": "cross_query_collect",
                                "args": {"request_id": rid}})
        with self.assertRaises(PermissionError):
            request(self.data, {"action": "cross_query_collect", "args": {"request_id": rid}})
        self.assertEqual({"extracts": [BODY]}, self.b.cross_query_collect(rid))

    def test_rotation_and_revocation_invalidate_pending_and_approved(self):
        pending, approved = self.pending(), self.pending()
        self.approve(approved)
        new, _ = self.grant("B", action="switch")  # same session, project, UID, rights
        for rid in (pending, approved):
            for client in (self.b, new):
                with self.assertRaises(PermissionError):
                    client.cross_query_collect(rid)
            with self.assertRaises(PermissionError):
                self.approve(rid)
        self.assertEqual([], self.admin("cross_query_list"))
        rid = new.cross_query_request(A, QUERY)["request_id"]
        self.approve(rid)
        self.admin("revoke", session="B")
        replacement, _ = self.grant("B")
        for client in (new, replacement):
            with self.assertRaises(PermissionError):
                client.cross_query_collect(rid)
        self.assertEqual([], self.admin("cross_query_list"))

    def test_session_deadline_caps_request_and_reapproval(self):
        short, _ = self.grant("short", ttl_seconds=30)
        req = short.cross_query_request(A, QUERY, ttl_seconds=300)
        session = [x for x in self.admin("sessions") if x["session"] == "short"][0]
        self.assertLess(req["expires_at"], session["expires_at"] + 1)
        self.approve(req["request_id"])
        clock = types.SimpleNamespace(time=lambda: time.time() + 31, monotonic=time.monotonic)
        with patch("synapsys_memory.broker.time", clock):
            with self.assertRaises(PermissionError):
                short.cross_query_collect(req["request_id"])
        self.assertEqual([], self.admin("cross_query_list"))

    def test_restart_discards_authorization_even_with_same_session_name(self):
        pending, approved = self.pending(), self.pending()
        self.approve(approved)
        self.broker.stop()
        self.broker.start()
        new, _ = self.grant("B")
        for rid in (pending, approved):
            for client in (self.b, new):
                with self.assertRaises(PermissionError):
                    client.cross_query_collect(rid)
        self.assertEqual([], self.admin("cross_query_list"))

    def test_readonly_search_failure_consumes_and_lost_response_cannot_replay(self):
        rid = self.pending()
        self.approve(rid)
        with patch("synapsys_memory.broker.read_approved_bodies", side_effect=sqlite3.OperationalError("synthetic failure")):
            with self.assertRaises(BrokerError):
                self.b.cross_query_collect(rid)
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(rid)
        self.a.remember(BODY)
        rid = self.pending()
        self.approve(rid)
        # Send a valid collection and deliberately disconnect without reading.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.connect(str(self.data))
            conn.sendall((json.dumps({"token": self.b_token, "action": "cross_query_collect",
                                      "args": {"request_id": rid}}) + "\n").encode())
        deadline = time.monotonic() + 3
        while self.admin("cross_query_list") and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual([], self.admin("cross_query_list"))
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(rid)

    def test_root_policy_default_deny_explicit_direction_and_same_space(self):
        for project in ("foreign", "sibling", "not-registered", B):
            with self.subTest(project=project), self.assertRaises(PermissionError):
                self.b.cross_query_request(project, QUERY)
        with self.assertRaises(PermissionError):
            self.a.cross_query_request(B, QUERY)
        elsewhere, _ = self.grant("elsewhere", space="other")
        with self.assertRaises(PermissionError):
            elsewhere.cross_query_request(A, QUERY)
        self.assertFalse(self.db.exists())
        # The same names/UID do not grant rights when no policy is installed.
        with BrokerDaemon(self.base / "disabled.db", self.base / "disabled.sock",
                          self.base / "disabled-admin.sock", admin_key=self.key) as disabled:
            token = admin_request(disabled.admin_socket, self.key, "grant", session="B", client="test",
                                  space=SPACE, project=B, rights="read,write")["token"]
            with self.assertRaises(PermissionError):
                BrokerClient(disabled.client_socket, token).cross_query_request(A, QUERY)
            self.assertFalse(disabled.db.exists())
        bad = policy_data()
        bad["allow"].append({"space": SPACE, "from": B, "to": "foreign"})
        with self.assertRaises(ValueError):
            CrossQueryPolicy.from_dict(bad)
        bad = policy_data()
        bad["projects"].append({"space": SPACE, "project": "sypcoin", "root": "SynapSyS-MemorY"})
        with self.assertRaises(ValueError):
            CrossQueryPolicy.from_dict(bad)

    def test_scoped_rank_ignores_other_roots_spaces_and_expired_rows(self):
        best = "formato exportacion JSONL"
        second = "formato texto"
        self.a.remember(best, importance=1)
        self.a.remember(second, importance=5)
        with patch("synapsys_memory.store._now_ms", return_value=1_000_000):
            self.a.remember("formato exportacion expirada", ttl_days=1, importance=5)
        rid = self.b.cross_query_request(A, "formato exportacion", limit=2)["request_id"]
        self.approve(rid)
        expected = {"extracts": [best, second]}
        self.assertEqual(expected, self.b.cross_query_collect(rid))
        other, _ = self.grant("other-root", project="foreign")
        elsewhere, _ = self.grant("other-space", project=A, space="other")
        for i in range(20):
            other.remember(f"formato exportacion unrelated root {i}", importance=5)
            elsewhere.remember(f"formato exportacion unrelated space {i}", importance=5)
        rid = self.b.cross_query_request(A, "formato exportacion", limit=2)["request_id"]
        self.approve(rid)
        self.assertEqual(expected, self.b.cross_query_collect(rid))

    def test_policy_file_private_strict_and_directional(self):
        path = self.base / "policy.json"
        path.write_text(json.dumps(policy_data()), encoding="utf-8")
        path.chmod(0o600)
        self.assertTrue(CrossQueryPolicy.from_file(path).allows(SPACE, B, A))
        self.assertFalse(CrossQueryPolicy.from_file(path).allows(SPACE, A, B))
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            CrossQueryPolicy.from_file(path)
        path.chmod(0o600)
        link = self.base / "policy-link.json"
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            CrossQueryPolicy.from_file(link)
        path.write_text('{"version":1,"version":1,"projects":[],"allow":[]}', encoding="utf-8")
        with self.assertRaises(ValueError):
            CrossQueryPolicy.from_file(path)

    def test_queue_and_input_limits(self):
        for kwargs in ({"limit": 0}, {"limit": 6}, {"limit": True}, {"max_bytes": 255},
                       {"max_bytes": 8193}, {"ttl_seconds": 4}, {"ttl_seconds": 301}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.b.cross_query_request(A, QUERY, **kwargs)
        for query in (" ", "x" * 501):
            with self.assertRaises(ValueError):
                self.b.cross_query_request(A, query)
        with self.assertLogs("synapsys_memory.cross_query", level="WARNING"):
            ids = [self.pending() for _ in range(MAX_PER_CREDENTIAL)]
            self.approve(ids[0])  # approved requests count against the cap, too
            with self.assertRaises(ValueError):
                self.pending()
            for i in range((MAX_PENDING - MAX_PER_CREDENTIAL) // MAX_PER_CREDENTIAL):
                client, _ = self.grant(f"queue-{i}")
                for _ in range(MAX_PER_CREDENTIAL):
                    client.cross_query_request(A, QUERY)
            self.assertEqual(MAX_PENDING, len(self.admin("cross_query_list")))
            overflow, _ = self.grant("overflow")
            with self.assertRaises(ValueError):
                overflow.cross_query_request(A, QUERY)
            self.admin("cross_query_cancel", request_id=ids[0])
            overflow.cross_query_request(A, QUERY)
            self.assertEqual(MAX_PENDING, len(self.admin("cross_query_list")))
            for item in self.admin("cross_query_list"):
                self.admin("cross_query_cancel", request_id=item["request_id"])

    def test_serialized_budget_escapes_and_extracts_only(self):
        body = 'marcadorunicocontrol "\\\n\t' + '\U0001f600\u202e\x1b' * 500
        saved = self.a.remember(body, title="metadata-not-exported", tags=["private-tag"])["memory"]
        self.a.remember("exportacion second", title="second")
        self.a.remember("exportacion third", title="third")
        rid = self.b.cross_query_request(A, "marcadorunicocontrol", limit=1, max_bytes=512)["request_id"]
        self.approve(rid)
        result = self.b.cross_query_collect(rid)
        self.assertEqual({"extracts"}, set(result))
        self.assertLessEqual(len(result["extracts"]), 1)
        self.assertTrue(result["extracts"])
        self.assertTrue(body.startswith(result["extracts"][0]))
        self.assertLess(len(result["extracts"][0]), len(body))
        self.assertIn("\U0001f600", result["extracts"][0])
        self.assertLessEqual(response_size(result["extracts"]), 512)
        for secret in (saved["id"], "metadata-not-exported", "private-tag"):
            self.assertNotIn(secret, extracts_text(result))
        # An actually received broker wire frame obeys the approved byte budget.
        rid = self.b.cross_query_request(A, "exportacion", limit=5, max_bytes=256)["request_id"]
        self.approve(rid)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(3)
            conn.connect(str(self.data))
            conn.sendall((json.dumps({"token": self.b_token, "action": "cross_query_collect",
                                      "args": {"request_id": rid}}) + "\n").encode())
            with conn.makefile("rb") as stream:
                raw = stream.readline()
        self.assertLessEqual(len(raw), 256)
        self.assertTrue(json.loads(raw)["ok"])

    def test_cli_controls_safe_exact_query_and_no_pipe_or_chat_yes(self):
        query = "  exportaci\u00f3n\x1b[2J\r\n\t\u202e\u009b  "
        rid = self.b.cross_query_request(A, query)["request_id"]
        listing = self.cli("cross-query-list")
        self.assertEqual(0, listing.returncode, listing.stderr)
        self.assertEqual(query, json.loads(listing.stdout)[0]["query"])
        for raw in ("\x1b", "\u202e", "\u009b"):
            self.assertNotIn(raw, listing.stdout)
        self.assertIn("\\u001b", listing.stdout)
        self.assertIn("\\u202e", listing.stdout)
        piped = self.cli("cross-query-approve", rid, input_text="APPROVE " + rid + "\n")
        self.assertEqual(2, piped.returncode)
        self.assertEqual("pending", self.admin("cross_query_show", request_id=rid)["state"])
        code, terminal = self.approve_cli(rid, answer="si")
        self.assertEqual(1, code, terminal)
        self.assertNotIn("\x1b", terminal)
        self.assertIn("\\u001b", terminal)
        self.assertEqual("pending", self.admin("cross_query_show", request_id=rid)["state"])
        code, terminal = self.approve_cli(rid)
        self.assertEqual(0, code, terminal)
        self.assertIn("\\u202e", terminal)

    def test_admin_key_and_uid_and_no_approval_in_data_protocol(self):
        rid = self.pending()
        digest = self.admin("cross_query_show", request_id=rid)["review_digest"]
        opts = {"request_id": rid, "review_digest": digest}
        with self.assertRaises(PermissionError):
            admin_request(self.admin_socket, secrets.token_urlsafe(48), "cross_query_approve", **opts)
        # Simulate kernel-reported foreign UID; the existing socket handler
        # must reject even a valid administrative key. No UID is trusted from JSON.
        with patch("synapsys_memory.broker._peer_uid", return_value=os.geteuid() + 1):
            with self.assertRaises(PermissionError):
                self.admin("cross_query_approve", **opts)
        with self.assertRaises(PermissionError):
            request(self.data, {"token": self.b_token, "admin_key": self.key,
                                "action": "cross_query_approve", "args": opts})
        self.assertEqual("pending", self.admin("cross_query_show", request_id=rid)["state"])

    def test_audit_no_tokens_queries_extracts_and_distinct_events(self):
        self.a.remember(BODY)
        with self.assertLogs("synapsys_memory.cross_query", level="WARNING") as logs:
            rid = self.pending()
            self.approve(rid)
            self.b.cross_query_collect(rid)
            denied = self.pending()
            self.admin("cross_query_deny", request_id=denied)
        output = "\n".join(logs.output)
        for event in ("requested", "approved", "consumed", "result_prepared", "denied"):
            self.assertIn("event=" + event, output)
        for forbidden in (self.key, self.a_token, self.b_token, QUERY, BODY):
            self.assertNotIn(forbidden, output)
        self.assertIn(rid, output)

    def test_mcp_strict_arguments_rejected_before_broker_or_sdk_coercion(self):
        self.a.remember(BODY)
        server = fake_mcp(self.b)
        rid = self.pending(limit=1)
        self.approve(rid)
        for args in ({"request_id": rid, "query": "changed"},
                     {"request_id": rid, "limit": 5},
                     {"request_id": rid, "max_bytes": 8192}):
            with self.assertRaises(ValueError):
                asyncio.run(server.call_tool("memory_cross_query_collect", args))
        with self.assertRaises(ValueError):
            asyncio.run(server.call_tool("memory_cross_query_request", {
                "source_project": A, "query": QUERY, "limit": True}))
        with self.assertRaises(PermissionError):
            asyncio.run(server.call_tool("memory_recall", {"query": QUERY, "project": A}))
        self.assertEqual({"extracts": [BODY]}, json.loads(asyncio.run(
            server.call_tool("memory_cross_query_collect", {"request_id": rid}))))

    def test_cli_serve_loads_policy_from_private_file(self):
        policy_path = self.base / "policy.json"
        policy_path.write_text(json.dumps(policy_data()), encoding="utf-8")
        policy_path.chmod(0o600)
        data = self.base / "serve-data.sock"
        admin = self.base / "serve-admin.sock"
        db = self.base / "serve-db.sqlite3"
        argv = [sys.executable, "-m", "synapsys_memory.broker_cli", "--socket", str(data),
                "--admin-socket", str(admin), "--admin-key-file", str(self.keyfile),
                "serve", "--db", str(db), "--cross-query-policy", str(policy_path)]
        proc = subprocess.Popen(argv, env=self.safe_env(), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    self.fail("CLI serve exited early: " + proc.communicate()[1])
                try:
                    admin_request(admin, self.key, "sessions")
                    break
                except OSError:
                    time.sleep(0.02)
            else:
                self.fail("CLI serve did not become ready")
            token = admin_request(admin, self.key, "grant", session="cli-b", client="test",
                                  space=SPACE, project=B, rights="read,write")["token"]
            client = BrokerClient(data, token)
            req = client.cross_query_request(A, QUERY)
            self.assertEqual("pending", req["state"])
            with self.assertRaises(PermissionError):
                client.cross_query_request("foreign", QUERY)
            self.assertFalse(db.exists())
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=5)
        self.assertEqual(0, proc.returncode)
        self.assertFalse(data.exists())
        self.assertFalse(admin.exists())
        # An explicitly supplied unsafe policy never silently falls back.
        policy_path.chmod(0o644)
        bad = subprocess.run(argv, env=self.safe_env(), capture_output=True, timeout=5)
        self.assertEqual(2, bad.returncode)
        self.assertFalse(data.exists())
        self.assertFalse(admin.exists())

    def test_mcp_no_direct_sqlite_or_write_only_cross_tools(self):
        writer, _ = self.grant("writer", rights="write")
        with self.assertRaises(PermissionError):
            writer.cross_query_request(A, QUERY)
        self.assertNotIn("memory_cross_query_request", fake_mcp(writer, "write").tools)
        with MemoryStore(self.db, space=SPACE, project=B) as direct:
            self.assertNotIn("memory_cross_query_request", fake_mcp(direct).tools)
        self.assertNotIn("memory_cross_query_collect", fake_mcp(direct, "read").tools)

    @unittest.skipUnless(MCP_AVAILABLE, "requires actual mcp extra")
    def test_stdio_strict_inputs_and_private_errors(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        marker = "DATO-SINTETICO-PRIVADO"
        # A long body exercises the actual escaped CallToolResult at the *minimum* budget.
        body = 'marcador ' + '"\\\n\U0001f600' * 300
        self.a.remember(body)
        errpath = self.base / "stdio-errors"

        async def run():
            env = {**self.safe_env(), "SYMEM_BROKER_SOCKET": str(self.data),
                   "SYMEM_SESSION_TOKEN": self.b_token}
            params = StdioServerParameters(command=sys.executable,
                                           args=["-m", "synapsys_memory.mcp_server"], env=env)
            with errpath.open("w") as errlog:
                async with stdio_client(params, errlog=errlog) as (reader, writer):
                    async with ClientSession(reader, writer) as session:
                        await session.initialize()
                        bad_calls = [
                            ("memory_cross_query_request", {"source_project": A, "query": marker,
                                                            field: value})
                            for field, value in (("limit", "3"), ("max_bytes", 512.0),
                                                 ("ttl_seconds", True), ("extra", marker))
                        ] + [
                            ("memory_cross_query_collect", {"request_id": [marker]}),
                            ("memory_recall", {"query": marker, "space": SPACE}),
                            ("memory_recall", {"query": marker, "recipient_project": B}),
                            ("memory_get", {"id": [marker]}),
                            ("cross_query_approve", {"request_id": marker}),
                            (marker, {}),
                        ]
                        for tool, args in bad_calls:
                            with self.subTest(tool=tool, fields=list(args)):
                                rejected = await session.call_tool(tool, args)
                                self.assertTrue(rejected.isError)
                                self.assertNotIn(marker, rejected.model_dump_json())
                        self.assertEqual([], self.admin("cross_query_list"))
                        pending = self.b.cross_query_request(A, "marcador", limit=1, max_bytes=256)
                        self.approve(pending["request_id"])
                        result = await session.call_tool("memory_cross_query_collect",
                                                         {"request_id": pending["request_id"]})
                        self.assertFalse(result.isError)
                        self.assertIsNone(result.structuredContent)
                        self.assertEqual(len(result.content), 1)
                        extracts = json.loads(result.content[0].text)["extracts"]
                        self.assertEqual(len(extracts), 1)
                        self.assertTrue(extracts[0] and body.startswith(extracts[0]))
                        size = len(result.model_dump_json(by_alias=True, exclude_none=True).encode())
                        self.assertLessEqual(size, 256)
        asyncio.run(asyncio.wait_for(run(), timeout=30))
        logs = errpath.read_text()
        for private in (marker, "marcador", self.b_token, self.key):
            self.assertNotIn(private, logs)

    @unittest.skipUnless(MCP_AVAILABLE, "requires actual mcp extra; run pip install -e '.[mcp]'")
    def test_real_mcp_stdio_owner_cli_roundtrip(self):
        """The real SDK subprocess (not the fake adapter) exercises the whole route."""
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        saved = self.a.remember(BODY, title="private title", kind="decision")["memory"]
        before = self.a.audit(saved["id"])

        async def run():
            env = {**self.safe_env(), "SYMEM_BROKER_SOCKET": str(self.data),
                   "SYMEM_SESSION_TOKEN": self.b_token, "SYMEM_ALLOW_LEGACY_DIRECT": "0"}
            params = StdioServerParameters(command=sys.executable,
                                           args=["-m", "synapsys_memory.mcp_server"], env=env)
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tools = {t.name for t in (await session.list_tools()).tools}
                    self.assertIn("memory_cross_query_request", tools)
                    self.assertIn("memory_cross_query_collect", tools)
                    self.assertFalse(any("approve" in t or "admin" in t for t in tools))
                    req = await session.call_tool("memory_cross_query_request", {
                        "source_project": A, "query": QUERY, "limit": 1, "max_bytes": 1024})
                    self.assertFalse(req.isError, str(req))
                    pending = req.structuredContent or json.loads(req.content[0].text)
                    rid = pending["request_id"]
                    self.assertEqual("pending", pending["state"])
                    denied = await session.call_tool("memory_cross_query_collect", {"request_id": rid})
                    self.assertTrue(denied.isError)
                    listing = await asyncio.to_thread(self.cli, "cross-query-list")
                    self.assertEqual(rid, json.loads(listing.stdout)[0]["request_id"])
                    code, terminal = await asyncio.to_thread(self.approve_cli, rid)
                    self.assertEqual(0, code, terminal)
                    for extra in ({"query": "changed"}, {"limit": 5}, {"max_bytes": 8192}):
                        changed = await session.call_tool("memory_cross_query_collect", {"request_id": rid, **extra})
                        self.assertTrue(changed.isError)
                    wrong_project = await session.call_tool("memory_recall", {"query": QUERY, "project": A})
                    self.assertTrue(wrong_project.isError)
                    result = await session.call_tool("memory_cross_query_collect", {"request_id": rid})
                    self.assertFalse(result.isError, str(result))
                    self.assertIsNone(result.structuredContent)
                    self.assertEqual(1, len(result.content))
                    self.assertEqual({"extracts": [BODY]}, json.loads(result.content[0].text))
                    actual_bytes = len(json.dumps(result.model_dump(mode="json", by_alias=True,
                                                                    exclude_none=True), ensure_ascii=True).encode("ascii"))
                    self.assertLessEqual(actual_bytes, 1024)
                    replay = await session.call_tool("memory_cross_query_collect", {"request_id": rid})
                    self.assertTrue(replay.isError)
                    self.assertEqual(0, self.b.stats()["count"])
                    saved_b = await session.call_tool("memory_remember", {"body": "Conclusion en B"})
                    self.assertFalse(saved_b.isError, str(saved_b))
                    self.assertEqual(1, self.b.stats()["count"])
                    self.assertEqual(B, self.b.profile()["project"])
        asyncio.run(asyncio.wait_for(run(), timeout=30))
        self.assertEqual(saved, self.a.get(saved["id"]))
        self.assertEqual(before, self.a.audit(saved["id"]))
        self.assertEqual(1, self.a.stats()["count"])


if __name__ == "__main__":
    unittest.main()
