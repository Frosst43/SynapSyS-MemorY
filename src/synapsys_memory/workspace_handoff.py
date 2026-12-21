"""Harness web handoffs. The host chooses the folder, never the model or the MCP cwd."""
import hmac
import os
import re

from . import handoff
from .secureio import read_private, strict_json_loads

PROOF = re.compile(r"([0-9a-f]{32})\.([0-9a-f]{64})\.([0-9a-f]{64})")
SPACE = "memory-harness-handoffs"
OPERATIONS = ("memory_resume", "memory_handoff", "memory_autosave")


def from_host(binding):
    proof = os.environ.pop("SYMEM_WORKSPACE_PROOF", "")
    match = PROOF.fullmatch(proof)
    if (binding.client != "harness" or not match or
            match[1] != binding.token_file.parent.name):
        raise ValueError("Harness no ha identificado el proyecto.")
    return proof


def invoke(store, binding, proof, operation, fields):
    from .general import autosave_allowed
    if operation == "memory_autosave" and not autosave_allowed(binding):
        raise PermissionError("Autoguardado desactivado.")
    return store._op("workspace_handoff", proof=proof, operation=operation, fields=fields)


def authorize(db, session, grant, args):
    """Only a live web link plus its host-issued capability can open this namespace."""
    from .general import GENERAL, _autosave
    proof = args.get("proof")
    match = PROOF.fullmatch(proof) if isinstance(proof, str) else None
    if (not match or grant["client"] != "harness" or not session.startswith("desktop-")
            or (grant["space"], grant["project"]) != GENERAL
            or grant["rights"] != {"read", "create"} or args.get("operation") not in OPERATIONS
            or not isinstance(args.get("fields"), dict)):
        raise PermissionError
    link, project, signature = match.groups()
    dest = db.parent / ("." + db.name + ".general-links") / link
    try:
        secret = read_private(dest / "workspace.key", limit=80, root_allowed=False).strip()
    except (OSError, ValueError, RuntimeError) as exc:
        raise PermissionError("Conexión de proyecto no disponible.") from exc
    if not re.fullmatch(b"[0-9a-f]{64}", secret):
        raise PermissionError
    expected = hmac.digest(secret, ("workspace-v1:" + project).encode(), "sha256").hex()
    if not hmac.compare_digest(signature, expected):
        raise PermissionError
    receipt = strict_json_loads(read_private(dest / "link.json", limit=1048576, root_allowed=False))
    if (receipt["sessions"] != [session] or not (dest / "enabled.json").is_file()
            or (dest / "revoked").exists()
            or (args["operation"] == "memory_autosave" and not _autosave(dest, "harness"))):
        raise PermissionError
    return SPACE, project


class _Summaries:
    def __init__(self, store):
        self.store = store

    def _op(self, action, **args):
        if action == "recent":
            return self.store.list_recent(**args)
        if action == "remember":
            return self.store.remember(**args, source="mcp:harness")
        raise PermissionError


def perform(store, operation, fields):
    scoped = _Summaries(store)
    if operation == "memory_resume" and not fields:
        return handoff.resume(scoped)
    if operation in ("memory_handoff", "memory_autosave"):
        return handoff.save(scoped, fields, automatic=operation == "memory_autosave")
    raise ValueError("Operación de relevo no válida.")
