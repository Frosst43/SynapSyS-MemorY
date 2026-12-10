# Verificación de aislamiento por cliente (rc8)

Este documento separa, por cliente, qué está **verificado** para el
aislamiento de **recuerdos** (frontera 1: responsabilidad de
SynapSyS-MemorY) y para el aislamiento de **archivos** (frontera 2:
responsabilidad del sandbox del cliente), y qué queda **pendiente** de
verificación directa. Contraparte normativa:
[PROJECT_ISOLATION_SECURITY_GATE.md](PROJECT_ISOLATION_SECURITY_GATE.md).

«Verificado» significa una de estas dos cosas, y se indica cuál:

- **Pruebas del repo:** pruebas automatizadas de este repositorio
  (ejecutables localmente o en el flujo de integración continua).
- **e2e real anterior:** la ejecución con Hermes y los proyectos Alfa y
  Beta documentada más abajo; cubre Memory **1.0.0rc1**, no rc7/rc8.

## Matriz por cliente

| Cliente | Aislamiento de recuerdos | Verificado por | Aislamiento de archivos | Verificado por |
| --- | --- | --- | --- | --- |
| Hermes (chats de proyecto) | Concesión del broker por chat; el token del broker vive solo en el host y el sandbox solo recibe una clave de invitado ligada a un socket de datos 0600; revocación, caducidad y UID del kernel en ambos extremos. | Pruebas del repo: `test_hermes_chat.py`, `test_hermes_protocol.py`, `test_broker.py`, `test_rc8_hardening.py`; e2e real anterior (rc1). | Sandbox Bubblewrap: workspace de solo lectura por defecto, escritura solo con `register --writable`, exclusiones montadas vacías, artefactos 0700 por chat, rutas protegidas rechazadas y montajes anidados impedidos. | Pruebas del repo: `test_sandbox.py`, `test_os_boundary.py`, `test_hermes_chat.py`; e2e real anterior (rc1). |
| OpenCode | MCP stdio contra el broker: derechos y proyecto salen de la concesión ligada al token, no del entorno del proceso. | Pruebas del repo: `test_broker.py` (`test_mcp_bridge_uses_broker_policy_not_client_environment`), `test_v02.py`, `scripts/verify_mcp_stdio.py`. | No lo impone Memory; depende del sandbox de OpenCode. | **Pendiente:** verificación directa en el entorno de OpenCode (criterio 7 del gate). |
| Codex | Idem OpenCode (token de sesión del broker; `examples/codex.toml`). | Pruebas del repo (las mismas filas que OpenCode). | No lo impone Memory; depende del sandbox de Codex. | **Pendiente:** verificación directa en el entorno de Codex (criterio 7 del gate). |
| OpenClaw | Idem OpenCode (`examples/openclaw.md`). | Pruebas del repo (las mismas filas que OpenCode). | No lo impone Memory; depende del entorno de OpenClaw. | **Pendiente:** verificación directa en el entorno de OpenClaw (criterio 7 del gate). |
| MCP stdio genérico con broker | Token de sesión; el adaptador no eleva derechos desde variables de entorno; modo SQLite directo desactivado por defecto y, si se opta por él, con aviso ruidoso en stderr (rc8). | Pruebas del repo: `test_broker.py`, `test_v02.py`, `test_rc8_hardening.py`, `scripts/verify_mcp_stdio.py`. | Ninguno: el adaptador MCP no restringe archivos del cliente. | No aplica a la frontera 1; la frontera 2 corresponde al entorno del cliente. |
| Modo heredado (`SYMEM_ALLOW_LEGACY_DIRECT=1`) | Sin concesiones por token: derechos y proyecto salen del entorno del proceso. Solo para agentes locales de confianza; rc8 emite un aviso ruidoso y la retirada está planificada para la versión estable. | Comportamiento documentado; aviso verificado por `test_rc8_hardening.py`. | Ninguno. | No recomendado fuera de una terminal de confianza del propietario. |
| Panel y CLI del propietario | Clave administrativa separada (≥48 caracteres, archivo privado) más UID del proceso; el rastro de denegaciones de rc8 es consultable por el canal de administración. | Pruebas del repo: `test_broker.py`, `test_broker_cli.py`, `test_rc8_hardening.py`, `test_admin_panel_client.py`. | Aplica a la base completa del propietario; los sockets y la base son 0600/0700. | Por diseño; la unidad systemd de ejemplo fija `UMask=0077`. |

## Qué añadió rc8 a la frontera de recuerdos

- **Rastro de denegaciones** (`denial_audit.py`): cada denegación del
  broker (credencial inválida, sesión revocada/caducada, UID incorrecto,
  acción sin permiso, contexto elegido por el cliente, clave
  administrativa inválida) deja una entrada acotada —anillo de 256 con
  fusión por ventana— consultable por la acción admin `denials`, la CLI
  `synapsys-memory-broker denials` y `PanelClient.denials()`. En el
  registro por stderr solo entran identificadores ya validados por el
  propietario (sesión, cliente, espacio, proyecto), la clase de motivo y
  la acción conocida; nunca tokens, claves, cuerpos, consultas ni
  digestos.
- **CREATE y UPDATE separados**: `read,create` permite guardar recuerdos
  nuevos sin poder actualizarlos; `read,update` permite corregir
  recuerdos sin poder guardar nuevos. `write` conserva su significado de
  rc7 (implica crear y actualizar) y `delete` sigue exigiendo `write`,
  de modo que las concesiones rc7 no cambian de poder.
- **Denegaciones del socket de chat** (`hermes_data.py`): los rechazos
  del socket de datos de un chat de Hermes también se registran (solo en
  stderr, con los mismos campos seguros).

## Evidencia anterior de Hermes con Alfa y Beta

La ejecución histórica de Alfa y Beta registró las siguientes versiones
y resultados.

- **Memory 1.0.0rc1** (commit `448f62c`): `e2e-code/synapsys_memory/__init__.py`
  declara `__version__ = "1.0.0rc1"` y `e2e-build/pyproject.toml` la
  misma versión.
- **Hermes `hermes-agent-v0.23.4`** (HERMES_REVISION
  `8fc0374447313e276f6b9a2764bfc750190c966a`).
- **Entorno**: venv con Python 3.14.4 y `mcp 1.30.0`
  (`e2e-venv/`).
- **Resultado**: `hermes-three-chats-final.log` termina con
  «PASS: nine real Hermes turns, isolated A/B histories and files,
  separate grants, shared A memory, approved one-shot read, revocation»;
  las unidades pasaron 308/312 pruebas con 2 saltos (`unit-final.log`,
  `unit-release.log`).

**Por qué no reutilizable como evidencia de rc8**: la ejecución cubre el
código de rc1, anterior a todas las correcciones de rc7→rc8 (rastro de
denegaciones, create/update, floors de dependencias, fixtures de umask y
aviso del modo heredado). Sirve como referencia de que el diseño de
aislamiento funcionó en instalación real, no como validación de esta
candidata.

**Qué haría falta para reejecutarla**: `scripts/verify_hermes_chats.py`
con `--hermes-source`, `--hermes-install`, `--hermes-commit` y
`--memory-venv` apuntando a una instalación rc8. Queda aplazado por
decisión del propietario (la actualización de la instalación es posterior
a la revisión de la rama).

## Pendiente de verificación directa

1. Criterio 7 del gate: restricciones de archivos comprobadas por
   separado en los entornos reales de OpenCode, Codex y OpenClaw.
2. Validación de extremo a extremo en instalación real con la candidata
   rc8 (reejecución Alfa/Beta).
3. Verificación con dos identidades del sistema
   (`scripts/verify_os_two_uids.py`, requiere `setpriv` y entorno
   preparado).
4. Pestaña del rastro de denegaciones en la interfaz Qt del panel: la
   capa de datos (`PanelClient.denials()`) está implementada y probada,
   pero la pestaña Qt queda pendiente porque PySide6 no es instalable en
   el entorno de auditoría; el flujo de integración continua cubre las
   pruebas Qt existentes.
5. Gitleaks sobre el historial completo: el clon de trabajo es shallow
   (un commit); el barrido del árbol de trabajo dio 0 hallazgos con la
   herramienta validada mediante canario.
