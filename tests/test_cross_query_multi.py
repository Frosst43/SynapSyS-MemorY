"""Consulta entre proyectos a varios destinos: criterios de aceptación del relevo RC8 §8.1.

Un proyecto elegido aporta la respuesta; uno excluido con idénticas palabras
no aporta contenido ni indicios de su existencia; cancelar, caducar o consumir
la aprobación impide recoger más; dos recogidas concurrentes producen como
máximo una entrega; el presupuesto es único para el conjunto; la escritura
sigue vinculada al proyecto de origen. Fixture temporal con datos sintéticos.
"""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import importlib.util
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from synapsys_memory import mcp_server
from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request, request
from synapsys_memory.cross_query import CrossQueryPolicy, response_size
from synapsys_memory.policy import ConnectorPolicy
from synapsys_memory.store import MemoryStore, read_approved_bodies

MCP_AVAILABLE = importlib.util.find_spec("mcp") is not None
SPACE = "private"
B = "proyecto-b"        # proyecto receptor (solicitante)
A = "proyecto-a"        # fuente elegida
G = "proyecto-gamma"    # segunda fuente elegida
X = "proyecto-excluido" # fuente excluida con texto idéntico al de A

QUERY = "¿qué formato de exportación se acordó?"
BODY_A = "Formato de exportacion acordado: JSONL."
BODY_G = "Formato de respaldo acordado: CSV diario."
BODY_X = "Formato de exportacion acordado: JSONL."  # gemelo exacto de BODY_A
TSV_A = "Formato de exportacion adicional: TSV."
ZIP_G = "Formato de respaldo semanal: ZIP."


def registered_policy():
    return CrossQueryPolicy.from_dict({
        "version": 1,
        "projects": [{"space": SPACE, "project": name, "root": root} for name, root in (
            (A, "SynapSyS-MemorY"), (B, "SynapSyS-MemorY"),
            (G, "SYPcoin"), (X, "SynapSyS-MemorY"))],
        # Solo b puede pedir a a; gamma y excluido no están autorizados.
        "allow": [{"space": SPACE, "from": B, "to": A}],
    })


class FakeFastMCP:
    """Doble de registro de herramientas; no es el protocolo MCP real."""

    def __init__(self, name, instructions):
        self.tools = {}

    def tool(self, **options):
        def register(func):
            self.tools[func.__name__] = func
            return func
        return register


def fake_mcp(store, rights="read,write"):
    modules = {name: types.ModuleType(name)
               for name in ("mcp", "mcp.server", "mcp.server.fastmcp")}
    modules["mcp.server.fastmcp"].FastMCP = FakeFastMCP
    modules["mcp.types"] = types.SimpleNamespace(ToolAnnotations=types.SimpleNamespace)
    with patch.dict(sys_modules(), modules):
        return mcp_server.make_server(store, ConnectorPolicy.from_values("test", rights))


def sys_modules():
    import sys
    return sys.modules


@unittest.skipUnless(hasattr(socket, "AF_UNIX"), "Requires Unix sockets")
class MultiCrossQueryTests(unittest.TestCase):
    def setUp(self, policy=None):
        tmp = tempfile.TemporaryDirectory(prefix="symem-multi-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db = self.base / "memory.db"
        self.data = self.base / "data.sock"
        self.admin_socket = self.base / "admin.sock"
        self.key = secrets.token_urlsafe(48)
        self.keyfile = self.base / "admin.key"
        self.keyfile.write_text(self.key + "\n", encoding="ascii")
        self.keyfile.chmod(0o600)
        self.broker = BrokerDaemon(
            self.db, self.data, self.admin_socket, admin_key=self.key,
            cross_query_policy=policy or CrossQueryPolicy.owner_approved())
        self.broker.start()
        self.addCleanup(self.broker.stop)
        self.b, self.b_token = self.grant("B", B)

    def grant(self, session, project, rights="read,write", space=SPACE):
        token = self.admin("grant", session=session, project=project, client="test",
                           rights=rights, space=space)["token"]
        return BrokerClient(self.data, token), token

    def admin(self, action, **args):
        return admin_request(self.admin_socket, self.key, action, **args)

    def seed(self, project, *bodies):
        with MemoryStore(self.db, space=SPACE, project=project, actor="test") as store:
            for body in bodies:
                store.remember(body, title="Nota de formato", kind="fact")

    def pending_multi(self, **opts):
        return self.b.cross_query_request_multi(QUERY, **opts)["request_id"]

    def show(self, rid):
        return self.admin("cross_query_show", request_id=rid)

    def approve(self, rid, destinations, show_origin_labels=False):
        review = self.show(rid)
        return self.admin("cross_query_approve", request_id=rid,
                          review_digest=review["review_digest"],
                          destinations=destinations,
                          show_origin_labels=show_origin_labels)

    # ---------------------------------------------------------- solicitud

    def test_request_shape_and_no_database_creation(self):
        # La solicitud no abre SQLite ni revela existencia de proyectos.
        req = self.b.cross_query_request_multi(QUERY, limit=2, max_bytes=1024,
                                               ttl_seconds=60)
        self.assertEqual({"request_id", "state", "expires_at"}, set(req))
        self.assertEqual("pending", req["state"])
        self.assertFalse(self.db.exists())
        rid = req["request_id"]
        view = self.show(rid)
        self.assertEqual("multi", view["kind"])
        self.assertIsNone(view["destinations"])
        self.assertFalse(self.db.exists())
        self.approve(rid, [A])
        self.assertEqual({"extracts": []}, self.b.cross_query_collect(rid))
        self.assertFalse(self.db.exists())

    def test_suggestions_are_hints_not_existence_proof(self):
        # El agente no necesita enumerar los proyectos: las sugerencias son
        # pistas para el propietario y no se comprueba su existencia.
        rid = self.pending_multi(suggestions=["proyecto-inexistente", A])
        view = self.show(rid)
        self.assertEqual(["proyecto-inexistente", A], view["suggestions"])
        self.seed(A, BODY_A)
        self.approve(rid, [A])
        self.assertEqual({"extracts": [BODY_A]}, self.b.cross_query_collect(rid))

    # ---------------------------------------------------------- aceptación principal

    def test_chosen_project_contributes_and_second_collect_denied(self):
        self.seed(A, BODY_A)
        rid = self.pending_multi()
        self.approve(rid, [A])
        self.assertEqual({"extracts": [BODY_A]}, self.b.cross_query_collect(rid))
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(rid)

    def test_excluded_project_leaves_no_trace(self):
        # X contiene texto idéntico al de A pero no está entre los destinos:
        # no aporta contenido ni indicios de su existencia.
        self.seed(A, BODY_A)
        self.seed(X, BODY_X)
        rid = self.pending_multi()
        self.approve(rid, [A])
        result = self.b.cross_query_collect(rid)
        self.assertEqual({"extracts": [BODY_A]}, result)
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(X, serialized)

    def test_merge_is_round_robin_and_reproducible(self):
        self.seed(A, BODY_A, TSV_A)
        self.seed(G, BODY_G, ZIP_G)
        results = []
        for _ in range(2):
            rid = self.pending_multi(limit=4)
            self.approve(rid, [A, G])
            results.append(self.b.cross_query_collect(rid)["extracts"])
        first, second = results
        self.assertEqual(first, second)  # mismo conjunto aprobado, mismo orden
        self.assertEqual(4, len(first))
        # Ronda 0: el primer extracto de cada fuente, en orden de destino.
        self.assertIn("exportacion", first[0])  # procede de A
        self.assertIn("respaldo", first[1])     # procede de G

    def test_single_budget_applies_to_the_whole_set(self):
        self.seed(A, BODY_A, TSV_A, "Otro formato: XML.")
        self.seed(G, BODY_G, ZIP_G, "Otro respaldo: TAR.")
        rid = self.pending_multi(limit=2, max_bytes=2048)
        self.approve(rid, [A, G])
        extracts = self.b.cross_query_collect(rid)["extracts"]
        self.assertLessEqual(len(extracts), 2)
        self.assertLessEqual(response_size(extracts), 2048)

    def test_origin_labels_follow_the_owner_choice(self):
        self.seed(A, BODY_A)
        self.seed(G, BODY_G)
        rid = self.pending_multi(limit=2)
        self.approve(rid, [A, G], show_origin_labels=True)
        extracts = self.b.cross_query_collect(rid)["extracts"]
        self.assertEqual(2, len(extracts))
        for entry in extracts:
            self.assertEqual({"project", "text"}, set(entry))
            self.assertIn(entry["project"], (A, G))
        rid = self.pending_multi(limit=2)
        self.approve(rid, [A, G], show_origin_labels=False)
        extracts = self.b.cross_query_collect(rid)["extracts"]
        self.assertTrue(all(isinstance(entry, str) for entry in extracts))

    def test_withdrawn_source_contributes_nothing_and_leaves_no_trace(self):
        self.seed(A, BODY_A)
        self.seed(X, BODY_X)
        rid = self.pending_multi()
        self.approve(rid, [A, X])
        # La fuente X se retira (se borran sus recuerdos) antes de recoger.
        with MemoryStore(self.db, space=SPACE, project=X, actor="test") as store:
            for item in store.list_recent(limit=10):
                store.forget(item["id"], expected_revision=item["revision"])
        self.assertEqual({"extracts": [BODY_A]}, self.b.cross_query_collect(rid))

    # ---------------------------------------------------------- control de la aprobación

    def test_cancel_blocks_collection(self):
        rid = self.pending_multi()
        self.admin("cross_query_cancel", request_id=rid)
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(rid)
        self.assertEqual([], self.admin("cross_query_list"))

    def test_expiry_blocks_collection(self):
        rid = self.pending_multi(ttl_seconds=5)
        self.approve(rid, [A])
        clock = types.SimpleNamespace(time=lambda: time.time() + 6, monotonic=time.monotonic)
        with patch("synapsys_memory.cross_query.time", clock):
            with self.assertRaises(PermissionError):
                self.b.cross_query_collect(rid)

    def test_concurrent_collect_delivers_at_most_once(self):
        self.seed(A, BODY_A)
        self.seed(G, BODY_G)
        rid = self.pending_multi(limit=2)
        self.approve(rid, [A, G])
        start = threading.Barrier(2)

        def collect():
            start.wait(timeout=3)
            try:
                return self.b.cross_query_collect(rid)
            except PermissionError:
                return None

        with patch("synapsys_memory.broker.read_approved_bodies",
                   wraps=read_approved_bodies) as search:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(collect) for _ in range(2)]
                results = [f.result(timeout=5) for f in futures]
        # Una única entrega; la búsqueda solo se ejecuta para la recogida ganadora.
        self.assertEqual(1, sum(1 for r in results if r is not None))
        self.assertEqual(2, search.call_count)  # dos destinos, una sola recogida
        with self.assertRaises(PermissionError):
            self.b.cross_query_collect(rid)

    def test_collect_cannot_change_the_query(self):
        self.seed(A, BODY_A)
        rid = self.pending_multi()
        self.approve(rid, [A])
        with self.assertRaises((PermissionError, ValueError)):
            request(self.data, {"token": self.b_token, "action": "cross_query_collect",
                                "args": {"request_id": rid, "query": "otra consulta"}})
        # La aprobación sigue vigente para su consulta exacta.
        self.assertEqual({"extracts": [BODY_A]}, self.b.cross_query_collect(rid))

    def test_write_stays_in_the_recipient_project(self):
        self.seed(A, BODY_A)
        rid = self.pending_multi()
        self.approve(rid, [A])
        self.b.cross_query_collect(rid)
        written = self.b.remember("Conclusión propia en B", kind="fact")
        self.assertEqual(B, written["memory"]["project"])
        with MemoryStore(self.db, space=SPACE, project=A, actor="test") as store:
            self.assertEqual(1, store.stats()["count"])
        self.assertEqual([], self.b.recall("JSONL"))  # el extracto no se guarda solo

    # ---------------------------------------------------------- MCP

    @unittest.skipUnless(MCP_AVAILABLE, "MCP extra no instalado")
    def test_mcp_tool_exposure_and_permissions(self):
        server = fake_mcp(self.b, "read,write")
        self.assertIn("memory_cross_query_request_multi", server.tools)
        self.assertIn("memory_cross_query_collect", server.tools)
        req = server.tools["memory_cross_query_request_multi"](QUERY, 3, 4096, 120, None)
        self.assertEqual("pending", req["state"])
        write_only = fake_mcp(self.b, "write")
        self.assertNotIn("memory_cross_query_request_multi", write_only.tools)
        self.assertNotIn("memory_cross_query_collect", write_only.tools)

    @unittest.skipUnless(MCP_AVAILABLE, "MCP extra no instalado")
    def test_real_mcp_stdio_multi_roundtrip(self):
        """El subprocess MCP real (no el doble) recorre toda la ruta multi."""
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self.seed(A, BODY_A)
        env = {"PATH": os.defpath, "LANG": "C.UTF-8",
               "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
               "PYTHONDONTWRITEBYTECODE": "1",
               "SYMEM_BROKER_SOCKET": str(self.data),
               "SYMEM_SESSION_TOKEN": self.b_token,
               "SYMEM_ALLOW_LEGACY_DIRECT": "0"}
        params = StdioServerParameters(command=sys.executable,
                                       args=["-m", "synapsys_memory.mcp_server"], env=env)

        async def run():
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tools = {t.name for t in (await session.list_tools()).tools}
                    self.assertIn("memory_cross_query_request_multi", tools)
                    self.assertIn("memory_cross_query_collect", tools)
                    self.assertFalse(any("approve" in t or "admin" in t for t in tools))
                    req = await session.call_tool("memory_cross_query_request_multi", {
                        "query": QUERY, "limit": 2, "max_bytes": 2048})
                    self.assertFalse(req.isError, str(req))
                    pending = req.structuredContent or json.loads(req.content[0].text)
                    rid = pending["request_id"]
                    self.assertEqual("pending", pending["state"])
                    denied = await session.call_tool("memory_cross_query_collect",
                                                     {"request_id": rid})
                    self.assertTrue(denied.isError)
                    # El propietario aprueba el conjunto exacto desde el socket admin.
                    review = self.show(rid)
                    self.admin("cross_query_approve", request_id=rid,
                               review_digest=review["review_digest"],
                               destinations=[A], show_origin_labels=True)
                    result = await session.call_tool("memory_cross_query_collect",
                                                     {"request_id": rid})
                    self.assertFalse(result.isError, str(result))
                    self.assertIsNone(result.structuredContent)
                    extracts = json.loads(result.content[0].text)["extracts"]
                    self.assertEqual([{"project": A, "text": BODY_A}], extracts)
                    second = await session.call_tool("memory_cross_query_collect",
                                                     {"request_id": rid})
                    self.assertTrue(second.isError)

        asyncio.run(asyncio.wait_for(run(), timeout=30))

    # ---------------------------------------------------------- modo registered

    def test_registered_mode_constrains_approved_destinations(self):
        tmp = tempfile.TemporaryDirectory(prefix="symem-multi-reg-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        db = base / "memory.db"
        data_socket = base / "data.sock"
        admin_socket = base / "admin.sock"
        broker = BrokerDaemon(db, data_socket, admin_socket, admin_key=self.key,
                              cross_query_policy=registered_policy())
        broker.start()
        self.addCleanup(broker.stop)

        def admin(action, **args):
            return admin_request(admin_socket, self.key, action, **args)

        token = admin("grant", session="B", project=B, client="test",
                      rights="read,write", space=SPACE)["token"]
        client = BrokerClient(data_socket, token)
        with MemoryStore(db, space=SPACE, project=A, actor="test") as store:
            store.remember(BODY_A, kind="fact")
        with MemoryStore(db, space=SPACE, project=G, actor="test") as store:
            store.remember(BODY_G, kind="fact")
        rid = client.cross_query_request_multi(QUERY)["request_id"]
        view = admin("cross_query_show", request_id=rid)
        self.assertEqual([A], view["candidate_projects"])
        # Gamma no está autorizado por la política: la aprobación se rechaza.
        review = admin("cross_query_show", request_id=rid)
        with self.assertRaises(PermissionError):
            admin("cross_query_approve", request_id=rid,
                  review_digest=review["review_digest"], destinations=[G],
                  show_origin_labels=False)
        review = admin("cross_query_show", request_id=rid)
        admin("cross_query_approve", request_id=rid, review_digest=review["review_digest"],
              destinations=[A], show_origin_labels=False)
        self.assertEqual({"extracts": [BODY_A]}, client.cross_query_collect(rid))

    # ---------------------------------------------------------- MQ-03: adversarios

    def _send_raw(self, msg: dict) -> dict:
        """Envía un mensaje JSON por el socket de datos con escapes ASCII.

        ``request()`` serializa con ``ensure_ascii=False`` y no podría transportar
        un surrogado suelto; este ayudante lo escapa (``ensure_ascii=True``) para
        ejercitar la validación estricta del broker sobre el cable real.
        """
        raw = (json.dumps(msg, ensure_ascii=True) + "\n").encode("ascii")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.connect(str(self.data))
            sock.sendall(raw)
            chunks = bytearray()
            while not chunks.endswith(b"\n"):
                part = sock.recv(65536)
                if not part:
                    break
                chunks.extend(part)
        return json.loads(bytes(chunks))

    def test_lone_surrogates_rejected_in_cross_query_requests(self):
        # MQ-03: un surrogado suelto en la consulta se rechaza con un error de
        # validación tanto en la acción de un destino como en la multi, y no deja
        # petición pendiente.
        surrogate = "\ud800"
        for action, args in (
            ("cross_query_request", {"source_project": A, "query": surrogate}),
            ("cross_query_request_multi", {"query": surrogate}),
        ):
            with self.subTest(action=action):
                resp = self._send_raw({"token": self.b_token, "action": action,
                                       "args": args})
                self.assertFalse(resp["ok"])
                self.assertEqual("validation", resp.get("error"))
        self.assertEqual([], self.admin("cross_query_list"))

    def test_multi_approval_requires_exact_field_set(self):
        # MQ-03: la aprobación multi exige exactamente sus campos (los sobrantes
        # o faltantes se rechazan y no alteran el estado); una petición de un solo
        # destino no admite los campos de destinos del multi.
        rid = self.pending_multi()
        review = self.show(rid)
        base = {"request_id": rid, "review_digest": review["review_digest"],
                "destinations": [A], "show_origin_labels": False}
        with self.assertRaises(ValueError):  # campo sobrante
            self.admin("cross_query_approve", **{**base, "extra": 1})
        missing = {k: v for k, v in base.items() if k != "destinations"}
        with self.assertRaises(ValueError):  # campo faltante
            self.admin("cross_query_approve", **missing)
        # Los rechazos no consumen ni aprueban: la petición sigue pendiente.
        self.assertEqual("pending", self.show(rid)["state"])
        # Una petición simple no acepta los campos de destinos del multi.
        single = self.b.cross_query_request(A, QUERY)["request_id"]
        s_review = self.show(single)
        with self.assertRaises(ValueError):
            self.admin("cross_query_approve", request_id=single,
                       review_digest=s_review["review_digest"], destinations=[A],
                       show_origin_labels=False)


if __name__ == "__main__":
    unittest.main()