"""Actuador Linux de solo lectura para H6, sin terminal ni intérprete.

La capa propietaria debe custodiar la Orden, mostrar argv, comprobar la
decisión y consumirla una sola vez. La huella comprueba la versión de
los datos y los argumentos. Por sí sola no acredita una aprobación.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import time

_PERMITIDOS = frozenset({
    ("/usr/bin/wc", "-l"),
    ("/usr/bin/wc", "-c"),
    ("/usr/bin/sha256sum",),
})
_NOMBRE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}\.(?:txt|md)", re.ASCII)
_MAX_ARCHIVO = 4096
_MAX_SALIDA = 256
_PLAZO = 3.0
_BWRAP = "/usr/bin/bwrap"
# Dependencias del coreutils instalado en el laboratorio x86-64.
_LIBS = ("/lib64/ld-linux-x86-64.so.2",) + tuple(
    "/lib/x86_64-linux-gnu/" + name for name in (
        "ld-linux-x86-64.so.2", "libsystemd.so.0", "libselinux.so.1",
        "libgcc_s.so.1", "libm.so.6", "libc.so.6", "libpcre2-8.so.0",
    )
)


@dataclass(frozen=True, slots=True)
class Orden:
    argv: tuple[str, ...]
    raiz: tuple[int, ...] = field(repr=False)
    archivo: tuple[int, ...] = field(repr=False)
    sha256: str = field(repr=False)
    _vinculo: str = field(repr=False)


def _exigir(ok):
    if not ok:
        raise PermissionError("Orden o versión de archivo no permitida")


def _huella(s):
    return (s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode, s.st_nlink,
            s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _directorio(root):
    _exigir(isinstance(root, Path) and root.anchor == "/" and len(root.parts) > 1
            and ".." not in root.parts and "\0" not in str(root))
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open("/", flags)
    try:
        for part in root.parts[1:]:
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _capturar(root, argv):
    _exigir(os.geteuid() != 0 and type(argv) is tuple and len(argv) in (2, 3)
            and all(type(arg) is str for arg in argv)
            and argv[:-1] in _PERMITIDOS and _NOMBRE.fullmatch(argv[-1]))
    name = argv[-1]
    try:
        directory = _directorio(root)
        try:
            base = os.fstat(directory)
            _exigir(base.st_uid == os.geteuid() and stat.S_IMODE(base.st_mode) == 0o700)
            target = os.stat(name, dir_fd=directory, follow_symlinks=False)
            _exigir(stat.S_ISREG(target.st_mode) and target.st_uid == os.geteuid()
                    and stat.S_IMODE(target.st_mode) == 0o600 and target.st_nlink == 1
                    and target.st_dev == base.st_dev and 0 <= target.st_size <= _MAX_ARCHIVO)
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
            file_fd = os.open(name, flags, dir_fd=directory)
            try:
                _exigir(_huella(os.fstat(file_fd)) == _huella(target))
                data = os.read(file_fd, _MAX_ARCHIVO + 1)
                _exigir(len(data) == target.st_size and _huella(os.fstat(file_fd)) == _huella(target))
            finally:
                os.close(file_fd)
            _exigir(_huella(os.stat(name, dir_fd=directory, follow_symlinks=False)) == _huella(target)
                    and _huella(os.fstat(directory)) == _huella(base))
        finally:
            os.close(directory)
    except (OSError, ValueError):
        raise PermissionError("Ruta, permisos o versión no válidos") from None
    digest = hashlib.sha256(data).hexdigest()
    vinculo = hashlib.sha256(os.fsencode(str(root)) + b"\0" + b"\0".join(
        arg.encode("ascii") for arg in argv)).hexdigest()
    return Orden(argv, _huella(base), _huella(target), digest, vinculo), data


def preparar(root: Path, argv: tuple[str, ...]) -> Orden:
    """Valida la orden y la versión local. No inicia ningún proceso."""
    return _capturar(root, argv)[0]


def _sistema(path):
    resolved = Path(path).resolve(strict=True)
    s = resolved.stat()
    if not (resolved.is_relative_to("/usr") and stat.S_ISREG(s.st_mode)
            and s.st_uid == 0 and not s.st_mode & 0o022):
        raise RuntimeError("Runtime local no admitido")
    return str(resolved)


def _invocar(orden, data):
    # La copia acotada entra por un descriptor. No se monta el proyecto,
    # su árbol padre, el directorio personal, /proc, /run ni /tmp.
    bwrap = _sistema(_BWRAP)
    cmd = [bwrap, "--unshare-all", "--unshare-user", "--disable-userns",
           "--cap-drop", "ALL", "--new-session", "--die-with-parent", "--clearenv",
           "--setenv", "LC_ALL", "C", "--perms", "0700", "--dir", "/proyecto"]
    for path in (orden.argv[0], *_LIBS):
        cmd.extend(["--ro-bind", _sistema(path), path])
    source, writer = os.pipe2(os.O_CLOEXEC)
    try:
        try:
            # Como máximo PIPE_BUF bytes en una tubería vacía de Linux.
            if os.write(writer, data) != len(data):
                raise RuntimeError("Copia de lectura incompleta")
        finally:
            os.close(writer)
        cmd.extend(["--perms", "0400", "--ro-bind-data", str(source),
                    "/proyecto/" + orden.argv[-1], "--remount-ro", "/",
                    "--chdir", "/proyecto", "--", *orden.argv])
        deadline = time.monotonic() + _PLAZO
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, cwd="/", env={"LC_ALL": "C"},
                                shell=False, close_fds=True, pass_fds=(source,))
    finally:
        os.close(source)
    raw = bytearray()
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
                raise RuntimeError("Plazo agotado")
            part = os.read(proc.stdout.fileno(), _MAX_SALIDA + 1 - len(raw))
            if not part:
                break
            raw.extend(part)
            if len(raw) > _MAX_SALIDA:
                raise RuntimeError("Salida excesiva")
        if proc.wait(timeout=max(0, deadline - time.monotonic())) != 0:
            raise RuntimeError("Ejecución aislada rechazada")
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=1)
        proc.stdout.close()
    return raw.decode("ascii")


def ejecutar(root: Path, orden: Orden) -> dict:
    """Ejecuta solo la copia exacta contrastada al volver a abrir el proyecto."""
    _exigir(type(orden) is Orden)
    actual, datos = _capturar(root, orden.argv)
    _exigir(actual == orden)
    try:
        texto = _invocar(actual, datos)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError("No se pudo completar la ejecución aislada") from None
    if actual.argv[0] == "/usr/bin/wc":
        valor = datos.count(b"\n") if actual.argv[1] == "-l" else len(datos)
        valido = texto.lstrip(" ") == f"{valor} {actual.argv[-1]}\n"
    else:
        valido = texto == f"{actual.sha256}  {actual.argv[-1]}\n"
    if not valido:
        raise RuntimeError("Salida inesperada")
    _exigir(preparar(root, actual.argv) == actual)
    return {"exit": 0, "stdout": texto}
