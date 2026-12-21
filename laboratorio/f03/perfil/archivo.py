"""Edición local de textos del laboratorio bajo el bloqueo exclusivo del controlador.

El controlador mantiene el consentimiento y la exclusión de escritores para el
proyecto. El filtro de secretos es preventivo, no sustituye los datos sintéticos.
"""
import ctypes
from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat


@dataclass(frozen=True, slots=True)
class Cambio:
    ruta: str
    antes: str = field(repr=False)
    nuevo: str = field(repr=False)
    huella: str = field(repr=False)


_DIR = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDONLY
_INVISIBLE = re.compile(r"[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164"
                        r"\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")
_SENSIBLE = re.compile(
    r"(?i)(?:\b(?:password|passwd|contrase[nñ]a|clave|secreto?|token|api[ _-]?key|"
    r"auth(?:orization)?|credenciales?|[a-z0-9_-]+[_-](?:key|token|secret|password))"
    r"[\s\"']*[:=]|\bbearer\s+\S+|-----BEGIN [^-]*PRIVATE KEY|"
    r"\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA)[a-z0-9_-]{6,}|"
    r"\b(?=[a-z0-9_+/=-]{32,})(?=[a-z0-9_+/=-]*[0-9])(?=[a-z0-9_+/=-]*[a-z])[a-z0-9_+/=-]+|://[^/\s:]+:[^/\s]+@)"
)


def _texto(valor: str) -> None:
    if (type(valor) is not str or len(valor) > 600 or _INVISIBLE.search(valor)
            or any(c != "\n" and not c.isprintable() for c in valor)
            or _SENSIBLE.search(valor)):
        raise ValueError("Texto fuera de los límites de la prueba")


def _nombre(ruta: str) -> list[str]:
    if type(ruta) is not str or not ruta.endswith((".txt", ".md")):
        raise ValueError("Se requiere una ruta de texto relativa")
    partes = ruta.split("/")
    if any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", p) for p in partes):
        raise ValueError("Ruta de laboratorio no válida")
    return partes


def _privado(datos, directorio=False):
    if (datos.st_uid != os.geteuid()
            or stat.S_IMODE(datos.st_mode) != (0o700 if directorio else 0o600)
            or (not directorio and (not stat.S_ISREG(datos.st_mode) or datos.st_nlink != 1))):
        raise PermissionError("Tipo, propiedad, modo o enlaces no admitidos")


@contextmanager
def _directorio(root: Path, ruta: str):
    partes = _nombre(ruta)
    if (not isinstance(root, Path) or root.anchor != "/" or len(root.parts) < 2
            or ".." in root.parts):
        raise ValueError("Raíz de proyecto no válida")
    identidades = []
    fd = os.open("/", _DIR)
    try:
        # Cada componente se abre desde el padre fijado, incluidos los de la raíz.
        for i, segmento in enumerate((*root.parts[1:], *partes[:-1]), start=1):
            padre, fd = fd, os.open(segmento, _DIR, dir_fd=fd)
            os.close(padre)
            info = os.fstat(fd)
            if i >= len(root.parts) - 1:
                _privado(info, directorio=True)
            identidades.append((info.st_dev, info.st_ino))
        yield fd, partes[-1], identidades
    finally:
        os.close(fd)


def _identidad(info):
    _privado(info)
    if info.st_size > 2400:
        raise ValueError("Texto demasiado largo")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _original(fd, nombre):
    def estado():
        return _identidad(os.stat(nombre, dir_fd=fd, follow_symlinks=False))

    identidad = estado()
    modo = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(nombre, modo, dir_fd=fd), "rb") as f:
        if _identidad(os.fstat(f.fileno())) != identidad:
            raise PermissionError("El archivo ha cambiado")
        datos = f.read(2401)
        if len(datos) != identidad[2] or estado() != identidad:
            raise PermissionError("El archivo ha cambiado durante la lectura")
    try:
        texto = datos.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("El archivo no contiene UTF-8 válido") from None
    _texto(texto)
    return texto, identidad


def leer(root: Path, ruta: str) -> str:
    """Lee exclusivamente un fichero de texto privado y ya existente."""
    with _directorio(root, ruta) as (fd, nombre, _):
        return _original(fd, nombre)[0]


def _vista(fd, nombre, directorios, ruta, nuevo):
    _texto(nuevo)
    antes, identidad = _original(fd, nombre)
    datos = json.dumps([directorios, identidad, ruta, antes, nuevo],
                       ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return Cambio(ruta, antes, nuevo, hashlib.sha256(datos).hexdigest())


def preparar(root: Path, ruta: str, nuevo: str) -> Cambio:
    """Obtiene el texto literal y vincula su identidad con la propuesta."""
    with _directorio(root, ruta) as datos:
        return _vista(*datos, ruta, nuevo)


def _intercambiar(fd, temporal, destino):
    # Linux RENAME_EXCHANGE exige ambos nombres presentes en el instante del
    # intercambio. Si el destino desaparece, no se crea ni se usa otra vía.
    libc = ctypes.CDLL(None, use_errno=True)
    intercambiar = libc.renameat2
    intercambiar.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                             ctypes.c_char_p, ctypes.c_uint]
    intercambiar.restype = ctypes.c_int
    if intercambiar(fd, os.fsencode(temporal), fd, os.fsencode(destino), 2) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def aplicar(root: Path, cambio: Cambio) -> None:
    """Aplica una propuesta ya aprobada. No reintentar tras un error de E/S."""
    if type(cambio) is not Cambio:
        raise TypeError("Se requiere un Cambio")
    with _directorio(root, cambio.ruta) as (fd, nombre, directorios):
        if _vista(fd, nombre, directorios, cambio.ruta, cambio.nuevo) != cambio:
            raise PermissionError("La vista previa ha caducado")
        temporal = ".h6-" + secrets.token_hex(16)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        salida = os.open(temporal, flags, 0o600, dir_fd=fd)
        try:
            with os.fdopen(salida, "wb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(cambio.nuevo.encode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
            if preparar(root, cambio.ruta, cambio.nuevo) != cambio:
                raise PermissionError("El original cambió antes de publicar")
            _intercambiar(fd, temporal, nombre)
        finally:
            os.unlink(temporal, dir_fd=fd)
        os.fsync(fd)
