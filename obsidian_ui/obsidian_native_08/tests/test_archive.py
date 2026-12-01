import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from archive import load_catalog
from state import State

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copy(ROOT / 'catalog.json', self.root)
        shutil.copytree(ROOT / 'evidence', self.root / 'evidence')

    def test_exact_archives(self):
        r = load_catalog(self.root)['research']
        self.assertTrue(r['available'])
        self.assertEqual((r['games'], r['groups'], r['restore']), (440, 20, '7/8'))
        self.assertEqual(r['restoreStatus'], 'BLOCKED')
        self.assertIn('1 blocked', r['restoreDetail'])
        self.assertEqual([x['wins'] for x in r['panels']], [168,127,128])
        self.assertEqual([x['games'] for x in r['panels']], [200,200,240])
        self.assertIn('255/440', r['combinedDetail'])

    def test_cached_numbers_not_used(self):
        p = self.root / 'catalog.json'
        d = json.loads(p.read_text()); d['research']['games'] = 99999
        p.write_text(json.dumps(d))
        self.assertEqual(load_catalog(self.root)['research']['games'], 440)

    def test_tampering_fails_closed(self):
        p = self.root / 'evidence' / 'comparisons.json'
        p.write_bytes(p.read_bytes()+b' ')
        d = load_catalog(self.root)
        self.assertFalse(d['research']['available'])
        self.assertEqual(d['research']['panels'], [])
        self.assertEqual(d['research']['games'], '—')
        self.assertNotIn('research', d['sources'])

    def test_missing_restore_fails_closed(self):
        (self.root / 'evidence' / 'restore.json').unlink()
        self.assertFalse(load_catalog(self.root)['research']['available'])

    def test_collection_remains_available(self):
        (self.root / 'evidence' / 'restore.json').unlink()
        s = State(load_catalog(self.root), self.root / 'prefs.json')
        s.workspace('royale')
        self.assertGreater(len(s.cards), 0)
        self.assertEqual(len(s.filter_cards()), len(s.cards))

    def test_export_blocked_on_missing_evidence(self):
        (self.root / 'evidence' / 'restore.json').unlink()
        s = State(load_catalog(self.root), self.root / 'prefs.json')
        dest = self.root / 'export.json'
        self.assertFalse(s.export(dest))
        self.assertFalse(dest.exists())

    def test_export_contains_provenance(self):
        s = State(load_catalog(self.root), self.root / 'prefs.json')
        dest = self.root / 'export.json'
        self.assertTrue(s.export(dest))
        d = json.loads(dest.read_text())
        self.assertEqual(d['research']['restoreStatus'], 'BLOCKED')
        self.assertIn('research', d['sources'])

if __name__ == '__main__': unittest.main()
