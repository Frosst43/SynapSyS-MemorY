"""Pruebas de permisos una sola vez. Broker real local, archivos ficticios."""
import dataclasses,os,time,tempfile,sys,secrets,unittest,threading,concurrent.futures,fcntl
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[3] / "src")]
from compartir import Enlace,Control
from synapsys_memory.broker import BrokerDaemon
import archivo,comando
YES='allowed-once'
NO='rejected'
class Acciones(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory(prefix='prueba-acciones-')
        self.addCleanup(td.cleanup)
        base=Path(td.name)
        key=secrets.token_hex(32)
        b=BrokerDaemon(base/'m.db',base/'d.sock',base/'a.sock',admin_key=key)
        self.addCleanup(b.stop)
        self.dirs={k:base/k for k in 'ab'}
        for k,r in self.dirs.items():
            r.mkdir(mode=0o700)
            (r/'entrega.txt').write_text('Control '+k+'.\n')
        rights={('lab','a','b','editar'),('lab','b','a','comando'),('lab','a','a','propio')}
        c=self.c=Control(b,key,[],[],raices={('lab',k):r for k,r in self.dirs.items()},permisos=rights)
        items=[]
        for k,r in self.dirs.items():
            g=c.admin('grant',session=k,client='prueba',space='lab',project=k,rights='read')
            items.append(Enlace(k,str(r),k,g['token'],'lab',k,'prueba'))
        c.vincular(items)
        self.edit=dict(op='editar',destino='b',ruta='entrega.txt',nuevo='Revisado.',llamada='ed')
        self.run=dict(op='comando',destino='a',argv=['/usr/bin/wc','-l','entrega.txt'],llamada='cmd')
    def send(self,sid,d):
        return self.c.operar(sid,str(self.dirs[sid]),d)
    def ask(self,sid):
        d=self.edit if sid=='a' else self.run
        req=self.send(sid,d)
        p=self.c.revisar(sid)
        self.assertEqual(req['vista'],p.vista)
        return p,dict(op='resolver',llamada=p.llamada,id=req['id'],respuesta=YES)
    def freeze(self):
        return tuple((r/'entrega.txt').read_bytes() for r in self.dirs.values())
    def test_sin_propietario(self):
        before=self.freeze()
        for k in 'ab':
            p,msg=self.ask(k)
            self.assertEqual(self.send(k,msg)['estado'],'cancelada')
        self.assertEqual(self.c.activaciones,{'editar':0,'comando':0})
        self.assertEqual(self.freeze(),before)
    def test_dos_rechazos(self):
        before=self.freeze()
        for k in 'ab':
            p,msg=self.ask(k)
            self.c.decidir(p,NO)
            with self.assertRaises(PermissionError):self.c.decidir(p,YES)
            self.assertEqual(self.send(k,msg)['estado'],'cancelada')
        self.assertEqual(self.freeze(),before)
        self.assertEqual(sum(self.c.activaciones.values()),0)
    def test_no_consentimiento_por_chat(self):
        with self.assertRaises(PermissionError):self.send('a',dict(self.edit,aprobado=True))
        with self.assertRaises(PermissionError):self.send('a',dict(op='decidir',respuesta=YES))
    def test_caduca(self):
        for k in 'ab':
            p,msg=self.ask(k);self.c.decidir(p,YES)
            with patch('compartir.time.monotonic',return_value=p.limite+1):
                with self.assertRaises(PermissionError):self.send(k,msg)
            self.assertFalse(self.c.pendientes or self.c.decisiones)
        self.assertEqual(sum(self.c.activaciones.values()),0)
    def test_revocacion(self):
        p,msg=self.ask('a');self.c.decidir(p,YES)
        self.c.admin('revoke',session='b')
        with self.assertRaises(PermissionError):self.send('a',msg)
        self.assertFalse(self.c.decisiones or self.c.pendientes)
        self.assertEqual(sum(self.c.activaciones.values()),0)
    def test_identidad_y_ruta(self):
        with self.assertRaises(PermissionError):self.c.operar('b',str(self.dirs['a']),self.run)
        for sid,d in [('a',dict(self.edit,destino='c')),('b',dict(self.edit,destino='a')),('a',dict(self.run,destino='b')),('a',dict(self.edit,destino='a'))]:
            with self.assertRaises(PermissionError):self.send(sid,d)
    def test_mutacion_de_la_propuesta(self):
        for sid in 'ab':
            p,msg=self.ask(sid)
            mod=dataclasses.replace(p.detalle,nuevo='Otro texto') if sid=='a' else dataclasses.replace(p.detalle,argv=('/usr/bin/wc','-c','entrega.txt'))
            for alter in [dataclasses.replace(p,detalle=mod),dataclasses.replace(p,destino=p.origen),dataclasses.replace(p,llamada='otra')]:
                with self.assertRaises(PermissionError):self.c.decidir(alter,YES)
            self.assertEqual(self.send(sid,msg)['estado'],'cancelada')
    def test_version_cambiada(self):
        for sid in 'ab':
            p,msg=self.ask(sid);self.c.decidir(p,YES)
            (self.dirs[p.destino.sid]/'entrega.txt').write_text('Otra versión')
            with self.assertRaises((PermissionError,ValueError)):self.send(sid,msg)
            with self.assertRaises(PermissionError):self.send(sid,msg)
            self.assertEqual((self.dirs[p.destino.sid]/'entrega.txt').read_text(),'Otra versión')
    def test_doble_respuesta_en_paralelo(self):
        for sid in 'ab':
            p,msg=self.ask(sid);self.c.decidir(p,YES)
            barrier=threading.Barrier(2)
            def responder(i):
                barrier.wait(timeout=3)
                try:return self.send(sid,msg)['estado']
                except PermissionError:return 'denegada'
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                self.assertEqual(set(pool.map(responder,range(2))),{'denegada','modificado' if sid=='a' else 'ejecutado'})
        self.assertEqual(self.c.activaciones,dict(editar=1,comando=1))
    def test_editar_no_habilita_comandos(self):
        p,msg=self.ask('a');self.c.decidir(p,YES)
        self.assertEqual(self.send('a',msg)['estado'],'modificado')
        with self.assertRaises(PermissionError):self.send('a',msg)
        with self.assertRaises(PermissionError):self.ask('a')
        q,cmd=self.ask('b')
        with self.assertRaises(PermissionError):self.send('b',msg)
        with self.assertRaises(PermissionError):self.c.decidir(p,YES)
        self.assertEqual(self.send('b',cmd)['estado'],'cancelada')
        self.assertEqual(self.c.activaciones,dict(editar=1,comando=0))
    def test_denegacion_nativa(self):
        p,msg=self.ask('b');self.c.decidir(p,YES)
        self.assertEqual(self.send('b',dict(msg,respuesta=NO))['estado'],'cancelada')
        self.assertEqual(self.c.activaciones['comando'],0)
    def test_no_simultaneas(self):
        p,msg=self.ask('a')
        with self.assertRaises(PermissionError):self.ask('b')
        self.assertEqual(self.send('a',msg)['estado'],'cancelada')
    def test_lectura_propia(self):
        d=dict(op='propio',llamada='leer',ruta='entrega.txt')
        self.assertEqual(self.send('a',d),dict(proyecto='a',contenido='Control a.\n'))
        with self.assertRaises(PermissionError):self.send('a',dict(d,destino='b'))
        with self.assertRaises(PermissionError):self.send('b',d)
if __name__=='__main__':
    os.umask(0o077)
    lock=os.open(ROOT.parent/'control/carga.lock',os.O_RDONLY|os.O_NOFOLLOW)
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    unittest.main(verbosity=2)

