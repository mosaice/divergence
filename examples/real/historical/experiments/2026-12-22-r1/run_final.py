import json,sys,time,os,resource
sys.path.insert(0,os.path.join(ROOT,'scripts')); sys.path.insert(0,os.path.join(ROOT,'src'))
import historical_bench as hb
from divergence import config as config_mod
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../../..'))
CASES=json.load(open(f'{ROOT}/examples/real/historical/cases.json'))
SPLIT=json.load(open(f'{ROOT}/examples/real/historical/split.json'))
NAME_PARAMS={"top_pairs":25000,"max_df_ratio":0.05,"max_df_abs":100,"max_group":25}
LAYERS=[{"name":"samename"},{"name":"fieldset_lab","params":{"literal_sim_weight":0.10}},{"name":"name_sim","params":NAME_PARAMS}]
MERGE={"name":"overlap_lab"}
orig=config_mod.load
def load(repo,path=None):
    cfg=orig(repo,path); return cfg.with_overrides({'layers':LAYERS,'merge':MERGE})
hb.config_mod.load=load
t0=time.time(); res=hb.evaluate(CASES); elapsed=round(time.time()-t0,2)
hb.config_mod.load=orig
summ=hb.summarize(res)
dev=hb.summarize([res[i] for i in SPLIT['dev']]); test=hb.summarize([res[i] for i in SPLIT['test']])
out={'name':'r1-p1-name_sim_v2_rarity+p3-litsim10-hard',
     'layers':LAYERS,'merge':MERGE,'elapsed_sec':elapsed,
     'peak_rss_mb':round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024.0,1),
     'metrics':{'all':summ,'dev':dev,'test':test},
     'ranks':[{'i':i,'repo':r['repo'],'commit':r['commit'][:8],'split':'dev' if i in SPLIT['dev'] else 'test',
               'rank':r.get('rank'),'candidates':r.get('candidates'),'hit':r.get('hit')} for i,r in enumerate(res)]}
json.dump(out,open('/tmp/r1_final.json','w'),ensure_ascii=False,indent=1)
for tag,s in [('ALL',summ),('DEV',dev),('TEST',test)]:
    print(tag,'found',s['found_any'],'/',s['cases'],'R@10',s['recall_at']['10'],'@25',s['recall_at']['25'],'@50',s['recall_at']['50'],'med',s['median_rank'])
print('ranks',[(i,r['repo'],r['commit'][:8],r['get'] if False else r.get('rank'),r.get('candidates')) for i,r in enumerate(res)])
print('elapsed',elapsed,'rss',out['peak_rss_mb'])
