"""Owner-side project bindings and per-connection MCP grants for DeepSeek Harness."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile

from .broker import admin_request
from .broker_cli import read_admin_key_file
from .policy import ConnectorPolicy
from .secureio import _sqlite_directory, canonical_path, read_private, reserve_private, strict_json_loads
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


# The signed host sends the original cwd and session. Only the owner can
# choose the destination of a late binding. Never trust a project from MCP.
SESSION_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}")


class UnavailableProject(PermissionError):
    """The chat had a project; do not offer a general-memory backend."""


def direct_chat_pin(registry, session, new_pin=None):
    """Read or atomically fix a direct chat's scope, under the owner registry lock."""
    if session is None:  # Legacy stdio callers have no durable chat identity.
        return None
    if not SESSION_ID.fullmatch(session):
        raise ValueError("Identificador de chat no válido")
    registry_tag = hashlib.sha256(os.fsencode(registry.name)).hexdigest()[:24]
    path = registry.parent / f"harness-chat-pins-{registry_tag}.sqlite3"
    if new_pin is None and not (path.exists() or path.is_symlink()):
        return None
    path = reserve_private(path)
    if new_pin is None and path.stat().st_size == 0:
        # A first writer could have stopped after reserving the file, before
        # committing its table. It cannot have issued any associated grant.
        return None
    uri = path.as_uri() + ("?mode=rw" if new_pin is not None else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        if new_pin is not None:
            db.execute("CREATE TABLE IF NOT EXISTS direct_chats (session TEXT PRIMARY KEY, pin BLOB NOT NULL)")
            db.execute("INSERT INTO direct_chats(session, pin) VALUES (?, ?) ON CONFLICT(session) DO NOTHING",
                       (session, new_pin))
        row = db.execute("SELECT pin FROM direct_chats WHERE session=?", (session,)).fetchone()
        return row[0] if row is not None else None


def project_for_chat(registry, data, workspace, session, *, pin_direct=False):
    link = data.get("chats", {}).get(session)
    if link is None:
        entry = binding_for(data, workspace)
        identity = None
        if entry is not None:
            binding = [workspace, entry["directory"], entry["space"], entry["project"]]
            identity = hashlib.sha256(json.dumps(binding, ensure_ascii=False).encode("utf-8")).digest()
        previous = direct_chat_pin(registry, session, identity if pin_direct else None)
        if previous is not None and previous != identity:
            raise UnavailableProject("El proyecto original del chat se ha retirado o ha cambiado")
        return workspace if entry is not None else None
    if not link["active"] or link["workspace"] != workspace:
        raise UnavailableProject("Vinculación de chat retirada o carpeta original distinta")
    if workspace_identity(workspace) != link["directory"]:
        raise UnavailableProject("La carpeta original del chat ha cambiado")
    target = link["project_workspace"]
    entry = binding_for(data, target)
    if entry is None or any(entry[k] != link[k] for k in ("space", "project")):
        raise UnavailableProject("La inscripción del proyecto vinculado ha cambiado")
    return target


def chat_hint(session):
    return hashlib.sha256(session.encode()).hexdigest()[:12]


def entry_digest(entry):
    raw = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def manage_chat(registry, session, workspace, target=None, *, expected_entry=None):
    """Owner-only attach or revoke. Keep the destination pinned across revocation."""
    if not isinstance(session, str) or not SESSION_ID.fullmatch(session):
        raise ValueError("Identificador de chat no válido")
    with locked_registry(registry) as (path, directory):
        data = load(path)
        chats = data.setdefault("chats", {})
        old = chats.get(session)
        if old is not None and old["workspace"] != workspace:
            raise ValueError("El identificador ya corresponde a otra carpeta original")
        if target is None:
            if old is None:
                raise ValueError("El chat no tiene una vinculación individual")
            old["active"] = False
            save(path, directory, data)
            client = client_id(path, old["project_workspace"])
            prefix = "harness-" + chat_hint(session) + "-"
            for grant in admin(data, "sessions"):
                if grant["client"] == client and grant["session"].startswith(prefix):
                    admin(data, "revoke", session=grant["session"])
            return
        if direct_chat_pin(path, session) is not None:
            raise ValueError("El historial del chat pertenece a su proyecto original")
        origin = Path(absolute(workspace))
        target = absolute(target)
        entry = binding_for(data, target)
        if entry is None:
            raise ValueError("Elige una carpeta ya inscrita en Memory")
        if expected_entry is not None and entry_digest(entry) != expected_entry:
            raise ValueError("La inscripción cambió. Vuelve a abrir el diálogo para revisar el proyecto y sus permisos.")
        if any(origin.is_relative_to(Path(root)) for root in data["projects"]):
            raise ValueError("La carpeta original ya pertenece a un proyecto inscrito")
        link = {"workspace": str(origin), "directory": workspace_identity(origin),
                "project_workspace": target, "space": entry["space"],
                "project": entry["project"], "active": True}
        if old is not None and dict(old, active=True) != link:
            raise ValueError("Este chat ya se vinculó a otro proyecto o cambió su carpeta original")
        chats[session] = link
        save(path, directory, data)


def client_id(path, workspace):
    data = os.fsencode(path) + b"\0" + os.fsencode(workspace)
    return "dsh-" + hashlib.sha256(data).hexdigest()[:24]


def admin(data, action, **kwargs):
    key = read_admin_key_file(Path(data["admin_key_file"]))
    return admin_request(data["admin_socket"], key, action, **kwargs)


def configure(args):
    if args.command in ("bind-chat", "unbind-chat"):
        manage_chat(args.registry, args.session, args.workspace, getattr(args, "project_workspace", None),
                    expected_entry=getattr(args, "expected_entry", None))
        return 0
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
            try:
                if project_for_chat(path, data, workspace, getattr(args, "session", None)):
                    return 0
            except UnavailableProject:
                return 4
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
            if any(link["active"] and Path(link["workspace"]).is_relative_to(Path(workspace))
                   for link in data.get("chats", {}).values()):
                raise ValueError("Retira la vinculación individual del chat antes de inscribir su carpeta")
            data["projects"][workspace] = entry
            save(path, directory, data)
            return 0
        if args.command == "unregister":
            # Remove first. If the broker is down, a retry still checks for
            # surviving grants and does not restore enrollment.
            if data["projects"].pop(workspace, None) is not None:
                for link in data.get("chats", {}).values():
                    if link["project_workspace"] == workspace:
                        link["active"] = False
                save(path, directory, data)
            client = client_id(path, workspace)
            for session in admin(data, "sessions"):
                if session["client"] == client:
                    admin(data, "revoke", session=session["session"])
            return 0
        raise ValueError("Operación de registro desconocida")


def local_overlay(model):
    """Use one chat-local provider inside the runtime_bridge network namespace."""
    from .runtime_bridge import LOOPBACK, RUNTIME_PORT, validate_model
    validate_model(model)
    provider = {
        "apiKeyEnv": "SM_LOCAL_PLACEHOLDER", "api": "openai-completions",
        "baseURL": f"http://{LOOPBACK}:{RUNTIME_PORT}/v1",
        "retryPolicy": {"mode": "normal", "maxRetries": 0},
        "models": [{"id": model, "name": model}],
    }
    return [
        {"id": "session-title-llm", "disabled": True},
        {"id": "agent-default-model", "config": {"provider": "memory-local", "model": model}},
        {"id": "llm-pi-ai", "config": {"providers": {"memory-local": provider}}},
    ]


@contextmanager
def chat_runtime(registry, workspace, session, port, model):
    """Lease a bridge for one new Harness chat. Never share it between chat IDs."""
    from .opencode_runtime import private_write
    from .runtime_bridge import RuntimeBridge
    if not isinstance(session, str) or not session.strip():
        raise ValueError("A chat identifier is required")
    with locked_registry(registry) as (path, _):
        data = load(path)
        target = project_for_chat(path, data, workspace, session, pin_direct=True)
        if target is None:
            raise UnavailableProject("Proyecto sin inscripción")
        entry = data["projects"][target]
        client = client_id(path, target)
        lease = "harness-" + chat_hint(session) + "-" + secrets.token_hex(12)
        grant = admin(data, "grant", session=lease, client=client, space=entry["space"],
                      project=entry["project"], rights="read", ttl_seconds=86400)
    try:
        with tempfile.TemporaryDirectory(prefix="sm-chat-") as tmp:
            token = Path(tmp) / "session.token"
            private_write(token, grant["token"])
            bridge = RuntimeBridge(Path(tmp) / "runtime.sock", port, model,
                                   binding=(data["socket"], token, client, entry["space"], entry["project"]))
            try:
                bridge.start()
                yield bridge
            finally:
                bridge.close()
    finally:
        admin(data, "revoke", session=lease)


def local_command(bridge, node, app, directory, prompt):
    """Build a fresh isolated Harness request. Only the runtime socket crosses over."""
    from .opencode_runtime import native_binary, private_write
    from .runtime_bridge import SANDBOX_SOCKET
    from .sandbox import ProjectSandbox, _trusted_bwrap, build_command
    if not prompt.strip() or prompt.startswith("-") or "\x00" in prompt:
        raise ValueError("Invalid user text")
    node = native_binary(node)
    app = app.resolve(strict=True)
    package = app / "node_modules/@deepseek-ai/dsh/lib/bin.js"
    if not package.is_file() or not package.resolve().is_relative_to(app):
        raise ValueError("Missing Harness runtime")
    for path in (app, package):
        info = path.stat()
        if info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o022:
            raise PermissionError("Untrusted Harness runtime")
    blank = directory / "blank"
    blank.mkdir(mode=0o700)
    overlay = local_overlay(bridge.model)
    overlay += [{"id": "tool-" + tool, "disabled": True} for tool in (
        "bash", "pwsh", "jobs", "working-directory", "fs-search", "fs", "agent-team",
        "subagent", "subagent-control", "subagent-fork", "workflow", "todo", "goal", "web")]
    private_write(directory / "overlay", json.dumps(overlay))
    private_write(directory / "prompt", prompt)
    private_write(directory / "passwd",
                  f"local:x:{os.geteuid()}:{os.getegid()}:Local:/run/home:/bin/false\n")
    private_write(directory / "group", f"local:x:{os.getegid()}:\n")
    private_write(directory / "hosts", "127.0.0.1 localhost\n")
    # Keep the query out of host process arguments. Guest argv is built inside Bubblewrap.
    argv = build_command(ProjectSandbox("blank", blank, True), [
        "/usr/bin/python3", "-IB", "-c",
        "import sys;sys.path.insert(0,'/opt/src');"
        "from synapsys_memory.runtime_bridge import main;"
        "sys.argv.append(open('/opt/prompt', encoding='utf8').read());sys.exit(main())",
        "client", "--", "/opt/node", "/opt/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js",
        "headless", "--patch", "/opt/overlay.yml", "--json", "--permission-mode",
        "read-only", "--approval-policy", "never",
    ], bwrap=_trusted_bwrap())
    mounts = ["--cap-drop", "ALL"]
    for name in ("home", "xdg", "dsh"):
        mounts.extend(["--perms", "0700", "--dir", "/run/" + name])
    for src, dst in (
        (bridge.path, SANDBOX_SOCKET), (node, "/opt/node"), (app, "/opt/dsh"),
        (Path(__file__).parent, "/opt/src/synapsys_memory"),
        (directory / "prompt", "/opt/prompt"), (directory / "overlay", "/opt/overlay.yml"),
        (directory / "passwd", "/etc/passwd"), (directory / "group", "/etc/group"),
        (directory / "hosts", "/etc/hosts"),
    ):
        mounts.extend(["--ro-bind", str(src), dst])
    for key, value in {
        "HOME": "/run/home", "USER": "local", "DSH_HOME": "/run/dsh",
        "DSH_TELEMETRY_DISABLED": "1", "SM_LOCAL_PLACEHOLDER": "local",
        "XDG_RUNTIME_DIR": "/run/xdg", "XDG_DATA_HOME": "/tmp/data",
        "XDG_STATE_HOME": "/tmp/state", "NO_COLOR": "1", "TERM": "dumb",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "NODE_OPTIONS": "--max-old-space-size=448",
    }.items():
        mounts.extend(["--setenv", key, value])
    split = argv.index("--")
    return [*argv[:split], *mounts, "--remount-ro", "/", *argv[split:]]


def serve(args):
    with locked_registry(args.registry) as (path, _):
        data = load(path)
        workspace = project_for_chat(path, data, args.workspace, args.session, pin_direct=True)
        if workspace is None:
            raise PermissionError("Proyecto sin inscripción en SynapSyS Memory")
        entry = data["projects"][workspace]
        hint = chat_hint(args.session or "stdio")
        session = "harness-" + hint + "-" + secrets.token_hex(12)
        grant = admin(data, "grant", session=session, client=client_id(path, workspace),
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
    for name in ("init", "register", "unregister", "probe", "serve", "local-chat", "bind-chat", "unbind-chat"):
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
        if name in ("bind-chat", "unbind-chat"):
            cmd.add_argument("--session", required=True)
        if name == "bind-chat":
            cmd.add_argument("--project-workspace", required=True)
            cmd.add_argument("--expected-entry", help=argparse.SUPPRESS)
        if name == "local-chat":
            cmd.add_argument("--session", required=True)
            cmd.add_argument("--node", type=Path, required=True)
            cmd.add_argument("--app", type=Path, required=True)
            cmd.add_argument("--port", type=int, required=True)
            cmd.add_argument("--model", required=True)
        if name == "probe":
            cmd.add_argument("--session")
        if name == "serve":
            cmd.add_argument("--read-only", action="store_true")
            cmd.add_argument("--session")
    child = commands.add_parser("_stdio", help=argparse.SUPPRESS)
    child.add_argument("socket")
    child.add_argument("token_fd", type=int)
    args = parser.parse_args(argv)
    try:
        if args.command == "local-chat":
            prompt = sys.stdin.read(65537)
            if len(prompt) > 65536:
                raise ValueError("Mensaje demasiado largo")
            with chat_runtime(args.registry, args.workspace, args.session, args.port, args.model) as bridge:
                with tempfile.TemporaryDirectory(prefix="sm-local-") as directory:
                    command = local_command(bridge, args.node, args.app, Path(directory), prompt)
                    return subprocess.call(command, stdin=subprocess.DEVNULL, env={"PATH": os.defpath})
        if args.command == "_stdio":
            from .mcp_server import run_broker_stdio
            with os.fdopen(args.token_fd, "rb") as channel:
                token = channel.read(513).decode("ascii")
            run_broker_stdio(args.socket, token)
            return 0
        return serve(args) if args.command == "serve" else configure(args)
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error) as error:
        print(f"SynapSyS Memory (Harness): {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
