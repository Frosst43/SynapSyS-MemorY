"""Vocabulario de sinónimos explícitos del propietario (relevo RC8, sección 8.2).

Determinista y sin IA: un archivo privado junto a la base amplía los términos
de la consulta con equivalentes escritos por el propietario. Sin archivo, la
búsqueda no cambia. Un archivo inválido se rechaza al abrir el almacén.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from synapsys_memory.store import (
    MAX_SYNONYM_FILE_BYTES, MemoryStore, expand_query_terms, load_synonyms,
    read_approved_bodies, synonyms_path,
)


def escribir_sinonimos(db: Path, terminos: dict) -> Path:
    destino = synonyms_path(db)
    destino.write_text(json.dumps({"version": 1, "terminos": terminos}, ensure_ascii=False),
                       encoding="utf-8")
    destino.chmod(0o600)
    return destino


@unittest.skipUnless(hasattr(os, "chmod"), "Requiere permisos POSIX")
class SinonimosTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="symem-sin-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db = self.base / "memory.sqlite3"
        self.alfa = MemoryStore(self.db, space="lab", project="alfa", actor="test")
        self.alfa.remember("El pipeline CI ejecuta las pruebas en runners Docker.",
                           title="Pipeline CI", kind="fact")
        self.alfa.remember("El instalador verifica las firmas GPG de los paquetes.",
                           title="Verificación de paquetes", kind="decision")
        self.addCleanup(self.alfa.close)

    def recall(self, query):
        return [item["title"] for item in self.alfa.recall(query, limit=5)]

    def test_sin_vocabulary_search_is_unchanged(self):
        # Sin archivo de sinónimos, la expansión léxica no existe: la consulta
        # en español con la expansión de la sigla no encuentra nada.
        self.assertFalse(synonyms_path(self.db).exists())
        self.assertEqual([], self.recall("integración continua"))
        self.assertEqual([], self.recall("installer verifies package signatures"))
        # Una coincidencia literal sí funciona.
        self.assertEqual(["Pipeline CI"], self.recall("pipeline CI"))

    def test_vocabulary_expands_query_deterministically(self):
        escribir_sinonimos(self.db, {"integracion": ["ci"], "integration": ["ci"]})
        reopened = MemoryStore(self.db, space="lab", project="alfa", actor="test")
        self.addCleanup(reopened.close)
        first = [item["title"] for item in reopened.recall("integración continua", limit=5)]
        second = [item["title"] for item in reopened.recall("integración continua", limit=5)]
        self.assertEqual(["Pipeline CI"], first)
        self.assertEqual(first, second)  # orden repetible

    def test_invalid_vocabulary_is_rejected_at_open(self):
        destino = synonyms_path(self.db)
        destino.write_text(json.dumps({"version": 2, "terminos": {}}), encoding="utf-8")
        destino.chmod(0o600)
        with self.assertRaises(ValueError):
            MemoryStore(self.db, space="lab", project="alfa", actor="test")

    def test_duplicate_json_keys_in_vocabulary_are_rejected(self):
        # MQ-02: el parser estricto rechaza claves JSON duplicadas (como hace la
        # política de consultas cruzadas); ya no gana la última clave.
        destino = synonyms_path(self.db)
        destino.write_text('{"version": 1, "version": 1, "terminos": {"a": ["b"]}}',
                           encoding="utf-8")
        destino.chmod(0o600)
        with self.assertRaises(ValueError):
            MemoryStore(self.db, space="lab", project="alfa", actor="test")

    def test_terms_are_normalized_like_the_index(self):
        # El archivo usa la forma con diacrítico; la consulta, sin él. La
        # expansión solo funciona si la normalización iguala ambas formas.
        escribir_sinonimos(self.db, {"integración": ["ci"]})
        reopened = MemoryStore(self.db, space="lab", project="alfa", actor="test")
        self.addCleanup(reopened.close)
        found = [item["title"] for item in reopened.recall("integracion", limit=5)]
        self.assertIn("Pipeline CI", found)

    def test_read_approved_bodies_uses_the_vocabulary(self):
        escribir_sinonimos(self.db, {"installer": ["instalador"], "signatures": ["firmas"]})
        bodies = read_approved_bodies(self.db, space="lab", project="alfa",
                                      query="installer signatures", limit=5)
        self.assertTrue(bodies)
        self.assertIn("instalador", bodies[0])

    def test_expand_query_terms_caps_and_dedups(self):
        synonyms = {"a": ("b", "c"), "d": ("e",)}
        self.assertEqual(["a", "b", "c"], expand_query_terms(["a"], synonyms))
        self.assertEqual(["a"], expand_query_terms(["a"], {}))
        # El término base repetido se deduplica; la expansión se aplica una vez.
        self.assertEqual(["a", "b", "c"], expand_query_terms(["a", "a"], synonyms))
        many = [f"t{i}" for i in range(30)]
        self.assertLessEqual(len(expand_query_terms(many, {})), 12)
        big = {"t0": tuple(f"x{i}" for i in range(30))}
        self.assertLessEqual(len(expand_query_terms(["t0"], big)), 24)

    # ---- MQ-03.1: archivos de sinónimos adversarios (conservar el rechazo) ----

    def test_symlinked_vocabulary_is_rejected(self):
        target = self.base / "real-sin.json"
        target.write_text(json.dumps({"version": 1, "terminos": {"a": ["b"]}}),
                          encoding="utf-8")
        target.chmod(0o600)
        os.symlink(target, synonyms_path(self.db))
        with self.assertRaises(ValueError):
            MemoryStore(self.db, space="lab", project="alfa", actor="test")

    def test_oversized_vocabulary_is_rejected(self):
        # read_private comprueba el tamaño antes de interpretar el contenido.
        destino = synonyms_path(self.db)
        destino.write_bytes(b"x" * (MAX_SYNONYM_FILE_BYTES + 1024))
        destino.chmod(0o600)
        with self.assertRaises(ValueError):
            MemoryStore(self.db, space="lab", project="alfa", actor="test")

    def test_non_private_vocabulary_is_rejected(self):
        destino = escribir_sinonimos(self.db, {"a": ["b"]})
        destino.chmod(0o644)  # legible por grupo: no privado
        with self.assertRaises(ValueError):
            MemoryStore(self.db, space="lab", project="alfa", actor="test")

    def test_smem_env_vocabulary_is_loaded_and_fails_closed(self):
        # MQ-03: SYMEM_SYNONYMS carga un archivo privado válido y rechaza uno
        # malformado (fail-closed), sin necesidad de archivo junto a la base.
        custom = self.base / "custom-sin.json"
        custom.write_text(json.dumps({"version": 1, "terminos": {"integracion": ["ci"]}}),
                          encoding="utf-8")
        custom.chmod(0o600)
        self.assertFalse(synonyms_path(self.db).exists())
        with patch.dict(os.environ, {"SYMEM_SYNONYMS": str(custom)}):
            store = MemoryStore(self.db, space="lab", project="alfa", actor="test")
            found = [item["title"] for item in store.recall("integración continua", limit=5)]
            store.close()
        self.assertIn("Pipeline CI", found)
        bad = self.base / "bad-sin.json"
        bad.write_text(json.dumps({"version": 9, "terminos": {}}), encoding="utf-8")
        bad.chmod(0o600)
        with patch.dict(os.environ, {"SYMEM_SYNONYMS": str(bad)}):
            with self.assertRaises(ValueError):
                MemoryStore(self.db, space="lab", project="alfa", actor="test")

    # ---- MQ-03.2: la expansión no filtra entre proyectos ----

    def test_synonym_expansion_does_not_leak_across_projects(self):
        with MemoryStore(self.db, space="lab", project="beta", actor="test") as beta:
            beta.remember("The installer verifies signatures.", title="Beta note",
                          kind="fact")
        escribir_sinonimos(self.db, {"installer": ["instalador"], "instalador": ["installer"]})
        alfa = read_approved_bodies(self.db, space="lab", project="alfa",
                                    query="installer", limit=5)
        self.assertTrue(alfa)
        self.assertTrue(any("instalador" in body for body in alfa))
        self.assertFalse(any("signatures" in body for body in alfa),
                         "fuga de contenido de beta hacia alfa")
        beta_bodies = read_approved_bodies(self.db, space="lab", project="beta",
                                           query="instalador", limit=5)
        self.assertTrue(beta_bodies)
        self.assertTrue(any("signatures" in body for body in beta_bodies))
        self.assertFalse(any("paquetes" in body or "GPG" in body for body in beta_bodies),
                         "fuga de contenido de alfa hacia beta")


if __name__ == "__main__":
    unittest.main()