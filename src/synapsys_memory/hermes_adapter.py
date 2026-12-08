"""Install and verify the owner-side gateway integration for supported Hermes builds."""

import argparse
import hashlib
from importlib import resources
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

HERMES_REVISION = "8fc0374447313e276f6b9a2764bfc750190c966a"
PATCH_NAME = "hermes-8fc03744.patch"


def _packaged_patch(name=PATCH_NAME):
    return resources.files("synapsys_memory").joinpath("integrations", name).read_bytes()


def _manifest(patch):
    """The shipped full-index diff identifies both the pristine and installed file."""
    entries = {}
    for part in re.split(rb"(?m)^diff --git ", patch)[1:]:
        header = re.match(rb"a/([a-zA-Z0-9_./-]+) b/\1\n", part)
        index = re.search(rb"(?m)^index ([0-9a-f]{40})\.\.([0-9a-f]{40})(?: 100644)?$", part)
        if not header or not index:
            raise ValueError("Formato de parche de Hermes no reconocido")
        path = Path(header[1].decode("ascii"))
        if path.is_absolute() or ".." in path.parts or path in entries:
            raise ValueError("Ruta no válida en el parche de Hermes")
        entries[path] = tuple(x.decode("ascii") for x in index.groups())
    if not entries:
        raise ValueError("El paquete de Memory carece del adaptador de Hermes")
    return entries


def _git(root, *args, data=None):
    proc = subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True)
    if proc.returncode:
        raise ValueError("Git no pudo verificar o aplicar la integración de Hermes")
    return proc.stdout


def _blob(path):
    if path.resolve(strict=False) != path:
        raise ValueError("El adaptador no admite rutas enlazadas en Hermes")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "0" * 40
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("El adaptador requiere archivos normales de Hermes")
    content = path.read_bytes()
    # Full-index Git object identifier, used to identify an exact file revision.
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


def inspect_installation(root, *, install=False):
    """Idempotent. Local changes to integration files are never overwritten."""
    root = Path(root).expanduser().resolve(strict=True)
    if (os.fsdecode(_git(root, "rev-parse", "--show-toplevel")).strip() != str(root)
            or _git(root, "rev-parse", "HEAD").decode().strip() != HERMES_REVISION):
        raise ValueError("Versión de Hermes sin un adaptador verificado en este paquete de Memory")
    patch = _packaged_patch()
    entries = _manifest(patch)
    actual = {name: _blob(root / name) for name in entries}
    if all(actual[name] == installed for name, (_, installed) in entries.items()):
        return
    if not install:
        raise ValueError("El gateway de Hermes necesita instalar o reparar su adaptador de Memory")
    if any(actual[name] != original for name, (original, _) in entries.items()):
        # A previous release may have installed the same Hermes revision. Compare
        # the entire managed tree, including files untouched by the upgrade.
        for previous_release in ("rc6", "rc3", "rc2"):
            patch = _packaged_patch(f"hermes-8fc03744-from-{previous_release}.patch")
            upgrade = _manifest(patch)
            if not upgrade.keys() <= entries.keys() or any(
                new != entries[name][1] for name, (_, new) in upgrade.items()
            ):
                raise ValueError("Parche de actualización de Hermes incompatible")
            previous = {name: upgrade[name][0] if name in upgrade else installed
                        for name, (_, installed) in entries.items()}
            if actual == previous:
                break
        else:
            raise ValueError("La integración contiene cambios locales o una instalación incompleta")
    _git(root, "apply", "--check", "--whitespace=nowarn", "-", data=patch)
    _git(root, "apply", "--whitespace=nowarn", "-", data=patch)
    if any(_blob(root / name) != installed for name, (_, installed) in entries.items()):
        raise ValueError("No se pudo verificar la instalación del adaptador de Hermes")


def register_project(settings_file, project, workspace, *, writable=False, exclude=()):
    """Publish a validated workspace atomically without replacing existing assignments."""
    import fcntl
    import json
    from tempfile import NamedTemporaryFile

    from .hermes_chat import HermesChatSettings, protected_workspace_paths
    from .sandbox import load_policy
    from .secureio import canonical_path, read_private, strict_json_loads

    config = HermesChatSettings.from_file(settings_file).checked()
    registry = config.policy
    workspace = canonical_path(workspace)
    parent = registry.parent.stat()
    if parent.st_uid != os.geteuid() or stat.S_IMODE(parent.st_mode) & 0o022:
        raise ValueError("El registro de proyectos requiere un directorio privado del propietario")
    item = {"workspace": str(workspace), "read_only": not writable}
    if exclude:
        item["exclude"] = list(exclude)
    directory = os.open(registry.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        try:
            document = strict_json_loads(read_private(registry, limit=1024 * 1024))
        except FileNotFoundError:
            document = {"schema_version": 1, "projects": {}}
        if not isinstance(document, dict) or not isinstance(document.get("projects"), dict):
            raise ValueError("Registro de proyectos no válido")
        projects = document["projects"]
        if project in projects and projects[project] != item:
            raise ValueError("El identificador ya tiene una carpeta o permisos diferentes")
        projects[project] = item
        with NamedTemporaryFile(dir=registry.parent, mode="w", encoding="utf-8",
                                prefix=".projects-", delete=False) as staging:
            draft = Path(staging.name)
            try:
                json.dump(document, staging, indent=2, ensure_ascii=False)
                staging.write("\n")
                staging.flush()
                os.fsync(staging.fileno())
                load_policy(draft, project, workspace_only=True,
                            protected_paths=protected_workspace_paths(config, settings_file))
                os.replace(draft, registry)
                os.fsync(directory)
            finally:
                draft.unlink(missing_ok=True)
    finally:
        os.close(directory)


def serve(root, settings_file):
    """Replace this process with the verified gateway in its selected Hermes environment."""
    import json
    from .hermes_chat import HermesChatSettings

    root = Path(root).resolve(strict=True)
    settings_file = Path(settings_file).expanduser().absolute()
    cfg = HermesChatSettings.from_file(settings_file).checked()
    inspect_installation(root)
    if (cfg.hermes_commit != HERMES_REVISION
            or _git(cfg.hermes_source, "rev-parse", "HEAD").decode().strip() != cfg.hermes_commit):
        raise ValueError("La revisión instalada de Hermes requiere verificar el adaptador")
    facts = cfg.hermes_install / "facts.json"
    generation = Path(json.loads(facts.read_bytes())["packages"]["venv"]["environment"])
    if (generation != generation.resolve(strict=True) or generation.parent.parent != cfg.hermes_install / "environments"
            or generation.name != "venv"):
        raise ValueError("La generación activa de Hermes es incompatible")
    env = dict(os.environ, SYNAPSYS_HERMES_SETTINGS=str(settings_file),
               SYNAPSYS_HERMES_MEMORY_SITE=str(Path(__file__).resolve().parents[1]),
               SYNAPSYS_HERMES_GATEWAY_ROOT=str(root), HERMES_PYTHON_SRC_ROOT=str(root),
               HERMES_GATEWAY_NO_SUPERVISE="1")
    for key in ("PYTHONHOME", "PYTHONPATH", "HERMES_INSTALL_ROOT"):
        env.pop(key, None)
    python = str(generation / "bin/python")
    # Use the normal gateway verb. Its Webapp and child TUI resolve resources in this checkout.
    boot = Path(__file__).with_name("hermes_gateway_boot.py")
    os.execve(python, [python, "-IB", str(boot), str(root), str(facts)], env)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Adaptador de sesiones privadas de Hermes para Memory")
    cmds = parser.add_subparsers(dest="action", required=True)
    for name in ("install", "verify"):
        sub = cmds.add_parser(name)
        sub.add_argument("--hermes", required=True, type=Path, help="Checkout que ejecuta el gateway")
        if name == "install":
            sub.add_argument("--guide-profile", type=Path, metavar="CARPETA",
                             help="Activar la guía de proyectos en este perfil de Hermes")
    guide = cmds.add_parser("guide", help="Activar o retirar la guía en un perfil de Hermes")
    guide.add_argument("--profile", required=True, type=Path, help="Carpeta del perfil que contiene SOUL.md")
    guide.add_argument("--remove", action="store_true", help="Retirar el bloque de la guía")
    server = cmds.add_parser("serve", help="Ejecutar el gateway verificado en primer plano")
    server.add_argument("--hermes", required=True, type=Path, help="Checkout privado ya preparado")
    server.add_argument("--settings", required=True, type=Path)
    sub = cmds.add_parser("register", help="Añadir un proyecto al selector de Hermes")
    default = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    sub.add_argument("--settings", type=Path, default=default / "synapsys-memory/hermes-chat.json")
    sub.add_argument("project", help="Identificador de proyecto en Memory")
    sub.add_argument("workspace", type=Path, help="Directorio del proyecto")
    sub.add_argument("--writable", action="store_true", help="Permite escribir archivos en este proyecto")
    sub.add_argument("--exclude", action="append", default=[], help="Subdirectorio que ocultar al agente")
    args = parser.parse_args(argv)
    try:
        if args.action == "guide":
            from .hermes_guide import set_profile_guide
            set_profile_guide(args.profile, enable=not args.remove)
            print("Guía retirada del perfil." if args.remove else "Guía activa para nuevos chats generales del perfil.")
            return 0
        if args.action == "serve":
            serve(args.hermes, args.settings)
        if args.action == "register":
            register_project(args.settings, args.project, args.workspace,
                             writable=args.writable, exclude=args.exclude)
            print("Proyecto registrado en el selector de Hermes.")
            return 0
        inspect_installation(args.hermes, install=args.action == "install")
        if args.action == "install" and args.guide_profile:
            from .hermes_guide import set_profile_guide
            set_profile_guide(args.guide_profile, enable=True)
            print("Guía activa para nuevos chats generales del perfil.")
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("Adaptador de Hermes verificado.")
    if args.action == "install" and not args.guide_profile:
        print("Puedes activar la guía opcional desde el panel de Memory en «Guía de Hermes».")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
