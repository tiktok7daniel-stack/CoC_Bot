"""Local visual cross-check of the calibrated eight-card hand. No game inputs."""
import argparse
import json
from pathlib import Path
import threading
import numpy as np
from PIL import Image
from .opening_probe import roi

BOXES=[(x+22,1640,x+160,1760) for x in (245,450,650,855)]
ROOT=Path('runtime/official-hand-reference')

# The reference templates are static files: load and normalise them once per process (keyed by the index file,
# so a rebuilt reference set is picked up), not on every identify() during match verification.
_TEMPLATE_LOCK=threading.Lock()
_TEMPLATE_CACHE={}


def build():
    from .memory_policy import parse_snapshot
    ROOT.mkdir(exist_ok=True);records=[]
    for folder in sorted(Path('runtime/memory-next').glob('auto-practice-*')):
        if not (folder/'events.jsonl').exists():continue
        events=[json.loads(s) for s in (folder/'events.jsonl').read_text().splitlines()]
        observations=[]
        for e in events:
            if e['kind']!='observation':continue
            try:s=parse_snapshot(e['snapshot'])
            except ValueError:continue
            observations.append(s)
        for frame in sorted(folder.glob('frame-t*.png')):
            meta=json.loads(frame.with_suffix('.json').read_text());t=meta['capture_started_ns']
            before=[s for s in observations if s['ended_ns']<t]
            after=[s for s in observations if s['captured_ns']>meta['capture_ended_ns']]
            if not before or not after:continue
            a,b=before[-1],after[0]
            if a['hand_slots']!=b['hand_slots'] or t-a['ended_ns']>2e9 or b['captured_ns']-t>3e9:continue
            if any(e['kind']=='input_consumed' and t-2e9<e['time_ns']<t+1e9 for e in events):continue
            with Image.open(frame) as im:
                for slot,di in enumerate(a['hand_slots']):
                    cid=a['deck'][di]['card_id'];p=ROOT/f'{cid}-{len(records):04}.png'
                    im.crop(BOXES[slot]).save(p)
                    records.append(dict(card_id=cid,path=p.name,source=str(frame),slot=slot))
    # Explicitly reviewed independent calibration images and calibrated card-art portraits
    # survive rebuilding the automatically collected practice templates. Never self-label a live hand.
    manual=ROOT/'reviewed.json'
    if manual.exists():records+=json.loads(manual.read_text())
    existing_index=ROOT/'index.json'
    if existing_index.exists():
        records+=[r for r in json.loads(existing_index.read_text())
                  if '-art-' in Path(r['path']).name and (ROOT/Path(r['path']).name).is_file()]
    (ROOT/'index.json').write_text(json.dumps(records,indent=2))
    from collections import Counter
    print(dict(Counter(r['card_id'] for r in records)))


def _load_templates():
    """(card ids, one zero-mean unit-norm row per template, start row of each card id): correlation() as a dot product."""
    refs=json.loads((ROOT/'index.json').read_text());templates={}
    for r in refs:
        with Image.open(ROOT/r['path']) as im:
            arr=np.asarray(im.convert('RGB').resize((60,52),Image.Resampling.BILINEAR),dtype=np.float32)
            templates.setdefault(r['card_id'],[]).append(arr)
    cids=list(templates);rows=[];starts=[]
    for cid in cids:
        starts.append(len(rows))
        for arr in templates[cid]:
            row=arr.ravel()-arr.mean()
            rows.append(row/max(1e-9,float(np.linalg.norm(row))))
    return cids,np.stack(rows),np.asarray(starts)


def reference_templates():
    index=ROOT/'index.json'
    stat=index.stat()
    key=(str(index.resolve()),stat.st_mtime_ns,stat.st_size)
    with _TEMPLATE_LOCK:
        cached=_TEMPLATE_CACHE.get(key)
        if cached is None:
            cached=_load_templates()
            _TEMPLATE_CACHE.clear();_TEMPLATE_CACHE[key]=cached
        return cached


def preload_async():
    """Load the reference templates in the background (before a battle), so verification never waits on disk."""
    def load():
        try:reference_templates()
        except Exception:pass                  # identify() raises the same error where it matters
    threading.Thread(target=load,name='hand-templates',daemon=True).start()


def identify(source):
    """source: the screenshot file, or the captured RGB array (or PIL image) itself, so no PNG round trip is needed."""
    cids,matrix,starts=reference_templates()
    if isinstance(source,np.ndarray):
        return _identify_image(Image.fromarray(source),cids,matrix,starts)
    if isinstance(source,Image.Image):
        return _identify_image(source.convert('RGB'),cids,matrix,starts)
    with Image.open(source) as im:
        return _identify_image(im.convert('RGB'),cids,matrix,starts)


def _identify_image(im,cids,matrix,starts):
    if im.size!=(1080,1920):raise ValueError('Hand screen calibration changed')
    results=[]
    for box in BOXES:
        crops=np.stack([roi(im,(box[0]+dx,box[1],box[2]+dx,box[3]),(60,52)).ravel() for dx in (-2,0,2)])
        crops=crops-crops.mean(axis=1,keepdims=True)
        crops/=np.maximum(1e-9,np.linalg.norm(crops,axis=1,keepdims=True))
        # Best correlation of any crop shift with any template of each card id (same values as correlation()).
        best=np.maximum.reduceat((crops@matrix.T).max(axis=0),starts)
        scores=sorted(((float(value),cid) for value,cid in zip(best,cids)),reverse=True)
        score,cid=scores[0];margin=score-scores[1][0]
        results.append(dict(card_id=cid,score=float(score),margin=float(margin),confident=score>=.94 and margin>=.07))
    return results


def main():
    p=argparse.ArgumentParser();p.add_argument('--build',action='store_true');p.add_argument('--image',type=Path);a=p.parse_args()
    if a.build:build()
    if a.image:print(json.dumps(identify(a.image),indent=2))


if __name__=='__main__':main()
