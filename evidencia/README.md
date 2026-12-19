# Evidencia de verificación · SynapSyS-MemorY (§3 del traspaso del auditor 17/12)

**Rama:** `evidencia/revision-20261219` = `develop@cff92bac2458e79b46532c3eb51062fb5ab8cff9`
más esta carpeta `evidencia/`. **El código de runtime no cambia** respecto a `cff92ba`
(el diff `83cca3b..cff92ba` fue únicamente `requirements.txt`); aquí solo se añade
material de verificación.

**Para quién:** revisión independiente (§4) — reviewer externo. Debe contrastar por sí
mismo el candidato **y** estas evidencias (AGENTS.md §4 y §6); no vale fiarse del
informe del Programador.

## Contenido

- `publicacion-20261217/RESUMEN.md` — estado por ítem del §3 (gate criterio 7,
  lockfile + OSV, D-01) y dictamen.
- `publicacion-20261217/gate7/` — aislamiento: `verify_sandbox_bwrap.log` (PASS),
  `verify_sandbox_broker_bridge.log` (PASS), `sandbox-tests.log` (52 OK) y **dos UID**:
  `verify_os_two_uids-sudo.log` (PASS, 19/12), `verify_os_two_uids-RESUELTO.md` (orden
  que funcionó + motivo de los permisos), `verify_os_two_uids-namespace.log` (intento
  inicial fallido por permisos del entorno, **no** por el candidato).
- `publicacion-20261217/osv/` — escaneo OSV del lockfile `requirements.txt`
  (`lockfile-scan.json`: 32 paquetes, 0 vulnerabilidades; `lockfile-scan.log`).
- `publicacion-20261217/d01/` — `ANALISIS.md` + `repro-cff92ba.json`: D-01 descartado
  (repro exit 0 sobre el candidato; sin cambio de código).
- `INFORME_VERIFICACION_PUBLICACION_20261217.md` — informe del Auditor (sesión Qwen4 de
  solo lectura).

## Nota de cronología (importante para el reviewer)

El informe del Auditor está fechado el **17/12** y entonces dio el §3.1 como
**PARCIAL**: el sub-aparte dos-UID estaba pendiente porque la sesión del Auditor no
tenía root. El dos-UID se ejecutó después, el **19/12** (con sudo, por frosst) →
**PASS**, archivado en `gate7/verify_os_two_uids-sudo.log`. El `RESUMEN.md` ya refleja
el §3.1 como **CERRADO CON EVIDENCIA**. Es decir: el «PARCIAL» del informe queda
**superado** por la evidencia del dos-UID añadida posteriormente; el §3 completo está
evidenciado.

## Estado

La publicación sigue **BLOQUEADA** (ver dictamen en el informe del Auditor). Este
material es para la revisión independiente (§4) y la re-verificación del Auditor;
**no** es un release ni declara aptitud para publicar. Evidencia sintética y
publicable, sin secretos (repasada antes de subirla).