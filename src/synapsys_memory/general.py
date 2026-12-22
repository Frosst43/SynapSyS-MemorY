"""A switch represents explicit owner opt-in for a fixed, shared notebook only."""
from contextlib import contextmanager, suppress
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import time

from . import desktop_links as links
from .approvals import folder_id
from .discovery import discover, protect
from .pair import _save
from .portable import Binding
from .profile_edit import ProfileError, canonical_data_digest, digest, has_insert, read, remove_insert
from .secureio import canonical_path, read_private, strict_json_loads, _sqlite_directory

GENERAL = ("memory-general", "general")
RIGHTS = "read,create"


def _profile_matches(dest, path, layout, change):
    """Check that the linked profile still holds our entry, unaltered.

    Harness rewrites its Cordis profile (re-indentation, expanded YAML), so
    for that layout compare the parsed entry against the stored fragment and
    the rest of the parsed profile against its pre-link canonical digest.
    Other layouts keep the byte digest check.
    """
    if layout != "harness":
        return digest(read(path)) == change["after"]
    try:
        addition = strict_json_loads(read_private(dest / "profile-1.json", limit=65536, root_allowed=False))
        raw = read(path)
        if not has_insert(raw, addition, cordis=True):
            return False
        expected = change.get("before_data")
        if expected is None:
            return True
        return canonical_data_digest(remove_insert(raw, addition, cordis=True), cordis=True) == expected
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, ProfileError):
        return False


def _profile_semantically_unchanged(dest, path, change):
    """Harness-only semantic check used by diagnostics (see _profile_matches)."""
    return _profile_matches(dest, path, "harness", change)


def options(item):
    return dict(layout=item["layout"], space=GENERAL[0], projects=[GENERAL[1]],
                folders=[""], profiles=[item["folder"]], general=True, ttl=86400)


def _replace(path, text):
    tmp = path.parent / (".pending-" + secrets.token_hex(12))
    _save(tmp, text)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def arm(owner, dest, receipt):
    marker = dict(instance=owner._rpc("capabilities")["instance"], expires=receipt["expires"],
                  db=str(owner.db_path), socket=str(owner.data_socket))
    _replace(dest / "enabled.json", json.dumps(marker))


@contextmanager
def _locked(owner, create):
    root = canonical_path(owner.db_path.parent / ("." + owner.db_path.name + ".general-links"))
    if not create and not root.exists():
        yield None
        return
    _sqlite_directory(root, create=create)
    folder_id(root)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_NB | fcntl.LOCK_EX)
        yield root
    finally:
        os.close(fd)


def _records(root):
    if root is None:
        return
    for dest in sorted(root.iterdir()):
        if not re.fullmatch("[0-9a-f]{32}", dest.name) or not (dest / "link.json").exists():
            continue
        r = links._receipt(dest)
        opt = r["options"]
        if opt != options(dict(layout=opt["layout"], folder=opt["profiles"][0])):
            raise ProfileError("Conexión general no válida.")
        sid, = r["sessions"]
        if not re.fullmatch("desktop-[0-9a-f]{28}", sid):
            raise ProfileError("Identificador de acceso no válido.")
        change, = r["changes"]
        path = Path(change["path"])
        if path.parent != Path(opt["profiles"][0]):
            raise ProfileError("La carpeta del perfil cambió.")
        yield dest, r, sid, path


def _autosave(dest, layout):
    try:
        value = strict_json_loads(read_private(dest / "autosave.json", limit=1024, root_allowed=False))
        return value == {"id": dest.name, "layout": layout, "mode": "shared-handoff-v1"}
    except (OSError, ValueError, RuntimeError):
        return False


def autosave_allowed(binding):
    """Check the current owner opt-in again, even for an already open client."""
    dest = binding.token_file.parent
    if (binding.token_file.name != "session-1.token" or
            (binding.space, binding.project) != GENERAL or
            not _autosave(dest, binding.client) or (dest / "revoked").exists()):
        return False
    try:
        marker = strict_json_loads(read_private(dest / "enabled.json", limit=4096, root_allowed=False))
        db = Path(marker["db"])
        receipt = links._receipt(dest)
        change, = receipt["changes"]
        path = Path(change["path"])
        return (dest.parent == db.parent / ("." + db.name + ".general-links")
                and marker["socket"] == str(binding.socket)
                and receipt["options"] == options({"layout": binding.client, "folder": str(path.parent)})
                and _profile_matches(dest, path, binding.client, change))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        return False


def mark_revoked(db, sid):
    """Persist an explicit admin revocation even if the service restarts before the next tick."""
    root = db.parent / ("." + db.name + ".general-links")
    if not root.exists():
        return
    _sqlite_directory(canonical_path(root), create=False)
    for dest in root.iterdir():
        if not re.fullmatch("[0-9a-f]{32}", dest.name) or not (dest / "enabled.json").exists():
            continue
        try:
            receipt = links._receipt(dest)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            continue
        if receipt.get("sessions") == [sid]:
            _replace(dest / "revoked", "1")
            (dest / "autosave.json").unlink(missing_ok=True)
            return


def maintain_service(owner, stopping, interval=60, *, maintenance=None):
    """Run on the CLI service main thread, with no GUI, client discovery or model."""
    import sys
    while not stopping.is_set():
        delay = interval
        try:
            manage_general(owner, "maintain")
        except BlockingIOError:
            delay = min(3, interval)
        except (OSError, ValueError, KeyError, RuntimeError, TypeError, AttributeError):
            print("Memory: revisa las conexiones generales en el panel.", file=sys.stderr)
        if maintenance is not None:
            maintenance()
        stopping.wait(delay)
def _revoke(owner, dest, sid):
    # Disarm first. A failed cleanup cannot re-enable a link on the next poll.
    (dest / "enabled.json").unlink(missing_ok=True)
    (dest / "autosave.json").unlink(missing_ok=True)
    owner._rpc("revoke", session=sid)
    (dest / "session-1.token").unlink(missing_ok=True)


def _maintain(owner, record, sessions, instance):
    dest, r, sid, path = record
    flag = dest / "enabled.json"
    if not flag.exists() or (dest / "revoked").exists():
        _revoke(owner, dest, sid)
        return False
    marker = strict_json_loads(read_private(flag, limit=4096, root_allowed=False))
    layout = r["options"]["layout"]
    if (marker["db"] != str(owner.db_path) or marker["socket"] != str(owner.data_socket)
            or not _profile_matches(dest, path, layout, r["changes"][0])):
        _revoke(owner, dest, sid)
        return False
    now = time.time()
    active = sessions.get(sid)
    token = dest / "session-1.token"
    if active:
        if ((active["space"], active["project"]) != GENERAL or active["client"] != layout
                or set(active["rights"]) != {"read", "create"}):
            _revoke(owner, dest, sid)
            return False
        binding = Binding(owner.data_socket, token, layout, *GENERAL, RIGHTS)
        binding.connect()[0].close()
        if active["expires_at"] > now + 300:
            return True
    elif marker["instance"] == instance and now < marker["expires"]:
        # Another owner action revoked the session before its expiry.
        _revoke(owner, dest, sid)
        return False
    if not token.is_file() or token.is_symlink():
        _revoke(owner, dest, sid)
        return False
    grant = owner._rpc("switch" if active else "grant", session=sid, client=layout,
                       space=GENERAL[0], project=GENERAL[1], rights=RIGHTS, ttl_seconds=86400)
    try:
        _replace(token, grant["token"])
        Binding(owner.data_socket, token, layout, *GENERAL, RIGHTS).connect()[0].close()
        arm(owner, dest, dict(expires=grant["expires_at"]))
        if (dest / "revoked").exists():
            _revoke(owner, dest, sid)
            return False
    except Exception:
        _revoke(owner, dest, sid)
        raise
    return True


def _scan(owner, root, *, background=False):
    items = [] if background else discover()
    records = list(_records(root))
    if not records:
        return items
    sessions = {s["session"]: s for s in owner._rpc("sessions")}
    instance = owner._rpc("capabilities")["instance"]
    for row in records:
        dest, receipt, sid, path = row
        try:
            active = _maintain(owner, row, sessions, instance)
        except (OSError, RuntimeError, ValueError, KeyError):
            active = False
            with suppress(OSError, RuntimeError, ValueError):
                _revoke(owner, dest, sid)
        if background:
            continue
        layout = receipt["options"]["layout"]
        client = layout.split("-")[0]
        item = next((x for x in items if x["folder"] == str(path.parent) and x["client"] == client), None)
        if item is None:
            item = dict(folder=str(path.parent), path=str(path), layout=layout, client=client,
                        name=path.parent.name, protect=[])
            items.append(item)
        item.update(active=active, identifier=dest.name, problem="", protect=[],
                    workspace_handoffs=active and layout == "harness" and (dest / "workspace.key").is_file(),
                    autosave=active and _autosave(dest, layout))
    return items


def manage_general(owner, action, item=None):
    if action not in ("scan", "maintain", "on", "off", "protect_on", "auto_on", "auto_off"):
        raise ProfileError("Acción desconocida.")
    with _locked(owner, create=action in ("on", "protect_on")) as root:
        if action in ("scan", "maintain"):
            return _scan(owner, root, background=action == "maintain")
        if action in ("auto_on", "auto_off"):
            for dest, receipt, sid, path in _records(root):
                if dest.name != item.get("identifier") or str(path) != item.get("path"):
                    continue
                layout = receipt["options"]["layout"]
                if action == "auto_off":
                    (dest / "autosave.json").unlink(missing_ok=True)
                else:
                    sessions = {s["session"]: s for s in owner._rpc("sessions")}
                    if not _maintain(owner, (dest, receipt, sid, path), sessions,
                                     owner._rpc("capabilities")["instance"]):
                        raise ProfileError("Conexión inactiva.")
                    _replace(dest / "autosave.json", json.dumps(
                        {"id": dest.name, "layout": layout, "mode": "shared-handoff-v1"}))
                return _scan(owner, root)
            raise ProfileError("Actualiza el perfil antes de cambiar el guardado.")
        if action == "off":
            for dest, r, sid, path in _records(root):
                if dest.name == item.get("identifier") and str(path) == item["path"]:
                    _revoke(owner, dest, sid)
                    links._undo(dest, r)
                    return _scan(owner, root)
            raise ProfileError("Actualiza el estado de la conexión.")
        found = next((d for d in discover() if d == item), None)
        if not found or found["problem"]:
            raise ProfileError("El perfil ha cambiado. Pulsa Actualizar.")
        if action == "protect_on":
            if not found["protect"]:
                raise ProfileError("Actualiza los permisos.")
            protect(found["protect"])
            updated = next((d for d in discover() if d["path"] == found["path"]
                            and d["client"] == found["client"]), None)
            if not updated or updated["problem"] or updated["protect"]:
                raise ProfileError("Permisos actualizados. No se pudo activar el perfil. Pulsa Actualizar.")
            found = updated
        if found["protect"] or not found.get("stamp"):
            raise ProfileError("Revisa los permisos antes de activar.")
        if any(str(path) == found["path"] for _, _, _, path in _records(root)):
            raise ProfileError("El perfil ya está vinculado.")
        opt, entry = options(found), links._entry()
        check = links._plan(opt, root, entry)[-1]
        if (check["paths"] != [found["path"]]
                or (*check["directories"][0], check["files"][0]) != found["stamp"]):
            raise ProfileError("El perfil cambió durante la detección.")
        links._apply(owner, opt, check, root, entry)
        return _scan(owner, root)
