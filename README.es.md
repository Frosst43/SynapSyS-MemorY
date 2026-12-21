# SynapSyS-MemorY

[English](README.md) · **Español** · [Probar la RC9](https://frosst43.github.io/SynapSyS-MemorY/es/#start) · [Demo interactiva](https://frosst43.github.io/SynapSyS-MemorY/es/#demo) · [Conversación](https://github.com/Frosst43/SynapSyS-MemorY/discussions/14)

[![Cambia de IA. Conserva tu memoria.](https://raw.githubusercontent.com/Frosst43/SynapSyS-MemorY/gh-pages/assets/cover-es.png)](https://frosst43.github.io/SynapSyS-MemorY/es/)

SynapSyS-MemorY es la memoria local de proyectos del **ecosistema SynapSyS**. Guarda una decisión y recupérala en otra conversación, incluso si cambias de modelo. El motor guarda las notas en SQLite y busca por título, texto y etiquetas en tu ordenador. Funciona sin modelo, GPU ni servicios en la nube.

> **La RC9 es una versión preliminar pública.** Usa datos ficticios en un entorno separado. Haz una copia de seguridad antes de actualizar. El código de `main` corresponde a la RC7. Para probar la RC9 usa los [paquetes publicados](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc9) o la [etiqueta de la RC9](https://github.com/Frosst43/SynapSyS-MemorY/tree/v1.0.0rc9).

## Prueba dos proyectos en cinco minutos

Sigue la [guía para Linux o Windows](https://frosst43.github.io/SynapSyS-MemorY/es/#start) con Python 3.11 o posterior y SQLite FTS5. Los comandos crean una base de prueba independiente.

| Proyecto | Acción | Resultado esperado |
| --- | --- | --- |
| Atlas | Guarda «The launch name is Vega.» | Una nota nueva con un identificador |
| Boreal | Busca `Vega` | Lista vacía |
| Atlas | Repite la búsqueda | La misma nota con el mismo identificador |

[![El panel muestra el recuerdo encontrado en Atlas](https://raw.githubusercontent.com/Frosst43/SynapSyS-MemorY/gh-pages/assets/panel-3.png)](https://frosst43.github.io/SynapSyS-MemorY/es/#demo)

_Resultados reales con datos ficticios. El panel muestra un adelanto del tema oscuro. El paquete de escritorio publicado de la RC9 aún usa el tema claro._

[Paquete Python](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc9/synapsys_memory-1.0.0rc9-py3-none-any.whl) · [Escritorio Linux (.deb)](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc9/synapsys-memory_1.0.0rc9_all.deb) · [SHA-256](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc9/SHA256SUMS)

## Conecta un asistente local

Las integraciones de Linux requieren configuración adicional. En un chat gestionado nuevo, con un resumen guardado y un proyecto autorizado, prueba a escribir **«continúa»**. La recuperación del primer turno se ensayó con Swift RX55 y Muse Glimmer. El resultado depende del cliente, del servidor y de los permisos.

- [DeepSeek Harness](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc9/docs/HARNESS.md) · 0.2.2-rc.5, prueba sin interfaz y de solo lectura.
- [Hermes CLI](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc9/docs/HERMES_PROJECT_CHATS.md) · chats de proyecto en la terminal. La pasarela de mensajería queda fuera de esta prueba.
- [OpenCode](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc9/docs/PERSISTENCE_PILOT.md) · 2.5.1, ejecución autónoma. Falta validar la interfaz interactiva completa.

Los filtros de proyecto delimitan las búsquedas. Configura el broker para controlar el acceso y el aislamiento del sistema para proteger archivos y comandos. El proveedor recibe el texto recuperado. Empieza con permisos de lectura y un proveedor local de confianza. La revisión independiente para uso diario sigue pendiente.

## Cuéntanos cómo te ha ido

[Compartir una prueba](https://github.com/Frosst43/SynapSyS-MemorY/issues/new?template=experiencia-es.yml) · [Notificar un fallo](https://github.com/Frosst43/SynapSyS-MemorY/issues/new?template=error-es.yml) · [Hacer una pregunta](https://github.com/Frosst43/SynapSyS-MemorY/discussions/14)

Evita publicar claves, rutas personales, recuerdos reales y bases de datos. [Comunicar un problema de seguridad en privado](https://github.com/Frosst43/SynapSyS-MemorY/security/advisories/new).

[Notas de la RC9](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc9/docs/NOTAS_RC9.md) · [Manual de la RC7](README.rc7.es.md) · [Licencia propietaria](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc9/pyproject.toml)
