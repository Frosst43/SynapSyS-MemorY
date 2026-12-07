# Primer arranque del broker en Linux

Con el [instalador gráfico](../README.md#instalador-gráfico), el asistente de Memory
prepara e inicia el servicio la primera vez que abres el panel. Las instrucciones
de esta página sirven también para administrar una instalación desde una terminal.

El broker guarda los recuerdos en `~/.local/state/synapsys-memory/memory.sqlite3`. El panel se conecta a él mediante la sesión de systemd de tu usuario. Usa la misma cuenta con la que abres el panel.

## Preparar el servicio

Instala el panel y su lanzador siguiendo el [README](../README.md). Si usaste el ZIP, abre la terminal en la carpeta que contiene `.venv`. Si seguiste la instalación con la rueda, esa carpeta es `~/.local/opt/synapsys-memory`. Conserva el entorno en esa ubicación.

Elige **uno** de estos comandos. Para el modo predeterminado, que restringe las consultas entre proyectos a los pares registrados, ejecuta:

```bash
.venv/bin/python -m synapsys_memory.install_user_service
```

Para los chats de Hermes, usa el siguiente comando. Te permitirá autorizar individualmente una consulta a otro proyecto del mismo espacio, incluso de otra raíz. [Modos de consulta y alcance de la aprobación](CROSS_PROJECT_ONE_SHOT_QUERY.md)

```bash
.venv/bin/python -m synapsys_memory.install_user_service --cross-query-mode owner-approved
```

El preparador usa la plantilla instalada en la venv y crea una clave privada si falta. Puedes repetir el mismo comando. Si ya hay una unidad diferente, el preparador se detiene. Consulta la configuración existente con `systemctl --user cat synapsys-memory-broker.service`.

## Iniciar y abrir el panel

Cuando aparezca **Unidad preparada**, inicia el servicio desde la sesión de escritorio. Comprueba antes que la base está libre de otros brokers.

```bash
systemctl --user daemon-reload
systemctl --user start synapsys-memory-broker.service
```

Abre **SynapSyS-MemorY — Administración** desde el menú. El indicador **En línea** confirma que el panel se ha autenticado. La lista de recuerdos empieza vacía en una instalación nueva. El panel usa `$XDG_RUNTIME_DIR/synapsys-memory-broker/admin.sock` y la clave `synapsys-memory/broker-admin.key` bajo `$XDG_CONFIG_HOME` o `~/.config`.

Para activar el arranque en futuras sesiones, ejecuta `systemctl --user enable synapsys-memory-broker.service`. Si el arranque falla, consulta `journalctl --user -u synapsys-memory-broker.service -b --no-pager`.
