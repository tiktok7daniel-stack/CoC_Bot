import json,tempfile,unittest,zipfile
from pathlib import Path
from audit import audit

class Tests(unittest.TestCase):
    def fixture(self, *, shared_group=False, shared_image=False, missing_group=False, sparse=False, missing_image=False):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);p=Path(tmp.name)/'fixture.zip'
        with zipfile.ZipFile(p,'w') as z:
            for split in ('train','valid','test'):
                im={'id':1,'file_name':'a.jpg'}
                if not missing_group: im['video_id']='same' if shared_group else split
                d={'images':[im],'categories':[{'id':0,'name':'object'}],'annotations':[{'image_id':1,'category_id':0} for _ in range(1 if sparse else 2)]}
                z.writestr(f'{split}/_annotations.coco.json',json.dumps(d))
                if not missing_image: z.writestr(f'{split}/a.jpg',b'same' if shared_image else split.encode())
        return p
    def test_structural_success_still_needs_review(self):
        r=audit(self.fixture(),2,1);self.assertEqual(r['structural_gate'],'REVIEW_REQUIRED');self.assertTrue(r['adoption'].startswith('NOT_APPROVED'))
    def test_group_overlap(self):
        r=audit(self.fixture(shared_group=True),2,1);self.assertEqual(r['checks']['cross_split_explicit_groups'],1);self.assertEqual(r['structural_gate'],'BLOCKED')
    def test_image_overlap(self):
        r=audit(self.fixture(shared_image=True),2,1);self.assertEqual(r['checks']['cross_split_exact_image_hashes'],1);self.assertEqual(r['structural_gate'],'BLOCKED')
    def test_missing_group(self):
        r=audit(self.fixture(missing_group=True),2,1);self.assertFalse(r['checks']['all_images_explicitly_grouped']);self.assertEqual(r['structural_gate'],'BLOCKED')
    def test_sparse(self):
        self.assertEqual(audit(self.fixture(sparse=True),2,1)['structural_gate'],'BLOCKED')
    def test_missing_image(self):
        self.assertTrue(audit(self.fixture(missing_image=True),2,1)['checks']['structural_defects'])
    def test_threshold_validation(self):
        with self.assertRaises(ValueError):audit(self.fixture(),0,1)

if __name__=='__main__':unittest.main()
