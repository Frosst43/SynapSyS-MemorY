"""Prueba privada de tres ejecutables permitidos en el laboratorio H6."""
import dataclasses
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import comando

WC = "/usr/bin/wc"
SHA = "/usr/bin/sha256sum"


def margen(start=False):
    libre = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                     if line.startswith("MemAvailable:"))) // 1024
    if libre < (8192 if start else 6144):
        raise SystemExit("Sin margen de RAM")


class Contrato(unittest.TestCase):
    def setUp(self):
        margen()
        tmp = tempfile.TemporaryDirectory(prefix="orden-", dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "a"
        self.root.mkdir(mode=0o700)
        self.path = self.root / "entrega.txt"
        self.data = os.urandom(18).hex().encode() + b"\n" + os.urandom(6).hex().encode()
        self.path.write_bytes(self.data)
        self.argv = (WC, "-l", self.path.name)

    def test_tres_formas_reales_en_recinto(self):
        otro = self.root / "otro.md"
        otro.write_bytes(os.urandom(48))
        real = subprocess.Popen
        def launch(cmd, **kw):
            margen()
            self.assertEqual(cmd[0], "/usr/bin/bwrap")
            self.assertTrue(all(f in cmd for f in ("--unshare-all", "--unshare-user",
                "--disable-userns", "--new-session", "--die-with-parent", "--clearenv")))
            self.assertEqual(cmd[cmd.index("--cap-drop")+1], "ALL")
            self.assertFalse(kw["shell"])
            self.assertTrue(kw["close_fds"])
            self.assertEqual(len(kw["pass_fds"]), 1)
            self.assertEqual(cmd[cmd.index("--chdir")+1], "/proyecto")
            self.assertEqual(cmd.count("--ro-bind-data"), 1)
            self.assertNotIn("--bind", cmd)
            self.assertNotIn(str(self.root), " ".join(cmd))
            self.assertNotIn(otro.name, " ".join(cmd))
            self.assertFalse(any(x in cmd for x in ("/usr", "/proc", "/dev", "/tmp", "/home", "/run")))
            self.assertEqual(cmd[cmd.index("--")+1:], list(argv))
            return real(cmd, **kw)
        for argv, resultado in ((self.argv, "1"),
                ((WC, "-c", self.path.name), str(len(self.data))),
                ((SHA, self.path.name), hashlib.sha256(self.data).hexdigest())):
            with patch.object(comando.subprocess, "Popen", side_effect=launch) as called:
                orden = comando.preparar(self.root, argv)
                self.assertEqual(called.call_count, 0)
                self.assertEqual(orden.argv, argv)
                r = comando.ejecutar(self.root, orden)
                self.assertEqual(called.call_count, 1)
                self.assertEqual(r["exit"], 0)
                self.assertTrue(r["stdout"].split() == [resultado, self.path.name])
                self.assertTrue(r["stdout"].endswith("\n"))
                margen()
        self.assertTrue(self.path.read_bytes() == self.data)
        self.assertEqual({p.name for p in self.root.iterdir()}, {self.path.name, otro.name})

    def test_formas_no_admitidas(self):
        with patch.object(comando.subprocess, "Popen") as run:
            for argv in ([WC, "-l", "entrega.txt"], ("wc", "-l", "entrega.txt"),
                    (WC, "-w", "entrega.txt"), (WC, "-l", "entrega.txt", "otro.md"),
                    (SHA, "--", "entrega.txt"), ("sh", "-c", "entrega.txt"),
                    (WC, "-c", "../a/entrega.txt"), (WC, "-l", "./entrega.txt"),
                    (SHA, str(self.path)), (SHA, "-x.md"), (SHA, "dato.py"),
                    (SHA, "doble..md"), (SHA, "a b.txt"), (SHA, "a\n.md"),
                    (SHA, "a\0.md"), (SHA, "x;z.txt"), (SHA, "file.TXT"), (SHA,)):
                with self.assertRaises(PermissionError):
                    comando.preparar(self.root, argv)
            run.assert_not_called()

    def test_permisos_tamano_tipo_enlaces(self):
        self.path.write_bytes(b"x"*4096)
        comando.preparar(self.root, self.argv)
        self.path.write_bytes(b"x"*4097)
        with self.assertRaises(PermissionError): comando.preparar(self.root, self.argv)
        self.path.write_bytes(self.data)
        self.path.chmod(0o640)
        with self.assertRaises(PermissionError): comando.preparar(self.root, self.argv)
        self.path.chmod(0o600)
        self.root.chmod(0o750)
        with self.assertRaises(PermissionError): comando.preparar(self.root, self.argv)
        self.root.chmod(0o700)
        os.link(self.path, self.base/"link")
        with self.assertRaises(PermissionError): comando.preparar(self.root, self.argv)
        self.path.unlink()
        self.path.symlink_to(self.base/"link")
        with self.assertRaises(PermissionError): comando.preparar(self.root, self.argv)
        self.path.unlink()
        os.mkfifo(self.path, mode=0o600)
        with self.assertRaises(PermissionError): comando.preparar(self.root, self.argv)
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(PermissionError): comando.preparar(self.root, self.argv)

    def test_raiz_y_ancestros(self):
        (self.base/"alias").symlink_to(self.root)
        (self.base/"ruta").symlink_to(self.base)
        for root in (self.base/"alias", self.base/"ruta/a", self.base/"a/../a", Path("a")):
            with self.assertRaises(PermissionError): comando.preparar(root, self.argv)

    def test_cambios_y_version_reemplazada(self):
        with patch.object(comando.subprocess, "Popen") as run:
            original = comando.preparar(self.root, self.argv)
            with self.assertRaises(dataclasses.FrozenInstanceError):
                original.argv = ()
            cambiada = dataclasses.replace(original, argv=(WC, "-c", self.path.name))
            with self.assertRaises(PermissionError): comando.ejecutar(self.root, cambiada)
            self.path.write_bytes(b"y"*len(self.data))
            with self.assertRaises(PermissionError): comando.ejecutar(self.root, original)
            self.path.write_bytes(self.data)
            self.path.replace(self.base/"guardado")
            self.path.write_bytes(self.data)
            with self.assertRaises(PermissionError): comando.ejecutar(self.root, original)
            actual = comando.preparar(self.root, self.argv)
            self.root.rename(self.base/"otra")
            self.root.mkdir()
            self.path.write_bytes(self.data)
            with self.assertRaises(PermissionError): comando.ejecutar(self.root, actual)
            run.assert_not_called()

    def test_md_y_vacio(self):
        path = self.root/"informe-2.md"
        path.write_bytes(b"")
        orden = comando.preparar(self.root, (WC, "-c", path.name))
        self.assertTrue(comando.ejecutar(self.root, orden) == {"exit": 0, "stdout": "0 informe-2.md\n"})

    def test_sin_reintento_si_falla_bwrap(self):
        orden = comando.preparar(self.root, self.argv)
        with patch.object(comando.subprocess, "Popen", side_effect=OSError()) as run:
            with self.assertRaises(RuntimeError): comando.ejecutar(self.root, orden)
            self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    if not (sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and os.geteuid() != 0):
        sys.exit("Utilizar /usr/bin/python3 -IB sin privilegios")
    os.umask(0o077)
    lock = os.open(HERE.parent/"control/carga.lock", os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("Bloqueo ocupado, sin ejecutar")
    margen(True)
    unittest.main(verbosity=2)
