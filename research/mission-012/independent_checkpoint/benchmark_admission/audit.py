"""Read-only offline COCO benchmark eligibility checks; never approves rights or label correctness."""
import argparse, collections, hashlib, json, zipfile
from pathlib import Path

SPLITS = ('train','valid','test')
GROUP_FIELDS = ('match_id','game_id','video_id','sequence_id','replay_id','source_group_id')


def digest(path):
    with open(path,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def audit(path, min_instances=20, min_groups=5):
    if min_instances < 1 or min_groups < 1:
        raise ValueError('thresholds must be positive')
    out = {'archive_sha256':digest(path), 'thresholds':{'instances':min_instances,'source_groups':min_groups}, 'splits':{}, 'checks':{},'review_required':['upstream content rights','actual model training membership','annotation completeness and correctness','source group authenticity']}
    image_hashes = collections.defaultdict(set)
    groups = collections.defaultdict(set)
    pooled = collections.Counter()
    defects = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for split in SPLITS:
            fn = f'{split}/_annotations.coco.json'
            d = json.loads(z.read(fn))
            images = {im['id']:im for im in d['images']}
            cats = {c['id']:c['name'] for c in d['categories']}
            if len(images)!=len(d['images']) or len(cats)!=len(d['categories']) or len(set(cats.values()))!=len(cats):
                defects.append(f'{split}: duplicate image/category identity')
            per_class=collections.Counter(); per_class_groups=collections.defaultdict(set); image_groups={}
            for i,im in images.items():
                entry=f'{split}/{im["file_name"]}'
                if entry not in names:
                    defects.append(f'{split}: image missing {i}')
                else:
                    image_hashes[hashlib.sha256(z.read(entry)).hexdigest()].add(split)
                # Only explicit group IDs; never infer from file names or export timestamps.
                for key in GROUP_FIELDS:
                    val=im.get(key)
                    if isinstance(val,(str,int)) and not isinstance(val,bool) and str(val).strip():
                        g=f'{key}:{val}'; image_groups[i]=g; groups[g].add(split); break
            for a in d['annotations']:
                i,c=a['image_id'],a['category_id']
                if i not in images or c not in cats:
                    defects.append(f'{split}: orphan annotation'); continue
                n=cats[c]; per_class[n]+=1
                if i in image_groups: per_class_groups[n].add(image_groups[i])
            pooled.update(per_class)
            out['splits'][split]={'images':len(images),'annotations':len(d['annotations']), 'images_with_explicit_group':len(image_groups), 'distinct_explicit_groups':len(set(image_groups.values())), 'classes_with_instances':len(per_class), 'classes_meeting_instance_threshold':sum(n>=min_instances for n in per_class.values()), 'classes_meeting_both_thresholds':sum(n>=min_instances and len(per_class_groups[c])>=min_groups for c,n in per_class.items()), 'per_class':{c:{'instances':n,'explicit_groups':len(per_class_groups[c])} for c,n in sorted(per_class.items())}}
    out['checks']={'structural_defects':defects,'cross_split_exact_image_hashes':sum(len(v)>1 for v in image_hashes.values()),'cross_split_explicit_groups':sum(len(v)>1 for v in groups.values()), 'all_images_explicitly_grouped':all(s['images']>0 and s['images']==s['images_with_explicit_group'] for s in out['splits'].values()),'pooled_classes_meeting_instance_threshold':sum(n>=min_instances for n in pooled.values()), 'pooling_is_not_a_held_out_test':True}
    reasons=[]
    if defects: reasons.append('structural defects')
    if out['checks']['cross_split_exact_image_hashes']: reasons.append('exact image overlap between splits')
    if out['checks']['cross_split_explicit_groups']: reasons.append('explicit source-group overlap between splits')
    if not out['checks']['all_images_explicitly_grouped']: reasons.append('source-group coverage incomplete')
    if not out['splits']['test']['classes_meeting_both_thresholds']: reasons.append('no test class meets both support thresholds')
    out['structural_gate']='BLOCKED' if reasons else 'REVIEW_REQUIRED'
    out['blockers']=reasons
    out['adoption']='NOT_APPROVED: human evidence review always required'
    return out

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('archive',type=Path);p.add_argument('--out',required=True,type=Path); p.add_argument('--min-instances',type=int,default=20);p.add_argument('--min-groups',type=int,default=5)
    a=p.parse_args(); r=audit(a.archive,a.min_instances,a.min_groups); a.out.write_text(json.dumps(r,indent=2,sort_keys=True)+'\n');print(r['structural_gate'],r['blockers'])
