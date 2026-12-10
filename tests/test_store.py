"""Pruebas independientes: solo unittest y SQLite de Python."""

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from synapsys_memory.store import MemoryStore, _MARKER_CODE_POINTS
from synapsys_memory.cli import main


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "memory.sqlite3"
        self.db = MemoryStore(self.path, space="shared", project="synapsys")
        self.addCleanup(self.db.close)

    def test_remember_search_get_forget(self):
        saved = self.db.remember("La red de pruebas usa bloques de cuatro minutos.",
                                 title="Consenso SYPC", kind="decision", source="prueba")
        self.assertTrue(saved["created"])
        uid = saved["memory"]["id"]
        found = self.db.recall("bloques consenso")
        self.assertEqual(uid, found[0]["id"])
        self.assertEqual("decision", self.db.get(uid)["kind"])
        self.assertTrue(self.db.forget(uid))
        self.assertIsNone(self.db.get(uid))
        self.assertEqual([], self.db.recall("consenso"))
        self.assertFalse(self.db.forget(uid))

    def test_duplicate_idempotence(self):
        first = self.db.remember("Dato repetido", title="Duplicado")
        second = self.db.remember("Dato repetido", title="Duplicado")
        self.assertFalse(second["created"])
        self.assertEqual(first["memory"]["id"], second["memory"]["id"])
        self.assertEqual(1, self.db.stats()["count"])

    def test_scope_isolation(self):
        a = self.db.remember("Secreto aislado de SynapSyS", title="A")
        with MemoryStore(self.path, space="openclaw", project="synapsys") as other:
            self.assertEqual([], other.recall("Secreto"))
            self.assertIsNone(other.get(a["memory"]["id"]))
            self.assertFalse(other.forget(a["memory"]["id"]))
        with MemoryStore(self.path, space="shared", project="otro") as other:
            self.assertEqual([], other.recall("Secreto"))
        self.assertEqual(1, self.db.stats()["count"])

    def test_scoped_live_fallback_in_an_existing_project(self):
        for space, project in (("shared", "beta"), ("other", "synapsys")):
            with MemoryStore(self.path, space=space, project=project) as other:
                other.remember("foreign summary", kind="summary")
                other.remember("foreign fact")
        with patch("synapsys_memory.store._now_ms", return_value=1000):
            self.db.remember("old summary", kind="summary", ttl_days=1)
            self.db.remember("old fact", ttl_days=1)
        with patch("synapsys_memory.store._now_ms", return_value=1000 + 86_400_000):
            self.assertEqual(self.db.project_context(), {"items": []})
            for label, kind in (("first", "fact"), ("second", "episode"),
                                ("third", "preference"), ("fourth", "fact")):
                self.db.remember(label, kind=kind)
            items = self.db.project_context()["items"]
            self.assertEqual([item["excerpt"] for item in items], ["fourth", "third", "second"])
            self.assertTrue(all(not item["truncated"] for item in items))
            self.db.remember("pending work", kind="task")
            self.assertEqual([item["excerpt"] for item in self.db.project_context()["items"]],
                             ["pending work"])

    def test_selection_revisions_deterministic_order_and_bounded_unicode(self):
        with patch("synapsys_memory.store._now_ms", return_value=2000):
            for number in range(3):
                for kind in ("summary", "task", "decision"):
                    self.db.remember(f"{kind} {number}", kind=kind)
            self.db.remember("recent, unrelated fact")
            revised_id = self.db.list_recent(kind="task")[-1]["id"]
        # A long body with an embedded NUL must retain all 400 characters of
        # its excerpt. A body of exactly 400 characters must not be truncated.
        bounded = "🐉" + "\x00" + "á" * 398
        with patch("synapsys_memory.store._now_ms", return_value=3000):
            self.db.update(revised_id, body=bounded + "tail" * 4000, title="updated task",
                              expected_revision=1)
            self.db.remember("🐉" * 400, title="new summary", kind="summary")
            items = self.db.project_context()["items"]
        self.assertEqual([item["title"] for item in items],
                         ["new summary", "updated task", "task 2", "decision 2", "decision 1"])
        self.assertEqual(items[1], {"id": revised_id, "revision": 2, "kind": "task",
                                    "title": "updated task", "excerpt": bounded, "truncated": True})
        self.assertEqual(items[0]["excerpt"], "🐉" * 400)
        self.assertFalse(items[0]["truncated"])

    def test_shared_scope(self):
        saved = self.db.remember("Recuerdo accesible desde dos procesos", title="Compartido")
        with MemoryStore(self.path, space="shared", project="synapsys") as second:
            self.assertEqual(saved["memory"]["id"], second.recall("accesible")[0]["id"])

    def test_unicode_and_mcp_query_injection(self):
        self.db.remember("Configuracion de contraseñas en español", title="Tildes")
        self.assertEqual(1, len(self.db.recall("CONTRASEÑAS")))
        self.assertEqual(1, len(self.db.recall("contrasenas")))
        self.assertEqual([], self.db.recall('" OR DELETE FROM memories --'))
        self.assertEqual(1, self.db.stats()["count"])

    def test_ranking_title_relevance(self):
        self.db.remember("Palabra suelta: caché", title="Diversos")
        target = self.db.remember("Estrategia caché de resultados", title="caché")
        self.assertEqual(target["memory"]["id"], self.db.recall("caché")[0]["id"])

    def test_budget_and_limits(self):
        self.db.remember("memoria " + "a" * 7000, title="Grande")
        hits = self.db.recall("memoria", max_chars=300)
        self.assertEqual(300, len(hits[0]["body"]))
        self.assertTrue(hits[0]["truncated"])
        with self.assertRaises(ValueError):
            self.db.recall("memoria", limit=50)
        with self.assertRaises(ValueError):
            self.db.recall("memoria", max_chars=2)

    def test_recall_excerpt_centers_on_a_deep_body_match(self):
        body = "texto previo irrelevante " * 60 + " Configuración de contraseñas segura."
        uid = self.db.remember(body, title="Profundo")["memory"]["id"]
        # FTS5 folds case and diacritics, so every spelling must reach the same
        # deep match and the excerpt must stay a literal slice of the body.
        for query in ("contraseñas", "CONTRASEÑAS", "contrasenas"):
            hit = self.db.recall(query, max_chars=200)[0]
            self.assertEqual(200, len(hit["body"]))
            self.assertIn("contraseñas", hit["body"])
            self.assertNotEqual(body[:200], hit["body"])
            self.assertIn(hit["body"], body)
            self.assertTrue(hit["truncated"])
        self.assertEqual(body, self.db.get(uid)["body"])

    def test_recall_excerpt_keeps_beginning_for_title_or_tag_hit(self):
        body = ("cuerpo neutro " * 200).rstrip()
        uid = self.db.remember(body, title="Caché distribuida",
                               tags=["caché"])["memory"]["id"]
        hit = self.db.recall("caché", max_chars=200)[0]
        self.assertEqual(body[:200], hit["body"])
        self.assertTrue(hit["truncated"])
        self.assertEqual(body, self.db.get(uid)["body"])

    def test_recall_excerpt_prefers_a_match_that_fits(self):
        # An OR query can index a match too long for the budget. The first
        # match is 150 letters and the second is exactly the 100-letter
        # budget, so the excerpt must show the second one whole rather than
        # the head of the first.
        first_term = "A" * 150
        exact_term = "b" * 100
        body = first_term + " " + exact_term + " " + "cola " * 400
        self.db.remember(body, title="OR")
        hit = self.db.recall(first_term + " " + exact_term, max_chars=100)[0]
        self.assertEqual(exact_term, hit["body"])
        self.assertTrue(hit["truncated"])
        self.assertIn(hit["body"], body)

    def test_recall_excerpts_are_not_disabled_by_control_characters(self):
        # One body holds every code point offered as a marker, so the fixed
        # list is exhausted; a second body must still get its own excerpt.
        saved = {}
        hostile = "".join(chr(code) for code in _MARKER_CODE_POINTS)
        hostile += "cola " * 400 + "aguja"
        normal = "cuerpo " * 400 + "aguja"
        for title, body in (("Hostil", hostile), ("Normal", normal)):
            saved[self.db.remember(body, title=title)["memory"]["id"]] = body
        hits = self.db.recall("aguja", limit=5, max_chars=6000)
        self.assertEqual(2, len(hits))
        for hit in hits:
            original = saved[hit["id"]]
            self.assertIn("aguja", hit["body"])
            self.assertNotEqual(original[:2000], hit["body"])
            self.assertIn(hit["body"], original)
            self.assertTrue(hit["truncated"])

    def test_recall_excerpt_stays_literal_when_highlight_cannot_reproduce(self):
        # SQLite text is NUL-terminated, so highlight() cannot reproduce a body
        # with an embedded NUL. The guard must keep the literal beginning.
        body = "n" * 500 + "\x00" + "a" * 1500 + " aguja final"
        uid = self.db.remember(body, title="Nulo")["memory"]["id"]
        hit = self.db.recall("aguja", max_chars=200)[0]
        self.assertEqual(body[:200], hit["body"])
        self.assertTrue(hit["truncated"])
        self.assertEqual(body, self.db.get(uid)["body"])

    def test_update_reindexes(self):
        uid = self.db.remember("La planta es roja", title="Color")["memory"]["id"]
        updated = self.db.update(uid, body="La planta es azul", title="Color")
        self.assertEqual(uid, updated["id"])
        self.assertEqual([], self.db.recall("roja"))
        self.assertEqual(uid, self.db.recall("azul")[0]["id"])

    def test_update_duplicate_rejected(self):
        uid = self.db.remember("Primera", title="A")["memory"]["id"]
        self.db.remember("Segunda", title="B")
        with self.assertRaises(ValueError):
            self.db.update(uid, body="Segunda", title="B")
        self.assertEqual("Primera", self.db.get(uid)["body"])

    def test_update_preserves_omitted_metadata(self):
        uid = self.db.remember("Dato inicial", title="Meta",
                               tags=["alpha"], importance=2)["memory"]["id"]
        updated = self.db.update(uid, body="Dato corregido", title="Meta")
        self.assertEqual(["alpha"], updated["tags"])
        self.assertEqual(2, updated["importance"])
        self.assertEqual(2, updated["revision"])
        changed = self.db.update(uid, body="Dato corregido v2", title="Meta",
                                 tags=["beta", "gamma"], importance=5,
                                 expected_revision=2)
        self.assertEqual(["beta", "gamma"], changed["tags"])
        self.assertEqual(5, changed["importance"])
        self.assertEqual(3, changed["revision"])

    def test_ttl_expiration(self):
        with patch("synapsys_memory.store._now_ms", return_value=1_000_000):
            uid = self.db.remember("Temporal", ttl_days=1)["memory"]["id"]
        with patch("synapsys_memory.store._now_ms", return_value=1_000_000 + 2 * 86_400_000):
            self.assertIsNone(self.db.get(uid))
            self.assertEqual([], self.db.recall("Temporal"))
            self.assertEqual(0, self.db.stats()["count"])

    def test_expired_duplicate_can_be_replaced(self):
        with patch("synapsys_memory.store._now_ms", return_value=1_000_000):
            older = self.db.remember("Vuelve a guardarse", ttl_days=1)["memory"]["id"]
        with patch("synapsys_memory.store._now_ms", return_value=1_000_000 + 2 * 86_400_000):
            newer = self.db.remember("Vuelve a guardarse")
            self.assertTrue(newer["created"])
            self.assertNotEqual(older, newer["memory"]["id"])
            self.assertEqual(1, self.db.stats()["count"])

    def test_competing_identical_writes_deduplicated(self):
        errors = []
        ids = []
        def writer():
            try:
                with MemoryStore(self.path, space="shared", project="synapsys") as s:
                    ids.append(s.remember("Mismo recuerdo concurrente")["memory"]["id"])
            except Exception as err:
                errors.append(err)
        threads = [threading.Thread(target=writer) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertFalse(errors)
        self.assertEqual(1, len(set(ids)))
        self.assertEqual(1, self.db.stats()["count"])

    def test_recent_and_kind(self):
        self.db.remember("A", kind="fact")
        self.db.remember("B", kind="decision")
        self.assertEqual(1, len(self.db.list_recent(kind="decision")))
        self.assertEqual(2, len(self.db.list_recent()))
        with self.assertRaises(ValueError):
            self.db.list_recent(kind="bad")

    def test_backup_is_consistent(self):
        self.db.remember("Datos seguros en respaldo")
        copy = Path(self.tmp.name) / "copy.sqlite3"
        self.db.backup(copy)
        with MemoryStore(copy, space="shared", project="synapsys") as restored:
            self.assertEqual(1, restored.stats()["count"])
            self.assertEqual(1, len(restored.recall("respaldo")))
        with self.assertRaises(ValueError):
            self.db.backup(self.path)
        with self.assertRaises(ValueError):
            self.db.backup(copy)

    def test_validation(self):
        for bad in ("../other", "", "with space"):
            with self.assertRaises(ValueError):
                MemoryStore(self.path, space=bad)
        with self.assertRaises(ValueError):
            self.db.remember("")
        with self.assertRaises(ValueError):
            self.db.remember("texto", kind="invalido")
        with self.assertRaises(ValueError):
            self.db.remember("texto", importance=6)
        with self.assertRaises(ValueError):
            self.db.remember("texto", ttl_days=-2)
        with self.assertRaises(ValueError):
            self.db.remember("texto", tags=["a"] * 13)

    def test_concurrent_writes(self):
        errors = []
        def writer(i):
            try:
                with MemoryStore(self.path, space="shared", project="synapsys") as s:
                    for j in range(10):
                        s.remember(f"Recordatorio unico {i} {j}", title=f"{i}-{j}")
            except Exception as err:
                errors.append(err)
        threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([], errors)
        self.assertEqual(40, self.db.stats()["count"])

    def test_cli_smoke(self):
        from contextlib import redirect_stdout
        from io import StringIO
        result = StringIO()
        with redirect_stdout(result):
            self.assertEqual(0, main(["--db", str(self.path), "--space", "shared", "--project", "synapsys",
                                     "remember", "Dato desde CLI", "--title", "Terminal"]))
        saved = json.loads(result.getvalue())
        self.assertTrue(saved["created"])
        result = StringIO()
        with redirect_stdout(result):
            self.assertEqual(0, main(["--db", str(self.path), "--space", "shared", "--project", "synapsys",
                                     "update", saved["memory"]["id"], "Texto corregido"]))
        self.assertEqual("Terminal", json.loads(result.getvalue())["title"])


if __name__ == "__main__":
    unittest.main()
