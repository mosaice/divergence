import json,sys,time,os
sys.path.insert(0,os.path.join(ROOT,'scripts')); sys.path.insert(0,os.path.join(ROOT,'src'))
import historical_bench as hb
from divergence import config as config_mod
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../../..'))
CASES=json.load(open(f'{ROOT}/examples/real/historical/cases.json'))
SPLIT=json.load(open(f'{ROOT}/examples/real/historical/split.json'))
def run(name, layers, merge, out=None):
    idxs=SPLIT['dev']; sub=[CASES[i] for i in idxs]
    orig=config_mod.load
    def load(repo,path=None):
        cfg=orig(repo,path); return cfg.with_overrides({'layers':layers,'merge':merge})
    hb.config_mod.load=load
    t0=time.time()
    try:
        res=hb.evaluate(sub)
    finally:
        hb.config_mod.load=orig
    elapsed=round(time.time()-t0,2)
    for j,i in enumerate(idxs): res[j]['_i']=i
    s=hb.summarize(res)
    m={'name':name,'layers':layers,'merge':merge,'elapsed_sec':elapsed,
       'found':s['found_any'],'total':len(idxs),'recall_at':s['recall_at'],
       'median':s['median_rank'],
       'ranks':[{'i':r['_i'],'repo':r['repo'],'commit':r['commit'][:8],
                 'rank':r.get('rank'),'matched':len((r.get('hit') or {}).get('matched',[]))} for r in res],
       'results':res}
    print('DEV',name,'found',m['found'],'/',m['total'],'R@10',m['recall_at']['10'],'@25',m['recall_at']['25'],'@50',m['recall_at']['50'],'med',m['median'],'sec',elapsed)
    print('ranks',[(r['i'],r['repo'],r['commit'],r['rank'],r['matched']) for r in m['ranks']])
    if out: json.dump(m,open(out,'w'),ensure_ascii=False,indent=1)
    return m
if __name__=='__main__':
    cfg=json.loads(sys.argv[1]); run(cfg['name'],cfg['layers'],cfg['merge'],cfg.get('out'))
