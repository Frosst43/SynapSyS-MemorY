"""Pruebas locales. Ejecutar con python3 -IB test_alta.py."""
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[3] / "src")]
from synapsys_memory.broker import BrokerDaemon
from alta import crear_una_vez


class Observado(BrokerDaemon):
    fallo = None
    intentos = 0
    temporales = 0

    def _admin(self, msg):
        salida = super()._admin(msg)
        if msg["action"] == "grant" and msg["args"]["client"] == "alta-confirmada":
            self.temporales += 1
            if (salida["rights"] != ["create"] or salida["project"] != "b"
                    or msg["args"]["ttl_seconds"] != 30):
                raise AssertionError("Ámbito temporal inesperado")
            if self.fallo == "concesion":
                raise OSError("Acuse de concesión perdido")
            if self.fallo == "caducidad":
                self._sessions["a"]["deadline"] = 0
        return salida

    def _client(self, msg, *, peer_uid):
        if msg["action"] != "remember":
            return super()._client(msg, peer_uid=peer_uid)
        self.intentos += 1
        if self.fallo == "antes":
            raise OSError("Fallo de almacenamiento simulado")
        salida = super()._client(msg, peer_uid=peer_uid)
        if self.fallo == "despues":
            raise OSError("Acuse de escritura perdido")
        return salida


class PruebasAlta(unittest.TestCase):
    def setUp(self):
        entorno = patch.dict(os.environ, {"SYMEM_SYNONYMS": ""})
        entorno.start()
        self.addCleanup(entorno.stop)
        carpeta = tempfile.TemporaryDirectory(prefix="alta-h5-", dir="/tmp")
        self.addCleanup(carpeta.cleanup)
        base = Path(carpeta.name)
        self.clave = secrets.token_hex(32)
        # Sin start(). La base es efímera y no se abren sockets.
        self.b = Observado(base/"datos.db", base/"datos.sock", base/"admin.sock",
                           admin_key=self.clave)
        self.addCleanup(self.b.stop)
        self.a = self.conceder("a", "a")
        self.z = self.conceder("b", "b")

    def admin(self, accion, **args):
        return self.b._admin({"admin_key": self.clave, "action": accion, "args": args})

    def conceder(self, sesion, proyecto, derechos="read", uid=None):
        return self.admin("grant", session=sesion, client="lector", space="lab",
                          project=proyecto, rights=derechos, peer_uid=uid)["token"]

    def alta(self, **cambios):
        datos = dict(origen_sesion="a", origen_token=self.a, destino_sesion="b",
                     destino_token=self.z, espacio="lab", origen="a", destino="b",
                     texto="Nota ficticia")
        datos.update(cambios)
        return crear_una_vez(self.b, self.clave, **datos)

    def leer(self, token):
        return self.b._client({"action": "recent", "token": token}, peer_uid=os.geteuid())

    def verificar_cierre(self):
        self.assertFalse(any(s.startswith("alta-") for s in self.b._sessions))
        self.assertEqual(set(self.b._tokens.values()), set(self.b._sessions))
        self.assertEqual(len(self.b._tokens), len(self.b._sessions))

    def test_creacion_separada_y_duplicado_sin_datos(self):
        self.assertIs(self.alta(), True)
        self.verificar_cierre()
        self.assertIs(self.alta(), False)  # Simula una segunda aprobación independiente.
        self.verificar_cierre()
        self.assertEqual((self.b.intentos, self.b.temporales), (2, 2))
        self.assertEqual(self.leer(self.a), [])
        fila, = self.leer(self.z)
        self.assertEqual((fila["body"], fila["kind"], fila["title"], fila["revision"]),
                         ("Nota ficticia", "fact", "Nota compartida", 1))
        self.assertTrue(all(g["rights"] == ["read"] for g in self.admin("sessions")))

    def test_sesion_equivocada_aun_con_perfil_identico(self):
        otra = self.conceder("otra", "a")
        for cambio in (dict(origen_token=otra), dict(origen_token=self.z),
                       dict(destino_token=self.a), dict(origen_sesion="otra"),
                       dict(destino_sesion="a"), dict(espacio="otro"),
                       dict(origen="b"), dict(destino="c")):
            with self.assertRaises(PermissionError):
                self.alta(**cambio)
        self.assertEqual(self.b.temporales, 0)
        self.verificar_cierre()

    def test_derechos_uid_y_admin(self):
        amplio = self.conceder("amplio", "b", "read,create")
        ajeno = self.conceder("ajeno", "b", uid=os.geteuid()+1)
        for nombre, token in (("amplio", amplio), ("ajeno", ajeno)):
            with self.assertRaises(PermissionError):
                self.alta(destino_sesion=nombre, destino_token=token)
        self.clave = secrets.token_hex(32)
        with self.assertRaises(PermissionError):
            self.alta()
        self.assertEqual(self.b.temporales, 0)
        self.verificar_cierre()

    def test_revocacion_y_rotacion(self):
        self.admin("revoke", session="b")
        with self.assertRaises(PermissionError):
            self.alta()
        self.conceder("b", "b")
        with self.assertRaises(PermissionError):
            self.alta()
        self.assertEqual(self.b.temporales, 0)
        self.verificar_cierre()

    def test_caducidad_durante_la_concesion(self):
        self.b.fallo = "caducidad"
        with self.assertRaises(PermissionError):
            self.alta()
        self.assertEqual(self.b.intentos, 0)
        self.verificar_cierre()

    def test_fallos_y_acuse_perdido_sin_reintentos(self):
        for fallo, intentos, filas in (("concesion", 0, 0), ("antes", 1, 0), ("despues", 2, 1)):
            self.b.fallo = fallo
            with self.assertRaises(OSError):
                self.alta()
            self.verificar_cierre()
            self.assertEqual(self.b.intentos, intentos)
            self.assertEqual(len(self.leer(self.z)), filas)
            self.assertEqual(self.leer(self.a), [])


if __name__ == "__main__":
    unittest.main()
