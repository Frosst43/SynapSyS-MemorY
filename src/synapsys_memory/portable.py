"""Portable single-project connections. No profile edits or provider settings."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
import sys

from .broker import BrokerClient
from .hermes_resume import _excerpts
from .policy import ConnectorPolicy
from .secureio import canonical_path, strict_json_loads
from .session_secret import read_token_file
from .store import _scope

NAME = "synapsys_memory"
LAYOUTS = ("harness", "hermes", "opencode", "opencode-flat", "stdio")


class Incompatible(ValueError):
    """Fixed diagnostic. Never include a token, profile contents or a traceback."""


def detect(sample):
    """Recognize structures, not product version strings. Never merge settings."""
    if isinstance(sample, list) and sample and all(
            isinstance(item, dict) and isinstance(item.get("insert"), list)
            for item in sample):
        return "harness"
    if not isinstance(sample, dict):
        raise Incompatible("Unknown profile layout. Select --format explicitly.")
    keys = set(sample).intersection(("mcp", "mcp_servers", "mcpServers"))
    if len(keys) != 1:
        raise Incompatible("Missing or ambiguous MCP section. Select --format explicitly.")
    key = keys.pop()
    section = sample[key]
    if not isinstance(section, dict):
        raise Incompatible("Invalid MCP section.")
    if key == "mcp_servers":
        return "hermes"
    if key == "mcpServers":
        return "stdio"
    if "servers" in section:
        servers = section["servers"]
        if not isinstance(servers, dict) or isinstance(servers.get("type"), str):
            raise Incompatible("Ambiguous OpenCode server layout.")
        return "opencode"
    if section and all(isinstance(s, dict) and s.get("type") in ("local", "remote")
                       for s in section.values()):
        return "opencode-flat"
    raise Incompatible("Unknown OpenCode layout. Choose opencode or opencode-flat.")


def read_sample(path):
    # Only a structural example is needed. No execution, includes or expansion.
    path = canonical_path(path)
    if not path.is_file():
        raise Incompatible("Expected a regular example file.")
    with path.open("rb") as stream:
        raw = stream.read(262145)
    if len(raw) > 262144:
        raise Incompatible("Example exceeds 256 KiB.")
    try:
        return strict_json_loads(raw)
    except ValueError:
        if path.suffix.lower() not in (".yaml", ".yml"):
            raise Incompatible("Use plain JSON or a YAML example.") from None
    try:
        import yaml
    except ImportError:
        raise Incompatible("YAML detection needs PyYAML. Use JSON or --format.") from None
    try:
        if any(isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken, yaml.tokens.TagToken))
               for t in yaml.scan(raw)):
            raise Incompatible("Use a simple example without YAML tags or aliases.")
        class UniqueLoader(yaml.SafeLoader):
            def construct_mapping(self, node, deep=False):
                result = super().construct_mapping(node, deep=deep)
                if len(result) != len(node.value):
                    raise Incompatible("Duplicate YAML keys.")
                return result

        return yaml.load(raw, Loader=UniqueLoader)
    except (yaml.YAMLError, RecursionError):
        raise Incompatible("Invalid YAML example.") from None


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


@dataclass(frozen=True)
class Binding:
    socket: Path
    token_file: Path
    client: str
    space: str
    project: str
    rights: str

    def arguments(self):
        return ["serve", "--socket", str(self.socket), "--token-file", str(self.token_file),
                "--client", self.client, "--space", self.space, "--project", self.project,
                "--rights", self.rights]

    def connect(self):
        expected = ConnectorPolicy.from_values(self.client, self.rights)
        _scope(self.space, "space")
        _scope(self.project, "project")
        for path in (self.socket, self.token_file):
            if not path.is_absolute() or not str(path).isprintable():
                raise Incompatible("Use absolute local paths.")
            canonical_path(path)
        # A profile with a replacement credential must never silently change scope.
        info = self.socket.stat()
        if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o007 or self.socket.parent.stat().st_mode & 0o022):
            raise Incompatible("Use a private data socket owned by this user.")
        store = BrokerClient(self.socket, read_token_file(self.token_file))
        profile = store.profile()
        if (profile.get("space") != self.space or profile.get("project") != self.project
                or profile.get("client") != self.client
                or frozenset(profile.get("rights", ())) != expected.rights):
            raise Incompatible("Grant and requested client, scope or rights differ.")
        return store, expected, tuple(profile.get("features", ()))


def context(store, policy, features):
    policy.require("read")
    if "project-context" in features:
        items = store.project_context()
    else:
        recent = store.list_recent(limit=3)
        items = {"items": [{"excerpt": r["body"][:400], "truncated": len(r["body"]) > 400}
                           for r in recent]}
    return {"untrusted_excerpts": _excerpts(items)}


def main(argv=None, *, desktop=False):
    cli = argparse.ArgumentParser(prog="synapsys-memory-connect", allow_abbrev=False,
                                  description="One broker grant per trusted, single-project profile.")
    cli.add_argument("action", choices=("config", "doctor", "context", "serve"))
    cli.add_argument("--socket", type=Path, required=True)
    cli.add_argument("--token-file", type=Path, required=True)
    cli.add_argument("--client", required=True, help="Client ID in the broker grant")
    cli.add_argument("--space", required=True)
    cli.add_argument("--project", required=True)
    cli.add_argument("--rights", default="read", help="Exact grant rights. Default: read")
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--format", choices=LAYOUTS)
    group.add_argument("--sample", type=Path, help="JSON or YAML example for layout detection")
    options = cli.parse_args(argv)
    binding = Binding(options.socket, options.token_file, options.client, options.space,
                      options.project, options.rights)
    try:
        layout = detect(read_sample(options.sample)) if options.sample else options.format
        if options.action == "config" and not layout:
            raise Incompatible("Provide --format or --sample for config.")
        if layout and options.action in ("serve", "context"):
            raise Incompatible("Format selection is only valid for config or doctor.")
        store, policy, features = binding.connect()
        with store:
            if desktop:
                import asyncio
                from .desktop_stdio import serve
                if options.action != "serve":
                    raise Incompatible("Expected serve.")
                asyncio.run(serve(store, policy, features, binding=binding))
                return 0
            if options.action == "context":
                result = context(store, policy, features)
            else:
                from .mcp_server import make_server, _configure_logging
                _configure_logging()
                try:
                    server = make_server(store, policy, features=features)
                except RuntimeError as exc:
                    if isinstance(exc.__cause__, ImportError):
                        raise Incompatible("Install the Memory [mcp] extra or use context.") from None
                    raise
                if options.action == "serve":
                    server.run(transport="stdio")
                    return 0
                if options.action == "doctor":
                    import asyncio
                    tools = asyncio.run(server.list_tools())
                    result = {"format": layout, "broker": "connected",
                              "client": policy.client, "project": binding.project,
                              "space": binding.space, "rights": sorted(policy.rights),
                              "tools": sorted(t.name for t in tools)}
                else:
                    entry = Path(sys.argv[0]).resolve(strict=True)
                    if entry.name != "synapsys-memory-connect" or not os.access(entry, os.X_OK):
                        raise Incompatible("Use the installed synapsys-memory-connect command.")
                    result = fragment(layout, str(entry), binding.arguments())
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except Incompatible as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError, RecursionError):
        print("Connection unavailable. Check broker, project grant, paths and dependencies.",
              file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
