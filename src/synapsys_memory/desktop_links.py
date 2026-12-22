"""Owner-only desktop links. Keep tokens out of client settings and UI."""
from contextlib import suppress
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time

from .approvals import folder_id
from .pair import pair, _save
from .portable import Binding, fragment
from .profile_edit import FILES, ProfileError, _occupied, _parse, canonical_data_digest, digest, has_insert, is_only_insert, read, remove_insert, write, insert
from .secureio import canonical_path, read_private, strict_json_loads, _sqlite_directory
from .store import _scope


def config_path(folder, layout):
    path = Path(folder) / FILES[layout]
    if layout.startswith("opencode") and path.with_suffix(".jsonc").exists() and not path.exists():
        return path.with_suffix(".jsonc")
    return path


def location(owner):
    directory = canonical_path(owner.admin_key_file.parent / "desktop-links")
    _sqlite_directory(directory, create=True)
    folder_id(directory)
    return directory


def _entry():
    path = Path(sys.argv[0]).resolve(strict=True).with_name("synapsys-memory-desktop")
    if not path.is_file() or not os.access(path, os.X_OK) or path.stat().st_mode & 0o022:
        raise ProfileError("Falta el conector de escritorio. Reinstala el paquete completo de Memory.")
    return path


def _paths(options, root):
    layout, projects = options["layout"], options["projects"]
    if (layout not in FILES or len(projects) not in (1, 2) or len(set(projects)) != len(projects)
            or len(projects) != len(options["profiles"]) or len(projects) != len(options["folders"])
            or options["ttl"] not in (1800, 14400, 28800, 86400)):
        raise ProfileError("Elige perfiles y nombres distintos para cada proyecto.")
    for value in (options["space"], *projects):
        try:
            _scope(value, "name")
        except ValueError:
            raise ProfileError("Usa nombres de 1 a 96 caracteres sin espacios. Empieza por una letra o cifra.") from None
    if options["space"] == "memory-general" and not options.get("general"):
        raise ProfileError("El espacio memory-general está reservado para Conexiones. Elige otro espacio.")
    profiles = [config_path(p, layout) for p in options["profiles"]]
    if len(set(profiles)) != len(profiles):
        raise ProfileError("Cada proyecto necesita su propia carpeta de perfil.")
    folders = [Path(p) if p else None for p in options["folders"]]
    if any(folders) and (len(projects) != 2 or not all(folders)):
        raise ProfileError("Elige dos carpetas privadas para habilitar las propuestas de archivos.")
    for f in folders:
        if f:
            folder_id(f)
            if (root.is_relative_to(f) or f.is_relative_to(root) or
                    any(p.is_relative_to(f) or f.is_relative_to(p.parent) for p in profiles)):
                raise ProfileError("Separa las carpetas de los proyectos, las credenciales y los perfiles.")
    if all(folders) and (folders[0].is_relative_to(folders[1]) or folders[1].is_relative_to(folders[0])):
        raise ProfileError("Las carpetas de los proyectos se solapan.")
    for p in profiles:
        if p.is_relative_to(root) or root.is_relative_to(p.parent):
            raise ProfileError("Usa la carpeta de configuración específica de cada cliente.")
        if layout_is_ambiguous(layout, p):
            raise ProfileError("Hay otra configuración en esa carpeta. Elige un perfil sin formatos en conflicto.")
    return profiles, folders


def layout_is_ambiguous(layout, path):
    return ((layout.startswith("opencode") and ((path.with_suffix(".jsonc").exists() and path.with_suffix(".json").exists())
                                                or path.with_name("config.json").exists()))
            or (layout == "hermes" and path.with_suffix(".yml").exists())
            or (layout == "harness" and path.with_suffix(".yaml").exists()))


def _plan(options, root, entry):
    profiles, folders = _paths(options, root)
    before = [read(p) for p in profiles]
    for raw, path in zip(before, profiles):
        insert(raw, options["layout"], fragment(options["layout"], str(entry), ["serve"]),
               comments=path.suffix == ".jsonc")
    return profiles, folders, before, dict(files=[digest(x) for x in before],
        identities=[folder_id(f) for f in folders], paths=[str(p) for p in profiles],
        entry=str(entry), directories=[(p.parent.stat().st_dev, p.parent.stat().st_ino) for p in profiles])


def profiles_web(options):
    return Path(options["profiles"][0]).name == "web"


def _issue(owner, dest, entry, options, folders):
    layout, space, projects, ttl = (options[k] for k in ("layout", "space", "projects", "ttl"))
    if len(projects) == 2:
        return pair(owner, entry, dest, layout, space, projects, folders, ttl, routing=True)
    dest.mkdir(mode=0o700)
    sid = "desktop-" + secrets.token_hex(14)
    project = projects[0]
    rights = "read,create" if options.get("general") else "read"
    if options.get("general") and (space, project, ttl) != ("memory-general", "general", 86400):
        raise ProfileError("Ámbito de memoria general no válido.")
    grant = owner._rpc("grant", session=sid, client=layout, space=space, project=project,
                       rights=rights, ttl_seconds=ttl)
    try:
        token = dest / "session-1.token"
        _save(token, grant["token"])
        binding = Binding(owner.data_socket, token, layout, space, project, rights)
        binding.connect()[0].close()
        cfg = dest / "profile-1.json"
        spec = fragment(layout, str(entry), binding.arguments())
        if options.get("general") and layout == "harness" and profiles_web(options):
            plugin = Path(__file__).resolve().parent / "integrations/harness/workspace.mjs"
            if not plugin.is_file() or any(ch in str(plugin) for ch in "{}$"):
                raise ProfileError("Falta el adaptador por conversación de Harness.")
            _save(dest / "workspace.key", secrets.token_hex(32))
            item = spec[0]["insert"][0]
            item["name"] = str(plugin)
            item["config"]["args"].append("--harness-projects")
        _save(cfg, json.dumps(spec))
        return [dict(session=sid, project=project, config=str(cfg))]
    except Exception:
        owner._rpc("revoke", session=sid)
        raise


def _purge(dest):
    for name in ("revoked", "workspace.key", "autosave.json", "enabled.json", "session-1.token", "session-2.token", "profile-1.json", "profile-2.json", "link.json"):
        (dest / name).unlink(missing_ok=True)
    dest.rmdir()


def _delta(path, raw, new, *, layout=None):
    # Store only our insertion, never a copy of the user's other settings.
    old = raw or b""
    pos = len(os.path.commonprefix([old, new]))
    size = len(new) - len(old)
    if size <= 0 or new[:pos] + new[pos + size:] != old:
        raise ProfileError("No se pudo preparar una operación reversible.")
    record = dict(path=str(path), before=digest(raw), after=digest(new), pos=pos,
                  added=new[pos:pos + size].decode("utf-8"))
    if layout == "harness" and raw and raw.strip():
        # Canonical digest of the pre-link profile, so later checks can tell
        # a host reformat apart from edits to other settings.
        try:
            record["before_data"] = canonical_data_digest(raw, cordis=True)
        except ProfileError:
            pass
    return record


def _undo(dest, receipt):
    if receipt["options"]["layout"] == "harness":
        # The host may have rewritten the profile since linking; remove the
        # entry semantically instead of requiring the exact inserted bytes.
        # Each change has its own stored fragment (profile-N.json).
        additions = {}
        for original_index, item in reversed(list(enumerate(receipt["changes"]))):
            addition = additions.setdefault(original_index, strict_json_loads(
                read_private(dest / f"profile-{original_index + 1}.json", limit=65536, root_allowed=False)))
            path = Path(item["path"])
            raw = read(path)
            if raw is None:
                continue
            if has_insert(raw, addition, cordis=True):
                if is_only_insert(raw, addition, cordis=True):
                    write(path, raw, None)
                else:
                    write(path, raw, remove_insert(raw, addition, cordis=True))
                continue
            try:
                _, data = _parse(raw.decode("utf-8"), False, cordis=True)
            except (ProfileError, UnicodeDecodeError):
                raise ProfileError("Acceso retirado. El perfil cambió después de vincularlo. Se ha conservado.") from None
            if isinstance(data, list) and any(_occupied(entry) for entry in data):
                raise ProfileError("Acceso retirado. El perfil cambió después de vincularlo. Se ha conservado.")
        _purge(dest)
        return
    for item in reversed(receipt["changes"]):
        path = Path(item["path"])
        raw = read(path)
        if digest(raw) == item["before"]:
            continue
        if digest(raw) != item["after"]:
            raise ProfileError("Acceso retirado. El perfil cambió después de vincularlo. Se ha conservado.")
        pos = item["pos"]
        original = raw[:pos] + raw[pos + len(item["added"].encode()):]
        if item["before"] is None:
            original = None
        if digest(original) != item["before"]:
            raise ProfileError("Acceso retirado. No se pudo comprobar el estado original.")
        write(path, raw, original)
    _purge(dest)


def _apply(owner, options, checked, root, entry):
    profiles, folders, before, preview = _plan(options, root, entry)
    if checked != preview:
        raise ProfileError("El perfil ha cambiado desde la revisión. Vuelve atrás y revísalo.")
    dest = root / secrets.token_hex(16)
    records = []
    saved = False
    try:
        start = int(time.time())
        records = _issue(owner, dest, entry, options, folders)
        after = [insert(raw, options["layout"], strict_json_loads(Path(r["config"]).read_bytes()),
                        comments=path.suffix == ".jsonc")
                 for raw, r, path in zip(before, records, profiles)]
        receipt = dict(options=options, expires=start + options["ttl"],
                       sessions=[r["session"] for r in records],
                       changes=[_delta(*row, layout=options["layout"]) for row in zip(profiles, before, after)])
        if _plan(options, root, entry)[-1] != preview:
            raise ProfileError("Las carpetas o perfiles han cambiado. Revisa la conexión.")
        _save(dest / "link.json", json.dumps(receipt))
        saved = True
        for row in zip(profiles, before, after):
            write(*row)
        if any(read(p) != new for p, new in zip(profiles, after)):
            raise ProfileError("No se pudo comprobar el resultado.")
        if options.get("general"):
            from .general import arm
            arm(owner, dest, receipt)
        return dict(id=dest.name, expires=receipt["expires"])
    except Exception:
        for record in records:
            with suppress(Exception):
                owner._rpc("revoke", session=record["session"])
        if dest.exists():
            if saved:
                _undo(dest, receipt)
            else:
                _purge(dest)
        raise


def _receipt(dest):
    if not re.fullmatch("[0-9a-f]{32}", dest.name):
        raise ProfileError("Selecciona una conexión válida.")
    folder_id(dest)
    path = canonical_path(dest / "link.json")
    return strict_json_loads(path.read_bytes())


def manage(owner, action, options=None, checked=None, identifier=None):
    """Run on the panel's existing owner worker. No settings go to the model."""
    if options and options.get("general"):
        raise ProfileError("Usa el interruptor de Memory.")
    root = location(owner)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_NB | fcntl.LOCK_EX)
        if action == "list":
            active = {s["session"] for s in owner._rpc("sessions")}
            entries = []
            for p in sorted(root.iterdir()):
                if not re.fullmatch("[0-9a-f]{32}", p.name) or not (p / "link.json").exists():
                    continue
                r = _receipt(p)
                entries.append(dict(id=p.name, options=r["options"], expires=r["expires"],
                                    active=set(r["sessions"]) <= active))
            return entries
        if action == "remove":
            if not re.fullmatch("[0-9a-f]{32}", identifier):
                raise ProfileError("Selecciona una conexión.")
            dest = root / identifier
            r = _receipt(dest)
            for sid in r["sessions"]:
                owner._rpc("revoke", session=sid)
            _undo(dest, r)
            return r["options"]
        entry = _entry()
        if action == "preview":
            return _plan(options, root, entry)[-1]
        if action == "apply":
            return _apply(owner, options, checked, root, entry)
        raise ProfileError("Acción desconocida.")
    finally:
        os.close(fd)
