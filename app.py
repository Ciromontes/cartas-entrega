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
app.config.update(SESSION_COOKIE_SECURE=cloud,SESSION_COOKIE_SAMESITE='Strict',MAX_CONTENT_LENGTH=100000)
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
 else:con=sqlite3.connect(root/'cartas.db',timeout=15)
 with closing(con):
  if not db:con.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
  con.execute('CREATE TABLE IF NOT EXISTS territorio(id integer primary key, valor text)')
  param='%s' if db else '?'
  if db:con.execute('SELECT pg_advisory_xact_lock(812351)')
  row=con.execute('SELECT valor FROM territorio WHERE id=1').fetchone()
  s=json.loads(row[0]) if row else initial()
  yield s
  if write or not row:con.execute('INSERT INTO territorio VALUES(1,'+param+') ON CONFLICT(id) DO UPDATE SET valor=excluded.valor',(json.dumps(s),))
  con.commit()

def generate(s,person):
 check(person in ['Milena','Liliana'],'Elige una encargada')
 s['packs']+=1
 used=set()
 for _ in range(2):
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
 check(target in steps and steps.index(target)==steps.index(b['status'])+1,'El estado cambió. Actualiza la pantalla.')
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
 rate=sum(len(b['keys']) for b in s['blocks'] if b['cycle']==1 and b['dates'].get('Entregada','')>=since)
 return dict(rows=rows,rate=rate,packs=s['packs'])

def inventory(s,n):
 c=s['places'][n]
 result={k:['Entregada' if k in c['done'] else 'Reserva' if k in c['late'] else 'Disponible','','','Antes de diciembre de 2026' if c['cycle']==1 and v[0]==3 else ''] for k,v in c['base'].items()}
 for b in s['blocks']:
  if b['name']==n and b['cycle']==c['cycle']:
   for k in b['keys']:result[k]=[b['status'],b['person'],b['pack'],b['dates'].get('Entregada','')]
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
 h.append(['Paquete','Bloque','Responsable','Conjunto','Ciclo','Torre-Apto','Estado',*steps])
 for b in s['blocks']:h.append([b['pack'],b['id'],b['person'],b['name'],b['cycle'],', '.join(b['keys']),b['status'],*[b['dates'].get(t,'') for t in steps]])
 for ws in w:
  ws.freeze_panes='B2'
  ws.auto_filter.ref=ws.dimensions
  for cell in ws[1]:ws.column_dimensions[cell.column_letter].width=42 if cell.value=='Torre-Apto' else 28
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
  role=next((k for k,v in pins.items() if v and secrets.compare_digest(v.encode(),str(d['pin']).encode())),None)
  check(role,'Acceso incorrecto')
  session.clear()
  session.permanent=True
  session['role']=role
 if op=='exit':session.clear();return {}
 token=d.get('token') or (session.get('courier') if not role else None)
 if token:
  try:bid=sign.loads(token,max_age=7*86400)
  except Exception:
   session.pop('courier',None)
   abort(400,'Enlace vencido o inválido. Recarga o solicita otro.')
  if not role:
   session.permanent=True
   session['courier']=token
  role='Mensajero'
 if not role:return {},401
 admin=role in ['Admin','Seguimiento']
 viewer=role=='Consulta'
 with state(op in ['send','phones','generate','next','place']) as s:
  if role=='Mensajero':blocks=[s['blocks'][bid-1]]
  else:blocks=[b for b in s['blocks'] if admin or viewer or (b['person']==role and b['status']!='Asignada')]
  if op=='phones':
   check(role=='Admin','Sin permiso')
   phones={p:re.sub(r'[ +()-]','',d[p]) for p in ['Milena','Liliana']}
   check(all(not v or re.fullmatch('[1-9][0-9]{7,14}',v) for v in phones.values()),'Usa el indicativo del país y el número completo')
   s['phones']=phones
  elif op=='send':
   pack=[b for b in blocks if b['pack']==d['pack']]
   check(role=='Admin' and pack and all(b['status']=='Asignada' for b in pack),'El paquete ya se envió o no está disponible')
   for b in pack:advance(s,b,'En impresión',role)
  elif op=='next':
   check(d['target']!='En impresión','Confirma el envío del paquete')
   b=next((b for b in blocks if b['id']==d['id']),None)
   check(b and (admin or (role=='Mensajero' and d['target']=='Entregada') or (role in ['Milena','Liliana'] and d['target']!='Entregada')),'Sin permiso')
   advance(s,b,d['target'],role)
  elif op=='generate':
   check(role=='Admin' and d['packs']==s['packs'],'Actualiza antes de generar')
   generate(s,d['person'])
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
   if op=='excel':return backup(s)
   return jsonify(inventory(s,d['name']))
  elif op=='link':
   check(not viewer and role!='Mensajero' and any(b['id']==d['id'] and b['status']=='En camino' for b in blocks),'Bloque no disponible')
   return dict(token=sign.dumps(d['id']))
  result=summary(s) if admin or viewer else {}
  if role=='Admin':result['phones']=s.get('phones',{})
  result.update(role=role,blocks=[dict(b,address=s['places'][b['name']]['address']) for b in reversed(blocks)])
  return jsonify(result)
if __name__=='__main__':app.run(port=5187)

