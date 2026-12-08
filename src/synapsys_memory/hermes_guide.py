"""Manage the optional Memory instructions in an initialized local Hermes profile."""
import os
from pathlib import Path
import stat
from importlib import resources
from tempfile import NamedTemporaryFile

from .secureio import canonical_path


_START = b"<!-- synapsys-memory:project-guide:start -->"
_END = b"<!-- synapsys-memory:project-guide:end -->"


def _edit(content, enable):
    guide = resources.files("synapsys_memory").joinpath("integrations", "HERMES_PROJECT_GUIDE.md").read_bytes()
    block = b"\n\n" + _START + b"\n" + guide.rstrip(b"\n") + b"\n" + _END + b"\n"
    if _START in content or _END in content:
        if content.count(_START) == content.count(_END) == 1:
            for original in (block, block.replace(b"\n", b"\r\n")):
                if original in content:
                    return content if enable else content.replace(original, b"", 1)
        raise ValueError("El bloque de la guía está editado o incompleto. Revisa SOUL.md antes de continuar.")
    if not enable:
        return content
    if b"\r\n" in content and b"\n" not in content.replace(b"\r\n", b""):
        block = block.replace(b"\n", b"\r\n")
    return content + block


def set_profile_guide(profile, *, enable):
    """Apply one owner's choice. Return False for a repeated action."""
    try:
        import fcntl
    except ImportError as exc:
        raise ValueError("La integración de Hermes requiere Linux.") from exc

    profile = canonical_path(profile)
    if not profile.is_dir() or profile.stat().st_uid != os.geteuid():
        raise ValueError("Elige la carpeta de un perfil de Hermes de tu usuario.")
    soul = profile / "SOUL.md"
    directory = os.open(profile, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        try:
            fd = os.open("SOUL.md", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        except FileNotFoundError as exc:
            raise ValueError("Falta SOUL.md. Abre primero el perfil en Hermes y selecciona su carpeta.") from exc
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1:
                raise ValueError("SOUL.md debe ser un archivo normal del propietario con un único enlace.")
            original = stream.read()
        updated = _edit(original, enable)
        if updated == original:
            return False
        with NamedTemporaryFile(dir=profile, prefix=".synapsys-guide-", delete=False) as out:
            staging = Path(out.name)
            try:
                out.write(updated)
                out.flush()
                os.fchmod(out.fileno(), stat.S_IMODE(info.st_mode))
                os.fsync(out.fileno())
                current = soul.lstat()
                if not os.path.samestat(info, current) or current.st_ctime_ns != info.st_ctime_ns:
                    raise ValueError("SOUL.md cambió durante la operación. Vuelve a intentarlo.")
                os.replace(staging, soul)
                os.fsync(directory)
            finally:
                staging.unlink(missing_ok=True)
        return True
    finally:
        os.close(directory)
