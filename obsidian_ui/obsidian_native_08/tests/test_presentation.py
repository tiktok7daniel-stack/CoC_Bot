import json, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from state import State
from presentation import Presentation

class PresentationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'preferences.json'
        self.s=State(json.loads((ROOT/'catalog.json').read_text()),self.path)
        self.p=Presentation(self.s);self.p.refresh()
        self.s.workspace('royale');self.p.refresh()
    def test_selection_does_not_replace_gallery(self):
        old=self.p.cards; self.s.select('knight');self.assertEqual(self.p.refresh(),(True,False));self.assertIs(old,self.p.cards);self.assertEqual(self.p.snapshot['detail']['id'],'knight')
    def test_navigation_does_not_recompute_gallery(self):
        with patch.object(self.s,'filter_cards', wraps=self.s.filter_cards) as f:
            self.s.navigate('Collection');self.assertEqual(self.p.refresh(),(True,False));f.assert_not_called()
    def test_preferences_do_not_recompute_gallery(self):
        with patch.object(self.s,'filter_cards',wraps=self.s.filter_cards) as f:
            self.s.set_preference('large_text',True);self.assertEqual(self.p.refresh(),(True,False));f.assert_not_called()
    def test_search_changes_model(self):
        self.s.set_filter('knight','All',False);self.assertEqual(self.p.refresh(),(True,True));self.assertTrue(all('knight' in c['name'].lower() for c in self.p.cards))
    def test_repeat_filter_no_change(self):
        self.s.set_filter('knight','All',False);self.p.refresh();self.s.set_filter('knight','All',False);self.assertEqual(self.p.refresh(),(False,False))
    def test_case_only_search_preserves_model(self):
        self.s.set_filter('knight','All',False);self.p.refresh();old=self.p.cards;self.s.set_filter('KNIGHT','All',False);self.assertEqual(self.p.refresh(),(True,False));self.assertIs(old,self.p.cards)
    def test_workspace_changes_model(self):
        self.s.workspace('clans');self.assertEqual(self.p.refresh(),(True,True));self.assertEqual(self.p.cards,[])
    def test_saved_updates_model(self):
        self.s.select('knight');self.p.refresh();self.s.toggle_saved();self.assertEqual(self.p.refresh(),(True,True));self.assertTrue(next(x for x in self.p.cards if x['id']=='knight')['saved'])
    def test_clear_activity_detected(self):
        self.assertTrue(self.p.snapshot['events']);self.s.events.clear();self.assertEqual(self.p.refresh(),(True,False));self.assertEqual(self.p.snapshot['events'],[])
    def test_unchanged_no_signal(self):self.assertEqual(self.p.refresh(),(False,False))
    def test_cannot_export_over_preferences(self):
        old=self.path.read_bytes();self.assertFalse(self.s.export(self.path));self.assertEqual(old,self.path.read_bytes())
    def test_cannot_export_over_preferences_alias(self):
        alias=self.path.parent/'alias.json'
        try: alias.hardlink_to(self.path)
        except (OSError,NotImplementedError): self.skipTest('Hardlinks unavailable')
        old=self.path.read_bytes();self.assertFalse(self.s.export(alias));self.assertEqual(old,self.path.read_bytes())
    def test_safe_export(self):
        old=self.path.read_bytes();dst=self.path.parent/'report.json';self.assertTrue(self.s.export(dst));self.assertEqual(old,self.path.read_bytes());self.assertEqual(json.loads(dst.read_text())['research']['games'],440)
if __name__=='__main__':unittest.main()
