import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class CardListModelTests(unittest.TestCase):
    def setUp(self):
        try:
            from qt_models import CardListModel
        except ImportError as exc:
            self.skipTest(f"PySide6 unavailable: {exc}")
        self.CardListModel = CardListModel

    def test_sync_insert_saved_toggle_and_reset(self):
        m = self.CardListModel()
        c1 = {"id": "knight", "name": "Knight", "rarity": "Common", "kind": "troop", "cost": 3, "saved": False}
        c2 = {"id": "arrows", "name": "Arrows", "rarity": "Common", "kind": "spell", "cost": 3, "saved": False}
        m.sync([c1, c2])
        self.assertEqual(m.rowCount(), 2)
        self.assertEqual(m.card_id_at(0), "knight")
        self.assertEqual(m.data(m.index(0, 0), self.CardListModel.SavedRole), False)

        # Toggle saved in-place without resetting the model.
        resets = []
        changed = []
        m.modelReset.connect(lambda: resets.append(1))
        m.dataChanged.connect(lambda tl, br, roles: changed.append((tl.row(), br.row(), list(roles))))
        c1_saved = dict(c1, saved=True)
        m.sync([c1_saved, c2])
        self.assertEqual(resets, [])
        self.assertEqual(len(changed), 1)
        self.assertTrue(m.data(m.index(0, 0), self.CardListModel.SavedRole))

        # Empty clear removes rows cleanly.
        m.sync([])
        self.assertEqual(m.rowCount(), 0)
        self.assertEqual(m.card_id_at(0), "")


if __name__ == "__main__":
    unittest.main()
