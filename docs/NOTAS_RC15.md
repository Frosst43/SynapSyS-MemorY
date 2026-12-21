# RC15 · Continuar en otro asistente

Candidata local de evaluación. [Instalación, interruptores, privacidad y sesiones](NOTAS_RC14.md).

1. Activa dos perfiles privados de prueba desde **Conexiones**. Vuelve a abrir sus clientes si hace falta.
2. En un chat escribe «Guarda un relevo compartido. Decisión: formato PDF. Hecho: portada revisada. Siguiente paso: comprobar el índice».
3. En otro asistente abre un chat nuevo y escribe solo «continúa». Comprueba las tres referencias. La respuesta debe presentar el estado sin ejecutar acciones.
4. Si el cliente no consulta el relevo, pide «Usa memory_resume». Si no hay relevo, aporta contexto. Apagar el interruptor retira el acceso sin borrar los datos.

**Un relevo general compartido.** Todos los perfiles conectados a la memoria general pueden leerlo y añadir otro. Se usa el último resumen válido de relevo si encabeza la lista de resúmenes vigentes. Una nota normal no lo desplaza. Un resumen ajeno o inválido en primer lugar impide la recuperación. Repetir un relevo antiguo idéntico no lo vuelve a situar en cabeza. Comprueba el indicador current. Los recuerdos anteriores siguen disponibles como notas y eliminar el último puede hacer visible el anterior.

En el modo manual, pide el relevo al asistente. El conector no vigila conversaciones, no guarda el historial al cerrar y no selecciona el proyecto por carpeta. La herramienta de escritura está disponible para el asistente autorizado y la petición explícita es una instrucción al modelo, no una confirmación técnica. No incluyas secretos ni información privada. Si trabajas en proyectos distintos, utiliza **Por proyecto** con perfiles separados. Este modo mantiene sus permisos y su propia recuperación con memory_context.

El modelo y el cliente deben admitir y utilizar las herramientas MCP. La consulta en respuesta a «continúa» depende de su elección. El servicio de escritorio puede renovar el acceso con el panel cerrado.

## English quick start

Enable two test profiles in **Conexiones** and restart those clients if needed. Ask one assistant to save a shared handoff with the current decision, work completed and next step. In a new chat in the other assistant, say “continue”. If necessary, explicitly request memory_resume. The latest shared handoff is visible to every enabled profile. Keep private projects separate using **Por proyecto**. Manual saving is explicit, automatic retrieval depends on tool support and model behavior. Closing a chat does not save a transcript.

## Autoguardado y ventana cerrada

El interruptor del asistente mantiene su significado. Para que el asistente pueda guardar un relevo por iniciativa propia, marca **Autoguardado** en el perfil conectado y acepta el aviso. Es opcional y viene apagado. Vuelve a abrir el cliente para actualizar las herramientas. Si lo desmarcas, la operación de autoguardado deja de estar disponible incluso para conexiones abiertas. Siguen disponibles las notas y el relevo manual. Apaga el interruptor de Memory para retirar el acceso completo.

Al terminar una tarea o despedirte, el cliente puede guardar la decisión, el trabajo hecho y el siguiente paso. Por ejemplo, «Quedamos en PDF. Ya revisé la portada. Mañana toca comprobar el índice. Lo dejamos aquí». Comprueba el relevo en un chat nuevo con «continúa». Todos los perfiles conectados a la memoria general pueden leerlo. No actives el autoguardado con datos privados. El filtro de credenciales, correos y rutas comunes es parcial. El asistente decide cuándo llamar a la herramienta. El conector no recibe el historial ni un aviso fiable al cerrar la aplicación de golpe.

Con el servicio de escritorio del propietario actualizado y en ejecución, puedes cerrar la ventana de administración. El servicio verifica cada minuto las conexiones generales autorizadas y renueva las próximas a vencer. Al reiniciarse recupera las conexiones vigentes. Los perfiles de proyecto no se renuevan por este mecanismo. Si el perfil cambia o revocas el acceso, revisa Conexiones. El arranque al iniciar sesión requiere tener habilitado el servicio local. Reinicia el servicio después de actualizarlo cuando no haya operaciones activas.

**English.** Opt in to Autoguardado for each trusted profile. Reopen the client after changing the setting. The assistant can save a shared handoff when you finish a task or say goodbye. Tool use depends on the client and model. Abrupt exits may lose the last turn. The running desktop broker renews general connections with the panel closed.
