# SynapSyS-MemorY 1.0.0rc9

Versión preliminar para evaluar con datos ficticios. El motor local de memoria funciona sin IA. La recuperación al escribir «continúa» requiere un cliente conectado, un proyecto autorizado y un proveedor local de chat compatible. Elige un servicio de confianza porque verá el contenido recuperado.

[Descargas](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc9) · [Instalación](../README.md) · [Seguridad](../SECURITY.md)

## Prueba de cinco minutos en Linux

Descarga la rueda y `SHA256SUMS` en una carpeta nueva. Abre una terminal nueva en esa carpeta para verificar la rueda y crear el entorno de prueba. Python 3.11 o posterior con SQLite FTS5 y el módulo venv son suficientes para el motor.

```bash
set -eu
grep '  synapsys_memory-1.0.0rc9-py3-none-any.whl
python3 -m venv "$demo/venv"
"$demo/venv/bin/python" -m pip install --no-deps --no-index ./synapsys_memory-1.0.0rc9-py3-none-any.whl
mem="$demo/venv/bin/synapsys-memory"
"$mem" --db "$demo/prueba.db" --space demo --project huerto remember "La parcela se llama Alondra."
"$mem" --db "$demo/prueba.db" --space demo --project taller recall Alondra
"$mem" --db "$demo/prueba.db" --space demo --project huerto recall Alondra
```

Antes de instalar, comprueba que la rueda aparezca como correcta. Detente si falla la comprobación o la creación de la carpeta. La primera búsqueda debe devolver una lista vacía. La segunda debe recuperar el texto sobre Alondra. La carpeta indicada por `echo "$demo"` contiene los datos de esta prueba y el entorno de Python. Puedes borrarla al terminar. La CLI permite elegir el proyecto directamente. La separación de permisos para los agentes requiere el broker.

Para Windows, sigue la [prueba de la CLI en PowerShell](../README.md#windows) en un perfil de prueba con permisos NTFS privados. El paquete Debian instala el panel y los comandos del sistema. Para probarlo sin cambiar otra instalación, usa una máquina virtual o un equipo de pruebas.

## Cambios desde RC8

- Un primer mensaje breve como «continúa», «retoma» o «¿por dónde lo dejamos?» puede recuperar hasta cinco extractos del proyecto. El conector comprueba el permiso de lectura y pide al proveedor que conserve el texto. Si altera la respuesta o intenta llamar a herramientas, el conector presenta los extractos directamente. Se normalizan los espacios y ciertos caracteres de control y marcado. La operación recupera contexto y no ejecuta tareas pendientes.
- El propietario puede configurar sinónimos de búsqueda. Las consultas puntuales a varios proyectos mantienen la aprobación del propietario y el registro de denegaciones. Consulta la [guía de consultas autorizadas](CROSS_PROJECT_ONE_SHOT_QUERY.md).
- Las pruebas de instalación incluyen una rueda Python y un paquete Debian. Ningún conector se activa por instalar la rueda.

## Pruebas opcionales con IA en Linux

Crea dos proyectos ficticios en un broker de prueba, con notas de resumen diferentes y permisos de lectura para el cliente. Abre una sesión gestionada nueva por proyecto y escribe «continúa» en A, B y otra vez A. Comprueba que cada respuesta contiene solo las referencias del proyecto correspondiente. Una sesión con historial o una primera petición ordinaria sigue su flujo habitual. El componente de reanudación no configura el resto del trabajo del agente.

| Cliente | Cómo probarlo | Alcance comprobado |
| --- | --- | --- |
| [Harness](HARNESS.md) | Usa el registro del propietario y el lanzador de abajo. | 0.2.2-rc.5, modo headless y una petición aislada de solo lectura. El plugin general tiene su propia configuración. |
| [OpenCode](PERSISTENCE_PILOT.md) | Usa el controlador desde el código de la etiqueta, con la política de proyectos y los parámetros `--runtime-model` y `--runtime-port`. | 2.5.1, proveedor local y ejecución autónoma. La interfaz interactiva completa sigue pendiente de validación. |
| [Hermes](HERMES_PROJECT_CHATS.md) | Usa un chat de proyecto nuevo con el adaptador y un proveedor local. | Se ensayó la ruta de CLI en laboratorio. La pasarela de mensajería queda fuera de esta prueba. |

Para Harness, prepara el [registro de una carpeta de prueba](HARNESS.md) con derechos `read` y un resumen ya guardado en el broker. Define las rutas absolutas de la instalación de confianza, el identificador real del modelo y el puerto local. Elige un identificador nuevo por conversación. El lanzador devuelve los eventos JSON de un turno.

```bash
printf '%s\n' 'continúa' | "$VENV/bin/synapsys-memory-harness" local-chat \
  --registry "$REGISTRY" --workspace "$WORKSPACE" --session prueba-rc9-a \
  --node "$HARNESS_NODE" --app "$HARNESS_APP" --port "$PUERTO" --model "$MODELO"
```

Los ensayos con Swift RX55 y Muse Glimmer usaron datos desechables y un único modelo activo. Las pruebas cubrieron la recuperación del primer turno con clientes gestionados. Otras combinaciones de versiones, servidores y permisos pueden comportarse de forma distinta. Quedan pendientes la revisión externa y la aceptación en los entornos de uso diario.

## Cómo informar de un problema

Para fallos funcionales, [abre una incidencia](https://github.com/Frosst43/SynapSyS-MemorY/issues/new) indicando RC9, sistema, cliente y versión, modelo si procede, pasos con datos ficticios, resultado observado y esperado. Para posibles problemas de seguridad, [envía un informe privado](https://github.com/Frosst43/SynapSyS-MemorY/security/advisories/new). Evita adjuntar bases, tokens, conversaciones, registros completos o rutas personales.
 SHA256SUMS | sha256sum --check -
demo=$(mktemp -d)
python3 -m venv "$demo/venv"
"$demo/venv/bin/python" -m pip install --no-deps --no-index ./synapsys_memory-1.0.0rc9-py3-none-any.whl
mem="$demo/venv/bin/synapsys-memory"
"$mem" --db "$demo/prueba.db" --space demo --project huerto remember "La parcela se llama Alondra."
"$mem" --db "$demo/prueba.db" --space demo --project taller recall Alondra
"$mem" --db "$demo/prueba.db" --space demo --project huerto recall Alondra
```

Antes de instalar, comprueba que la rueda aparezca como correcta. Detente si falla la comprobación o la creación de la carpeta. La primera búsqueda debe devolver una lista vacía. La segunda debe recuperar el texto sobre Alondra. La carpeta indicada por `echo "$demo"` contiene los datos de esta prueba y el entorno de Python. Puedes borrarla al terminar. La CLI permite elegir el proyecto directamente. La separación de permisos para los agentes requiere el broker.

Para Windows, sigue la [prueba de la CLI en PowerShell](../README.md#windows) en un perfil de prueba con permisos NTFS privados. El paquete Debian instala el panel y los comandos del sistema. Para probarlo sin cambiar otra instalación, usa una máquina virtual o un equipo de pruebas.

## Cambios desde RC8

- Un primer mensaje breve como «continúa», «retoma» o «¿por dónde lo dejamos?» puede recuperar hasta cinco extractos del proyecto. El conector comprueba el permiso de lectura y pide al proveedor que conserve el texto. Si altera la respuesta o intenta llamar a herramientas, el conector presenta los extractos directamente. Se normalizan los espacios y ciertos caracteres de control y marcado. La operación recupera contexto y no ejecuta tareas pendientes.
- El propietario puede configurar sinónimos de búsqueda. Las consultas puntuales a varios proyectos mantienen la aprobación del propietario y el registro de denegaciones. Consulta la [guía de consultas autorizadas](CROSS_PROJECT_ONE_SHOT_QUERY.md).
- Las pruebas de instalación incluyen una rueda Python y un paquete Debian. Ningún conector se activa por instalar la rueda.

## Pruebas opcionales con IA en Linux

Crea dos proyectos ficticios en un broker de prueba, con notas de resumen diferentes y permisos de lectura para el cliente. Abre una sesión gestionada nueva por proyecto y escribe «continúa» en A, B y otra vez A. Comprueba que cada respuesta contiene solo las referencias del proyecto correspondiente. Una sesión con historial o una primera petición ordinaria sigue su flujo habitual. El componente de reanudación no configura el resto del trabajo del agente.

| Cliente | Cómo probarlo | Alcance comprobado |
| --- | --- | --- |
| [Harness](HARNESS.md) | Usa el registro del propietario y el lanzador de abajo. | 0.2.2-rc.5, modo headless y una petición aislada de solo lectura. El plugin general tiene su propia configuración. |
| [OpenCode](PERSISTENCE_PILOT.md) | Usa el controlador desde el código de la etiqueta, con la política de proyectos y los parámetros `--runtime-model` y `--runtime-port`. | 2.5.1, proveedor local y ejecución autónoma. La interfaz interactiva completa sigue pendiente de validación. |
| [Hermes](HERMES_PROJECT_CHATS.md) | Usa un chat de proyecto nuevo con el adaptador y un proveedor local. | Se ensayó la ruta de CLI en laboratorio. La pasarela de mensajería queda fuera de esta prueba. |

Para Harness, prepara el [registro de una carpeta de prueba](HARNESS.md) con derechos `read` y un resumen ya guardado en el broker. Define las rutas absolutas de la instalación de confianza, el identificador real del modelo y el puerto local. Elige un identificador nuevo por conversación. El lanzador devuelve los eventos JSON de un turno.

```bash
printf '%s\n' 'continúa' | "$VENV/bin/synapsys-memory-harness" local-chat \
  --registry "$REGISTRY" --workspace "$WORKSPACE" --session prueba-rc9-a \
  --node "$HARNESS_NODE" --app "$HARNESS_APP" --port "$PUERTO" --model "$MODELO"
```

Los ensayos con Swift RX55 y Muse Glimmer usaron datos desechables y un único modelo activo. Las pruebas cubrieron la recuperación del primer turno con clientes gestionados. Otras combinaciones de versiones, servidores y permisos pueden comportarse de forma distinta. Quedan pendientes la revisión externa y la aceptación en los entornos de uso diario.

## Cómo informar de un problema

Para fallos funcionales, [abre una incidencia](https://github.com/Frosst43/SynapSyS-MemorY/issues/new) indicando RC9, sistema, cliente y versión, modelo si procede, pasos con datos ficticios, resultado observado y esperado. Para posibles problemas de seguridad, [envía un informe privado](https://github.com/Frosst43/SynapSyS-MemorY/security/advisories/new). Evita adjuntar bases, tokens, conversaciones, registros completos o rutas personales.
