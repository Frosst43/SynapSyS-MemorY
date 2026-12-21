"""Pruebas fuera de pantalla del diálogo de una sola acción, sin modelo ni datos reales."""
import os,sys,fcntl,unittest,time,tempfile
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer,Qt
from PyQt6.QtTest import QTest
import propietario

class Cancelacion(unittest.TestCase):
    def prueba(self,accion,modo):
        editar=accion=='editar'
        op=SimpleNamespace(accion=accion,herramienta='modificar_archivo_externo' if editar else 'ejecutar_comando_externo',
             origen=SimpleNamespace(proyecto='proyecto-a',espacio='prueba'),destino=SimpleNamespace(proyecto='proyecto-b'),
             detalle=SimpleNamespace(ruta='entrega.txt',antes='A.\n',nuevo='B.') if editar else SimpleNamespace(argv=('/usr/bin/wc','-l','entrega.txt')),
             caduca=time.time()+180,limite=time.monotonic()+180)
        revocado=False
        def alive():
            if revocado:raise PermissionError('revocado')
        q=propietario.DialogoAccion(op,alive)
        self.addCleanup(q.deleteLater)
        self.assertTrue(q.no.isDefault() and not q.si.isDefault() and not q.si.autoDefault())
        ejecuciones=[]
        def resolver():
            nonlocal revocado
            ejecuciones.append(modo)
            if modo=='escape':QTest.keyClick(q,Qt.Key.Key_Escape)
            elif modo=='cerrar':q.close()
            elif modo=='aceptacion_sin_boton':q.accept()
            elif modo=='revocacion':
                revocado=True
                QTest.mouseClick(q.si,Qt.MouseButton.LeftButton)
            elif modo=='caducidad_monotona':
                op.limite=time.monotonic()+2
                q.comprobar()
            elif modo=='caducidad_reloj':
                op.caduca=time.time()-1
                QTest.mouseClick(q.si,Qt.MouseButton.LeftButton)
        limite=QTimer(q)
        limite.setSingleShot(True)
        limite.timeout.connect(lambda:(ejecuciones.append('bloqueo'),q.reject()))
        limite.start(2000)
        QTimer.singleShot(12,resolver)
        try:
            self.assertEqual(q.decidir(),'rejected')
            self.assertEqual(ejecuciones,[modo])
            self.assertFalse(q.confirmada)
            self.assertFalse(q.timer.isActive())
        finally:limite.stop()

for accion in ('editar','comando'):
    for modo in ('escape','cerrar','aceptacion_sin_boton','revocacion','caducidad_monotona','caducidad_reloj'):
        setattr(Cancelacion,'test_'+accion+'_'+modo,lambda self,a=accion,m=modo:self.prueba(a,m))

if __name__=='__main__':
    os.umask(0o077)
    assert os.environ.get('QT_QPA_PLATFORM')=='offscreen' and sys.flags.isolated and __debug__
    lock=os.open(ROOT.parent/'control/carga.lock',os.O_RDONLY|os.O_NOFOLLOW)
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with tempfile.TemporaryDirectory(prefix='qt-acciones-') as home:
        os.environ.update(HOME=home,XDG_RUNTIME_DIR=home,XDG_CACHE_HOME=home,XDG_CONFIG_HOME=home)
        app=QApplication(['prueba'])
        app.setQuitOnLastWindowClosed(False)
        unittest.main(verbosity=2)

