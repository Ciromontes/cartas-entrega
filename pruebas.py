import app as a,tempfile,io,openpyxl
from pathlib import Path
s=a.initial()
assert sum(len(c['done']) for c in s['places'].values())==215
for i in range(13):a.generate(s,'Milena')
assert len({b['name'] for b in s['blocks'][2:15]})==13
assert [b['name'] for b in s['blocks'][2:15]]==[b['name'] for b in s['blocks'][15:28]]
assert all(len(set(k.split('-')[0] for k in b['keys']))==5 for b in s['blocks'][2:])
for b in s['blocks']:
 for t in a.steps[a.steps.index(b['status'])+1:]:a.advance(s,b,t,'Admin')
for i in range(1500):
 if all(len(c['done'])==len(c['base']) or c['cycle']>1 for c in s['places'].values()):break
 start=len(s['blocks'])
 a.generate(s,'Liliana')
 for b in s['blocks'][start:]:
  c=s['places'][b['name']]
  assert not set(b['keys']).intersection(c['done'])
  if b['cycle']==1 and any(c['base'][k][0]==1 for k in b['keys']):assert not any(x['normal'] for x in s['places'].values())
  if b['cycle']>1:assert b['keys']==c['sequence'][len(c['done']):len(c['done'])+5]
  for t in a.steps[1:]:a.advance(s,b,t,'Admin')
assert sum(x['first'] for x in a.summary(s)['rows'])==8318
print('Cobertura completa',i)
with tempfile.TemporaryDirectory() as tmp:
 (Path(tmp)/'base.json').write_bytes((a.root/'base.json').read_bytes())
 a.root=Path(tmp)
 a.db=None
 client=a.app.test_client()
 def post(op,**args):return client.post('/api',json=dict(op=op,**args))
 assert post('read').status_code==401
 assert post('login',pin='local').json['packs']==0
 draft=post('generate',person='Liliana',packs=0).json
 assert len(draft['blocks'][0]['keys'])==5 and len(draft['blocks'])==3
 assert post('cancel',pack=1,stamp=draft['blocks'][0]['dates']['Asignada']).json['packs']==0
 pair=post('generate',person='Milena',packs=0,size=10).json['blocks']
 b=pair[0]
 assert pair[1]['keys']==draft['blocks'][0]['keys']
 assert post('generate',person='Milena',packs=0).status_code==400
 a.os.environ.update(MILENA_PIN='test-m',VIEW_PIN='test-v')
 other=a.app.test_client()
 assert not other.post('/api',json=dict(op='login',pin='test-m')).json['blocks']
 assert post('send',pack=1,stamp=pair[1]['dates']['Asignada']).status_code==200
 assert post('send',pack=1,stamp=pair[1]['dates']['Asignada']).status_code==400
 assert len(other.post('/api',json=dict(op='read')).json['blocks'])==2
 other.post('/api',json=dict(op='login',pin='test-v'))
 assert other.post('/api',json=dict(op='next',id=b['id'],target='Impresa')).status_code==400
 manager=a.app.test_client()
 token_manager=post('invite',name='Gestora',profile='Gestor').json['invite']
 manager.post('/api',json=dict(op='accept',invite=token_manager))
 assert manager.post('/api',json=dict(op='invite',name='Otro',profile='Gestor')).status_code==400
 invite=manager.post('/api',json=dict(op='invite',name='Ana',profile='Repartidor')).json['invite']
 uid=next(iter(post('read').json['drivers']))
 for item in pair[:2]:
  assert post('next',id=item['id'],target='Impresa').status_code==200
  assert post('next',id=item['id'],target='En camino',uid=uid).status_code==200
 assert post('pause',id=b['id'],status='En camino',reason='Control').status_code==200
 assert post('next',id=b['id'],target='Entregada').status_code==400
 assert post('resume',id=b['id'],status='En camino',reason='Listo').status_code==200
 assert post('back',id=b['id'],status='En camino',reason='Error').status_code==200
 assert post('next',id=b['id'],target='En camino',uid=uid).status_code==200
 from unittest.mock import patch
 import time
 token=post('link',id=b['id']).json['token']
 serial=post('read').json['blocks'][0].get('serial',0)
 with patch('time.time',return_value=time.time()-16*86400):
  expired=a.sign.dumps(a.sign.loads(token))
 guest=a.app.test_client()
 def visit(t):return guest.post('/api',json=dict(op='read',token=t))
 assert visit(expired).status_code==200
 with patch('time.time',return_value=time.time()+90*86400):
  assert visit(token).status_code==200
  assert a.app.test_client().post('/api',json=dict(op='accept',invite=invite)).status_code==200
 args=dict(op='renewLink',id=b['id'],serial=serial)
 assert other.post('/api',json=args).status_code==400
 printer=a.app.test_client()
 printer.post('/api',json=dict(op='login',pin='test-m'))
 assert printer.post('/api',json=args).status_code==400
 assert printer.post('/api',json=dict(op='link',id=b['id'])).status_code==200
 assert visit(token).status_code==200
 renewed=manager.post('/api',json=args).json['token']
 assert manager.post('/api',json=args).status_code==400
 assert visit(expired).status_code==400 and visit(token).status_code==400 and visit(renewed).status_code==200
 token=renewed
 post('exit')
 assert len(post('read',token=token).json['blocks'])==1
 assert post('next',id=b['id'],target='Entregada',token=token).status_code==200
 assert post('next',id=b['id'],target='Entregada',token=token).status_code==400
 assert post('login',pin='local').json['rate']==5
 w=openpyxl.load_workbook(io.BytesIO(post('excel').data),read_only=True)
 assert w['Cartas'].max_row==8319
 assert sum(r[7]=='X' for r in w['Cartas'].values)==220
 import base64
 before=post('read').json
 assert before['rate']==5
 file=base64.b64encode(post('excel').data).decode()
 assert post('preview',file=file).json['done']==220
 assert post('preview',file='invalido').status_code==400
 assert post('undo',id=b['id'],keys=b['keys'],reason='Ensayo').status_code==400
 driver=a.app.test_client()
 assert len(driver.post('/api',json=dict(op='accept',invite=invite)).json['blocks'])==2
 b=pair[1]
 assert driver.post('/api',json=dict(op='next',id=b['id'],target='Entregada',keys=b['keys'][:4])).status_code==200
 assert post('read').json['rate']==9
 assert post('disable',uid=uid).status_code==400
 assert driver.post('/api',json=dict(op='read')).status_code==200
 assert post('invite',uid=uid).status_code==200
 assert driver.post('/api',json=dict(op='read')).status_code==401
 rev=post('read').json['revision']
 assert post('restore',file=file,revision=rev).json['rate']==5
 assert post('rollback').json['rate']==9
 assert client.get('/').status_code==200
 assert post('generate',person='Liliana',packs=1,size=5).status_code==200
 letter=post('read').json['blocks'][0]
 assert post('send',pack=2,stamp=letter['dates']['Asignada']).status_code==200
 for person in ('Milena','Liliana'):
  invite=post('invite',name=person,profile=person).json['invite']
  account=a.app.test_client()
  personal=account.post('/api',json=dict(op='accept',invite=invite)).json
  assert personal['blocks'] and all(x['person']==person for x in personal['blocks'])
  if person=='Milena':
   assert account.post('/api',json=dict(op='next',id=letter['id'],target='Impresa')).status_code==400
 assert account.post('/api',json=dict(op='next',id=letter['id'],target='Impresa')).status_code==200
 assert account.post('/api',json=dict(op='back',id=letter['id'],status='Impresa',reason='Error')).status_code==200
 assert account.post('/api',json=dict(op='back',id=letter['id'],status='En impresión',reason='Error')).status_code==400
 assert post('invite',name='Consulta',profile='Consulta').status_code==400
 for role in ('Seguimiento',):
  invite=post('invite',name=role,profile=role).json['invite']
  assert other.post('/api',json=dict(op='accept',invite=invite)).json['rows']
  for op in ('next','undo','link','prepare','request','driver','pause'):
   assert other.post('/api',json=dict(op=op,id=letter['id'],target='Impresa')).status_code==400
 def action(client,op,**fields):
  return client.post('/api',json=dict(op=op,id=letter['id'],**fields))
 post('invite',name='Planificado',profile='Repartidor')
 planned=next(iter(post('read').json['drivers']))
 def manage(op,**kw):
  return manager.post('/api',json=dict(op=op,uid=planned,**kw))
 original=manage('showLink').json['invite']
 assert manage('showLink').json['until'] is None
 assert manage('shared',invite=original).status_code==200
 assert manage('read').json['users'][planned]['shared']
 assert manage('restrict',blocked=[letter['name']]).status_code==200
 assert action(other,'plan',uid=planned).status_code==400
 assert manage('invite').json['invite']!=original
 assert a.app.test_client().post('/api',json=dict(op='accept',invite=original)).status_code==400
 assert manage('read').json['users'][planned]['blocked']==[letter['name']]
 assert manage('restrict',blocked=[],previous=[letter['name']]).status_code==200
 assert action(other,'next',target='En camino',uid=planned).status_code==400
 assert action(other,'plan',uid=planned).status_code==400
 assert action(other,'read').json['blocks'][0]['status']=='En impresión'
 assert action(account,'next',target='Impresa').status_code==200
 coord=next(iter(post('read').json['coordinators']))
 assert manage('restrict',blocked=[letter['name']]).status_code==200
 assert action(account,'next',target='En camino',uid=planned).status_code==400
 assert manage('disable').status_code==400
 assert action(account,'transfer',uid=coord).status_code==200
 assert action(account,'back',status='Impresa',reason='Error').status_code==400
 for person in ('Luis','Pedro'):
  invite=post('invite',name=person,profile='Repartidor').json['invite']
  uid=next(i for i,n in post('read').json['drivers'].items() if n==person)
  driver=a.app.test_client()
  assert action(driver,'accept',invite=invite).status_code==200
  assert action(other,'next',target='En camino',uid=uid).status_code==200
  assert action(other,'next',target='En camino',uid=uid).status_code==400
  assert action(other,'next',target='Entregada').status_code==400
  if person=='Luis':
   token=post('link',id=letter['id']).json['token']
   assert action(driver,'next',target='Entregada',keys=letter['keys'][:2]).status_code==200
   assert action(driver,'return',uid=coord,reason='Sin acceso').json['blocks']==[]
   assert action(driver,'next',target='Entregada').status_code==400
   assert post('read',token=token).status_code==400
  else:
   assert len(action(driver,'read').json['blocks'][0]['received'])==2
   assert action(driver,'next',target='Entregada').status_code==200
   assert action(driver,'return',uid=coord,reason='Error').status_code==400
 assert account.post('/api',json=dict(op='request',count=5,version=0)).status_code==200
 assert post('read').json['requests'][0]['count']==5
 prepared=post('prepare',requestId=1,packs=2).json
 assert prepared['packs']==7 and prepared['requests'][0]['sent']==0
 assert all(len(b['keys'])==5 and b['person']=='Liliana' for b in prepared['blocks'][:5])
 assert post('prepare',requestId=1,packs=7).status_code==400
 print('OK · alta, revocación, entrega parcial, corrección y recuperación')



with tempfile.TemporaryDirectory() as tmp:
 a.root=Path(tmp)
 (a.root/'base.json').write_bytes(Path(a.__file__).with_name('base.json').read_bytes())
 with a.state(True) as db:
  db['permanentLinksSince']=a.now()
  db['users']={}
  for uid,days in [('vigente',1),('vencido',-1),('revocado',1)]:
   u=dict(active=uid!='revocado',role='Liliana',name=uid,version='v1',created=a.now(),
          until=(a.datetime.fromisoformat(a.now())+a.timedelta(days=days)).isoformat())
   u['hash']=a.ops.digest(a.ops.personal_link(a.key,uid,u))
   db['users'][uid]=u
 with a.state() as db:
  assert db['users']['vigente']['until'] is None
 for uid,u in db['users'].items():
  ans=a.app.test_client().post('/api',json=dict(op='accept',invite=a.ops.personal_link(a.key,uid,u)))
  assert ans.status_code==(400 if uid=='revocado' else 200)
 print('OK · migración, enlaces indefinidos y renovación por rol')

 with a.state(True) as db:
  db['users']['legacy']=dict(active=False,name='Prueba anterior',role='Consulta',version='old')
 client=a.app.test_client()
 assert post('login',pin='local').status_code==200
 old=a.secrets.token_urlsafe(32)
 def recover():return post('restoreLegacyLink',uid='legacy',original=old)
 assert recover().status_code==200 and recover().status_code==400
 viewer=a.app.test_client()
 assert viewer.post('/api',json=dict(op='accept',invite=old)).json['role']=='Consulta'
 assert post('invite',uid='legacy').status_code==200
 assert recover().status_code==400
 assert viewer.post('/api',json=dict(op='accept',invite=old)).status_code==400
 print('OK · vínculo anterior de Consulta y sustitución definitiva')
