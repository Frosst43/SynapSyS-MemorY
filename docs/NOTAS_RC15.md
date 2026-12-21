# RC15 · Continuar en otro asistente

Candidata local de evaluación. [Instalación, interruptores, privacidad y sesiones](NOTAS_RC14.md).

## Panel portátil de evaluación

Linux conserva el panel completo al abrir `synapsys-memory-panel`. El comando `synapsys-memory-panel --portable` abre el panel independiente. Es el panel predeterminado del lanzador en Windows y macOS. El resto de esta guía describe el escritorio completo de Linux.

| Plataforma | Carpeta privada del panel portátil | Estado de esta revisión |
| --- | --- | --- |
| Linux | `$XDG_DATA_HOME/SynapSyS-MemorY-Native` o `~/.local/share/SynapSyS-MemorY-Native` | Prueba local con Wayland |
| Windows | `%LOCALAPPDATA%\SynapSyS-MemorY-Native` | Experimental, pendiente de ejecución en Windows |
| macOS | `~/Library/Application Support/SynapSyS-MemorY-Native` | Experimental, pendiente de ejecución en macOS |

Instala la rueda local con el extra de escritorio en una instalación de Python que permita paquetes de usuario. Requiere SQLite FTS5, PySide6 Essentials y PyYAML. Usa Python 3.13 o posterior en Windows para la creación de directorios privados en NTFS. En macOS y Linux se requiere Python 3.11 o posterior. Si tu distribución gestiona Python, respeta sus restricciones. En Debian usa el paquete del sistema. Los comandos de pip pueden descargar dependencias. El directorio de comandos de Python debe estar en PATH.

```powershell
py -3.13 -m pip install --user "./synapsys_memory-1.0.0rc15-py3-none-any.whl[panel]"
synapsys-memory-panel
```

```sh
python3 -m pip install --user "./synapsys_memory-1.0.0rc15-py3-none-any.whl[panel]"
synapsys-memory-panel --portable
```

1. Elige Harness, Hermes, OpenCode, su formato clásico u otro cliente MCP por stdio. El acceso empieza desactivado. Decide si además de leer puede crear notas y relevos. Pulsa **Autorizar acceso**.
2. Copia el fragmento e incorpóralo a un perfil de prueba de confianza. Conserva las demás entradas. Reinicia el cliente. El permiso indica autorización, no confirma que el asistente se haya conectado.
3. Prueba `memory_remember` y `memory_recall` con una nota ficticia. Para continuar en otro cliente usa `memory_handoff` y `memory_resume`. Todos los perfiles autorizados comparten el mismo cuaderno. Evita secretos y datos de proyectos privados.
4. **Revocar acceso** invalida el enlace incluso en un proceso abierto. Para cambiar el permiso revoca, vuelve a autorizar y sustituye el fragmento. Al cerrar el panel se suspenden las conexiones. Al reabrirlo se recuperan los permisos conservados. Antes de desinstalar, revoca los permisos y retira los fragmentos. Desinstala la rueda con el mismo Python y `-m pip uninstall synapsys-memory`. Se conserva la carpeta de datos.

Este panel usa un cuaderno independiente. No importa ni modifica las bases del escritorio Linux ni los perfiles. Solo el propietario del panel abre SQLite en este flujo. El conector usa un canal local y comprueba el permiso en cada operación. El enlace apunta a un archivo privado. No compartas ese archivo ni la carpeta de datos. Un programa que corre con tu misma cuenta y puede leer tus archivos no queda aislado. Usa únicamente clientes de confianza. Si la carpeta no supera la comprobación de permisos, se detiene el arranque. No se corrigen permisos existentes automáticamente.

La gestión automática de perfiles, las acciones entre proyectos, el servicio en segundo plano, la restauración gráfica y los diagnósticos completos siguen en el panel de Linux. Esta rueda no incluye instaladores MSI o DMG. Para validar una máquina real con las dependencias ya instaladas, ejecuta desde el código fuente `python tests/check_native_install.py RUTA_A_LA_RUEDA`. Instala en una carpeta temporal sin red, prueba los lanzadores y los permisos y retira esa copia. Requiere una sesión gráfica real.

**English.** Run `synapsys-memory-panel --portable` for the separate shared notebook. Windows and macOS default to this experimental panel and still need native validation. Choose a trusted client, grant read-only or read-and-create access and merge the snippet into its MCP settings. Keep the panel open. Revoke access to invalidate a link permanently. Closing pauses access, reopening restores authorized links. Linux retains the full desktop by default.

## Relevos por carpeta en Harness web

En Linux, el interruptor de Harness web crea conexiones por carpeta desde la RC15-7. Para actualizar una conexión antigua, termina los turnos, desactiva y reactiva Memory en el perfil web, comprueba «Relevos por carpeta» y vuelve a elegir Autoguardado si lo deseas. Reinicia Harness web. El resumen general anterior se conserva sin atribuirlo a ningún proyecto. Las notas generales continúan compartidas.

Abre dos conversaciones, una en cada carpeta. Deja una decisión, un avance y un siguiente paso diferentes y despídete. Abre un chat nuevo en cada carpeta y escribe «continúa». Cada carpeta devuelve su propio resumen. Los chats en la misma carpeta comparten el último, aunque sus títulos difieran. Si falta una carpeta válida o cambia tras la conexión, el adaptador bloquea el acceso. Abre otro chat en la carpeta correcta. Una carpeta nueva, movida o renombrada puede empezar sin relevo. Si dos proyectos se abren en una carpeta común, el texto del chat no los separa.

La identidad se calcula en Harness con la ruta real, el dispositivo y el inodo. El servicio verifica la autorización de la conexión antes de consultar o guardar en un espacio reservado. El modelo no elige el destino. Los resúmenes entran en la copia de seguridad de Memory. Este mecanismo evita mezclas accidentales y no aísla procesos que ya tengan acceso a los archivos del usuario. Mantén los datos privados fuera de las notas generales. El panel portátil, Harness headless, Hermes y OpenCode conservan sus modos previos.

**Harness web on Linux, revision 7.** Reconnect older web profiles with the Memory switch, re-enable autosave if desired, then restart Harness. Open each project in its own folder. New chats in that folder resume its latest handoff. General notes remain shared. Old shared handoffs stay in the general notebook. Moving a folder can change its identity.

## Escritorio completo de Linux

Los pasos para intercambiar relevos generales se aplican a los perfiles sin la función por carpeta.

1. Activa dos perfiles privados de prueba desde **Conexiones**. Vuelve a abrir sus clientes si hace falta.
2. En un chat escribe «Guarda un relevo compartido. Decisión: formato PDF. Hecho: portada revisada. Siguiente paso: comprobar el índice».
3. En otro asistente abre un chat nuevo y escribe solo «continúa». Comprueba las tres referencias. La respuesta debe presentar el estado sin ejecutar acciones.
4. Si el cliente no consulta el relevo, pide «Usa memory_resume». Si no hay relevo, aporta contexto. Apagar el interruptor retira el acceso sin borrar los datos.

**Un relevo general compartido.** Los perfiles con relevo general pueden leerlo y añadir otro. Se usa el último resumen válido de relevo si encabeza la lista de resúmenes vigentes. Una nota normal no lo desplaza. Un resumen ajeno o inválido en primer lugar impide la recuperación. Repetir un relevo antiguo idéntico no lo vuelve a situar en cabeza. Comprueba el indicador current. Cada nuevo relevo retira el anterior. Si el último caduca o se elimina, pide contexto para continuar.

En el modo manual, pide el relevo al asistente. El conector no vigila conversaciones, no guarda el historial al cerrar y no selecciona el proyecto por carpeta. La herramienta de escritura está disponible para el asistente autorizado y la petición explícita es una instrucción al modelo, no una confirmación técnica. No incluyas secretos ni información privada. Si trabajas en proyectos distintos, utiliza **Por proyecto** con perfiles separados. Este modo mantiene sus permisos y su propia recuperación con memory_context.

El modelo y el cliente deben admitir y utilizar las herramientas MCP. La consulta en respuesta a «continúa» depende de su elección. El servicio de escritorio puede renovar el acceso con el panel cerrado.

## English quick start

Enable two test profiles in **Connections** and restart those clients if needed. Ask one assistant to save a shared handoff with the current decision, work completed and next step. In a new chat in the other assistant, say “continue”. If necessary, explicitly request memory_resume. The latest shared handoff is visible to every enabled profile. Keep private projects separate using **By project**. Manual saving is explicit, automatic retrieval depends on tool support and model behavior. Closing a chat does not save a transcript.

## Autoguardado y ventana cerrada

El interruptor del asistente mantiene su significado. Para que el asistente pueda guardar un relevo por iniciativa propia, marca **Autoguardado** en el perfil conectado y acepta el aviso. Es opcional y viene apagado. Vuelve a abrir el cliente para actualizar las herramientas. Si lo desmarcas, la operación de autoguardado deja de estar disponible incluso para conexiones abiertas. Siguen disponibles las notas y el relevo manual. Apaga el interruptor de Memory para retirar el acceso completo.

Al terminar una tarea o despedirte, el cliente puede guardar la decisión, el trabajo hecho y el siguiente paso. Por ejemplo, «Quedamos en PDF. Ya revisé la portada. Mañana toca comprobar el índice. Lo dejamos aquí». Comprueba el relevo en un chat nuevo con «continúa». El alcance depende del perfil y de la carpeta en Harness web. No actives el autoguardado con datos privados. El filtro de credenciales, correos y rutas comunes es parcial. El asistente decide cuándo llamar a la herramienta. El conector no recibe el historial ni un aviso fiable al cerrar la aplicación de golpe.

Con el servicio de escritorio del propietario actualizado y en ejecución, puedes cerrar la ventana de administración. El servicio verifica cada minuto las conexiones generales autorizadas y renueva las próximas a vencer. Al reiniciarse recupera las conexiones vigentes. Los perfiles de proyecto no se renuevan por este mecanismo. Si el perfil cambia o revocas el acceso, revisa Conexiones. El arranque al iniciar sesión requiere tener habilitado el servicio local. Reinicia el servicio después de actualizarlo cuando no haya operaciones activas.

**English.** Opt in to Autosave for each trusted profile. Reopen the client after changing the setting. The assistant can save a shared handoff when you finish a task or say goodbye. Tool use depends on the client and model. Abrupt exits may lose the last turn. The running desktop broker renews general connections with the panel closed.

## Copias y restauración

En **Copias** puedes activar una copia local cada 24 horas. La opción viene apagada. La primera se crea al activar si existe la base. El servicio de escritorio del propietario revisa cada minuto si falta una copia, también al arrancar y con el panel cerrado. Si el equipo está apagado o suspendido, hará una al volver a estar disponible. Pulsa **Actualizar** para revisar el último resultado. Con **Crear copia** puedes guardar otra en cualquier momento si ya tienes una base.

Las copias contienen los registros de todos los espacios y proyectos, incluidos los relevos y las fechas de caducidad. Se guardan en una carpeta privada junto a la base, por defecto `~/.local/state/synapsys-memory/memory.sqlite3.backups`. No incluyen la configuración, las sesiones, los archivos de claves ni el historial de auditoría. Los secretos que escribas dentro de un recuerdo sí se copian. Los archivos no están cifrados. No compartas la carpeta, mantén los agentes sin acceso a ella y protege el disco.

Se conservan por separado las últimas 7 copias diarias, 5 manuales, 3 de instalación y 3 anteriores a una restauración. Se rotan por cantidad, sin caducidad por días. Desactivar la función conserva las copias existentes. Borrar un recuerdo de Memory no lo borra de las copias. Una copia en el mismo disco no cubre la pérdida del equipo o del disco.

1. Pausa tus chats. Elige la fecha y pulsa **Verificar**. Memory revisa la suma SHA-256, la estructura y la integridad SQLite. La suma sirve para detectar daños accidentales.
2. Pulsa **Restaurar…** y revisa el recuento. **Cancelar** es la opción predeterminada. Aceptar reemplaza todos los proyectos, también los que hayas creado después. Puede recuperar recuerdos borrados. No se combinan bases.
3. Antes del cambio se guarda una copia del estado actual. Si falla, la operación se detiene. La escritura usa una transacción, mantiene el registro de auditoría actual, avanza las revisiones y reconstruye la búsqueda. Comprueba el resultado en **Recuerdos**. Si quieres deshacerlo, verifica y restaura la copia **Antes de restaurar** correspondiente.

La restauración requiere el servicio actualizado y una base legible o ausente. Si la base actual está dañada, conserva todos sus archivos y las copias por separado antes de intentar repararla. El panel solo utiliza el formato de copias que genera esta función. Una copia completa de la CLI tiene otro formato.

**English.** In **Backups**, opt into daily local backups or choose **Create backup**. The desktop service runs the schedule even when the window is closed. Select a snapshot, choose **Verify**, then **Restore…** to review and confirm replacement of all projects. The previous state is saved first. Snapshots are unencrypted and may retain deleted memories. The last 7 daily, 5 manual, 3 installation and 3 pre-restore snapshots are kept separately.

## Instalar, actualizar y desinstalar en Linux

Esta revisión Debian es **1.0.0~rc15-7**. El gestor del sistema gestiona el programa de todo el equipo. La aplicación conserva los recuerdos en la carpeta privada de cada usuario. Para instalar, abre el archivo oficial `synapsys-memory_1.0.0rc15_all.deb` con Discover u otro instalador de paquetes Debian. Comprueba el origen y la suma publicada antes de autorizarlo. Si faltan bibliotecas, el gestor necesita acceso a los repositorios de la distribución. Abre **SynapSyS-MemorY — Administración** y pulsa **Activar Memory**.

### Actualizar

Pausa los chats. En **Instalación → Elegir paquete…** selecciona el nuevo archivo oficial. Se comprueban el nombre, la arquitectura y que la versión sea posterior. Esas comprobaciones no autentican al autor. Se guarda una copia verificada de los recuerdos y se abre el gestor de aplicaciones. Si tu escritorio abre un visor de archivos, elige «Abrir con» y tu instalador Debian. Confirma la actualización en el gestor. Cierra el panel anterior y abre el nuevo. Si el servicio sigue en otra versión, la pestaña **Instalación** permite guardar otra copia y reiniciarlo. Reabre los clientes para renovar las conexiones y revisa los permisos de proyecto.

Si vienes de RC14 o de una revisión que aún no tiene esta pestaña, abre el .deb con el gestor del sistema. El paquete cambia los archivos de programa y deja los datos en su sitio. En el panel nuevo pulsa **Reiniciar servicio…** si lo indica. La copia de esta ruta se genera al aplicar el servicio desde el panel, después de actualizar el paquete. Conserva una copia independiente antes de actualizar desde versiones antiguas.

### Desinstalar y volver a instalar

1. Cierra los chats. Apaga los interruptores de **Conexiones** y retira los vínculos de **Por proyecto**. Si aún hay sesiones, espera a su cierre o revoca sus permisos.
2. En **Instalación → Desinstalar…**, revisa el aviso. La acción detiene tu servicio y crea una copia verificada. Si no puede crearla, se interrumpe la retirada. Confirma el permiso en la ventana del sistema. El paquete se retira para todos los usuarios. En equipos compartidos coordina antes el cierre de los demás servicios. Cada cuenta conserva su información local.
3. Para volver, instala el paquete oficial y abre **Administración**. Pulsa **Reactivar Memory**. Se comprueban los registros conservados y se mantienen la clave y la política de consultas. Puedes cambiar el inicio automático. Activa de nuevo los perfiles que quieras utilizar.

El proceso guiado conserva la unidad de usuario desactivada, la clave en `~/.config/synapsys-memory/` y la base y copias en `~/.local/state/synapsys-memory/`. No borra datos privados. Eliminar directamente el paquete por otros medios no ejecuta la preparación del panel. Una instalación personalizada o una unidad modificada requiere su propio procedimiento de mantenimiento. Si el sistema rechaza la retirada, comprueba el estado antes de repetir. La pestaña de instalación solo se ofrece en el panel Debian de la cuenta local con las rutas predeterminadas.

**English.** Install the official .deb with your desktop package manager. In **Installation**, select a newer package to save a verified copy before opening the installer. Reopen the panel after the update and restart the service if prompted. Disconnect clients before guided removal. The system removes the program for all users. Private memory, keys and snapshots stay in each home directory. Install again and choose **Reactivate Memory** to resume.

## El proyecto de cada conversación

**Conexiones** comparte una libreta general entre perfiles. Reserva ese modo para información que puedan conocer todos los asistentes conectados. Para trabajar en dos proyectos privados, abre **Por proyecto → Nueva conexión**, elige el cliente, marca **Vincular dos proyectos** y asigna una carpeta de perfil distinta a cada uno. Mantén abierto el panel para responder a las solicitudes. Si tu pareja de perfiles se creó antes de esta revisión, desconéctala y vuelve a vincularla para habilitar las nuevas propuestas.

En los conectores de escritorio la identidad viene del permiso del servicio y del perfil. Los chats de un perfil de proyecto comparten su proyecto. Los relevos de Harness web tienen el alcance por carpeta descrito arriba. Cambiar de carpeta o nombrar otro proyecto en el mensaje no modifica esa identidad. Si el cliente no distingue perfiles, no utilices una misma conexión para dos proyectos privados. La integración gestionada de Harness conserva su mecanismo específico de identificación de chat y carpeta. Estas opciones de escritorio no adivinan el proyecto de un chat a partir de su texto.

- Pregunta «¿Qué proyecto tiene esta conexión? Usa memory_context». La respuesta de la herramienta incluye el cliente, el espacio y el proyecto verificados. Si hay un vínculo apto, indica también el proyecto asociado.
- Para una nota sin destino claro o en el proyecto activo, pide **memory_project_note**. El panel muestra el origen y el texto literal. Selecciona uno de los dos proyectos y autoriza una vez. No hay un destino marcado de antemano. Para una acción con destino explícito en el otro proyecto sigue disponible **memory_propose**. Solo permite la acción y el destino revisados.
- Para consultar el otro proyecto, pide **memory_linked_recall** con el proyecto y la consulta. Solo se ofrece si la política de lectura lo permite. El panel indica qué perfil recibirá los extractos y qué proyecto se consultará. Si autorizas, la búsqueda entrega una sola vez hasta tres fragmentos del cuerpo, con un presupuesto de 2048 bytes para los extractos. Esos datos podrían permanecer en el chat receptor.

Con un único perfil de proyecto el acceso sigue siendo de lectura. Cancelar, dejar pasar el plazo de 45 segundos o retirar el vínculo antes de ejecutar impide la operación. La elección de herramienta depende del cliente y de la IA. La autorización se aplica en el servicio de Memory y no gobierna herramientas externas del cliente.

**English.** Use a separate desktop profile per private project. Ask for memory_context to check its assigned scope. In a linked pair, memory_project_note asks you to choose the destination with no default. If policy allows, memory_linked_recall requests one approved search of the linked project. Keep the panel open to respond. Chats that share a profile also share its project.

## Vigencia de los recuerdos

Para guardar dos alternativas del mismo asunto, usa el mismo título y tipo en el mismo espacio y proyecto. Por ejemplo, guarda una decisión titulada «Formato de entrega» con el texto «PDF» y otra con «CSV». Memory aparta ambas de las consultas. Abre **Vigencia**, compara los textos y pulsa **Usar esta versión…**. Comprueba el proyecto y confirma. Si cancelas, las dos siguen pendientes. Si las alternativas cambiaron, actualiza la lista antes de elegir.

- La regla compara decisiones con decisiones y preferencias con preferencias. Ignora mayúsculas y diferencias de espaciado en los títulos. No interpreta sinónimos ni contradicciones en texto libre. Los perfiles generales comparten un solo ámbito.
- Al usar la herramienta `memory_remember` indica `kind=decision` o `kind=preference` y un título estable. Una nota ordinaria no activa esta comparación. Una corrección con `memory_update` cambia el contenido en el mismo registro. La auditoría conserva la revisión, sin copiar el texto anterior.
- En **Recuerdos → Retirar…** puedes sacar una nota de las consultas conservándola en **Vigencia**. Repetir un registro retirado no lo reactiva. Borrar uno no promueve a otro. La elección mantiene el vencimiento original. Puedes borrar una versión del historial con confirmación. Las copias anteriores podrían conservarla.
- La revisión de versiones corresponde al propietario con el servicio actualizado. Al abrir la base con el motor nuevo o restaurar una copia anterior se clasifican los registros que todavía existan. Haz una copia antes de actualizar y evita mezclar versiones del servicio. Los chats abiertos pueden conservar contenido ya leído.

### Reviewing conflicting memories

Use the same title for decisions or preferences about the same topic in the same project and space. Conflicting entries stay out of retrieval until the owner selects one under **Validity → Use this version…**. Matching ignores case and whitespace differences in titles. Free text is not interpreted. Retiring a memory keeps it available for owner review. Deleting the latest handoff does not bring back an earlier one.

## Diagnóstico automático

Abre **Conexiones → Diagnóstico**. La lista se actualiza al entrar y cada cinco segundos mientras está visible. También puedes pulsar **Comprobar ahora**. El servicio local recoge el último resultado incluso si cierras el panel.

- **Detectado** indica que Memory encontró una carpeta de perfil compatible. El cliente puede estar cerrado.
- **Válida** indica que la credencial actual, los permisos, el ámbito, la configuración y el servicio local concuerdan. Si aparece **Sin llamadas**, abre un chat nuevo y pide «Consulta los recuerdos recientes con memory_recent». Comprueba que se actualiza la hora. Iniciar el conector, listar herramientas y comprobar la sesión no cuentan como llamadas.
- **Última llamada MCP** muestra el nombre de la herramienta y el resultado que comunicó el conector. **Sin datos** indica una consulta atendida sin resultados. **Revisar** puede indicar una versión sin vigencia. **Error** indica que la herramienta no pudo completar la petición. El estado no prueba que el modelo haya leído o utilizado la respuesta.
- **Revocada** indica que se retiró la autorización. Cuando se pueda separar la entrada de Memory de los otros ajustes, pulsa **Reparar entrada…** y confirma su retirada. La reparación solo se ofrece para la memoria general sin sesión activa. Deja el acceso desactivado. Si cambió la propia entrada o el perfil se modificó durante la confirmación, se evita la escritura. Para los perfiles por proyecto, revisa la vinculación en **Por proyecto**.

El diagnóstico cubre los conectores de escritorio configurados por Memory. Las instalaciones manuales externas no se atribuyen a una sesión. El resultado es un aviso local de la sesión autenticada, no una prueba de identidad del proceso ni una comprobación del proveedor de IA. Solo se conserva en RAM la última herramienta reconocida, una categoría de resultado y la hora del servicio por permiso activo. Al renovar, revocar o terminar la sesión, o al reiniciar el servicio, se descarta ese dato. No se registran argumentos, consultas, respuestas ni claves en el diagnóstico. Actualiza el servicio y reabre los clientes al cambiar de versión.

### Connection diagnostics

Open **Connections → Diagnostics**. Profile detection, a valid local session and an actual tool request are separate checks. The panel refreshes every five seconds while visible. Ask the assistant to use `memory_recent` and check the timestamp. Only the latest tool name, outcome and time reported by each authenticated desktop session are kept in memory. Repair removes a verified inactive shared entry after confirmation and leaves access revoked.

## Idiomas y accesibilidad

En la configuración inicial o en el panel, pulsa **Idioma / Language** o **Ctrl+L**. Elige español, inglés o el idioma del sistema y pulsa **Aplicar**. La interfaz se actualiza sin reiniciar el servicio. Guarda antes los cambios que estés preparando en un formulario. La selección se guarda en `synapsys-memory-ui.ini` dentro del directorio de configuración del usuario. En modo automático, los entornos en español usan español y el resto usan inglés, salvo el entorno neutro C, que mantiene el español.

**Ctrl+F** abre la búsqueda de recuerdos. **F5** actualiza el panel. Usa **Tab** y **Mayús+Tab** para moverte entre controles, también en los campos de solo lectura. El foco es visible en el tema oscuro. El estado de la conexión se presenta en texto y se anuncia a las ayudas técnicas compatibles al cambiar. Las peticiones de otros proyectos abren con **Cancelar** seleccionado. **Escape** cierra sin aprobar. En una elección de destino tienes que seleccionar un proyecto antes de autorizar.

El idioma afecta a la interfaz. No se traducen los recuerdos, los proyectos, las consultas, el texto propuesto, las rutas ni los identificadores. Los diálogos nativos y mensajes del sistema pueden usar el idioma del escritorio. El cambio no afecta al idioma del modelo, del chat ni a las instrucciones de los conectores.

## Language and accessibility

Choose **Idioma / Language** or press **Ctrl+L** during setup or in the panel. Select English, Spanish or the system language and click **Apply**. The interface refreshes without restarting the memory service. Save any unfinished forms first. Your selection is stored separately from your memories and access settings.

Use **Ctrl+F** for memory search and **F5** to refresh the panel. **Tab** and **Shift+Tab** move between controls, including read-only fields. Cross-project requests start with **Cancel** selected. Press **Escape** to dismiss them. Explicitly choose a destination when asked. Memory never translates the content you are asked to approve. Native dialogs and operating system messages may follow your desktop language.
