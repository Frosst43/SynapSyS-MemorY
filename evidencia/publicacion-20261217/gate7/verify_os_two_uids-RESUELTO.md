# verify_os_two_uids.py — RESUELTO (PASS, 2026-12-19)

**Candidato:** `develop@cff92bac2458e79b46532c3eb51062fb5ab8cff9`.
**Ítem:** §3.1 del traspaso del auditor 17/12 (gate criterio 7, sub-aparte dos UID).
**Estado:** PASS archivado; cierre definitivo pendiente de verificación del auditor.

## Resultado

frosst lo ejecutó con sudo el 2026-12-19:

```
denial reason=peer_uid_mismatch action=profile session=cross-uid client=test-client space=private project=arbitrary-app peer_uid=0 count=1
CHILD PASS: authorized memory; SQLite/admin/foreign file denied
PASS: two real Linux UIDs, token binding and private resources
```

exit 0. Log: `verify_os_two_uids-sudo.log`. La línea `peer_uid_mismatch … peer_uid=0`
es la comprobación esperada (el broker deniega al proceso root usar el token concedido
al cliente `nobody`); el hijo (nobody) usó su memoria autorizada y le fue denegado el
acceso a SQLite, al socket de admin y al fichero ajeno (`CHILD PASS`). Operaciones
legítimas conservadas y denegación cross-UID confirmadas.

## Por qué la orden original falló, y la que sí funcionó

La orden original (desde el repo, con el Python del venv) falló con
`ModuleNotFoundError: No module named 'synapsys_memory'` en el hijo: `/home/frosst` es
`0750` y el venv `0700`, de modo que `nobody` no podía leer ni el venv ni el `src` del
repo. **No es un defecto del candidato**, sino de los permisos del entorno para el UID
secundario.

Solución sin tocar los permisos del home ni del repo: copia desechable legible por
otros en `/tmp/symem-twouid` (`src` + `scripts`, `a+rX`) y Python del sistema
(`/usr/bin/python3`, ejecutable por todos; 3.14.4). La copia temporal se eliminó tras
la prueba.

```bash
REPO="/home/frosst/Documentos/ChatGPT/synapsys memory/develop"
# stage legible por nobody (desechable)
install -d -m 755 /tmp/symem-twouid
cp -r "$REPO/src" "$REPO/scripts" /tmp/symem-twouid/ && chmod -R a+rX /tmp/symem-twouid
# ejecutar con sudo desde el stage
cd /tmp/symem-twouid
sudo env PYTHONPATH=/tmp/symem-twouid/src /usr/bin/python3 scripts/verify_os_two_uids.py
# limpieza
rm -rf /tmp/symem-twouid
```

El script usa solo directorios temporales y tokens efímeros por stdin; no toca datos
reales ni servicios.