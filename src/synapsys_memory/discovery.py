"""Bounded local detection. No shell, process inspection, plugin imports or recursive search."""
from itertools import islice
import os
from pathlib import Path
import stat

from .desktop_links import config_path, layout_is_ambiguous
from .portable import fragment
from .profile_edit import ProfileError, read, insert, jsonc, digest
from .secureio import canonical_path, strict_json_loads


def _real_dir(path):
    try:
        return (path.is_absolute() and str(path).isprintable() and path != Path("/")
                and canonical_path(path) == path and path.is_dir() and path.stat().st_uid == os.geteuid())
    except (OSError, RuntimeError, ValueError):
        return False


def _profiles(root):
    folder = root / "profiles"
    if _real_dir(folder):
        with os.scandir(folder) as entries:
            names = [entry.name for entry in islice(entries, 128)
                     if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False)]
        for name in sorted(names, key=lambda x: (x != "web", x.casefold())):
            path = folder / name
            if _real_dir(path):
                yield path


def candidates(home, env):
    """Match actual client lookup paths. A Harness home patch affects all profiles."""
    def root(name, fallback):
        return Path(env.get(name) or fallback)

    harness = root("DSH_HOME", home / ".dsh")
    roots = [harness]
    if not env.get("DSH_HOME"):
        roots += [home / "IA/deepseek-harness/state", home / "deepseek-harness/state",
                  home / ".local/share/deepseek-harness/state"]
    for folder in roots:
        if not _real_dir(folder):
            continue
        profiles = list(_profiles(folder))
        patch = config_path(folder, "harness")
        if not profiles:
            yield "harness", "Todos los perfiles", folder
        # A global Memory entry must not be duplicated in an underlying profile.
        if patch.exists():
            try:
                insert(read(patch), "harness", fragment("harness", "/bin/true", ["serve"]))
            except (OSError, ValueError, RuntimeError):
                if profiles:
                    yield "harness", "Todos los perfiles", folder
                continue
        for p in profiles:
            if (p / "cordis.yml").is_file() or config_path(p, "harness").is_file():
                yield "harness", p.name, p
    hermes = root("HERMES_HOME", home / ".hermes")
    if _real_dir(hermes):
        if (hermes / "config.yaml").is_file():
            yield "hermes", "Predeterminado", hermes
        for p in _profiles(hermes):
            if (p / "config.yaml").is_file():
                yield "hermes", p.name, p
    if env.get("OPENCODE_CONFIG"):
        path = Path(env["OPENCODE_CONFIG"])
        if path.name not in ("opencode.json", "opencode.jsonc") or not path.is_file():
            return
        opencode = path.parent
    else:
        opencode = root("OPENCODE_CONFIG_DIR", root("XDG_CONFIG_HOME", home / ".config") / "opencode")
    if _real_dir(opencode):
        yield "opencode", "Predeterminado", opencode


def protections(path, home):
    """Offer explicit, owner-only removal of group write on exact personal folders."""
    if not path.is_relative_to(home) or path == home:
        return []
    result = []
    for directory in (*reversed(path.parents), path):
        if directory == home or not directory.is_relative_to(home):
            continue
        st = directory.lstat()
        if st.st_uid != os.geteuid() or not stat.S_ISDIR(st.st_mode) or st.st_mode & 0o002:
            raise ProfileError("La carpeta no es privada o tiene enlaces.")
        if st.st_mode & 0o020:
            if stat.S_IMODE(st.st_mode) not in (0o770, 0o775):
                raise ProfileError("Revisa los permisos de la carpeta.")
            result.append((str(directory), st.st_dev, st.st_ino, stat.S_IMODE(st.st_mode)))
    return result


def protect(identities):
    for path, dev, ino, mode in identities:
        directory = canonical_path(path)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            st = os.fstat(fd)
            if ((st.st_dev, st.st_ino, stat.S_IMODE(st.st_mode)) != (dev, ino, mode)
                    or st.st_uid != os.geteuid() or mode not in (0o770, 0o775)):
                raise ProfileError("La carpeta cambió. Actualiza la detección.")
            os.fchmod(fd, mode & ~0o020)
        finally:
            os.close(fd)


def describe(client, name, folder, home):
    path = config_path(folder, client)
    result = dict(client=client, name=name, folder=str(folder), path=str(path),
                  layout=client, problem="", protect=[])
    try:
        if path.is_symlink() or layout_is_ambiguous(client, path):
            raise ProfileError("Configuración ambigua o con enlaces.")
        changes = protections(folder, home)
        if changes:
            result["protect"] = changes
            return result
        data = read(path)
        if client == "opencode" and data and data.strip():
            text = data.decode("utf-8")
            obj = strict_json_loads(jsonc(text) if path.suffix == ".jsonc" else text)
            section = obj.get("mcp", {}) if isinstance(obj, dict) else None
            if not isinstance(section, dict):
                raise ProfileError("Formato de OpenCode desconocido.")
            if "servers" not in section and any(isinstance(v, dict) and v.get("type") in ("local","remote")
                                                for v in section.values()):
                result["layout"] = "opencode-flat"
        layout = result["layout"]
        insert(data, layout, fragment(layout, "/bin/true", ["serve"]), comments=path.suffix == ".jsonc")
        st = folder.stat()
        result["stamp"] = (st.st_dev, st.st_ino, digest(data))
    except ProfileError as exc:
        result["problem"] = str(exc)
    except (OSError, RuntimeError, ValueError, RecursionError, TypeError):
        result["problem"] = "Comprueba el formato y los permisos del perfil."
    return result


def discover(home=None, env=None):
    home = Path.home() if home is None else Path(home)
    env = os.environ if env is None else env
    result = []
    totals = {}
    for client, name, directory in candidates(home, env):
        if totals.get(client, 0) >= 16:
            continue
        totals[client] = totals.get(client, 0) + 1
        result.append(describe(client, name, directory, home))
    return result
