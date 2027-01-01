import hashlib, secrets, json, base64, io, zipfile
from flask import session,abort
from itsdangerous import URLSafeSerializer

def require(ok,message='Acceso restringido'):
 if not ok:abort(400,message)

def digest(value):
 return hashlib.sha256(value.encode()).hexdigest()

def legacy_disabled(user):
 return (user.get('role')=='Consulta' and user.get('active') is False
         and not user.get('hash') and not user.get('created'))

def link_active(user):
 return user.get('active') and user.get('hash') and user.get('until') is None

def identity(s,d,role,now):
 users=s.setdefault('users',{})
 if d['op']=='accept':
  token=d.get('invite','')
  uid=next((i for i,u in users.items() if link_active(u) and u['hash']==digest(token)),None)
  require(uid,'Enlace reemplazado o inválido')
  u=users[uid]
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

def personal_link(key,uid,user):
 return URLSafeSerializer(key,salt='acceso-personal-v1').dumps([uid,user['version']])

def available(driver,place):
 require(place not in driver.get('blocked',[]),'Este mensajero no puede entregar en ese conjunto.')

def manage(s,d,now,key,actor):
 users=s['users']
 uid=d.get('uid') or secrets.token_hex(10)
 if d.get('uid'):require(uid in users)
 prev=users.get(uid,{})
 name=d.get('name',prev.get('name','')).strip()
 role=d.get('profile',prev.get('role'))
 require(0<len(name)<=55 and name[0].isalnum() and role in ('Consulta','Seguimiento','Gestor','Milena','Liliana','Repartidor'),'Revisa el nombre y el rol')
 require(not any(i!=uid and x['name'].casefold()==name.casefold() for i,x in users.items()),'Nombre en uso')
 stamp=now()
 require(d['op']=='invite')
 user=dict(prev,name=name,role=role,version=secrets.token_hex(12),active=True,
           created=stamp,until=None,shared=None)
 token=personal_link(key,uid,user)
 user['hash']=digest(token)
 users[uid]=user
 s['log'].append([stamp,actor,uid,'Enlace creado · sin vencimiento · '+name+' · '+role])
 return dict(uid=uid,invite=token,until=None)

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
 value['requests']=s.get('requests',[])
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



def assign_driver(s,b,d,actor,stamp):
 uid=d.get('uid')
 if uid:
  driver=s['users'].get(uid)
  require(driver and driver['active'] and driver['role']=='Repartidor','Revisa el repartidor')
  available(driver,b['name'])
  name=driver['name']
  b['driver']=uid
 else:
  name=d.get('driverName','').strip()
  require(0<len(name)<=60 and name[0].isalnum(),'Indica el nombre del repartidor')
  b.pop('driver',None)
 b['driverName']=name
 b['serial']=b.get('serial',0)+1
 s['log'].append([stamp,actor,b['id'],'Repartidor · '+name])

def control(s,b,d,actor,stamp,steps):
 reason=d.get('reason','').strip()
 require(reason and len(reason)<=250,'Indica el motivo')
 current=b['status']
 require(current==d.get('status') and current in steps[1:-1],'Actualiza el estado')
 action=d['op']
 if action=='pause':
  require(not b.get('pause'))
  b['pause']={'at':stamp,'reason':reason}
  label='Pausa'
 elif action=='resume':
  require(b.pop('pause',None))
  label='Reanudado'
 else:
  require(not b.get('pause') and not receipts(b),'Revisa las entregas parciales antes de retroceder')
  previous=steps[steps.index(current)-1]
  if previous=='Asignada':
   require(all(x['status']=='En impresión' and not x.get('pause') for x in s['blocks'] if x['pack']==b['pack']),'Primero devuelve los demás bloques a impresión')
  targets=[x for x in s['blocks'] if x['pack']==b['pack']] if previous=='Asignada' else [b]
  for item in targets:
   date=item['dates'].pop(current)
   item['status']=previous
   item['serial']=item.get('serial',0)+1
   item.pop('driver',None)
   item.pop('driverName',None)
   s['log'].append([stamp,actor,item['id'],f'{current} ({date}) → {previous} · {reason}'])
  return
 s['log'].append([stamp,actor,b['id'],label+' · '+reason])
