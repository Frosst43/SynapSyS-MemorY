"""Linux desktop lifecycle. No package hooks run in personal directories."""
from contextlib import contextmanager, closing
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

from . import __version__
from .admin_reader import _source_files
from .backups import Backups
from .install_user_service import _UNIT, _unit_contents, _publish
from .secureio import canonical_path, read_private
from .store import SCHEMA_VERSION

BUILD = __version__ + "-2"
DEB_VERSION = BUILD.replace("rc", "~rc")
PACKAGE = "synapsys-memory"


class MaintenanceError(RuntimeError):
    pass


def _output(*args):
    return subprocess.check_output(args, text=True, timeout=15, stderr=subprocess.DEVNULL).strip()


def installed():
    if (os.geteuid() == 0 or Path(sys.argv[0]).resolve() != Path("/usr/bin/synapsys-memory-panel")
            or Path(__file__).resolve().parent != Path("/usr/lib/python3/dist-packages/synapsys_memory")):
        return False
    return _output("/usr/bin/dpkg-query", "-W", "-f=${Status} ${Version}", PACKAGE) == (
        "install ok installed " + DEB_VERSION)


def candidate(path):
    path = Path(path).absolute()
    if not path.is_file() or path.suffix != ".deb" or path.is_symlink():
        raise MaintenanceError("Selecciona un archivo .deb local de Memory.")
    fields = _output("/usr/bin/dpkg-deb", "--show",
                     "--showformat=${Package} ${Architecture} ${Version}", str(path)).split()
    if len(fields) != 3 or fields[:2] != [PACKAGE, "all"] or not re.fullmatch(r"[0-9][0-9a-z.~+:-]*", fields[2]):
        raise MaintenanceError("Este paquete no corresponde a SynapSyS-MemorY.")
    if subprocess.run(["/usr/bin/dpkg", "--compare-versions", fields[2], "gt", DEB_VERSION],
                      timeout=5).returncode:
        raise MaintenanceError("Elige una versión más reciente de Memory.")
    return fields[2]


def _marker(client):
    return canonical_path(client.admin_key_file.with_name("reactivate"))


def _unit(client):
    return canonical_path(client.admin_key_file.parent.parent / "systemd/user" / _UNIT)


def _mode(client):
    unit = read_private(_unit(client), limit=65536, root_allowed=False)
    for mode in ("registered", "owner-approved"):
        if unit == _unit_contents(mode):
            return mode
    raise MaintenanceError("El servicio está personalizado. Se conserva sin modificar.")


def reactivation(client):
    flag = _marker(client)
    if not flag.exists():
        return None
    data = read_private(flag, limit=128, root_allowed=False)
    if data not in (b"enabled", b"disabled"):
        raise MaintenanceError("Revisa la configuración de inicio antes de reactivar Memory.")
    return _mode(client), data == b"enabled"


def _protect(client):
    # The older service may not support snapshot RPC. Read a consistent SQLite
    # transaction without opening MemoryStore, which would migrate the live DB.
    path = canonical_path(client.db_path)
    if not _source_files(path):
        raise MaintenanceError("No se encontró la base anterior. No se creará una base vacía.")
    copies = Backups(path)
    copies._private(create=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as con:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        if (con.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
                or con.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"):
            raise MaintenanceError("Base incompatible o dañada. Se conserva sin modificar.")
        count = con.execute("SELECT count(*) FROM memories").fetchone()[0]
        name = copies._copy(con, "install")
    if copies.run("verify", name=name)["count"] != count:
        raise MaintenanceError("No se pudo verificar la copia de instalación.")
    copies._trim("install", name)
    return count


def _service(action):
    subprocess.run(["/usr/bin/systemctl", "--user", action, _UNIT],
                   check=True, capture_output=True, timeout=45)


def _check_service(client):
    _mode(client)
    def prop(name):
        return _output("/usr/bin/systemctl", "--user", "show", _UNIT, "-p", name, "--value")
    if (prop("FragmentPath") != str(_unit(client)) or prop("DropInPaths")
            or prop("NeedDaemonReload") != "no" or prop("UnitFileState") not in ("enabled", "disabled")):
        raise MaintenanceError("La unidad de usuario no coincide con la instalación de Memory.")
    return prop("UnitFileState") == "enabled"


def _remove_package():
    # Fixed binary and package. Never accept a command, package name or path from
    # the caller. The system's policy agent handles authentication, not Memory.
    result = subprocess.run(["/usr/bin/pkexec", "/usr/bin/dpkg", "--remove", PACKAGE],
                            stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode:
        raise MaintenanceError("El sistema no completó la desinstalación. Revisa el gestor de aplicaciones.")


@contextmanager
def _disconnected(client):
    from .general import _locked
    from .desktop_links import location
    with _locked(client, create=True) as general:
        projects = location(client)
        fd = os.open(projects, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_NB | fcntl.LOCK_EX)
            for root in (general, projects):
                if any(re.fullmatch(r"[a-f0-9]{32}", row.name) for row in root.iterdir()):
                    raise MaintenanceError("Apaga los perfiles en Conexiones y retira los vínculos "
                                           "de Por proyecto antes de desinstalar.")
            yield
        finally:
            os.close(fd)


def _remove(client, enabled, running):
    flag = _marker(client)
    with _disconnected(client):
        if running and client._rpc("sessions"):
            raise MaintenanceError("Cierra las sesiones de Memory antes de desinstalar.")
        _publish(flag, b"enabled" if enabled else b"disabled")
        try:
            if running:
                _service("stop")
            if enabled:
                _service("disable")
            count = _protect(client)
            _remove_package()
        except BaseException:
            if enabled:
                _service("enable")
            if running:
                _service("start")
            flag.unlink()
            raise
        return count


def manage(client, action, path=None):
    if not installed():
        raise MaintenanceError("Abre el panel del paquete Debian instalado y actualizado.")
    if action == "prepare":
        version = candidate(path)
        return dict(count=_protect(client), version=version)
    if action not in ("restart", "remove"):
        raise MaintenanceError("Acción no disponible.")
    enabled = _check_service(client)
    mode = client.refresh()
    if mode not in ("online", "offline"):
        raise MaintenanceError("No se pudo verificar el servicio de Memory.")
    if action == "remove":
        return dict(count=_remove(client, enabled, mode == "online"))
    count = _protect(client)
    _service("restart")
    from time import monotonic, sleep
    end = monotonic() + 12
    while monotonic() < end:
        if client._try_online() and client._rpc("capabilities").get("desktop_build") == BUILD:
            return dict(count=count)
        sleep(0.15)
    raise MaintenanceError("El servicio no confirmó la versión nueva. La copia sigue disponible.")
