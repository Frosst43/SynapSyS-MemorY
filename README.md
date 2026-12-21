# SynapSyS-MemorY

SynapSyS-MemorY guarda recuerdos en una base SQLite de tu ordenador. Puedes recuperarlos por ID o buscar palabras en el título, el texto y las etiquetas. Cada recuerdo pertenece a un espacio y un proyecto. El motor funciona sin modelos de IA, servicios externos ni GPU.

**1.0.0rc15-7 · Candidata local para pruebas.** [Conectar Harness, Hermes u OpenCode](docs/NOTAS_RC15.md) · [English quick start](docs/NOTAS_RC15.md#english-quick-start) · [Seguridad](SECURITY.md)

**Activa Memory en la pestaña Conexiones.** Cada interruptor permite consultar y añadir recuerdos en la memoria general compartida. Desactivarlo revoca el acceso sin borrar los recuerdos. No hace falta elegir proyecto.

**Harness web en Linux.** Las conexiones nuevas de la revisión 7 guardan un relevo por carpeta. Abre cada proyecto en su propia carpeta y escribe «continúa» en un chat nuevo de esa carpeta. Las notas generales siguen compartidas. [Cómo actualizar una conexión anterior](docs/NOTAS_RC15.md#relevos-por-carpeta-en-harness-web).

**Continuidad en los perfiles con relevo general.** Puedes activar el autoguardado por perfil y cerrar la ventana con el servicio en marcha. En modo manual pide guardar un relevo compartido con la decisión, el trabajo realizado y el siguiente paso. Abre un chat nuevo en otro asistente conectado y escribe «continúa». La recuperación depende del cliente y del modelo. El relevo general queda visible para todos los perfiles activados. [Límites y prueba](docs/NOTAS_RC15.md).

**[Vigencia](docs/NOTAS_RC15.md#vigencia-de-los-recuerdos).** Cuando hay dos decisiones distintas con el mismo título en un proyecto, puedes compararlas y elegir cuál seguir. Hasta entonces, ambas quedan fuera de las consultas.

**[Diagnóstico](docs/NOTAS_RC15.md#diagnóstico-automático).** Comprueba si Memory detectó el perfil, si la sesión sigue siendo válida y qué herramienta utilizó el cliente por última vez.

**[Idioma y accesibilidad · Language and accessibility](docs/NOTAS_RC15.md#idiomas-y-accesibilidad).** Pulsa **Ctrl+L** para elegir español o inglés. [English keyboard guide](docs/NOTAS_RC15.md#language-and-accessibility).

**Copias locales.** En el panel puedes activar una copia diaria, crear otra manual y restaurar todos los proyectos con confirmación y copia previa. [Privacidad, límites y restauración](docs/NOTAS_RC15.md#copias-y-restauración).

**Opciones avanzadas.** Abre **Por proyecto** en el panel para vincular uno o dos perfiles sin usar la terminal. Dos perfiles enlazados pueden solicitar acciones con autorización individual. Pueden proponer notas, correcciones, ediciones de texto y recuentos de líneas en el otro proyecto. [Proyecto de cada conversación y elección del destino](docs/NOTAS_RC15.md#el-proyecto-de-cada-conversación).

La conexión portátil de Linux funciona con interfaces MCP por stdio. Elige el formato del cliente o aporta un ejemplo de su estructura. Memory conserva tu modelo y tu configuración. Si el cliente carece de herramientas, puedes revisar el contexto a mano con `synapsys-memory-connect context`. La recuperación automática al iniciar una conversación depende del cliente.

**Usa un perfil de prueba por proyecto.** Una entrada MCP estática ofrece el mismo proyecto a todos los chats del perfil. Para trabajar con varios proyectos en una instancia, conserva la integración gestionada por conversación cuando esté disponible. La instalación no activa conectores ni sustituye tu memoria habitual. Prueba primero con datos ficticios. El panel de Linux mantiene el tema oscuro por defecto.

**English** · Connect a trusted Linux client over MCP stdio without selecting a model or provider. Use one profile per project. Manual context export works without MCP. Automatic recall depends on the client and its settings.

| Quiero… | Plataforma | Por dónde empezar |
| --- | --- | --- |
| Probar el panel portátil y sus conexiones MCP | Linux · Windows y macOS pendientes de validación nativa | [Instalación y límites](docs/NOTAS_RC15.md#panel-portátil-de-evaluación) |
| Guardar y buscar recuerdos desde la terminal | Linux o Windows | [Instalar en Linux](#linux) · [Instalar en Windows](#windows) |
| Instalar Memory desde el escritorio | Ubuntu/Kubuntu 26.04 o Debian 13 | [Instalador gráfico](#instalador-gráfico) |
| Usar recuerdos de proyecto desde DeepSeek Harness | Linux | [Conectar Harness](docs/HARNESS.md#instalar-la-versión-para-harness) |
| Dar a un asistente acceso a un proyecto | Linux | [Servicio local y conexiones de agentes](#servicio-local-y-conexiones-de-agentes) |

La integración gestionada de **DeepSeek Harness** está disponible para Linux. Puedes abrir un chat general, vincularlo más tarde o retomar un proyecto en otra conversación con «¿por dónde lo dejamos?». El conector distribuye sus instrucciones y respeta los permisos del proyecto y del modo elegido. [Instalar y usar Memory con Harness](docs/HARNESS.md#instalar-la-versión-para-harness)

## Instalador gráfico

En Ubuntu/Kubuntu 26.04 y Debian 13, localiza el instalador en la carpeta de distribución y ábrelo con doble clic.
El gestor de aplicaciones del sistema instalará Memory y las bibliotecas de su panel.
Necesitas conexión a Internet para descargar las dependencias que falten.

Archivo local del panel · `synapsys-memory_1.0.0rc15_all.deb`. El asistente de Conexiones incluye su propio conector MCP.

1. Pulsa **Instalar** en Discover o en el gestor de aplicaciones y confirma la contraseña que pida el sistema.
2. Busca **SynapSyS-MemorY — Administración** en el menú de aplicaciones y ábrelo.
3. En el asistente, elige el arranque automático y las consultas con aprobación, y pulsa **Activar Memory**.

La primera instalación crea una base privada. Al reinstalar se conservan los recuerdos.
En **Instalación** puedes elegir un paquete posterior, reiniciar el servicio y desinstalar el programa
con una copia de protección. El sistema pide autorización para retirar el programa del equipo.
[Actualizar, desinstalar y reactivar](docs/NOTAS_RC15.md#instalar-actualizar-y-desinstalar-en-linux).

El instalador usa las bibliotecas de Python y Qt de la distribución. Para otras distribuciones
Linux o para usar la CLI en Windows, puedes instalar el paquete de Python que aparece a continuación.

## Paquete de Python

Archivo local de Python · `synapsys_memory-1.0.0rc15-py3-none-any.whl`.

Ejecuta los ejemplos desde la carpeta que contiene la rueda. Verifica antes los paquetes con `sha256sum -c SHA256SUMS` en Linux.

## Linux

Necesitas Python 3.11 o posterior con el módulo `venv` y una compilación de SQLite con FTS5, que Python usa para las búsquedas. En Debian o Ubuntu, el paquete `python3-venv` proporciona el entorno virtual del Python de la distribución. El motor y la CLI usan la biblioteca estándar.

```bash
rueda="$PWD/synapsys_memory-1.0.0rc15-py3-none-any.whl"
(umask 077 && mkdir -p "$HOME/.local/opt/synapsys-memory")
cd "$HOME/.local/opt/synapsys-memory"
python3 -m venv .venv
.venv/bin/python -m pip install "$rueda"
```

Para guardar un recuerdo de ejemplo y recuperarlo en una segunda ejecución, usa el mismo espacio y proyecto en ambos comandos.

```bash
.venv/bin/synapsys-memory --space demo --project jardin remember "La parcela de prueba se llama Alondra." --title "Nombre de la parcela"
.venv/bin/synapsys-memory --space demo --project jardin recall Alondra
```

El primer comando devuelve el `id` del recuerdo. El segundo devuelve una lista JSON que incluye el mismo `id` y el texto en `body`. La CLI guarda estos datos en `~/.local/share/synapsys-memory/memory.sqlite3`.

Si tu distribución tiene una carpeta compartida por el grupo en esa ruta y la CLI rechaza sus permisos, puedes elegir una base privada en tu carpeta personal. Por ejemplo, crea `mkdir -m 700 "$HOME/mis-recuerdos"` y añade `--db "$HOME/mis-recuerdos/memory.sqlite3"` antes de `--space` en ambos comandos.

## Windows

En Windows puedes usar el motor SQLite, la CLI y sus copias de seguridad. El [panel portátil experimental](docs/NOTAS_RC15.md#panel-portátil-de-evaluación) tiene un cuaderno independiente y conectores MCP. El panel avanzado y sus servicios siguen disponibles en Linux.

Instala Python 3.11 o posterior con SQLite FTS5 y el lanzador `py`. Abre PowerShell y ejecuta estos comandos.

```powershell
$rueda = (Resolve-Path './synapsys_memory-1.0.0rc15-py3-none-any.whl').Path
$programa = Join-Path $env:LOCALAPPDATA 'Programs\SynapSyS-MemorY'
$null = New-Item -ItemType Directory -Force -Path $programa
Set-Location -LiteralPath $programa
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "$rueda"
```

Guarda la base de ejemplo en el perfil local, en una unidad NTFS con permisos privados heredables. Los comandos siguientes preparan la carpeta en el primer uso y dejan intactos los permisos de cualquier carpeta existente.

```powershell
$datos = Join-Path $env:LOCALAPPDATA 'SynapSyS-MemorY'
if (-not (Test-Path -LiteralPath $datos)) {
    $null = New-Item -ItemType Directory -Path $datos
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls.exe $datos /inheritance:r /grant:r "*${sid}:(OI)(CI)F"
}
$db = Join-Path $datos 'memory.sqlite3'
.\.venv\Scripts\synapsys-memory.exe --db $db --space demo --project jardin remember "La parcela de prueba se llama Alondra." --title "Nombre de la parcela"
.\.venv\Scripts\synapsys-memory.exe --db $db --space demo --project jardin recall Alondra
```

El resultado incluye el texto de la parcela y su identificador. En sesiones posteriores, vuelve a indicar la misma ruta con `--db`. El motor comprueba que la carpeta, la base y sus archivos auxiliares tengan permisos privados.

## Panel de administración local

El panel de Linux muestra los recuerdos administrados por el broker. Si acabas de probar la CLI, sus recuerdos de ejemplo están en una base independiente. Para empezar con una instalación nueva, configura primero el servicio de tu cuenta. [Configurar el broker para el panel](docs/INSTALAR_BROKER.md)

En la misma terminal del apartado Linux, instala el extra `panel` y abre la ventana. El extra incluye las bibliotecas Qt de PySide6.

```bash
.venv/bin/python -m pip install "${rueda}[panel]"
.venv/bin/synapsys-memory-panel
```

Para añadir **SynapSyS-MemorY — Administración** al menú de KDE o GNOME con el dragón rojo, cierra la ventana y ejecuta estos comandos desde la carpeta de instalación. Necesitas `desktop-file-install`, del paquete `desktop-file-utils`, para registrar el lanzador.

```bash
datos="${XDG_DATA_HOME:-$HOME/.local/share}"
icono="icons/hicolor/512x512/apps/org.synapsys.MemoryPanel.png"
install -Dm644 ".venv/share/$icono" "$datos/$icono"
install -d "$datos/applications"
desktop-file-install --dir="$datos/applications" \
  --set-key=Exec --set-value="\"$PWD/.venv/bin/synapsys-memory-panel\"" \
  .venv/share/applications/org.synapsys.MemoryPanel.desktop
```

Abre el panel desde el menú y selecciona un espacio y un proyecto. Con el broker encendido, puedes buscar recuerdos, borrar uno tras confirmar su revisión y aprobar o denegar solicitudes de consulta entre proyectos. Con el broker apagado y una base existente, el panel permite consultar una copia temporal que incluye las escrituras confirmadas en el WAL de SQLite. Puedes cerrar el panel o Hermes mientras el broker sigue funcionando.

## Servicio local y conexiones de agentes

El broker es el servicio Linux que conserva los recuerdos administrados en `~/.local/state/synapsys-memory/memory.sqlite3`. Autoriza a cada sesión a trabajar en un espacio y un proyecto. El panel usa la base, la clave administrativa y el socket de este servicio.

- **Arrancar el broker.** Crea la clave privada del servicio y configura la unidad de systemd del usuario con el ejecutable de tu `.venv`. [Configurar el servicio de usuario](docs/INSTALAR_BROKER.md)
- **Conectar un cliente MCP.** Instala el extra `mcp` con el comando de abajo. Entrega al cliente el socket de datos y su concesión de proyecto. Conserva la base, la política, la clave y el socket administrativo en la cuenta que gestiona el servicio. [Ejemplos de configuración de clientes](examples/README.md)
- **Conversar con Hermes.** Una vez conectado el gateway, abre **Guía de Hermes…** en el panel de Memory para activar las instrucciones de gestión de proyectos en el perfil que elijas. En un chat general, el agente local utiliza las herramientas habilitadas en Hermes y respeta sus permisos y aprobaciones. Puedes retomar conversaciones anteriores desde Desktop o móvil. Al elegir un proyecto, su terminal, sus herramientas de archivos y su conexión con Memory se ejecutan dentro del sandbox de ese proyecto en Linux. [Configurar o actualizar la integración de Hermes](docs/HERMES_PROJECT_CHATS.md)

Para instalar el adaptador MCP en la misma terminal del apartado Linux, ejecuta el siguiente comando.

```bash
.venv/bin/python -m pip install "${rueda}[mcp]"
```

Las bases, los tokens y las copias de seguridad se guardan fuera del repositorio. La operación administrativa `backup` copia la base completa. Si conectas un asistente que usa un proveedor externo, ese asistente puede enviarle el contenido recuperado.

## Instalar desde el código

Descomprime `SynapSyS-MemorY-1.0.0rc15-source.zip`.

Desde la carpeta que contiene `pyproject.toml`, instala el código local en un entorno virtual.

| Plataforma | Crear el entorno | Instalar |
| --- | --- | --- |
| Linux | `python3 -m venv .venv` | `.venv/bin/python -m pip install .` |
| Windows (PowerShell) | `py -3 -m venv .venv` | `.\.venv\Scripts\python.exe -m pip install .` |

Para incluir el panel desde el código en Linux, usa `.venv/bin/python -m pip install '.[panel]'`. Para el adaptador MCP, usa `'.[mcp]'`. Los comandos del menú de escritorio funcionan desde la carpeta donde creaste `.venv`.

[Índice de documentación](docs/README.md) · [Arquitectura y contratos](docs/ARCHITECTURE.md) · [Desarrollo y validación](docs/DEVELOPMENT.md) · [Licencia propietaria declarada en el paquete](pyproject.toml)
