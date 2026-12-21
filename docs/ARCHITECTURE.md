# Arquitectura y contratos de SynapSyS-MemorY (v1)

[RC12 · Confirmaciones entre proyectos](NOTAS_RC12.md) incorpora propuestas de un solo uso, con dos sesiones de lectura y aprobación desde el panel del propietario. El control se limita a Memory. La revisión independiente sigue pendiente.

[RC11 · Conexión portátil por MCP](NOTAS_RC11.md) usa una concesión privada por perfil de un solo proyecto. Las instrucciones y descargas de RC10 corresponden a la candidata anterior.

Contratos de la candidata `1.0.0rc12`. Para instalarla, consulta el
[README del repositorio](../README.md).

## Contrato de producto: MEMORIA SIN IA

SynapSyS-MemorY no lleva LLM, Ollama, embeddings, clasificadores
entrenados, generacion de resumenes, inferencia ni modelos de ningun
tipo. Esto es una restriccion deliberada del producto, no una limitacion
temporal. Las IAs externas consumen las herramientas de memoria;
el motor no incluye inteligencia artificial.

## Capas

### nucleo: `store.py`

El almacen persistente. Cada instancia fija `space` y `project`; no hay
lecturas entre ambitos. SQLite WAL con `synchronous=FULL` y
`secure_delete=ON`, transacciones `BEGIN IMMEDIATE` y migraciones
atomicas (`user_version`). FTS5 de contenido externo con triggers de
insercion, actualizacion y borrado. Deduplicacion exacta atomica por
huella de tipo/titulo/cuerpo dentro del ambito. Revision optimista con
`expected_revision` obligatorio en update/delete via broker. Caducidad
TTL: un recuerdo caducado deja de recuperarse pero puede borrarse de
forma explicita. `backup` es operacion de administrador: base completa,
reserva exclusiva 0600, sin sobrescritura y con comprobacion de
integridad; nunca se expone por broker ni MCP.

### broker: `broker.py`

Unico proceso que debe poder abrir SQLite en un despliegue seguro.
Proceso residente opcional (unidad systemd de ejemplo en
`examples/systemd/`). Dos sockets Unix separados: datos y
administracion.

- Sesiones con token ligado a UN espacio/proyecto/derechos; la
  caducidad combina reloj de pared y monotono, de modo que un retroceso
  de reloj no alarga una concesion.
- La identidad del cliente sale del kernel (`SO_PEERCRED`/`getpeereid`),
  nunca del mensaje JSON. El token no sirve desde otro UID.
- El socket admin exige clave separada (>=48 caracteres) y coincide con
  el UID del propio broker.
- Una peticion JSON por conexion; limites de tamano de mensaje/respuesta,
  sesiones, almacenes en cache y handlers concurrentes.
- Las respuestas de error no incluyen detalles internos; los argumentos
  se validan contra un esquema por operacion y el agente no puede elegir
  espacio, proyecto, derechos ni origen.
- `expected_revision` es entero positivo obligatorio en update/delete.
- rc8: las denegaciones (credencial inválida, sesión revocada, UID
  incorrecto, acción sin permiso, contexto elegido por el cliente, clave
  administrativa inválida) dejan un rastro acotado sin secretos,
  consultable por la acción de administración `denials` y registrado en
  stderr con solo identificadores validados por el propietario.
- rc8: derechos finos `create` y `update` separados; `write` conserva su
  significado de rc7 (implica crear y actualizar) y `delete` exige
  `write`, de modo que las concesiones anteriores no cambian de poder.

### adaptadores

- **MCP stdio** (`mcp_server.py`): fail closed. Exige
  `SYMEM_BROKER_SOCKET` y token de sesion (`SYMEM_SESSION_TOKEN` o su
  archivo privado). Sin broker configurado se niega a arrancar salvo
  `SYMEM_ALLOW_LEGACY_DIRECT=1`, opt-in explicito solo para agentes
  locales de confianza; rc8 emite además un aviso ruidoso por stderr
  cuando ese modo está activo. Las herramientas se exponen segun los
  derechos de la concesion (rc8 separa `memory_remember` bajo `create` y
  `memory_update` bajo `update`); los recuerdos se devuelven como datos
  no confiables.
- **CLI** (`cli.py`): acceso directo local para terminal de confianza y
  administracion (incluye `backup` y `check`). Conserva la ruta heredada
  `~/.local/share/synapsys-memory/memory.sqlite3`.
- **Controlador** (`controller_cli.py`, `managed_session.py`): flujo de
  aprobacion del propietario para activar y cambiar de proyecto; al
  cambiar revoca la concesion anterior y confirma el cierre del sandbox
  antes de emitir la nueva.

### sandbox: `sandbox.py`

Lanzador exterior de confianza con Bubblewrap. Aisla red, monta un unico
workspace (lectura o lectura/escritura segun politica), sustituye los
directorios `exclude` por montajes vacios de solo lectura y vincula al
sandbox solo el socket de datos y el token del proyecto. La politica JSON
(0600) debe estar fuera de todos los workspaces registrados y estos deben
ser disjuntos. El auditado de workspace (symlinks, hardlinks, archivos
especiales, montajes anidados) es un preflight: no defiende contra un
proceso concurrente del mismo UID.

## Datos y persistencia

Un recuerdo contiene: id UUID, espacio, proyecto, tipo, titulo, cuerpo,
etiquetas, procedencia, importancia (1..5), timestamps de creacion y
actualizacion, y expiracion opcional.

- Ruta por defecto del broker: `~/.local/state/synapsys-memory/memory.sqlite3`
  (directorio 0700, archivo 0600, verificado sin chmod silencioso).
- La CLI directa conserva `~/.local/share/synapsys-memory/memory.sqlite3`;
  no son la misma base salvo configuracion explicita.
- La integracion de agentes debe usar el broker, no abrir SQLite.
- Tabla `memory_events` de auditoria sin cuerpos: no resucita contenido
  borrado.

## Recuperacion

1. Se tokeniza la consulta, se escapan los terminos y se pasan como
   frases citadas a FTS5; nunca se concatena SQL con el texto.
2. BM25 (con pesos por columna) ordena los candidatos dentro del mismo
   espacio y proyecto, con pool acotado.
3. Importancia y actualidad aplican ajustes pequenos sobre el orden
   lexico; en la practica solo pueden reordenar puestos profundos donde
   la separacion de ranks es menor que su suma maxima.
4. Se limita cantidad de recuerdos, caracteres totales y texto por
   recuerdo, con marca `truncated`.
5. Se retorna `source`, timestamps y `score`; nunca autoridad de sistema.

**Limitacion:** FTS5 es lexico; no deduce sinonimos ni parafasis. Las
mejoras permitidas son deterministas (normalizacion, sinonimos
explicitos, coincidencia aproximada clasica), SIN IA.

**Sinonimos explicitos del propietario.** Un archivo privado
`memory.sqlite3.sinonimos.json` junto a la base (o la ruta de `SYMEM_SYNONYMS`)
define grupos de términos equivalentes: `{"version": 1, "terminos": {"ci":
["integracion", "integration"], ...}}`. Al consultar, cada término se amplía
con sus equivalentes normalizados (minúsculas, sin diacríticos, como el
índice), de forma determinista y con tope de 24 términos (12 base más
equivalentes). Un archivo inválido se rechaza al abrir el almacén; sin
archivo, la búsqueda no cambia. No es IA ni inference: el propietario escribe
el vocabulario y el motor solo lo aplica. La calidad se mide con
`bench/recuperacion.py --corpus bench/corpus_calidad_busqueda.json
[--sinonimos ARCHIVO]`, que separa el conjunto de ajuste de las consultas de
reserva.

Límite de normalización (calidad, no seguridad): `_normalize_term` aplica
NFD + casefold, mientras el índice usa el tokenizador `unicode61
remove_diacritics 2`. Para la mayoría de los términos latinos ambos
coinciden, pero con caracteres especiales como `ß` (cuyo casefold despliega
a `ss`) o `İ` un término expandido puede no matchear el token indexado y
fallar el recall. **No hay fuga de ámbito**: la consulta SQL sigue filtrando
por espacio y proyecto. El propietario debe escribir los sinónimos en la
forma normalizada que usa el índice.

## Seguridad y privacidad

- Aislamiento logico por `space` y `project` sin selector arbitrario en
  los adaptadores; el contexto lo decide la concesion del broker.
- Archivos y directorios privados verificados (propietario, modo,
  enlace unico, sin symlinks) al abrir bases, tokens, claves y
  politicas.
- Mismo UID sin sandbox NO es frontera de seguridad fuerte; el
  despliegue seguro separa OS entre broker y agentes.
- Un agente puede escribir texto malicioso: los consumidores deben
  tratar los recuerdos como contenido no confiable y jamas ejecutar
  instrucciones aparecidas en ellos.
- No almacenar credenciales, claves, datos regulados ni informacion
  privada de terceros sin una politica de uso adecuada.
- No es un sistema multiusuario autenticado; no exponer la base, los
  sockets ni MCP stdio en redes publicas.
- Backups y discos pueden guardar copias; el borrado activo no implica
  destruccion completa de todas las copias.

## Despliegue y verificacion

- Unidad de usuario systemd con clave administrativa en un archivo
  privado. [Instalar y arrancar el broker](INSTALAR_BROKER.md)
- `scripts/validate_release.py` ejecuta suite, handshake MCP stdio y
  pruebas Bubblewrap+broker con bases temporales; informa BLOCKED ante
  requisitos ausentes y no certifica estabilidad.
- CI (`.github/workflows/v02-tests.yml`): pruebas unitarias y handshake
  MCP en cada push y pull_request, con cancelacion de ejecuciones
  obsoletas.

## Decisiones deliberadas

No hay modelos, base vectorial, cron ni servidor web publico. El broker
es el unico proceso residente opcional; el resto funciona bajo demanda.
Los componentes futuros deben seguir siendo deterministas, modulares y
eficientes. Ver hoja de ruta SIN IA.
