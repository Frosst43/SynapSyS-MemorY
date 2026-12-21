"""Pruebas privadas. /usr/bin/python3.14 -IB test_archivo.py"""
from dataclasses import FrozenInstanceError, replace
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archivo
from archivo import aplicar, leer, preparar


ANTES = "Estado de prueba: pendiente.\n"
NUEVO = "Estado de prueba: revisado."
LINEAS = "Linea uno.\nLinea dos.\nLinea tres.\n"
RUTA = "entrega.txt"
DENEGADO = (OSError, ValueError)


def privado(ruta, texto=ANTES):
    ruta.write_bytes(texto.encode("utf-8"))
    ruta.chmod(0o600)


class PruebasArchivo(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(prefix="archivo-h6-", dir="/tmp")
        self.addCleanup(carpeta.cleanup)
        self.base = Path(carpeta.name)
        self.root = self.base / "a"
        self.root.mkdir(mode=0o700)
        self.f = self.root / RUTA
        privado(self.f)
        self.c = preparar(self.root, RUTA, NUEVO)

    def limpio(self):
        self.assertFalse(any(p.name.startswith(".h6-") for p in self.root.iterdir()))

    def test_saltos_y_cambio_atomico(self):
        for nuevo in (NUEVO, NUEVO + "\n", LINEAS, LINEAS.rstrip("\n"), "á" * 600):
            antes = self.f.read_bytes()
            identidad = self.f.stat().st_ino
            c = preparar(self.root, RUTA, nuevo)
            self.assertTrue(c.antes.encode() == antes and c.nuevo == nuevo and c.ruta == RUTA)
            self.assertTrue(c.antes not in repr(c) and c.nuevo not in repr(c))
            self.assertIsNone(aplicar(self.root, c))
            self.assertTrue(leer(self.root, RUTA) == nuevo and self.f.read_bytes() == nuevo.encode())
            self.assertNotEqual(self.f.stat().st_ino, identidad)
            self.assertEqual(stat.S_IMODE(self.f.stat().st_mode), 0o600)
            with self.assertRaises(PermissionError):
                aplicar(self.root, c)
            self.limpio()

    def test_subdirectorio_privado_y_markdown(self):
        sub = self.root / "docs"
        sub.mkdir(mode=0o700)
        privado(sub / "nota.md")
        c = preparar(self.root, "docs/nota.md", LINEAS)
        aplicar(self.root, c)
        self.assertTrue(leer(self.root, c.ruta) == LINEAS)
        sub.chmod(0o755)
        with self.assertRaises(PermissionError):
            leer(self.root, c.ruta)

    def test_propuesta_inmutable_y_sustitucion(self):
        with self.assertRaises(FrozenInstanceError):
            self.c.nuevo = LINEAS
        for c in (replace(self.c, nuevo=LINEAS), replace(self.c, antes=LINEAS),
                  replace(self.c, huella="0"*64)):
            with self.assertRaises(PermissionError):
                aplicar(self.root, c)
        self.assertTrue(leer(self.root, RUTA) == ANTES)

    def test_cambio_de_contenido_y_de_inodo_con_texto_identico(self):
        privado(self.f, LINEAS)
        with self.assertRaises(PermissionError):
            aplicar(self.root, self.c)
        self.assertTrue(leer(self.root, RUTA) == LINEAS)
        c = preparar(self.root, RUTA, NUEVO)
        sustituto = self.root / "otro.txt"
        privado(sustituto, LINEAS)
        sustituto.replace(self.f)
        with self.assertRaises(PermissionError):
            aplicar(self.root, c)
        self.assertTrue(leer(self.root, RUTA) == LINEAS)

    def test_raiz_cambiada_y_raiz_enlazada(self):
        anterior = self.base / "anterior"
        self.root.rename(anterior)
        self.root.mkdir(mode=0o700)
        privado(self.f)
        with self.assertRaises(PermissionError):
            aplicar(self.root, self.c)
        alias = self.base / "alias"
        alias.symlink_to(anterior, target_is_directory=True)
        with self.assertRaises(OSError):
            leer(alias, RUTA)
        self.assertTrue(leer(anterior, RUTA) == ANTES and leer(self.root, RUTA) == ANTES)

    def test_ausencia_y_perdida_en_el_instante_del_intercambio(self):
        intercambio = archivo._intercambiar

        def desaparecer(fd, tmp, destino):
            os.unlink(destino, dir_fd=fd)
            intercambio(fd, tmp, destino)

        with patch.object(archivo, "_intercambiar", desaparecer):
            with self.assertRaises(FileNotFoundError):
                aplicar(self.root, self.c)
        with self.assertRaises(FileNotFoundError):
            preparar(self.root, RUTA, NUEVO)
        with self.assertRaises(FileNotFoundError):
            aplicar(self.root, self.c)
        self.assertFalse(self.f.exists())
        self.limpio()

    def test_rutas_fuera_de_la_raiz_y_otras_extensiones(self):
        externo = self.base / "externo.txt"
        privado(externo)
        for nombre in ("otro.py", ".oculto.txt", "sin-extension"):
            privado(self.root / nombre)
        for ruta in ("../externo.txt", str(externo), "./entrega.txt", "a/../entrega.txt",
                     "otro.py", ".oculto.txt", "sin-extension", "a\\b.md", "a\nb.md"):
            with self.assertRaises(ValueError):
                preparar(self.root, ruta, NUEVO)
            with self.assertRaises(ValueError):
                leer(self.root, ruta)
        self.assertTrue(externo.read_bytes() == ANTES.encode())

    def test_enlaces_y_fichero_no_regular(self):
        exterior = self.base / "exterior"
        exterior.mkdir(mode=0o700)
        privado(exterior / RUTA)
        (self.root / "alias").symlink_to(exterior, target_is_directory=True)
        with self.assertRaises(OSError):
            leer(self.root, "alias/" + RUTA)
        os.link(self.f, self.base / "gemelo")
        with self.assertRaises(PermissionError):
            aplicar(self.root, self.c)
        with self.assertRaises(PermissionError):
            preparar(self.root, RUTA, NUEVO)
        self.f.unlink()
        self.f.symlink_to(exterior / RUTA)
        with self.assertRaises(OSError):
            aplicar(self.root, self.c)
        self.assertTrue(leer(exterior, RUTA) == ANTES)
        self.f.unlink()
        os.mkfifo(self.f, mode=0o600)
        with self.assertRaises(PermissionError):
            leer(self.root, RUTA)

    def test_modos_privados(self):
        self.root.chmod(0o750)
        with self.assertRaises(PermissionError):
            aplicar(self.root, self.c)
        self.root.chmod(0o700)
        self.f.chmod(0o640)
        with self.assertRaises(PermissionError):
            leer(self.root, RUTA)
        with self.assertRaises(PermissionError):
            aplicar(self.root, self.c)

    def test_limites_caracteres_invisibles_y_datos_sensibles(self):
        for texto in ("a"*601, "x\x00", "x\r\n", "a\tb", "x\u202e", "x\u200b", "x\ufe0f",
                      "a\ufeff", "token=ejemplo", "API_KEY: ejemplo", "Bearer ejemplo"):
            with self.assertRaises(ValueError):
                preparar(self.root, RUTA, texto)
            privado(self.f, texto)
            with self.assertRaises(ValueError):
                leer(self.root, RUTA)
            privado(self.f)
        for datos in (b"\xff", b"x"*2401):
            self.f.write_bytes(datos)
            with self.assertRaises(ValueError):
                leer(self.root, RUTA)

    def test_fallo_de_escritura_limpia_temporal(self):
        with patch.object(archivo.os, "fsync", side_effect=OSError("Fallo simulado")):
            with self.assertRaises(OSError):
                aplicar(self.root, self.c)
        self.assertTrue(leer(self.root, RUTA) == ANTES)
        self.limpio()


if __name__ == "__main__":
    unittest.main()
