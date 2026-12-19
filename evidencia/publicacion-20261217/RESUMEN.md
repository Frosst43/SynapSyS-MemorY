# Evidencia · pendientes de publicación SynapSyS-MemorY (traspaso del auditor 17/12, §3)

**Fecha:** 2026-12-17. **Ejecutado por:** Programador sénior (sesión normal Qwen4/Harness).
**Candidato:** `develop@cff92bac2458e79b46532c3eb51062fb5ab8cff9` (sucesor de `83cca3b`;
diff `83cca3b..cff92ba` = únicamente `requirements.txt`, sin cambios de código de runtime).
**`commit_sucio: False`** en cada ejecución (repro: `git_status` vacío; scripts y escaneo
con árbol limpio). **Sin push ni publicación.** §4 (revisión independiente) NO corresponde
al Programador: es del operador.

## §3.1 — Gate criterio 7 (dos UID + aislamiento bwrap): CERRADO CON EVIDENCIA (pendiente de verificación del auditor)

Verificado y archivado (logs en `gate7/`):

- `scripts/verify_sandbox_bwrap.py` → **PASS** (proyecto A escribible, B invisible,
  fichero B intacto). `gate7/verify_sandbox_bwrap.log`.
- `scripts/verify_sandbox_broker_bridge.py` → **PASS** (sandbox+broker: memoria
  autorizada, proyecto externo bloqueado, token revocado). `gate7/verify_sandbox_broker_bridge.log`.
- Pruebas de sandbox del laboratorio (`test_sandbox`, `test_os_boundary`,
  `test_sandbox_broker_bridge`): **52 pruebas OK**. `gate7/sandbox-tests.log`.
- `scripts/verify_os_two_uids.py` → **PASS** (frosst con sudo, 2026-12-19): dos UID
  reales, token ligado a UID, y denegados al hijo SQLite/admin/fichero ajeno. Log:
  `gate7/verify_os_two_uids-sudo.log`. La orden original falló por permisos del entorno
  (`/home/frosst` 0750 + venv 0700 → `nobody` no leía el código; no es defecto del
  candidato); se resolvió con copia desechable legible por otros en `/tmp` + Python del
  sistema, sin tocar permisos. Detalle y orden: `gate7/verify_os_two_uids-RESUELTO.md`.
  (Log del intento inicial en namespace: `gate7/verify_os_two_uids-namespace.log`.)

Criterios de aceptación del §3.1: operaciones legítimas conservadas (grant por
proyecto, memoria acotada) ✓; denegación cross-UID/cross-proyecto no autorizado ✓
(bwrap/bridge + dos-UID); evidencia vinculada al commit (commit_sucio: False) ✓.

## §3.2 — Lockfile + OSV (trazabilidad): CERRADO CON EVIDENCIA (pendiente de verificación del auditor)

- Lockfile versionado: `requirements.txt` en la raíz del repo (commit `cff92ba`),
  32 paquetes con versiones exactas del entorno de pruebas real (venv lab, Python
  3.14.4), coherente con los extras declarados (`mcp==1.30.0`, `PySide6_Essentials
  ==6.12.1`) y el piso de build `setuptools>=84.1`; cabecera con procedencia y orden
  de regeneración. Nombre `requirements.txt` porque el extractor PyPI de osv-scanner
  no reconoce `.lock`.
- OSV sobre el lockfile (`osv-scanner 2.7.1`, `scan source --lockfile`): **32
  paquetes, 0 vulnerabilidades** (`results: []`), exit 0. Evidencia:
  `osv/lockfile-scan.json` + `osv/lockfile-scan.log`.
- Coincide con el escaneo previo del Programador (`evidencia/osv/`, 10/12, sobre el
  congelado del venv): misma ausencia de advisories.

## §3.3 — D-01 (coherencia del anillo de denegaciones): DESCARTADO CON EVIDENCIA (pendiente de verificación del auditor)

- Repro original (`repro_denials_eviction.py`, capacidad real 256) sobre el candidato:
  **exit 0**, `recent_event_visible: true` → `d01/repro-cff92ba.json`. También pasaba
  sobre `83cca3b` (código sin cambios entre ambos commits).
- Causa de la corrección: guarda de expulsión en `denial_audit.py::record` (añadida en
  `598a65d`) que borra la clave de `_by_key` al expulsar la entrada actual; la
  repetición crea una entrada nueva y visible.
- La suite ya fija el comportamiento: `DenialTrailUnitTests::
  test_repeat_after_eviction_starts_visible_entry_and_keeps_log_limit` y
  `test_evicting_expired_window_keeps_more_recent_entry_for_same_key` (sin la guarda
  fallarían). La nota «la suite no lo cubre» (10/12) está obsoleta.
- **No se requiere cambio de código.** Análisis completo: `d01/ANALISIS.md`.

## Dictamen

La publicación sigue **BLOQUEADA**. El §3 queda completo con evidencia (incluido el
dos-UID ejecutado con sudo el 19/12); restentan dos bloqueos, ambos ajenos al código:
(1) re-verificación del Auditor de la evidencia completa del §3 (incluido el log del
dos-UID), y (2) **revisión independiente** (§4, estructural: el Programador es el mismo
modelo que el Auditor; la requiere el caso «usuarios externos o código de terceros,
incluidas dependencias»). Nada de lo anterior autoriza a publicar por sí solo.