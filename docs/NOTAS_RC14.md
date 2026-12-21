# SynapSyS-MemorY RC14 · Un interruptor por asistente

## Activar o desactivar

1. Abre SynapSyS-MemorY desde el menú de aplicaciones y entra en **Conexiones**.
2. Enciende el interruptor de Harness, Hermes u OpenCode. Si usas varios perfiles, comprueba el nombre que aparece en la fila. El interruptor solo afecta al perfil visible.
3. Si el cliente estaba abierto, vuelve a abrirlo para que lea la nueva configuración. Si te pide permiso para usar Memory, revisa el nombre y la ruta del conector.

Ya puedes pedir «Recuerda que prefiero los informes en español». Luego prueba «¿Qué idioma prefiero para los informes? Usa Memory». Si activas varios clientes, una nota general guardada desde uno se puede consultar desde los otros. Evita guardar secretos o información privada de un proyecto en el espacio general. La IA y el cliente deben admitir herramientas MCP y permitir su uso. El interruptor pone las herramientas a disposición del cliente. El uso automático en cada turno depende del cliente y del modelo.

**Para apagar Memory**, vuelve a pulsar el interruptor. Se revoca el acceso sin borrar los recuerdos. Una ventana ya abierta puede seguir mostrando las herramientas hasta que la vuelvas a abrir, pero sus credenciales ya no funcionan.

## Qué hace la conexión

La memoria general permite leer y añadir notas en el mismo espacio local para todos los perfiles activados. No da acceso a otros proyectos, edición, borrado, archivos o comandos. Para esas necesidades abre **Por proyecto** y usa perfiles independientes. Evita mezclar los dos modos en el mismo perfil. El acceso de un cliente a archivos u otras herramientas ajenas a Memory depende de sus propios permisos.

El panel recuerda los interruptores encendidos. Renueva sus sesiones de 24 horas cuando está abierto y recupera las conexiones tras reiniciar el servicio. Si has tenido el panel cerrado y el acceso ha caducado o has reiniciado el servicio, abre Memory antes que el cliente. Se revisan la configuración, las credenciales y los permisos. Al detectar cambios en el perfil se corta el acceso y se conservan los cambios del usuario. Si aparece una entrada pendiente, restaura la configuración anterior antes de retirarla. Una revocación detectada desactiva la renovación.

## Detección

El panel solo inspecciona ubicaciones locales conocidas y sus perfiles directos, sin ejecutar el contenido y sin enviar ajustes a un proveedor. Pulsa **Actualizar** si acabas de instalar o abrir un cliente.

- Harness admite la carpeta DSH_HOME, la ubicación predeterminada ~/.dsh y ubicaciones habituales de deepseek-harness/state. Puede reconocer parches Cordis de perfiles como web y headless. Un parche general de Harness afecta a todos sus perfiles.
- Hermes CLI reconoce HERMES_HOME, ~/.hermes y sus perfiles con config.yaml.
- OpenCode admite OPENCODE_CONFIG, OPENCODE_CONFIG_DIR y la carpeta de configuración XDG. Se detectan opencode.json y opencode.jsonc, incluidos comentarios y comas finales. Los servidores pueden estar agrupados o en formato plano.

Un perfil sin ubicación reconocible o con entradas incompatibles requiere revisión. El asistente no sustituye otras conexiones. Si una carpeta personal permite escritura al grupo, al encender el interruptor se muestran las rutas y los permisos afectados. **Proteger y activar** comprueba de nuevo el perfil después del cambio. Solo si lo autorizas se quitará la escritura al grupo en esas carpetas. Cancelar mantiene todo igual. El cambio no se revierte al desconectar. Si la carpeta es compartida, cancela y usa un perfil privado.

## Instalación gráfica

En un escritorio Debian 13 o Ubuntu/Kubuntu 26.04 compatible, abre synapsys-memory_1.0.0rc14_all.deb con el instalador gráfico. El gestor puede necesitar Internet para obtener las bibliotecas de la distribución. Inicia SynapSyS-MemorY · Administración y sigue las indicaciones del primer arranque. El conector del panel funciona sin instalar un SDK de MCP aparte. Para actualizar, respalda antes tu base y cierra las sesiones activas. Mantén el servicio, el panel y el conector en la misma versión. La instalación no activa perfiles por sí sola.

## English quick start

Open the desktop panel and select **Conexiones**. Turn Memory on for the desired client and reopen that client if necessary. When several profiles exist, check the selected profile name. Enabled assistants can read and add notes in one shared general notebook. Switching off revokes access and preserves the notes. For separate project permissions use **Por proyecto**. Open the panel after restarting the service or when a 24-hour session has expired. Use a private profile and review any proposed folder permission changes before accepting.
