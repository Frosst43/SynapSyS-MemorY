"""Read-only desktop inspection. Cleanup is separate and can never issue a grant."""
import hashlib
from pathlib import Path
import re
import time

from . import desktop_links as links, general
from .approvals import folder_id
from .discovery import discover
from .portable import Binding, fragment
from .profile_edit import FILES, ProfileError, digest, has_insert, insert, is_only_insert, read, remove_insert, write
from .secureio import canonical_path, read_private, strict_json_loads
from .session_secret import read_token_file

CLIENTS = ("harness", "hermes", "opencode")
INVALID = (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, AttributeError, RecursionError)


def _records(root):
    if not root.exists():
        return
    folder_id(canonical_path(root))
    for dest in sorted(root.iterdir()):
        if not re.fullmatch("[0-9a-f]{32}", dest.name):
            continue
        try:
            folder_id(canonical_path(dest))
            receipt = strict_json_loads(read_private(dest / "link.json", limit=65536, root_allowed=False))
            options = receipt["options"]
            layout = options["layout"]
            if layout not in FILES or not 1 <= len(receipt["sessions"]) <= 2:
                raise ValueError
            parts = list(zip(receipt["sessions"], receipt["changes"], options["projects"],
                             options["profiles"], strict=True))
            for sid, change, project, folder in parts:
                if (not re.fullmatch(r"desktop-[0-9a-f]{28}|review-[0-9a-f]{20}-[12]", sid)
                        or not isinstance(project, str)
                        or Path(change["path"]) != links.config_path(folder, layout)):
                    raise ValueError
        except INVALID:
            yield dest, None, []
            continue
        yield dest, receipt, parts


def _disabled(dest):
    return (dest / "revoked").exists() or not (dest / "enabled.json").exists()


def _clean_bytes(owner, dest, change, layout, raw):
    """Prove that removing exactly our insertion preserves all other bytes."""
    if digest(raw) == change["before"]:
        return raw
    if layout == "harness":
        # The host may have rewritten the profile; remove the entry
        # semantically and verify by re-parsing instead of byte splicing.
        try:
            addition = strict_json_loads(read_private(dest / "profile-1.json", limit=65536, root_allowed=False))
        except INVALID:
            raise ProfileError("La entrada cambió. Se conserva el perfil.") from None
        if not has_insert(raw, addition, cordis=True):
            raise ProfileError("La entrada cambió. Se conserva el perfil.")
        if is_only_insert(raw, addition, cordis=True):
            return None
        return remove_insert(raw, addition, cordis=True)
    added = change["added"].encode()
    if not raw or not added or raw.count(added) != 1:
        raise ProfileError("La entrada cambió. Se conserva el perfil.")
    clean = raw.replace(added, b"", 1)
    if not clean and change["before"] is None:
        clean = None
    binding = Binding(owner.data_socket, dest / "session-1.token", layout,
                      *general.GENERAL, general.RIGHTS)
    expected = fragment(layout, str(links._entry()), binding.arguments())
    if insert(clean, layout, expected, comments=change["path"].endswith(".jsonc")) != raw:
        raise ProfileError("La entrada no se puede separar con seguridad.")
    return clean


def _repairable(owner, dest, receipt, sessions):
    opt = receipt["options"]
    layout = opt["layout"]
    sid, = receipt["sessions"]
    change, = receipt["changes"]
    path = Path(change["path"])
    if (sid in sessions or not _disabled(dest) or not sid.startswith("desktop-")
            or opt != general.options(dict(layout=layout, folder=str(path.parent)))
            or links.layout_is_ambiguous(layout, path)):
        raise ProfileError("Actualiza el diagnóstico antes de reparar.")
    raw = read(path)
    clean = _clean_bytes(owner, dest, change, layout, raw)
    return path, raw, clean


def cleanup(owner, ticket):
    """Recheck the reviewed receipt, settings and revocation under the link lock."""
    with general._locked(owner, create=False) as root:
        if root:
            for dest, receipt, parts in _records(root):
                if not receipt or dest.name != ticket["id"]:
                    continue
                sessions = {x["session"] for x in owner._rpc("sessions")}
                path, raw, clean = _repairable(owner, dest, receipt, sessions)
                if ticket != _ticket(dest, raw):
                    break
                general._revoke(owner, dest, parts[0][0])
                if raw != clean:
                    write(path, raw, clean)
                links._purge(dest)
                return
    raise ProfileError("El perfil ha cambiado. Actualiza el diagnóstico.")


def _ticket(dest, raw):
    return dict(id=dest.name, stamp=digest(raw),
                receipt=digest(read_private(dest / "link.json", limit=65536, root_allowed=False)))


def _inspect(owner, dest, receipt, part, index, shared, sessions):
    sid, change, project, _ = part
    path = Path(change["path"])
    options = receipt["options"]
    layout = options["layout"]
    result = dict(state="invalid", last=None)
    if shared and _disabled(dest):
        result["state"] = "revoked"
        try:
            _, raw, _ = _repairable(owner, dest, receipt, sessions)
            result["repair"] = _ticket(dest, raw)
        except INVALID:
            pass
        return result
    if links.layout_is_ambiguous(layout, path):
        return dict(state="changed", last=None)
    if layout == "harness":
        # Reformatting by the host is not a change; an altered entry or
        # edited other settings is. Compare parsed data with the pre-link state.
        if not general._profile_semantically_unchanged(dest, path, change):
            return dict(state="changed", last=None)
    elif digest(read(path)) != change["after"]:
        return dict(state="changed", last=None)
    expires = receipt["expires"]
    if shared:
        marker = strict_json_loads(read_private(dest / "enabled.json", limit=4096, root_allowed=False))
        if marker["db"] != str(owner.db_path) or marker["socket"] != str(owner.data_socket):
            return result
        expires = marker["expires"]
    if sid not in sessions:
        return dict(state="expired" if expires <= time.time() else "inactive", last=None)
    rights = general.RIGHTS if shared else "read"
    if shared and (options != general.options(dict(layout=layout, folder=str(path.parent)))
                   or len(receipt["sessions"]) != 1):
        return result
    token = dest / f"session-{index}.token"
    proof = hashlib.sha256(read_token_file(token).encode()).hexdigest()
    live = owner._rpc("panel_connection", session=sid, proof=proof)
    if (not live or (live["space"], live["project"], live["client"]) != (options["space"], project, layout)
            or set(live["rights"]) != set(rights.split(","))):
        return result
    binding = Binding(owner.data_socket, token, layout, options["space"], project, rights)
    cfg = strict_json_loads(read_private(dest / f"profile-{index}.json", limit=65536, root_allowed=False))
    try:
        entry = links._entry()
    except (OSError, ProfileError):
        return dict(state="connector", last=None)
    if cfg != fragment(layout, str(entry), binding.arguments()):
        return dict(state="connector", last=None)
    # Check the data socket as the connector would. Profile is not a tools/call.
    binding.connect()[0].close()
    return dict(state="valid", last=live["last"])


def inspect(owner, ticket=None):
    if ticket is not None:
        cleanup(owner, ticket)
    sessions = {x["session"] for x in owner._rpc("sessions")}
    discovered = discover()
    linked = set()
    rows = []
    for shared, root in ((True, owner.db_path.parent / ("." + owner.db_path.name + ".general-links")),
                         (False, owner.admin_key_file.parent / "desktop-links")):
        for dest, receipt, parts in _records(root):
            if not receipt:
                rows.append(dict(client="unknown", scope="unknown", state="invalid", last=None))
                continue
            client = receipt["options"]["layout"].split("-")[0]
            for i, part in enumerate(parts, 1):
                linked.add((client, part[1]["path"]))
                try:
                    row = _inspect(owner, dest, receipt, part, i, shared, sessions)
                except INVALID:
                    row = dict(state="invalid", last=None)
                rows.append(dict(client=client, scope="general" if shared else "project", **row))
    for item in discovered:
        if (item["client"], item["path"]) not in linked:
            state = "review" if item["problem"] or item["protect"] else "detected"
            rows.append(dict(client=item["client"], scope="unlinked", state=state, last=None))
    for client in CLIENTS:
        if not any(r["client"] == client for r in rows):
            rows.append(dict(client=client, scope="unlinked", state="missing", last=None))
    return sorted(rows, key=lambda row: (*CLIENTS, "unknown").index(row["client"]))
