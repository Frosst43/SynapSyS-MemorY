# Persistencia, operación del broker y validación de clientes

En Linux, el broker guarda los recuerdos en `~/.local/state/synapsys-memory/memory.sqlite3`. SQLite conserva las escrituras confirmadas tras detener el servicio, incluidas las que siguen en el registro WAL. Las concesiones viven en el proceso del broker. Después de un reinicio, el controlador debe emitir un token nuevo para cada sesión.

<a name="broker-user-service"></a>

## Operar el servicio de usuario

La guía de instalación explica cómo preparar la clave y la unidad, iniciar el servicio y comprobar desde el panel que está **En línea**. Desde la carpeta que contiene `.venv`, la cuenta propietaria puede consultar las sesiones activas. [Instalar el broker](INSTALAR_BROKER.md)

```bash
.venv/bin/synapsys-memory-broker \
  --admin-key-file "${XDG_CONFIG_HOME:-$HOME/.config}/synapsys-memory/broker-admin.key" \
  --admin-socket "$XDG_RUNTIME_DIR/synapsys-memory-broker/admin.sock" sessions
```

Desde rc8, el mismo canal permite consultar el rastro de denegaciones del
broker (`denials [--limit N]`): quién fue rechazado, con qué motivo y
cuántas veces, sin tokens ni cuerpos. Úsalo para revisar intentos de
acceso denegados antes de reportarlos.

Para detenerlo, usa `systemctl --user stop synapsys-memory-broker.service`. La unidad retira los sockets de ejecución y conserva la base. Mantén los archivos SQLite, la clave administrativa y las copias fuera de las carpetas de los agentes. Para inspeccionar permisos en Linux, usa `namei -l` sobre la ruta. La disposición de usuario utiliza un directorio de datos propio con permisos `0700` y una base regular con un solo enlace y permisos `0600`.

## Comprobar la persistencia con datos de prueba

Desde el código fuente, estos comandos crean una carpeta privada en `/tmp` y reservan una base para la comprobación. El resultado en JSON identifica el registro que se ha recuperado.

```bash
prueba=$(mktemp -d /tmp/symem-persistencia.XXXXXXXX) &&
  PYTHONPATH=src .venv/bin/python scripts/verify_persistent_memory.py --db "$prueba/memory.sqlite3"
```

La prueba escribe un recuerdo sintético, revoca al escritor y abre la misma base con una segunda instancia del broker en el mismo proceso Python. Verifica la recuperación por identificador y por FTS5, el aislamiento de otro proyecto y los permisos de solo lectura. El registro queda en la base indicada y el resumen en su subcarpeta `validaciones/`.

## Cambiar de proyecto con OpenCode

Para el controlador necesitas Linux, Bubblewrap, el broker de usuario activo, OpenCode nativo y la `.venv` del código fuente con el extra `mcp`, creada con un Python instalado bajo `/usr`. Define los proyectos en un archivo JSON privado (`0600`) fuera de las carpetas de trabajo. Sustituye la ruta de ejemplo por una carpeta existente. Para varios proyectos, añade entradas con carpetas disjuntas.

```json
{
  "schema_version": 1,
  "projects": {
    "demo": {"workspace": "/ruta/absoluta/al/proyecto", "read_only": true}
  }
}
```

Desde la raíz del código fuente, abre la terminal que mostrará OpenCode y copia la ruta del socket que anuncia.

```bash
PYTHONPATH=src .venv/bin/python -m synapsys_memory.client_terminal
```

En una segunda terminal, usa esa ruta y la de tu política para iniciar el controlador. Ajusta `--opencode` si instalaste el ejecutable en otra carpeta.

```bash
PYTHONPATH=src .venv/bin/python -m synapsys_memory.controller_cli \
  --policy "/ruta/a/proyectos.json" --space personal --rights read \
  --opencode "$HOME/.opencode/bin/opencode" \
  --interactive "/ruta/anunciada/client.sock"
```

Elige un proyecto y responde `s` para activarlo. Un cambio aprobado revoca la concesión y cierra el entorno anterior antes de conceder acceso al siguiente. En OpenCode, abre **Status** con `Ctrl+X` y luego `s` para ver la conexión MCP. Usa `:salir` en la terminal de aprobación para cerrar la sesión. La opción `--rights` fija los permisos de los recuerdos y `read_only` controla el acceso a los archivos. Puedes añadir `"exclude": ["build"]` a un proyecto que ya tenga ese subdirectorio para que el cliente lo vea vacío y de solo lectura.

Para comprobar solo el cambio de proyecto con un proceso desechable, usa `--policy`, `--space` y `-- /usr/bin/sleep 300` en el controlador. Para diagnosticar la configuración de OpenCode en una carpeta de prueba con escritura autorizada, conserva `--opencode` y sustituye `--interactive …` por el siguiente final de comando. El informe debe incluir el servidor MCP `synapsys-memory`.

```bash
  -- /usr/bin/sh -c 'umask 077; set -C; exec /opt/symem-pilot/opencode --standalone debug config > /workspace/opencode-config.json'
```

<a name="restricted-local-runtime-access"></a>

### Conectar un modelo local

Añade `--runtime-model ID_DEL_MODELO` al comando del controlador para autorizar el chat con un modelo del equipo. El puente usa `127.0.0.1:11434` en el host, o el puerto que elijas con `--runtime-port`. El cliente conserva su red aislada. El puente acepta `POST /v1/chat/completions` para el modelo autorizado y cierra las conexiones al cambiar de proyecto.

## Verificaciones opcionales de integración

Desde la raíz del código fuente, ejecuta `PYTHONPATH=src .venv/bin/python` seguido de uno de los scripts de la tabla. Estas verificaciones usan OpenCode 2.2.5 nativo, el extra `mcp`, Bubblewrap y proyectos temporales. Aceptan `--opencode /ruta/al/ejecutable`.

| Script | Qué comprueba |
| --- | --- |
| [scripts/verify_opencode_memory_get.py](../scripts/verify_opencode_memory_get.py) | Lectura real por identificador usando MCP stdio. Descarga el código fijado de OpenCode y sus dependencias mediante Bun 1.4.4 incluido en el binario. |
| [scripts/verify_opencode_interactive_memory_get.py](../scripts/verify_opencode_interactive_memory_get.py) | Compila un ejecutable temporal instrumentado y comprueba cuatro consultas al cambiar entre dos proyectos desde la interfaz de terminal. Requiere Git y las mismas descargas. |
| [scripts/verify_opencode_simulated_provider.py](../scripts/verify_opencode_simulated_provider.py) | Ejercita el flujo de herramientas del ejecutable instalado con un proveedor simulado y concesiones de solo lectura. |
| [scripts/verify_opencode_runtime_bridge.py](../scripts/verify_opencode_runtime_bridge.py) | Verifica el puente HTTP con un servidor de chat simulado, las restricciones de modelo y el cierre de una respuesta en curso al cambiar de proyecto. |

Hermes tiene sus propias comprobaciones para el gateway, las sesiones y los permisos por chat. [Validar la integración de Hermes](HERMES_PROJECT_CHATS.md#alcance-y-verificación)

<a name="remaining-v1-acceptance"></a>

## Aceptación pendiente de la versión estable

El propietario debe aprobar los proyectos que utilizará a diario y verificar en cada sesión los montajes, las exclusiones, los permisos de archivos y la conexión del cliente con Memory. En despliegues con cuentas del sistema separadas, debe comprobar también qué datos y credenciales puede abrir cada cuenta. La aceptación de esos proyectos sigue abierta. [Validación de la candidata](DEVELOPMENT.md)
