# SynapSyS-MemorY · Respaldo de F0.3

21 de diciembre de 2026 · **En revisión. Publicación estable bloqueada.**

Esta rama conserva el [candidato rc8](https://github.com/Frosst43/SynapSyS-MemorY/commit/cff92bac2458e79b46532c3eb51062fb5ab8cff9) y las dos hojas de ruta de [ec80d56](https://github.com/Frosst43/SynapSyS-MemorY/commit/ec80d56e6241dc65eee2261c265d707401a91126). Todo el material añadido está en `laboratorio/f03/`. Los seis parches se conservan como archivos de texto, sin aplicar. El prototipo queda fuera del paquete instalable. La etiqueta histórica rc8 apunta a otra revisión.

Para recuperar el trabajo, extraer esta rama en una carpeta nueva. Desde su raíz, comprobar el inventario de adiciones con `sha256sum --check laboratorio/f03/SHA256SUMS`. El árbol Git de la revisión candidata es `93295ac686d40c067d1b70175083d9e1567830e4`. Los registros, bases, credenciales, imágenes, perfiles personales, controladores de ensayo y automatismos de aprobación permanecen fuera del respaldo público.

## Qué depende del modelo

El almacén SQLite con FTS5 y BM25, el broker y la interfaz MCP pueden trabajar sin modelo. Cada cliente autorizado debe saber consultar la memoria o delegar esa tarea en un adaptador de confianza. Cambiar de modelo no concede permisos. Un cliente sin integración no recupera recuerdos por sí mismo.

| Componente | Alcance comprobado | Límite |
| --- | --- | --- |
| [Almacén](../../src/synapsys_memory/store.py) y [MCP](../../src/synapsys_memory/mcp_server.py) | Persistencia entre actores, separación de proyectos y concesiones por operación con datos ficticios. | MCP es opcional. Importar el paquete en un entorno mínimo puede requerir una carpeta personal hasta revisar el parche adjunto. |
| [Puente](../../src/synapsys_memory/runtime_bridge.py) y [OpenCode](../../src/synapsys_memory/opencode_runtime.py) | El [controlador](../../src/synapsys_memory/controller_cli.py) admite modelo y puerto locales. El puerto interno del recinto es 11434. Dos puertos externos distintos funcionaron con respuestas simuladas. | Solo se autoriza el modelo seleccionado por sesión y el protocolo local de texto `/v1/chat/completions`. Se rechazan rutas ajenas. El perfil gestionado de OpenCode presupone herramientas. |
| [Hermes](../../src/synapsys_memory/hermes_chat.py) | El supervisor recibe modelo, puerto y longitud de contexto. Se comprobaron configuraciones de 4096, 32768 y 131072, sin llenar las ventanas. | El adaptador de pasarela está ligado a una revisión de Hermes. Sus mensajes de error mencionan Strata incluso si el servidor compatible es otro. |
| [Harness](../../src/synapsys_memory/integrations/harness/index.mjs) | La vinculación depende de la sesión y del cliente. El laboratorio usó RX55 de 416K × 2 como perfil de ensayo. | El prototipo requiere interfaces específicas de Harness, una disposición concreta de Python en el recinto y bibliotecas de Linux x86-64 para los comandos. |

El antiguo lanzador privado del laboratorio seleccionaba otro modelo y podía solicitar su arranque. Queda fuera del producto y de este respaldo. Al evaluar portabilidad hay que distinguir la configuración de ese lanzador de la del motor. No se debe iniciar un modelo, cambiar un perfil ni abrir una vía de red alternativa por fallo del proveedor.

## Dos proyectos en Harness

Se conservan los [controles de sesión y consentimiento](perfil/compartir.py), el [complemento de herramientas](perfil/compartir.mjs), los actuadores para [notas](perfil/alta.py), [archivos](perfil/archivo.py) y [comandos](perfil/comando.py), los diálogos de [notas](interfaz/nota.py) y [acciones](interfaz/propietario.py), junto con pruebas y auxiliares. Son componentes de laboratorio. No se incluye un lanzador diario. Los actuadores solo se usan desde el controlador de confianza después de verificar y consumir la aprobación. Nunca se deben exponer directamente al modelo.

- Con las carpetas compartidas, el panel de terminal permitió las dos escrituras cruzadas intentadas. La protección de Memory por sí sola no cubre esa vía.
- En la prueba restringida se retiraron las carpetas del entorno compartido y se deshabilitó la terminal general. Una instancia de Harness Web mantuvo dos chats con proyectos ficticios. Se comprobaron dos consultas cruzadas autorizadas de un uso, tres cancelaciones y tres aprobaciones puntuales. Los seis clics fueron automáticos mediante QTest. El comando aprobado fue un recuento de líneas sobre una copia de lectura. Ningún permiso se reutilizó.
- Se comprobaron 13 respuestas esperadas con inferencias en serie, revocación y reapertura de ambos chats tras reiniciar Harness y su pasarela. El broker siguió funcionando. Las consultas fueron dirigidas. La reanudación automática con «continúa» se evalúa en F3.

## Correcciones en revisión

| Archivo | Alcance |
| --- | --- |
| [home-diferido.patch](parches/home-diferido.patch) | Resuelve la ruta personal al necesitar la base predeterminada. Incluye regresiones para ruta explícita, variable de entorno, ausencia de HOME y ruta habitual. |
| [01-panel-recarga.patch](parches/01-panel-recarga.patch) y [02-panel-denegaciones.patch](parches/02-panel-denegaciones.patch) | Doble recarga y vista de denegaciones. Se comprobó su aplicación conjunta en ese orden sobre una copia. |
| [hermes-catalogo.patch](parches/hermes-catalogo.patch) | Distingue la consulta repetida por el buscador de una herramienta efectivamente anunciada durante la prueba. |
| [hermes-raiz-ro.patch](parches/hermes-raiz-ro.patch) | Protege la raíz temporal del recinto y prueba las zonas escribibles previstas. |
| [serie.patch](parches/serie.patch) y [prueba asociada](parches/test_runtime_serial.py) | Propuesta de serialización por puente. No coordina varios clientes ni todos los procesos del equipo. |

## Reproducción sin IA

Usar una copia desechable y privada en Linux. El ensayo del puente crea dos servidores simulados en puertos efímeros de bucle local. Conviene ejecutarlo en un espacio de red aislado. No consulta un proveedor real. Con Python 3.14 se utilizaron estos comandos desde la raíz de la copia.

```bash
umask 077
python3 -IBS laboratorio/f03/test_portabilidad.py
git apply --check laboratorio/f03/parches/home-diferido.patch
git apply laboratorio/f03/parches/home-diferido.patch
python3 -IBS laboratorio/f03/test_portabilidad.py
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_store*.py'
# Solo si el extra MCP ya está disponible
PYTHONPATH=src python3 -B scripts/verify_mcp_stdio.py
git apply -R laboratorio/f03/parches/home-diferido.patch
```

Para reproducir el fallo original hay que retirar del recinto la entrada de usuario en passwd. El subproceso del puente ya limpia HOME. Con identidad disponible pasaron los cuatro casos en la versión original. Sin ella falló el arranque en dos casos. Tras aplicar el parche pasaron los cuatro en ambos entornos y MCP funcionó con el broker. Se superaron 46 pruebas de almacenamiento y se omitieron dos específicas de Windows. Se cotejaron los 146 archivos tras revertir el parche.

Las pruebas de los controles requieren una copia privada escribible, Bubblewrap y las dependencias del perfil de laboratorio. Ejecutarlas en serie, sin privilegios. La prueba gráfica usa PyQt6 fuera de pantalla. Se adaptaron dos pruebas para importar el código del árbol recuperado.

```bash
set -e
umask 077
for prueba in laboratorio/f03/perfil/test_*.py
do
    python3 -IB "$prueba"
done
QT_QPA_PLATFORM=offscreen python3 -IB laboratorio/f03/interfaz/test_cancelacion.py
```

En la copia de respaldo pasaron 59 pruebas de controles y 12 de diálogo. Se comprobó la sintaxis del complemento con Node. Estas comprobaciones no incluyen una nueva inferencia.

## Decisión pendiente

OpenCode 2.5.1, Harness y el supervisor por proyecto de Hermes completaron recorridos A → B → A en el laboratorio. Queda revisar las decisiones delegadas y la retirada del acceso anterior en OpenCode, la configuración de destino en Harness y el mapeo de identidades de la pasarela de Hermes. En Codex hubo comprobaciones separadas. OpenClaw sigue sin recorrido acreditado. El aplazamiento de estos dos clientes no elimina el [criterio de aislamiento](../../docs/PROJECT_ISOLATION_SECURITY_GATE.md).

El Auditor independiente debe contrastar el expediente privado y el alcance por cliente antes de F0.4. El propietario conserva la decisión sobre uso diario y publicación. Cualquier integración de parches requiere identificar el nuevo candidato y repetir las validaciones afectadas. Véanse la [hoja operativa](../../docs/ROADMAP_OPERATIVO_F0_F8.md) y el [objetivo de memoria por defecto](../../docs/ROADMAP_MEMORIA_POR_DEFECTO.md).
