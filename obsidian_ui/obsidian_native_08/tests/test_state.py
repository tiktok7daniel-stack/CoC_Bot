import json, tempfile, unittest, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from state import State, atomic_json

class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.path=Path(self.tmp.name)/'prefs.json'; self.data=json.loads((ROOT/'catalog.json').read_text()); self.s=State(self.data,self.path)
    def royale(self): self.s.workspace('royale')
    def test_initial_empty(self): self.assertEqual(self.s.filter_cards(),[])
    def test_catalogue(self): self.royale(); self.assertEqual(len(self.s.filter_cards()),len(self.data['cards'])); self.assertEqual(len(self.s.filter_cards()),186)
    def test_search(self): self.royale(); self.s.set_filter('kNiGhT','All',False); self.assertTrue(all('knight' in x['name'].lower() or 'knight' in x['slug'].lower() for x in self.s.filter_cards())); self.assertGreater(len(self.s.filter_cards()),0)
    def test_search_metadata(self):
        self.royale()
        self.s.set_filter('win condition', 'All', False)
        hits = self.s.filter_cards()
        self.assertGreater(len(hits), 0)
        self.assertTrue(any(h['id'] == 'hog_rider' for h in hits))
    def test_variants_and_related(self):
        self.royale()
        expected = {
            'Base': sum(1 for c in self.data['cards'] if c['variant'] == 'base'),
            'Evolution': sum(1 for c in self.data['cards'] if c['variant'] == 'evo'),
            'Hero': sum(1 for c in self.data['cards'] if c['variant'] == 'hero'),
        }
        for label, count in expected.items():
            self.s.set_filter('', 'All', False, variant=label)
            self.assertEqual(len(self.s.filter_cards()), count)
        self.s.set_filter('', 'All', False, variant='All')
        self.assertTrue(self.s.select('knight'))
        related_ids = {r['id'] for r in self.s.detail()['related']}
        self.assertEqual(related_ids, {'evo_knight', 'hero_knight'})
    def test_sorting_variants_and_unknown_elixir(self):
        self.royale()
        self.s.set_filter('', 'All', False, sort_by='Elixir Low–High')
        cards_asc = self.s.filter_cards()
        self.assertEqual(cards_asc[-1]['costLabel'], '?')
        numeric_asc = [c['cost'] for c in cards_asc if c['cost'] is not None]
        self.assertEqual(numeric_asc, sorted(numeric_asc))
        self.s.set_filter('', 'All', False, sort_by='Elixir High–Low')
        cards_desc = self.s.filter_cards()
        self.assertEqual(cards_desc[-1]['costLabel'], '?')
        numeric_desc = [c['cost'] for c in cards_desc if c['cost'] is not None]
        self.assertEqual(numeric_desc, sorted(numeric_desc, reverse=True))
    def test_missing(self): self.royale(); self.s.set_filter('___','All',False); self.assertEqual(self.s.filter_cards(),[])
    def test_rarity(self):
        self.royale()
        expected_common = sum(1 for c in self.data['cards'] if c['rarity'] == 'Common')
        self.s.set_filter('','Common',False)
        self.assertEqual(len(self.s.filter_cards()), expected_common)
    def test_filter_reset(self): self.royale(); self.s.set_filter('___','Hero',True,sort_by='Rarity'); self.s.reset_filters(); self.assertEqual(len(self.s.filter_cards()),len(self.data['cards'])); self.assertEqual(self.s.variant,'All'); self.assertEqual(self.s.sort_by,'Name A–Z')
    def test_sort(self): self.royale(); names=[x['name'] for x in self.s.filter_cards()]; self.assertEqual(names,sorted(names,key=str.casefold))
    def test_select(self): self.royale(); self.assertTrue(self.s.select('knight')); self.assertEqual(self.s.detail()['name'],'Knight'); self.assertFalse(self.s.select('missing'))
    def test_filter_clears_detail(self): self.royale(); self.s.select('knight'); self.s.set_filter('___','All',False); self.assertEqual(self.s.detail(),{})
    def test_save_reload(self): self.royale(); self.s.select('knight'); self.s.toggle_saved(); self.s.set_filter('','All',True); self.assertEqual(len(self.s.filter_cards()),1); r=State(self.data,self.path); self.assertEqual(r.settings['saved'],['knight'])
    def test_remove_saved(self): self.royale(); self.s.select('knight'); self.s.toggle_saved(); self.s.toggle_saved(); self.assertEqual(self.s.settings['saved'],[])
    def test_removed_saved_selection(self):
        self.royale(); self.s.select('knight'); self.s.toggle_saved(); self.s.set_filter('','All',True); self.s.toggle_saved(); self.assertEqual(self.s.detail(),{}); self.assertEqual(self.s.filter_cards(),[])
    def test_workspace_isolation(self): self.royale(); self.s.select('knight'); self.s.workspace('clans'); self.assertEqual(self.s.detail(),{}); self.assertEqual(self.s.filter_cards(),[])
    def test_invalid_page_and_workspace(self): self.assertFalse(self.s.navigate('invalid')); self.assertFalse(self.s.workspace('invalid'))
    def test_prefs(self): self.royale(); self.s.navigate('Settings'); self.s.set_preference('large_text',True); self.s.set_preference('reduced_motion',True); r=State(self.data,self.path); self.assertTrue(r.settings['large_text']); self.assertTrue(r.settings['reduced_motion']); self.assertEqual(r.settings['page'],'Settings')
    def test_reset(self): self.royale(); self.s.set_preference('large_text',True); self.s.select('knight'); self.s.toggle_saved(); self.s.reset(); self.assertFalse(self.s.settings['large_text']); self.assertEqual(self.s.settings['workspace'],'royale'); self.assertEqual(self.s.settings['saved'],[])
    def test_invalid_preferences(self): atomic_json(self.path,{'workspace':'x','saved':[None,{},'missing','knight'],'large_text':'false'}); r=State(self.data,self.path); self.assertEqual(r.settings['workspace'],''); self.assertEqual(r.settings['saved'],['knight']); self.assertFalse(r.settings['large_text'])
    def test_corrupt_file(self): self.path.write_text('{'); r=State(self.data,self.path); self.assertIn('could not be read',r.notice)
    def test_unwritable_path(self): self.s.path=Path(self.tmp.name); self.assertFalse(self.s.persist()); self.assertIn('session only',self.s.notice)
    def test_export(self): p=Path(self.tmp.name)/'report.json'; self.assertTrue(self.s.export(p)); d=json.loads(p.read_text()); self.assertEqual(d['research']['games'],440); self.assertIn('no live telemetry',d['scope'])
    def test_export_failure(self): self.assertFalse(self.s.export(Path(self.tmp.name))); self.assertIn('Export failed',self.s.notice)
    def test_bounded_activity(self): [self.s.log(str(i)) for i in range(250)]; self.assertEqual(len(self.s.events),200)
    def test_duplicate_identity(self): self.data['cards'].append(self.data['cards'][0]); self.assertRaises(ValueError,State,self.data,self.path)
if __name__=='__main__': unittest.main()
