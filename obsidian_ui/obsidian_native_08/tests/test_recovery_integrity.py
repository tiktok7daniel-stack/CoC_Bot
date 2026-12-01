import json, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from state import State, atomic_json

class RecoveryIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.p=self.root/'preferences.json'
        self.data=json.loads((ROOT/'catalog.json').read_text())
    def corrupt(self):
        raw=b'{broken\xff'; self.p.write_bytes(raw); return State(self.data,self.p),raw
    def test_navigation_preserves_corrupt_preferences(self):
        s,raw=self.corrupt(); s.workspace('royale'); s.navigate('Settings'); s.set_preference('large_text',True)
        self.assertEqual(self.p.read_bytes(),raw); self.assertIn('Original preferences preserved',s.notice)
    def test_reset_backs_up_original_and_recovers(self):
        s,raw=self.corrupt(); s.workspace('royale'); self.assertTrue(s.reset())
        b=list(self.root.glob('preferences.json.recovery-*.bak')); self.assertEqual(len(b),1); self.assertEqual(b[0].read_bytes(),raw)
        self.assertEqual(State(self.data,self.p).settings['workspace'],'royale')
    def test_backup_failure_preserves_original(self):
        s,raw=self.corrupt()
        with patch('state.tempfile.NamedTemporaryFile',side_effect=PermissionError('denied')): self.assertFalse(s.reset())
        self.assertEqual(self.p.read_bytes(),raw); self.assertIn('Recovery backup failed',s.notice)
    def test_export_cannot_overwrite_existing_file(self):
        s=State(self.data,self.p); p=self.root/'report.json'; p.write_bytes(b'original')
        self.assertFalse(s.export(p)); self.assertEqual(p.read_bytes(),b'original'); self.assertIn('already exists',s.notice)
    def test_export_cannot_overwrite_dangling_symlink(self):
        s=State(self.data,self.p); p=self.root/'report.json'; target=self.root/'missing'
        try: p.symlink_to(target)
        except (OSError,NotImplementedError): self.skipTest('Symlinks unavailable')
        self.assertFalse(s.export(p)); self.assertTrue(p.is_symlink()); self.assertFalse(target.exists())
    def test_atomic_export_no_clobber_on_race(self):
        p=self.root/'report.json'
        import os
        real=os.link
        def competing_writer(src,dst):
            Path(dst).write_bytes(b'competitor'); real(src,dst)
        with patch('state.os.link',side_effect=competing_writer):
            with self.assertRaises(FileExistsError): atomic_json(p,{'x':1},replace=False)
        self.assertEqual(p.read_bytes(),b'competitor'); self.assertEqual(list(self.root.iterdir()),[p])
    def test_new_export_valid_and_no_temp_files(self):
        s=State(self.data,self.p); p=self.root/'new.json'; self.assertTrue(s.export(p)); self.assertEqual(json.loads(p.read_text())['research'],s.research); self.assertEqual(list(self.root.iterdir()),[p])
    def test_link_unavailable_fails_closed(self):
        s=State(self.data,self.p); p=self.root/'new.json'
        with patch('state.os.link',side_effect=OSError('unsupported')): self.assertFalse(s.export(p))
        self.assertFalse(p.exists()); self.assertEqual(list(self.root.iterdir()),[])
    def test_nt_hardlink_permission_denied_uses_exclusive_create(self):
        s=State(self.data,self.p); p=self.root/'nt_new.json'; existing=self.root/'nt_existing.json'; existing.write_bytes(b'keep')
        with patch('state.os.name','nt'), patch('state.os.link',side_effect=PermissionError(13,'Access is denied')):
            self.assertTrue(s.export(p))
            self.assertFalse(s.export(existing))
        self.assertEqual(existing.read_bytes(),b'keep')
        self.assertEqual(json.loads(p.read_text())['research'],s.research)
    def test_nt_interrupted_write_removes_partial_file(self):
        s=State(self.data,self.p); p=self.root/'nt_interrupted.json'
        with patch('state.os.name','nt'), patch('state.os.link',side_effect=PermissionError(13,'Access is denied')), patch('state.json.dump',side_effect=[None,OSError('disk full')]):
            self.assertFalse(s.export(p))
        self.assertFalse(p.exists())
        self.assertEqual(list(self.root.iterdir()),[])
    def test_nt_fdopen_failure_closes_fd_and_removes_file(self):
        s=State(self.data,self.p); p=self.root/'nt_fdopen_fail.json'
        with patch('state.os.name','nt'), patch('state.os.link',side_effect=PermissionError(13,'Access is denied')), patch('state.os.fdopen',side_effect=RuntimeError('fdopen boom')):
            self.assertFalse(s.export(p))
        self.assertFalse(p.exists())
        self.assertEqual(list(self.root.iterdir()),[])
    def test_nt_concurrent_race_no_clobber(self):
        import threading
        p=self.root/'nt_race.json'
        results=[]
        barrier=threading.Barrier(2)
        def worker(idx):
            s=State(self.data,self.p)
            barrier.wait()
            with patch('state.os.name','nt'), patch('state.os.link',side_effect=PermissionError(13,'Access is denied')):
                results.append((idx,s.export(p)))
        t1=threading.Thread(target=worker,args=(1,))
        t2=threading.Thread(target=worker,args=(2,))
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(sum(1 for _,ok in results if ok),1)
        self.assertEqual(json.loads(p.read_text())['research'],State(self.data,self.p).research)
