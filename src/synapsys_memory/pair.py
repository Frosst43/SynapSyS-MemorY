"""Create two short-lived, read-only profiles without editing client configuration."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import secrets
import sys

from .admin_panel_client import PanelClient
from .approvals import FEATURE, folder_id
from .portable import Binding, fragment, LAYOUTS
from .secureio import canonical_path
from .store import _scope


def _save(path, value):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(value + "\n")


def pair(owner, entry, output, layout, space, projects, folders, ttl, *, routing=False):
    if (projects[0] == projects[1] or layout not in LAYOUTS or len(projects) != 2
            or len(folders) != 2 or not output.is_absolute() or not entry.is_absolute()
            or not entry.is_file() or not os.access(entry, os.X_OK)):
        raise ValueError("Invalid pair")
    for project in projects:
        _scope(project, "project")
    for folder in folders:
        folder_id(folder)
    a, b = folders
    if a and b and (a.is_relative_to(b) or b.is_relative_to(a) or a.samefile(b)):
        raise ValueError("Overlapping projects")
    if any(f and (output.is_relative_to(f) or f.is_relative_to(output)) for f in folders):
        raise ValueError("Keep credentials separate")
    canonical_path(output)
    output.mkdir(mode=0o700)
    folder_id(output)
    ids = []
    root = "review-" + secrets.token_hex(10)
    profiles = []
    try:
        for index, project in enumerate(projects):
            sid = root + "-" + str(index+1)
            grant = owner._rpc("grant", session=sid, client=layout, space=space,
                               project=project, rights="read", ttl_seconds=ttl)
            ids.append(sid)
            token = output / f"session-{index+1}.token"
            _save(token, grant["token"])
            profiles.append(Binding(owner.data_socket, token, layout, space, project, "read"))
        result = []
        for i, binding in enumerate(profiles):
            other = 1-i
            extra = {"folder": str(folders[other])} if folders[other] else {}
            if routing:
                extra["routing"] = True
            owner._rpc("review_link", session=ids[i], target_session=ids[other], **extra)
            store, _, features = binding.connect()
            store.close()
            if FEATURE not in features:
                raise RuntimeError("Missing review support")
            path = output / f"profile-{i+1}.json"
            _save(path, json.dumps(fragment(layout, str(entry), binding.arguments()), indent=2))
            result.append(dict(session=ids[i], project=binding.project, config=str(path)))
        return result
    except BaseException:
        for sid in ids:
            with contextlib.suppress(Exception):
                owner._rpc("revoke", session=sid)
        raise


def main(argv=None):
    cli = argparse.ArgumentParser(description="Dos perfiles de lectura con propuestas al panel del propietario.")
    cli.add_argument("--format", choices=LAYOUTS, required=True)
    cli.add_argument("--space", required=True)
    cli.add_argument("--projects", nargs=2, required=True, metavar=("A", "B"))
    cli.add_argument("--folder-a", type=Path)
    cli.add_argument("--folder-b", type=Path)
    cli.add_argument("--output", type=Path, required=True, help="Carpeta privada nueva fuera de los proyectos")
    cli.add_argument("--ttl-seconds", type=int, default=1800)
    args = cli.parse_args(argv)
    try:
        from mcp.server.fastmcp import FastMCP  # Check the optional dependency before granting.
        entry = Path(sys.argv[0]).resolve(strict=True).with_name("synapsys-memory-connect")
        owner = PanelClient.default()
        records = pair(owner, entry, args.output, args.format, args.space, args.projects,
                       (args.folder_a, args.folder_b), args.ttl_seconds)
        print(json.dumps({"profiles": records, "ttl_seconds": args.ttl_seconds}, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError):
        cli.exit(2, "Comprueba el broker actualizado, el extra MCP, los proyectos y la carpeta de salida nueva.\n")


if __name__ == "__main__":
    raise SystemExit(main())
