# Notas de la candidata 1.0.0rc8

Materiales de revisión para el propietario. Base: `v1.0.0rc7`
(`fbc6413`). Entradas: informes ejecutivo y técnico de la auditoría
(`informes/30_INFORME_EJECUTIVO.md`, `informes/31_INFORME_TECNICO.md`,
hallazgos H-1…H-9), contrastados contra el código y la evidencia
original antes de tocar nada.

Esta candidata incluye las mejoras del broker descritas en esta página y
la integración con DeepSeek Harness para Linux. La versión estable sigue
pendiente de la aceptación de uso diario. [Rueda e instalador de rc8](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc8)

## Conversaciones en DeepSeek Harness

- Puedes empezar un chat general, vincularlo a un proyecto inscrito desde el panel y seguir en la misma conversación. `/memory` muestra el estado y permite reconectar después de recuperar el servicio.
- En un chat nuevo del mismo proyecto, Qwen puede recuperar el último resumen, las tareas y las decisiones. La búsqueda local muestra el texto cercano a la coincidencia en los recuerdos largos.
- Los permisos del proyecto y del modo siguen aplicándose al invocar cada herramienta. En planificación y en chats de solo lectura, Memory permite consultar el trabajo guardado.
- La rueda con el extra `mcp` incorpora el cliente, el puente y el configurador. El instalador de escritorio permite gestionar las vinculaciones del propietario. [Guía de instalación y uso con Harness](HARNESS.md)

## Qué se corrigió

### H-2 — Rastro de denegaciones del broker (prioridad del propietario)

- Nuevo módulo `src/synapsys_memory/denial_audit.py`: anillo acotado de
  256 entradas con fusión por ventana de 60 s (contador + marca de
  última vez) y límite de tasa de una línea de registro por clave y
  ventana. Las denegaciones se registran además por stderr con el
  precedente de `cross_query._audit` (WARNING, sin configuración de
  logging previa).
- Sin secretos: solo entran identificadores ya validados por el
  propietario (sesión, cliente, espacio, proyecto), la clase de motivo,
  el nombre de una acción conocida (vocabulario `ALLOWED_ARGS` /
  `ADMIN_ACTIONS`; el texto libre se descarta) y la marca de tiempo.
  Tokens, clave administrativa, cuerpos, consultas y digestos nunca se
  registran ni consultan. Verificado por pruebas con canarios.
- Puntos de instrumentación: `_client` del broker (credencial inválida,
  broker parando, sesión revocada/caducada, UID incorrecto, acción no
  permitida, contexto elegido por el cliente, derecho no concedido),
  `_admin` (clave inválida, broker parando) y el UID del handler
  administrativo. El socket de datos de los chats de Hermes también
  registra sus rechazos (`hermes_data.py`).
- Consulta: acción de administración `denials` (límite 1-256), CLI
  `synapsys-memory-broker denials [--limit N]` y `PanelClient.denials()`.
  El rastro vive en memoria durante la vida del broker; la retención
  durable es el stderr del servicio (p. ej. journal del systemd).

### H-3 — CREATE y UPDATE separados (prioridad del propietario)

- Derechos nuevos `create` y `update` en `policy.py`
  (`VALID_RIGHTS = read, write, create, update, delete`).
- `broker.py`: `RIGHTS_BY_ACTION` pasa a conjuntos de derechos
  suficientes (`remember → {write, create}`, `update → {write, update}`,
  `forget → {delete}`, lecturas → `{read}`) con comprobación por
  intersección.
- `mcp_server.py`: `memory_remember` se expone bajo `create` y
  `memory_update` bajo `update`; `memory_forget` sigue bajo `delete`.
- `hermes_chat.py`: la validación de `rights` de los chats acepta
  cualquier combinación válida sin `delete` (el borrado sigue siendo
  exclusivo del propietario).
- Resultado: se puede conceder «crear sin modificar» (`read,create`) y
  «modificar sin crear» (`read,update`).

### Cómo se conservan los permisos de las instalaciones rc7

- `create` y `update` son derechos opcionales. Al emitir una concesión
  con los permisos anteriores, `read,write` permite leer, crear y
  actualizar. `read,write,delete` permite también borrar.
- `delete` sigue exigiendo `write` (regla rc7 intacta); las
  concesiones `delete` sueltas siguen rechazándose.
- La actualización conserva la base de recuerdos y las configuraciones
  de permisos rc7. El esquema SQLite sigue en la misma versión.
- El broker mantiene las concesiones en RAM. Cada reinicio invalida los
  tokens emitidos previamente, incluso si su archivo sigue en disco.
  El controlador debe emitir una concesión con los permisos autorizados
  de cada sesión y reconectar el cliente con su nuevo token.
- Los clientes rc7 pueden seguir usando sus operaciones previas con el
  broker rc8. Para solicitar derechos `create` y `update` por separado
  o consultar `denials` se necesita el broker rc8.

### H-4 — Aviso del modo legacy

- `SYMEM_ALLOW_LEGACY_DIRECT=1` emite ahora un aviso ruidoso por stderr
  en cada arranque del adaptador MCP, explicando que no hay concesiones
  por token ni aislamiento fuerte y cómo restaurarlo. La retirada del
  modo queda planificada para la versión estable (decisión de diseño,
  no de esta rama).

### H-5 — Fixtures sensibles a umask

- `tests/test_os_boundary.py`, `tests/test_persistent_pilot.py` y
  `tests/test_store_portability.py`: `chmod` explícito tras `mkdir`
  para que la premisa del fixture no dependa de la umask del entorno
  (fallaban bajo `umask 0077`; verificado ahora pasando).

### H-6 / OSV — Floors y supply chain

- `mcp>=1.30,<2` (antes `>=1.28,<2`): cierra los 7 avisos OSV de
  1.28.x. Verificado: `mcp==1.30.0` + árbol (29 paquetes) → 0 avisos.
- `setuptools>=84.1` en build-system (antes `>=68`): cierra los 7
  avisos OSV de setuptools antiguos. Verificado: `setuptools==84.1.0` →
  0 avisos. Solo afecta al entorno de build.
- Acciones de GitHub fijadas a commit en ambos workflows:
  `actions/checkout@11d5960a326750d5838078e36cf38b85af677262` (v4.4.0)
  y `actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065`
  (v5.6.0); SHAs re-verificados contra `git ls-remote` de los repos
  oficiales.

### H-9 — Gate

- `docs/PROJECT_ISOLATION_SECURITY_GATE.md`: la sección «v0.2» queda
  marcada como histórica y se añade un anexo rc8 con lo cerrado y lo
  que sigue pendiente (criterio 7, e2e en instalación real, dos UID).

### Versión y docs

- `1.0.0rc8` en `__init__.py`, `pyproject.toml` y `validate_release.py`.
- Docs actualizados: `ARCHITECTURE.md`, `DEVELOPMENT.md`,
  `HERMES_PROJECT_CHATS.md` (tabla de derechos + rastro),
  `PERSISTENCE_PILOT.md` (comando `denials`), `docs/README.md` (índice)
  y nuevo `docs/VERIFICACION_AISLAMIENTO.md` (matriz de aislamiento de
  recuerdos y archivos por cliente, verificado vs pendiente).
- El README enlaza la rueda, el instalador y el código fuente de la candidata.

## Qué se verificó (comprobaciones dirigidas)

Entorno: Python 3.14.9 con `mcp 1.30.0` (venv de auditoría),
`PYTHONPATH=src`, shell con `umask 0077`.

1. **Pruebas nuevas** `tests/test_rc8_hardening.py`: 29 pruebas OK
   (rastro: capacidad, fusión, límite de tasa, sin secretos, campos
   seguros; política: implicación y reglas rc7; exposición MCP por
   derechos; aviso legacy; granularidad create/update en broker real;
   CLI `denials`; `PanelClient.denials()`; capacidades; versión).
2. **Regresión dirigida**: 175 pruebas OK (2 saltos) en los 16 módulos
   afectados (broker, v02, política, CLI, protocolo Hermes, panel,
   límites OS, piloto de persistencia, portabilidad, hardening de
   release, cross-query, agnosticismo de proyecto, controller,
   secureio, chats de Hermes), bajo umask 0077.
3. **MCP stdio real**: `scripts/verify_mcp_stdio.py` → PASS con
   `mcp 1.30.0` y la exposición separada de herramientas.
4. **Build**: rueda `synapsys_memory-1.0.0rc8-py3-none-any.whl`
   construida con build isolation (floor `setuptools>=84.1`) y
   empaquetada con `scripts/build_deb.py` →
   `synapsys-memory_1.0.0rc8_all.deb`. Metadatos de la rueda:
   `Version: 1.0.0rc8`.
5. **OSV**: `osv-scanner 2.7.1` sobre `setuptools==84.1.0` (1 paquete)
   y el árbol `mcp==1.30.0` (29 paquetes) → 0 avisos, con control
   positivo (mcp 1.28.0 → 7 avisos) que demuestra que la consulta a la
   base funciona.
6. **Gitleaks 8.30.1**: árbol de trabajo rc8 (2,2 MB) → 0 hallazgos;
   herramienta validada con canario sintético (1 hallazgo con formato
   `ghp_`). El barrido de historial completo sigue pendiente (clon
   shallow).

Las pruebas de panel Qt y de escritorio no son ejecutables en el
entorno de auditoría (PySide6 no instalable); las cubre el flujo de
integración continua con `QT_QPA_PLATFORM=offscreen`.

## Evidencia anterior de Hermes (Alfa y Beta)

La prueba de Alfa y Beta cubrió **Memory 1.0.0rc1** (commit `448f62c`) con Hermes
`hermes-agent-v0.23.4` (HERMES_REVISION
`8fc0374447313e276f6b9a2764bfc750190c966a`), venv Python 3.14.4
con `mcp 1.30.0`: PASS de nueve turnos reales con historiales y archivos A/B aislados, concesiones
separadas, memoria A compartida, consulta one-shot aprobada y
revocación. **No es reutilizable como evidencia de rc8** (predice todos
los cambios de esta rama); se documenta en
`docs/VERIFICACION_AISLAMIENTO.md` como referencia de diseño y la
reejecución con rc8 queda pendiente de la decisión del propietario.

## Qué sigue pendiente

1. Criterio 7 del gate: restricciones de archivos por cliente real
   (OpenCode, Codex, OpenClaw) — verificación directa.
2. e2e en instalación real con rc8 (reejecución Alfa/Beta con
   `scripts/verify_hermes_chats.py`).
3. `scripts/verify_os_two_uids.py` (requiere `setpriv` y entorno
   preparado).
4. Pestaña Qt del rastro de denegaciones en el panel (capa de datos
   lista y probada; PySide6 no instalable en auditoría).
5. Gitleaks del historial completo (clon shallow).
