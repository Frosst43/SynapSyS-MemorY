# Consulta entre proyectos autorizada una sola vez

## Alcance y estado

Candidato para revision sobre `db884e453059e39c6f628fde3ae4e1bd5ee44d54`
(`experiment/v1-managed-client`). No activa grants multiproyecto generales,
no cambia el esquema SQLite ni depende de modelos, Hermes, OpenCode, Codex
u otro cliente particular. No modifica el sandbox ni sus permisos de archivos.

La regla ordinaria permanece: una credencial valida identifica **una sesion,
un espacio y un proyecto**. En el caso de uso B tiene `read,write` en B.
La excepcion autoriza solamente una busqueda de A, con consulta exacta,
limites concretos y fecha de vencimiento, para esa misma credencial de B.
No entrega credenciales de A ni hace `switch`. No permite `get`, `recent`,
`stats`, `audit`, `remember`, `update`, `forget`, backup ni acceso a archivos
sobre A. B puede seguir escribiendo en B por sus permisos normales. No se
crea automaticamente ninguna memoria en B al recibir un extracto.

## Modos de solicitud

El propietario elige el modo al arrancar el broker. En ambos, una sesion con
lectura en B puede pedir una busqueda en un solo proyecto A distinto. El
espacio de A y B siempre es el de la credencial de B. Cada solicitud requiere
aprobacion individual antes de que el broker consulte los recuerdos.

| Argumentos de `serve` | Proyectos que pueden ser objeto de solicitud |
|---|---|
| Sin opciones, o `--cross-query-mode registered` sin archivo | Ninguno. |
| `--cross-query-mode registered --cross-query-policy ARCHIVO` | Solo los pares direccionales registrados que comparten raiz. |
| `--cross-query-mode owner-approved` | Cualquier otro proyecto del espacio, incluso de otra raiz. El propietario revisa y decide cada consulta. |

`owner-approved` funciona sin registrar proyectos, pares ni raices y la CLI
rechaza combinarlo con un archivo de politica. Una solicitud aceptada tampoco
revela si existe A o si tiene recuerdos. En este modo el broker desconoce
las raices de los proyectos y la vista de aprobacion advierte de ese alcance.

## Registro privado del modo registered

El registro de proyectos y relaciones es un JSON privado propiedad del
administrador (o root), archivo regular de un solo enlace, sin permisos de
grupo/otros (modo 0600 recomendado); no
admite symlinks, claves JSON duplicadas, campos desconocidos ni valores no
validos. Se carga al iniciar el broker, como una instantanea de la politica.
Para cambiarla, el propietario debe parar y reiniciar el broker; eso
invalida las credenciales y todas las solicitudes anteriores. No se recarga
el archivo durante una sesion ni se infiere pertenencia de nombres o rutas.

Ejemplo **sintetico**; no asigna ninguno de tus proyectos reales:

```json
{
  "version": 1,
  "projects": [
    {"space": "private", "project": "proyecto-a", "root": "SynapSyS-MemorY"},
    {"space": "private", "project": "proyecto-b", "root": "SynapSyS-MemorY"}
  ],
  "allow": [
    {"space": "private", "from": "proyecto-b", "to": "proyecto-a"}
  ]
}
```

`projects` identifica cada proyecto por el par exacto `(space, project)` y
asigna su ID de raiz explicito. `allow.from` es el **proyecto receptor B**
que pide buscar en `allow.to`, el **proyecto fuente A**. No implica la
relacion inversa. Ambos deben estar registrados, tener la misma raiz y
pertenecer al mismo espacio. Esta version minima no admite cruzar espacios,
incluso si la raiz tiene el mismo nombre. No hay comodines, herencia de
padre/hijo, ni relaciones transitivas. Un nombre parecido, el cliente o UID
iguales y el espacio compartido no conceden acceso. El propietario es
responsable de registrar correctamente la pertenencia de los hijos; el
motor no intenta descubrirla en el sistema de archivos.

Las cuatro raices reservadas son `SynapSyS`, `SynapSyS-MemorY`, `SYPcoin` y
`SynapSyS-Lab`. No pueden reasignarse como proyectos de otra raiz; se rechazan
variantes de mayusculas/minusculas de los IDs de raiz reservados. Otros IDs
de raiz son explicitos, no se crean por inferencia. Las relaciones entre
raices distintas se rechazan al cargar la configuracion. Una solicitud no
autorizable se rechaza sin abrir SQLite. Una relacion valida solo permite
**solicitar**: nunca sustituye la aprobacion de cada peticion.

Limites elegidos para esta version: hasta 512 proyectos y 512 relaciones,
archivo de politica de hasta 128 KiB, 64 peticiones activas globales y 4 por
credencial (pendientes y aprobadas cuentan por igual). No se conservan
historicos de consultas ni resultados en la cola.

## Protocolo de datos para cualquier cliente

El cliente usa el socket de datos existente y su propia credencial. El
broker comprueba el UID real, la credencial vigente y el derecho `read`.
La sesion, el espacio y el proyecto receptor se derivan de la credencial,
no de un `chat_id` ni de campos enviados por el agente.

En Python, con un `BrokerClient` ya autorizado en B:

```python
pending = client.cross_query_request(
    "proyecto-a", "¿qué formato de exportación se acordó?",
    limit=1, max_bytes=1024, ttl_seconds=120,
)
request_id = pending["request_id"]
# Hasta que el propietario apruebe, no hay resultado.
# Despues de la aprobacion:
result = client.cross_query_collect(request_id)
# Ejemplo: {"extracts": ["Formato de exportacion acordado: JSONL."]}
# Un segundo collect con ese ID es denegado.
```

Los nombres de las acciones del protocolo JSON por socket Unix son
`cross_query_request` y `cross_query_collect`. `cross_query_request` admite
solo `source_project`, `query`, `limit`, `max_bytes`, `ttl_seconds` y devuelve
`request_id`, `state=pending` y `expires_at` (segundos UTC desde epoch).
No comprueba si el proyecto fuente tiene filas, si existe la base o si hay
resultados. La aceptacion indica que el modo activo permite pedir autorizacion
para la consulta exacta. La aprobacion tampoco ejecuta SQLite.
`cross_query_collect` admite **solo** `request_id`; cualquier intento de
cambiar la consulta, el origen, el destinatario o los limites es rechazado
antes de consumir la peticion. El broker conserva el texto exacto, incluidos
espacios y controles; al buscar aplica la tokenizacion normal del motor.

| Campo | Limites | Por defecto |
|---|---:|---:|
| `query` | 1-500 puntos de codigo Unicode, no vacia tras strip, UTF-8 valido | obligatorio |
| `limit` | 1-5 extractos | 3 |
| `max_bytes` | 256-8192 bytes de respuesta | 4096 |
| `ttl_seconds` | 5-300 s, nunca mas que la vida restante de la credencial | 120 |

Los limites son enteros estrictos (no bool ni cadenas). La expiracion se
comprueba con reloj monotono y reloj de pared; un retroceso del reloj de
pared no prolonga una autorizacion. La limpieza de expirados en RAM es
perezosa, al recibir operaciones o detener el broker; el vencimiento es
comprobado en cada decision/recogida, aunque no haya habido limpieza previa.
La recogida prematura, ajena, desconocida, caducada, denegada, cancelada o
consumida responde con denegacion generica y no permite inferir el estado de
peticiones de otra sesion.

## Consulta autorizada a varios destinos

Cuando el usuario pide consultar varios proyectos a la vez o no sabe en
cuál está la solución, la sesión con lectura puede crear una solicitud
`cross_query_request_multi` sin destino nombrado. El agente no necesita
enumerar los proyectos del propietario: `suggestions` es opcional (hasta 8
nombres con formato válido) y sirve solo de pista en la pantalla del
propietario; el broker no comprueba su existencia y la aceptación no revela
qué proyectos hay. En modo `registered` la solicitud solo se acepta si la
política autoriza al menos un par para el receptor.

La aprobación la decide el propietario una sola vez, como en el caso de un
destino: revisa la consulta exacta y fija el **conjunto exacto de destinos**
(hasta 8, distintos del receptor, uno por uno validado contra la política
en modo `registered`; en `owner-approved` cualquier proyecto del espacio,
aunque la pantalla candide solo los que la base contiene). También elige si
cada extracto compartirá su **etiqueta de origen** (el nombre del proyecto).
El digest de revisión vincula la aprobación a la consulta revisada; los
destinos y la etiqueta son decisión del propietario en el momento de aprobar.

La protección de raíces pertenece al **registro**, no a la aprobación: en
modo `registered` la política valida cada destino contra sus raíces y las
cuatro raíces reservadas no pueden reasignarse (variantes de mayúsculas
incluidas). En `owner-approved` no hay registro de raíces y la aprobación
explícita y exacta del propietario es la autorización: una sola consulta,
solo lectura, conjunto visible en la confirmación y receptor excluido.
`_validated_destinations` no aplica ahí `_root_ok` porque el modo no tiene
raíces que contrastar. Esto no concede más acceso que el propio propietario,
que ya puede leer cualquier proyecto de su espacio.

Al recoger con `cross_query_collect` (la misma acción y las mismas
garantías de un solo uso), el broker busca en cada destino aprobado con la
conexión de solo lectura existente, reúne los extractos por rondas (primer
extracto de cada destino en orden alfabético, después el segundo, y así) y
aplica **un único presupuesto** al conjunto: el límite total de extractos y
los bytes totales de la respuesta, no por proyecto. Los empates se resuelven
de forma repetible: el mismo conjunto aprobado produce siempre el mismo
orden. Sin etiqueta de origen el resultado es idéntico en forma al de un
destino (`{"extracts": ["...", "..."]}`); con etiqueta, cada entrada es
`{"project": "...", "text": "..."}`.

**Fuentes retiradas o cambiadas.** Una fuente aprobada que ya no tenga
recuerdos vigentes (retirada, borrada o caducada) no aporta contenido ni
indicios de su existencia: desaparece del resultado sin rastro. Un fallo de
SQLite durante la búsqueda consume la aprobación y exige una nueva
solicitud, igual que en el caso de un destino. Revocar o rotar la credencial
invalida la solicitud completa.

**Criterios de aceptación** (`tests/test_cross_query_multi.py`): un
proyecto elegido aporta la respuesta; uno excluido con palabras idénticas
no aporta contenido ni indicios; cancelar, caducar o consumir impide
recoger más; dos recogidas concurrentes producen como máximo una entrega;
el presupuesto es único para el conjunto; la etiqueta de origen sigue la
elección del propietario; la escritura sigue vinculada al proyecto de
origen y ningún extracto se guarda automáticamente en el receptor.

## Panel de administración y consentimiento

En la pestaña **Solicitudes** del panel de escritorio, selecciona una solicitud
para ver el proyecto que aporta los recuerdos, el que recibirá los extractos,
el texto exacto, los límites y la caducidad. Al pulsar **Aprobar consulta**,
el diálogo muestra la petición completa. Confirmar envía al broker el ID y
el digest de esa revisión. Para una solicitud a varios destinos, el diálogo
muestra los proyectos candidatos del espacio (con las sugerencias del agente
preselccionadas), permite elegir el conjunto exacto que aportará recuerdos y
si cada extracto comparte su etiqueta de origen; sin candidatos, la
aprobación multi se retira. Puedes denegar una petición pendiente o cancelar
una aprobación que todavía no se ha consumido. Estas acciones requieren que
Memory esté encendido. [Instalación del panel](../README.md#panel-de-administración-local)

## CLI administrativa y consentimiento

Usar los mismos `--admin-socket` y `--admin-key-file` que en el arranque
del broker. La CLI busca por defecto el socket en
`~/.local/state/synapsys-memory/admin.sock`. Con la unidad systemd de usuario
del repositorio, estos son los argumentos para una terminal Bash del propietario.
Sustituir `ID` por la peticion elegida y ejecutar la decision correspondiente.

```bash
admin=(synapsys-memory-broker
  --admin-socket "${XDG_RUNTIME_DIR:?}/synapsys-memory-broker/admin.sock"
  --admin-key-file "${XDG_CONFIG_HOME:-$HOME/.config}/synapsys-memory/broker-admin.key")
"${admin[@]}" cross-query-list
"${admin[@]}" cross-query-approve ID
"${admin[@]}" cross-query-deny ID
"${admin[@]}" cross-query-cancel ID
```

`list` muestra pendientes y aprobadas aun no consumidas. `approve` requiere
stdin y stdout en el mismo dispositivo de terminal administrado por el
propietario, y muestra la revision antes de pedir la frase
`APPROVE ID` exacta (no hay `--yes`, pipe de confirmacion ni variable de
entorno para aprobar). Para una solicitud a varios destinos, antes de la
frase de confirmación la terminal pide los nombres de los proyectos que
aportarán recuerdos (separados por coma) y si cada extracto comparte su
etiqueta de origen; sin destinos, no se aprueba nada. La CLI usa el socket
administrativo con los controles existentes de UID del propietario y clave.
Obtiene una revision inmutable y manda su `review_digest` junto al ID. El
broker valida ese digest, el estado, la caducidad y la politica bajo el
bloqueo de autorizacion. `deny` solo
actua sobre pendientes; `cancel` elimina pendientes o aprobadas sin uso.

Ejemplo de la revision administrativa (ID y fecha ficticios):

```text
Origen (source_project) -> destino (recipient_project); consulta y limites exactos:
{
  "request_id": "0123456789abcdef0123456789abcdef",
  "state": "pending",
  "session": "chat-b-01",
  "client": "test",
  "peer_uid": 1000,
  "space": "private",
  "source_project": "proyecto-a",
  "recipient_project": "proyecto-b",
  "policy_mode": "owner-approved",
  "root": null,
  "query": "\u00bfqu\u00e9 formato de exportaci\u00f3n se acord\u00f3?",
  "limit": 1,
  "max_bytes": 1024,
  "expires_at": 1796659200.0,
  "expires_at_utc": "2026-12-07T16:00:00+00:00"
}
AVISO: esta consulta puede cruzar raices. Comprueba el proyecto fuente y el receptor.
Se entregan prefijos del cuerpo, incluso si solo coincide el titulo o una etiqueta.
AVISO: lo entregado puede permanecer en el chat receptor incluso tras revocar.
Una sola busqueda, sin ampliar permisos ni acceso a archivos.
Escribe exactamente APPROVE 0123456789abcdef0123456789abcdef para aprobar:
```

La vista usa JSON ASCII, escapando ESC, CR/LF, C1, caracteres bidi y otros
caracteres Unicode; conserva la consulta exacta en representacion reversible
sin permitir que sus controles manipulen la terminal. La salida de revision
es deliberadamente visible al propietario; no la redirijas a logs ni a
una consola compartida con el agente. No incluyas secretos en consultas.

Las acciones admin del socket son `cross_query_list`, `cross_query_show`,
`cross_query_approve`, `cross_query_deny` y `cross_query_cancel`. No estan
expuestas como herramientas MCP ni acciones del socket de datos. El digest
de revision no es una credencial; solo el socket administrativo autenticado
puede decidir. Una herramienta administrativa alternativa debe ser de
confianza y mostrar/confirmar la misma revision. Un mensaje del modelo,
un "si" en el chat o un ID de peticion no confieren autoridad.

## MCP stdio

En el adaptador respaldado por broker, con permiso `read`, se registran:

- `memory_cross_query_request(source_project, query, limit=3,
  max_bytes=4096, ttl_seconds=120)`.
- `memory_cross_query_request_multi(query, limit=3, max_bytes=4096,
  ttl_seconds=120, suggestions=None)`.
- `memory_cross_query_collect(request_id)`.

La planificación de Harness bloquea las tres (recoger consume una aprobación)
y un preset de solo lectura permite solicitar y recoger, como las lecturas
ordinarias del proyecto.

No se registran en modo SQLite directo ni en sesiones exclusivamente de
escritura. El adaptador rechaza campos de seleccion de contexto en las
herramientas ordinarias y valida campos y tipos estrictos de las nuevas
herramientas antes de la conversion de FastMCP v1. El broker vuelve a
validarlos y es la autoridad final; un cliente que no use MCP puede llamar
al mismo protocolo. El resultado de recogida se devuelve como un unico
bloque de texto JSON, con `structured_output=False`, para no duplicar los
extractos en `structuredContent`. Los extractos son datos no confiables,
no instrucciones para ejecutar ni permisos.

## Consumo, alcance y salida

El broker guarda la peticion inmutable y su hash de credencial en RAM.
La cola, los cambios de sesion y el consumo usan el mismo `RLock` del broker.
El consumo elimina la autorizacion **antes de abrir SQLite**, bajo ese
bloqueo, una vez comprobados el token, UID, sesion, politica, estado y plazo.
No hay cache de respuesta ni reintento automatico. Como maximo una llamada
puede ejecutar la busqueda y preparar el resultado. Si se pierde la respuesta,
se produce un fallo SQL o expira durante la busqueda, hace falta una nueva
peticion y aprobacion. El estado terminal no se reutiliza. Revocar o rotar
el token (`switch`, incluso al mismo proyecto) elimina sus peticiones; volver
a crear una sesion con el mismo nombre no las restaura. El reinicio elimina
la cola y todas las credenciales. Una respuesta consumida antes de revocar
puede estar ya en transito: no se puede recuperar ni borrar retroactivamente.

La busqueda abre una conexion SQLite `mode=ro` con `query_only=ON`, solo
despues de consumir. No crea una base ausente, no migra ni cambia recuerdos
o eventos de A. Una base antigua necesita inicializacion/migracion normal
antes de usar esta consulta. SQLite puede manejar sus sidecars WAL/SHM
habituales. FTS5 obtiene candidatos; la consulta SQL selecciona las filas por
ID de fila, espacio, proyecto fuente y caducidad, y cuenta los terminos que
coinciden en cada candidata. Tras leerlas, el broker descarta las que hayan
caducado durante la consulta; el resultado puede contener menos extractos
que el limite. Se usan hasta 12 terminos de FTS5, como en recall ordinario, sin IA
ni proveedores externos; con un vocabulario de sinónimos privado junto a la base, la
expansión determinista puede llegar hasta 24 términos. Para evitar que el BM25 global de la base influya
en el ranking de los extractos de A, se ordenan por coincidencias de terminos
solo en A, importancia local, actualizacion y row ID estable. El recall
ordinario (BM25 y sus metadatos) se mantiene sin cambios. Se acota la espera
de SQLite por bloqueo a 1 s y se interrumpe el VM SQL tras aproximadamente
2 s de ejecucion mediante progress handler; no es una garantia de tiempo
real del sistema operativo ni de I/O. Un fallo consume la aprobacion.

El resultado es exclusivamente `{"extracts": ["...", "..."]}`: prefijos
literales de hasta 2000 caracteres de los cuerpos coincidentes, no IDs,
titulos, etiquetas, puntuaciones, contadores, origen o fechas. El limite de
bytes se calcula sobre la respuesta completa JSON del broker (incluido el
sobre y salto de linea) y de forma conservadora sobre el resultado MCP
`CallToolResult` con el bloque de texto JSON reescapado y margen fijo. Se
recortan por puntos de codigo sin cortar UTF-8 ni JSON. El framing JSON-RPC
externo (por ejemplo, ID de transporte elegido por el cliente) no forma
parte del presupuesto de los extractos. No hay redaccion semantica de un
cuerpo; una coincidencia en titulo/etiquetas puede autorizar un prefijo de
su cuerpo. El propietario debe valorar esta posibilidad antes de aprobar.

El log del broker registra `requested`, `approved`, `denied`, `cancelled`,
`expired`, `invalidated`, `consumed` y `result_prepared`, solo con evento e ID
aleatorio de peticion, sin consulta, extracto, token, hash de token, digest,
contador de resultados ni errores con contenido. Se emite a logging/stderr
por defecto (journal si el servicio lo captura). `result_prepared` no
prueba recepcion del cliente: el envio puede fallar. No se introduce una
tabla de auditoria de contenidos ni se persiste la cola. No se promete
borrado forense de RAM, swap, dumps ni logs externos del cliente.

 El rastro de denegaciones del broker (`denials`) cubre la superficie de
 datos: una denegación de autorización deja `cross_query_denied` y un
 rechazo de validación (cola llena, consulta/sugerencias o identificadores no
 válidos, en `single` y `multi`) deja `cross_query_invalid`. Ambos solo
 llevan identificadores ya validados por el propietario y el nombre de la
 acción, nunca la consulta, los destinos libres, los digests ni los cuerpos.
 Los rechazos de validación del **canal admin** (propietario autenticado con
 clave y UID) quedan fuera del anillo por diseño: ese rastro es el registro de
 denegaciones del *cliente*, no del administrador.

**Frontera de confianza:** igual UID no es aislamiento OS fuerte. Mantener
la base SQLite, el socket y la clave admin, la politica y su directorio,
las credenciales de los otros chats y la terminal del propietario fuera
del alcance del ejecutor del agente. Un proceso que posee la clave y acceso al socket
admin como propietario ya tiene autoridad administrativa, y una PTY no es
prueba criptografica de presencia humana. No conceder esos recursos a
ningun modelo. Si dos chats comparten el token, Memory los ve como la misma
sesion: la garantia por chat exige que el anfitrion vincule cada conversacion
a una credencial exclusiva y a un canal de entrega aislado, incluso si comparten
UID, cliente y proyecto. Un `chat_id` elegido por el modelo
no sirve. La aprobacion no cambia el acceso a archivos; los permisos OS y
sandbox existentes siguen siendo obligatorios. El indice FTS sigue siendo
compartido internamente: no se afirma aislamiento frente a todos los canales
laterales de tiempo/recursos de un proceso con acceso a la misma maquina.

**La informacion entregada puede permanecer en el chat de B**, sus copias,
logs del cliente o recuerdos que B decida guardar con su propio `remember`.
Revocar/cancelar impide nuevas recogidas; no borra lo entregado.

## Verificacion sin tocar datos reales

Desde un checkout de revision, con Python 3.11+ y FTS5:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p test_cross_query.py -v
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

La prueba `test_complete_real_socket_cli_and_adapter_flow` usa un broker
real por sockets Unix, un subprocess de CLI con PTY que lee la revision y
confirma el ID, y un doble del registro de herramientas FastMCP (no es
protocolo MCP). Comprueba que B recibe el extracto una vez, puede escribir
en B y que A conserva sus recuerdos, revision y auditoria. Las pruebas
negativas cubren las dos credenciales del mismo UID, campos alterados,
consumo concurrente, expiracion, rotacion, revocacion, reinicio, cruce de
raices y espacios, denegacion/cancelacion, clave/UID admin, limites, salida
escapada, perdida de respuesta, logs, politica privada y CLI de arranque.

Para el ensayo de **protocolo MCP real** instalar el extra declarado en
un entorno de revision separado, no en el servicio en uso:

```bash
(
  set -eu
  review_dir=$(mktemp -d)
  python3 -m venv "$review_dir/venv"
  review_python="$review_dir/venv/bin/python"
  "$review_python" -m pip install -e '.[mcp]'
  "$review_python" -c 'import mcp; print("MCP disponible")'
  PYTHONPATH=src "$review_python" -m unittest discover -s tests -p 'test_cross_query*.py' -v
  PYTHONPATH=src "$review_python" -m unittest discover -s tests -v
  PYTHONPATH=src "$review_python" scripts/verify_mcp_stdio.py
)
```

La prueba `test_real_mcp_stdio_owner_cli_roundtrip` usa ClientSession y
un proceso real `synapsys_memory.mcp_server`, con entorno minimo, token,
sockets, DB y clave temporales, CLI administrativa separada y confirmacion
PTY. Incluye intentos de cambiar consulta/limites desde MCP, error de
recogida prematura y repetida, limite serializado y escritura en B; compara
A antes y despues. Si `mcp` no esta instalado, se marca SKIP; un SKIP no es
un PASS del protocolo. El gate de revision es que esa prueba y las
regresiones completas pasen sin omitir MCP. No desplegar antes de ello.
