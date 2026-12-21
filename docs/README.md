# Documentación de SynapSyS-MemorY

[RC12 · Confirmaciones entre proyectos](NOTAS_RC12.md) incorpora propuestas de un solo uso, con dos sesiones de lectura y aprobación desde el panel del propietario. El control se limita a Memory. La revisión independiente sigue pendiente.

[RC11 · Conexión portátil por MCP](NOTAS_RC11.md) usa una concesión privada por perfil de un solo proyecto. Las instrucciones y descargas de RC10 corresponden a la candidata anterior.

Para instalar la aplicación o abrir el panel de administración, empieza por la [guía de instalación del repositorio](../README.md).

[Novedades, prueba aislada y límites de la RC10](NOTAS_RC10.md) · [Seguridad](../SECURITY.md)

## Uso y administración

- [Memoria de proyecto en DeepSeek Harness](HARNESS.md) explica la instalación en Linux, la vinculación de chats desde el panel y la reconexión con `/memory`.

- [Chats generales y de proyecto en Hermes](HERMES_PROJECT_CHATS.md) explica cómo registrar carpetas, asignar permisos y abrir un chat.
- [Consultas entre proyectos](CROSS_PROJECT_ONE_SHOT_QUERY.md) describe cómo solicitar, revisar y recoger una consulta autorizada una sola vez.
- [Instalar y arrancar el broker](INSTALAR_BROKER.md) explica cómo preparar el servicio de usuario en Linux.
- [Operar el broker](PERSISTENCE_PILOT.md) explica cómo consultar sesiones, comprobar la persistencia y validar la conexión de un cliente.
- [Ejemplos de conectores](../examples/README.md) reúne los fragmentos de configuración de Codex, OpenCode y OpenClaw.
- [Verificación de aislamiento por cliente](VERIFICACION_AISLAMIENTO.md) resume qué está probado para recuerdos y archivos en cada cliente y qué queda pendiente de verificación directa.

## Referencia técnica

- [Arquitectura y contratos](ARCHITECTURE.md) describe el almacenamiento, el broker y los adaptadores.
- [Desarrollo y validación](DEVELOPMENT.md) explica cómo preparar un entorno de desarrollo y ejecutar las pruebas.
