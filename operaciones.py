import hashlib, secrets, json, base64, io, zipfile
from flask import session,abort
from itsdangerous import URLSafeSerializer

def require(ok,message='Acceso restringido'):
 if not ok:abort(400,message)

def digest(value):
 return hashlib.sha256(value.encode()).hexdigest()

def identity(s,d,role,now):
 users=s.setdefault('users',{})
 if d['op']=='accept':
  token=d.get('invite','')
  uid=next((i for i,u in users.items() if u.get('hash')==digest(token) and u['until']>now()),None)
  require(uid,'Invitación usada, vencida o revocada')
  u=users[uid]
  del u['hash']
  session.clear()
  session.permanent=True
  session.update(uid=uid,version=u['version'],role=u['role'])
 if session.get('uid') and role!='Mensajero':
  u=users.get(session['uid'])
  if not u or session.get('version')!=u['version'] or not u['active']:
   session.clear()
   abort(401)
  return u['role'],u['name']
 return role,role

def manage(s,d,now,expiry):
 users=s['users']
 uid=d.get('uid') or secrets.token_hex(10)
 if d.get('uid'):require(uid in users)
 prev=users.get(uid,{})
 name=d.get('name',prev.get('name','')).strip()
 role=d.get('profile',prev.get('role'))
 require(0<len(name)<=55 and name[0].isalnum() and role in ('Consulta','Seguimiento','Gestor','Milena','Liliana','Repartidor'),'Revisa el nombre y el rol')
 require(not any(i!=uid and x['name'].casefold()==name.casefold() for i,x in users.items()),'Nombre en uso')
 token=secrets.token_urlsafe(32)
 active=d['op']!='disable'
 users[uid]=dict(name=name,role=role,version=secrets.token_hex(12),active=active,until=expiry)
 if active:users[uid]['hash']=digest(token)
 s['log'].append([now(),'Admin',uid,('Invitación ' if active else 'Baja ')+name+' · '+role])
 return token if active else ''

def receipts(b):
 return b.get('received',{k:b['dates']['Entregada'] for k in b['keys']} if b['status']=='Entregada' else {})

def deliver(s,b,d,actor,now):
 c=s['places'][b['name']]
 require(b['cycle']==c['cycle'],'Ciclo cerrado')
 got=receipts(b)
 keys=d.get('keys', [k for k in b['keys'] if k not in got])
 require(keys and len(keys)==len(set(keys)) and set(keys)<=set(b['keys']),'Revisa los apartamentos')
 stamp=now()
 if d['op']=='undo':
  reason=d.get('reason','').strip()
  require(reason and all(k in got for k in keys),'Escribe el motivo y revisa los apartamentos')
  for k in keys:
   s['log'].append([stamp,actor,b['id'],f'Corrección {k} · entrega {got.pop(k)} · {reason}'])
   c['done'].remove(k)
  b['status']='En camino'
  b['dates'].pop('Entregada',None)
 else:
  require(b['status']=='En camino' and not set(keys).intersection(got),'Entrega ya registrada o bloque no disponible')
  for k in keys:
   got[k]=stamp
   c['done'].append(k)
   s['log'].append([stamp,actor,b['id'],'Entregada '+k])
  if len(got)==len(b['keys']):
   b['status']='Entregada'
   b['dates']['Entregada']=stamp
 b['received']=got

def snapshot(s,key):
 value={k:s[k] for k in ['places','blocks','log','packs']}
 return URLSafeSerializer(key,salt='respaldo-v2').dumps(value)

def recover(encoded,key):
 try:
  raw=base64.b64decode(encoded,validate=True)
  with zipfile.ZipFile(io.BytesIO(raw)) as z:
   require(sum(x.file_size for x in z.infolist())<60000000)
   import xml.etree.ElementTree as ET
   root=ET.fromstring(z.read('xl/worksheets/sheet4.xml'))
   signed=''.join(t.text or '' for t in root.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t'))
  return URLSafeSerializer(key,salt='respaldo-v2').loads(signed)
 except Exception:abort(400,'Copia incompatible. Usa un Excel original exportado por esta instalación desde la versión 2.')

