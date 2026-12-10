# Memoria por proyecto en DeepSeek Harness

El conector de desarrollo se ha probado con DeepSeek Harness 0.2.2-rc.5 y un modelo Qwen4 local en Strata. Al abrir una conversación, el plugin usa la carpeta **original** del chat. Si el propietario la ha inscrito, el broker emite una concesión temporal para ese proyecto. Cada conexión tiene su propia concesión. Cambiar el directorio de trabajo dentro del chat conserva la vinculación inicial.

## Trabajar con Qwen en un proyecto inscrito

Puedes abrir un chat nuevo en la misma carpeta y escribir lo que necesitas. Memory distribuye las reglas de uso y la descripción de cada herramienta por MCP. En Harness, el plugin también orienta al modelo según las herramientas disponibles en ese turno. El contenido de los recuerdos se recupera cuando Qwen lo consulta.

`AGENTS.md` es opcional. Si quieres que la guía de tu equipo mencione Memory, puedes incorporar el [bloque de ejemplo](../examples/AGENTS.memory.md). También se distribuye con el instalador y la rueda en `share/synapsys-memory/AGENTS.memory.md`, bajo el prefijo de instalación. El configurador solo gestiona la conexión del perfil de Harness.

| Si le pides a Qwen… | Qué debería hacer |
| --- | --- |
| «¿Por dónde seguimos?» | Consultar `memory_context` una vez y responder directamente en el chat con lo que consta. Si solo hay una decisión, basta con recordarla. Si no hay recuerdos, debe decirlo en ese mismo turno. En conectores anteriores utiliza `memory_recent(limit=3)`. |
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

Utiliza una instalación separada de Harness y un `DSH_HOME` propio si quieres mantener tu perfil habitual con Engram. Basta con compartir el endpoint local del modelo. El laboratorio necesita su propia instalación de Memory con el extra `mcp`, su base, su directorio privado de claves y sockets, y un broker en ejecución. La guía del broker describe su arranque. [Servicio local de Memory](../examples/systemd/synapsys-memory-broker.service)

En el siguiente ejemplo, el propietario ha definido `VENV`, `REGISTRY`, `DATA_SOCKET`, `ADMIN_SOCKET`, `ADMIN_KEY`, `BRIDGE_SOCKET` y `HOST_KEY_FILE` como rutas absolutas del laboratorio. El puente debe estar en su propio directorio privado. Conserva el archivo del registro y la clave en directorios privados fuera de las carpetas que editan los agentes.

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

Desde una terminal del propietario, con el puente en ejecución, instala el plugin en el perfil elegido. `HARNESS_APP` contiene el `node_modules` de la aplicación. `HARNESS_NODE` es el ejecutable Node de esa misma instalación. `PROFILE` apunta al directorio del perfil que vas a modificar.

```bash
MODULE=$("$VENV/bin/python" -c 'from importlib.resources import files; print(files("synapsys_memory").joinpath("integrations/harness/index.mjs"))')
CONFIGURE="$VENV/share/synapsys-memory/configure_harness.mjs"
"$HARNESS_NODE" "$CONFIGURE" enable --profile "$PROFILE" --harness-app "$HARNESS_APP" \
  --module "$MODULE" --command "$VENV/bin/synapsys-memory-harness-client" \
  --registry "$BRIDGE_SOCKET" --general-memory off
```

Arranca el perfil con un lanzador propietario que haya preparado esa tubería y montado únicamente los recursos previstos. Por ejemplo, en una instalación de desarrollo de confianza con su propio `DSH_HOME`, la orden siguiente inicia el backend web. Al usar contención por sistema operativo, efectúa la redirección en el proceso exterior al recinto y conserva la tubería hasta el proceso Node, dejando el archivo de la clave fuera del montaje.

```bash
cat -- "$HOST_KEY_FILE" | SYMEM_HARNESS_BOOTSTRAP=stdin "$HARNESS_NODE" "$HARNESS_APP/node_modules/@deepseek-ai/dsh/lib/bin.js" \
  web --host 127.0.0.1 --port 3081 --no-open
```

Selecciona la carpeta inscrita al crear el chat. La opción `off` deja las conversaciones generales del perfil piloto sin memoria. En perfiles que ya tengan una entrada stdio de Engram, `--general-memory engram` conserva explícitamente ese conector para chats generales. Una carpeta solapada con un proyecto protegido, un alias o un error de registro no habilita esa alternativa. El instalador conserva una copia privada para restaurar el perfil.

Los presets que ya tengas pueden usar Memory. La inscripción del proyecto establece los derechos máximos, y el sandbox de la sesión puede reducirlos. Para declarar un rol propio de solo lectura incluso en un sandbox con escritura, añade `--read-only-preset mi-revisor` al comando `enable`. La opción admite varios identificadores y conserva la protección anterior de `auditor-senior`. Si el perfil ya estaba configurado, utiliza `disable` y luego `enable` con las nuevas opciones.

Para retirar una carpeta, ejecuta `synapsys-memory-harness unregister --registry "$REGISTRY" --workspace "$WORKSPACE"` desde el entorno propietario. La operación cancela las concesiones vivas del proyecto emitidas por este registro. Si el broker estaba caído, repite la retirada al recuperarlo. Para quitar la integración del perfil utiliza `"$HARNESS_NODE" "$CONFIGURE" disable --profile "$PROFILE" --harness-app "$HARNESS_APP"`. El contenido almacenado y los demás perfiles se conservan.

## Alcance comprobado

En la prueba de continuidad con Qwen4 local se crearon dos proyectos vacíos. En el primero, Qwen guardó una decisión y luego corrigió su valor en el mismo recuerdo. El título se conservó y la revisión pasó de 1 a 2. Al preguntar «¿Por dónde lo dejamos?» en un chat nuevo de solo lectura, Qwen llamó una vez a `memory_context` y contestó con el valor corregido. En el segundo proyecto, la misma pregunta produjo una consulta vacía y una respuesta que indicaba que faltaban antecedentes. Las dos consultas dejaron intactos los recuerdos.

Con los presets Mínimo y Creador (Cordis), la misma pregunta obtuvo el valor corregido con una sola consulta a Memory. Mínimo recibió las descripciones de las herramientas sin la sección de instrucciones del plugin. En Estándar, Qwen explicó el límite al pedirle guardar una decisión durante `/plan`. La base siguió vacía. Tras `/plan off`, Qwen guardó la decisión en esa misma sesión. Una prueba independiente con el controlador nativo de Harness verificó el rechazo de una llamada de escritura durante la planificación.

En PTC con el runtime TypeScript, la herramienta que Harness expone directamente al modelo es `run_code`. El conector reconoce esa forma de ejecución y le muestra cómo invocar Memory desde el programa. Ante la pregunta de continuidad, Qwen ejecutó `run_code`, hizo una llamada interna a `memory_context` y contestó con el valor recuperado.

La integración separa los recuerdos que el broker entrega a cada conversación. El plugin confía en la carpeta y el modo de permisos que indica el host de Harness. El puente vuelve a verificar la inscripción y exige una prueba de autenticidad de un solo uso, ligada a la carpeta y al modo, antes de abrir una sesión del broker. Las concesiones terminan al cerrarse el transporte, al revocarlas o al caducar. Un reinicio del broker invalida las concesiones en memoria. Si una conversación abierta pierde la conexión, reabre el proyecto para que se emita otra conforme a la inscripción vigente.

Un proceso con terminal y acceso libre al sistema de archivos conserva los privilegios de su cuenta. Para proteger otras instalaciones frente a ese proceso, el despliegue necesita un límite de sistema operativo, por ejemplo una instancia separada con Bubblewrap y montajes explícitos. El aislamiento de recuerdos y la visibilidad de ficheros son propiedades distintas. Este conector se ha verificado en Linux. El acceso desde otros clientes o plataformas requiere evidencia propia.
