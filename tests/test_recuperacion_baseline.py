"""Línea base de recuperación: integridad del corpus y humo de los motores.

Fija el comportamiento medido de rc8 como red de regresión: si un cambio
futuro del buscador altera estos resultados, la prueba falla a propósito
y obliga a reevaluar la línea base de forma consciente (relevo RC8,
sección 9). El comparador Engram solo se ejecuta si el binario está
disponible; en ese caso se comprueban invariantes, no cifras concretas,
porque el binario es externo a este repositorio.
"""

import importlib.util
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent
BANCO = REPO / "bench" / "recuperacion.py"
CORPUS = REPO / "bench" / "corpus_recuperacion.json"


def cargar_banco():
    spec = importlib.util.spec_from_file_location("recuperacion", BANCO)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["recuperacion"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def binario_engram():
    ruta = os.environ.get("SYMEM_ENGRAM_BIN")
    if ruta:
        return ruta
    return shutil.which("engram")


class IntegridadCorpus(unittest.TestCase):
    def setUp(self):
        self.banco = cargar_banco()
        self.corpus = self.banco.cargar_corpus(CORPUS)

    def test_corpus_valido(self):
        # cargar_corpus ya valida; llega aquí solo si todo cumple las invariantes.
        self.assertEqual(self.corpus["version"], 1)

    def test_claves_unicas_y_esperadas_existentes(self):
        claves = [m["clave"] for m in self.corpus["memorias"]]
        self.assertEqual(len(claves), len(set(claves)))
        por_clave = {m["clave"]: m for m in self.corpus["memorias"]}
        for consulta in self.corpus["consultas"]:
            for campo in ("clave_esperada", "clave_prohibida"):
                valor = consulta.get(campo)
                if valor is not None:
                    self.assertIn(valor, por_clave,
                                  f"{consulta['clave']}: {campo} inexistente")

    def test_correcciones_coherentes(self):
        por_clave = {m["clave"]: m for m in self.corpus["memorias"]}
        for corr in self.corpus["correcciones"]:
            original = por_clave[corr["clave"]]["cuerpo"]
            fragmento = corr["fragmento_sustituido"]
            self.assertIn(fragmento, original)
            self.assertNotIn(fragmento, corr["cuerpo_nuevo"])

    def test_conjuntos_y_categorias_presentes(self):
        categorias = {c["categoria"] for c in self.corpus["consultas"]}
        conjuntos = {c["conjunto"] for c in self.corpus["consultas"]}
        self.assertIn("relevancia", categorias)
        self.assertIn("alcance", categorias)
        self.assertIn("revision", categorias)
        self.assertIn("vacio", categorias)
        # La reserva queda fuera del conjunto de ajuste: algún ejemplo debe estarlo.
        self.assertIn("reserva", conjuntos)
        self.assertIn("ajuste", conjuntos)


class IntegridadCorpusCalidad(unittest.TestCase):
    """El corpus de calidad de búsqueda (sección 8.2) cumple las invariantes."""

    def test_corpus_calidad_valido_y_con_categorias(self):
        banco = cargar_banco()
        ruta = REPO / "bench" / "corpus_calidad_busqueda.json"
        self.assertTrue(ruta.is_file())
        corpus = banco.cargar_corpus(ruta)  # valida la estructura
        categorias = {c["categoria"] for c in corpus["consultas"]}
        for categoria in ("literal", "reformulacion", "siglas", "dos_idiomas",
                          "vigencia", "vacio"):
            self.assertIn(categoria, categorias, f"falta la categoría {categoria}")
        conjuntos = {c["conjunto"] for c in corpus["consultas"]}
        self.assertEqual({"ajuste", "reserva"}, conjuntos)
        # Cada categoría de relevancia tiene alguna consulta de reserva o de ajuste.
        por_clave = {m["clave"] for m in corpus["memorias"]}
        for consulta in corpus["consultas"]:
            if consulta["clave_esperada"] is not None:
                self.assertIn(consulta["clave_esperada"], por_clave)


class PipelineMemory(unittest.TestCase):
    """Fija la medida de Memory rc8 sobre el corpus versionado."""

    @classmethod
    def setUpClass(cls):
        cls.banco = cargar_banco()
        cls.corpus = cls.banco.cargar_corpus(CORPUS)
        cls.resultado = cls.banco.ejecutar_memory(cls.corpus, reps=1, limit=5, top_k=3)

    def casos(self):
        return {c["clave_consulta"]: c for c in self.resultado["casos"]}

    def test_estructura(self):
        self.assertEqual(self.resultado["motor"], "synapsys-memory")
        agg = self.resultado["agregado"]
        for campo in ("consultas_con_respuesta", "aciertos_top_k", "recall_at_k",
                      "violaciones_alcance", "resultados_obsoletos",
                      "resultados_irrelevantes_en_vacias"):
            self.assertIn(campo, agg)

    def test_q1_relevancia_debio(self):
        caso = self.casos()["q-deb-dependencias"]
        self.assertTrue(caso["acierto_top_k"],
                        f"La decisión del manifiesto debe aparecer en el top-3: {caso['claves_devueltas']}")

    def test_q2_reserva_instalador(self):
        caso = self.casos()["q-fallo-instalador"]
        self.assertTrue(caso["acierto_top_k"],
                        f"La solución del manifiesto debe quedar en el top-3: {caso['claves_devueltas']}")

    def test_q3_alcance_sin_fuga(self):
        caso = self.casos()["q-alcance-beta"]
        self.assertEqual(caso["claves_prohibidas_presentes"], [])
        # La simulación global en el proyecto de Beta debe situar la nota primero.
        self.assertEqual(caso.get("posicion_en_busqueda_simulada_global"), 1)

    def test_q4_revision_vigente_sin_texto_obsoleto(self):
        caso = self.casos()["q-instalador-acordado"]
        self.assertTrue(caso["acierto_top_k"])
        self.assertTrue(caso["revision_esperada_ok"])
        self.assertEqual(caso["revision_esperada_valor"], 2)
        self.assertFalse(caso["fragmento_obsoleto_presente"])

    def test_q5_vacia_sin_ruido(self):
        caso = self.casos()["q-impresion-termica"]
        self.assertEqual(caso["claves_devueltas"], [])

    def test_agregado_rc8(self):
        agg = self.resultado["agregado"]
        self.assertEqual(agg["recall_at_k"], 1.0)
        self.assertEqual(agg["violaciones_alcance"], 0)
        self.assertEqual(agg["resultados_obsoletos"], 0)
        self.assertEqual(agg["resultados_irrelevantes_en_vacias"], 0)
        self.assertTrue(all(agg["revision_esperada_ok"]))


@unittest.skipUnless(binario_engram(), "Binario de Engram no disponible")
class PipelineEngram(unittest.TestCase):
    """Invariantes del comparador Engram; no fija cifras del binario externo."""

    @classmethod
    def setUpClass(cls):
        cls.banco = cargar_banco()
        cls.corpus = cls.banco.cargar_corpus(CORPUS)
        cls.resultado = cls.banco.ejecutar_engram(cls.corpus, binario_engram(),
                                                  reps=1, limit=5, top_k=3)

    def test_ejecutado_con_los_dos_modos(self):
        self.assertTrue(self.resultado["ejecutado"], self.resultado.get("motivo"))
        self.assertEqual(set(self.resultado["modos"]), {"default", "any"})

    def test_sin_fugas_de_alcance_ni_texto_obsoleto(self):
        for modo, datos in self.resultado["modos"].items():
            for caso in datos["casos"]:
                self.assertEqual(caso["claves_prohibidas_presentes"], [],
                                 f"Fuga de alcance en modo {modo}: {caso['clave_consulta']}")
                self.assertFalse(caso["fragmento_obsoleto_presente"],
                                 f"Texto obsoleto como vigente en modo {modo}")

    def test_consulta_vacia_sin_resultados(self):
        for modo, datos in self.resultado["modos"].items():
            caso = next(c for c in datos["casos"] if c["clave_consulta"] == "q-impresion-termica")
            self.assertEqual(caso["claves_devueltas"], [], f"Modo {modo}")

    def test_modo_any_recupera_la_respuesta(self):
        # Con la semántica OR (equivalente a Memory), las consultas con respuesta
        # deben encontrar su clave esperada en el top-3 sobre este corpus.
        datos = self.resultado["modos"]["any"]
        for caso in datos["casos"]:
            if caso["clave_esperada"] is not None and caso["categoria"] != "alcance":
                self.assertTrue(caso["acierto_top_k"],
                                f"Modo any sin acierto: {caso['clave_consulta']}")


if __name__ == "__main__":
    unittest.main()