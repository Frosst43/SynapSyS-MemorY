# D-01 — coherencia del anillo de denegaciones: DESCARTADO con evidencia

**Fecha:** 2026-12-17. **Candidato:** `develop@cff92bac2458e79b46532c3eb51062fb5ab8cff9`
(sucesor de `83cca3b`; `denial_audit.py` y `tests/` sin cambios entre ambos: diff vacío).
**Ítem:** §3.3 del traspaso del auditor del 17/12.

## El hallazgo original (D-01)

`DenialTrail.record` conservaba en `_by_key` una entrada ya expulsada del anillo
(`deque(maxlen=256)`); al repetirse esa clave dentro de la ventana de fusión, el
evento se fusionaba con una entrada **invisible** (fuera del anillo), de modo que
la denegación repetida desaparecía del snapshot `denials`. Defecto del contrato de
observabilidad (no hubo acceso indebido a recuerdos). Fuentes:
`AUDITORIA_ESTADO_ACTUAL.md:104`, `FASE_0_QWEN_HARNESS.md:96`,
`CONTINUIDAD.md:36`; script de repro
`relevo/evidencias/codigo/repro_denials_eviction.py` (esperado tras corregir: exit 0).

## Estado actual del código (causa de la corrección)

`src/synapsys_memory/denial_audit.py`, rama de expulsión en `record()`:

```python
if len(self._entries) == self._capacity:
    old_key, old_entry = self._entries.popleft()
    # Several time windows can retain entries for the same key.
    if self._by_key.get(old_key) is old_entry:
        del self._by_key[old_key]
```

La guarda elimina la clave de `_by_key` cuando la entrada expulsada **es** la
conexión actual. Así, una repetición posterior de esa clave crea una entrada nueva
y visible en el anillo (en vez de fusionar con la entrada expulsada e invisible).
La guarda se añadió en `598a65d` («Integrar SynapSyS Memory por proyecto en DeepSeek
Harness y consolidar las correcciones de rc8»), junto con las pruebas que la fijan.

## Verificación sobre el candidato

1. **Repro original** (`repro_denials_eviction.py --source <repo>`, capacidad real 256:
   257 claves distintas y repetición de `s000` dentro de la ventana):
   **exit 0**, `recent_event_visible: true`, `stored: 256` → `d01/repro-cff92ba.json`.
   (`repeat_emitted_log_line: false` es el límite de tasa esperado: una línea de
   registro por clave y ventana de 60 s, no un defecto.)
2. **Pruebas existentes en la suite** (`tests/test_rc8_hardening.py::DenialTrailUnitTests`):
   - `test_repeat_after_eviction_starts_visible_entry_and_keeps_log_limit` (capacidad 2:
     tras expulsar `a`, repetirla crea entrada visible; sin la guarda fallaría porque la
     repetición fusionaría con la entrada invisible).
   - `test_evicting_expired_window_keeps_more_recent_entry_for_same_key` (ventanas
     múltiples: la expulsión conserva la entrada más reciente).
   La nota «La suite verde no lo cubre» de `AUDITORIA_ESTADO_ACTUAL.md` (10/12) está
   **obsoleta**: las pruebas llegaron con la guarda en `598a65d`.

## Conclusión

D-01 **ya no aplica**: el escenario original pasa sobre el candidato (exit 0) y el
comportamiento queda fijado por la suite. **No se requiere cambio de código.**
Riesgo residual identificado: ninguno. Cierre definitivo: verificación del auditor.