# Chats generales y de proyecto en Hermes

[RC11 · Conexión portátil por MCP](NOTAS_RC11.md) usa una concesión privada por perfil de un solo proyecto. Las instrucciones y descargas de RC10 corresponden a la candidata anterior.

La [guía de RC10](NOTAS_RC10.md) distingue la recuperación automática en sesiones gestionadas de la configuración habitual del cliente.

Abre **Nuevo chat** sin seleccionar carpeta para conversar con el agente normal de Hermes. Se aplican las herramientas, permisos y aprobaciones del chat y de su perfil. Por ejemplo, si habilitaste la terminal y las herramientas de archivos, el modelo puede ejecutar comandos, leer y escribir en las rutas que permita el entorno de Hermes. Memory no crea una concesión de proyecto para este chat. El gateway comprueba el proveedor, el modelo y el endpoint local configurados antes de ejecutar el turno. Una conversación anterior sin proyecto conserva su historial y se puede retomar desde Desktop o móvil en el mismo perfil del gateway.

Al elegir la carpeta de un proyecto autorizado, el gateway fija su espacio, identificador y ruta. En el primer turno abre una concesión privada y arranca el agente en Bubblewrap. Dos chats del mismo proyecto comparten los archivos y recuerdos autorizados de ese proyecto. Cada conversación tiene su propio historial, socket y concesión.

Cada mensaje de un chat de proyecto permite hasta 16 iteraciones del agente. Si Hermes llega al límite y entrega un resumen verificable, el chat muestra **Resumen parcial** y conserva las herramientas utilizadas y sus resultados en el historial. Para seguir un trabajo largo, envía «continúa» en la misma conversación.

Dentro del chat, guarda el plan, los avances y los informes en `/artifacts`. Esta carpeta es privada de la conversación y persiste entre turnos, desconexiones y reinicios del gateway. También se puede escribir en ella cuando `/workspace` está en solo lectura. `/tmp` se vacía al terminar cada ejecución. El propietario encontrará los archivos bajo `hermes-artifacts`, junto a la base del broker, en un subdirectorio propio de ese perfil, conversación y asignación del proyecto.

El supervisor espera hasta ocho minutos consecutivos sin salida del agente ni datos de respuesta del modelo local. La generación activa puede superar los ocho minutos de duración total mientras siga vigente la concesión. Si se agota el plazo de inactividad, el chat indica cuántas operaciones devolvieron resultado y dónde retomar los archivos guardados. La cancelación manual y la caducidad de los permisos siguen deteniendo la ejecución.

| Herramientas | Chat general | Chat de proyecto |
| --- | --- | --- |
| Terminal y archivos | Las herramientas habilitadas por Hermes operan con los permisos de su entorno. | La terminal y las herramientas de archivos operan en el sandbox. La carpeta se monta en `/workspace` con los permisos y exclusiones del registro. Las carpetas de los demás proyectos quedan fuera del montaje. |
| Recuerdos | Se conserva la configuración de herramientas de Hermes. El adaptador no asigna un proyecto de Memory. | El servidor MCP de Memory ofrece las operaciones de la concesión del chat. Una consulta a otro proyecto requiere la aprobación del propietario y solo entrega los extractos autorizados. |
| Otras herramientas de Hermes | El agente conserva las que habiliten la sesión y el perfil, con sus controles habituales. | El supervisor habilita los grupos `terminal`, `file` y `mcp-synapsys-memory`. |

## Usar un chat y aprobar una consulta

1. Abre **Nuevo chat**, selecciona la carpeta registrada y envía un mensaje de texto. Dentro del chat, la carpeta elegida aparece como `/workspace`. Para trabajar en otro proyecto, abre un chat nuevo y selecciona su carpeta.
2. Para consultar otro proyecto, pide una búsqueda concreta e identifica el proyecto de origen. La herramienta `memory_cross_query_request` crea una solicitud pendiente. El broker conserva el espacio del solicitante. El propietario puede autorizar una búsqueda en otro proyecto de ese espacio, aunque su carpeta pertenezca a otra raíz.
3. En **SynapSyS-MemorY — Administración → Solicitudes**, revisa el origen, el destinatario, la consulta, el plazo y el límite de resultados. Aprueba o deniega la solicitud. El chat solicitante puede recoger una sola vez los extractos aprobados con `memory_cross_query_collect`. Puedes mantener abierta la conversación mientras revisas la solicitud.
4. Al desconectarse el último cliente de un chat, el gateway libera su concesión y cierra su entorno privado. Las solicitudes ligadas a esa concesión dejan de estar disponibles. El broker continúa atendiendo los demás chats. El historial confirmado permanece en Hermes y los recuerdos guardados permanecen en Memory. Cerrar el panel administrativo también deja el broker en ejecución.

## Preparar el gateway del propietario

Se requiere Linux con Bubblewrap y soporte para namespaces de usuario y pidfds, una instalación generacional de Hermes y un modelo local con API de chat compatible. El supervisor se instala desde la distribución de Memory con el extra `mcp` en una venv cuyo Python base está en `/usr`. Añade el extra `panel` para el escritorio de administración. La integración usa un broker con `serve --cross-query-mode owner-approved` y las capacidades negociadas de sesiones por proyecto, revocación, UID del cliente y consulta de un uso. El modo `owner-approved` exige una aprobación individual para cada consulta entre proyectos.

Prepara un checkout privado de Hermes para el gateway. El adaptador incluido admite la revisión `8fc0374447313e276f6b9a2764bfc750190c966a`. `install` verifica la revisión y los archivos que modifica, y `verify` comprueba el resultado. En los siguientes ejemplos las rutas, el usuario, el puerto y los identificadores son ilustrativos. Sustitúyelos por los del equipo.

```bash
synapsys-memory-hermes install --hermes /srv/ejemplo/hermes-gateway
synapsys-memory-hermes verify --hermes /srv/ejemplo/hermes-gateway
```

Para actualizar un gateway conectado con la rc4, rc5 o rc6, espera a que terminen los turnos, detén el gateway y actualiza Memory en el entorno virtual de su lanzador. Aplica `install` y `verify` al checkout del gateway y vuelve a iniciarlo. Puedes continuar en tus conversaciones existentes.

Si ya usabas el adaptador de la rc2 o de la rc3, espera a que terminen los turnos, detén el gateway y actualiza Memory en el entorno virtual que usa su lanzador. Ejecuta los mismos comandos `install` y `verify` sobre el checkout original y vuelve a iniciar el gateway. El instalador comprueba los archivos de la integración antes de actualizarlos. Si detecta modificaciones locales en ellos, se detiene. Los historiales, el registro de proyectos y los perfiles se conservan.

Guarda el siguiente JSON en un archivo privado del propietario, con modo `0600`. Crea previamente el directorio del registro y el directorio de sesiones, ambos fuera de los workspaces. `runtime_dir` debe tener modo `0700` y una ruta lo bastante corta para sockets Unix. `hermes_install` identifica el directorio concreto que contiene `facts.json` en la instalación generacional. `hermes_source` identifica el checkout que contiene el commit mostrado. El supervisor extrae el código del commit en un directorio privado.

```json
{
  "policy": "/home/ejemplo/.config/synapsys-memory/proyectos.json",
  "space": "laboratorio",
  "admin_socket": "/run/user/1001/symem-broker/admin.sock",
  "data_socket": "/run/user/1001/symem-broker/data.sock",
  "admin_key_file": "/home/ejemplo/.config/synapsys-memory/broker-admin.key",
  "database": "/home/ejemplo/.local/state/synapsys-memory/memory.sqlite3",
  "runtime_dir": "/run/user/1001/symem-chats",
  "hermes_source": "/srv/ejemplo/hermes-gateway",
  "hermes_commit": "8fc0374447313e276f6b9a2764bfc750190c966a",
  "hermes_install": "/home/ejemplo/.hermes/installs/identificador-de-instalacion",
  "memory_venv": "@installed",
  "model": "modelo-local-ejemplo",
  "model_port": 18000,
  "context_length": 32768,
  "rights": "read",
  "ttl_seconds": 3600
}
```

`database`, `admin_socket` y `admin_key_file` deben corresponder al mismo broker. El supervisor autentica el proceso antes de emitir la concesión. `model_port` apunta al servidor que escucha en `127.0.0.1` del anfitrión y `model` debe coincidir con su identificador de modelo cargado. Dentro del sandbox, el puente únicamente acepta peticiones al endpoint de chat para ese modelo. `@installed` selecciona la venv propietaria del paquete de Memory instalado. Los servidores MCP del perfil Hermes del anfitrión quedan fuera del chat.

## Activar la guía en un perfil de Hermes

Con el gateway conectado, abre **SynapSyS-MemorY · Administración → Guía de Hermes…**, selecciona el perfil y pulsa **Activar guía**. Abre un chat general nuevo en ese perfil. Puedes pedirle, por ejemplo, «abre la carpeta de mi auditoría como proyecto de solo lectura». El agente utiliza las herramientas que tenga habilitadas y los permisos del propietario para registrar la carpeta que indiques. En los siguientes chats puede reutilizar la asignación.

También puedes activar la guía al instalar el adaptador. Indica el directorio del perfil que contiene su archivo `SOUL.md`. Este ejemplo usa el perfil predeterminado.

```bash
synapsys-memory-hermes install --hermes /srv/ejemplo/hermes-gateway --guide-profile "$HOME/.hermes"
```

Para un gateway ya preparado, puedes utilizar el comando independiente.

```bash
synapsys-memory-hermes guide --profile "$HOME/.hermes"
```

La activación añade un bloque de instrucciones a `SOUL.md` del perfil elegido. Registrar un proyecto, conceder escritura o aprobar una consulta son operaciones separadas. Para retirar el bloque usa **Retirar guía** en el panel o `synapsys-memory-hermes guide --profile "$HOME/.hermes" --remove`. [Leer la guía que recibirá Hermes](../src/synapsys_memory/integrations/HERMES_PROJECT_GUIDE.md)

## Registrar carpetas y elegir permisos

En Desktop, «Nuevo proyecto» permite dar de alta una carpeta desde una conexión local con permisos de propietario. El ajuste opcional `new_projects_writable` permite que una carpeta nueva dada de alta así sea escribible. Su valor predeterminado es `false`. Las carpetas ya registradas conservan su política.

Desde la cuenta propietaria, registra una ruta absoluta, canónica y existente por proyecto. `register` crea el registro si falta y publica la definición validada de forma atómica. Repetir el alta con la misma definición es válido. Los proyectos deben tener raíces separadas. Un nombre de `--exclude` debe corresponder a un subdirectorio existente de primer nivel. Para trasladar este montaje a otro equipo, crea allí los directorios privados, ajusta las rutas del JSON y registra las carpetas locales con los identificadores deseados.

```bash
synapsys-memory-hermes register --settings /home/ejemplo/.config/synapsys-memory/hermes-chat.json \
  muestra-lectura /srv/ejemplo/proyectos/lectura
synapsys-memory-hermes register --settings /home/ejemplo/.config/synapsys-memory/hermes-chat.json \
  muestra-edicion /srv/ejemplo/proyectos/edicion --writable --exclude privado
```

| Permiso | Dónde se configura | Alcance |
| --- | --- | --- |
| Lectura de archivos | Alta de la carpeta | El workspace se monta en modo lectura por defecto. |
| Escritura de archivos | `register --writable` | El chat puede modificar archivos dentro de su workspace. |
| Lectura de recuerdos | `"rights": "read"` | El broker permite leer recuerdos del proyecto y solicitar consultas puntuales. |
| Escritura de recuerdos | `"rights": "read,write"` | Añade guardar y actualizar recuerdos del proyecto. El borrado se gestiona desde el panel del propietario. |
| Creación sin edición (rc8) | `"rights": "read,create"` | Guarda recuerdos nuevos y bloquea actualizarlos. |
| Edición sin creación (rc8) | `"rights": "read,update"` | Corrige recuerdos existentes y bloquea guardar nuevos. |

`rights` se aplica a los chats que abre ese supervisor. Verifica los dos permisos por separado. Un proyecto puede tener recuerdos editables y archivos de solo lectura, o archivos editables y recuerdos de solo lectura. `write` conserva su significado de rc7: implica crear y actualizar, así que las configuraciones existentes no cambian de poder al actualizar. El borrado sigue siendo exclusivo del propietario. El MCP descubre las herramientas que ofrece el paquete instalado según los derechos del broker. Hermes puede presentarlas mediante su búsqueda de herramientas.

Las denegaciones del broker (credencial inválida, sesión revocada, UID incorrecto, acción sin permiso o contexto elegido por el agente) dejan en rc8 un rastro acotado sin secretos, consultable con `synapsys-memory-broker denials` desde la cuenta propietaria.

## Arranque y actualizaciones

El comando de primer plano arranca el gateway verificado usando la generación de Hermes que declara la instalación. Debe ser el gateway al que se conectan Desktop o la interfaz web del propietario. Comprueba los puertos y perfiles de la instalación antes de sustituir un gateway existente.

```bash
synapsys-memory-hermes serve --hermes /srv/ejemplo/hermes-gateway \
  --settings /home/ejemplo/.config/synapsys-memory/hermes-chat.json
```

Ejemplo de unidad de usuario para una máquina ya preparada. La ruta de `ExecStart` identifica el lanzador de la distribución activa de Memory. `RuntimeDirectory` crea el directorio usado por el JSON anterior. El broker y el servidor del modelo tienen ciclos de vida independientes.

```ini
[Unit]
Description=Gateway Hermes con chats de proyecto

[Service]
Type=simple
UMask=0077
RuntimeDirectory=symem-chats
RuntimeDirectoryMode=0700
ExecStart=%h/.local/share/ejemplo/memory-activa/venv/bin/synapsys-memory-hermes serve --hermes /srv/ejemplo/hermes-gateway --settings %h/.config/synapsys-memory/hermes-chat.json
Restart=on-failure

[Install]
WantedBy=default.target
```

Después de actualizar el paquete activo de Memory, reinicia el gateway que usa su lanzador para que el nuevo proceso cargue esa distribución. El broker anuncia su versión de protocolo, capacidades, modo de aprobación y un identificador nuevo por arranque. Un chat comprueba la instancia antes del siguiente turno. Si el broker reinició con protocolo compatible, el gateway puede reconstruir el supervisor con el mismo vínculo de proyecto y el historial canónico de Hermes. Un permiso revocado en la misma instancia deniega el uso posterior de esa concesión. Una respuesta interrumpida durante la ejecución requiere revisar el historial antes de volver a enviar la petición.

Una actualización de Hermes que cambie su revisión requiere un adaptador verificado para ella. Vuelve a ejecutar `verify` y las pruebas de integración antes de seleccionar una nueva instalación para uso diario.

## Alcance y verificación

El camino protegido admite mensajes de texto de hasta 64 000 bytes. Rechaza adjuntos y llamadas auxiliares de sesión ajenas a las operaciones permitidas. Para trabajar con un archivo, el propietario lo coloca dentro del workspace autorizado. Las integraciones de mensajería externa y otros gateways requieren su propia validación de aislamiento. La sesión protege frente a procesos confinados en su sandbox. Los programas del propietario que se ejecutan sin confinar y comparten su UID conservan sus propios permisos del sistema.

La credencial auténtica del broker permanece en memoria del supervisor. El invitado recibe un socket de datos exclusivo y una clave local que únicamente funciona en ese socket. La clave administrativa, el canal de administración y la base SQLite quedan bajo control del propietario. La concurrencia de chats del mismo proyecto permite intercambiar archivos mediante ese workspace compartido.

Ejecuta estas comprobaciones en Linux con las rutas de una instalación de prueba. Los dos últimos comandos crean proyectos y brokers temporales y usan un modelo local simulado con respuestas deterministas. El segundo comprueba Hermes real, herramientas, aislamiento y consultas de un uso. El tercero ejercita los RPC nativos del gateway que utilizan el escritorio y el navegador.

```bash
python -m unittest discover -s tests -p test_hermes_chat.py -v
python scripts/verify_hermes_chats.py \
  --hermes-source /srv/ejemplo/hermes-gateway --hermes-install /home/ejemplo/.hermes/installs/identificador-de-instalacion \
  --hermes-commit 8fc0374447313e276f6b9a2764bfc750190c966a --memory-venv /srv/ejemplo/memory/venv
python scripts/verify_hermes_gateway.py \
  --hermes /srv/ejemplo/hermes-gateway --hermes-source /srv/ejemplo/hermes-gateway \
  --hermes-install /home/ejemplo/.hermes/installs/identificador-de-instalacion --memory-venv /srv/ejemplo/memory/venv
```

El flujo de CI de Linux ejecuta la suite y el protocolo MCP por stdio. El flujo nativo de Windows verifica el motor SQLite, la CLI, los backups y las ACL de almacenamiento con Python 3.11 y 3.13. La ejecución aislada de Hermes requiere las funciones de Linux descritas arriba. Comprueba el resultado de ambos flujos para la revisión que vayas a publicar y las pruebas con la instalación real de Hermes que vayas a usar.
