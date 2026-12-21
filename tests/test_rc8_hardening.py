"""Comprobaciones dirigidas de la candidata rc8.

Cubren los cambios de la rama rc8-audit-hardening: rastro de denegaciones
sin secretos (H-2), granularidad create/update del gate (H-3), aviso ruidoso
del modo SQLite directo heredado (H-4), y compatibilidad de las concesiones
rc7. Las pruebas de aislamiento por cliente y de instalación real siguen
siendo manuales/CI; aquí solo se verifica lo que este repo puede probar.
"""

import contextlib
import io
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import synapsys_memory
from synapsys_memory import mcp_server
from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request, request
from synapsys_memory.denial_audit import DenialTrail
from synapsys_memory.policy import ConnectorPolicy
from synapsys_memory.store import MemoryStore


class FakeFastMCP:
    """Solo registro y llamadas de herramientas, NO protocolo MCP real."""

    def __init__(self, name, instructions):
        self.name = name
        self.instructions = instructions
        self.tools = {}

    def tool(self, *args, **kwargs):
        def register(func):
            self.tools[func.__name__] = func
            return func
        return register


class DenialTrailUnitTests(unittest.TestCase):
    def test_ring_capacity_bounds_entries(self):
        trail = DenialTrail(capacity=3)
        for i in range(5):
            trail.record("credential_invalid", session=f"s{i}")
        snapshot = trail.snapshot(10)
        self.assertEqual(3, snapshot["stored"])
        self.assertEqual(["s4", "s3", "s2"], [e["session"] for e in snapshot["entries"]])

    def test_merge_within_window_counts_repeats(self):
        trail = DenialTrail(capacity=8, merge_window=60)
        with patch("synapsys_memory.denial_audit.time.monotonic",
                   side_effect=[100.0, 100.5, 200.0, 200.5]):
            with self.assertLogs("synapsys_memory.denial_audit", level="WARNING") as logs:
                for _ in range(4):
                    trail.record("right_not_granted", action="remember", session="lab-a")
        snapshot = trail.snapshot(10)
        self.assertEqual(2, snapshot["stored"])
        self.assertEqual([2, 2], [e["count"] for e in snapshot["entries"]])
        # Limite de tasa: una linea por clave y ventana, nunca una por intento.
        self.assertEqual(2, len(logs.output))

    def test_repeat_after_eviction_starts_visible_entry_and_keeps_log_limit(self):
        trail = DenialTrail(capacity=2)
        with self.assertLogs("synapsys_memory.denial_audit") as logs:
            for session in ("a", "b", "c", "a", "a"):
                trail.record("right_not_granted", session=session)
        entries = trail.snapshot()["entries"]
        self.assertEqual([("a", 2), ("c", 1)], [(e["session"], e["count"]) for e in entries])
        self.assertEqual(3, len(logs.output))

    def test_evicting_expired_window_keeps_more_recent_entry_for_same_key(self):
        trail = DenialTrail(capacity=2, merge_window=60)
        with patch("synapsys_memory.denial_audit.time.monotonic",
                   side_effect=[100.0, 170.0, 171.0, 172.0]):
            for session in ("a", "a", "b", "a"):
                trail.record("right_not_granted", session=session)
        entries = trail.snapshot()["entries"]
        self.assertEqual([("b", 1), ("a", 2)], [(e["session"], e["count"]) for e in entries])

    def test_snapshot_exposes_no_internal_fields(self):
        trail = DenialTrail()
        trail.record("session_invalid", action="recall", session="s", client="c",
                     space="sp", project="p", peer_uid=1000)
        entry = trail.snapshot(1)["entries"][0]
        self.assertEqual({"first_seen_utc", "last_seen_utc", "count", "reason", "action",
                          "session", "client", "space", "project", "peer_uid"}, set(entry))
        self.assertEqual(1000, entry["peer_uid"])

    def test_free_text_action_is_dropped(self):
        # La barrera de profundidad descarta texto libre; el vocabulario
        # lo garantizan las llamadas del broker (ALLOWED_ARGS).
        trail = DenialTrail()
        trail.record("right_not_granted", action="x" * 40, session="s")
        trail.record("right_not_granted", action="Remember", session="s")
        entries = trail.snapshot(10)["entries"]
        self.assertTrue(entries)
        self.assertTrue(all(e["action"] is None for e in entries))

    def test_log_line_carries_only_safe_fields(self):
        trail = DenialTrail()
        with self.assertLogs("synapsys_memory.denial_audit", level="WARNING") as logs:
            trail.record("right_not_granted", action="remember", session="lab-a",
                         client="chat", space="lab", project="A", peer_uid=1000)
        line = logs.output[0]
        self.assertIn("reason=right_not_granted", line)
        self.assertIn("action=remember", line)
        self.assertIn("session=lab-a", line)


class PolicyRightTests(unittest.TestCase):
    def test_write_implies_create_and_update(self):
        policy = ConnectorPolicy.from_values("c", "read,write")
        self.assertTrue(policy.permits("create"))
        self.assertTrue(policy.permits("update"))
        self.assertFalse(policy.permits("delete"))

    def test_create_and_update_are_independent(self):
        creator = ConnectorPolicy.from_values("c", "read,create")
        self.assertTrue(creator.permits("create"))
        self.assertFalse(creator.permits("update"))
        editor = ConnectorPolicy.from_values("c", "read,update")
        self.assertTrue(editor.permits("update"))
        self.assertFalse(editor.permits("create"))

    def test_delete_still_requires_write(self):
        for rights in ("delete", "read,create,delete", "update,delete", "read,delete"):
            with self.subTest(rights=rights), self.assertRaises(ValueError):
                ConnectorPolicy.from_values("c", rights)
        self.assertTrue(ConnectorPolicy.from_values("c", "read,write,delete").permits("delete"))

    def test_invalid_rights_still_rejected(self):
        for rights in ("", "all", "read,admin", "read,,write", "create,admin", "delete,create"):
            with self.subTest(rights=rights), self.assertRaises(ValueError):
                ConnectorPolicy.from_values("c", rights)


class HermesRightsTests(unittest.TestCase):
    def test_chat_rights_accept_granular_never_delete(self):
        from synapsys_memory.hermes_chat import _chat_rights_ok
        for ok in ("read", "read,write", "read,create", "read,update",
                   "read,create,update", "write"):
            with self.subTest(rights=ok):
                self.assertTrue(_chat_rights_ok(ok))
        for bad in ("read,delete", "read,write,delete", "delete", "", "all",
                    "read,,write", "read,admin", None):
            with self.subTest(rights=bad):
                self.assertFalse(_chat_rights_ok(bad))


class McpToolExposureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.sqlite3", space="lab",
                                 project="A", actor="chat")
        self.addCleanup(self.store.close)

    def tools(self, rights):
        package = types.ModuleType("mcp")
        server = types.ModuleType("mcp.server")
        fastmcp = types.ModuleType("mcp.server.fastmcp")
        fastmcp.FastMCP = FakeFastMCP
        policy = ConnectorPolicy.from_values("chat", rights)
        with patch.dict(sys.modules, {"mcp": package, "mcp.server": server,
                                      "mcp.types": types.SimpleNamespace(ToolAnnotations=types.SimpleNamespace),
                                      "mcp.server.fastmcp": fastmcp}):
            return mcp_server.make_server(self.store, policy).tools

    def test_create_only_exposes_remember_not_update(self):
        tools = self.tools("read,create")
        self.assertIn("memory_remember", tools)
        self.assertNotIn("memory_update", tools)
        self.assertNotIn("memory_forget", tools)

    def test_update_only_exposes_update_not_remember(self):
        tools = self.tools("read,update")
        self.assertIn("memory_update", tools)
        self.assertNotIn("memory_remember", tools)

    def test_write_exposes_both_rc7(self):
        tools = self.tools("read,write")
        self.assertIn("memory_remember", tools)
        self.assertIn("memory_update", tools)
        self.assertNotIn("memory_forget", tools)

    def test_read_exposes_no_write_tools(self):
        tools = self.tools("read")
        self.assertNotIn("memory_remember", tools)
        self.assertNotIn("memory_update", tools)
        self.assertNotIn("memory_forget", tools)


class LegacyWarningTests(unittest.TestCase):
    def test_legacy_direct_mode_warns_loudly(self):
        env = {"SYMEM_BROKER_SOCKET": "", "SYMEM_ALLOW_LEGACY_DIRECT": "1",
               "SYMEM_DB": "/no/existe.sqlite3", "SYMEM_CLIENT": "chat",
               "SYMEM_RIGHTS": "read"}
        with patch.dict(os.environ, env), \
                patch.object(mcp_server, "MemoryStore"), \
                patch.object(mcp_server, "make_server") as make:
            with self.assertLogs("synapsys_memory.mcp_server", level="WARNING") as logs:
                mcp_server.main()
        self.assertTrue(any("SYMEM_ALLOW_LEGACY_DIRECT" in line for line in logs.output))
        make.assert_called_once()

    def test_broker_mode_does_not_warn_about_legacy(self):
        # Sin SYMEM_ALLOW_LEGACY_DIRECT el modo heredado sigue desactivado
        # (fail closed) y no emite el aviso de compatibilidad.
        env = {"SYMEM_BROKER_SOCKET": "", "SYMEM_ALLOW_LEGACY_DIRECT": "",
               "SYMEM_DB": "/no/existe.sqlite3", "SYMEM_CLIENT": "chat",
               "SYMEM_RIGHTS": "read"}
        with patch.dict(os.environ, env, clear=False):
            os.environ.pop("SYMEM_ALLOW_LEGACY_DIRECT", None)
            with self.assertRaises(RuntimeError):
                mcp_server.main()


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Rastro del broker en Linux")
class BrokerDenialTrailTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="symem-rc8-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db = self.base / "memory.db"
        self.sock = self.base / "data.sock"
        self.admin_sock = self.base / "admin.sock"
        self.secret = secrets.token_urlsafe(48)
        self.broker = BrokerDaemon(self.db, self.sock, self.admin_sock,
                                   admin_key=self.secret)
        self.broker.start()
        self.addCleanup(self.broker.stop)

    def grant(self, session, rights, **extra):
        params = dict(session=session, client="chat", space="lab", project="A",
                      rights=rights, ttl_seconds=1800)
        params.update(extra)
        return admin_request(self.admin_sock, self.secret, "grant", **params)

    def denials(self, limit=50):
        return admin_request(self.admin_sock, self.secret, "denials", limit=limit)

    def test_readonly_denial_queryable_without_secrets(self):
        issued = self.grant("solo-read", "read")
        client = BrokerClient(self.sock, issued["token"])
        with self.assertRaises(PermissionError):
            client.remember("cuerpo-secreto-canario")
        trail = self.denials()
        entry = next(e for e in trail["entries"] if e["reason"] == "right_not_granted")
        self.assertEqual("remember", entry["action"])
        self.assertEqual("solo-read", entry["session"])
        self.assertEqual("chat", entry["client"])
        dump = json.dumps(trail, ensure_ascii=False)
        self.assertNotIn(issued["token"], dump)
        self.assertNotIn(self.secret, dump)
        self.assertNotIn("cuerpo-secreto-canario", dump)
        # El registro por stderr tampoco lleva el cuerpo ni la credencial.
        with self.assertLogs("synapsys_memory.denial_audit", level="WARNING") as logs:
            with self.assertRaises(PermissionError):
                client.update("uid-cualquiera", body="otro-canario", expected_revision=1)
        self.assertTrue(any("action=update" in line and "right_not_granted" in line
                            for line in logs.output))
        self.assertFalse(any("otro-canario" in line for line in logs.output))

    def test_invalid_credential_and_session_recorded(self):
        with self.assertRaises(PermissionError):
            request(self.sock, {"token": "corto", "action": "stats", "args": {}})
        fake = "f" * 40
        with self.assertRaises(PermissionError):
            BrokerClient(self.sock, fake).stats()
        trail = self.denials()
        reasons = [e["reason"] for e in trail["entries"]]
        self.assertIn("credential_invalid", reasons)
        self.assertIn("session_invalid", reasons)
        cred = next(e for e in trail["entries"] if e["reason"] == "credential_invalid")
        self.assertIsNone(cred["session"])
        self.assertNotIn(fake, json.dumps(trail))

    def test_context_selection_forbidden_recorded(self):
        issued = self.grant("ctx", "read")
        with self.assertRaises(PermissionError):
            request(self.sock, {"token": issued["token"], "action": "recall",
                                "args": {"query": "hola", "project": "B"}})
        entry = next(e for e in self.denials()["entries"]
                     if e["reason"] == "context_selection_forbidden")
        self.assertEqual("recall", entry["action"])
        self.assertEqual("ctx", entry["session"])

    def test_peer_uid_mismatch_recorded(self):
        issued = self.grant("uid", "read", peer_uid=os.geteuid() + 1)
        with self.assertRaises(PermissionError):
            BrokerClient(self.sock, issued["token"]).stats()
        entry = next(e for e in self.denials()["entries"]
                     if e["reason"] == "peer_uid_mismatch")
        # El rastro registra la identidad real del llamante, nunca la clave.
        self.assertEqual(os.geteuid(), entry["peer_uid"])

    def test_admin_unauthorized_recorded(self):
        wrong = "y" * 48
        with self.assertRaises(PermissionError):
            admin_request(self.admin_sock, wrong, "sessions")
        trail = self.denials()
        entry = next(e for e in trail["entries"] if e["reason"] == "admin_unauthorized")
        self.assertEqual("sessions", entry["action"])
        self.assertNotIn(wrong, json.dumps(trail))

    def test_unavailable_cross_query_audits_only_the_recipient(self):
        grant = self.grant("cross-audit", "read")
        with BrokerClient(self.sock, grant["token"]) as client:
            with self.assertRaises(PermissionError):
                client.cross_query_request("other-private-project", "private-query")
        event = self.denials()["entries"][0]
        self.assertEqual((event["reason"], event["action"], event["project"]),
                         ("cross_query_denied", "cross_query_request", "A"))
        self.assertNotIn("other-private-project", str(event))
        self.assertNotIn("private-query", str(event))

    def test_cross_query_validation_rejections_recorded_without_free_text(self):
        # MQ-01: los rechazos de validación del canal de datos (simple y multi)
        # dejan un motivo fijo; ni la consulta, ni el destino, ni el token entran.
        issued = self.grant("mq01", "read")
        client = BrokerClient(self.sock, issued["token"])
        canary = "consulta-canario-no-debe-registrarse"
        with self.assertRaises(ValueError):  # consulta demasiado larga
            client.cross_query_request("otro-proyecto", canary + "z" * 600)
        with self.assertRaises(ValueError):  # límite fuera de rango
            client.cross_query_request_multi(canary, limit=999)
        trail = self.denials()
        invalid = [e for e in trail["entries"] if e["reason"] == "cross_query_invalid"]
        self.assertEqual(2, len(invalid))
        self.assertEqual({"cross_query_request", "cross_query_request_multi"},
                         {e["action"] for e in invalid})
        dump = json.dumps(trail, ensure_ascii=False)
        self.assertNotIn(canary, dump)
        self.assertNotIn("otro-proyecto", dump)
        self.assertNotIn(issued["token"], dump)

    def test_cross_query_denied_still_covers_multi(self):
        # MQ-01: la denegación de autorización sigue cubriendo la superficie multi.
        issued = self.grant("mq01b", "read")
        client = BrokerClient(self.sock, issued["token"])
        with self.assertRaises(PermissionError):  # política registered sin pares
            client.cross_query_request_multi("consulta valida")
        event = next(e for e in self.denials()["entries"]
                     if e["reason"] == "cross_query_denied")
        self.assertEqual("cross_query_request_multi", event["action"])
        self.assertNotIn("consulta valida", json.dumps(event, ensure_ascii=False))

    def test_denials_action_validation(self):
        for bad in ({"limit": 0}, {"limit": True}, {"limit": 257}, {"extra": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                admin_request(self.admin_sock, self.secret, "denials", **bad)
        self.assertEqual(256, self.denials()["capacity"])

    def test_capabilities_advertise_denial_audit(self):
        caps = admin_request(self.admin_sock, self.secret, "capabilities")
        self.assertIn("denial-audit", caps["features"])
        # Compatibilidad: las capacidades exigidas por rc7 siguen anunciadas.
        from synapsys_memory.hermes_protocol import REQUIRED_FEATURES
        self.assertTrue(REQUIRED_FEATURES.issubset(set(caps["features"])))


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Broker local de Linux")
class BrokerRightGranularityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="symem-rc8-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db = self.base / "memory.db"
        self.sock = self.base / "data.sock"
        self.admin_sock = self.base / "admin.sock"
        self.secret = secrets.token_urlsafe(48)
        self.broker = BrokerDaemon(self.db, self.sock, self.admin_sock,
                                   admin_key=self.secret)
        self.broker.start()
        self.addCleanup(self.broker.stop)

    def grant(self, session, rights):
        return admin_request(self.admin_sock, self.secret, "grant", session=session,
                             client="chat", space="lab", project="A", rights=rights,
                             ttl_seconds=1800)

    def test_create_right_allows_remember_but_not_update(self):
        issued = self.grant("creador", "read,create")
        client = BrokerClient(self.sock, issued["token"])
        uid = client.remember("dato nuevo")["memory"]["id"]
        with self.assertRaises(PermissionError):
            client.update(uid, body="cambio", expected_revision=1)
        self.assertEqual("dato nuevo", client.get(uid)["body"])

    def test_update_right_allows_update_but_not_remember(self):
        seed = self.grant("semilla", "read,write")
        uid = BrokerClient(self.sock, seed["token"]).remember("original")["memory"]["id"]
        issued = self.grant("editor", "read,update")
        client = BrokerClient(self.sock, issued["token"])
        with self.assertRaises(PermissionError):
            client.remember("nuevo")
        self.assertEqual("corregido",
                         client.update(uid, body="corregido", expected_revision=1)["body"])

    def test_write_preserves_rc7_semantics(self):
        issued = self.grant("rc7", "read,write")
        client = BrokerClient(self.sock, issued["token"])
        uid = client.remember("como en rc7")["memory"]["id"]
        self.assertEqual("editado",
                         client.update(uid, body="editado", expected_revision=1)["body"])
        # El borrado sigue exigiendo delete, como en rc7.
        with self.assertRaises(PermissionError):
            client.forget(uid, expected_revision=2)
        with self.assertRaises(ValueError):
            self.grant("sin-write", "delete")


class BrokerCliDenialsTests(unittest.TestCase):
    def test_denials_subcommand_forwards_limit(self):
        from synapsys_memory import broker_cli
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key_file = root / "admin.key"
            key_file.write_text("k" * 64 + "\n")
            key_file.chmod(0o600)
            argv = ["--admin-key-file", str(key_file),
                    "--admin-socket", str(root / "a.sock"), "denials", "--limit", "10"]
            out = io.StringIO()
            with patch.object(broker_cli, "admin_request",
                              return_value={"capacity": 256, "stored": 0,
                                            "entries": []}) as rpc, \
                    contextlib.redirect_stdout(out):
                self.assertEqual(broker_cli.main(argv), 0)
            rpc.assert_called_once_with(root / "a.sock", "k" * 64, "denials", limit=10)
            self.assertIn("capacity", out.getvalue())


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Panel local de Linux")
class PanelDenialsTests(unittest.TestCase):
    def test_panel_client_reads_denial_trail(self):
        from synapsys_memory.admin_panel_client import PanelClient
        tmp = tempfile.TemporaryDirectory(prefix="sym-panel-rc8-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        db, data, admin = base / "memory.db", base / "data.sock", base / "admin.sock"
        key = secrets.token_urlsafe(48)
        keyfile = base / "owner.key"
        keyfile.touch(mode=0o600)
        keyfile.write_text(key + "\n")
        broker = BrokerDaemon(db, data, admin, admin_key=key)
        broker.start()
        self.addCleanup(broker.stop)
        panel = PanelClient(db, admin, keyfile)
        self.addCleanup(panel.close)
        self.assertEqual(panel.refresh(), "online")
        issued = admin_request(admin, key, "grant", session="solo-read", client="chat",
                               space="lab", project="A", rights="read")
        with self.assertRaises(PermissionError):
            BrokerClient(data, issued["token"]).remember("no autorizado")
        trail = panel.denials(limit=10)
        self.assertIn("right_not_granted",
                      {entry["reason"] for entry in trail["entries"]})
        dump = json.dumps(trail, ensure_ascii=False)
        self.assertNotIn(issued["token"], dump)
        self.assertNotIn(key, dump)


class VersionTests(unittest.TestCase):
    def test_version_is_rc14(self):
        self.assertEqual("1.0.0rc14", synapsys_memory.__version__)


if __name__ == "__main__":
    unittest.main()
