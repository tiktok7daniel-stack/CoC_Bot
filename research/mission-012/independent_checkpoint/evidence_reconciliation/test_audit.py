import io,json,unittest,zipfile
from audit import reconcile,metrics

def archive(change_image=False, change_annotation=False):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        d={'images':[{'id':1,'file_name':'a.jpg'}],'categories':[{'id':1,'name':'x'}],'annotations':[{'id':1,'image_id':1,'category_id':1,'bbox':[0,0,2 if change_annotation else 1,1]}]}
        z.writestr('test/_annotations.coco.json',json.dumps(d));z.writestr('test/a.jpg',b'changed' if change_image else b'original')
    b.seek(0);return zipfile.ZipFile(b)
class AuditTests(unittest.TestCase):
    def test_equal(self):
        with archive() as a, archive() as b:self.assertTrue(reconcile(a,b,'test')['equivalent_on_retained_subset'])
    def test_changed_bytes(self):
        with archive() as a, archive(change_image=True) as b:
            r=reconcile(a,b,'test');self.assertFalse(r['equivalent_on_retained_subset']);self.assertEqual(r['retained_image_byte_mismatches'],[1])
    def test_changed_annotation(self):
        with archive() as a, archive(change_annotation=True) as b:
            r=reconcile(a,b,'test');self.assertFalse(r['equivalent_on_retained_subset']);self.assertFalse(r['retained_annotation_records_equal'])
    def test_aggregate(self):
        j={'per_class':{'x':{'gt':3,'ap50':0.5,'recall@0.45':0.3333,'dets@0.45':2},'y':{'gt':1,'ap50':0,'recall@0.45':0,'dets@0.45':0}},'unmapped_gt_by_class':{'z':4},'gt_instances_scored':4,'gt_instances_unmapped':4,'shared_classes_with_gt':2,'mAP50_shared_classes_macro':0.25,'recall@0.45_micro':0.25}
        r=metrics(j);self.assertEqual(r['tp_reconstructed_from_rounded_class_recall'],1);self.assertTrue(r['reported_metrics_reconcile']);self.assertEqual(r['hypothetical_zero_credit_for_unmapped']['recall'],0.125)
if __name__=='__main__':unittest.main()
