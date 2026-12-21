# RC15 · Continuar en otro asistente

Candidata local de evaluación. [Instalación, interruptores, privacidad y sesiones](NOTAS_RC14.md).

1. Activa dos perfiles privados de prueba desde **Conexiones**. Vuelve a abrir sus clientes si hace falta.
2. En un chat escribe «Guarda un relevo compartido. Decisión: formato PDF. Hecho: portada revisada. Siguiente paso: comprobar el índice».
3. En otro asistente abre un chat nuevo y escribe solo «continúa». Comprueba las tres referencias. La respuesta debe presentar el estado sin ejecutar acciones.
4. Si el cliente no consulta el relevo, pide «Usa memory_resume». Si no hay relevo, aporta contexto. Apagar el interruptor retira el acceso sin borrar los datos.

**Un relevo general compartido.** Todos los perfiles conectados a la memoria general pueden leerlo y añadir otro. Se usa el último resumen válido de relevo si encabeza la lista de resúmenes vigentes. Una nota normal no lo desplaza. Un resumen ajeno o inválido en primer lugar impide la recuperación. Repetir un relevo antiguo idéntico no lo vuelve a situar en cabeza. Comprueba el indicador current. Los recuerdos anteriores siguen disponibles como notas y eliminar el último puede hacer visible el anterior.

La escritura requiere pedir el relevo al asistente. El conector no vigila conversaciones, no guarda el historial al cerrar y no selecciona el proyecto por carpeta. La herramienta de escritura está disponible para el asistente autorizado y la petición explícita es una instrucción al modelo, no una confirmación técnica. No incluyas secretos ni información privada. Si trabajas en proyectos distintos, utiliza **Por proyecto** con perfiles separados. Este modo mantiene sus permisos y su propia recuperación con memory_context.

El modelo y el cliente deben admitir y utilizar las herramientas MCP. La consulta en respuesta a «continúa» depende de su elección. Se conservan las sesiones y condiciones de renovación de la RC14.

## English quick start

Enable two test profiles in **Conexiones** and restart those clients if needed. Ask one assistant to save a shared handoff with the current decision, work completed and next step. In a new chat in the other assistant, say “continue”. If necessary, explicitly request memory_resume. The latest shared handoff is visible to every enabled profile. Keep private projects separate using **Por proyecto**. Saving is explicit, automatic retrieval depends on tool support and model behavior. Closing a chat does not save a transcript.
