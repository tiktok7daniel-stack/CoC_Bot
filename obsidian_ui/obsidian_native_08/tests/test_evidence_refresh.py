import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from archive import load_catalog, verified_research
from presentation import Presentation
from state import State

class EvidenceRefreshTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copy(ROOT / 'catalog.json', self.root)
        shutil.copytree(ROOT / 'evidence', self.root / 'evidence')
        self.s = State(load_catalog(self.root), self.root / 'prefs.json',
                       evidence_loader=lambda: verified_research(self.root))
        self.s.workspace('royale')
        self.file = self.root / 'evidence' / 'comparisons.json'
        self.original = self.file.read_bytes()

    def test_removed_after_launch_blocks_export(self):
        self.file.unlink()
        dest = self.root / 'report.json'
        self.assertFalse(self.s.export(dest))
        self.assertFalse(dest.exists())
        self.assertFalse(self.s.research['available'])
        self.assertNotIn('research', self.s.sources)
        self.assertNotIn('restore', self.s.sources)

    def test_changed_after_launch_blocks_export(self):
        self.file.write_bytes(self.original + b' ')
        self.assertFalse(self.s.export(self.root / 'report.json'))
        self.assertIn('SHA-256 mismatch', self.s.research['error'])

    def test_reenter_page_refreshes_numbers(self):
        self.file.unlink()
        self.s.navigate('Research')
        self.assertEqual(self.s.research['games'], '—')
        self.assertEqual(self.s.research['panels'], [])

    def test_restore_exact_bytes_recovers(self):
        self.file.unlink()
        self.assertFalse(self.s.refresh_evidence())
        self.file.write_bytes(self.original)
        self.assertTrue(self.s.refresh_evidence())
        self.assertEqual(self.s.research['games'], 440)
        self.assertTrue(self.s.export(self.root / 'report.json'))
        self.assertEqual(json.loads((self.root / 'report.json').read_text())['research']['games'], 440)

    def test_refresh_updates_snapshot_not_collection(self):
        p = Presentation(self.s)
        p.refresh()
        self.file.unlink()
        self.s.refresh_evidence()
        self.assertEqual(p.refresh(), (True, False))
        self.assertFalse(p.snapshot['research']['available'])
        self.assertEqual(len(p.cards), len(self.s.cards))

    def test_workspace_refreshes_evidence(self):
        self.file.unlink()
        self.s.workspace('clans')
        self.assertFalse(self.s.research['available'])
        self.assertEqual(self.s.filter_cards(), [])

    def test_refresh_preserves_preferences(self):
        self.s.select('knight')
        self.s.toggle_saved()
        before = self.s.path.read_bytes()
        self.file.unlink()
        self.s.refresh_evidence()
        self.assertEqual(self.s.path.read_bytes(), before)
        self.assertEqual(self.s.detail()['id'], 'knight')
        self.assertIn('knight', self.s.settings['saved'])

if __name__ == '__main__': unittest.main()
