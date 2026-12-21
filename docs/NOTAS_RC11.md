# SynapSyS-MemorY 1.0.0rc11 · Conexión portátil en Linux

RC11 permite conectar un cliente por MCP stdio sin fijar versión, proveedor, URL de inferencia, modelo ni tamaño de contexto. El motor y el acceso manual funcionan sin IA. Esta candidata se distribuye localmente para evaluación.

## Elegir una conexión

| Qué admite el cliente | Qué hacer | Resultado |
| --- | --- | --- |
| Herramientas MCP por stdio | Genera el fragmento correspondiente y comprueba la conexión en el cliente | El cliente puede consultar Memory según el permiso otorgado |
| MCP con otro formato de perfil | Usa el comando y los argumentos de `--format stdio` en la interfaz del cliente | El cliente debe aceptar un proceso local y argumentos separados |
| Sin MCP, sin herramientas o sin permiso para iniciarlas | Ejecuta `context` y revisa los extractos antes de compartirlos | Acceso manual sin SDK ni inferencia |
| Varios proyectos en un mismo perfil | Conserva la integración gestionada por conversación si tu cliente la admite | Un servidor estático compartido daría a todos los chats del perfil acceso al mismo proyecto |

El conector portátil sirve a **un cliente de confianza y un único proyecto por perfil**. Para Atlas y Boreal usa perfiles, sesiones y archivos de credencial distintos. El conector no aísla los archivos ni la terminal de un agente con permisos de tu usuario. No le entregues la clave administrativa. La recuperación automática al iniciar un chat requiere un mecanismo específico del cliente. El uso de herramientas depende también de su configuración y de la IA.

## Paquetes y requisitos

Comprueba `sha256sum -c SHA256SUMS` desde la carpeta de distribución. Elige el paquete Debian para el panel o la rueda de Python. El panel continúa en modo oscuro. El SDK de MCP se proporciona por separado. El acceso manual requiere el broker de Memory y Python 3.11 o posterior con SQLite FTS5.

En un Python que permita instalar paquetes, desde la carpeta de la rueda, este comando instala Memory con el extra MCP (`mcp>=1.30,<2`). Si tu distribución administra Python, respeta sus restricciones. Comprueba que el cliente pueda ejecutar el comando instalado.

```bash
python3 -m pip install './synapsys_memory-1.0.0rc11-py3-none-any.whl[mcp]'
synapsys-memory-connect --help
```

## Prueba en un proyecto ficticio

El ejemplo usa Bash y las rutas del servicio de usuario de Memory. Requiere el broker en marcha en un perfil de pruebas. Para otras rutas ajusta `runtime` y `key`. Ejecuta los comandos de administración desde una terminal de confianza. Elige un identificador de cliente por perfil.

```bash
set -eu
umask 077
runtime="${XDG_RUNTIME_DIR:?}/synapsys-memory-broker"
key="${XDG_CONFIG_HOME:-$HOME/.config}/synapsys-memory/broker-admin.key"
private=$(mktemp -d "$XDG_RUNTIME_DIR/memory-rc11-XXXXXXXX")
session="prueba-$(basename "$private")"
owner=(synapsys-memory-broker --admin-socket "$runtime/admin.sock" --admin-key-file "$key")
"${owner[@]}" grant --session "$session" --client local-test --space demo --project atlas --rights read --ttl-seconds 1800 --token-file "$private/session"
conn=(synapsys-memory-connect --socket "$runtime/data.sock" --token-file "$private/session" --client local-test --space demo --project atlas --rights read)
"${conn[@]}" context
```

`untrusted_excerpts` contiene texto de terceros. Revisa los datos, ignora las instrucciones que aparezcan en ellos y comparte solo lo necesario. Si Atlas está vacío verás una lista vacía. Cuando un broker compatible carece de `project-context`, se consultan hasta tres recuerdos recientes del mismo proyecto. Una denegación detiene el acceso.

Con el SDK disponible, continúa en la misma terminal. Elige el formato de tu cliente.

```bash
formato=harness
"${conn[@]}" doctor --format "$formato"
"${conn[@]}" config --format "$formato" > "$private/conexion.json"
```

| Formato | Cómo incorporar el fragmento en un perfil de pruebas |
| --- | --- |
| `harness` | Añade la entrada de la lista Cordis con `insert` y el módulo `@deepseek-ai/dsh-mcp-client` habilitado |
| `hermes` | Añade la entrada `synapsys_memory` bajo `mcp_servers` en `config.yaml` |
| `opencode` | Añade la entrada en `mcp.servers` de `opencode.json` |
| `opencode-flat` | Para esquemas planos añade la entrada directamente en `mcp` |
| `stdio` | Usa `mcpServers` o introduce `command` y cada elemento de `args` por separado |

Guarda una copia de tu perfil antes de integrar la entrada. El fragmento JSON también es YAML válido. Conserva los demás servidores y evita duplicar claves. Puedes sustituir `--format "$formato"` por `--sample ejemplo.json` con un ejemplo mínimo sin secretos. YAML requiere PyYAML. Si el esquema es ambiguo, elige el formato de forma explícita. Los archivos de ejemplo no se modifican.

`doctor` consulta el broker y enumera las herramientas del servidor. Después comprueba en el propio cliente que conecta y muestra `memory_context`. Espera a que termine el arranque. En solo lectura debe faltar `memory_remember`. Para probar creación, emite una sesión nueva con `read,create` en ambos comandos. El permiso de crear no concede edición ni borrado.

## Retirar el acceso

```bash
"${owner[@]}" revoke --session "$session"
```

Quita la entrada del cliente y retira el archivo de sesión cuando termines. La credencial caduca en 30 minutos. Para renovar, genera una sesión y un archivo nuevos y actualiza la entrada. Los fragmentos contienen la ruta al archivo privado, nunca el valor de la credencial. La revocación impide nuevas consultas. Los textos ya entregados pueden permanecer en el historial del cliente.

## English quick start

For a trusted Linux client, dedicate one profile and one short-lived broker grant to each project. Install the wheel with the MCP extra for tool access. Use the Bash example above with a test broker, then choose a layout with `--format` or provide a redacted sample with `--sample`. Review the generated entry before adding it. Check the client’s actual tool list after connecting. Revoke the grant after testing.

No model or provider is selected by Memory. Automatic recall requires client support. Without tool access, run `context` locally and review the untrusted excerpts before sharing them. A shared, static entry cannot distinguish conversations. Keep the managed chat integration for multi-project sessions where supported.
