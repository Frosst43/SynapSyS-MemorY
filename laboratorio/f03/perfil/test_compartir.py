"""Pruebas con sesiones efímeras del broker real y decisiones inyectadas solo en esta suite."""
import os,sys,unittest,dataclasses,secrets,tempfile,threading,concurrent.futures,logging
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_alta
from compartir import Control,Enlace
from synapsys_memory.cross_query import CrossQueryPolicy
from synapsys_memory.store import MemoryStore
class Puerta(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        tmp=tempfile.TemporaryDirectory(prefix='h5-permisos-')
        self.addCleanup(tmp.cleanup)
        p=Path(tmp.name)
        self.key=secrets.token_hex(32)
        policy=CrossQueryPolicy({('lab',k):'grupo' for k in 'ab'},frozenset({('lab','a','b')}))
        self.b=test_alta.Observado(p/'datos.db',p/'d.sock',p/'a.sock',admin_key=self.key,cross_query_policy=policy)
        self.addCleanup(self.b.stop)
        self.c=Control(self.b,self.key,{('lab','a','b','hoja')},{('lab','a','b')})
        self.items=[]
        for k in 'ab':
            g=self.c.admin('grant',session=k,client='lector',space='lab',project=k,rights='read')
            self.items.append(Enlace(k,'/'+k,k,g['token'],'lab',k,'lector'))
        self.c.vincular(self.items)
        self.p=dict(op='proponer',destino='b',texto='Nota de prueba',llamada='llamada')
    def prop(self):
        return self.c.operar('a','/a',self.p)
    def event(self):
        r=self.prop()
        return dict(op='resolver',llamada=self.p['llamada'],id=r['id'],respuesta='allowed-once')
    def resolve(self,d):
        return self.c.operar('a','/a',d)
    def count(self,n):
        self.assertEqual(self.b.intentos,n)
        self.assertFalse(any(k.startswith('alta-') for k in self.b._sessions))
    def test_sin_decision(self):
        d=self.event()
        self.assertEqual(self.resolve(d)['estado'],'cancelada')
        self.count(0)
    def test_doble_confirmacion(self):
        d=self.event()
        p=self.c.revisar('a')
        self.c.decidir(p,'allowed-once')
        self.count(0)
        self.assertEqual(self.resolve(dict(d,respuesta='rejected'))['estado'],'cancelada')
        self.count(0)
    def test_rechazo_inmutable(self):
        d=self.event();p=self.c.revisar('a')
        self.c.decidir(p,'rejected')
        with self.assertRaises(PermissionError):self.c.decidir(p,'allowed-once')
        self.assertEqual(self.resolve(d)['estado'],'cancelada')
        with self.assertRaises(PermissionError):self.resolve(d)
        self.count(0)
    def test_texto_y_destino_fijos(self):
        self.event();p=self.c.revisar('a')
        for q in (dataclasses.replace(p,texto='Otra nota'),dataclasses.replace(p,destino=p.origen),dataclasses.replace(p,llamada='c')):
            with self.assertRaises(PermissionError):self.c.decidir(q,'allowed-once')
        self.count(0)
    def test_caducidad_antes_de_aprobar(self):
        self.event();p=self.c.revisar('a')
        with patch('compartir.time.monotonic',return_value=p.limite+1):
            with self.assertRaises(PermissionError):self.c.decidir(p,'allowed-once')
        self.assertFalse(self.c.pendientes);self.count(0)
    def test_caducidad_despues_de_aprobar(self):
        d=self.event();p=self.c.revisar('a');self.c.decidir(p,'allowed-once')
        with patch('compartir.time.time',return_value=p.caduca+1):
            with self.assertRaises(PermissionError):self.resolve(d)
        self.assertFalse(self.c.decisiones);self.count(0)
    def test_direccion_no_autorizada(self):
        for sid,cwd,dest in [('b','/b','a'),('a','/b','b'),('a','/a','a'),('a','/a','c'),('c','/a','b')]:
            with self.assertRaises(PermissionError):self.c.operar(sid,cwd,dict(self.p,destino=dest))
        self.count(0)
    def test_texto_ambiguo(self):
        for val in ('',' x','a\nb','x\u202eabc','x\u200b','x'*201,None):
            with self.assertRaises(PermissionError):self.resolve(dict(self.p,texto=val))
        self.count(0)
    def test_sin_campos_extra_ni_aprobar_por_socket(self):
        for val in (dict(self.p,aceptar=True),dict(self.p,op='decidir'),dict(self.p,proyecto='c')):
            with self.assertRaises(PermissionError):self.resolve(val)
        self.count(0)
    def test_cancelado_en_paralelo(self):
        d=self.event();p=self.c.revisar('a')
        self.c.decidir(p,'allowed-once')
        self.c.admin('revoke',session='b')
        with self.assertRaises(PermissionError):self.resolve(d)
        self.count(0)
    def test_revocar_origen(self):
        d=self.event();p=self.c.revisar('a');self.c.decidir(p,'allowed-once')
        self.c.admin('revoke',session='a')
        with self.assertRaises(PermissionError):self.resolve(d)
        self.count(0)
    def test_no_reutilizable(self):
        d=self.event();p=self.c.revisar('a');self.c.decidir(p,'allowed-once')
        with self.assertRaises(PermissionError):self.resolve(dict(d,id='otro'))
        with self.assertRaises(PermissionError):self.resolve(dict(d,llamada='otra'))
        with self.assertRaises(PermissionError):self.c.operar('b','/b',d)
        self.assertEqual(self.resolve(d),{'estado':'creada','destino':'b'})
        with self.assertRaises(PermissionError):self.resolve(d)
        with self.assertRaises(PermissionError):self.prop()
        self.p['llamada']='nueva'
        self.assertEqual(self.resolve(self.event())['estado'],'cancelada')
        self.count(1)
    def test_respuestas_concurrentes(self):
        d=self.event();self.c.decidir(self.c.revisar('a'),'allowed-once')
        barrier=threading.Barrier(2)
        def once(i):
            barrier.wait(timeout=3)
            try:return self.resolve(d)['estado']
            except PermissionError:return 'sin_permiso'
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(once,range(2))),['creada','sin_permiso'])
        self.count(1)
    def test_busqueda_delimitada(self):
        with MemoryStore(self.b.db,space='lab',project='b',actor='prueba') as store:
            store.remember('hoja verde')
            store.remember('otro recuerdo')
        req=dict(op='leer',destino='b',texto='hoja',llamada='lectura')
        with self.assertRaises(PermissionError):self.resolve(dict(req,texto='otro'))
        self.assertEqual(self.resolve(req),dict(proyecto='b',extractos=['hoja verde']))
        with self.assertRaises(PermissionError):self.resolve(req)
        self.assertEqual(self.c.admin('cross_query_list'),[])
        self.count(0)
    def test_perdida_del_acuse(self):
        d=self.event();self.c.decidir(self.c.revisar('a'),'allowed-once')
        self.b.fallo='despues'
        with self.assertRaises(OSError):self.resolve(d)
        with self.assertRaises(PermissionError):self.resolve(d)
        self.count(1)
    def test_cierre(self):
        d=self.event();self.c.decidir(self.c.revisar('a'),'allowed-once');self.c.cerrar()
        with self.assertRaises(PermissionError):self.resolve(d)
        self.count(0)
if __name__=='__main__':unittest.main(verbosity=2)

