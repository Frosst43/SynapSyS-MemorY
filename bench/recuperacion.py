"""Línea base de recuperación de SynapSyS-MemorY (relevo RC8, sección 9).

Mide, sin modelo y sobre bases temporales nuevas, con qué frecuencia la
solución vigente aparece entre los ``top_k`` primeros resultados de una
consulta y cuánto cuesta encontrarla. Complementa a ``benchmark.py``, que
mide inserciones y latencia sobre datos sintéticos.

El corpus versionado vive en ``corpus_recuperacion.json`` junto a este
archivo: claves lógicas estables, respuestas esperadas y ámbito explícito,
con datos inventados que se pueden publicar. Algunas consultas están
marcadas como ``reserva``: quedan fuera del conjunto de ajuste para que
las mejoras futuras del buscador se verifiquen fuera de los ejemplos con
los que se afinaron.

Uso desde el checkout que contiene ``pyproject.toml``::

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python bench/recuperacion.py \
        [--out resultado.json] [--reps 10] [--limit 5] [--top-k 3] \
        [--corpus bench/corpus_recuperacion.json] \
        [--engram-bin RUTA] [--no-engram] [--keep-temp DIRECTORIO]

Sin ``--out`` el JSON completo se escribe por stdout y el resumen por
stderr. El comparador Engram se ejecuta si se indica ``--engram-bin`` o
hay un ``engram`` en el PATH; con ``--no-engram`` se omite y la medida de
Memory se entrega igualmente, señalando el comparador no ejecutado.

Cada motor abre su propia base temporal. Para Engram se fija
``ENGRAM_DATA_DIR`` en la carpeta temporal privada antes de iniciar el
proceso, la sincronización en la nube queda desactivada y se usan
proyectos de ensayo; las bases habituales del propietario y el perfil
normal quedan fuera de la medida.

El comparador Engram habla MCP por stdio (el flujo soportado de esa
versión para agentes) y ejecuta cada consulta en dos configuraciones:
``default`` (sin ``match_mode``; Engram exige que todos los términos
coincidan, FTS5 AND) y ``any`` (basta un término; equivale a la
semántica OR de ``MemoryStore.recall``). Si el binario no está
disponible, el resultado lo señala.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import synapsys_memory
from synapsys_memory.store import KINDS, MemoryStore, synonyms_path

AQUI = Path(__file__).resolve().parent
CORPUS_POR_DEFECTO = AQUI / "corpus_recuperacion.json"
CATEGORIAS = ("relevancia", "alcance", "revision", "vacio", "literal",
              "reformulacion", "siglas", "dos_idiomas", "vigencia")
CONJUNTOS = ("ajuste", "reserva")
MODOS_ENGRAM = ("default", "any")
_MODO_ENGRAM_ARGS = {"default": {}, "any": {"match_mode": "any"}}


class CorpusInvalido(ValueError):
    """El corpus no cumple las invariantes de la línea base."""


class EngramNoDisponible(RuntimeError):
    """El binario de Engram no se puede ejecutar."""


# ---------------------------------------------------------------- corpus

def cargar_corpus(ruta: str | Path) -> dict:
    data = json.loads(Path(ruta).read_text(encoding="utf-8"))
    validar_corpus(data)
    return data


def validar_corpus(corpus: dict) -> None:
    if corpus.get("version") != 1:
        raise CorpusInvalido("Versión de corpus no compatible")
    espacio = corpus.get("espacio")
    if not isinstance(espacio, str) or not espacio:
        raise CorpusInvalido("El corpus necesita un espacio")
    memorias = corpus.get("memorias")
    if not isinstance(memorias, list) or not memorias:
        raise CorpusInvalido("El corpus necesita memorias")
    claves: set[str] = set()
    proyectos: set[str] = set()
    for mem in memorias:
        clave = mem.get("clave")
        if not isinstance(clave, str) or not clave or clave in claves:
            raise CorpusInvalido(f"Clave de memoria inválida o repetida: {clave!r}")
        claves.add(clave)
        proyecto = mem.get("proyecto")
        if not isinstance(proyecto, str) or not proyecto:
            raise CorpusInvalido(f"La memoria {clave} necesita proyecto")
        proyectos.add(proyecto)
        if mem.get("tipo") not in KINDS:
            raise CorpusInvalido(f"Tipo desconocido en {clave}: {mem.get('tipo')!r}")
        if not isinstance(mem.get("titulo"), str) or not mem["titulo"].strip():
            raise CorpusInvalido(f"La memoria {clave} necesita título")
        if not isinstance(mem.get("cuerpo"), str) or not mem["cuerpo"].strip():
            raise CorpusInvalido(f"La memoria {clave} necesita cuerpo")
        importancia = mem.get("importancia", 3)
        if type(importancia) is not int or not 1 <= importancia <= 5:
            raise CorpusInvalido(f"Importancia inválida en {clave}")
    por_clave = {mem["clave"]: mem for mem in memorias}
    correcciones = corpus.get("correcciones", [])
    if not isinstance(correcciones, list):
        raise CorpusInvalido("Correcciones inválidas")
    corregidas: set[str] = set()
    for corr in correcciones:
        clave = corr.get("clave")
        if clave not in por_clave or clave in corregidas:
            raise CorpusInvalido(f"Corrección sobre clave inexistente o repetida: {clave!r}")
        corregidas.add(clave)
        if type(corr.get("revision_esperada")) is not int or corr["revision_esperada"] < 1:
            raise CorpusInvalido(f"revision_esperada inválida en {clave}")
        nuevo = corr.get("cuerpo_nuevo")
        if not isinstance(nuevo, str) or not nuevo.strip():
            raise CorpusInvalido(f"cuerpo_nuevo inválido en {clave}")
        fragmento = corr.get("fragmento_sustituido")
        if isinstance(fragmento, str) and fragmento:
            if fragmento not in por_clave[clave]["cuerpo"]:
                raise CorpusInvalido(
                    f"El fragmento sustituido no está en el cuerpo original de {clave}")
            if fragmento in nuevo:
                raise CorpusInvalido(
                    f"El fragmento sustituido sigue en el cuerpo nuevo de {clave}")
    consultas = corpus.get("consultas")
    if not isinstance(consultas, list) or not consultas:
        raise CorpusInvalido("El corpus necesita consultas")
    vistas: set[str] = set()
    for consulta in consultas:
        clave = consulta.get("clave")
        if not isinstance(clave, str) or not clave or clave in vistas:
            raise CorpusInvalido(f"Clave de consulta inválida o repetida: {clave!r}")
        vistas.add(clave)
        if consulta.get("categoria") not in CATEGORIAS:
            raise CorpusInvalido(f"Categoría inválida en {clave}: {consulta.get('categoria')!r}")
        if consulta.get("conjunto") not in CONJUNTOS:
            raise CorpusInvalido(f"Conjunto inválido en {clave}: {consulta.get('conjunto')!r}")
        proyecto = consulta.get("proyecto")
        if proyecto not in proyectos:
            raise CorpusInvalido(f"Consulta {clave} con proyecto inexistente: {proyecto!r}")
        esperada = consulta.get("clave_esperada")
        if esperada is not None:
            if esperada not in por_clave:
                raise CorpusInvalido(f"Clave esperada inexistente en {clave}: {esperada!r}")
            if por_clave[esperada]["proyecto"] != proyecto:
                raise CorpusInvalido(f"La clave esperada de {clave} pertenece a otro proyecto")
        prohibida = consulta.get("clave_prohibida")
        if prohibida is not None:
            if prohibida not in por_clave:
                raise CorpusInvalido(f"Clave prohibida inexistente en {clave}: {prohibida!r}")
            if por_clave[prohibida]["proyecto"] == proyecto:
                raise CorpusInvalido(
                    f"La clave prohibida de {clave} está en el mismo proyecto")
        if consulta.get("categoria") == "vacio" and esperada is not None:
            raise CorpusInvalido(f"Una consulta vacía no puede tener clave esperada: {clave}")
        if consulta.get("categoria") != "vacio" and esperada is None:
            raise CorpusInvalido(f"Falta clave esperada en {clave}")


# ---------------------------------------------------------------- medición común

def _p95(valores: list[float]) -> float:
    ordenados = sorted(valores)
    return ordenados[max(0, int(len(ordenados) * 0.95) - 1)]


def _latencia(muestras_ms: list[float]) -> dict:
    return {"mediana_ms": round(statistics.median(muestras_ms), 3),
            "p95_ms": round(_p95(muestras_ms), 3),
            "n": len(muestras_ms)}


def _evaluar_consulta(consulta: dict, devueltos: list[dict], top_k: int) -> dict:
    """Evalúa una ejecución de consulta sobre claves devueltas en orden.

    ``devueltos``: lista ordenada de {"clave", "revision", "texto"};
    ``texto`` reúne título y cuerpo para el control de texto obsoleto.
    """
    esperada = consulta.get("clave_esperada")
    claves = [item["clave"] for item in devueltos]
    resultado = {
        "clave_consulta": consulta["clave"],
        "texto": consulta["texto"],
        "categoria": consulta["categoria"],
        "conjunto": consulta["conjunto"],
        "proyecto": consulta["proyecto"],
        "clave_esperada": esperada,
        "devueltos": [{"clave": item["clave"], "rango": i,
                       **({"revision": item["revision"]}
                          if item.get("revision") is not None else {})}
                      for i, item in enumerate(devueltos, 1)],
        "claves_devueltas": claves,
    }
    if esperada is not None:
        posicion = claves.index(esperada) + 1 if esperada in claves else None
        resultado["posicion_esperada"] = posicion
        resultado["acierto_top_k"] = posicion is not None and posicion <= top_k
    else:
        resultado["posicion_esperada"] = None
        resultado["acierto_top_k"] = None
    prohibida = consulta.get("clave_prohibida")
    resultado["claves_prohibidas_presentes"] = [prohibida] if prohibida in claves else []
    fragmento = consulta.get("fragmento_obsoleto")
    resultado["fragmento_obsoleto_presente"] = bool(
        fragmento and any(fragmento in item.get("texto", "") for item in devueltos))
    revision_esperada = consulta.get("revision_esperada")
    if revision_esperada is not None and esperada is not None:
        revisiones = {item["clave"]: item.get("revision") for item in devueltos}
        resultado["revision_esperada_ok"] = revisiones.get(esperada) == revision_esperada
        resultado["revision_esperada_valor"] = revisiones.get(esperada)
    return resultado


def _agregar(casos: list[dict], top_k: int) -> dict:
    """Agrega por categorías; el alcance y los vacíos se separan de la relevancia."""
    con_respuesta = [c for c in casos
                     if c["clave_esperada"] is not None and c["categoria"] != "alcance"]
    alcance = [c for c in casos if c["categoria"] == "alcance"]
    vacias = [c for c in casos if c["categoria"] == "vacio"]
    aciertos = [c for c in con_respuesta if c["acierto_top_k"]]
    fallos = [{"clave_consulta": c["clave_consulta"], "clave_esperada": c["clave_esperada"],
               "posicion": c["posicion_esperada"]}
              for c in con_respuesta if not c["acierto_top_k"]]
    por_conjunto = {}
    for conjunto in CONJUNTOS:
        subset = [c for c in casos if c["conjunto"] == conjunto
                  and c["clave_esperada"] is not None and c["categoria"] != "alcance"]
        if subset:
            hits = sum(1 for c in subset if c["acierto_top_k"])
            por_conjunto[conjunto] = {"consultas": len(subset), "aciertos_top_k": hits,
                                      "recall_at_k": round(hits / len(subset), 4)}
    por_categoria = {}
    for categoria in CATEGORIAS:
        subset = [c for c in con_respuesta if c["categoria"] == categoria]
        if subset:
            hits = sum(1 for c in subset if c["acierto_top_k"])
            por_categoria[categoria] = {"consultas": len(subset), "aciertos_top_k": hits,
                                        "recall_at_k": round(hits / len(subset), 4)}
    return {
        "top_k": top_k,
        "consultas_con_respuesta": len(con_respuesta),
        "aciertos_top_k": len(aciertos),
        "recall_at_k": round(len(aciertos) / len(con_respuesta), 4) if con_respuesta else None,
        "fallos": fallos,
        "por_conjunto": por_conjunto,
        "por_categoria": por_categoria,
        "consultas_alcance": len(alcance),
        "violaciones_alcance": sum(len(c["claves_prohibidas_presentes"]) for c in alcance),
        "consultas_vacias": len(vacias),
        "resultados_irrelevantes_en_vacias": sum(len(c["claves_devueltas"]) for c in vacias),
        "resultados_obsoletos": sum(1 for c in casos if c["fragmento_obsoleto_presente"]),
        "revision_esperada_ok": [c["revision_esperada_ok"] for c in casos
                                 if c.get("revision_esperada_ok") is not None],
    }


# ---------------------------------------------------------------- Motor Memory

def ejecutar_memory(corpus: dict, *, reps: int = 10, limit: int = 5, top_k: int = 3,
                    keep_temp: str | None = None, sinonimos: str | None = None) -> dict:
    por_clave = {mem["clave"]: mem for mem in corpus["memorias"]}
    proyectos = sorted({mem["proyecto"] for mem in corpus["memorias"]})
    directorio = keep_temp or tempfile.mkdtemp(prefix="linea-base-memory-")
    db = Path(directorio) / "memory.sqlite3"
    if sinonimos:
        # El vocabulario se copia junto a la base temporal con permisos privados.
        destino = synonyms_path(db)
        destino.write_bytes(Path(sinonimos).read_bytes())
        os.chmod(destino, 0o600)
    stores: dict[str, MemoryStore] = {}
    ids: dict[str, str] = {}
    ids_inv: dict[str, str] = {}
    revisiones: dict[str, int] = {}
    casos: list[dict] = []
    latencias: list[float] = []
    try:
        for proyecto in proyectos:
            stores[proyecto] = MemoryStore(db, space=corpus["espacio"],
                                           project=proyecto, actor="linea-base")
        for mem in corpus["memorias"]:
            guardado = stores[mem["proyecto"]].remember(
                mem["cuerpo"], title=mem["titulo"], kind=mem["tipo"],
                tags=mem.get("etiquetas"), source="linea-base:synthetic",
                importance=mem.get("importancia", 3))
            if not guardado["created"]:
                raise CorpusInvalido(f"Inserción duplicada inesperada: {mem['clave']}")
            ids[mem["clave"]] = guardado["memory"]["id"]
            ids_inv[guardado["memory"]["id"]] = mem["clave"]
            revisiones[mem["clave"]] = guardado["memory"]["revision"]
        for corr in corpus.get("correcciones", []):
            mem = por_clave[corr["clave"]]
            actualizado = stores[mem["proyecto"]].update(
                ids[corr["clave"]], body=corr["cuerpo_nuevo"],
                expected_revision=corr["revision_esperada"])
            if actualizado is None:
                raise CorpusInvalido(f"Corrección fallida: {corr['clave']}")
            revisiones[corr["clave"]] = actualizado["revision"]
        for consulta in corpus["consultas"]:
            store = stores[consulta["proyecto"]]
            muestras: list[float] = []
            primera: list[dict] | None = None
            for _ in range(max(1, reps)):
                inicio = time.perf_counter()
                resultados = store.recall(consulta["texto"], limit=limit, max_chars=4000)
                muestras.append((time.perf_counter() - inicio) * 1000)
                if primera is None:
                    primera = resultados
            devueltos = [{"clave": ids_inv.get(item["id"], item["id"]),
                          "revision": item["revision"],
                          "texto": item["title"] + "\n" + item["body"]}
                         for item in primera]
            caso = _evaluar_consulta(consulta, devueltos, top_k)
            caso["latencia_ms"] = _latencia(muestras)
            prohibida = consulta.get("clave_prohibida")
            if prohibida:
                otro = por_clave[prohibida]["proyecto"]
                if otro in stores:
                    res_alt = stores[otro].recall(consulta["texto"], limit=limit,
                                                  max_chars=4000)
                    caso["simulacion_global_otro_proyecto"] = otro
                    caso["claves_en_busqueda_simulada_global"] = [
                        ids_inv.get(r["id"], r["id"]) for r in res_alt]
                    caso["posicion_en_busqueda_simulada_global"] = next(
                        (i for i, r in enumerate(res_alt, 1)
                         if ids_inv.get(r["id"]) == prohibida), None)
            casos.append(caso)
            latencias.extend(muestras)
    finally:
        for store in stores.values():
            store.close()
        if not keep_temp:
            shutil.rmtree(directorio, ignore_errors=True)
    return {
        "motor": "synapsys-memory",
        "version": synapsys_memory.__version__,
        "base": "temporal",
        "directorio": directorio,
        "conservada": bool(keep_temp),
        "revisiones_finales": revisiones,
        "casos": casos,
        "agregado": _agregar(casos, top_k),
        "latencia_global": _latencia(latencias),
    }


# ---------------------------------------------------------------- Motor Engram

class _McpEngram:
    """Cliente MCP stdio mínimo para el binario de Engram."""

    def __init__(self, binario: str, proyecto: str, directorio_datos: Path):
        entorno = {k: v for k, v in os.environ.items() if not k.startswith("ENGRAM_")}
        entorno.update({"ENGRAM_DATA_DIR": str(directorio_datos),
                        "ENGRAM_CLOUD_AUTOSYNC": "0",
                        "PATH": os.defpath, "LANG": "C.UTF-8"})
        try:
            self.proceso = subprocess.Popen(
                [binario, "mcp", "--project", proyecto],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, env=entorno,
                cwd=str(directorio_datos.parent))
        except OSError as exc:
            raise EngramNoDisponible(f"No se pudo iniciar Engram: {exc}") from exc
        self._id = 0
        self._llamar("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                    "clientInfo": {"name": "linea-base-recuperacion",
                                                   "version": "0"}})
        self._notificar("notifications/initialized")

    def _notificar(self, method: str) -> None:
        self.proceso.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.proceso.stdin.flush()

    def _llamar(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        mensaje = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            mensaje["params"] = params
        self.proceso.stdin.write(json.dumps(mensaje) + "\n")
        self.proceso.stdin.flush()
        while True:
            linea = self.proceso.stdout.readline()
            if not linea:
                raise EngramNoDisponible("El servidor Engram cerró la conexión")
            dato = json.loads(linea)
            if dato.get("id") == self._id:
                if "error" in dato:
                    raise RuntimeError(f"Error MCP de Engram: {dato['error']}")
                return dato["result"]

    def herramienta(self, nombre: str, argumentos: dict) -> dict:
        resultado = self._llamar("tools/call", {"name": nombre, "arguments": argumentos})
        contenido = resultado.get("content") or []
        texto = contenido[0].get("text", "") if contenido else ""
        try:
            return json.loads(texto)
        except json.JSONDecodeError:
            return {"texto": texto}

    def cerrar(self) -> None:
        try:
            self.proceso.stdin.close()
        except Exception:
            pass
        try:
            self.proceso.terminate()
            self.proceso.wait(timeout=5)
        except Exception:
            self.proceso.kill()
            self.proceso.wait(timeout=5)
        finally:
            for canal in (self.proceso.stdin, self.proceso.stdout, self.proceso.stderr):
                try:
                    if canal is not None:
                        canal.close()
                except Exception:
                    pass


def _version_engram(binario: str) -> str:
    try:
        salida = subprocess.run([binario, "--help"], capture_output=True, text=True,
                                timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return "desconocida"
    match = re.search(r"engram v([0-9][0-9.]*)", salida)
    return match.group(1) if match else "desconocida"


def ejecutar_engram(corpus: dict, binario: str, *, reps: int = 10, limit: int = 5,
                    top_k: int = 3, keep_temp: str | None = None) -> dict:
    ruta = shutil.which(binario) or binario
    if not Path(ruta).exists() and not shutil.which(binario):
        return {"ejecutado": False,
                "motivo": f"Binario Engram no disponible: {binario}"}
    por_clave = {mem["clave"]: mem for mem in corpus["memorias"]}
    proyectos = sorted({mem["proyecto"] for mem in corpus["memorias"]})
    directorio = keep_temp or tempfile.mkdtemp(prefix="linea-base-engram-")
    datos = Path(directorio) / "data"
    datos.mkdir(parents=True, exist_ok=True)
    clientes: dict[str, _McpEngram] = {}
    ids: dict[tuple[str, str], int] = {}
    modos: dict[str, dict] = {}
    try:
        for proyecto in proyectos:
            clientes[proyecto] = _McpEngram(ruta, proyecto, datos)
        for mem in corpus["memorias"]:
            respuesta = clientes[mem["proyecto"]].herramienta("mem_save", {
                "title": mem["titulo"], "content": mem["cuerpo"],
                "type": mem["tipo"], "capture_prompt": False})
            oid = respuesta.get("id")
            if not isinstance(oid, int):
                raise RuntimeError(f"mem_save sin id para {mem['clave']}: {respuesta}")
            ids[(mem["proyecto"], mem["clave"])] = oid
        for corr in corpus.get("correcciones", []):
            mem = por_clave[corr["clave"]]
            # mem_update conserva el título, igual que Memory al omitir title.
            respuesta = clientes[mem["proyecto"]].herramienta("mem_update", {
                "id": ids[(mem["proyecto"], corr["clave"])],
                "content": corr["cuerpo_nuevo"]})
            if "result" not in respuesta:
                raise RuntimeError(f"mem_update falló para {corr['clave']}: {respuesta}")
        ids_inv = {(proyecto, oid): clave for (proyecto, clave), oid in ids.items()}
        for modo in MODOS_ENGRAM:
            casos: list[dict] = []
            latencias: list[float] = []
            for consulta in corpus["consultas"]:
                cliente = clientes[consulta["proyecto"]]
                argumentos = {"query": consulta["texto"], "limit": limit,
                              **_MODO_ENGRAM_ARGS[modo]}
                muestras: list[float] = []
                primera: list[dict] | None = None
                for _ in range(max(1, reps)):
                    inicio = time.perf_counter()
                    respuesta = cliente.herramienta("mem_search", argumentos)
                    muestras.append((time.perf_counter() - inicio) * 1000)
                    if primera is None:
                        primera = respuesta.get("results") or []
                devueltos = []
                for item in primera:
                    oid = item.get("id")
                    clave = ids_inv.get((item.get("project", consulta["proyecto"]), oid))
                    completo = cliente.herramienta("mem_get_observation", {"id": oid})
                    texto = completo.get("result") or completo.get("content") or ""
                    devueltos.append({"clave": clave or f"#{oid}", "revision": None,
                                      "texto": texto})
                caso = _evaluar_consulta(consulta, devueltos, top_k)
                caso["latencia_ms"] = _latencia(muestras)
                caso["revision_no_exponibilizada"] = True
                prohibida = consulta.get("clave_prohibida")
                if prohibida:
                    # La búsqueda global usa la misma semántica que el modo medido.
                    globala = cliente.herramienta("mem_search", {
                        "query": consulta["texto"], "limit": 10, "all_projects": True,
                        **_MODO_ENGRAM_ARGS[modo]})
                    resultados = globala.get("results") or []
                    caso["claves_en_busqueda_global"] = [
                        ids_inv.get((r.get("project"), r.get("id"))) or f"#{r.get('id')}"
                        for r in resultados]
                    caso["posicion_en_busqueda_global_real"] = next(
                        (i for i, r in enumerate(resultados, 1)
                         if ids_inv.get((r.get("project"), r.get("id"))) == prohibida), None)
                casos.append(caso)
                latencias.extend(muestras)
            modos[modo] = {"casos": casos, "agregado": _agregar(casos, top_k),
                           "latencia_global": _latencia(latencias)}
    finally:
        for cliente in clientes.values():
            cliente.cerrar()
        if not keep_temp:
            shutil.rmtree(directorio, ignore_errors=True)
    return {
        "ejecutado": True,
        "motor": "engram",
        "version": _version_engram(ruta),
        "binario": str(ruta),
        "base": "temporal",
        "directorio": directorio,
        "conservada": bool(keep_temp),
        "sincronizacion_nube": ("desactivada: ENGRAM_CLOUD_AUTOSYNC=0, sin servidor ni "
                                "token configurados, datos solo en la carpeta temporal"),
        "nota_semantica": ("El modo default exige que todos los términos coincidan "
                           "(FTS5 AND); el modo any equivale al OR de MemoryStore.recall."),
        "modos": modos,
    }


# ---------------------------------------------------------------- comparación y salida

def _git_info(repo: Path) -> tuple[str, bool]:
    try:
        commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                capture_output=True, text=True, timeout=10).stdout.strip()
        sucio = bool(subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                                    capture_output=True, text=True, timeout=10).stdout.strip())
        return (commit or "desconocido"), sucio
    except (OSError, subprocess.SubprocessError):
        return "desconocido", False


def comparar(corpus: dict, memory: dict, engram: dict) -> list[dict]:
    filas = []
    casos_mem = {c["clave_consulta"]: c for c in memory.get("casos", [])}
    por_modo = {}
    if engram.get("ejecutado"):
        for modo in MODOS_ENGRAM:
            por_modo[modo] = {c["clave_consulta"]: c
                              for c in engram["modos"][modo]["casos"]}
    for consulta in corpus["consultas"]:
        fila = {"clave_consulta": consulta["clave"], "texto": consulta["texto"],
                "categoria": consulta["categoria"], "conjunto": consulta["conjunto"],
                "clave_esperada": consulta.get("clave_esperada")}
        caso = casos_mem.get(consulta["clave"])
        fila["memory"] = ({"posicion": caso["posicion_esperada"],
                           "acierto_top_k": caso["acierto_top_k"],
                           "resultados": len(caso["claves_devueltas"])}
                          if caso else None)
        for modo in MODOS_ENGRAM:
            if por_modo:
                c = por_modo[modo].get(consulta["clave"])
                fila[f"engram_{modo}"] = (
                    {"posicion": c["posicion_esperada"], "acierto_top_k": c["acierto_top_k"],
                     "resultados": len(c["claves_devueltas"])} if c else None)
        filas.append(fila)
    return filas


def _resumen(salida: dict, fh) -> None:
    print("Línea base de recuperación — SynapSyS-MemorY", file=fh)
    mem = salida["memory"]
    agg = mem["agregado"]
    print(f"Memory {mem['version']}: {agg['aciertos_top_k']}/{agg['consultas_con_respuesta']} "
          f"aciertos top-{agg['top_k']} (recall {agg['recall_at_k']})", file=fh)
    for fallo in agg["fallos"]:
        print(f"  fallo: {fallo['clave_consulta']} esperaba {fallo['clave_esperada']} "
              f"(posición {fallo['posicion']})", file=fh)
    print(f"  alcance: {agg['violaciones_alcance']} violaciones en {agg['consultas_alcance']} "
          f"casos; vacías: {agg['resultados_irrelevantes_en_vacias']} resultados irrelevantes; "
          f"obsoletos: {agg['resultados_obsoletos']}", file=fh)
    por_categoria = agg.get("por_categoria") or {}
    if por_categoria:
        detalle = ", ".join(f"{cat} {v['aciertos_top_k']}/{v['consultas']}"
                            for cat, v in sorted(por_categoria.items()))
        print(f"  por categoría: {detalle}", file=fh)
    lat = mem["latencia_global"]
    print(f"  latencia: mediana {lat['mediana_ms']} ms, p95 {lat['p95_ms']} ms (n={lat['n']})",
          file=fh)
    engram = salida["engram"]
    if engram.get("ejecutado"):
        for modo in MODOS_ENGRAM:
            a = engram["modos"][modo]["agregado"]
            l = engram["modos"][modo]["latencia_global"]
            print(f"Engram {engram['version']} ({modo}): {a['aciertos_top_k']}/"
                  f"{a['consultas_con_respuesta']} aciertos top-{a['top_k']} "
                  f"(recall {a['recall_at_k']}); violaciones de alcance "
                  f"{a['violaciones_alcance']}; irrelevantes en vacías "
                  f"{a['resultados_irrelevantes_en_vacias']}; obsoletos "
                  f"{a['resultados_obsoletos']}; mediana {l['mediana_ms']} ms, "
                  f"p95 {l['p95_ms']} ms (n={l['n']})", file=fh)
        print("  nota: el transporte Engram es MCP por stdio; su latencia incluye la "
              "ida y vuelta del proceso, no solo el motor.", file=fh)
    else:
        print(f"Engram: no ejecutado ({engram.get('motivo', 'sin indicar')})", file=fh)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", default=str(CORPUS_POR_DEFECTO),
                        help="Ruta del corpus JSON (por defecto, junto al script)")
    parser.add_argument("--out", help="Escribe el JSON aquí; sin ella sale por stdout")
    parser.add_argument("--reps", type=int, default=10,
                        help="Llamadas por consulta para medir latencia (por defecto 10)")
    parser.add_argument("--limit", type=int, default=5,
                        help="Límite de resultados por consulta (por defecto 5)")
    parser.add_argument("--top-k", type=int, default=3,
                        help="Posición que cuenta como acierto (por defecto 3)")
    parser.add_argument("--engram-bin", help="Binario de Engram; por defecto, el del PATH")
    parser.add_argument("--no-engram", action="store_true",
                        help="Omite el comparador Engram")
    parser.add_argument("--sinonimos", metavar="ARCHIVO",
                        help="Vocabulario de sinónimos JSON para la medida de Memory")
    parser.add_argument("--keep-temp", metavar="DIRECTORIO",
                        help="Conserva las bases temporales en esta ruta (debe estar vacía)")
    args = parser.parse_args(argv)
    if args.reps < 1 or args.limit < 1 or args.top_k < 1:
        parser.error("reps, limit y top-k deben ser positivos")
    corpus_ruta = Path(args.corpus).resolve()
    corpus = cargar_corpus(corpus_ruta)
    commit, sucio = _git_info(corpus_ruta.parent.parent)
    keep = None
    if args.keep_temp:
        keep = str(Path(args.keep_temp).resolve())
        Path(keep).mkdir(parents=True, exist_ok=True)
    memory = ejecutar_memory(corpus, reps=args.reps, limit=args.limit, top_k=args.top_k,
                             keep_temp=keep, sinonimos=args.sinonimos)
    if args.no_engram:
        engram = {"ejecutado": False, "motivo": "Comparador omitido con --no-engram"}
    else:
        binario = args.engram_bin or shutil.which("engram") or "engram"
        engram = ejecutar_engram(corpus, binario, reps=args.reps, limit=args.limit,
                                 top_k=args.top_k,
                                 keep_temp=str(Path(keep) / "engram") if keep else None)
    salida = {
        "generado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": commit,
        "commit_sucio": sucio,
        "version_paquete": synapsys_memory.__version__,
        "python": sys.version.split()[0],
        "plataforma": sys.platform,
        "corpus": {"ruta": str(corpus_ruta),
                   "sha256": hashlib.sha256(corpus_ruta.read_bytes()).hexdigest(),
                   "memorias": len(corpus["memorias"]),
                   "correcciones": len(corpus.get("correcciones", [])),
                   "consultas": len(corpus["consultas"])},
        "parametros": {"reps": args.reps, "limit": args.limit, "top_k": args.top_k,
                       "sinonimos": args.sinonimos},
        "memory": memory,
        "engram": engram,
        "comparacion": comparar(corpus, memory, engram),
    }
    texto = json.dumps(salida, ensure_ascii=False, indent=2)
    if args.out:
        destino = Path(args.out)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto + "\n", encoding="utf-8")
        _resumen(salida, sys.stdout)
        print(f"JSON escrito en {destino}", file=sys.stdout)
    else:
        print(texto)
        _resumen(salida, sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())