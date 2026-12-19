# Verificación del Auditor · pendientes de publicación SynapSyS-MemorY (§3 del traspaso 17/12)

**Fecha:** 17 de diciembre de 2026 (hora de Madrid).
**Auditor:** Auditor sénior de seguridad (sesión Harness de solo lectura; modelo Qwen4).
**Objetivo auditado:** `develop@cff92bac2458e79b46532c3eb51062fb5ab8cff9` (checkout documental `/home/frosst/Documentos/ChatGPT/synapsys memory/develop`). Sucesor de `83cca3b`; diff `83cca3b..cff92ba` = **únicamente `requirements.txt`** (+51, sin cambios de código de runtime). El checkout del laboratorio se dejó en `83cca3b` (copia del auditor anterior) y **no** es el objetivo.
**Trabajo verificado:** §3 del `TRASPASO_AUDITOR_VUELTA_20261217.md`, ejecutado por el Programador el 17/12 (resumen: `evidencia/publicacion-20261217/RESUMEN.md`). **No ejecuté yo ese trabajo: lo contrasté por mi cuenta.**
**Entorno:** mi sesión conserva la propiedad distorsionada (`/` = `nobody`, `/tmp` vacío) → las comprobaciones con SQLite/bwrap **no son re-ejecutables aquí**. Lo re-ejecutable (Python puro) sí lo hice. Donde no pude re-ejecutar, verifiqué la evidencia archivada + análisis estático y lo marqué como pendiente de re-ejecución (sin inventar resultados).

## PASO 0 — estado del objetivo (verificado)

- `git -C <develop> rev-parse HEAD` = `cff92bac2458e79b46532c3eb51062fb5ab8cff9` ✓; rama `develop`; árbol limpio (status vacío) ✓.
- `git -C <lab> rev-parse HEAD` = `83cca3b…` (intencionalmente dejado atrás; no es el objetivo) ✓.
- `git diff --stat 83cca3b..cff92ba` = `requirements.txt | 51 +` (1 archivo, A) ✓ — coincide con lo enunciado.

## §3.1 — Gate criterio 7 (dos UID + aislamiento bwrap) → **PARCIAL**

Evidencia en `evidencia/publicacion-20261217/gate7/`.

| Comprobación | Resultado |
|---|---|
| `scripts/verify_sandbox_bwrap.py`, `scripts/verify_sandbox_broker_bridge.py`, `scripts/verify_os_two_uids.py` existen en `cff92ba` | ✓ (git ls-files) |
| `verify_sandbox_bwrap.log` → `SANDBOX_CHILD_PASS` / «proyecto A escribible, B invisible, fichero B intacto» | ✓ coherente con la salida del script |
| `verify_sandbox_broker_bridge.log` → `SANDBOX_BROKER_CHILD_PASS` / «memoria autorizada, proyecto externo bloqueado y token revocado» (+ rastro `session_invalid` sin secretos) | ✓ coherente |
| `sandbox-tests.log` → `Ran 52 tests … OK`; pruebas citadas (`test_sandbox`, `test_os_boundary`, `test_sandbox_broker_bridge`) existen en `cff92ba` | ✓ |
| Re-ejecución bwrap/bridge/sandbox-tests en mi entorno | **No posible** (bwrap aparece no-root por la distorsión de uid; SQLite distorsionado). Verificado por evidencia archivada + coherencia + existencia. |
| Sub-aparte `verify_os_two_uids.py` | **PENDIENTE**: no existe `verify_os_two_uids-sudo.log`; `verify_os_two_uids-PENDIENTE.md` documenta que la sesión del Programador no tenía root (`sudo -n` falla, docker no usable) y que el intento `unshare -Ur` falló en `chown` a gid de nobody (`EINVAL`, namespace de mapeo único) — entorno inadecuado, **no** defecto del candidato. Orden exacta para cerrarlo con sudo archivada. |

**Criterios de aceptación:** operaciones legítimas conservadas (grant por proyecto, memoria acotada) ✓; denegación cross-UID/cross-proyecto no autorizado ✓ (vía bwrap/bridge; el sub-aparte dos-UID queda pendiente de ejecución con root); evidencia vinculada al commit (`commit_sucio: False`, RESUMEN + `git_status` vacío) ✓.

**Estado §3.1:** bwrap/bridge/sandbox-tests → **CERRADO CON EVIDENCIA** (archivado, coherente, scripts/pruebas existen; re-ejecución pendiente por entorno). Sub-aparte dos-UID → **PENDIENTE DE VERIFICAR** (requiere root de frosst; orden documentada).

## §3.2 — Lockfile + OSV (trazabilidad) → **CERRADO CON EVIDENCIA**

| Comprobación | Resultado |
|---|---|
| `requirements.txt` en `cff92ba` con cabecera de procedencia | ✓ (venv lab Python 3.14.4, generado 2026-12-17 con `pip freeze`, excluye proyecto+pip; orden de regeneración y de escaneo OSV documentados) |
| Coherencia con extras de `pyproject.toml` | ✓ `mcp==1.30.0` (≥1.30,<2), `PySide6_Essentials==6.12.1` (≥6.8,<7), `setuptools==84.2.1` (piso ≥84.1); runtime solo stdlib |
| `osv/lockfile-scan.json` | ✓ `results: []` (0 vulnerabilidades) |
| `osv/lockfile-scan.log` referencia el `requirements.txt` del repo | ✓ «Scanned /home/frosst/Documentos/ChatGPT/synapsys memory/develop/requirements.txt … found 32 packages … End status: 0» |
| Versión del scanner | `osv-scanner 2.7.1` disponible en mi entorno (coincide con lo afirmado); **la versión no va embebida en el log/JSON** (matiz de trazabilidad menor) |
| Re-ejecución OSV (opcional, requiere red) | **No posible** (sin red en el sandbox). Verificado por evidencia archivada + versión local coincidente. |

**Estado §3.2:** **CERRADO CON EVIDENCIA** (lockfile presente, coherente y con procedencia; OSV 0 vulnerabilidades sobre el `requirements.txt` del repo, 32 paquetes, exit 0). La conclusión del Programador («CERRADO CON EVIDENCIA, pendiente de verificación del auditor») queda **validada**. Recomendación no bloqueante: re-ejecutar OSV de forma independiente cuando haya red, y embeber la versión del scanner en la evidencia.

## §3.3 — D-01, anillo de denegaciones → **CERRADO CON EVIDENCIA (re-verificado dinámicamente por mí)**

| Comprobación | Resultado |
|---|---|
| Re-ejecución del repro (`repro_denials_eviction.py --source <develop>`, Python puro) | **EXIT 0** (observado por mí en esta sesión); JSON idéntico al archivado: sha `cff92ba`, `git_status: ""`, `capacity 256`, `stored 256`, `recent_event_visible: true`, `repeat_emitted_log_line: false` (límite de tasa esperado), `captured_log_lines: 257` |
| Guarda de expulsión en `denial_audit.py::record` en `cff92ba` | ✓ líneas 114-117: `old_key, old_entry = self._entries.popleft(); if self._by_key.get(old_key) is old_entry: del self._by_key[old_key]` — borra la clave solo si la entrada expulsada es la conexión actual |
| Commit de la guarda `598a65d` | ✓ existe y es ancestro de `cff92ba` |
| Pruebas que fijan el comportamiento (`tests/test_rc8_hardening.py::DenialTrailUnitTests`) | ✓ `test_repeat_after_eviction_starts_visible_entry_and_keeps_log_limit` (l.68) y `test_evicting_expired_window_keeps_more_recent_entry_for_same_key` (l.77) existen |
| Conclusión del Programador «ya no aplica, sin cambio de código» (`d01/ANALISIS.md`) | **VALIDADA** (no refutada): el escenario original pasa (exit 0, evento visible), la guarda corrige la fusión con entrada invisible, y la suite lo fija. Riesgo residual: ninguno. |

**Estado §3.3:** **CERRADO CON EVIDENCIA** — único ítem que pude re-ejecutar dinámicamente en esta sesión. D-01 queda cerrado; no requiere cambio de código.

## Evaluación §6 actualizada (candidato `cff92ba`)

El diff `83cca3b..cff92ba` es solo un lockfile (sin código de runtime), por lo que los **0 hallazgos** de la auditoría integral/re-auditoría sobre `83cca3b` se conservan; el lockfile no añade superficie de ataque (runtime solo stdlib; OSV 0).

| Área | Nota | Cambio vs. 6.0/10 anterior |
|---|---|---|
| Permisos | 1 | sin cambio — falta la comprobación adversaria de dos UID (gate) |
| Aislamiento | 1 | sin cambio — falta dos-UID + re-ejecución bwrap/bridge en entorno adecuado (evidencia archivada sí cuenta) |
| Red, configuración y secretos | 2 | sin cambio |
| Dependencias, integridad y trazabilidad | **2** | **1→2**: lockfile añadido y coherente + OSV 0 sobre el `requirements.txt` del repo |
| Registros, detección, revocación y recuperación | **2** | **1→2**: D-01 cerrado con evidencia (re-verificado por mí) |

- Suma 8/10 en controles; `n = 5` áreas aplicables. **Nota = 10·8/(2·5) = 8.0/10** (criterio interno, no certificación). Sube de 6.0 a 8.0.
- **General:** mínimo 7/10 → **cumplido** (8.0). Ninguna área en 0 ✓. Evidencia crítica completa → **parcial** (falta dos-UID + revisión independiente). Ningún alto/crítico sin cierre ✓.
- **Caso «usuarios externos o código de terceros, incluidas dependencias»:** aplica → exige permisos y aislamiento **2/2** (hoy 1/1, por el dos-UID pendiente) y **revisión independiente**.

## Revisión independiente (§4, estructural)

Esta sesión **no acredita independencia ni especialización externa**: es el mismo modelo (Qwen4) que la sesión del Programador que ejecutó §3, y yo mismo la verifiqué. Por AGENTS.md §6 («si falta la independencia o especialización requerida, sigue pendiente»), la revisión independiente **queda PENDIENTE con el operador**: debe aprovisionarse un revisor independiente (humano u otro sistema/especialidad) que contraste `cff92ba` + la evidencia de §3. Hasta entonces, el dictamen no puede subir de BLOQUEADO por este motivo aunque §3 se complete.

## Dictamen actualizado

**PUBLICACIÓN BLOQUEADA**, vinculado a `develop@cff92ba` + estado local limpio + extras (`mcp==1.30.0`, `PySide6_Essentials==6.12.1`, `setuptools==84.2.1`) + evidencia verificada (`evidencia/publicacion-20261217/`). **Nota interna 8.0/10.**

El bloqueo persiste por dos motivos, **no por defectos** (0 hallazgos en toda la superficie auditada; D-01 cerrado):
1. **Sub-aparte dos-UID pendiente** (gate criterio 7): ejecutar `scripts/verify_os_two_uids.py` con root aislado (orden en `gate7/verify_os_two_uids-PENDIENTE.md`) y archivar `verify_os_two_uids-sudo.log`. Al pasar, permisos y aislamiento pueden subir a 2/2.
2. **Revisión independiente pendiente** (§4, estructural): requisito del caso de código de terceros que ninguna sesión de aquí puede satisfacer.

Completar §3 **no autoriza a publicar**. La aptitud técnica, cuando exista, no autoriza publicar por sí sola.

## Riesgo residual

- §3.1 dos-UID: riesgo residual = el gate criterio 7 no está completo hasta ejecutarlo con root (bloqueo de privilegios de sesión, no del candidato).
- §3.2: riesgo residual = OSV no re-ejecutado de forma independiente (sin red aquí); evidencia archivada coherente + versión de scanner coincidente. Bajo.
- §3.3: riesgo residual = ninguno (re-verificado dinámicamente).
- Global: la revisión independiente es el riesgo residual estructural principal hasta que exista.

## Integridad del objetivo y artefactos

- El objetivo **no fue modificado** (solo lectura sobre `cff92ba`; no toqué ni el repo ni el checkout del laboratorio). Mi informe queda fuera del repo (este archivo).
- Evidencia verificada: `evidencia/publicacion-20261217/{RESUMEN.md, gate7/*, osv/*, d01/*}`; repro D-01 re-ejecutado por mí (exit 0).
- Cada afirmación se apoya en file:line, logs archivados o ejecución observada en esta sesión; lo que no pude re-ejecutar queda marcado como pendiente (no ocultado).
