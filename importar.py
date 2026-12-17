import openpyxl,json,sys
r=list(openpyxl.load_workbook(sys.argv[1],read_only=True,data_only=True)['Cartas'].values)
names=iter('Olivo|Álamo|Acacia|Teka|Puertas del Sol I|Puertas del Sol II|Capri|Morelli|Terranova|Portofino|Verona|Venti|Reservas de Alejandría'.split('|'))
data={}
for i,x in enumerate(r):
 if x[0]!='Torre 1':continue
 c=data[next(names)]={}
 for n,y in enumerate(r[i+1:],i+2):
  if not y[0]:break
  for j,t in enumerate(x):
   if str(t).startswith('Torre') and y[j]:
    a,b,d,p,e=y[j:j+5]
    k=t.split()[-1]+'-'+str(a)
    if k in c:assert k=='10-507'
    c[k]=[3 if e=='X' else 2 if p=='X' else 1 if b=='X' else 0,str(d or '')[:10]]
assert sum(map(len,data.values()))==8318
json.dump(data,open('base.json','w',encoding='utf8'))
