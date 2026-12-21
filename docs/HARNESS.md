# Memoria por proyecto en DeepSeek Harness

[RC11 · Conexión portátil por MCP](NOTAS_RC11.md) usa una concesión privada por perfil de un solo proyecto. Las instrucciones y descargas de RC10 corresponden a la candidata anterior.

La [guía de RC10](NOTAS_RC10.md) distingue la recuperación automática en sesiones gestionadas de la configuración habitual del cliente.

La candidata 1.0.0rc10 incluye el conector para DeepSeek Harness 0.2.2-rc.5, probado con Qwen4 local en Strata. Al abrir una conversación, el plugin usa la carpeta **original** del chat. Si el propietario la ha inscrito, el broker emite una concesión temporal para ese proyecto. Cada conexión tiene su propia concesión. Cambiar el directorio de trabajo dentro del chat conserva la vinculación inicial.

## Instalar la versión para Harness

En Linux necesitas Python 3.11 o posterior con `venv` y FTS5, DeepSeek Harness y el módulo MCP de esa instalación de Harness. El instalador `.deb` prepara el panel de escritorio. Para conectar Harness, instala la rueda con el extra `mcp` en un entorno dedicado y configura el perfil. [Descargas de RC10](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc10)

Si vas a abrir el panel gráfico desde esta misma instalación, elige el extra `[mcp,panel]`.

```bash
VENV="$HOME/.venvs/synapsys-memory-harness"
python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install 'synapsys-memory[mcp] @ https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys_memory-1.0.0rc10-py3-none-any.whl'
```

Si prefieres instalar desde el código, abre una terminal en la carpeta descomprimida del ZIP y utiliza `"$VENV/bin/python" -m pip install '.[mcp]'`. Ambas vías instalan los comandos, el plugin y el configurador. A continuación conecta el perfil al broker del propietario. [Código de RC10 en ZIP](https://github.com/Frosst43/SynapSyS-MemorY/archive/refs/tags/v1.0.0rc10.zip) · [Configurar la conexión](#despliegue-en-un-perfil-de-desarrollo)

## Empezar sin proyecto y vincular el chat más tarde

Abre un chat en una carpeta general y conversa con el modelo. Cuando quieras usar los recuerdos de un proyecto en ese mismo chat, espera a que termine el turno en curso.

1. Escribe `/memory` en Harness y copia la línea JSON que contiene `session` y `workspace`.
2. En el panel de Memory, pulsa **Vincular chat de Harness…**, pega la línea y elige un proyecto inscrito. Revisa el espacio, el nombre y los permisos y confirma con **Vincular**.
3. Vuelve al mismo chat y ejecuta `/memory`. Comprueba que indique **SynapSyS Memory vinculada a este chat**. Ya puedes preguntar por una decisión o una tarea de ese proyecto.

La vinculación es individual. El chat conserva su historial, su carpeta de trabajo y sus permisos de archivos. El proyecto elegido y el modo de Harness determinan qué operaciones de memoria hay disponibles. Para pasar a otro proyecto abre un chat nuevo. Puedes retirar el acceso individual desde el mismo diálogo con **Retirar vínculo**.

Si tu registro está en una ruta personalizada, abre el panel del propietario con `synapsys-memory-panel --harness-registry "$REGISTRY"` y sus opciones habituales de conexión al broker. Desde terminal, usa los valores literales de la línea JSON para las variables `SESSION` y `ORIGEN`, y la carpeta ya inscrita para `DESTINO`.

```bash
"$VENV/bin/synapsys-memory-harness" bind-chat --registry "$REGISTRY" \
  --session "$SESSION" --workspace "$ORIGEN" --project-workspace "$DESTINO"
```

Para retirar esa asociación:

```bash
"$VENV/bin/synapsys-memory-harness" unbind-chat --registry "$REGISTRY" \
  --session "$SESSION" --workspace "$ORIGEN"
```

## Trabajar con Qwen en un proyecto inscrito

Puedes abrir un chat nuevo en la misma carpeta y escribir lo que necesitas. Memory distribuye las reglas de uso y la descripción de cada herramienta por MCP. En Harness, el plugin también orienta al modelo según las herramientas disponibles en ese turno. El contenido de los recuerdos se recupera cuando Qwen lo consulta.

`AGENTS.md` es opcional. Si quieres que la guía de tu equipo mencione Memory, puedes incorporar el [bloque de ejemplo](../examples/AGENTS.memory.md). También se distribuye con el instalador y la rueda en `share/synapsys-memory/AGENTS.memory.md`, bajo el prefijo de instalación. El configurador solo gestiona la conexión del perfil de Harness.

| Si le pides a Qwen… | Qué debería hacer |
| --- | --- |
| «¿Por dónde seguimos?» | Consultar `memory_context` una vez y responder con el estado y el siguiente paso guardados. Si el último resumen está truncado y el paso pendiente queda fuera, puede abrir ese resumen una vez con `memory_get`. Si solo hay una decisión, basta con recordarla. Si faltan recuerdos, lo indica en ese turno. En conectores anteriores utiliza `memory_recent(limit=3)`. |
| «¿Por qué elegimos SQLite?» | Buscar ese tema con `memory_recall`. Si el extracto resulta insuficiente, abrir el recuerdo pertinente con `memory_get`. |
| «Recuerda que la siguiente tarea es revisar el instalador» | Guardar una tarea con `memory_remember` si la sesión permite crear recuerdos. La confirmación debe corresponder al resultado de la herramienta. |
| «Corrige esa tarea. El instalador que falta revisar es el de Windows» | Leer el texto completo, conservar el identificador y pasar la revisión leída a `memory_update` como `expected_revision`. Si hay varias tareas posibles o alguien cambió la tarea entretanto, aclararlo contigo. Si falta permiso para actualizar, indicarlo y dejar intacto el recuerdo. |

La reanudación breve se basa en lo guardado en Memory. El contexto presenta extractos del último resumen, tareas y decisiones, o recuerdos recientes si faltan esas categorías. Cada extracto incluye su identificador y revisión. Si además pides «comprueba en el repositorio si esa tarea está terminada», Qwen puede inspeccionar los archivos que permitan los permisos del chat. El plugin no guarda automáticamente conversaciones ni crea recuerdos para sustituir una actualización denegada.

Con un broker anterior, `memory_recent` devuelve hasta tres registros completos en esa consulta de reanudación. Una corrección conserva el título leyéndolo antes de enviar la revisión esperada. Si el conector solo tiene permiso de actualización, ese broker necesita un título explícito. La versión actual conserva el título dentro de la propia operación de actualización.

Un chat de solo lectura puede consultar el contexto y los recuerdos del proyecto. Si durante una conversación se reduce el permiso de Harness, una comprobación adicional bloquea las escrituras. La restricción del broker sigue vigente aunque cambie el prompt. Para consultar otro proyecto hace falta una solicitud de un solo uso aprobada por el propietario en el panel.

## Planificación y modos personalizados

En un preset que ofrezca `/plan`, puedes seguir consultando los recuerdos del proyecto mientras planificas. El conector comprueba el estado de planificación al ejecutar cada herramienta de SynapSyS Memory. En ese estado bloquea las altas, las correcciones y los borrados. También aplaza las consultas entre proyectos porque solicitarlas abre un trámite y recogerlas consume una aprobación. Al salir del plan vuelven a aplicarse los permisos de la sesión y del proyecto. Un proyecto inscrito en solo lectura conserva esa restricción.

Harness mantiene el catálogo MCP de la conexión abierta. Una herramienta puede seguir apareciendo en él mientras su ejecución está bloqueada. En PTC, las llamadas desde `run_code` pasan por el mismo control. En Mínimo, que sustituye las secciones de instrucciones del sistema, el modelo puede consultar las descripciones que publica cada herramienta.

## Despliegue en un perfil de desarrollo

Utiliza una instalación separada de Harness y un `DSH_HOME` propio si quieres mantener tu perfil habitual con Engram. Basta con compartir el endpoint local del modelo. El laboratorio necesita su propia instalación de Memory con el extra `mcp`, su base, su directorio privado de claves y sockets, y un broker en ejecución. [Arranque del broker](INSTALAR_BROKER.md)

Para una instalación personal con el broker estándar en ejecución, estas son sus rutas. En un laboratorio con broker propio, utiliza los sockets, la clave administrativa y el registro de esa instancia. Elige como `WORKSPACE` la carpeta ya existente del proyecto. Conserva el registro y las claves fuera de las carpetas que editan los agentes.

```bash
REGISTRY="$HOME/.synapsys-memory/harness/registry.json"
DATA_SOCKET="$XDG_RUNTIME_DIR/synapsys-memory-broker/data.sock"
ADMIN_SOCKET="$XDG_RUNTIME_DIR/synapsys-memory-broker/admin.sock"
ADMIN_KEY="${XDG_CONFIG_HOME:-$HOME/.config}/synapsys-memory/broker-admin.key"
BRIDGE_SOCKET="$XDG_RUNTIME_DIR/synapsys-memory-harness/bridge.sock"
HOST_KEY_FILE="$(dirname "$REGISTRY")/host.key"
WORKSPACE=/ruta/absoluta/al/proyecto
```

Inicializa el registro y la clave de firma una vez. Repite `register` para cada proyecto, con su carpeta, espacio, identificador y derechos. El puente crea su socket en un directorio privado separado.

```bash
"$VENV/bin/synapsys-memory-harness" init --registry "$REGISTRY" \
  --socket "$DATA_SOCKET" --admin-socket "$ADMIN_SOCKET" --admin-key-file "$ADMIN_KEY"
"$VENV/bin/synapsys-memory-harness" register --registry "$REGISTRY" \
  --workspace "$WORKSPACE" --space desarrollo --project mi-proyecto --rights read,write
(umask 077; "$VENV/bin/python" -c 'from pathlib import Path; import secrets,sys; p=Path(sys.argv[1]); f=p.open("xb"); f.write(secrets.token_bytes(32)); f.close()' "$HOST_KEY_FILE")
"$VENV/bin/synapsys-memory-harness-gateway" --registry "$REGISTRY" --socket "$BRIDGE_SOCKET" \
  --host-key-file "$HOST_KEY_FILE"
```

La última orden es un servicio de propietario que debe permanecer activo mientras se use Harness. Expone comprobación de carpeta y conexión MCP. El servidor MCP recibe una credencial temporal del broker. El lanzador de confianza entrega la clave de firma de 32 bytes una sola vez por una tubería en la entrada estándar del proceso de Harness, con la marca `SYMEM_HARNESS_BOOTSTRAP=stdin`. El plugin la utiliza en memoria para firmar solicitudes limitadas a una operación, carpeta, sesión y modo. El cliente recibe una firma breve de un solo uso. La clave del broker y la clave de firma cumplen funciones distintas. Mantén el perfil, plugins y ejecutables que leen esa tubería fuera del alcance de escritura de las herramientas del modelo. En un entorno con aislamiento de archivos, deja la base, el espacio de administración, la clave y el registro fuera de la vista del proceso de Harness y de su terminal.

Desde una terminal del propietario, con el puente en ejecución, instala el plugin en el perfil elegido. `HARNESS_APP` contiene el `node_modules` de la aplicación. `HARNESS_NODE` es el ejecutable Node de esa misma instalación. Para el perfil web, prepara el directorio bajo el mismo `DSH_HOME` que utilizarás al arrancar Harness. Si ya tienes un perfil de laboratorio, usa su ruta existente.

```bash
DSH_HOME="$HOME/.dsh-memory-laboratorio"
PROFILE="$DSH_HOME/profiles/web"
(umask 077 && mkdir -p "$PROFILE")
MODULE=$("$VENV/bin/python" -c 'from importlib.resources import files; print(files("synapsys_memory").joinpath("integrations/harness/index.mjs"))')
CONFIGURE="$VENV/share/synapsys-memory/configure_harness.mjs"
"$HARNESS_NODE" "$CONFIGURE" enable --profile "$PROFILE" --harness-app "$HARNESS_APP" \
  --module "$MODULE" --command "$VENV/bin/synapsys-memory-harness-client" \
  --registry "$BRIDGE_SOCKET" --general-memory off
```

Arranca el perfil con un lanzador propietario que haya preparado esa tubería y montado únicamente los recursos previstos. Por ejemplo, en una instalación de desarrollo de confianza con su propio `DSH_HOME`, la orden siguiente inicia el backend web. Al usar contención por sistema operativo, efectúa la redirección en el proceso exterior al recinto y conserva la tubería hasta el proceso Node, dejando el archivo de la clave fuera del montaje.

```bash
umask 077
cat -- "$HOST_KEY_FILE" | DSH_HOME="${DSH_HOME:?define el directorio de Harness elegido}" SYMEM_HARNESS_BOOTSTRAP=stdin "$HARNESS_NODE" "$HARNESS_APP/node_modules/@deepseek-ai/dsh/lib/bin.js" \
  web --host 127.0.0.1 --port 3081 --no-open
```

Selecciona la carpeta inscrita al crear el chat. La opción `off` deja las conversaciones generales del perfil piloto sin memoria. En perfiles que ya tengan una entrada stdio de Engram, `--general-memory engram` conserva explícitamente ese conector para chats generales. Una carpeta solapada con un proyecto protegido, un alias o un error de registro no habilita esa alternativa. El instalador conserva una copia privada para restaurar el perfil.

Harness aplica también `$DSH_HOME/cordis.patch.yml` a sus perfiles. Si ese archivo define Engram u otra instancia de SynapSyS Memory, el configurador indica el conflicto. Un `DSH_HOME` independiente permite conservar el proveedor del perfil habitual.

Los presets que ya tengas pueden usar Memory. La inscripción del proyecto establece los derechos máximos, y el sandbox de la sesión puede reducirlos. Para declarar un rol propio de solo lectura incluso en un sandbox con escritura, añade `--read-only-preset mi-revisor` al comando `enable`. La opción admite varios identificadores y conserva la protección anterior de `auditor-senior`. Si el perfil ya estaba configurado, utiliza `disable` y luego `enable` con las nuevas opciones.

Al conceder por primera vez acceso a un chat de carpeta, el adaptador fija su identidad de proyecto en un archivo privado `harness-chat-pins-*.sqlite3` junto al registro. Si retiras la carpeta y la inscribes para otro proyecto, los chats que ya usaban el anterior deben mantenerse separados. Conserva el nombre del registro y respalda ambos archivos juntos desde el entorno propietario, con el puente detenido. Las instalaciones anteriores empiezan a guardar estas asociaciones al emitir las nuevas concesiones.

Para retirar una carpeta, ejecuta `synapsys-memory-harness unregister --registry "$REGISTRY" --workspace "$WORKSPACE"` desde el entorno propietario. La operación cancela las concesiones vivas del proyecto emitidas por este registro. Si el broker estaba caído, repite la retirada al recuperarlo. Para quitar la integración del perfil utiliza `"$HARNESS_NODE" "$CONFIGURE" disable --profile "$PROFILE" --harness-app "$HARNESS_APP"`. El contenido almacenado y los demás perfiles se conservan.

## Alcance comprobado

En la prueba de continuidad con Qwen4 local se crearon dos proyectos vacíos. En el primero, Qwen guardó una decisión y luego corrigió su valor en el mismo recuerdo. El título se conservó y la revisión pasó de 1 a 2. Al preguntar «¿Por dónde lo dejamos?» en un chat nuevo de solo lectura, Qwen llamó una vez a `memory_context` y contestó con el valor corregido. En el segundo proyecto, la misma pregunta produjo una consulta vacía y una respuesta que indicaba que faltaban antecedentes. Las dos consultas dejaron intactos los recuerdos.

Con los presets Mínimo y Creador (Cordis), la misma pregunta obtuvo el valor corregido con una sola consulta a Memory. Mínimo recibió las descripciones de las herramientas sin la sección de instrucciones del plugin. En Estándar, Qwen explicó el límite al pedirle guardar una decisión durante `/plan`. La base siguió vacía. Tras `/plan off`, Qwen guardó la decisión en esa misma sesión. Una prueba independiente con el controlador nativo de Harness verificó el rechazo de una llamada de escritura durante la planificación.

En PTC con el runtime TypeScript, la herramienta que Harness expone directamente al modelo es `run_code`. El conector reconoce esa forma de ejecución y le muestra cómo invocar Memory desde el programa. Ante la pregunta de continuidad, Qwen ejecutó `run_code`, hizo una llamada interna a `memory_context` y contestó con el valor recuperado.

La integración separa los recuerdos que el broker entrega a cada conversación. El plugin confía en la carpeta y el modo de permisos que indica el host de Harness. El puente vuelve a verificar la inscripción y exige una prueba de autenticidad de un solo uso antes de abrir una sesión del broker. Las concesiones terminan al cerrar el transporte, revocarlas o alcanzar su caducidad. Si el broker o el puente se detienen, puedes seguir conversando con las herramientas del chat que estén disponibles. Cuando se restablezca el servicio, ejecuta `/memory` en el mismo chat para consultar el estado y renovar la conexión. En versiones anteriores del conector que carecen de ese comando, reabre el proyecto.

Un proceso con terminal y acceso libre al sistema de archivos conserva los privilegios de su cuenta. Para proteger otras instalaciones frente a ese proceso, el despliegue necesita un límite de sistema operativo, por ejemplo una instancia separada con Bubblewrap y montajes explícitos. El aislamiento de recuerdos y la visibilidad de ficheros son propiedades distintas. Este conector se ha verificado en Linux. El acceso desde otros clientes o plataformas requiere evidencia propia.
