"""Prepare the Linux broker user unit and its credential without starting a service."""

import argparse
import ctypes
import errno
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile

from .secureio import _sqlite_directory, canonical_path, read_private


_UNIT = "synapsys-memory-broker.service"


def _unit_contents(mode: str) -> bytes:
    prefix = Path(sys.prefix)
    broker = prefix / "bin/synapsys-memory-broker"
    if not broker.is_file() or not os.access(broker, os.X_OK):
        raise ValueError(f"No se encuentra el ejecutable del entorno: {broker}")
    path = str(broker)
    # systemd rejects control characters, quotes, backslashes and globs in argv[0].
    if not path.isprintable() or any(char in path for char in """'"\\*?[]"""):
        raise ValueError("La ruta del entorno contiene caracteres que systemd rechaza en ExecStart")
    template = (prefix / "share/synapsys-memory" / _UNIT).read_text(encoding="utf-8")
    executable = 'ExecStart="%h/.local/bin/synapsys-memory-broker"'
    if template.count(executable) != 1 or template.count(" serve --db ") != 1:
        raise ValueError("Plantilla de systemd incompatible con esta instalación")
    # Keep spaces within argv[0], disable dollar expansion and quote percent specifiers.
    unit = template.replace(executable, 'ExecStart=":' + path.replace("%", "%%") + '"')
    if mode == "owner-approved":
        unit = unit.replace(" serve --db ", " serve --cross-query-mode owner-approved --db ")
    return unit.encode("utf-8")


def _check_unit_paths(destination: Path) -> None:
    try:
        # Lists lookup paths offline, including distro and XDG paths, without D-Bus.
        paths = subprocess.check_output(["systemd-analyze", "--user", "unit-paths"], text=True)
    except FileNotFoundError:
        # Allow preparation on Linux before a user manager is installed.
        paths = "/etc/systemd/user\n/run/systemd/user\n/usr/local/lib/systemd/user\n/usr/lib/systemd/user"
    for line in paths.splitlines():
        candidate = Path(line) / _UNIT
        if candidate != destination and os.path.lexists(candidate):
            raise ValueError(f"Ya existe una unidad con este nombre: {candidate}")


def _publish(path: Path, data: bytes) -> None:
    # Linux RENAME_NOREPLACE publishes a complete file with one link, including
    # when the process is interrupted between publication and cleanup.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".synapsys-", delete=False) as staged:
        try:
            os.fchmod(staged.fileno(), 0o600)
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
            rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
            if rename is not None:
                # AT_FDCWD (-100), RENAME_NOREPLACE (1).
                if rename(-100, os.fsencode(staged.name), -100, os.fsencode(path), 1) == 0:
                    return
                error = ctypes.get_errno()
                if error not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
                    raise OSError(error, os.strerror(error), str(path))
            os.link(staged.name, path)
        finally:
            Path(staged.name).unlink(missing_ok=True)


def prepare(mode: str) -> Path:
    if sys.platform != "linux":
        raise ValueError("El servicio de usuario requiere Linux")
    if mode not in ("registered", "owner-approved"):
        raise ValueError("Modo de consulta desconocido")
    import fcntl
    from .broker_cli import read_admin_key_file

    unit = _unit_contents(mode)
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not config.is_absolute():
        raise ValueError("XDG_CONFIG_HOME debe ser una ruta absoluta")
    destination = canonical_path(config / "systemd/user" / _UNIT)
    key = canonical_path(config / "synapsys-memory/broker-admin.key")
    _check_unit_paths(destination)
    for directory in (destination.parent, key.parent):
        _sqlite_directory(directory, create=True)
        if directory.stat().st_uid != os.geteuid():
            raise ValueError(f"El directorio debe pertenecer al usuario actual: {directory}")
    if stat.S_IMODE(key.parent.stat().st_mode) & 0o077:
        raise ValueError(f"El directorio de la clave requiere permisos 0700: {key.parent}")

    lock = os.open(key.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            existing = read_private(destination, limit=65536, root_allowed=False)
        except FileNotFoundError:
            existing = None
        if existing is not None and existing != unit:
            raise ValueError(f"Ya existe una unidad diferente: {destination}")
        try:
            read_admin_key_file(key)
        except FileNotFoundError:
            _publish(key, (secrets.token_urlsafe(48) + "\n").encode("ascii"))
        if existing is None:
            _publish(destination, unit)
    finally:
        os.close(lock)
    return destination


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Preparar el servicio de usuario de SynapSyS-MemorY")
    parser.add_argument("--cross-query-mode", choices=("registered", "owner-approved"), default="registered")
    args = parser.parse_args(argv)
    try:
        destination = prepare(args.cross_query_mode)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"Unidad preparada: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
