import copy, tempfile, unittest
from pathlib import Path
from gate import audit,check_native,check_verdicts,check_suite

def native():
    return dict(status='MEASURED',selftest=True,determinism_in_process={'same_seed_identical':True},determinism_cross_process={'identical':True,'equals_in_process':True},idle_matches={'all_terminate':True},repo_engine_tests={'exit':0,'pass_lines':45,'fail_lines':0,'tail':[]})

class GateTests(unittest.TestCase):
    def test_native_pass(self): self.assertEqual(check_native(native())[0],'PASS')
    def test_known_missing_dependency(self):
        d=native();d['repo_engine_tests'].update(exit=1,pass_lines=16,tail=["ImportError: cannot import name 'learn' from 'royale'"]);self.assertEqual(check_native(d)[0],'BLOCKED')
    def test_other_child_error(self):
        d=native();d['repo_engine_tests']['exit']=1;self.assertEqual(check_native(d)[0],'FAIL')
    def test_hidden_failure(self):
        d=native();d['repo_engine_tests']['fail_lines']=1;self.assertEqual(check_native(d)[0],'FAIL')
    def test_native_flag(self):
        d=native();d['selftest']=False;self.assertEqual(check_native(d)[0],'FAIL')
    def test_verdict_observations(self): self.assertEqual(check_verdicts({'checks':{'a':{'pass':True},'b':{'pass':None}}},1)[0],'PASS')
    def test_verdict_false(self): self.assertEqual(check_verdicts({'checks':{'a':{'pass':False}}},1)[0],'FAIL')
    def test_verdict_missing(self): self.assertEqual(check_verdicts({'checks':{}},1)[0],'FAIL')
    def test_unittest(self): self.assertEqual(check_suite('Ran 2 tests in 0.1s\n\nOK\n')[0],'PASS')
    def test_unittest_conflict(self): self.assertEqual(check_suite('FAIL: x\nRan 2 tests in 0.1s\nOK\n')[0],'FAIL')
    def test_missing_evidence(self):
        with tempfile.TemporaryDirectory() as d:self.assertEqual(audit(Path(d))['status'],'BLOCKED')
    def test_bad_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'m019_native.json').write_text('{}');self.assertEqual(audit(p)['status'],'FAIL')
if __name__=='__main__':unittest.main()
