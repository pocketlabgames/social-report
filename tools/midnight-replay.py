# Guy, Dec 24 ("Be 100% sure"): CHECK that saved GA4 answers survive midnight. Replays the game pull offline on the given days (Google stubbed) and
# prints how many saved answers keep their fingerprint day to day. Use: python tools/midnight-replay.py <copy of Metrics> 2026-12-24 2026-12-25

import sys, os, json, types, hashlib, datetime as rdt, zoneinfo
M=os.path.abspath(sys.argv.pop(1)); sys.path.insert(0,M); os.chdir(M)   # a COPY of Metrics (the run writes its cache there); Google is stubbed, nothing is asked
os.environ.pop("GA4_TALLY",None)
from sources import test_devices as T, ga4_game_lite as G, raw_eastern as RE, ga4quota as Q
NY=zoneinfo.ZoneInfo("America/New_York")
SIM=[rdt.date(2026,12,24)]
class FDate(rdt.date):
    @classmethod
    def today(cls): return rdt.date(SIM[0].year,SIM[0].month,SIM[0].day)
class FDT(rdt.datetime):
    @classmethod
    def now(cls,tz=None):
        x=rdt.datetime(SIM[0].year,SIM[0].month,SIM[0].day,6,10,tzinfo=NY)
        return x.astimezone(tz) if tz else x.replace(tzinfo=None)
shim=types.SimpleNamespace(**{k:getattr(rdt,k) for k in dir(rdt) if not k.startswith('__')}); shim.date=FDate; shim.datetime=FDT
G.dt=shim; RE.dt=shim
# test-device filter exactly as saved by the live run
c=json.load(open(M+'/test-devices.json')); devs=[tuple(d) for d in c['devices']]; ct=[tuple(d) for d in c['ct']]
ex=list(T.FIXED); ex.append({"notExpression":{"orGroup":{"expressions":[{"andGroup":{"expressions":[T._f(d,v) for d,v in zip(T.D,x)]}} for x in devs]}}})
T.NO_CT["andGroup"]["expressions"][:]=ex
keys=sorted({d[1:] for d in devs}|set(ct))
T.NO_CT_LITE["andGroup"]["expressions"][:]=list(T.LITE_FIXED)+[{"notExpression":{"orGroup":{"expressions":[{"andGroup":{"expressions":[T._f(d,v) for d,v in zip(T.D[1:],x)]}} for x in keys]}}}]
G._td_load=lambda s,live:None
real=json.load(open(M+'/game-cache.json'))['game']; VERS=real['versions']; REL=real['released']
saved=json.load(open(M+'/released-days.json'))
NOREL=[v for v in VERS if v not in saved and v not in {k for k in G.RELEASED} and REL.get(v)=='2026-12-24']
print('versions',len(VERS),'no release day:',NOREL)
G._live=lambda k:((1,8,9),rdt.date(2026,12,24)); G._live_known=lambda k:(1,8,9)
class C: valid=True
G.Credentials=types.SimpleNamespace(from_authorized_user_file=lambda *a,**k:C())
class Resp:
    ok=True; status_code=200; text=''; headers={}
    def __init__(s,j): s._j=j
    def json(s): return s._j
def one(b):
    dims=[d['name'] for d in b.get('dimensions') or []]; js=json.dumps(b.get('dimensionFilter') or {})
    if dims==['appVersion']: return {"rows":[{"dimensionValues":[{"value":v}],"metricValues":[{"value":"9"}]} for v in VERS]}
    if dims==['date'] and len(b.get('dateRanges') or [])==1:
        for v in VERS:
            if '"fieldName": "appVersion", "stringFilter": {"value": "%s"}'%v in js and '"inListFilter"' not in js.split('"appVersion"')[0]:
                if v in NOREL or 'andGroup' in js and js.count('"appVersion"')>1: break
                return {"rows":[{"dimensionValues":[{"value":REL[v].replace('-','')}],"metricValues":[{"value":"5"}]}]}
    return {"rows":[]}
NG=[0]
class Sess:
    def post(self,url,json=None,**k):
        NG[0]+=1
        if 'requests' in (json or {}): return Resp({"reports":[one(b) for b in json["requests"]]})
        if url.endswith('runFunnelReport'): return Resp({"funnelTable":{"rows":[]}})
        return Resp(one(json or {}))
G.AuthorizedSession=lambda c:Sess()
OLD={}; FULL={}
new_hk=G._hk
def old_key(kind,body):
    kind=kind+("E" if RE.handles(body) else "")
    ends=[r.get("endDate","") for b in [body]+list(body.get("requests") or []) for r in b.get("dateRanges") or []]
    if any(not (len(e)==10 and e[4]=="-") or e>="2026-12-13" for e in ends): kind+="D"
    return kind+hashlib.sha1(json.dumps(G._canon(body),sort_keys=True).encode()).hexdigest()[:24]
def hk(kind,body):
    k=new_hk(kind,body); OLD[k]=old_key(kind,body)
    if '2026-11-21' in json.dumps(body.get('dateRanges') or [b.get('dateRanges') for b in body.get('requests',[])]): FULL[k]=G._trim(G._canon(body),'20261121')
    return k
G._hk=hk
res={}
for day in sys.argv[1:]:
    SIM[0]=rdt.date.fromisoformat(day); G._KEEP={}; G._KEEP_NEW.clear(); G._BACK.clear(); OLD.clear(); FULL.clear(); NG[0]=0
    for nm in ('_MEMO','_S1'):
        for mod in (RE,G):
            if hasattr(mod,nm): getattr(mod,nm).clear()
    out=G.fetch('/nonexistent',FDate(SIM[0].year,SIM[0].month,SIM[0].day))
    j=json.loads(out["GA4 Game Lite"][0]["json"][0])
    json.dump(FULL,open('/tmp/full_'+day+'.json','w'),sort_keys=True)
    kn=set(G._KEEP_NEW); json.dump({k:G._DESC.get(k) for k in kn},open('/tmp/desc_'+day+'.json','w')); res[day]={'new':sorted(kn),'old':sorted(OLD[k] for k in kn),'rel':{v:j['released'][v] for v in NOREL}}
    print(day,'saved answers',len(kn),'questions sent to stub',NG[0],'release days of the no-day versions',res[day]['rel'],flush=True)
json.dump(res,open('/tmp/midnight.json','w'))
ds=sys.argv[1:]
for a,b in zip(ds,ds[1:]):
    A,B=res[a],res[b]
    print(a,'->',b,': OLD fingerprints kept %d of %d; NEW fingerprints kept %d of %d'%(len(set(A['old'])&set(B['old'])),len(A['old']),len(set(A['new'])&set(B['new'])),len(A['new'])))
