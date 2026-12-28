# random events: the shortened filter must match exactly the same events as the full one, and a new version must not change the fingerprint
import sys,os,random,re,json
M=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'Metrics'); sys.path.insert(0,M); os.chdir(M)
from sources import ga4_game_lite as G, test_devices as T
def ev(f,e):
    if "versions" in f: return e["appVersion"] in f["versions"]
    if "andGroup" in f: return all(ev(x,e) for x in f["andGroup"]["expressions"])
    if "orGroup" in f: return any(ev(x,e) for x in f["orGroup"]["expressions"])
    if "notExpression" in f: return not ev(f["notExpression"],e)
    g=f.get("filter") or f["funnelFieldFilter"]; v=e.get(g["fieldName"],"")
    if "inListFilter" in g: return v in g["inListFilter"]["values"]
    s=g["stringFilter"]; m=s.get("matchType","EXACT")
    return v==s["value"] if m=="EXACT" else v.startswith(s["value"]) if m=="BEGINS_WITH" else re.fullmatch(s["value"],v) is not None
V=["1.3.11","1.3.20","1.5.8","1.6.0","1.8.0","1.8.10","1.8.12","1.8.13","1.8.14"]; DY=["20261201","20261210","20261220","20261227"]
F=lambda n,v:{"filter":{"fieldName":n,"stringFilter":{"value":v}}}; I=lambda n,v:{"filter":{"fieldName":n,"inListFilter":{"values":v}}}; A=lambda *x:{"andGroup":{"expressions":list(x)}}
def nct(un): return A({"notExpression":G.NO_CT["andGroup"]["expressions"][0]},*T.FIXED,*[{"notExpression":F("appVersion",u)} for u in un],{"notExpression":{"orGroup":{"expressions":[A(F("city","X"),F("deviceModel","m1"))]}}})
def newer(vs,pre): return A(I("appVersion",vs),{"notExpression":{"orGroup":{"expressions":[A(F("appVersion",v),I("date",d)) for v,d in pre.items()]}}})
n=bad=0; rnd=random.Random(4)
for _ in range(3000):
    vs=rnd.sample(V,rnd.randint(3,8)); g=rnd.sample(vs,rnd.randint(1,3)); pre={v:rnd.sample(DY,2) for v in vs if rnd.random()<.6} or {vs[0]:DY[:1]}
    f=A(A(newer(vs,pre),I("appVersion",g),*( [G._tut()] if rnd.random()<.3 else []),*([F("eventName","super_stir")] if rnd.random()<.4 else [])),nct(rnd.sample(V,rnd.randint(0,2))))
    if rnd.random()<.3: f=G._ff(f)
    s=G._simp(f)
    for _ in range(25):
        e={"appVersion":rnd.choice(V),"date":rnd.choice(DY),"eventName":rnd.choice(["super_stir","super_solve","x"]),"customEvent:kind":rnd.choice(["free","paid"]),"customEvent:level":rnd.choice("45"),"city":rnd.choice("XY"),"deviceModel":rnd.choice(["m1","arm64","m2"]),"region":rnd.choice(["Connecticut","CA"])}
        n+=1; bad+=ev(f,e)!=ev(s,e)
print("events",n,"mismatches",bad)
b=lambda f:{"dateRanges":[{"startDate":"2026-12-01","endDate":"2026-12-20"}],"metrics":[{"name":"eventCount"}],"dimensionFilter":f}
o=["1.6.0","1.8.0","1.8.12"]; p={"1.6.0":DY[:1]}; q=lambda vs,pre,g,un:G._hk("r",b(A(A(newer(vs,pre),I("appVersion",g)),nct(un))))
print("old group: new test build same",q(o,p,["1.6.0"],[])==q(o,p,["1.6.0"],["1.8.13"]),"| release same",q(o,p,["1.6.0"],["1.8.13"])==q(o+["1.8.13"],{**p,"1.8.13":DY},["1.6.0"],[]),"| own test days differ",q(o,p,["1.6.0"],[])!=q(o,{"1.6.0":DY[:2]},["1.6.0"],[]),"| other group differs",q(o,p,["1.6.0"],[])!=q(o,p,["1.8.0"],[]))
ok = q(o,p,["1.6.0"],[])==q(o,p,["1.6.0"],["1.8.13"])==q(o+["1.8.13"],{**p,"1.8.13":DY},["1.6.0"],[])
sys.exit(0 if ok and not bad else "saved answers would be thrown away (or a filter changed meaning)")
