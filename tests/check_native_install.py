"""Offline test of an explicitly supplied local wheel in a temporary directory."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


def main():
    wheel = Path(sys.argv[1]).resolve(strict=True)
    if wheel.suffix != ".whl" or not wheel.name.startswith("synapsys_memory-"):
        raise ValueError("Expected the SynapSyS-MemorY wheel")
    if os.environ.get("QT_QPA_PLATFORM", "").lower() in {"offscreen", "minimal", "vnc"}:
        raise RuntimeError("Run on a desktop")
    tests = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="symem install ") as folder:
        root = Path(folder).resolve()
        target = root / "package"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PIP_CONFIG_FILE=os.devnull)
        subprocess.run([sys.executable, "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
                        "install", "--no-cache-dir", "--no-index", "--no-deps", "--no-compile",
                        "--target", str(target), str(wheel)], check=True, cwd=root, env=env)
        suffix = ".exe" if os.name == "nt" else ""
        panel, = target.rglob("synapsys-memory-panel" + suffix)
        command = panel.with_name("synapsys-memory-native" + suffix)
        env["PYTHONPATH"] = os.pathsep.join([str(target), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
        env["SYMEM_TEST_CONNECTOR"] = str(command)
        for args in ([str(panel)], [str(panel), "--portable"], [str(command)]):
            subprocess.run([*args, "--help"], check=True, cwd=root, env=env, timeout=30)
        code = ("import sys,unittest, pathlib, synapsys_memory, PySide6.QtNetwork; "
                "assert pathlib.Path(synapsys_memory.__file__).resolve().is_relative_to(pathlib.Path(sys.argv.pop(1))); "
                "sys.path.append(sys.argv.pop(1)); unittest.main(module=None)")
        cases = ["test_platforms"]
        if os.name == "nt":
            cases.extend("test_store_portability.StorePortabilityTests." + name for name in (
                "test_windows_rejects_shared_database_sidecar_and_backup_parent",
                "test_windows_refuses_alternate_streams_and_device_names"))
        subprocess.run([sys.executable, "-B", "-c", code, str(target), str(tests), "-v", *cases],
                       check=True, env=env, cwd=root, timeout=120)
    print("PASS", sys.platform, sys.version.split()[0], "temporary installation removed")


if __name__ == "__main__":
    main()
