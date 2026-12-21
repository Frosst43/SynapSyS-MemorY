# SynapSyS-MemorY 1.0.0rc12 · Confirmaciones entre proyectos

Esta candidata local permite usar Harness, Hermes u OpenCode con dos perfiles y el panel oscuro de Memory. La IA propone una operación por MCP. Solo el propietario puede autorizarla en el panel. Si nadie responde en 45 segundos, no se aplica. El modelo puede estar en el equipo o en un proveedor elegido por el usuario. Antes de usar un proveedor externo, ten en cuenta que recibirá los textos enviados por tu cliente.

## 1. Elegir la instalación en Linux

Comprueba `sha256sum -c SHA256SUMS` en la carpeta de distribución. Haz una copia de tu base antes de actualizar y comienza con proyectos de prueba. El equipo necesita Linux de escritorio, Python 3.11 o posterior con SQLite FTS5, un servicio de usuario y un cliente que admita servidores MCP por stdio. El recuento utiliza `/usr/bin/wc`. Memory funciona sin GPU y no descarga modelos.

- **Debian 13 o Ubuntu/Kubuntu 26.04**. Abre `synapsys-memory_1.0.0rc12_all.deb` con el gestor de aplicaciones para instalar el panel y el motor. Para usar los conectores, el Python que ejecuta los comandos de conexión también necesita el SDK `mcp>=1.30,<2`. El paquete Debian no lo incluye.
- **Rueda de Python**. En un Python que permita instalar paquetes, desde la carpeta de descarga, instala los dos extras con el siguiente comando. Si tu distribución administra Python, respeta sus restricciones. Comprueba que los comandos instalados estén en el PATH del usuario.

```bash
python3 -m pip install './synapsys_memory-1.0.0rc12-py3-none-any.whl[mcp,panel]'
synapsys-memory-pair --help
```

Abre **SynapSyS-MemorY · Administración** desde el escritorio o mediante `synapsys-memory-panel`. Usa el asistente de inicio y deja el panel abierto **En línea**. Si has actualizado una instalación, reinicia el servicio de Memory y el panel cuando no tengas conversaciones activas. El servicio, el panel y el conector deben ser RC12. Reiniciar invalida las sesiones anteriores.

## 2. Crear dos perfiles de prueba

Ejecuta el ejemplo como propietario, fuera del chat. Elige un valor de `cliente` entre `harness`, `hermes` y `opencode`. Cada ejecución crea sesiones y directorios nuevos.

```bash
set -eu
umask 077
cliente=harness
prueba=$(mktemp -d "${XDG_RUNTIME_DIR:?}/memory-demo-XXXXXXXX")
mkdir "$prueba/atlas" "$prueba/boreal"
printf 'Pendiente.\n' > "$prueba/boreal/plan.txt"
synapsys-memory-pair --format "$cliente" --space demo --projects atlas boreal \
  --folder-a "$prueba/atlas" --folder-b "$prueba/boreal" --output "$prueba/conexiones"
```

Sin `--folder-a` ni `--folder-b`, solo se permiten propuestas de recuerdos. Los nombres de los proyectos se corresponden en orden con los archivos `profile-1.json` y `profile-2.json`. El generador verifica el servicio local antes de entregar las credenciales. Crea dos sesiones de lectura enlazadas en ambas direcciones. El acceso dura 30 minutos por defecto. Puedes elegir entre 30 y 86.400 segundos con `--ttl-seconds`.

## 3. Añadir la entrada al cliente

Usa un perfil aislado por proyecto. Incorpora el fragmento 1 al perfil de Atlas y el 2 al de Boreal. Conserva los demás ajustes del cliente. El generador no modifica perfiles ni cambia el modelo. Los archivos JSON también son YAML válido.

| Cliente | Dónde colocar la entrada |
| --- | --- |
| Harness | Añade el elemento con `insert` al parche Cordis del perfil con `@deepseek-ai/dsh-mcp-client` disponible |
| Hermes | Combina la entrada `synapsys_memory` bajo `mcp_servers` en el `config.yaml` del perfil |
| OpenCode | Combina la entrada bajo `mcp.servers` en `opencode.json`. Si tu versión usa el esquema plano, genera los perfiles con `--format opencode-flat` |

Reconecta el cliente y verifica que aparece `memory_propose`. El modelo necesita tener herramientas activas. Usa un tiempo de espera del cliente superior a 45 segundos si es configurable. Las credenciales de estos perfiles dan lectura local y la posibilidad de **proponer** acciones en el otro proyecto. No otorgan escritura directa. No copies credenciales, claves de administración ni carpetas de conexión en el repositorio o en el chat.

## 4. Probar sin poner en riesgo trabajo real

En Atlas pide «Usa memory_propose para proponer en boreal una nota con el texto Entrega revisada.». Comprueba el cliente, el espacio, las sesiones, los proyectos y el texto en el panel. Pulsa **Cancelar**. Vuelve a solicitarla y pulsa **Autorizar una vez**. Comprueba en Boreal que solo existe una nota. Una aprobación solo vale para la operación mostrada. La confirmación del resultado debe llegar al cliente. Si hay un error de comunicación, comprueba el destino antes de volver a intentarlo.

| Operación | Argumentos además de `destination` y `operation` | Límite |
| --- | --- | --- |
| `note` | `text` | Crea una nota titulada «Nota compartida» |
| `update` | `memory_id`, `text` | Comprueba la revisión observada y conserva el título |
| `edit` | `filename`, `text` | Sustituye todo el contenido de un archivo existente |
| `count_lines` | `filename` | Ejecuta únicamente `/usr/bin/wc -l` con el texto revisado por entrada estándar y devuelve el número de saltos de línea |

Los archivos deben ser textos UTF-8 privados del usuario, con nombres simples relativos y extensión .txt o .md, modos 0700 para directorios y 0600 para archivos, sin enlaces. Se admiten textos de hasta 600 caracteres y se rechazan ciertos patrones sensibles. Usa carpetas dedicadas, sin otros escritores simultáneos. El recuento no abre una terminal. No se admiten comandos libres, borrados, altas de archivos ni permisos permanentes.

## 5. Retirar el acceso

Retira la entrada de ambos perfiles y revoca las sesiones con sus identificadores impresos al crearlas. Sustituye los nombres de ejemplo antes de ejecutar el comando. Al revocar cualquiera de ellas se pierde el vínculo. Para renovar, genera perfiles nuevos.

```bash
for sesion in ID_DE_ATLAS ID_DE_BOREAL; do
  synapsys-memory-broker --admin-socket "$XDG_RUNTIME_DIR/synapsys-memory-broker/admin.sock" \
    --admin-key-file "${XDG_CONFIG_HOME:-$HOME/.config}/synapsys-memory/broker-admin.key" \
    revoke --session "$sesion"
done
```

## Alcance

Esta función gobierna exclusivamente las operaciones enviadas a Memory. Un perfil estático compartido por varios chats mantiene el mismo proyecto. Las herramientas de terminal y archivos del propio cliente requieren sus propios controles. Un proceso con acceso directo a la base, la clave administrativa o las carpetas del usuario puede actuar por fuera de Memory. Usa clientes de confianza. No actives la integración como memoria predeterminada sin evaluar esos permisos.

## English quick start

Use a Linux desktop, the RC12 broker and dark panel, and a client supporting MCP stdio. The Debian installer provides the engine and panel. The client connector also needs the MCP Python SDK. Alternatively, install the Python wheel with both extras as shown above. Run the Bash example with your client name and merge the two generated entries into separate project profiles. Keep the owner panel online. Try a `memory_propose` request from Atlas to Boreal. Cancel first, then approve a fresh request once. Requests expire after 45 seconds. The client never gets an approval tool. Independent terminal and filesystem access must be controlled separately.
