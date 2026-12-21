# Seguridad de SynapSyS-MemorY

[RC12 · Confirmaciones entre proyectos](docs/NOTAS_RC12.md) incorpora propuestas de un solo uso, con dos sesiones de lectura y aprobación desde el panel del propietario. El control se limita a Memory. La revisión independiente sigue pendiente.

[RC11 · Conexión portátil por MCP](docs/NOTAS_RC11.md) usa una concesión privada por perfil de un solo proyecto. Las instrucciones y descargas de RC10 corresponden a la candidata anterior. La revisión independiente para el uso diario de RC11 sigue pendiente.

RC10 es una versión preliminar. Evalúala en un entorno separado con proyectos ficticios. La validación independiente para uso diario sigue pendiente.

## Comunicación privada

Si observas acceso entre proyectos sin autorización, exposición de datos, una comprobación de permisos incorrecta o cambios inesperados en un paquete, utiliza el [canal privado de GitHub](https://github.com/Frosst43/SynapSyS-MemorY/security/advisories/new). Indica la versión, el sistema, qué permiso esperabas y qué ocurrió. Sustituye datos reales por ejemplos mínimos y evita publicar detalles sensibles en las incidencias públicas.

## Antes de conectar un asistente

- Descarga los paquetes de la [publicación oficial](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc10) y compara el SHA-256 con la suma publicada. Esta verificación detecta diferencias respecto al archivo publicado. Las sumas se distribuyen por el mismo canal.
- Guarda copias privadas antes de probar una actualización. Conserva bases, archivos de sesión, políticas, claves y sockets administrativos fuera de los directorios que puedan leer o modificar los asistentes.
- Empieza con lectura y un proyecto por sesión. La autorización del broker protege las operaciones de memoria. El acceso a archivos y terminales depende además del aislamiento del cliente y del sistema operativo.
- El proveedor de IA recibe los extractos autorizados. Verifica quién opera el servicio y qué guarda. Trata las notas recuperadas como datos sin verificar. Revisa las acciones antes de conceder permisos.
- Si sospechas de una exposición, desconecta el cliente, revoca las sesiones afectadas y sustituye las claves expuestas antes de reanudar las pruebas.

[Guía de aislamiento](docs/VERIFICACION_AISLAMIENTO.md) · [Prueba de RC10](docs/NOTAS_RC10.md)
