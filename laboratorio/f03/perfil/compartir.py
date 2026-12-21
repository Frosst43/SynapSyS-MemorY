"""Control externo para dos chats registrados. No se monta en el entorno de Harness."""
from __future__ import annotations
from contextlib import contextmanager, closing
from dataclasses import dataclass, field
import hashlib, json, os, re, secrets, socketserver, sqlite3, threading, time, unicodedata
from synapsys_memory import harness_gateway as gw
from synapsys_memory.broker import _peer_uid
from synapsys_memory.secureio import strict_json_loads
from alta import crear_una_vez
from pathlib import Path
import archivo,comando,shlex
from types import MappingProxyType

def exigir(ok):
    if not ok: raise PermissionError('Operación no disponible')
def phrase(s,limit):
    exigir(type(s) is str and 0<len(s)<=limit and s==s.strip() and unicodedata.normalize("NFC",s)==s)
    exigir(all(c==' ' or unicodedata.category(c)[0] in 'LNP' for c in s))
    return s
@dataclass(frozen=True)
class Enlace:
    sid:str
    cwd:str
    sesion:str
    token:str=field(repr=False)
    espacio:str
    proyecto:str
    cliente:str
@dataclass(frozen=True)
class Propuesta:
    origen:Enlace
    destino:Enlace
    llamada:str
    texto:str
    caduca:float
    limite:float
    id:str=field(repr=False)
    @property
    def motivo(self):
        return f'Crear una nota de {self.origen.proyecto} en {self.destino.proyecto}'
    @property
    def vista(self):
        return f'{self.motivo} por una sola vez. Texto completo «{self.texto}». ¿Autorizar?'

@dataclass(frozen=True)
class Accion:
    origen:Enlace
    destino:Enlace
    llamada:str
    accion:str
    detalle:object=field(repr=False)
    caduca:float
    limite:float
    id:str=field(repr=False)
    @property
    def herramienta(self):
        return {'editar':'modificar_archivo_externo','comando':'ejecutar_comando_externo'}[self.accion]
    @property
    def motivo(self):
        tipo='Modificar un archivo' if self.accion=='editar' else 'Ejecutar un comando'
        return f'{tipo} desde {self.origen.proyecto} en {self.destino.proyecto}'
    @property
    def vista(self):
        d=self.detalle
        if self.accion=='editar':
            detalle=f'Archivo {d.ruta}. Contenido previo {json.dumps(d.antes,ensure_ascii=False)}. Sustituir por {json.dumps(d.nuevo,ensure_ascii=False)}.'
        else:
            detalle=f'Comando {shlex.join(d.argv)} en /proyecto. Solo se permite leer la copia de {d.argv[-1]}.'
        return f'{self.motivo}. {detalle} ¿Autorizar una vez?'

class Control:
    """Política confiada al anfitrión. La decisión viaja fuera del canal del modelo."""
    def __init__(self,broker,clave,lecturas,escrituras,ttl=300,*,raices=None,permisos=()):
        exigir(type(ttl) is int and 1<=ttl<=300)
        self.b,self.clave,self.ttl=broker,clave,ttl
        self.lecturas=set(lecturas)
        self.escrituras=frozenset(escrituras)
        self.chats={}
        self.pendientes={}
        self.decisiones={}
        self.usadas=set()
        self.registro=[]
        self.activaciones={'editar':0,'comando':0}
        self.permisos=frozenset(permisos)
        self.raices=MappingProxyType({k:Path(v) for k,v in (raices or {}).items()})
        self.identidades={}
        for k,r in self.raices.items():
            exigir(r.is_absolute() and r.resolve(strict=True)==r and r.is_dir() and r.stat().st_uid==os.geteuid() and (r.stat().st_mode&0o777)==0o700)
            self.identidades[k]=(r.stat().st_dev,r.stat().st_ino)
            exigir(all(r==v and k==key or (not r.is_relative_to(v) and not v.is_relative_to(r)) for key,v in self.raices.items()))
        exigir(len(set(self.identidades.values()))==len(self.raices))
    def raiz(self,x):
        key=(x.espacio,x.proyecto)
        r=self.raices.get(key)
        exigir(r is not None and r.resolve(strict=True)==r and self.identidades[key]==(r.stat().st_dev,r.stat().st_ino))
        return r
    def proponer_accion(self,sid,cwd,d):
        a=d['op']
        exigir(set(d)==({'op','destino','ruta','nuevo','llamada'} if a=='editar' else {'op','destino','argv','llamada'}))
        x,y=self.pareja(sid,cwd,d['destino'])
        exigir((x.espacio,x.proyecto,y.proyecto,a) in self.permisos)
        self.raiz(x)
        root=self.raiz(y)
        call=d['llamada']
        exigir(type(call) is str and 1<=len(call)<=180 and all(c.isprintable() for c in call))
        exigir(not self.pendientes and (sid,call) not in self.usadas and len(self.usadas)<256)
        if a=='editar':
            exigir(type(d['ruta']) is str and type(d['nuevo']) is str)
            detail=archivo.preparar(root,d['ruta'],d['nuevo'])
            exigir(detail.nuevo!=detail.antes)
        else:
            exigir(type(d['argv']) is list and all(type(arg) is str for arg in d['argv']))
            detail=comando.preparar(root,tuple(d['argv']))
        p=Accion(x,y,call,a,detail,time.time()+self.ttl,time.monotonic()+self.ttl,secrets.token_hex(24))
        self.usadas.add((sid,call))
        self.pendientes[sid]=p
        self.registro.append(dict(accion=a,fase='pendiente',origen=x.proyecto,destino=y.proyecto))
        return dict(id=p.id,motivo=p.motivo,vista=p.vista)
    def resolver_accion(self,p,choice,respuesta):
        x,y=p.origen,p.destino
        exigir((x.espacio,x.proyecto,y.proyecto,p.accion) in self.permisos)
        ack=dict(estado='cancelada',destino=y.proyecto)
        if choice=='allowed-once' and respuesta=='allowed-once':
            root=self.raiz(y)
            self.raiz(x)
            exigir(self.vigente(p))
            self.activaciones[p.accion]+=1
            if p.accion=='editar':
                archivo.aplicar(root,p.detalle)
                exigir(archivo.leer(root,p.detalle.ruta)==p.detalle.nuevo)
                ack['estado']='modificado'
            else:
                result=comando.ejecutar(root,p.detalle)
                exigir(result['exit']==0 and isinstance(result['stdout'],str) and len(result['stdout'])<=512)
                ack.update(estado='ejecutado',salida=result['stdout'],codigo=result['exit'])
        self.registro.append(dict(accion=p.accion,fase=ack['estado'],origen=x.proyecto,destino=y.proyecto))
        return ack
    def vincular(self,items):
        with self.b._lock:
            exigir(not self.chats and len(items)==2)
            a,b=items
            exigir(a.espacio==b.espacio and a.cwd!=b.cwd and a.proyecto!=b.proyecto and a.sid!=b.sid and a.sesion!=b.sesion)
            for x in items:
                exigir(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,62}',x.proyecto))
                self.validar(x)
            self.chats={x.sid:x for x in items}
    def validar(self,e):
        profile=self.datos(e,'profile')
        exigir(profile['project']==e.proyecto and profile['space']==e.espacio and profile['client']==e.cliente and profile['rights']==['read'])
        exigir(self.b._tokens.get(hashlib.sha256(e.token.encode()).digest())==e.sesion)
    def datos(self,e,op,**args):
        return self.b._client(dict(action=op,token=e.token,args=args),peer_uid=os.geteuid())
    def admin(self,op,**args):
        return self.b._admin(dict(action=op,admin_key=self.clave,args=args))
    def pareja(self,sid,cwd,destino):
        x=self.chats.get(sid)
        exigir(x is not None and x.cwd==cwd and x.proyecto!=destino)
        y=next((v for v in self.chats.values() if v.proyecto==destino),None)
        exigir(y is not None and x.espacio==y.espacio)
        self.validar(x);self.validar(y)
        return x,y
    def vigente(self,p):
        return time.monotonic()<p.limite and time.time()<p.caduca
    def limpiar(self):
        for sid,p in list(self.pendientes.items()):
            if not self.vigente(p):
                del self.pendientes[sid]
                self.decisiones.pop(p.id,None)
    def revisar(self,sid):
        with self.b._lock:
            self.limpiar()
            p=self.pendientes.get(sid)
            exigir(p is not None)
            self.validar(p.origen);self.validar(p.destino)
            return p
    def decidir(self,p,eleccion):
        # Exclusivo del cliente del propietario. No es una operación del socket.
        with self.b._lock:
            exigir(eleccion in ('allowed-once','rejected') and self.revisar(p.origen.sid)==p and p.id not in self.decisiones)
            self.decisiones[p.id]=eleccion
    def leer(self,x,y,consulta):
        permiso=(x.espacio,x.proyecto,y.proyecto,phrase(consulta,120))
        exigir(permiso in self.lecturas)
        self.lecturas.remove(permiso)
        lim=dict(limit=1,max_bytes=1024,ttl_seconds=60)
        ref=self.datos(x,'cross_query_request',source_project=y.proyecto,query=consulta,**lim)
        rid=ref['request_id']
        try:
            v=self.admin('cross_query_show',request_id=rid)
            expected=dict(state='pending',kind='single',session=x.sesion,client=x.cliente,peer_uid=os.geteuid(),space=x.espacio,recipient_project=x.proyecto,source_project=y.proyecto,query=consulta,limit=1,max_bytes=1024,policy_mode='registered')
            exigir(all(v[k]==w for k,w in expected.items()))
            self.admin('cross_query_approve',request_id=rid,review_digest=v['review_digest'])
            extracts=self.datos(x,'cross_query_collect',request_id=rid)['extracts']
            exigir(len(extracts)<=1)
        except Exception:
            try:self.admin('cross_query_cancel',request_id=rid)
            except Exception:pass
            raise
        self.registro.append(dict(accion='consulta',origen=x.proyecto,destino=y.proyecto,extractos=len(extracts)))
        return dict(proyecto=y.proyecto,extractos=extracts)
    def operar(self,sid,cwd,d):
        with self.b._lock:
            self.limpiar()
            exigir(type(d) is dict)
            op=d.get('op')
            if op in ('editar','comando'):return self.proponer_accion(sid,cwd,d)
            if op=='propio':
                exigir(set(d)=={'op','ruta','llamada'} and type(d['ruta']) is str)
                x=self.chats.get(sid)
                exigir(x is not None and x.cwd==cwd and (x.espacio,x.proyecto,x.proyecto,'propio') in self.permisos)
                self.validar(x)
                return dict(proyecto=x.proyecto,contenido=archivo.leer(self.raiz(x),d['ruta']))
            if op in ('leer','proponer'):
                exigir(set(d)=={'op','destino','texto','llamada'})
                x,y=self.pareja(sid,cwd,d['destino'])
                call=d['llamada']
                exigir(isinstance(call,str) and 1<=len(call)<=180 and all(c.isprintable() for c in call))
                if op=='leer':return self.leer(x,y,d['texto'])
                exigir((x.espacio,x.proyecto,y.proyecto) in self.escrituras and not self.pendientes)
                exigir((sid,call) not in self.usadas and len(self.usadas)<256)
                p=Propuesta(x,y,call,phrase(d['texto'],200),time.time()+self.ttl,time.monotonic()+self.ttl,secrets.token_hex(24))
                self.usadas.add((sid,call));self.pendientes[sid]=p
                self.registro.append(dict(accion='pendiente',origen=x.proyecto,destino=y.proyecto))
                return dict(id=p.id,motivo=p.motivo,vista=p.vista)
            exigir(op=='resolver' and set(d)=={'op','id','respuesta','llamada'})
            p=self.pendientes.get(sid)
            exigir(p is not None and p.origen.cwd==cwd and d['id']==p.id and d['llamada']==p.llamada)
            del self.pendientes[sid]
            choice=self.decisiones.pop(p.id,None)
            x,y=self.pareja(sid,cwd,p.destino.proyecto)
            exigir(x==p.origen and y==p.destino and self.vigente(p))
            if isinstance(p,Accion):
                return self.resolver_accion(p,choice,d['respuesta'])
            if choice!='allowed-once' or d['respuesta']!='allowed-once':
                status='cancelada'
            else:
                created=crear_una_vez(self.b,self.clave,origen_sesion=x.sesion,origen_token=x.token,destino_sesion=y.sesion,destino_token=y.token,espacio=x.espacio,origen=x.proyecto,destino=y.proyecto,texto=p.texto)
                status='creada' if created else 'sin_cambios'
            self.registro.append(dict(accion=status,origen=x.proyecto,destino=y.proyecto))
            return dict(estado=status,destino=y.proyecto)
    def cerrar(self):
        with self.b._lock:
            self.chats.clear();self.lecturas.clear();self.pendientes.clear();self.decisiones.clear()

class Envio(socketserver.StreamRequestHandler):
    def handle(self):
        s=self.server
        try:
            self.connection.settimeout(3)
            exigir(_peer_uid(self.connection)==os.geteuid())
            raw=self.rfile.readline(8193)
            exigir(len(raw)<=8192 and raw.endswith(b'\n'))
            msg=strict_json_loads(raw)
            exigir(set(msg)=={'session','workspace','proof','payload'})
            body=msg.pop('payload')
            exigir(type(body) is str and all(isinstance(v,str) and '\0' not in v for v in msg.values()))
            msg['op']='memory-share-v1-'+hashlib.sha256(body.encode()).hexdigest()
            exigir(gw._PROOF.fullmatch(msg['proof']) and gw.consume_proof(msg,s.key,s.db))
            data=s.control.operar(msg['session'],msg['workspace'],strict_json_loads(body.encode()))
            out=dict(ok=True,data=data)
        except Exception as exc:
            s.incidentes.append(type(exc).__name__)
            out=dict(ok=False)
        try:self.wfile.write(json.dumps(out).encode()+b'\n')
        except OSError:pass
class Local(socketserver.UnixStreamServer):
    def handle_error(self,*_):self.incidentes.append('transporte')
@contextmanager
def servicio(path,key,control):
    with closing(sqlite3.connect(':memory:',check_same_thread=False)) as db,Local(str(path),Envio) as s:
        os.chmod(path,0o600)
        db.execute('CREATE TABLE used_nonces(nonce BLOB PRIMARY KEY, expires INTEGER NOT NULL)')
        s.key=key;s.db=db;s.control=control;s.incidentes=[]
        thread=threading.Thread(target=s.serve_forever,args=(.1,),daemon=True)
        thread.start()
        try:yield s
        finally:
            s.shutdown();thread.join(4);control.cerrar();path.unlink(missing_ok=True)

