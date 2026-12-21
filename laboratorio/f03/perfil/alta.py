"""Actuador local de rc8. El controlador de confianza ya consumió la aprobación.

No exponer como herramienta. Cada invocación admite a lo sumo un intento de
alta. El controlador vincula el consentimiento al texto y a las dos sesiones
y no reintenta automáticamente si se pierde la respuesta.
"""
import hashlib
import os
import secrets


def crear_una_vez(broker, admin_key, *, origen_sesion, origen_token,
                   destino_sesion, destino_token, espacio, origen, destino, texto) -> bool:
    """Devuelve True si se creó la nota o False si ya existía. Los fallos se propagan."""
    uid = os.geteuid()
    if origen_sesion == destino_sesion or origen == destino:
        raise PermissionError("Se requieren dos sesiones y proyectos distintos")
    if type(texto) is not str or not texto.strip() or len(texto.strip()) > 20_000:
        raise ValueError("Texto de la nota no válido")

    def comprobar(sesion, token, proyecto):
        perfil = broker._client({"action": "profile", "token": token}, peer_uid=uid)
        huella = hashlib.sha256(token.encode()).digest()
        if (broker._tokens.get(huella) != sesion or perfil["space"] != espacio
                or perfil["project"] != proyecto or perfil["rights"] != ["read"]):
            raise PermissionError("La concesión no corresponde a la sesión de lectura")

    def admin(accion, **args):
        return broker._admin({"admin_key": admin_key, "action": accion, "args": args})

    # Las llamadas directas de rc8 usan el mismo RLock. Una RPC por socket
    # necesitaría que otro hilo adquiriese ese bloqueo.
    with broker._lock:
        comprobar(origen_sesion, origen_token, origen)
        comprobar(destino_sesion, destino_token, destino)
        temporal = "alta-" + secrets.token_hex(16)
        if temporal in broker._sessions:
            raise RuntimeError("Identificador temporal ocupado")
        try:
            permiso = admin("grant", session=temporal, client="alta-confirmada",
                            space=espacio, project=destino, rights="create",
                            ttl_seconds=30, peer_uid=uid)
            if (permiso["session"] != temporal or permiso["client"] != "alta-confirmada"
                    or permiso["space"] != espacio or permiso["project"] != destino
                    or permiso["rights"] != ["create"] or permiso["peer_uid"] != uid):
                raise PermissionError("Concesión temporal inesperada")
            # Una sesión puede caducar incluso mientras se mantiene el bloqueo.
            comprobar(origen_sesion, origen_token, origen)
            comprobar(destino_sesion, destino_token, destino)
            resultado = broker._client({
                "token": permiso["token"], "action": "remember",
                "args": {"body": texto, "kind": "fact", "title": "Nota compartida"},
            }, peer_uid=uid)
            if type(resultado.get("created")) is not bool:
                raise RuntimeError("Acuse de alta no válido")
            return resultado["created"]
        finally:
            # Incluye el caso en que el broker llegó a emitir la concesión
            # pero se perdió la respuesta. Nunca revocar una sesión previa.
            if temporal in broker._sessions:
                admin("revoke", session=temporal)
                if temporal in broker._sessions:
                    raise RuntimeError("La sesión de alta sigue activa")
