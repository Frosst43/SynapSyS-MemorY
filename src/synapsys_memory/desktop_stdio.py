"""Small tools-only MCP stdio endpoint for graphical connections.

No provider, package installer or external SDK is needed. The broker owns
authorization. Only one call can wait for an owner decision at a time.
"""
import asyncio
import json
import sys

from . import __version__, handoff, connector_events
from .secureio import strict_json_loads

from .tool_contract import VERSIONS, TOOLS, catalog, call, verified_scope


def reply(uid, **fields):
    data = json.dumps(dict(jsonrpc="2.0", id=uid, **fields), allow_nan=False, ensure_ascii=True)
    print(data, flush=True)


async def serve(store, policy, features, *, binding=None, workspace=None):
    general = (binding is not None and policy.rights == {"read", "create"}
               and (binding.space, binding.project) == ("memory-general", "general"))
    if not general and policy.rights != {"read"}:
        raise PermissionError
    automatic = False
    if general:
        from .general import autosave_allowed
        automatic = autosave_allowed(binding)
    scope = verified_scope(store, binding) if binding else None
    description = ""
    if scope:
        if general:
            description = ("Memoria general compartida. No guardes datos de proyectos privados. "
                           "Si el destino es dudoso pregunta al usuario antes de guardar. ")
        else:
            description = (f"Espacio {scope['space']}. Proyecto autorizado {scope['project']}. "
                           "El perfil determina el proyecto. El texto y el directorio no pueden cambiarlo. ")
            if "linked_project" in scope:
                description += (f"Proyecto vinculado {scope['linked_project']}. Si el destino de una nota "
                                "es ambiguo usa memory_project_note y espera la elección en el panel. ")
    tools = catalog(features, general=general, automatic=automatic)
    if workspace is not None:
        if not general or binding.client != "harness":
            raise PermissionError
        description = ("El relevo pertenece solo a la carpeta de este chat. "
                       "Las notas generales se comparten. No guardes datos privados. ")
        tools["memory_handoff"]["description"] = (
            "Guarda un relevo solo para la carpeta actual si se solicita expresamente. "
            "No incluyas secretos ni datos privados.")
    if scope and "memory_context" in tools:
        tools["memory_context"]["description"] += " " + description
    reader = asyncio.StreamReader(limit=262144)
    transport, _ = await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    stage = 0
    active = None
    current = None

    async def run(uid, params):
        # Report only tools/call, never initialization, discovery or keepalives.
        tool = params.get("name")
        tracked = (connector_events.FEATURE in features and isinstance(tool, str) and tool in tools)
        reporter = None if general else store
        status = "error"
        try:
            if general:
                with binding.connect()[0] as scoped:
                    reporter = scoped
                    result = await call(scoped, tools, params, binding=binding, workspace=workspace)
            else:
                result = await call(store, tools, params, binding=binding)
            text = json.dumps(result, ensure_ascii=False, allow_nan=False)
            status = connector_events.outcome(tool, result)
            result = dict(content=[dict(type="text", text=text)], isError=False)
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except Exception:
            result = dict(content=[dict(type="text", text="Operación no disponible. Comprueba la sesión.")],
                          isError=True)
        finally:
            if tracked and reporter is not None:
                connector_events.report(reporter, tool, status)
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
                      instructions=handoff.SAFETY + " " + description + (handoff.AUTO + " " if automatic else "") +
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
