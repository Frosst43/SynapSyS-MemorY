"""Administracion local del broker, sin modelos ni acceso a Internet."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import sys
import threading

from .broker import BrokerDaemon, admin_request
from .cross_query import CrossQueryPolicy
from .secureio import _sqlite_directory, canonical_path, read_private

_BASE = Path.home() / ".local" / "state" / "synapsys-memory"


def read_admin_key_file(path: Path) -> str:
    try:
        key = read_private(path, limit=4096).decode("utf-8").rstrip("\r\n")
    except UnicodeDecodeError as exc:
        raise ValueError("El archivo de clave administrativa debe ser texto UTF-8") from exc
    if len(key) < 48:
        raise ValueError("--admin-key-file debe contener al menos 48 caracteres")
    return key


def _cross_view(value: dict) -> dict:
    # ASCII JSON escapes *all* C0/C1, ESC, Unicode bidi controls and separators.
    # Preserve the exact query rather than normalizing/removing characters.
    view = {k: v for k, v in value.items() if k != "review_digest"}
    if "expires_at" in view:
        view["expires_at_utc"] = datetime.fromtimestamp(
            view["expires_at"], tz=timezone.utc).isoformat()
    return view


def _cross_command(args, key: str) -> int:
    action = args.command.replace("-", "_")
    if action == "cross_query_list":
        entries = admin_request(args.admin_socket, key, action)
        print(json.dumps([_cross_view(item) for item in entries], ensure_ascii=True, indent=2))
        return 0
    request_id = args.request_id
    if action == "cross_query_approve":
        # No --yes, pipe, chat confirmation or environment flag. The terminal
        # must be the owner's trusted terminal, inaccessible to the agent.
        if (not sys.stdin.isatty() or not sys.stdout.isatty()
                or not os.path.sameopenfile(sys.stdin.fileno(), sys.stdout.fileno())):
            raise PermissionError("La aprobacion requiere una misma terminal administrativa para leer y confirmar")
        review = admin_request(args.admin_socket, key, "cross_query_show", request_id=request_id)
        if review["state"] != "pending":
            raise PermissionError("La peticion ya no esta pendiente")
        multi = review.get("kind") == "multi"
        if multi:
            print("Consulta a varios destinos: el propietario elige que proyectos aportan recuerdos.")
        else:
            print("Origen (source_project) -> destino (recipient_project); consulta y limites exactos:")
        print(json.dumps(_cross_view(review), ensure_ascii=True, indent=2))
        if review.get("policy_mode") == "owner-approved":
            print("AVISO: esta consulta puede cruzar raices. Comprueba los proyectos elegidos.")
        print("Se entregan prefijos del cuerpo, incluso si solo coincide el titulo o una etiqueta.")
        print("AVISO: lo entregado puede permanecer en el chat receptor incluso tras revocar.")
        print("Una sola busqueda, sin ampliar permisos ni acceso a archivos.")
        extra = {}
        if multi:
            candidates = review.get("candidate_projects") or []
            if candidates:
                print("Proyectos candidatos del espacio: " + ", ".join(candidates))
            else:
                print("No hay proyectos candidatos en la base; puedes escribir un nombre valido.")
            try:
                chosen = input("Proyectos que aportaran recuerdos (nombres separados por coma): ")
            except (EOFError, KeyboardInterrupt):
                chosen = ""
            destinations = [part.strip() for part in chosen.split(",") if part.strip()]
            if not destinations:
                print("No aprobado; no se ha cambiado el estado.")
                return 1
            try:
                labels = input("Compartir la etiqueta del proyecto de origen? (s/N): ")
            except (EOFError, KeyboardInterrupt):
                labels = ""
            extra = {"destinations": destinations,
                     "show_origin_labels": labels.strip().lower() in ("s", "si", "y", "yes")}
        confirmation = "APPROVE " + review["request_id"]
        try:
            answer = input("Escribe exactamente " + confirmation + " para aprobar: ")
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer != confirmation:
            print("No aprobado; no se ha cambiado el estado.")
            return 1
        result = admin_request(args.admin_socket, key, action, request_id=request_id,
                               review_digest=review["review_digest"], **extra)
    else:
        result = admin_request(args.admin_socket, key, action, request_id=request_id)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


def _grant_to_file(socket, key, destination, opts):
    """Write a new owner-only credential without emitting it on stdout."""
    if not destination.is_absolute() or opts.get("peer_uid") not in (None, os.geteuid()):
        raise ValueError("El archivo requiere una ruta absoluta y el UID del propietario.")
    path = canonical_path(destination)
    _sqlite_directory(path.parent, create=False)
    directory = path.parent.stat()
    if directory.st_uid != os.geteuid() or directory.st_mode & 0o077:
        raise ValueError("Usa una carpeta privada del propietario (0700).")
    # Keep the original descriptor throughout. Refuse existing files before granting.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    info = os.fstat(fd)
    issued = False
    try:
        with os.fdopen(fd, "w", encoding="ascii") as output:
            result = admin_request(socket, key, "grant", **opts)
            issued = True
            output.write(result.pop("token") + "\n")
            output.flush()
            os.fsync(output.fileno())
        return result
    except BaseException:
        try:
            if issued:
                admin_request(socket, key, "revoke", session=opts["session"])
        finally:
            if path.exists() and os.path.samestat(info, path.lstat()):
                path.unlink()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="synapsys-memory-broker")
    parser.add_argument("--socket", type=Path, default=_BASE / "data.sock")
    parser.add_argument("--admin-socket", type=Path, default=_BASE / "admin.sock")
    parser.add_argument("--admin-key-file", type=Path, help="Archivo privado con la clave administrativa")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Servidor local propietario de SQLite")
    serve.add_argument("--db", type=Path, default=_BASE / "memory.sqlite3")
    serve.add_argument("--client-gid", type=int, default=None, help="GID autorizado para socket de datos")
    serve.add_argument("--cross-query-mode", choices=("registered", "owner-approved"),
                       default="registered", help="Pares registrados o cualquier proyecto del mismo espacio "
                       "con aprobacion individual, incluso entre raices")
    serve.add_argument("--cross-query-policy", type=Path,
                       help="Solo para registered: registro privado de raices y relaciones")
    sub.add_parser("cross-query-list", help="Peticiones pendientes y aprobadas sin consumir")
    for cmd in ("cross-query-approve", "cross-query-deny", "cross-query-cancel"):
        sub.add_parser(cmd).add_argument("request_id")
    link = sub.add_parser("review-link", help="Vincula dos sesiones de lectura para propuestas al panel")
    link.add_argument("--session", required=True)
    link.add_argument("--target-session", required=True)
    link.add_argument("--folder", help="Carpeta privada del destino para texto y recuento de líneas")
    sub.add_parser("review-unlink").add_argument("--session", required=True)
    for cmd in ("grant", "switch", "revoke", "sessions", "denials"):
        subp = sub.add_parser(cmd)
        if cmd == "grant":
            subp.add_argument("--token-file", type=Path,
                              help="Guarda el token en un archivo privado nuevo sin imprimirlo")
        if cmd in ("grant", "switch", "revoke"):
            subp.add_argument("--session", required=True)
        if cmd in ("grant", "switch"):
            subp.add_argument("--client", required=True)
            subp.add_argument("--space", required=True)
            subp.add_argument("--project", required=True)
            subp.add_argument("--rights", default="read",
                              help="read,write,create,update,delete; write implica create+update; "
                                   "delete exige write")
            subp.add_argument("--ttl-seconds", type=int, default=1800)
            subp.add_argument("--peer-uid", type=int, default=None, help="UID Linux del ejecutor autorizado")
        if cmd == "denials":
            subp.add_argument("--limit", type=int, default=50,
                              help="Máximo de eventos del rastro de denegaciones a mostrar")
    args = parser.parse_args(argv)
    if (args.command == "serve" and args.cross_query_mode == "owner-approved"
            and args.cross_query_policy is not None):
        parser.error("--cross-query-policy es incompatible con --cross-query-mode owner-approved")
    try:
        if args.admin_key_file is None:
            key = os.environ.get("SYMEM_ADMIN_KEY", "")
            if len(key) < 48:
                parser.error("SYMEM_ADMIN_KEY debe contener al menos 48 caracteres")
        else:
            key = read_admin_key_file(args.admin_key_file)

        if args.command == "serve":
            stopping = threading.Event()
            def end(_sig, _frame):
                stopping.set()
            signal.signal(signal.SIGINT, end)
            signal.signal(signal.SIGTERM, end)
            cross_policy = None
            if args.cross_query_mode == "owner-approved":
                cross_policy = CrossQueryPolicy.owner_approved()
            elif args.cross_query_policy is not None:
                cross_policy = CrossQueryPolicy.from_file(args.cross_query_policy)
            with BrokerDaemon(args.db, args.socket, args.admin_socket,
                              admin_key=key, client_gid=args.client_gid,
                              cross_query_policy=cross_policy) as broker:
                print("Broker local activo (no exponer sockets ni clave a agentes no confiables)", file=sys.stderr)
                if args.admin_key_file and args.client_gid is None:
                    from .admin_panel_client import PanelClient
                    from .general import maintain_service
                    owner = PanelClient(args.db, args.admin_socket, args.admin_key_file,
                                        data_socket=args.socket)
                    try:
                        maintain_service(owner, stopping, maintenance=broker.maintain_backups)
                    finally:
                        owner.close()
                else:
                    stopping.wait()
            return 0
        if args.command.startswith("cross-query-"):
            return _cross_command(args, key)
        opts = {}
        for key_name in ("session", "client", "space", "project", "rights", "ttl_seconds", "peer_uid", "limit"):
            if hasattr(args, key_name):
                opts[key_name] = getattr(args, key_name)
        if args.command == "review-link":
            opts["target_session"] = args.target_session
            if args.folder is not None:
                opts["folder"] = args.folder
        if args.command == "grant" and args.token_file is not None:
            result = _grant_to_file(args.admin_socket, key, args.token_file, opts)
        else:
            result = admin_request(args.admin_socket, key, args.command.replace("-", "_"), **opts)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, RuntimeError, PermissionError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
