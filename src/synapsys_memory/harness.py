"""Owner-side project bindings and per-connection MCP grants for DeepSeek Harness."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import stat
import subprocess
import sys
import tempfile

from .broker import admin_request
from .broker_cli import read_admin_key_file
from .policy import ConnectorPolicy
from .secureio import _sqlite_directory, canonical_path, read_private, strict_json_loads
from .store import _scope

DEFAULT_REGISTRY = Path.home() / ".synapsys-memory" / "harness" / "registry.json"
MAX_CONFIG = 256 * 1024


@contextmanager
def locked_registry(path, *, create=False):
    """Serialize enrollment, issuance and removal across owner processes."""
    import fcntl

    path = canonical_path(path)
    _sqlite_directory(path.parent, create=create)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise PermissionError("El registro de Harness exige un directorio privado del propietario")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield path, fd
    finally:
        os.close(fd)


def save(path, directory, data):
    raw = json.dumps(data, ensure_ascii=True, indent=2).encode() + b"\n"
    if len(raw) > MAX_CONFIG:
        raise ValueError("Registro de proyectos lleno")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        staging = Path(out.name)
        try:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
            os.replace(staging, path)
            os.fsync(directory)
        finally:
            staging.unlink(missing_ok=True)


def load(path):
    data = strict_json_loads(read_private(path, limit=MAX_CONFIG, root_allowed=False))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("projects"), dict):
        raise ValueError("Formato de registro de Harness desconocido")
    return data


def absolute(value):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("Se requiere una ruta absoluta")
    return str(canonical_path(path))


def workspace_identity(workspace):
    path = Path(absolute(workspace))
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("La carpeta de trabajo no es un directorio")
    return [info.st_dev, info.st_ino]


def binding_for(data, workspace):
    entry = data["projects"].get(workspace)
    if entry is not None and entry["directory"] != workspace_identity(workspace):
        raise PermissionError("La carpeta inscrita ha cambiado de identidad; revisa su inscripción")
    return entry


def client_id(path, workspace):
    data = os.fsencode(path) + b"\0" + os.fsencode(workspace)
    return "dsh-" + hashlib.sha256(data).hexdigest()[:24]


def admin(data, action, **kwargs):
    key = read_admin_key_file(Path(data["admin_key_file"]))
    return admin_request(data["admin_socket"], key, action, **kwargs)


def configure(args):
    with locked_registry(args.registry, create=args.command == "init") as (path, directory):
        if args.command == "init":
            if path.exists() or path.is_symlink():
                raise FileExistsError("El registro ya existe")
            data = {"version": 1, "socket": absolute(args.socket),
                    "admin_socket": absolute(args.admin_socket),
                    "admin_key_file": absolute(args.admin_key_file), "projects": {}}
            save(path, directory, data)
            return 0
        data = load(path)
        # Exact lexical match. Do not silently fold a symlink or descendant
        # supplied by another context into an approved workspace.
        workspace = args.workspace
        if not Path(workspace).is_absolute():
            raise ValueError("Se requiere una carpeta absoluta")
        if args.command == "probe":
            if binding_for(data, workspace):
                return 0
            resolved = Path(workspace).resolve(strict=True)
            if not resolved.is_dir():
                raise ValueError("La carpeta de trabajo no es un directorio")
            for root in map(Path, data["projects"]):
                if resolved == root or resolved.is_relative_to(root) or root.is_relative_to(resolved):
                    return 4
            return 3
        if args.command == "register":
            workspace = absolute(workspace)
            rights = ConnectorPolicy.from_values("harness", args.rights)
            if not rights.permits("read"):
                raise ValueError("Harness requiere al menos lectura")
            entry = {"directory": workspace_identity(workspace),
                     "space": _scope(args.space, "space"), "project": _scope(args.project, "project"),
                     "rights": ",".join(sorted(rights.rights))}
            previous = data["projects"].get(workspace)
            if previous is not None and previous != entry:
                raise ValueError("Retira primero la inscripción anterior para revocar sus sesiones")
            data["projects"][workspace] = entry
            save(path, directory, data)
            return 0
        if args.command == "unregister":
            # Remove first. If the broker is down, a retry still checks for
            # surviving grants and does not restore enrollment.
            if data["projects"].pop(workspace, None) is not None:
                save(path, directory, data)
            client = client_id(path, workspace)
            for session in admin(data, "sessions"):
                if session["client"] == client:
                    admin(data, "revoke", session=session["session"])
            return 0
        raise ValueError("Operación de registro desconocida")


def serve(args):
    with locked_registry(args.registry) as (path, _):
        data = load(path)
        entry = binding_for(data, args.workspace)
        if not entry:
            raise PermissionError("Proyecto sin inscripción en SynapSyS Memory")
        hint = hashlib.sha256(args.session.encode()).hexdigest()[:12]
        session = "harness-" + hint + "-" + secrets.token_hex(12)
        grant = admin(data, "grant", session=session, client=client_id(path, args.workspace),
                      space=entry["space"], project=entry["project"],
                      rights="read" if args.read_only else entry["rights"], ttl_seconds=86400)
    # Only the data capability goes into the stdio process. Pipe it on an
    # inherited descriptor instead of exposing it in argv, env or a token file.
    proc = None
    def stopping(signum, frame):
        raise SystemExit(128 + signum)
    try:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, stopping)
        read_fd, write_fd = os.pipe()
        try:
            with os.fdopen(write_fd, "wb") as channel:
                channel.write(grant.pop("token").encode("ascii"))
            proc = subprocess.Popen(
                [sys.executable, "-I", "-m", "synapsys_memory.harness", "_stdio",
                 data["socket"], str(read_fd)], pass_fds=(read_fd,),
                env={"PATH": os.defpath, "LANG": "C.UTF-8"}, cwd="/")
        finally:
            os.close(read_fd)
        return proc.wait()
    finally:
        try:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        finally:
            admin(data, "revoke", session=session)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="synapsys-memory-harness")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "register", "unregister", "probe", "serve"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
        if name == "init":
            for key in ("socket", "admin-socket", "admin-key-file"):
                cmd.add_argument("--" + key, required=True)
        else:
            cmd.add_argument("--workspace", required=True)
        if name == "register":
            cmd.add_argument("--space", required=True)
            cmd.add_argument("--project", required=True)
            cmd.add_argument("--rights", default="read")
        if name == "serve":
            cmd.add_argument("--read-only", action="store_true")
            cmd.add_argument("--session", default="stdio")
    child = commands.add_parser("_stdio", help=argparse.SUPPRESS)
    child.add_argument("socket")
    child.add_argument("token_fd", type=int)
    args = parser.parse_args(argv)
    try:
        if args.command == "_stdio":
            from .mcp_server import run_broker_stdio
            with os.fdopen(args.token_fd, "rb") as channel:
                token = channel.read(513).decode("ascii")
            run_broker_stdio(args.socket, token)
            return 0
        return serve(args) if args.command == "serve" else configure(args)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"SynapSyS Memory (Harness): {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
