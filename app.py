import operaciones as ops
import os,json,random,secrets,sqlite3,io,re
from pathlib import Path
from datetime import datetime,timedelta,timezone
from contextlib import contextmanager,closing
from flask import Flask,request,session,render_template,jsonify,send_file,abort
from itsdangerous import URLSafeTimedSerializer
root=Path(__file__).parent
app=Flask(__name__)
db=os.getenv('DATABASE_URL')
cloud=bool(os.getenv('VERCEL'))
key=os.getenv('SECRET_KEY')
if cloud and not (key and db and os.getenv('ADMIN_PIN')):raise RuntimeError('Falta configurar producción')
if not key:
 f=root/'local.key'
 if not f.exists():f.write_text(secrets.token_hex(32))
 key=f.read_text()
app.secret_key=key
app.permanent_session_lifetime=timedelta(days=30)
app.config['SESSION_REFRESH_EACH_REQUEST']=False
@app.get('/manifest.webmanifest')
def manifest():
 return jsonify(name='Cartas · Territorio',short_name='Cartas',display='standalone',start_url='/',theme_color='#103f37',background_color='#f4f5ee',icons=[dict(src=f'/static/icon{i}.png',sizes=f'{i}x{i}',type='image/png') for i in (192,512)])
app.config.update(SESSION_COOKIE_SECURE=cloud,SESSION_COOKIE_SAMESITE='Strict',MAX_CONTENT_LENGTH=5000000)
sign=URLSafeTimedSerializer(key,salt='bloque')
def now():return datetime.now(timezone(timedelta(hours=-5))).isoformat(timespec='seconds')
def check(ok,msg):
 if not ok:abort(400,msg)
@app.errorhandler(400)
def error(e):return e.description,400

def order(keys):
 groups={}
 for k in keys:groups.setdefault(k.split('-')[0],[]).append(k)
 for g in groups.values():random.shuffle(g)
 out=[]
 while groups:
  towers=list(groups)
  random.shuffle(towers)
  for t in towers:
   out.append(groups[t].pop())
   if not groups[t]:del groups[t]
 return out

def community(c):
 return dict(base=c,address='',normal=order([k for k,v in c.items() if not v[0]]),
 late=order([k for k,v in c.items() if v[0]==1]),sequence=[],cycle=1,pos=0,turn=0,
 done=[k for k,v in c.items() if v[0]==3])
def initial():
 data=json.loads((root/'base.json').read_text(encoding='utf8-sig'.replace('utf8','utf-8')))
 s=dict(places={n:community(c) for n,c in data.items()},blocks=[],packs=0,log=[])
 for n,c in data.items():
  for k,v in c.items():
   if v[0]==2:block(s,n,[k],'Histórica',1,'Impresa',v[1])
 return s
def block(s,n,keys,person,cycle,status='Asignada',date=None):
 b=dict(id=len(s['blocks'])+1,pack=s['packs'],name=n,keys=keys,person=person,cycle=cycle,status=status,dates={status:date or now()})
 s['blocks'].append(b)
 return b

@contextmanager
def state(write=False):
 if db:
  import psycopg
  con=psycopg.connect(db,prepare_threshold=None)
 else:con=sqlite3.connect(root/'territorio-v2.db',timeout=15)
 with closing(con):
  if not db:con.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
  con.execute('CREATE TABLE IF NOT EXISTS territorio(id integer primary key, valor text)')
  param='%s' if db else '?'
  if db:con.execute('SELECT pg_advisory_xact_lock(812351)')
  row=con.execute('SELECT valor FROM territorio WHERE id=1').fetchone()
  s=json.loads(row[0]) if row else initial()
  changed=reserve_historical(s)
  for user in s.get('users',{}).values():
   if user.get('active') and user.get('hash') and user.get('until'):
    user['until']=None
    changed=True
  yield s
  if write or not row or changed:con.execute('INSERT INTO territorio VALUES(1,'+param+') ON CONFLICT(id) DO UPDATE SET valor=excluded.valor',(json.dumps(s),))
  con.commit()

def reserve_historical(s):
 changed=False
 for b in s['blocks']:
  if b['pack']!=0 or b['status']!='Impresa' or b['person']!='Histórica':continue
  c=s['places'][b['name']]
  if c['cycle']!=1 or any(c['base'][k][0]!=2 or k in c['done'] for k in b['keys']):continue
  c['late'].extend(k for k in b['keys'] if k not in c['late'])
  b['status']='Reserva histórica'
  s['log'].append([now(),'Sistema',b['id'],'Impresión histórica sin entrega confirmada. Devuelta a reserva final.'])
  changed=True
 return changed

def cancel_draft(s,pack,stamp,actor):
 blocks=[b for b in s['blocks'] if b['pack']==pack]
 check(pack and pack==s['packs'] and blocks and blocks[0]['dates']['Asignada']==stamp
       and all(b['status']=='Asignada' for b in blocks),'Actualiza. Solo puedes anular el último borrador sin enviar.')
 for b in reversed(blocks):
  c=s['places'][b['name']]
  keys=b['keys']
  if b['cycle']==1:
   check(c['sequence'][-len(keys):]==keys,'Revisa la secuencia del conjunto')
   del c['sequence'][-len(keys):]
   queue=c['late'] if c['base'][keys[0]][0] in (1,2) else c['normal']
   queue[:0]=keys
  else:
   c['pos']-=len(keys)
  c['turn']-=1
  s['blocks'].pop()
 s['packs']-=1
 s['log'].append([now(),actor,pack,'Borrador anulado. Direcciones devueltas a la cola.'])

def generate(s,person,size=10):
 check(size in (5,10),'Selecciona cinco o diez cartas')
 check(person in ['Milena','Liliana'],'Elige una encargada')
 s['packs']+=1
 used=set()
 for _ in range(size//5):
  places=s['places']
  normal=any(c['normal'] for c in places.values())
  options=[]
  for n,c in places.items():
   if n in used:continue
   if c['normal'] or (c['late'] and not normal) or len(c['done'])==len(c['base']) or (c['cycle']>1 and c['pos']<len(c['sequence'])):
    options.append(n)
  if not options:break
  last={b['name']:b['id'] for b in s['blocks'] if b['pack']}
  n=min(options,key=lambda n:(last.get(n,0),list(places).index(n)))
  used.add(n)
  c=places[n]
  if len(c['done'])==len(c['base']):
   if c['cycle']==1:
    seen=set(c['sequence'])
    c['sequence']+=order([k for k in c['base'] if k not in seen])
   c.update(cycle=c['cycle']+1,done=[],pos=0)
  if c['cycle']==1:
   queue=c['normal'] or c['late']
   keys=queue[:5]
   del queue[:5]
   c['sequence']+=keys
  else:
   keys=c['sequence'][c['pos']:c['pos']+5]
   c['pos']+=len(keys)
  c['turn']+=1
  block(s,n,keys,person,c['cycle'])
 check(used,'No hay bloques disponibles. Confirma entregas pendientes.')
 return s['packs']

steps=['Asignada','En impresión','Impresa','En camino','Entregada']
def advance(s,b,target,who):
 check(b['status'] in steps and target in steps and steps.index(target)==steps.index(b['status'])+1,'El estado cambió. Actualiza la pantalla.')
 b['status']=target
 b['dates'][target]=now()
 if target=='Entregada':s['places'][b['name']]['done']+=b['keys']
 s['log'].append([now(),who,b['id'],target])

def summary(s):
 rows=[]
 for n,c in s['places'].items():
  total=len(c['base'])
  first=total if c['cycle']>1 else len(c['done'])
  rows.append(dict(name=n,total=total,first=first,done=len(c['done']),cycle=c['cycle'],late=len(c['late']),address=c['address']))
 since=(datetime.fromisoformat(now())-timedelta(days=30)).isoformat()
 months={}
 rate=0
 for b in s['blocks']:
  for stamp in ops.receipts(b).values():
   month=stamp[:7]
   months[month]=months.get(month,0)+1
   if b['cycle']==1 and stamp>=since:rate+=1
 return dict(rows=rows,rate=rate,packs=s['packs'],months=months)

def inventory(s,n):
 c=s['places'][n]
 result={k:['Entregada' if k in c['done'] else 'Reserva' if k in c['late'] else 'Disponible','','','Antes de diciembre de 2026' if c['cycle']==1 and v[0]==3 else ''] for k,v in c['base'].items()}
 for b in s['blocks']:
  if b['name']==n and b['cycle']==c['cycle'] and b['status']!='Reserva histórica':
   for k in b['keys']:
    date=ops.receipts(b).get(k,'')
    result[k]=['Entregada' if date else ('En pausa' if b.get('pause') else b['status']),b['person'],b['pack'],date]
 return result

def backup(s):
 from openpyxl import Workbook
 w=Workbook()
 a=w.active
 a.title='Resumen'
 a.append(['Conjunto','Total','Primera cobertura','Ciclo','Entregadas del ciclo','Reserva','Dirección'])
 sheet=w.create_sheet('Cartas')
 sheet.append(['Conjunto','Torre','Apartamento','Estado','Responsable','Paquete','Fecha entrega','Entregada','Fecha original','Marca original','Ciclo'])
 for row in summary(s)['rows']:
  n=row['name']
  a.append([n,row['total'],row['first'],row['cycle'],row['done'],row['late'],row['address']])
  for k,v in inventory(s,n).items():
   old,date=s['places'][n]['base'][k]
   sheet.append([n,*k.split('-'),*v,'X' if v[0]=='Entregada' else '',date,['','Asignada','Impresa','Entregada'][old],row['cycle']])
 h=w.create_sheet('Historial')
 h.append(['Paquete','Bloque','Responsable','Conjunto','Ciclo','Torre-Apto','Estado',*steps,'Repartidor','Pausa desde','Motivo'])
 for b in s['blocks']:
  if not b['pack'] or b['status']=='Asignada':continue
  h.append([b['pack'],b['id'],b['person'],b['name'],b['cycle'],', '.join(b['keys']),b['status'],*[b['dates'].get(t,'') for t in steps],b.get('driverName',''),b.get('pause',{}).get('at',''),b.get('pause',{}).get('reason','')])
 for ws in w:
  ws.freeze_panes='B2'
  ws.auto_filter.ref=ws.dimensions
  for cell in ws[1]:ws.column_dimensions[cell.column_letter].width=42 if cell.value=='Torre-Apto' else 28
 signed=ops.snapshot(s,key)
 hidden=w.create_sheet('Recuperación')
 hidden.sheet_state='veryHidden'
 for i in range(0,len(signed),24000):hidden.append([signed[i:i+24000]])
 audit=w.create_sheet('Movimientos')
 for row in s['log']:audit.append(row)
 buf=io.BytesIO()
 w.save(buf)
 buf.seek(0)
 return send_file(buf,download_name='copiade seguridad cartas '+now()[:10]+'.xlsx',as_attachment=True)
@app.get('/')
def home():return render_template('index.html')
@app.after_request
def protect(r):
 r.headers['Cache-Control']='no-store'
 r.headers['Referrer-Policy']='no-referrer'
 r.headers['X-Frame-Options']='DENY'
 return r
@app.post('/api')
def api():
 d=request.get_json()
 op=d['op']
 role=session.get('role')
 if op=='login':
  pins={'Admin':os.getenv('ADMIN_PIN'),'Consulta':os.getenv('VIEW_PIN'),'Seguimiento':os.getenv('CONTROL_PIN'),'Milena':os.getenv('MILENA_PIN'),'Liliana':os.getenv('LILIANA_PIN')}
  if not cloud and not pins['Admin']:pins['Admin']='local'
  role=next((k for k,v in pins.items() if v and secrets.compare_digest(v.strip().encode(),str(d['pin']).encode())),None)
  check(role,'Acceso incorrecto')
  session.clear()
  session.permanent=True
  session['role']=role
 if op=='exit':session.clear();return {}
 token=d.get('token') or (session.get('courier') if not role and op!='accept' else None)
 if token:
  try:bid=sign.loads(token)
  except Exception:
   session.pop('courier',None)
   abort(400,'Enlace inválido. Recarga o solicita otro.')
  if not role:
   session.permanent=True
   session['courier']=token
  role='Mensajero'
 if not role and op!='accept':return {},401
 with state(op not in ('read','inventory','link','excel','preview')) as s:
  role,actor=ops.identity(s,d,role,now)
  manager=role in ('Admin','Gestor')
  admin=manager
  viewer=role in ('Consulta','Seguimiento')
  tracking=role=='Seguimiento'
  if viewer:
   dispatch=tracking and op=='next' and d.get('target')=='En camino'
   check(dispatch or op in ('read','login','accept','inventory'),'Este perfil solo puede consultar información')
  printer=role in ('Milena','Liliana')
  requests=s.setdefault('requests',[])
  if op=='request':
   count=d.get('count')
   check(printer and type(count) is int and 1<=count<=50,'Solicita entre 1 y 50 paquetes')
   check(len(requests)==d.get('version'),'Actualiza tus solicitudes')
   stamp=now()
   requests.append(dict(id=len(requests)+1,person=role,count=count,date=stamp))
   s['log'].append([stamp,actor,0,f'Solicitud de {count} paquetes para {role}'])
  elif op=='prepare':
   check(manager,'Solo gestión')
   ticket=next((r for r in requests if r['id']==d.get('requestId')),None)
   check(ticket and d.get('packs')==s['packs'],'Actualiza antes de preparar')
   missing=ticket['count']-sum(b.get('requestId')==ticket['id'] for b in s['blocks'])
   check(missing>0,'Solicitud ya preparada')
   for _ in range(missing):
    pack=generate(s,ticket['person'],5)
    b=s['blocks'][-1]
    check(len(b['keys'])==5,'Hay un grupo incompleto. Revisa la disponibilidad antes de continuar.')
    b['requestId']=ticket['id']
    s['log'].append([now(),actor,0,f"Paquete {pack} · solicitud {ticket['id']} de {ticket['person']}"])
  users=s['users']
  if op=='disable':
   abort(400,'Solo la renovación reemplaza un enlace. Actualiza la página.')
  if op=='restoreLegacyLink':
   check(role=='Admin','Solo superadministrador')
   uid=d.get('uid')
   user=users.get(uid,{})
   check(ops.legacy_disabled(user),'El acceso cambió o no admite recuperación')
   token=d.get('original','')
   check(isinstance(token,str) and re.fullmatch(r'[A-Za-z0-9_-]{43}',token),'Formato de invitación anterior incorrecto')
   digest=ops.digest(token)
   check(not any(u.get('hash')==digest for u in users.values()),'El enlace ya está asociado a otro perfil')
   user.update(active=True,hash=digest,until=None,version=secrets.token_hex(12))
   s['log'].append([now(),actor,uid,'Enlace anterior vinculado por administración'])
   return dict(ok=True)
  if op in ('invite','showLink','shared','restrict'):
   uid=d.get('uid')
   user=users.get(uid,{})
   check(manager and (role=='Admin' or (user.get('role')!='Gestor' and d.get('profile')!='Gestor')),'Acceso reservado al superadministrador')
   check(user or (not uid and op=='invite'),'Perfil desconocido')
   if op=='restrict':
    blocked=d.get('blocked')
    check(user['role']=='Repartidor' and isinstance(blocked,list) and all(n in s['places'] for n in blocked),'Revisa los conjuntos')
    check(user.get('blocked',[])==d.get('previous',[]),'Las restricciones cambiaron. Actualiza la pantalla.')
    user['blocked']=sorted(set(blocked))
    for b in s['blocks']:
     if b.get('planned')==uid and b['name'] in blocked:
      b.pop('planned')
      s['log'].append([now(),actor,b['id'],'Previsión retirada por restricción · '+user['name']])
    s['log'].append([now(),actor,uid,'Restricciones de '+user['name']+' · '+(', '.join(user['blocked']) or 'Sin restricciones')])
    return dict(ok=True)
   if op=='invite':
    if d.get('profile')=='Consulta':
     check(user.get('role')=='Consulta','Usa Seguimiento para nuevas altas')
    if role=='Gestor' and uid:
     check(d.get('profile',user['role'])==user['role'],'Solo el superadministrador cambia roles')
    return ops.manage(s,d,now,key,actor)
   check(ops.link_active(user) and user.get('created'),'Renueva el enlace para continuar')
   token=ops.personal_link(key,uid,user)
   check(ops.digest(token)==user.get('hash'),'Enlace reemplazado')
   if op=='shared':
    check(token==d.get('invite'),'El enlace cambió. Vuelve a abrirlo.')
    user['shared']=now()
    s['log'].append([user['shared'],actor,uid,'Enlace compartido · '+user['name']+' · creado '+user['created']])
    return dict(ok=True)
   return dict(uid=uid,invite=token,until=None)
  if op in ('preview','restore'):
   check(role=='Admin','Solo superadministrador')
   saved=ops.recover(d['file'],key)
   if op=='preview':return dict(packs=saved['packs'],done=sum(len(c['done']) for c in saved['places'].values()))
   check(d.get('revision')==ops.digest(json.dumps(s['log'])+str(s['packs'])),'Actualiza antes de restaurar')
   s['previous']=ops.snapshot(s,key)
   saved.setdefault('requests',[])
   s.update(saved)
   s['epoch']=secrets.token_hex(12)
   s['log'].append([now(),actor,0,'Restauración Excel'])
  if op=='rollback':
   check(role=='Admin' and s.get('previous'),'No hay restauración anterior')
   from itsdangerous import URLSafeSerializer
   s.update(URLSafeSerializer(key,salt='respaldo-v2').loads(s.pop('previous')))
   s['epoch']=secrets.token_hex(12)
   s['log'].append([now(),actor,0,'Restauración revertida'])
  if role=='Mensajero':
   check(isinstance(bid,list) and len(bid)==3 and bid[0]==s.get('epoch','') and 0<bid[1]<=len(s['blocks']),'Solicita un enlace nuevo')
   blocks=[s['blocks'][bid[1]-1]]
   check(bid[2]==blocks[0].get('serial',0),'Enlace revocado')
  elif role=='Repartidor':
   blocks=[b for b in s['blocks'] if b.get('driver')==session['uid'] and b['status'] in ('En camino','Entregada')]
  else:blocks=[b for b in s['blocks'] if admin or viewer or (b['person']==role and b['status']!='Asignada')]
  if op in ('return','transfer','pause','resume','back','driver','undo','next','link','renewLink'):
   b=next((x for x in blocks if x['id']==d['id']),None)
   check(b and (not b.get('pause') or op=='resume'),'Bloque pausado o no disponible')
  if op=='plan':
   abort(400,'Solo se asignan paquetes impresos. Actualiza la página.')
  if op in ('return','transfer'):
   returning=op=='return'
   if returning:
    check(role in ('Repartidor','Mensajero') and b['status']=='En camino','Solo puedes devolver los paquetes que tienes en camino')
    reason=d.get('reason','').strip()
    check(0<len(reason)<=250,'Indica el motivo de la devolución')
   else:
    check((printer or manager) and b['status']=='Impresa' and not b.get('custody'),'El paquete ya cambió de responsable')
    reason=''
   receiver=users.get(d.get('uid'))
   check(receiver and receiver['active'] and receiver['role']=='Seguimiento','Selecciona una persona de Seguimiento')
   stamp=now()
   event=dict(name=receiver['name'],uid=d['uid'],at=stamp,actor=actor,reason=reason)
   if returning:
    event['previousDriver']=b.pop('driverName','')
    event['dispatched']=b['dates'].pop('En camino')
    b.pop('driver',None)
    b['status']='Impresa'
    b['serial']=b.get('serial',0)+1
   b['custody']=event
   b.setdefault('transfers',[]).append(event)
   label='Devolución' if returning else 'Entrega a seguimiento'
   s['log'].append([stamp,actor,b['id'],f"{label} · {receiver['name']} · {reason}"])
   if returning:
    blocks=[x for x in blocks if x['id']!=b['id']]
    if role=='Mensajero':
     session.pop('courier',None)
     return jsonify(returned=True)
  elif op in ('pause','resume','back'):
   check(op!='back' or not b.get('custody'),'El paquete está en seguimiento')
   undo_print=printer and op=='back' and b['status']=='Impresa'
   check(manager or undo_print,'Solo puedes deshacer tu impresión antes del reparto')
   ops.control(s,b,d,actor,now(),steps)
  elif op=='driver':
   check((admin or role in ('Milena','Liliana')) and b['status']=='En camino','Sin permiso')
   check(d.get('uid'),'Selecciona un repartidor registrado')
   ops.assign_driver(s,b,d,actor,now())
  elif op=='undo':
   abort(400,'Las entregas confirmadas son definitivas')
  elif op=='phones':
   check(role=='Admin','Sin permiso')
   phones={p:re.sub(r'[ +()-]','',d[p]) for p in ['Milena','Liliana']}
   check(all(not v or re.fullmatch('[1-9][0-9]{7,14}',v) for v in phones.values()),'Usa el indicativo del país y el número completo')
   s['phones']=phones
  elif op=='cancel':
   check(manager,'Sin permiso')
   cancel_draft(s,d['pack'],d['stamp'],actor)
   blocks=s['blocks']
  elif op=='send':
   pack=[b for b in blocks if b['pack']==d['pack']]
   check(manager and pack and pack[0]['dates']['Asignada']==d.get('stamp') and all(b['status']=='Asignada' for b in pack),'El paquete ya se envió o no está disponible')
   for b in pack:advance(s,b,'En impresión',actor)
  elif op=='next':
   check(d['target']!='En impresión','Confirma el envío del paquete')
   b=next((b for b in blocks if b['id']==d['id']),None)
   check(b and (tracking or admin or (role in ('Mensajero','Repartidor') and d['target']=='Entregada') or (role in ['Milena','Liliana'] and d['target']!='Entregada')),'Sin permiso')
   if d['target']=='Entregada':ops.deliver(s,b,d,actor,now)
   else:
    if d['target']=='En camino':
     check(b['status']=='Impresa','Primero confirma la impresión')
     check(not printer or not b.get('custody'),'Paquete en seguimiento')
     check(not tracking or not b.get('custody') or b['custody']['uid']==session.get('uid'),'Está a cargo de otra persona')
     check(not b.get('driver') and not b.get('driverName'),'Ya tiene mensajero')
     b.pop('planned',None)
     b.pop('custody',None)
     check(d.get('uid'),'Selecciona un repartidor registrado')
     ops.assign_driver(s,b,d,actor,now())
    advance(s,b,d['target'],actor)
  elif op=='generate':
   check(manager and d['packs']==s['packs'],'Actualiza antes de generar')
   generate(s,d['person'],d.get('size',5))
   s['log'].append([now(),actor,0,'Paquete '+str(s['packs'])+' · '+d['person']])
   blocks=s['blocks']
  elif op=='place':
   check(role=='Admin','Acceso restringido')
   n=d['name'].strip()
   addr=d['address'].strip()
   check(n and n[0].isalnum() and (not addr or addr[0]!='='),'Revisa nombre y dirección')
   if n not in s['places']:
    keys=d['keys'].upper().replace(',',' ').split()
    check(keys and len(keys)==len(set(keys)) and all(re.fullmatch('[A-Z0-9]+-[A-Z0-9]+',k) for k in keys),'Usa torre-apto sin repetir, por ejemplo 1-101 1-102')
    check(n.casefold() not in [x.casefold() for x in s['places']],'Nombre repetido')
    c=community(dict.fromkeys(keys,[0,'']))
    c['turn']=max(x['turn'] for x in s['places'].values())
    s['places'][n]=c
   s['places'][n]['address']=addr
  elif op in ('excel','inventory'):
   check(admin or (viewer and op=='inventory'),'Acceso restringido')
   if op=='excel':
    check(role=='Admin','Solo superadministrador')
    return backup(s)
   return jsonify(inventory(s,d['name']))
  elif op in ('link','renewLink'):
   check((manager or printer) and b['status']=='En camino','Bloque no disponible')
   if op=='renewLink':
    check(manager,'Solo administración o gestión puede renovar enlaces')
    check(d.get('serial')==b.get('serial',0),'El enlace cambió. Actualiza la pantalla.')
    b['serial']=b.get('serial',0)+1
    s['log'].append([now(),actor,b['id'],'Enlace del mensajero renovado'])
   return dict(token=sign.dumps([s.get('epoch',''),b['id'],b.get('serial',0)]))
  result=summary(s) if admin or viewer else {}
  result['actor']=actor
  if admin or viewer:
   result['audit']=[row for row in s['log'] if isinstance(row[2],int)]
   result['clock']=now()
  if manager or printer or role in ('Repartidor','Mensajero'):
   result['coordinators']={i:u['name'] for i,u in users.items() if u['active'] and u['role']=='Seguimiento'}
  if tracking:result['myId']=session.get('uid')
  if admin or tracking or printer:
   result['drivers']={i:u['name'] for i,u in users.items() if u['active'] and u['role']=='Repartidor'}
   result['blocked']={i:users[i].get('blocked',[]) for i in result['drivers']}
  if manager:
   result['users']={}
   for i,u in users.items():
    if role=='Gestor' and u['role']=='Gestor':continue
    info={k:u.get(k) for k in ('name','role','active','created','until','shared','blocked')}
    info['recoverable']=role=='Admin' and ops.legacy_disabled(u)
    info['events']=[row for row in s['log'] if row[2]==i]
    result['users'][i]=info
  if role=='Admin':
   result.update(audit=s['log'],rollback=bool(s.get('previous')),revision=ops.digest(json.dumps(s['log'])+str(s['packs'])))
  if manager or printer:
   result['requestVersion']=len(s.get('requests',[]))
   result['requests']=[]
   for ticket in s.get('requests',[]):
    if printer and ticket['person']!=role:continue
    related=[b for b in s['blocks'] if b.get('requestId')==ticket['id']]
    result['requests'].append(dict(ticket,prepared=len(related),sent=sum(b['status']!='Asignada' for b in related),numbers=[b['pack'] for b in related]))
  if manager:result['phones']=s.get('phones',{})
  result.update(role=role,blocks=[dict(b,address=s['places'][b['name']]['address']) for b in reversed(blocks)])
  return jsonify(result)
if __name__=='__main__':app.run(port=5187)




