"""Read-only reconciliation of original/cleaned COCO ZIPs and saved evaluation aggregates.
No inference, training, or client interaction. Python standard library only.
"""
import argparse, collections, hashlib, json, math, statistics, zipfile
from pathlib import Path

def sha(data): return hashlib.sha256(data).hexdigest()
def file_sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1<<20),b''): h.update(b)
    return h.hexdigest()
def read_split(z,split):
    n=f'{split}/_annotations.coco.json'; raw=z.read(n); return json.loads(raw),sha(raw)
def reconcile(a,b,split):
    old,oldsha=read_split(a,split); new,newsha=read_split(b,split)
    oi={i['id']:i for i in old['images']}; ni={i['id']:i for i in new['images']}
    oa=[v for v in old['annotations'] if v['image_id'] in ni]
    def canonical(rows): return sorted(json.dumps(r,sort_keys=True,separators=(',',':')) for r in rows)
    removed=set(oi)-set(ni); mismatches=[]; errors=[]; match=0; unreadable_removed=0; readable_removed=[]
    for i,rec in ni.items():
        if i not in oi: continue
        try:
            if sha(a.read(f'{split}/{oi[i]["file_name"]}'))==sha(b.read(f'{split}/{rec["file_name"]}')): match+=1
            else: mismatches.append(i)
        except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,KeyError) as e: errors.append({'id':i,'error':str(e)})
    for i in sorted(removed):
        try: a.read(f'{split}/{oi[i]["file_name"]}'); readable_removed.append(i)
        except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,KeyError): unreadable_removed+=1
    rec_ok=all(oi.get(i)==v for i,v in ni.items()); ann_ok=canonical(oa)==canonical(new['annotations'])
    cat_ok=canonical(old['categories'])==canonical(new['categories'])
    dates=collections.Counter(str(v.get('date_captured')) for v in ni.values())
    return {'original_annotations_sha256':oldsha,'cleaned_annotations_sha256':newsha,'original_images':len(oi),'retained_images':len(ni),'removed_images':len(removed),'original_annotations':len(old['annotations']),'retained_annotations':len(new['annotations']),'image_records_unchanged':rec_ok,'retained_annotation_records_equal':ann_ok,'category_records_equal':cat_ok,'retained_image_bytes_equal':match,'retained_image_byte_mismatches':mismatches,'retained_image_read_errors':errors,'removed_unreadable_by_zip':unreadable_removed,'removed_readable_by_zip_ids':readable_removed,'date_captured_values':dict(dates),'equivalent_on_retained_subset':rec_ok and ann_ok and cat_ok and match==len(ni)}
def metrics(j):
    p=j['per_class']; rows=list(p.values()); unm=j['unmapped_gt_by_class']; n=sum(v['gt'] for v in rows); u=sum(unm.values()); tp=0
    for v in rows:
        k=round(v['gt']*v['recall@0.45']); assert abs(k/v['gt']-v['recall@0.45'])<=0.00005+1e-12; tp+=k
    ap=statistics.mean(v['ap50'] for v in rows)
    loo=[statistics.mean(v['ap50'] for k,v in p.items() if k!=x) for x in p]
    det=sum(v['dets@0.45'] for v in rows)
    return {'mapped_classes':len(p),'unmapped_classes_with_gt':len(unm),'mapped_gt':n,'unmapped_gt':u,'total_gt':n+u,'mapped_annotation_fraction':n/(n+u),'mapped_class_fraction':len(p)/(len(p)+len(unm)),'tp_reconstructed_from_rounded_class_recall':tp,'mapped_class_detections_at_threshold':det,'recomputed_macro_ap50_from_rounded_values':ap,'recomputed_recall_mapped':tp/n,'ap_zero_classes':sum(v['ap50']==0 for v in rows),'ap_one_classes':sum(v['ap50']==1 for v in rows),'classes_under_5_gt':sum(v['gt']<5 for v in rows),'classes_at_least_20_gt':sum(v['gt']>=20 for v in rows),'max_class_gt':max(v['gt'] for v in rows),'leave_one_class_out_macro_range':[min(loo),max(loo)],'leave_one_class_out_is_not_ci':True,'hypothetical_zero_credit_for_unmapped':{'macro_ap50':sum(v['ap50'] for v in rows)/(len(p)+len(unm)),'recall':tp/(n+u),'note':'Accounting sensitivity only; unmapped classes are not demonstrated unsupported. Not measured full-coverage performance.'},'reported_counts_reconcile':n==j['gt_instances_scored'] and u==j['gt_instances_unmapped'] and len(p)==j['shared_classes_with_gt'],'reported_metrics_reconcile':abs(ap-j['mAP50_shared_classes_macro'])<0.0001 and abs(tp/n-j['recall@0.45_micro'])<0.0001}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('original',type=Path);p.add_argument('cleaned',type=Path);p.add_argument('evaluation',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    j=json.loads(a.evaluation.read_text());
    with zipfile.ZipFile(a.original) as o,zipfile.ZipFile(a.cleaned) as c: splits={s:reconcile(o,c,s) for s in ('train','valid','test')}
    r={'script_sha256':file_sha(Path(__file__)),'input_sha256':{k:file_sha(getattr(a,k)) for k in ('original','cleaned','evaluation')},'splits':splits,'saved_evaluation':metrics(j),'recorded_annotation_hash_matches_original_test':j['annotations_sha256']==splits['test']['original_annotations_sha256'],'recorded_annotation_hash_matches_cleaned_test':j['annotations_sha256']==splits['test']['cleaned_annotations_sha256'],'recorded_image_count_matches_retained_test':j['images_evaluated']==splits['test']['retained_images'],'limits':['No model inference. Historical metrics are read from saved JSON and recomputed only at aggregate level.','Matching retained records and bytes does not prove which images were actually evaluated in the historical run.','ZIP-readable is not the same as semantically valid image data.','No independence, annotation correctness or rights claim.','Export timestamp fields do not establish original capture dates.']}
    a.out.write_text(json.dumps(r,indent=2,sort_keys=True)+'\n');print(json.dumps(r,indent=2))
if __name__=='__main__':main()
