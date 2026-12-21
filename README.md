# SynapSyS-MemorY

SynapSyS-MemorY guarda recuerdos en una base SQLite de tu ordenador. Puedes recuperarlos por ID o buscar palabras en el título, el texto y las etiquetas. Cada recuerdo pertenece a un espacio y un proyecto. El motor funciona sin modelos de IA, servicios externos ni GPU.

[English quickstart](https://frosst43.github.io/SynapSyS-MemorY/#start) · [Demo en español](https://frosst43.github.io/SynapSyS-MemorY/es/#demo)

**El panel de Linux se abre en modo oscuro por defecto**, desde el asistente inicial hasta las confirmaciones. Si ya estaba abierto, reinicia el panel después de actualizar.

**1.0.0rc10 · Versión preliminar para pruebas.** Empieza con un proyecto ficticio y una base separada. Si ya usas Memory, haz una copia antes de actualizar. Instalar el paquete no activa los conectores ni sustituye tu memoria habitual.

[Descargas y sumas SHA-256](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc10) · [Qué probar y límites de cada cliente](docs/NOTAS_RC10.md) · [Comunicar un fallo](https://github.com/Frosst43/SynapSyS-MemorY/issues/new) · [Seguridad](SECURITY.md)

| Quiero… | Plataforma | Por dónde empezar |
| --- | --- | --- |
| Guardar y buscar recuerdos desde la terminal | Linux o Windows | [Instalar en Linux](#linux) · [Instalar en Windows](#windows) |
| Instalar Memory desde el escritorio | Ubuntu/Kubuntu 26.04 o Debian 13 | [Instalador gráfico](#instalador-gráfico) |
| Usar recuerdos de proyecto desde DeepSeek Harness | Linux | [Conectar Harness](docs/HARNESS.md#instalar-la-versión-para-harness) |
| Dar a un asistente acceso a un proyecto | Linux | [Servicio local y conexiones de agentes](#servicio-local-y-conexiones-de-agentes) |

La candidata incluye el conector de **DeepSeek Harness** para Linux. Puedes abrir un chat general, vincularlo más tarde o retomar un proyecto en otra conversación con «¿por dónde lo dejamos?». El conector distribuye sus instrucciones y respeta los permisos del proyecto y del modo elegido. [Instalar y usar Memory con Harness](docs/HARNESS.md#instalar-la-versión-para-harness)

## Instalador gráfico

En Ubuntu/Kubuntu 26.04 y Debian 13, descarga el instalador y ábrelo con doble clic.
El gestor de aplicaciones del sistema instalará Memory y las bibliotecas de su panel.
Necesitas conexión a Internet para descargar las dependencias que falten.

[Descargar el instalador de Memory 1.0.0rc10 (.deb)](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys-memory_1.0.0rc10_all.deb)

1. Pulsa **Instalar** en Discover o en el gestor de aplicaciones y confirma la contraseña que pida el sistema.
2. Busca **SynapSyS-MemorY — Administración** en el menú de aplicaciones y ábrelo.
3. En el asistente, elige el arranque automático y las consultas con aprobación, y pulsa **Activar Memory**.

El panel se abrirá con una base vacía. Memory continúa funcionando cuando cierras la ventana.
En una instalación ya configurada se abre el panel habitual.

El instalador usa las bibliotecas de Python y Qt de la distribución. Para otras distribuciones
Linux o para usar la CLI en Windows, puedes instalar el paquete de Python que aparece a continuación.

## Paquete de Python

[Descargar el paquete de instalación 1.0.0rc10 (.whl)](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys_memory-1.0.0rc10-py3-none-any.whl) · [Ver la publicación en GitHub](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc10)

Elige tu plataforma a continuación. Los comandos descargan el mismo paquete e instalan el programa en un entorno virtual privado. Si prefieres instalar desde el código, tienes también el ZIP y los comandos de Git al final de esta guía.

## Linux

Necesitas Python 3.11 o posterior con el módulo `venv` y una compilación de SQLite con FTS5, que Python usa para las búsquedas. En Debian o Ubuntu, el paquete `python3-venv` proporciona el entorno virtual del Python de la distribución. El motor y la CLI usan la biblioteca estándar.

```bash
(umask 077 && mkdir -p "$HOME/.local/opt/synapsys-memory")
cd "$HOME/.local/opt/synapsys-memory"
python3 -m venv .venv
.venv/bin/python -m pip install 'https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys_memory-1.0.0rc10-py3-none-any.whl'
```

Para guardar un recuerdo de ejemplo y recuperarlo en una segunda ejecución, usa el mismo espacio y proyecto en ambos comandos.

```bash
.venv/bin/synapsys-memory --space demo --project jardin remember "La parcela de prueba se llama Alondra." --title "Nombre de la parcela"
.venv/bin/synapsys-memory --space demo --project jardin recall Alondra
```

El primer comando devuelve el `id` del recuerdo. El segundo devuelve una lista JSON que incluye el mismo `id` y el texto en `body`. La CLI guarda estos datos en `~/.local/share/synapsys-memory/memory.sqlite3`.

Si tu distribución tiene una carpeta compartida por el grupo en esa ruta y la CLI rechaza sus permisos, puedes elegir una base privada en tu carpeta personal. Por ejemplo, crea `mkdir -m 700 "$HOME/mis-recuerdos"` y añade `--db "$HOME/mis-recuerdos/memory.sqlite3"` antes de `--space` en ambos comandos.

## Windows

En Windows puedes usar el motor SQLite, la CLI y sus copias de seguridad. Las integraciones con el broker, el panel, Hermes y Bubblewrap de esta versión requieren Linux.

Instala Python 3.11 o posterior con SQLite FTS5 y el lanzador `py`. Abre PowerShell y ejecuta estos comandos.

```powershell
$programa = Join-Path $env:LOCALAPPDATA 'Programs\SynapSyS-MemorY'
$null = New-Item -ItemType Directory -Force -Path $programa
Set-Location -LiteralPath $programa
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install 'https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys_memory-1.0.0rc10-py3-none-any.whl'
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

Desde la carpeta del entorno virtual, instala el extra `panel` y abre la ventana. El extra incluye las bibliotecas Qt de PySide6.

```bash
.venv/bin/python -m pip install 'synapsys-memory[panel] @ https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys_memory-1.0.0rc10-py3-none-any.whl'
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

Para instalar el adaptador MCP en el entorno Linux de esta guía, ejecuta el siguiente comando.

```bash
.venv/bin/python -m pip install 'synapsys-memory[mcp] @ https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys_memory-1.0.0rc10-py3-none-any.whl'
```

Las bases, los tokens y las copias de seguridad se guardan fuera del repositorio. La operación administrativa `backup` copia la base completa. Si conectas un asistente que usa un proveedor externo, ese asistente puede enviarle el contenido recuperado.

## Instalar desde el código

Descarga y descomprime el código de la candidata, o clona esa revisión con Git. [Descargar el código fuente en ZIP](https://github.com/Frosst43/SynapSyS-MemorY/archive/refs/tags/v1.0.0rc10.zip)

```sh
git clone --branch v1.0.0rc10 --depth 1 https://github.com/Frosst43/SynapSyS-MemorY.git
cd SynapSyS-MemorY
```

Desde la carpeta que contiene `pyproject.toml`, instala el código local en un entorno virtual.

| Plataforma | Crear el entorno | Instalar |
| --- | --- | --- |
| Linux | `python3 -m venv .venv` | `.venv/bin/python -m pip install .` |
| Windows (PowerShell) | `py -3 -m venv .venv` | `.\.venv\Scripts\python.exe -m pip install .` |

Para incluir el panel desde el código en Linux, usa `.venv/bin/python -m pip install '.[panel]'`. Para el adaptador MCP, usa `'.[mcp]'`. Los comandos del menú de escritorio funcionan desde la carpeta donde creaste `.venv`.

[Índice de documentación](docs/README.md) · [Arquitectura y contratos](docs/ARCHITECTURE.md) · [Desarrollo y validación](docs/DEVELOPMENT.md) · [Licencia propietaria declarada en el paquete](pyproject.toml)
