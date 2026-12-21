# Desarrollo y validación de la candidata 1.0.0rc10

La candidata incluye el motor SQLite y la CLI para Linux y Windows. El broker, el panel y las integraciones con agentes se validan en Linux. Para trabajar desde el código fuente necesitas Python 3.11 o posterior con SQLite FTS5.

## Validar un cambio en Linux

Los comandos se ejecutan desde un clon, en la carpeta que contiene `pyproject.toml`. El extra `mcp` permite probar el adaptador stdio y el extra `panel` habilita las pruebas de la interfaz Qt. La prueba de aislamiento requiere Bubblewrap en `/usr/bin/bwrap` y un sistema que permita crear sus espacios de nombres.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[mcp,panel]'
.venv/bin/python scripts/validate_release.py
```

El [validador de la candidata](../scripts/validate_release.py) ejecuta la suite, la negociación MCP por stdio y la comunicación entre Bubblewrap y el broker. Usa datos temporales y escribe los registros y `summary.json` en la carpeta privada que indica al terminar. El resumen distingue los errores de ejecución y los componentes bloqueados por requisitos ausentes.

## Línea base de recuperación

`bench/recuperacion.py` mide con qué frecuencia la solución vigente aparece entre los tres primeros resultados de una consulta y cuánto cuesta encontrarla, sobre el corpus sintético versionado `bench/corpus_recuperacion.json` (datos inventados, claves lógicas estables y algunas consultas de reserva fuera del conjunto de ajuste). Cada ejecución abre bases temporales nuevas y separadas; no toca las bases del propietario.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python bench/recuperacion.py \
  --out resultado-recuperacion.json
```

El JSON incluye commit, versiones, corpus, consultas con claves esperadas y devueltas en orden, revisiones, violaciones de alcance, textos obsoletos, vacíos y latencias (mediana y p95 con su tamaño de muestra). Si hay un binario de Engram disponible (`--engram-bin RUTA` o `engram` en el PATH), se ejecuta también el comparador Engram 1.20.0 por MCP stdio con `ENGRAM_DATA_DIR` temporal y sincronización en la nube desactivada; cada consulta se mide en el modo `default` (todos los términos deben coincidir) y en `any` (equivalente al OR de `MemoryStore.recall`). Sin binario, la medida de Memory se entrega igualmente y el comparador queda señalado como no ejecutado. Las pruebas `tests/test_recuperacion_baseline.py` fijan esta línea como red de regresión.

La calidad de búsqueda (sección 8.2 del relevo) usa la misma herramienta con `bench/corpus_calidad_busqueda.json`: consultas literales, reformulaciones, siglas, pares español/inglés, vigencia y vacías, con recall por categoría. Un vocabulario determinista de sinónimos del propietario (`--sinonimos ARCHIVO`, por ejemplo `bench/sinonimos_demo.json`) amplía los términos de la consulta sin IA; las consultas de reserva verifican que la mejora generaliza fuera de los ejemplos de ajuste. `tests/test_store_synonyms.py` cubre la carga, la normalización, el rechazo de archivos inválidos y la expansión.

Para comprobar la transición de permisos de `/plan` con una instalación real de Harness, apunta `HARNESS_APP` al directorio que contiene sus paquetes y ejecuta la prueba con su versión de Node. Usa una sesión en memoria y el controlador de planificación de esa instalación. [Prueba del modo Plan](../tests/harness_native_plan.test.mjs)

```bash
HARNESS_APP="$RUTA_APP_HARNESS" "$HARNESS_NODE" --test tests/harness_native_plan.test.mjs
```

Para validar por separado el aislamiento entre dos usuarios Linux, hay una comprobación opcional que requiere un entorno de prueba preparado con privilegios para cambiar de UID y la utilidad `setpriv`. [Prueba con dos identidades del sistema](../scripts/verify_os_two_uids.py)

## Alcance en Windows

El flujo de integración continua cubre el motor, la CLI, la recuperación desde copias, las propiedades de los archivos auxiliares de SQLite y los permisos NTFS. Ejecuta las pruebas con Python 3.11 y 3.13 en una carpeta temporal con permisos privados heredables. [Flujo de Windows](../.github/workflows/windows-store.yml) · [Pruebas de portabilidad](../tests/test_store_portability.py)

## Aceptación pendiente de la versión estable

El propietario debe aprobar los proyectos que utilizará a diario. En cada sesión aprobada, comprueba los montajes, las carpetas excluidas, los permisos de archivos y la conexión de OpenCode. Si el despliegue asigna cuentas del sistema distintas al broker y al cliente, revisa qué datos y credenciales puede abrir cada cuenta.

La integración de Hermes dispone de pruebas específicas para las sesiones, los permisos y las consultas entre proyectos. [Validar la integración de Hermes](HERMES_PROJECT_CHATS.md#alcance-y-verificación)

[Volver al índice de documentación](README.md) · [Descargar e instalar](../README.md)

## Construir el instalador gráfico

Desde un sistema con `dpkg-deb`, construye primero la rueda de Python y pasa su ruta al empaquetador.
El resultado es un `.deb` que instala el código, el panel y sus recursos. Las dependencias
de Python y Qt se resuelven desde los repositorios de la distribución.

```bash
.venv/bin/python -m pip wheel --no-deps --wheel-dir dist .
python3 scripts/build_deb.py dist/synapsys_memory-1.0.0rc10-py3-none-any.whl
```
