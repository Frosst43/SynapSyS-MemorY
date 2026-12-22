"""Lossless insertion into one explicit, owner-selected client configuration."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat

from .portable import NAME
from .reviewed_file import _intercambiar
from .secureio import canonical_path, strict_json_loads, _sqlite_directory

FILES = {"harness": "cordis.patch.yml", "hermes": "config.yaml",
         "opencode": "opencode.json", "opencode-flat": "opencode.json"}
MAX = 512 * 1024


class ProfileError(ValueError):
    """Only fixed messages, never include the profile or its credentials."""


def digest(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def read(path):
    if (not path.is_absolute() or path.name not in (*FILES.values(), "opencode.jsonc")
            or not str(path).isprintable() or canonical_path(path) != path):
        raise ProfileError("Elige la carpeta real del perfil, sin enlaces.")
    _sqlite_directory(path.parent, create=False)
    if path.parent.stat().st_uid != os.geteuid():
        raise ProfileError("El perfil debe ser tuyo.")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if (info.st_uid != os.geteuid() or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) not in (0o600, 0o640, 0o644)):
            raise ProfileError("Elige una configuración personal ordinaria sin enlaces ni escritura compartida.")
        data = f.read(MAX + 1)
    if len(data) > MAX:
        raise ProfileError("La configuración supera 512 KiB.")
    return data


def write(path, before, after):
    """Compare again, then create exclusively or exchange whole files on Linux."""
    if read(path) != before:
        raise ProfileError("El perfil ha cambiado. Vuelve a revisarlo.")
    if after is None:
        if before is not None:
            path.unlink()
        return
    if len(after) > MAX:
        raise ProfileError("El perfil resultante supera 512 KiB.")
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = ".synapsys-" + secrets.token_hex(16)
    try:
        fd = os.open(temp, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(after)
                stream.flush()
                os.fsync(stream.fileno())
            if read(path) != before:
                raise ProfileError("El perfil ha cambiado. Vuelve a revisarlo.")
            if before is None:
                os.link(temp, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            else:
                _intercambiar(directory, temp, path.name)
        finally:
            os.unlink(temp, dir_fd=directory)
        os.fsync(directory)
    finally:
        os.close(directory)


def jsonc(text):
    """Mask comments and trailing commas outside strings without moving offsets."""
    chars = list(text)
    quoted = False
    i = 0
    commas = []
    while i < len(text):
        c = text[i]
        if quoted and c == "\\":
            i += 2
            continue
        if c == '"':
            quoted = not quoted
        if not quoted and text.startswith(("//", "/*"), i):
            line = text[i+1] == "/"
            end = text.find("\n" if line else "*/", i+2)
            if end < 0 and not line:
                raise ProfileError("Comentario JSONC incompleto.")
            end = len(text) if end < 0 else end if line else end + 2
            for n in range(i, end):
                if chars[n] not in "\r\n":
                    chars[n] = " "
            i = end
            continue
        if not quoted and c == ",":
            commas.append(i)
        i += 1
    for pos in commas:
        after = pos + 1
        while after < len(chars) and chars[after].isspace():
            after += 1
        if after < len(chars) and chars[after] in "}]":
            chars[pos] = " "
    return "".join(chars)


def _parse(text, is_json, *, cordis=False, comments=False):
    import yaml

    class Unique(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            obj = super().construct_mapping(node, deep=deep)
            if len(obj) != len(node.value) or any(type(k) is not str for k in obj):
                raise ProfileError("Usa claves únicas de texto.")
            return obj

    if cordis:
        # Cordis parses YAML 1.2. Keys such as "on" and "off" are strings.
        import re
        Unique.yaml_implicit_resolvers = {
            k: [(tag, regex) for tag, regex in entries if tag != "tag:yaml.org,2002:bool"]
            for k, entries in yaml.SafeLoader.yaml_implicit_resolvers.items()}
        Unique.add_implicit_resolver("tag:yaml.org,2002:bool",
                                     re.compile("^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))
    if comments and is_json:
        text = jsonc(text)
    if cordis:
        # Keep Cordis scalar expressions opaque. Never pass them to an evaluator.
        Unique.add_constructor("tag:yaml.org,2002:js", lambda loader, n: ("js", loader.construct_scalar(n)))
    try:
        if any(isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken, yaml.tokens.DocumentEndToken))
               or (isinstance(t, yaml.tokens.TagToken) and not (cordis and t.value == ("!!", "js")))
               for t in yaml.scan(text, Loader=Unique)):
            raise ProfileError("El perfil contiene directivas YAML no compatibles.")
        node = yaml.compose(text, Loader=Unique)
        data = strict_json_loads(text) if is_json else yaml.load(text, Loader=Unique)
        return node, data
    except (ValueError, yaml.YAMLError, RecursionError, TypeError):
        raise ProfileError("Formato no compatible. Usa JSON estricto o YAML sencillo sin claves duplicadas.") from None


def _occupied(obj):
    if isinstance(obj, list):
        return any(_occupied(x) for x in obj)
    if not isinstance(obj, dict):
        return False
    return (obj.get("id") in ("synapsys-memory-harness", "synapsys-memory-stdio")
            or obj.get("serverName") == NAME or any(_occupied(x) for x in obj.values()))


def insert(raw, layout, addition, *, comments=False):
    """Return original bytes plus a single insertion, without rewriting other settings."""
    harness = layout == "harness"
    is_json = layout.startswith("opencode")
    text = (raw or b"").decode("utf-8")
    empty = not text.strip()
    if empty:
        return (text + json.dumps(addition, indent=2) + "\n").encode()
    node, data = _parse(text, is_json, cordis=harness, comments=comments)
    if node is None and not is_json:
        return (text + "\n" + json.dumps(addition, indent=2) + "\n").encode()
    if harness:
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ProfileError("Harness necesita un parche Cordis de tipo lista.")
        if _occupied(data):
            raise ProfileError("Este perfil de Harness ya contiene una conexión de Memory.")
        expected = data + addition
        item = json.dumps(addition[0])
        if node.flow_style:
            pos = node.end_mark.index - 1
            added = (", " if data else "") + item
        else:
            pos = len(text)
            added = "\n" + " " * node.start_mark.column + "- " + item + "\n"
    else:
        if not isinstance(data, dict):
            raise ProfileError("La raíz del perfil debe ser un mapa de configuración.")
        if is_json:
            mcp = data.get("mcp", {})
            if not isinstance(mcp, dict) or NAME in mcp:
                raise ProfileError("Revisa la sección MCP de OpenCode. No se sobrescriben conexiones.")
            if "servers" in mcp and layout == "opencode-flat":
                raise ProfileError("Elige OpenCode con servidores agrupados.")
            if layout == "opencode" and any(isinstance(x, dict) and x.get("type") in ("local","remote")
                                             for x in mcp.values()):
                raise ProfileError("Elige OpenCode con formato plano.")
        expected = data
        current = data
        while True:
            key, = addition
            if key not in current:
                break
            if key == NAME or not isinstance(current[key], dict):
                raise ProfileError("La entrada de Memory ya existe o el formato es incompatible.")
            current = current[key]
            addition = addition[key]
            node, = [v for k, v in node.value if k.value == key]
        item = json.dumps(addition)[1:-1]
        if node.flow_style:
            pos = node.start_mark.index + 1
            added = item + (", " if current else "")
        else:
            pos = node.start_mark.index
            added = item + "\n" + " " * node.start_mark.column
        current.update(addition)
    new = text[:pos] + added + text[pos:]
    if _parse(new, is_json, cordis=harness, comments=comments)[1] != expected:
        raise ProfileError("No se pudo conservar el perfil. No se aplicará el cambio.")
    return new.encode()


def canonical_data_digest(raw, *, cordis=False):
    """Digest of the parsed profile, insensitive to whitespace and key order.

    Used to detect real edits to other settings while tolerating hosts that
    rewrite the profile text. ``!!js`` scalars parse as tuples and are
    canonicalised like lists.
    """
    if raw is None:
        raise ProfileError("No se pudo leer el perfil.")
    try:
        _, data = _parse(raw.decode("utf-8"), False, cordis=cordis)
    except UnicodeDecodeError:
        raise ProfileError("No se pudo leer el perfil.") from None

    def canon(value):
        if isinstance(value, dict):
            return {key: canon(value[key]) for key in sorted(value)}
        if isinstance(value, (list, tuple)):
            return [canon(item) for item in value]
        return value

    return hashlib.sha256(json.dumps(canon(data), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def is_only_insert(raw, addition, *, cordis=False):
    """True when the parsed profile consists solely of ``addition``."""
    if raw is None or not isinstance(addition, list) or not addition:
        return False
    try:
        _, data = _parse(raw.decode("utf-8"), False, cordis=cordis)
    except (ProfileError, UnicodeDecodeError):
        return False
    return data == addition


def _synapsys_entries(data):
    """Indexes of top-level Cordis entries that carry a Memory connection."""
    return [i for i, entry in enumerate(data) if _occupied(entry)]


def has_insert(raw, addition, *, cordis=False):
    """True only if exactly one Memory entry is present and equals ``addition[0]``.

    Unlike a byte digest, this tolerates a host that rewrites the profile
    (re-indentation, expanded YAML) as long as the parsed entry is intact.
    Any parse failure, missing, duplicated or altered entry returns False.
    """
    if raw is None or not isinstance(addition, list) or not addition:
        return False
    try:
        _, data = _parse(raw.decode("utf-8"), False, cordis=cordis)
    except (ProfileError, UnicodeDecodeError):
        return False
    if not isinstance(data, list):
        return False
    found = _synapsys_entries(data)
    return len(found) == 1 and data[found[0]] == addition[0]


def remove_insert(raw, addition, *, cordis=False):
    """Remove the single Memory entry, preserving every other setting parsed.

    Block-style profiles are spliced by line; flow-style (JSON) profiles are
    re-serialised without the entry. Either way the result is verified by
    re-parsing: the remaining data must equal the original data without the
    entry and carry no Memory entry.
    """
    if raw is None or not isinstance(addition, list) or not addition:
        raise ProfileError("No se pudo quitar la entrada de Memory.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ProfileError("No se pudo quitar la entrada de Memory.") from None
    node, data = _parse(text, False, cordis=cordis)
    if not isinstance(data, list) or node is None:
        raise ProfileError("No se pudo quitar la entrada de Memory con seguridad.")
    found = _synapsys_entries(data)
    if node.flow_style:
        # A profile created from scratch is written as a JSON array. The
        # semantic content is what matters; re-serialise without the entry.
        if len(found) != 1 or data[found[0]] != addition[0]:
            raise ProfileError("La entrada de Memory no coincide. Se conserva el perfil.")
        expected = data[:found[0]] + data[found[0] + 1:]
        new = (json.dumps(expected, indent=2) + "\n").encode()
        try:
            _, parsed = _parse(new.decode("utf-8"), False, cordis=cordis)
        except ProfileError:
            raise ProfileError("No se pudo quitar la entrada de Memory con seguridad.") from None
        if parsed != expected or _occupied(parsed):
            raise ProfileError("No se pudo quitar la entrada de Memory con seguridad.")
        return new
    if len(found) != 1 or data[found[0]] != addition[0]:
        raise ProfileError("La entrada de Memory no coincide. Se conserva el perfil.")
    index = found[0]
    start = text.rfind("\n", 0, node.value[index].start_mark.index) + 1
    if index + 1 < len(node.value):
        end = text.rfind("\n", 0, node.value[index + 1].start_mark.index) + 1
    else:
        end = len(text)
    expected = data[:index] + data[index + 1:]
    candidates = [start - 1 if start > 0 and text[start - 1] == "\n" else start, start]
    for candidate in candidates:
        new = text[:candidate] + text[end:]
        try:
            _, parsed = _parse(new, False, cordis=cordis)
        except ProfileError:
            continue
        if parsed == expected and not _occupied(parsed):
            return new.encode()
    raise ProfileError("No se pudo quitar la entrada de Memory con seguridad.")
