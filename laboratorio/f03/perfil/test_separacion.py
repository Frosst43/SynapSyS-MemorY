"""Independencia de decisiones para notas, archivos y comandos. Solo datos efímeros."""
import fcntl, os, sys, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import test_compartir
from compartir import Control
from synapsys_memory.store import MemoryStore
YES='allowed-once'
NO='rejected'

class Separacion(unittest.TestCase):
    def setUp(self):
        test_compartir.Puerta.setUp(self)
        self.c.cerrar()
        root=Path(self.b.db).parent
        self.roots={('lab',s):root/s for s in 'ab'}
        self.file={}
        for (_,s),p in self.roots.items():
            p.mkdir(mode=0o700)
            self.file[s]=p/'entrega.txt'
            self.file[s].write_text(s+' inicial.\n')
        rights={('lab','a','b',op) for op in ('editar','comando')}
        self.c=Control(self.b,self.key,{('lab','a','b','hoja')},{('lab','a','b')},raices=self.roots,permisos=rights)
        self.c.vincular(self.items)
        self.operations={
            'nota':dict(op='proponer',destino='b',texto='Texto de prueba'),
            'editar':dict(op='editar',destino='b',ruta='entrega.txt',nuevo='B revisado.'),
            'comando':dict(op='comando',destino='b',argv=['/usr/bin/wc','-l','entrega.txt'])}
    def send(self,d):
        return self.c.operar('a','/a',d)
    def ask(self,name,call):
        req=self.send(dict(self.operations[name],llamada=call))
        p=self.c.revisar('a')
        self.assertEqual(p.id,req['id'])
        return p,dict(op='resolver',llamada=call,id=p.id,respuesta=YES)
    def check_state(self,allowed=None):
        self.assertFalse(self.c.decisiones or self.c.pendientes)
        self.assertEqual(set(self.b._sessions),{'a','b'})
        self.assertEqual(self.b.intentos, int(allowed=='nota'))
        self.assertEqual(self.c.activaciones,{k:int(allowed==k) for k in ('editar','comando')})
        self.assertEqual(self.file['a'].read_text(),'a inicial.\n')
        self.assertEqual(self.file['b'].read_text(),'B revisado.' if allowed=='editar' else 'b inicial.\n')
    def exercise(self,op):
        p,msg=self.ask(op,'primera')
        self.c.decidir(p,YES)
        self.assertEqual(self.send(msg)['estado'],{'nota':'creada','editar':'modificado','comando':'ejecutado'}[op])
        for name in set(self.operations)-{op}:
            with self.assertRaises(PermissionError):self.ask(name,'primera')
            other,new=self.ask(name,'nueva-'+name)
            with self.assertRaises(PermissionError):self.c.decidir(p,YES)
            with self.assertRaises(PermissionError):self.send(msg)
            self.assertEqual(self.send(new)['estado'],'cancelada')
        self.check_state(op)
    def test_nota_no_autoriza_editar_ni_ejecutar(self):
        self.exercise('nota')
    def test_editar_no_autoriza_nota_ni_comando(self):
        self.exercise('editar')
    def test_comando_no_autoriza_nota_ni_editar(self):
        self.exercise('comando')
    def test_lectura_no_autoriza_acciones(self):
        with MemoryStore(self.b.db,space='lab',project='b',actor='prueba') as store:
            store.remember('hoja verde')
        req=dict(op='leer',destino='b',texto='hoja',llamada='lectura')
        self.assertEqual(len(self.send(req)['extractos']),1)
        with self.assertRaises(PermissionError):self.send(req)
        for name in self.operations:
            _,msg=self.ask(name,name)
            self.assertEqual(self.send(msg)['estado'],'cancelada')
        self.check_state()
    def test_caducada_no_se_traslada_a_otra_solicitud_igual(self):
        for name in self.operations:
            p,old=self.ask(name,'caducada-'+name)
            with patch('compartir.time.monotonic',return_value=p.limite+1):
                with self.assertRaises(PermissionError):self.c.decidir(p,YES)
            fresh,msg=self.ask(name,'renovada-'+name)
            self.assertNotEqual(p.id,fresh.id)
            with self.assertRaises(PermissionError):self.c.decidir(p,YES)
            with self.assertRaises(PermissionError):self.send(old)
            self.assertEqual(self.send(msg)['estado'],'cancelada')
        self.check_state()
    def test_propuesta_excluye_las_otras_dos(self):
        for name in self.operations:
            p,msg=self.ask(name,name)
            for other in set(self.operations)-{name}:
                with self.assertRaises(PermissionError):self.ask(other,'op-'+other)
            self.c.decidir(p,NO)
            self.assertEqual(self.send(msg)['estado'],'cancelada')
        self.check_state()

if __name__=='__main__':
    os.umask(0o077)
    lock=os.open(ROOT.parent/'control/carga.lock',os.O_RDONLY|os.O_NOFOLLOW)
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    unittest.main(verbosity=2)

