# SynapSyS-MemorY · Hoja de ruta operativa para Qwen4

**Edición 1 · 20 de diciembre de 2026 · Documento vivo**  
**Paso activo → F0.3 · Programador y Auditor · un cliente por iteración**  
**Publicación estable BLOQUEADA.** La revisión independiente del §4 se realizó. Queda resolver su reserva sobre la validación en clientes reales y obtener el dictamen actualizado.

## Qué queremos conseguir

Frosst termina una sesión con Qwen4 en Strata y Harness. Al día siguiente abre el mismo proyecto en otra aplicación autorizada y escribe «continúa». En la primera respuesta recupera la decisión vigente, el avance comprobado y el siguiente paso. No tiene que copiar la conversación ni enseñar a cada modelo a usar Memory. Otro proyecto y un chat temporal quedan al margen.

La primera entrega se centra en el uso local. Una aplicación compatible podrá usar la misma memoria aunque cambie el modelo. Para servicios externos se incorporará una vía independiente y voluntaria. El propietario decide qué información puede salir del equipo.

| Orden | Resultado verificable | Estado de partida |
| --- | --- | --- |
| F0 | Dictamen sobre el candidato exacto, pruebas de instalación y decisión del propietario | **En curso** |
| F1 | Conexión local repetible, diagnóstico y restauración | Pendiente |
| F2 | Memory como opción predeterminada de chats generales y proyectos | Pendiente |
| F3 | Continuidad automática y relevo fiable entre dos clientes reales | Pendiente |
| F4 | Compatibilidad delimitada con Engram e importación reversible | Pendiente |
| F5 | Mejor búsqueda determinista y vocabulario confirmado | Pendiente |
| F6 | Experimento semántico local medido, separable y opcional | Pendiente |
| F7 | Distribución local y comparación reproducible | Pendiente |
| F8 | Acceso externo opcional para aplicaciones compatibles | Futuro, independiente de la salida local |

**Orden propuesto.** La primera versión se decide en F0. F7 prepara la distribución de las mejoras posteriores. La utilidad cotidiana se mide en F3. F6 puede terminar con la decisión de conservar solo la búsqueda léxica.

### Correspondencia con la propuesta inicial de Qwen4

Se conserva F0. La conexión rápida pasa a F1 y la migración se separa en F4. El uso diario de la antigua Fase 4 se adelanta a F2 y F3. Los alias de la antigua Fase 3 se miden en F5 antes del experimento semántico de F6. La distribución pasa a F7. F8 mantiene abierta la integración remota sin condicionarla a la primera entrega local.

**Material para el Auditor.** El paquete complementario incluye `00_EMPEZAR_AQUI.md`, `Matriz_F0.md` y la carpeta `antecedentes/` con ambas revisiones y sus registros. Este documento se puede leer por separado.

## Reglas de trabajo

1. Trabajar exclusivamente en `Frosst43/SynapSyS-MemorY`. Un paso por turno de trabajo. El Programador ejecuta, el Auditor contrasta y Frosst decide alcance, cambios de valores predeterminados y publicación. Dos sesiones Qwen4 cuentan como el mismo modelo para la independencia del §4.
2. Mantener el candidato de F0 en lectura. Guardar expedientes y registro en el laboratorio, fuera del repositorio. Tras F0, preparar cada cambio en una rama breve basada en el `develop` autorizado. No modificar `main`, retocar etiquetas, reescribir historial ni publicar por iniciativa propia.
3. Antes de cambiar algo, identificar el SHA y el estado del árbol, comprobar las instrucciones aplicables y definir el resultado esperado y la vuelta atrás. Usar proyectos, perfiles y bases desechables en las pruebas. No tocar las bases habituales ni migrar datos reales sin autorización.
4. Si el paso afecta a permisos, aislamiento, salida de datos, importación o nuevas dependencias, el Programador lo deja en **EN REVISIÓN** hasta el contraste del Auditor. Un resultado omitido o no ejecutable se identifica con su razón. Un cambio de SHA requiere identificar el delta y revalidar lo afectado.
5. Conservar SQLite, FTS5/BM25, el broker y las concesiones por proyecto. Mantener administración y datos separados. Una sesión no elige sus propios permisos. Conservar la aprobación puntual para consultas cruzadas. Ningún texto recuperado concede derechos ni sustituye los controles del ejecutor.
6. Cada sesión completa el registro final y deja un único paso siguiente. Ante un bloqueo, documentar la comprobación mínima que falta y detener el avance dependiente. Nunca transformar «pruebas de componentes superadas» en «versión estable aprobada».

## F0 · Resolver el bloqueo antes de añadir funciones

| Referencia comprobada | Identidad |
| --- | --- |
| [Candidato develop](https://github.com/Frosst43/SynapSyS-MemorY/commit/cff92bac2458e79b46532c3eb51062fb5ab8cff9) | `cff92bac2458e79b46532c3eb51062fb5ab8cff9` |
| [Evidencia de GitHub](https://github.com/Frosst43/SynapSyS-MemorY/tree/c22b9cfd0a19030daba81e7348c2b0b85f2e7b3b/evidencia) | `c22b9cfd0a19030daba81e7348c2b0b85f2e7b3b` · mismo código y 13 archivos de evidencia |
| [Etiqueta v1.0.0rc8](https://github.com/Frosst43/SynapSyS-MemorY/compare/98a7d2066598faebfdabe08eedb9715fff12ba35...cff92bac2458e79b46532c3eb51062fb5ab8cff9) | `98a7d2066598faebfdabe08eedb9715fff12ba35` · nueve commits por detrás del candidato |
| [Rama main](https://github.com/Frosst43/SynapSyS-MemorY/commit/fbc641305f60573e22aa8f2955fddb595d7eee62) | `fbc641305f60573e22aa8f2955fddb595d7eee62` en la revisión |

**Hechos anteriores.** El informe del 17/12 precede al PASS con dos UID del 19/12. El 20/12 la revisión independiente reprodujo los tres scripts, 52 pruebas de aislamiento, 34 de endurecimiento y 16 del broker. OSV analizó 32 versiones y devolvió cero avisos. D-01 se reprodujo mediante un ensayo equivalente, con la entrada visible y el límite de registro intacto. Los resultados se refieren a ese código y a aquellos entornos. El 8,0/10 pertenece al informe del 17/12.

**Reserva vigente.** El [criterio 7](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/docs/PROJECT_ISOLATION_SECURITY_GATE.md#L217-L225), la [matriz por cliente](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/docs/VERIFICACION_AISLAMIENTO.md#L80-L88) y el [validador](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/scripts/validate_release.py#L53-L66) separan los ensayos genéricos, la instalación real y el cierre manual. Un proceso Python que utiliza una concesión llamada `opencode` acredita el ensayo genérico. Falta evidenciar la ejecución desde la aplicación real.

### F0.1 · Auditor — reconciliar la evidencia

- Leer `evidencia/README.md`, el informe independiente incluido y las reglas locales completas de publicación si están disponibles. Comprobar SHA, filiación, estado local y correspondencia de los registros. Si el checkout local difiere, conservarlo intacto y utilizar una instantánea identificada del candidato si está disponible.
- Contrastar cada afirmación con código y registros. Distinguir resultados propios, archivados, limitaciones del entorno y material ausente. El ZIP independiente contiene el control adicional de conexión real al socket administrativo y una escritura denegada en B.
- Completar una copia de la matriz F0. Para cada cliente, buscar evidencia posterior válida y registrar versión, instalación y alcance. Incluir expresamente cualquier diferencia entre etiqueta, paquete instalado y candidato. Si falta el texto formal aplicable, indicar el límite de la evaluación.
- Entregar una matriz, un dictamen provisional y una sola tarea para el Programador. **Parar aquí en el primer turno.** No iniciar instalaciones, pruebas privilegiadas, funciones ni experimentos semánticos.

### F0.2 · Programador — validar una instalación reproducible

Preparar un perfil aislado con la versión construida desde el SHA revisado. Registrar huella del artefacto, procedencia, versión instalada, intérprete, extras y dependencias efectivas. Ejecutar el validador de componentes en el entorno de prueba y conservar `summary.json` y los registros. Verificar la negociación MCP real. Si la resolución de paquetes cambia, registrar y analizar ese inventario. No usar la etiqueta anterior como sustituto del candidato. Deshacer retirando únicamente el perfil y servicio temporales tras archivar evidencias.

### F0.3 · Programador y Auditor — un cliente por iteración

Usar la matriz adjunta. Priorizar OpenCode por su presencia en la aceptación del repositorio. Repetir para Codex y OpenClaw conforme al criterio escrito. Registrar también Harness con Qwen4 para uso diario y Hermes si se incluye en el alcance. Una prueba antigua de Hermes rc1 queda como antecedente. Cualquier exclusión de un requisito vigente necesita una decisión expresa y documentada del propietario.

Con dos proyectos sintéticos, verificar escritura autorizada en A y denegada en B desde el ejecutor real. Verificar contenido desde fuera, consultas acotadas, retirada de la concesión previa, cierre del proceso anterior y acceso a B solo tras autorización. Comprobar las cuentas y credenciales de destino sin registrar secretos. Cerrar cada caso con el Auditor. Si se detecta un defecto, aislar su corrección y volver a identificar el candidato.

### F0.4 · Auditor y propietario — decidir la salida

El Auditor reevalúa el expediente según las reglas vigentes, incluida la independencia, y emite **APTO** o **BLOQUEADO** con SHA, artefactos, clientes cubiertos, reservas y evidencia. El propietario confirma la aceptación de uso diario y decide la publicación. Si corresponde publicar, utilizar una versión y etiqueta nuevas y verificar el artefacto final. Documentar la decisión si se aplaza la distribución. Mientras siga bloqueado, no abrir F1 ni hacer el experimento en paralelo.

## F1 · Conectar y diagnosticar

| Paso | Trabajo | Prueba de aceptación y reversión |
| --- | --- | --- |
| F1.1 | Diseñar `doctor` en lectura. Mostrar versión, capacidades, base activa, broker, MCP, permisos, ámbito, FTS5 y estado del adaptador. Ocultar secretos y rutas sensibles en informes compartibles. | Distingue la base de ejemplo de la CLI en `.local/share` y la del broker en `.local/state`. Explica desconexión y falta de permiso sin crear ni fusionar bases. |
| F1.2 | Preparar una sola orden de conexión por perfil. Ofrecer simulación previa, copia de configuración y desactivación. | En un perfil real desechable, conectar dos veces produce una sola integración. Desactivar recupera el estado previo sin perder cambios posteriores. |

Los nombres de comandos nuevos son propuestas. No presentarlos como disponibles hasta comprobar la instalación. Una conexión local no habilita red ni importa historiales.

## F2 · Memoria predeterminada por perfil

**F2.1.** Incorporar SynapSyS-MemorY a la opción de memoria general de Harness. El [configurador actual](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/scripts/configure_harness.mjs#L177-L181) admite `off` y `engram`. Actualizar también la validación del plugin y el otorgamiento de permisos. Conservar perfiles anteriores y permitir elegir Memory como predeterminada al instalar.

**F2.2.** Probar las cuatro situaciones siguientes y sus transiciones.

| Sesión | Qué recibe |
| --- | --- |
| General autorizada | Ámbito personal explícito, separado de los proyectos |
| Proyecto inscrito | Su memoria autorizada y solo las preferencias que el propietario haya compartido expresamente |
| Temporal | Ninguna lectura o escritura persistente |
| Registro ambiguo, revocación o caída del broker | Estado visible de indisponibilidad. Nunca cambiar silenciosamente a la memoria personal o a otro proveedor |

Al vincular un chat general ya iniciado, evitar trasladar su contenido privado. Ofrecer contexto limpio o un relevo seleccionado. Comprobar que la revocación invalida las siguientes lecturas y descarta las copias temporales controladas por el adaptador. La revocación no retira texto ya entregado. Restaurar el perfil previo con la función desactivada.

## F3 · Continuidad antes de semántica

En el ensayo de ocho recuerdos se conservaron los ocho, pero la selección breve omitió una decisión de importancia máxima y una tarea prioritaria. Mostró una tarea cuyo texto decía «TERMINADA». [La selección actual](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/src/synapsys_memory/store.py#L686-L727) elige por fecha un resumen, dos tareas y dos decisiones. El [plugin](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/src/synapsys_memory/integrations/harness/index.mjs#L50-L87) orienta al modelo sin precargar datos.

| Paso | Cambio pequeño | Qué demostrar |
| --- | --- | --- |
| F3.1 | Añadir estados explícitos de tarea y vigencia de decisiones. Reservar la fijación al propietario. | Datos anteriores legibles con estado desconocido. Una palabra del cuerpo no decide el estado. Una revisión concurrente produce conflicto visible. |
| F3.2 | Ofrecer contexto ampliado por capacidad anunciada. Priorizar restricciones fijadas, último relevo, tareas abiertas y decisiones vigentes. Añadir procedencia, revisión y motivo de selección. | Repetir el ensayo con metadatos explícitos. Mantener la decisión crítica y la tarea abierta, excluir la cerrada de pendientes y respetar los límites. Si faltase espacio para elementos fijados, avisar. |
| F3.3 | Recuperar una vez al inicio o reanudación, desde el conector autorizado. Aplicar límite de bytes en el servicio y presupuesto de tokens en el cliente. | El primer turno dispone del contexto incluso con un modelo que no invoque herramientas. No repetirlo en cada turno ni suministrarlo como instrucciones de autoridad. |
| F3.4 | Guardar relevos por hito con permiso configurable. Incluir objetivo, avance comprobado, decisiones confirmadas, bloqueo y siguiente paso. | Un reintento conserva un solo hito. Planificación, solo lectura y chat temporal no escriben. No copiar conversaciones completas, secretos ni razonamientos internos. |
| F3.5 | Repetir el caso inicial entre Harness y otra aplicación real autorizada. | Cambiar de aplicación y de modelo. Verificar tanto los datos entregados antes de responder como la primera respuesta a «continúa». Reiniciar el servicio y repetir con nueva concesión. Probar también el proyecto B. |

Mantener la respuesta anterior para conectores existentes. Probar la migración y restauración en una copia antes de cambiar el esquema. Habilitar por perfil y permitir regresar a la consulta manual. Si una aplicación solo admite herramientas MCP, documentar que la recuperación depende del cliente.

## F4 · Compatibilidad e importación desde Engram

- **F4.1. Contrato.** Fijar una versión real de Engram y comparar entradas, salidas, identificadores, errores y permisos. Empezar por búsqueda, lectura, guardado, resumen de sesión y contexto. Mantener claves de tema estables por ámbito. Implementar el adaptador de forma independiente, sin copiar código ni conceder permisos adicionales. Declarar operaciones incompatibles.
- **F4.2. Importación de prueba.** Leer una exportación sintética. Mostrar proyectos de destino, duplicados, conflictos y elementos sin correspondencia. El propietario confirma el mapa. No asignar automáticamente lo desconocido al ámbito personal.
- **F4.3. Repetición y vuelta atrás.** Importar dos veces el mismo lote de prueba. Verificar recuentos, referencias, procedencia, aislamiento y ausencia de duplicados. Restaurar una copia y comprobarla. Una retirada selectiva no debe borrar correcciones posteriores. Conservar el origen intacto.

La comparación comercial queda pendiente de mediciones equivalentes. El [proyecto Engram](https://github.com/Gentleman-Programming/engram) sirve como referencia de interfaz y flujo de trabajo.

## F5 · Mejorar la búsqueda sin aumentar el núcleo

**F5.1.** Congelar los corpus existentes y ampliar el conjunto de reserva con consultas nuevas, preguntas largas, rutas, siglas, dos idiomas, correcciones, caducidad, casos sin respuesta y proyectos ajenos. Separar ejemplos de ajuste y evaluación antes de optimizar. En el [corpus de calidad](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/bench/corpus_calidad_busqueda.json) hubo 6/9 aciertos entre los tres primeros sin vocabulario y 9/9 con el de ejemplo. Solo cuatro consultas con respuesta eran de reserva. Ese conjunto ya saturado sirve para regresión.

**F5.2.** Probar selección de identificadores y términos relevantes antes de recortar una consulta larga. Reproducir el caso donde la palabra útil cae después de los doce primeros términos. Medir también las consultas frecuentes con 10.000 y 100.000 recuerdos y la espera entre varios clientes. No cambiar el motor sin medir dónde se consume el tiempo.

**F5.3.** Sugerir alias con estadísticas locales mínimas, solo si se habilitan las sugerencias. Evitar historiales crudos de búsquedas. El propietario confirma, revisa el alcance y puede deshacer. El vocabulario actual se carga por base. Evitar que términos privados de un proyecto se propaguen al resto. Usar el formato existente con separación por ámbito o admitir únicamente términos globales aprobados. Comprobar recarga y recuperación de la versión anterior.

## F6 · Decidir con datos si compensa la semántica local

**F6.1.** Antes del experimento, documentar cómo encaja con el [contrato actual sin IA](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/docs/ROADMAP_MEMORY_INTELLIGENCE.md). Probar un proceso auxiliar fuera del núcleo y de sus módulos, en laboratorio, sin acceso directo a SQLite ni datos reales. Cualquier cambio de contrato se documenta y se revisa antes de integrarlo.

**F6.2.** Medir tres variantes con los mismos datos, consultas y presupuesto. Comparar BM25, BM25 con vocabulario confirmado y la mejor base léxica más recuperación semántica local. Separar mediciones en frío y en caliente. Fijar versiones de modelo e índice, registrar coste de instalación, RAM, CPU, GPU si se usa, crecimiento en disco, tiempo de indexación y latencia p95. Verificar ausencia de llamadas externas durante el uso.

**F6.3.** Evaluar sobre una reserva nueva y congelada. Como umbral de trabajo propongo al menos 100 consultas con respuesta y una mejora neta de 5 puntos porcentuales en acierto entre los tres primeros frente a la mejor base léxica. Acordar antes el presupuesto de recursos de la máquina objetivo. Publicar también las pérdidas por categoría, falsos positivos en vacías y resultados por consulta. Si la mejora es incierta, ampliar la muestra. Estas cifras son una propuesta de evaluación, sin carácter de requisito previo de publicación.

**F6.4.** Si aporta valor, ofrecerlo como extra desactivado. El broker conserva la autorización del ámbito y revalida cada resultado antes de entregarlo. Probar caducidad, borrado, revisión, revocación, índice atrasado y desconexión del auxiliar. Ningún resultado prohibido puede llegar al cliente. Con el auxiliar ausente o desactivado, recuperar el comportamiento léxico y sus pruebas sin instalar modelos. Demostrar desactivación en una orden y retirada del índice derivado.

**F6.5.** Frosst y Auditor valoran por separado la activación predeterminada. Exigir ganancia clara, costes aceptables, funcionamiento local, aislamiento y reversión comprobados. Si se activa en algún perfil, identificar qué parte es determinista. Conservar el núcleo liviano y el funcionamiento sin modelos.

## F7 · Distribuir con evidencia

Probar instalación, diagnóstico, actualización, desinstalación y recuperación desde copia en un perfil limpio. Publicar una matriz por versión y cliente con tres columnas distintas para conexión, continuidad automática y aislamiento de archivos. Comparar con Engram a través del mismo transporte y operación. El [comparador actual](https://github.com/Frosst43/SynapSyS-MemorY/blob/cff92bac2458e79b46532c3eb51062fb5ab8cff9/bench/recuperacion.py) mide Memory en el almacén y Engram por MCP, por lo que las latencias brutas no son directamente comparables. Las pruebas de Engram omitidas quedan como «sin medir». Repetir las verificaciones de publicación aplicables a cada nueva entrega.

## F8 · Clientes externos sin comprometer el uso local

**F8.1.** Publicar una interfaz de cliente estable sobre el broker para aplicaciones sin MCP. Si una aplicación local utiliza un proveedor remoto, aplicar permisos de salida por proyecto y proveedor antes de enviarle texto. Un permiso de lectura local no implica permiso para enviar contenido a la nube.

**F8.2.** Solo si el servicio externo necesita consultar directamente, diseñar una pasarela separada y revocable con [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports), HTTPS y [autorización MCP](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization). Identificar usuario y aplicación, empezar en lectura y mantener SQLite y administración privados. Probar con dos marcadores sintéticos, uno exportable y otro solo local, en contexto, búsqueda y lectura por ID. Al apagar la pasarela, el servicio local debe seguir funcionando.

## Registro vivo

| Fecha de Madrid | Paso | Evidencia y decisión | Siguiente |
| --- | --- | --- | --- |
| 17/12/2026 | Auditoría inicial | 8,0/10 histórico. Dos UID pendiente en aquel informe. | Contraste con dos UID |
| 19/12/2026 | Dos UID | Ejecución con sudo archivada en la rama de evidencia. | Revisión independiente |
| 20/12/2026 | §4 | Reproducidos los controles técnicos. Reserva por clientes reales y aceptación de instalación. | F0.1 |
| 20/12/2026 | Plan | Prioridad local, núcleo independiente, compatibilidad e importación, semántica opcional medida. | **F0.1 · Auditor** |
| 20/12/2026 | F0.1 · Auditor | Re-verificación del expediente: 13 huellas de evidencia re-calculadas y coincidentes con Codex; veredicto BLOQUEADA. Matriz y registro en `$LAB/evidencia/F0-reverificacion-20261220/`. | F0.2 · Programador |
| 20/12/2026 | F0.2 · Programador | Instalación reproducible desde `cff92ba` (rueda + perfil aislado): validador 3/3 PASS (`COMPONENTS_PASS; STABLE_RELEASE_BLOCKED`), MCP desde paquete instalado PASS, resolución deriva en 5 transitivas + `setuptools` ausente (benigno), OSV efectivo 31/0. Evidencia en `$LAB/evidencia/F0.2-instalacion-reproducible-20261220/`. | **F0.3 · Programador y Auditor** |
| 20/12/2026 | F0.3 · Programador | Criterio 7 por cliente real: OpenCode (CLI v2.5.1) conexión MCP al broker + 11 herramientas ENUMERADAS sin modelo → CERRADO CON EVIDENCIA (`$LAB/evidencia/F0.3-criterio7-20261220/`). Aislamiento de archivos (con modelo) pendiente por decisión del propietario (OOM/segunda IA); Codex/OpenClaw aplazados (no instalados); DSH pendiente. | Retomar criterio 7 con modelo (autorización del propietario) |

Al terminar cada paso, actualizar la cabecera y añadir una entrada. Conservar las anteriores. Si el Auditor opera en lectura, entregar su entrada al responsable del registro. Los estados de trabajo son independientes del dictamen de publicación.

```text
Fecha y rol =
Paso y estado = PENDIENTE / EN CURSO / EN REVISION / HECHO / BLOQUEADO
SHA inicial y final, version instalada, perfil de prueba =
Objetivo y cambio realizado =
Pruebas, resultados esperados y observados, codigos y omisiones =
Evidencia, ruta y huella =
Reversion prevista y resultado de la comprobacion =
Auditor, alcance y reservas =
Decision del propietario, si corresponde =
Unico paso siguiente y responsable =
```
