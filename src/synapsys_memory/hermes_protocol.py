"""Broker capabilities required by the owner-side Hermes project supervisor."""

import re

from .admin_panel_client import owner_rpc
from .broker import BrokerError

REQUIRED_FEATURES = frozenset({"project-grants", "session-revocation", "peer-uid",
                               "one-shot-cross-query"})


def require_broker(db_path, admin_socket, admin_key_file):
    """Accept compatible updates, including additive capabilities within protocol v1."""
    try:
        reply = owner_rpc(db_path, admin_socket, admin_key_file, "capabilities")
    except (ValueError, BrokerError) as exc:
        raise BrokerError("Este broker de Memory no admite sesiones de proyecto de Hermes") from exc
    if not isinstance(reply, dict):
        raise BrokerError("Respuesta de compatibilidad de Memory inválida")
    features = reply.get("features")
    if (type(reply.get("protocol")) is not int or reply["protocol"] != 1
            or not isinstance(features, list) or not all(isinstance(item, str) for item in features)
            or not REQUIRED_FEATURES.issubset(features)):
        raise BrokerError("El protocolo de Memory es incompatible con el aislamiento del chat")
    instance = reply.get("instance")
    if not isinstance(instance, str) or not re.fullmatch(r"[a-f0-9]{32}", instance):
        raise BrokerError("El broker no identificó su instancia de ejecución")
    if reply.get("cross_query_mode") != "owner-approved":
        raise BrokerError("Configura el broker para consultas con aprobación del propietario")
    return instance
