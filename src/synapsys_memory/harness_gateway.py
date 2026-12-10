"""Unix transport for Harness. Only the owner service can reach the registry and broker."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import closing, contextmanager, suppress
import hmac
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import sqlite3
import stat
import sys
import time

from .broker import MAX_MESSAGE, _peer_uid
from .secureio import _sqlite_directory, canonical_path, read_private, reserve_private, strict_json_loads

MAX_CONNECTIONS = 16
MAX_HANDSHAKES = 16
MAX_HEADER = 8192
MAX_MCP_LINE = 2 * MAX_MESSAGE
HANDSHAKE_SECONDS = 5
IO_SECONDS = 15
SESSION_SECONDS = 86400
PROOF_WINDOW = 45
MAX_NONCES = 8192
_PROOF = re.compile(r"([1-9][0-9]{0,10})\.([0-9a-f]{32})\.([0-9a-f]{64})")


def decode_header(raw):
    data = strict_json_loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Invalid request")
    op = data.get("op")
    fields = {"op", "workspace", "proof"}
    if op == "serve" or (op == "probe" and "session" in data):
        fields.add("session")
        if not isinstance(data.get("session"), str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}", data["session"]):
            raise ValueError("Invalid session")
        if op == "serve":
            fields.add("read_only")
            if type(data.get("read_only")) is not bool:
                raise ValueError("Invalid session")
    elif op != "probe":
        raise ValueError("Unsupported operation")
    path = data.get("workspace")
    if (set(data) != fields or not isinstance(path, str) or not path.startswith("/")
            or len(os.fsencode(path)) > 4096 or any(ord(char) < 32 for char in path)):
        raise ValueError("Invalid workspace or fields")
    if not isinstance(data.get("proof"), str) or not _PROOF.fullmatch(data["proof"]):
        raise ValueError("Invalid host proof")
    return data


def consume_proof(data, key, nonces):
    match = _PROOF.fullmatch(data["proof"])
    stamp, nonce, signature = match.groups()
    now = int(time.time())
    if abs(now - int(stamp)) > PROOF_WINDOW:
        return False
    signed = "\0".join((data["op"], data["workspace"], data.get("session", ""),
                        "1" if data.get("read_only") else "0", stamp, nonce)).encode("utf-8")
    if not hmac.compare_digest(signature, hmac.digest(key, signed, "sha256").hex()):
        return False
    # An immediate transaction serializes use across service restarts or
    # overlapping owner processes. Never discard an unexpired nonce to admit another.
    with nonces:
        nonces.execute("BEGIN IMMEDIATE")
        nonces.execute("DELETE FROM used_nonces WHERE expires < ?", (now,))
        if nonces.execute("SELECT COUNT(*) FROM used_nonces").fetchone()[0] >= MAX_NONCES:
            return False
        inserted = nonces.execute("INSERT OR IGNORE INTO used_nonces VALUES (?, ?)",
                                  (bytes.fromhex(nonce), int(stamp) + PROOF_WINDOW))
        return inserted.rowcount == 1


async def read_header(reader):
    async with asyncio.timeout(HANDSHAKE_SECONDS):
        size = int.from_bytes(await reader.readexactly(2), "big")
        if not 0 < size <= MAX_HEADER:
            raise ValueError("Invalid frame")
        return decode_header(await reader.readexactly(size))


async def stop_process(proc):
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 6)
        except TimeoutError:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()


async def write_chunk(writer, chunk):
    writer.write(chunk)
    await asyncio.wait_for(writer.drain(), IO_SECONDS)


async def forward_requests(source, target):
    # MCP stdio uses one JSON message per line. Limit incomplete frames
    # without imposing an interactive idle timeout between valid messages.
    while first := await source.read(1):
        rest = b"" if first == b"\n" else await asyncio.wait_for(source.readuntil(b"\n"), IO_SECONDS)
        if len(rest) + 1 > MAX_MCP_LINE:
            raise ValueError("MCP request too large")
        await write_chunk(target, first + rest)
    target.close()


async def forward_output(source, target):
    while chunk := await source.read(32768):
        await write_chunk(target, chunk)


def broker_socket_stamp(config):
    info = os.stat(config["admin_socket"])
    return info.st_dev, info.st_ino, info.st_ctime_ns


async def broker_instance(config):
    from .harness import admin
    try:
        capabilities = await asyncio.to_thread(admin, config, "capabilities")
    except ValueError:
        # Older brokers may support granting sessions but not this operation.
        return None
    return capabilities.get("instance")


async def wait_for_broker_restart(config, stamp, instance):
    # A broker restart invalidates its grants without closing the stdio pipes.
    # Wait until the replacement broker responds before triggering Harness's
    # native reconnect. Revoking a grant on the same broker stays effective.
    while True:
        await asyncio.sleep(1)
        try:
            current = broker_socket_stamp(config)
            if current != stamp:
                if await broker_instance(config) != instance:
                    return
                stamp = current
        except (OSError, RuntimeError, ValueError):
            continue


async def bridge_mcp(reader, writer, proc, config, stamp, instance):
    incoming = asyncio.create_task(forward_requests(reader, proc.stdin))
    outgoing = asyncio.create_task(forward_output(proc.stdout, writer))
    tasks = [incoming, outgoing]
    if instance is not None:
        tasks.append(asyncio.create_task(wait_for_broker_restart(config, stamp, instance)))
    try:
        async with asyncio.timeout(SESSION_SECONDS):
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            if done == {incoming}:
                # Honor half-close: deliver any final MCP response on stdout.
                await asyncio.wait_for(outgoing, IO_SECONDS)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def start_adapter(registry, op, workspace, *extra):
    return await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-m", "synapsys_memory.harness", op,
        "--registry", str(registry), "--workspace", workspace, *extra,
        stdin=asyncio.subprocess.PIPE if op == "serve" else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if op == "serve" else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL, cwd="/", env={"PATH": os.defpath, "LANG": "C.UTF-8"})


async def connection(reader, writer, registry, key, nonces, config, streams):
    acknowledged = False
    proc = None
    try:
        if _peer_uid(writer.get_extra_info("socket")) != os.geteuid():
            return
        data = await read_header(reader)
        if not consume_proof(data, key, nonces):
            raise PermissionError("Invalid host proof")
        if data["op"] == "serve":
            if len(streams) >= MAX_CONNECTIONS:
                raise RuntimeError("Harness MCP connection limit reached")
            streams.add(asyncio.current_task())
        session_args = ["--session", data["session"]] if "session" in data else []
        proc = await start_adapter(registry, "probe", data["workspace"], *session_args)
        status = await asyncio.wait_for(proc.wait(), HANDSHAKE_SECONDS)
        if status != 0 or data["op"] == "probe":
            await write_chunk(writer, bytes([status if status in (0, 3, 4) else 2]))
            return
        extra = ["--session", data["session"]]
        if data["read_only"]:
            extra.append("--read-only")
        stamp = broker_socket_stamp(config)
        instance = await broker_instance(config)
        proc = await start_adapter(registry, "serve", data["workspace"], *extra)
        await write_chunk(writer, b"\x00")
        acknowledged = True
        await bridge_mcp(reader, writer, proc, config, stamp, instance)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, asyncio.IncompleteReadError,
            asyncio.LimitOverrunError):
        if not acknowledged:
            with suppress(OSError):
                writer.write(b"\x02")
    finally:
        try:
            if proc is not None:
                await stop_process(proc)
        finally:
            streams.discard(asyncio.current_task())
            writer.close()


@contextmanager
def listener(path):
    import fcntl
    path = canonical_path(path)
    _sqlite_directory(path.parent, create=True)
    parent = path.parent.stat()
    if parent.st_uid != os.geteuid() or stat.S_IMODE(parent.st_mode) != 0o700:
        raise PermissionError("El puente necesita un directorio dedicado del propietario con modo 0700")
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            old = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISSOCK(old.st_mode) or old.st_uid != os.geteuid():
                raise PermissionError("La ruta del puente está ocupada")
            with socket.socket(socket.AF_UNIX) as check:
                check.settimeout(1)
                try:
                    check.connect(str(path))
                except ConnectionRefusedError:
                    path.unlink()
                else:
                    raise FileExistsError("Ya hay un proceso en ese socket")
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(path))
            created = path.lstat()
            try:
                path.chmod(0o600)
                sock.listen(MAX_CONNECTIONS)
                sock.setblocking(False)
                yield sock
            finally:
                with suppress(FileNotFoundError):
                    if os.path.samestat(created, path.lstat()):
                        path.unlink()
    finally:
        os.close(fd)


async def gateway(registry, path, host_key_file):
    from . import harness
    with harness.locked_registry(registry) as (registry, _):
        config = harness.load(registry)
    exposed = canonical_path(path).parent
    host_key_file = canonical_path(host_key_file)
    for private in (registry, config["socket"], config["admin_socket"], config["admin_key_file"], host_key_file):
        if Path(private).is_relative_to(exposed):
            raise ValueError("El directorio del puente debe estar separado de los recursos del broker")
    key = read_private(host_key_file, limit=32, root_allowed=False)
    if len(key) != 32 or host_key_file.samefile(config["admin_key_file"]):
        raise ValueError("Se requiere una clave de firma privada de 32 bytes independiente del broker")
    tasks = set()
    streams = set()
    def accept(reader, writer):
        # A long-lived chat must not consume the short-lived slots used to
        # classify a different workspace or reject a full MCP connection.
        if len(tasks) - len(streams) >= MAX_HANDSHAKES:
            writer.close()
            return
        task = asyncio.create_task(connection(reader, writer, registry, key, nonces, config, streams))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    nonce_path = reserve_private(registry.parent / "harness-used-proofs.sqlite3")
    with closing(sqlite3.connect(nonce_path, timeout=0.25)) as nonces, listener(path) as sock:
        nonces.execute("CREATE TABLE IF NOT EXISTS used_nonces (nonce BLOB PRIMARY KEY, expires INTEGER NOT NULL)")
        nonces.execute("CREATE INDEX IF NOT EXISTS used_nonces_expiry ON used_nonces(expires)")
        async with await asyncio.start_unix_server(accept, sock=sock, limit=MAX_MCP_LINE):
            await stop.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def gateway_main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--registry", required=True, type=Path)
    p.add_argument("--socket", required=True, type=Path)
    p.add_argument("--host-key-file", required=True, type=Path)
    args = p.parse_args(argv)
    try:
        asyncio.run(gateway(args.registry, args.socket, args.host_key_file))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print(f"No se pudo iniciar el puente de Harness: {exc}", file=sys.stderr)
        return 2
    return 0


def initial_mcp_input(fd):
    """Answer only the SDK's disposable protocol probe locally, preserving the real grant."""
    data = bytearray()
    deadline = time.monotonic() + IO_SECONDS
    while b"\n" not in data:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise TimeoutError("MCP startup timed out")
        chunk = os.read(fd, min(32768, MAX_MCP_LINE - len(data)))
        if not chunk:
            raise ValueError("Incomplete MCP initialization")
        data.extend(chunk)
    header = strict_json_loads(data.partition(b"\n")[0])
    if not isinstance(header, dict) or header.get("jsonrpc") != "2.0":
        raise ValueError("Invalid MCP initialization")
    if header.get("method") == "server/discover":
        id_ = header.get("id")
        if (set(header) - {"id", "jsonrpc", "method", "params"}
                or type(id_) not in (str, int) or len(str(id_)) > 128):
            raise ValueError("Invalid MCP discovery")
        print(json.dumps({"jsonrpc": "2.0", "id": id_,
                          "error": {"code": -32601, "message": "Method not found"}}), flush=True)
        return None
    if header.get("method") != "initialize":
        raise ValueError("Expected MCP initialize")
    return data


def client(args):
    initial = None
    if args.op == "serve":
        initial = initial_mcp_input(sys.stdin.fileno())
        if initial is None:
            return 0
    path = canonical_path(args.registry)
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise PermissionError("El socket no pertenece al propietario")
    data = {"op": args.op, "workspace": args.workspace,
            "proof": os.environ.get("SYMEM_HARNESS_PROOF", "")}
    if args.session is not None:
        data["session"] = args.session
    if args.op == "serve":
        data["read_only"] = args.read_only
    raw = json.dumps(data, ensure_ascii=False).encode()
    if len(raw) > MAX_HEADER:
        raise ValueError("Cabecera demasiado larga")
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(HANDSHAKE_SECONDS + 2)
        sock.connect(str(path))
        if _peer_uid(sock) != os.geteuid():
            raise PermissionError("UID del puente inesperado")
        sock.sendall(len(raw).to_bytes(2, "big") + raw)
        status = sock.recv(1)
        if status != b"\x00" or args.op == "probe":
            return status[0] if status in (b"\x00", b"\x03", b"\x04") else 2
        sock.settimeout(IO_SECONDS)
        sock.sendall(initial)
        inputs = [sock, sys.stdin.fileno()]
        while True:
            readable, _, _ = select.select(inputs, [], [])
            if sock in readable:
                chunk = sock.recv(32768)
                if not chunk:
                    return 0
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
            if sys.stdin.fileno() in readable:
                chunk = os.read(sys.stdin.fileno(), 32768)
                if chunk:
                    sock.sendall(chunk)
                else:
                    sock.shutdown(socket.SHUT_WR)
                    inputs.remove(sys.stdin.fileno())


def client_main(argv=None):
    p = argparse.ArgumentParser(description="Adaptador stdio del puente de Memory")
    commands = p.add_subparsers(dest="op", required=True)
    for op in ("probe", "serve"):
        sub = commands.add_parser(op)
        sub.add_argument("--registry", required=True, type=Path, help="Socket del puente")
        sub.add_argument("--workspace", required=True)
        sub.add_argument("--session", default="stdio" if op == "serve" else None)
        if op == "serve":
            sub.add_argument("--read-only", action="store_true")
    try:
        return client(p.parse_args(argv))
    except (OSError, ValueError, RecursionError):
        print("El puente de Memory no está disponible para esta consulta.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(gateway_main())
