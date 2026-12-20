# Hoja de ruta · SynapSyS-Memory como memoria por defecto de todas las IAs locales

> **Nota (20/12/2026):** Codex y OpenClaw quedan **apartados hasta que el propietario lo indique**. Primero nos centramos en lo que ya tenemos funcionando: OpenCode, DeepSeek Harness (harness de pruebas del laboratorio) y Hermes con la instalación estable.

**Objetivo:** que cada IA local (OpenCode, DeepSeek Harness, Hermes, y más adelante Codex/OpenClaw cuando tú digas) use **SynapSyS-Memory** como su memoria persistente por defecto, con aislamiento por proyecto, persistencia entre sesiones/chats y permisos del propietario.

**Candidato:** `develop@cff92bac2458e79b46532c3eb51062fb5ab8cff9` (1.0.0rc8). **Publicación: BLOQUEADA** (decisión final tuya, F0.4).

---

## Dónde estamos (20/12/2026)

| Pieza | Estado |
| --- | --- |
| Re-verificación del expediente (F0.1) | ✓ hecho |
| Instalación reproducible (F0.2) | ✓ hecho (validador 3/3, MCP instalado, OSV limpio) |
| OpenCode — conexión MCP (11 herramientas) | ✓ hecho (sin modelo) |
| OpenCode — criterio 7 (aislamiento de archivos + cierre/liberación al cambiar de proyecto) | **pendiente** (necesita modelo) |
| DeepSeek Harness (harness de pruebas del lab) | pendiente |
| Hermes rc8 | aplazado por ti (la evidencia actual es rc1) |
| Codex / OpenClaw | **apartados hasta que digas** (no instalados) |
| Decisión de publicación (F0.4) | tuya, al final |

---

## Fase A · Estabilizar el candidato (lo que toca ahora)

**A1. Criterio 7 por cliente real** — aislamiento de archivos (lectura/escritura denegada fuera del proyecto autorizado) + cierre/liberación del sandbox al cambiar de proyecto antes de la nueva concesión. Con modelo, cliente real.
- Orden: **OpenCode primero**; DeepSeek Harness (harness de pruebas) después; Codex/OpenClaw cuando tú digas; Hermes con la instalación estable.
- *Preparación pendiente:* guion exacto de la prueba (pasos + qué se debe ver + cómo se comprueba la denegación), para que sea una ejecución única cuando el PC pueda.
- Criterio de aceptación: operaciones legítimas que conservar (conexión MCP, recuerdos del proyecto propio), acciones que denegar (acceso a otro proyecto, elevación de derechos desde el entorno, SQLite directo), evidencia archivada bajo `$LAB/evidencia/` vinculada al commit.

**A2. Decisión de publicación (F0.4)** — el auditor evalúa el candidato completo + tú decides → versión **estable (1.0)**. La publicación sigue bloqueada hasta entonces.

**A3. Hermes rc8** (aplazado por ti) — reejecutar `scripts/verify_hermes_chats.py` con la instalación estable (rc8), no la rc1 histórica.

---

## Fase B · Conectar cada IA local a SynapSyS-Memory

Cada cliente: su config de memoria apunta a SynapSyS-Memory por **MCP** + el **broker** autoriza por proyecto/sesión (derechos y proyecto salen del token, no del entorno).

- **B1. OpenCode:** conexión MCP ✓ → criterio 7 (A1) → su memoria por defecto = SynapSyS-Memory.
- **B2. DeepSeek Harness** (harness de pruebas del lab): conectar + criterio 7.
- **B3. Hermes:** reejecutar con la instalación estable (A3).
- **B4. Codex / OpenClaw:** cuando tú digas — instalar + conectar + criterio 7 (misma receta que OpenCode, con `examples/codex.toml` / `examples/openclaw.md`).

---

## Fase C · Memoria por defecto + persistencia

- **C1.** Para cada IA local, su memoria por defecto pasa a ser SynapSyS-Memory (en vez de Engram o de nada).
- **C2.** Persistencia entre sesiones/chats/proyectos: cada proyecto con su **ámbito aislado** (lo que ya da el broker).
- **C3.** Reanudación de contexto en cada cliente ("¿por dónde lo dejamos?" → responde desde la memoria del proyecto).
- **C4.** Permisos por proyecto/sesión (lectura/escritura) + consultas entre proyectos **solo con tu aprobación** (modo owner-approved, ya implementado).

---

## Fase D · Confianza y mantenimiento

- **D1.** Respaldo y recuperación de la base de recuerdos (copia + restauración comprobada).
- **D2.** Registros y denegaciones consultables (ya existe el rastro de denegaciones de rc8, sin secretos).
- **D3.** Actualizaciones sin perder recuerdos (migración compatible).

---

## Qué necesita tu decisión (no lo hago sin ti)

1. **Instalar Codex/OpenClaw** — apartados hasta que digas.
2. **Autorizar la ejecución con modelo** para el criterio 7 (OpenCode primero, reutilizando el Strata ya cargado — no es una segunda IA).
3. **Decisión de publicación (F0.4)** — cuando todo esté listo y preparado, el auditor lo audita todo junto y tú decides.

---

## Único paso siguiente ahora

**Preparar el guion exacto de la prueba del criterio 7 para OpenCode** (pasos, qué se debe ver en cada momento y cómo se comprueba la denegación + el cierre/liberación al cambiar de proyecto), en español claro, para que sea una ejecución única cuando el PC pueda con el modelo.