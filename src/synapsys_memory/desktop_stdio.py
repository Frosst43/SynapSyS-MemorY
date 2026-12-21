"""Small tools-only MCP stdio endpoint for graphical connections.

No provider, package installer or external SDK is needed. The broker owns
authorization. Only one call can wait for an owner decision at a time.
"""
import asyncio
import json
import sys

from . import __version__, handoff
from .approvals import FEATURE
from .mcp_server import reviewed_proposal
from .secureio import strict_json_loads

VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
TOOLS = {
    "context": ("Retoma el trabajo con los extractos recientes del proyecto.", (), ()),
    "get": ("Abre un recuerdo del proyecto por su identificador.", ("id",), ()),
    "recall": ("Busca recuerdos por palabras.", ("query",), ("limit", "max_chars")),
    "recent": ("Lista recuerdos recientes del proyecto.", (), ("limit", "kind")),
    "propose": ("Solicita una acción en el proyecto vinculado. note usa text, update usa "
                "memory_id y text, edit usa filename y text, count_lines usa filename. "
                "Espera la decisión del propietario. No reintentes.",
                ("destination", "operation"), ("text", "filename", "memory_id")),
}


def catalog(features, *, general=False, automatic=False):
    result = {}
    for action, (desc, required, optional) in TOOLS.items():
        if action == "propose" and FEATURE not in features:
            continue
        if action == "context" and "project-context" not in features:
            continue
        fields = {k: {"type": "integer" if k in ("limit", "max_chars") else "string"}
                  for k in required + optional}
        if action == "propose":
            fields["operation"]["enum"] = ["note", "update", "edit", "count_lines"]
        name = "memory_" + action
        result[name] = dict(name=name, description=desc, inputSchema=dict(
            type="object", required=list(required), properties=fields, additionalProperties=False))
    if general:
        result.update(handoff.tools(automatic=automatic))
        if "memory_context" in result:
            result["memory_context"]["description"] = (
                "Extractos generales recientes para una revisión manual. Para continuar usa memory_resume.")
        result["memory_remember"] = dict(name="memory_remember",
            description="Guarda una nota en la memoria general compartida cuando lo pida el usuario. "
                        "No guardes secretos ni información privada de proyectos.",
            inputSchema=dict(type="object", required=["body"], additionalProperties=False,
                             properties={"body": {"type": "string"}, "title": {"type": "string"}}))
    return result


async def call(store, tools, params, *, binding=None):
    name = params["name"]
    schema = tools[name]["inputSchema"]
    args = params.get("arguments", {})
    if not isinstance(args, dict) or set(schema["required"]) - args.keys():
        raise ValueError
    for key, value in args.items():
        if key not in schema["properties"]:
            raise ValueError("Unknown argument")
        field = schema["properties"][key]
        if type(value) is not (int if field["type"] == "integer" else str):
            raise ValueError
        if "enum" in field and value not in field["enum"]:
            raise ValueError
    if name == "memory_resume":
        return handoff.resume(store)
    if name == "memory_autosave":
        from .general import autosave_allowed
        if binding is None or not autosave_allowed(binding):
            raise PermissionError("Autoguardado desactivado.")
        return handoff.save(store, args, automatic=True)
    if name == "memory_handoff":
        return handoff.save(store, args)
    if name == "memory_propose":
        return await reviewed_proposal(store, **args)
    return store._op(name.removeprefix("memory_"), **args)


def reply(uid, **fields):
    data = json.dumps(dict(jsonrpc="2.0", id=uid, **fields), allow_nan=False, ensure_ascii=True)
    print(data, flush=True)


async def serve(store, policy, features, *, binding=None):
    general = (binding is not None and policy.rights == {"read", "create"}
               and (binding.space, binding.project) == ("memory-general", "general"))
    if not general and policy.rights != {"read"}:
        raise PermissionError
    automatic = False
    if general:
        from .general import autosave_allowed
        automatic = autosave_allowed(binding)
    tools = catalog(features, general=general, automatic=automatic)
    reader = asyncio.StreamReader(limit=262144)
    transport, _ = await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    stage = 0
    active = None
    current = None

    async def run(uid, params):
        try:
            if general:
                with binding.connect()[0] as scoped:
                    result = await call(scoped, tools, params, binding=binding)
            else:
                result = await call(store, tools, params)
            text = json.dumps(result, ensure_ascii=False, allow_nan=False)
            result = dict(content=[dict(type="text", text=text)], isError=False)
        except Exception:
            result = dict(content=[dict(type="text", text="Operación no disponible. Comprueba la sesión.")],
                          isError=True)
        reply(uid, result=result)

    try:
        while raw := await reader.readline():
            try:
                req = strict_json_loads(raw)
            except (ValueError, RecursionError):
                reply(None, error=dict(code=-32700, message="Invalid JSON"))
                continue
            if (not isinstance(req, dict) or req.get("jsonrpc") != "2.0"
                    or not isinstance(req.get("method"), str)):
                reply(None, error=dict(code=-32600, message="Invalid request"))
                continue
            method, params = req["method"], req.get("params", {})
            if "id" not in req:
                if method == "notifications/initialized" and stage == 1:
                    stage = 2
                if (method == "notifications/cancelled" and isinstance(params, dict)
                        and active and params.get("requestId") == current):
                    active.cancel()
                    await asyncio.gather(active, return_exceptions=True)
                continue
            uid = req["id"]
            if type(uid) not in (int, str) or not isinstance(params, dict):
                reply(None, error=dict(code=-32600, message="Invalid request"))
            elif method == "initialize" and not stage and isinstance(params.get("protocolVersion"), str):
                version = params["protocolVersion"]
                reply(uid, result=dict(protocolVersion=version if version in VERSIONS else VERSIONS[-1],
                      capabilities={"tools": {}}, serverInfo=dict(name="SynapSyS-MemorY", version=__version__),
                      instructions=handoff.SAFETY + " " + (handoff.AUTO + " " if automatic else "") +
                                   (handoff.RESUME if general else "Para retomar, usa memory_context.") + " " +
                                   "No eludas la confirmación de Memory con otras herramientas."))
                stage = 1
            elif method == "ping":
                reply(uid, result={})
            elif stage == 2 and method == "tools/list":
                reply(uid, result={"tools": list(tools.values())})
            elif stage == 2 and method == "tools/call":
                if active and not active.done():
                    reply(uid, error=dict(code=-32000, message="Pending operation"))
                else:
                    current = uid
                    active = asyncio.create_task(run(uid, params))
            else:
                reply(uid, error=dict(code=-32601, message="Method unavailable"))
    finally:
        if active:
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)
        transport.close()


def main():
    from .portable import main as connect
    return connect(desktop=True)
