# Ejemplos de configuración

Para instalar SynapSyS-MemorY y su panel, sigue la [guía de instalación](../README.md).

## Conectores MCP

- [Codex](codex.toml) contiene el fragmento TOML para configurar el proceso MCP.
- [OpenCode v1](opencode-v1.json) y [OpenCode v2](opencode-v2.json) usan estructuras JSON distintas. Elige la correspondiente a tu cliente.
- [OpenClaw](openclaw.md) documenta el comando, el socket y el archivo de sesión necesarios.

Antes de usar un fragmento, arranca el broker y prepara una concesión para el proyecto. Sustituye las rutas de ejemplo por el ejecutable MCP, el socket de datos (`SYMEM_BROKER_SOCKET`) y el archivo privado de la concesión (`SYMEM_SESSION_TOKEN_FILE`). Guarda ese archivo y la clave administrativa fuera del repositorio. Los permisos del proyecto los fija el broker.

Dentro del sandbox, el puente monta el socket en `/run/synapsys-memory/data.sock` y la concesión en `/run/synapsys-memory/session.token`. Monta el entorno de ejecución MCP en modo de solo lectura y usa la ruta visible desde el sandbox.

La configuración del cliente cubre el transporte MCP. El aislamiento de archivos y el cambio supervisado de proyecto se preparan por separado. [Arquitectura del broker y el sandbox](../docs/ARCHITECTURE.md)

## Escritorio y servicio en Linux

El [lanzador de escritorio](desktop/org.synapsys.MemoryPanel.desktop) abre el panel. La [unidad de usuario de systemd](systemd/synapsys-memory-broker.service) inicia el broker con rutas privadas. Para preparar la clave, instalar la unidad y arrancar el servicio, sigue la [guía del broker](../docs/INSTALAR_BROKER.md).
