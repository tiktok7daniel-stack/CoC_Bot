"""Summarize existing frozen simulator evidence; no model execution or training."""
import argparse, hashlib, json, statistics
from pathlib import Path

def require(condition, message):
    if not condition: raise ValueError(message)

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path): return json.loads(path.read_text(encoding='utf-8'))

def score(g):
    r,s=g['final_native_reward0'],g['candidate_side']
    require(g['done'] is True and r in (-1,0,1) and s in (0,1),'invalid terminal outcome')
    return .5 if r==0 else float((r==1 and s==0) or (r==-1 and s==1))

def mode(r): return r.get('mode', 'compare' if r.get('masked') else 'control')

def signature(j):
    return [(mode(r),r['deck'],r['seed'],[(g['candidate_side'],g['trace_sha256'],g['done'],g['final_native_reward0'],g['final_tower_hp'],g['tick']) for g in r['games']]) for r in j['pairs']]

def summarize(j, primary_mode='compare'):
    seen=set(); group={}; controls=0; all_games=0
    for r in j['pairs']:
        k=(mode(r),r['deck'],r['seed']); require(k not in seen,'duplicate pair'); seen.add(k)
        require(sorted(g['candidate_side'] for g in r['games'])==[0,1],'missing seat pair')
        scores=[score(g) for g in r['games']]; all_games+=2
        if mode(r)==primary_mode: group.setdefault(r['deck'],[]).extend(scores)
        else:
            require(statistics.mean(scores)==.5,'same-model accounting control failed'); controls+=2
    scores=[x for v in group.values() for x in v]
    require(bool(scores),'no comparison games')
    return dict(games=len(scores),wins=scores.count(1),draws=scores.count(.5),losses=scores.count(0),controls=controls,all_games=all_games,score=statistics.mean(scores),deck_scores={str(k):statistics.mean(v) for k,v in sorted(group.items())},deck_game_counts={str(k):len(v) for k,v in sorted(group.items())})

def run(root):
    paths={'m027':('mission027/results.json','mission027/repeat.json'),'m028':('mission028/results.json','mission028/repeat.json'),'m029':('mission029/primary/results.json','mission029/repeat/results.json')}
    panels={}; inputs={}; raw={}
    for key,(a,b) in paths.items():
        x,y=read(root/a),read(root/b); raw[key]=x
        require(signature(x)==signature(y),f'{key}: repeat signature mismatch')
        require(x['environment']==y['environment'],f'{key}: environment mismatch')
        s=summarize(x); s['repeat_signature_match']=True
        panels[key]=s;inputs[a]=sha(root/a);inputs[b]=sha(root/b)
    a,b=raw['m028'],raw['m029']; ea,eb=a['environment'],b['environment']
    for k in ('input_sha256','engine_sha256','python','numpy','onnxruntime','provider','workers'):
        require(ea[k]==eb[k],f'comparison environment differs: {k}')
    require(all(eb['scripts_sha256'].get(k)==v for k,v in ea['scripts_sha256'].items()),'comparison adapter differs')
    for k in ('decision_ticks','max_ticks','score','shared_selector','history'):
        require(a['design'][k]==b['design'][k],f'protocol differs: {k}')
    ds=[{tuple(sorted(d)) for d in x['design']['decks']} for x in (a,b)]
    require(not ds[0]&ds[1] and len(ds[0])==len(a['design']['decks']) and len(ds[1])==len(b['design']['decks']),'deck overlap or duplicate')
    for k in ('m028','m029'):
        p=panels[k]; saved=raw[k]['summaries']['compare']; require(all(p[f]==saved[f] for f in ('games','wins','losses','draws','score')),'stored summary differs');p['ci95_recorded_conditional']=saved['ci95_paired_stratified_bootstrap'];p['latency_recorded']=saved['latency']
    c=read(root/'mission027/corrected_results.json');inputs['mission027/corrected_results.json']=sha(root/'mission027/corrected_results.json');require(all(panels['m027'][k]==c['summaries']['full_vs_masked'][k] for k in ('games','wins','losses','draws','score')),'M027 corrected summary differs')
    panels['m027']['ci95_recorded_conditional']=c['summaries']['full_vs_masked']['ci95_paired_stratified_bootstrap']
    p,q=panels['m028'],panels['m029'];d=list(p['deck_scores'].values())+list(q['deck_scores'].values()); n=p['games']+q['games']; wins=p['wins']+q['wins']; draws=p['draws']+q['draws']
    return dict(experiment='M030 closure of frozen offline comparisons',input_sha256=inputs,script_sha256=sha(Path(__file__)),panels=panels,descriptive_combination=dict(games=n,wins=wins,losses=n-wins-draws,draws=draws,unique_unordered_decks=len(d),game_weighted_score=(wins+.5*draws)/n,equal_deck_weight_score=statistics.mean(d),deck_scores_above_half=sum(v>.5 for v in d),deck_scores_equal_half=sum(v==.5 for v in d),deck_scores_below_half=sum(v<.5 for v in d),deck_score_range=[min(d),max(d)],original_panel_weight_game=p['games']/n,original_panel_weight_deck=len(p['deck_scores'])/len(d),pooled_ci='NOT ESTIMATED: selected deck groups and different sampling weights; no population inference'),total_primary_games_including_controls=sum(p['all_games'] for p in panels.values()),same_input_hashes_M028_M029=True,disjoint_panel_card_sets=True,decision='Keep both frozen checkpoints as research references; no universal winner, no production adoption.',limitations=['No new model or simulator execution in M030; summaries recomputed from saved raw games.','M027 ablation is not pooled with M028/M029 model comparison.','Paired CIs in prior experiments are conditional on fixed deck groups. Equal-deck weighting is descriptive, not a population estimate.','Native engine fidelity, independent real replay accuracy, user detector and Windows GPU performance are unverified.'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('out',type=Path);a=p.parse_args();a.out.write_text(json.dumps(run(a.root),indent=2,sort_keys=True)+'\n')
