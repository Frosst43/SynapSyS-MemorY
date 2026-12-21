#!/usr/bin/env python3
"""Build a Linux desktop installer from a Memory wheel without installing it."""

import argparse
import configparser
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile
import zipfile


def build(wheel: Path, output: Path) -> Path:
    if not shutil.which("dpkg-deb"):
        raise ValueError("Se necesita dpkg-deb para crear el instalador.")
    match = re.fullmatch(r"synapsys_memory-(\d+\.\d+\.\d+(?:rc\d+)?)-py3-none-any\.whl", wheel.name)
    if match is None:
        raise ValueError("Selecciona una rueda universal de synapsys-memory.")
    version = match[1]
    debian_version = version.replace("rc", "~rc") + "-7"
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"synapsys-memory_{version}_all.deb"
    if destination.exists():
        raise ValueError(f"El instalador ya existe en {destination}")
    with tempfile.TemporaryDirectory(prefix="synapsys-memory-deb-") as temporary:
        root = Path(temporary)
        package_root = root / "usr/lib/python3/dist-packages"
        data_prefix = f"synapsys_memory-{version}.data/data/"
        metadata_prefix = f"synapsys_memory-{version}.dist-info/"
        with zipfile.ZipFile(wheel) as archive:
            for entry in archive.infolist():
                name = PurePosixPath(entry.filename)
                if name.is_absolute() or ".." in name.parts:
                    raise ValueError("La rueda contiene una ruta no válida.")
                if entry.is_dir():
                    continue
                if entry.filename.startswith(("synapsys_memory/", metadata_prefix)):
                    target = package_root / name
                elif entry.filename.startswith(data_prefix + "share/"):
                    target = root / "usr" / entry.filename.removeprefix(data_prefix)
                else:
                    raise ValueError(f"Recurso de la rueda no reconocido {entry.filename}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(entry))
                target.chmod(0o644)
            entry_points = configparser.ConfigParser(interpolation=None)
            entry_points.read_string(archive.read(metadata_prefix + "entry_points.txt").decode("utf-8"))
        for section in ("console_scripts", "gui_scripts"):
            for name, reference in entry_points.items(section):
                module, function = reference.split(":")
                if (not re.fullmatch(r"[a-zA-Z0-9_.]+", module)
                        or not function.isidentifier() or not re.fullmatch(r"[a-z0-9-]+", name)):
                    raise ValueError("Punto de entrada no válido.")
                command = root / "usr/bin" / name
                command.parent.mkdir(parents=True, exist_ok=True)
                header = "#!/usr/bin/python3\n"
                if name in ("synapsys-memory-desktop", "synapsys-memory-native"):
                    # Load the sibling package even if the client clears the environment.
                    # Never import plugins or modules from the client's working directory.
                    header = ("#!/usr/bin/python3 -IB\nimport sys\nfrom pathlib import Path\n"
                              "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "
                              "'lib/python3/dist-packages'))\n")
                command.write_text(
                    header + f"from {module} import {function}\nraise SystemExit({function}())\n",
                    encoding="utf-8",
                )
                command.chmod(0o755)
        docs = root / "usr/share/doc/synapsys-memory"
        docs.mkdir(parents=True)
        docs.joinpath("copyright").write_text(
            "Copyright Frosst43\nLicense: Proprietary - all rights reserved\n"
            "https://github.com/Frosst43/SynapSyS-MemorY\n",
            encoding="utf-8",
        )
        files = [path for path in root.rglob("*") if path.is_file()]
        installed_size = (sum(path.stat().st_size for path in files) + 1023) // 1024
        control = root / "DEBIAN"
        control.mkdir()
        control.joinpath("control").write_text(
            f"Package: synapsys-memory\nVersion: {debian_version}\n"
            "Architecture: all\nSection: utils\nPriority: optional\n"
            "Maintainer: Frosst43 <310938143+Frosst43@users.noreply.github.com>\n"
            f"Installed-Size: {installed_size}\n"
            "Depends: python3 (>= 3.11), python3-pyside6.qtcore (>= 6.8), "
            "python3-pyside6.qtgui (>= 6.8), python3-pyside6.qtnetwork (>= 6.8), python3-pyside6.qtwidgets (>= 6.8), "
            "systemd, dbus-user-session, python3-yaml, pkexec\n"
            "Homepage: https://github.com/Frosst43/SynapSyS-MemorY\n"
            "Description: Memoria local y panel de administracion de SynapSyS\n"
            " Guarda y consulta recuerdos por proyecto en SQLite. El primer arranque\n"
            " permite configurar el servicio de usuario desde el escritorio.\n",
            encoding="utf-8",
        )
        control.joinpath("md5sums").write_text(
            "".join(
                f"{hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()}  {path.relative_to(root)}\n"
                for path in sorted(files)
            ),
            encoding="utf-8",
        )
        for directory in (root, *[path for path in root.rglob("*") if path.is_dir()]):
            directory.chmod(0o755)
        descriptor, pending = tempfile.mkstemp(prefix=".synapsys-memory-", suffix=".deb", dir=output)
        os.close(descriptor)
        staged = Path(pending)
        try:
            subprocess.run(
                ["dpkg-deb", "--root-owner-group", "--build", str(root), str(staged)],
                check=True,
            )
            staged.chmod(0o644)
            os.link(staged, destination)
        finally:
            staged.unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description="Crear el instalador gráfico Debian/Ubuntu de Memory")
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--output", type=Path, default=Path("dist"))
    args = parser.parse_args()
    try:
        result = build(args.wheel, args.output)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(result)


if __name__ == "__main__":
    main()
