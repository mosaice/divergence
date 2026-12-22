import json,sys,time,os
sys.path.insert(0,os.path.join(ROOT,'src'))
from divergence import config as config_mod, pipeline, store
from divergence.layout import Layout
from divergence.log import Logger
REPOS=['saleor','oscar','pandera','actual','keystone','refine']
NAME_PARAMS={"top_pairs":25000,"max_df_ratio":0.05,"max_df_abs":100,"max_group":25}
LAYERS=[{"name":"samename"},{"name":"fieldset_lab","params":{"literal_sim_weight":0.10}},{"name":"name_sim","params":NAME_PARAMS}]
MERGE={"name":"overlap_lab"}
out={}
for repo in REPOS:
    work=f'/tmp/dv-real/{repo}'; layout=Layout(work)
    p=f'{work}/.divergence/work/30-candidates/candidates.jsonl'
    base=[json.loads(l) for l in open(p) if l.strip()][:10]
    cfg=config_mod.load(work).with_overrides({'layers':LAYERS,'merge':MERGE})
    t0=time.time()
    try:
        res=pipeline.run_scan(work,cfg,layout,Logger(quiet=True),skip_index=True)
    except Exception as e:
        print('ERR',repo,e); out[repo]={'error':str(e)}; continue
    elapsed=round(time.time()-t0,2)
    rows=store.read_candidates(layout)
    new=rows[:10]
    bkeys=[c['key'] for c in base]; nkeys=[c['key'] for c in new]
    changed=bkeys!=nkeys
    out[repo]={'elapsed_sec':elapsed,'candidates':len(rows),'top10_changed':changed,
               'removed_from_top10':sorted(set(bkeys)-set(nkeys)),
               'added_to_top10':sorted(set(nkeys)-set(bkeys)),
               'base_top10':[(i+1,c['cid'],c['key'],c['score'],c['layers'],c['members']) for i,c in enumerate(base)],
               'new_top10':[(i+1,c['cid'],c['key'],c['score'],c['layers'],c['members']) for i,c in enumerate(new)]}
    if repo=='actual':
        for i,c in enumerate(rows,1):
            if any('getSyncError' in m for m in c['members']) and len(c['members'])==2:
                out[repo]['c075_rank']=i; out[repo]['c075']={'cid':c['cid'],'score':c['score'],'layers':c['layers'],'members':c['members']}
    print(repo,'cands',len(rows),'elapsed',elapsed,'top10_changed',changed,'removed',len(out[repo]['removed_from_top10']),'added',len(out[repo]['added_to_top10']),'c075',out[repo].get('c075_rank'))
json.dump(out,open('/tmp/r1_repo.json','w'),ensure_ascii=False,indent=1)
