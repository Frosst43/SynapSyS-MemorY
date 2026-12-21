NAME = "synapsys_memory"
LAYOUTS = ("harness", "hermes", "opencode", "opencode-flat", "stdio")


class Incompatible(ValueError):
    """Fixed diagnostic. Never include a token, profile contents or a traceback."""


def fragment(layout, command, args):
    """JSON is also valid YAML. Outputs are standalone fragments, never whole profiles."""
    # Clients can expand templates even when the process runs without a shell.
    if any(not value.isprintable() or any(c in value for c in "{}$")
           for value in (command, *args)):
        raise Incompatible("Use literal paths without template characters.")
    server = {"command": command, "args": args}
    if layout == "harness":
        return [{"insert": [{"id": "synapsys-memory-stdio",
                            "name": "@deepseek-ai/dsh-mcp-client",
                            "config": {"transport": "stdio", "serverName": NAME, **server}}]}]
    if layout == "hermes":
        return {"mcp_servers": {NAME: server}}
    if layout in ("opencode", "opencode-flat"):
        local = {"type": "local", "command": [command, *args]}
        if layout == "opencode-flat":
            return {"mcp": {NAME: local}}
        local.update(protocol="legacy", codemode=False)
        return {"mcp": {"servers": {NAME: local}}}
    if layout == "stdio":
        return {"mcpServers": {NAME: server}}
    raise Incompatible("Unsupported layout.")
