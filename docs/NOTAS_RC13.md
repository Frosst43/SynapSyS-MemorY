# SynapSyS-MemorY RC13 · Conectar tus asistentes

La pestaña **Conexiones** del panel oscuro configura Harness, Hermes CLI y OpenCode desde el escritorio. Empieza con perfiles de prueba. La conexión es opcional, local y temporal. No cambia el modelo ni sustituye la memoria predeterminada de tus asistentes.

## Instalar en Linux

1. En un escritorio Debian 13 o Ubuntu/Kubuntu 26.04 compatible, abre **synapsys-memory_1.0.0rc13_all.deb** con Discover o el instalador de aplicaciones. Pulsa **Instalar**. El gestor puede necesitar Internet para obtener dependencias del sistema, entre ellas Qt y Python YAML.
2. Abre **SynapSyS-MemorY · Administración** en el menú de aplicaciones y completa el asistente de inicio del servicio de usuario. Espera al indicador **En línea**. Si actualizas, respalda primero tu base, cierra las sesiones y reinicia el servicio y el panel con la misma versión.
3. Comprueba que has instalado el cliente que quieres usar y que su perfil admite herramientas MCP por entrada y salida estándar. No necesitas instalar el SDK de MCP para las conexiones del asistente. La aplicación no descarga modelos. La rueda de Python es una opción para usuarios con el extra de panel instalado.

## Crear una conexión

1. Cierra el perfil que quieras configurar. En Memory abre **Conexiones → Nueva conexión**. Elige el cliente, un espacio y la duración del acceso. Usa nombres sin espacios, por ejemplo «personal» y «atlas».
2. Para consultar recuerdos deja desmarcada la segunda casilla de proyecto. Si quieres propuestas entre proyectos, activa **Vincular dos proyectos** y usa dos perfiles independientes. Solo si necesitas trabajar con textos activa también la opción de archivos.
3. Pulsa **Elegir perfiles**. Escribe el nombre del proyecto en Memory. Pulsa **Elegir perfil** y selecciona su carpeta de configuración. Hazlo también para el segundo proyecto si lo has activado. El selector muestra directorios ocultos. Asegúrate de que tu cliente va a abrir ese perfil.
4. Pulsa **Revisar conexión**. Comprueba rutas, nombres y duración. Hasta que pulses **Guardar conexión** no se conceden permisos ni se escriben los perfiles. Se crea el archivo indicado si falta o se agrega únicamente la entrada de Memory. La copia actualizada queda privada para tu usuario.
5. Vuelve a abrir el cliente. Si te pide permiso para conectar Memory, revisa el nombre del programa y la carpeta. Prueba «Consulta memory_context y dime dónde lo dejamos». Si no hay recuerdos aún, una respuesta vacía es normal. El panel verifica las sesiones y la configuración escrita. La disponibilidad de las herramientas en el chat depende también del cliente y sus permisos.

| Cliente | Carpeta que debes elegir |
| --- | --- |
| Harness | El directorio personal del perfil que carga cordis.patch.yml. Requiere el complemento @deepseek-ai/dsh-mcp-client. |
| Hermes CLI | El directorio del perfil que contiene config.yaml. Usa la sección mcp_servers. |
| OpenCode | El directorio del perfil con opencode.json. Elige el modo habitual si agrupa servidores en mcp.servers o el formato plano si van directamente en mcp. |

Usa perfiles de confianza en carpetas propias, sin enlaces ni otros escritores. Se admite JSON estricto y YAML sencillo, hasta 512 KiB. No se combinan perfiles con claves duplicadas, directivas YAML avanzadas, entradas de Memory preexistentes o formatos ambiguos. Crea otro perfil desde tu cliente si el actual es incompatible. Cada conversación de un perfil tiene el mismo proyecto. El asistente no separa dos chats que usen un perfil común.

## Revisar propuestas

Con dos perfiles enlazados, deja Memory abierto. Desde Atlas pide «Usa memory_propose para proponer en boreal una nota con el texto Entrega revisada». Revisa ambos proyectos y el texto. Pulsa **Cancelar**. Solicita otra propuesta y pulsa **Autorizar una vez**. La ventana se cierra sin aprobar a los 45 segundos. Comprueba la respuesta en el chat y el recuerdo en Boreal. No repitas una operación si se pierde la respuesta sin comprobar antes el destino.

Se permite proponer notas y correcciones. Para proponer ediciones y recuentos se necesitan dos carpetas privadas distintas, separadas de los perfiles. Solo se admiten archivos .txt y .md privados existentes de hasta 600 caracteres. La edición sustituye todo el texto. El único comando disponible es el recuento fijo de líneas. El panel no controla las herramientas propias de los clientes ni sus accesos directos al sistema. Los textos que uses con un proveedor externo pueden llegar a ese proveedor.

## Desconectar o renovar

En **Conexiones**, elige una fila y pulsa **Desconectar**. Tras confirmar, Memory revoca las sesiones y retira sus entradas si el archivo sigue tal como se guardó. Si alguien lo ha modificado, conserva sus cambios e informa del conflicto. El acceso vence a los 30 minutos por defecto o al reiniciar el servicio. Para renovarlo desconecta y vuelve a vincular los perfiles. Reabre el cliente después de los cambios. **Actualizar** vuelve a comprobar las sesiones.

## English quick start

Install the Debian package with your desktop software manager. Open the Memory administration panel, complete local setup and wait for **En línea**. Close the client profile. Open **Conexiones → Nueva conexión**, choose Harness, Hermes CLI or OpenCode, a workspace and a duration. Select the client's profile folder, review the exact path and save. Use two separate profiles to request cross-project actions. Reopen your client and try memory_context. Keep Memory open for one-time decisions. **Desconectar** revokes access and removes the inserted settings from unchanged profiles. The desktop connector needs no additional MCP SDK. This local candidate does not change model settings or intercept other client tools.
