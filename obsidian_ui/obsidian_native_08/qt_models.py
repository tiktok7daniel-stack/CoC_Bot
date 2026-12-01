"""Qt list model backing the Obsidian card grid for smooth filtering and delegate reuse."""
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt


class CardListModel(QAbstractListModel):
    """Incremental QAbstractListModel for card dictionaries."""

    IdRole = Qt.UserRole + 1
    NameRole = Qt.UserRole + 2
    RarityRole = Qt.UserRole + 3
    KindRole = Qt.UserRole + 4
    CostRole = Qt.UserRole + 5
    CostLabelRole = Qt.UserRole + 6
    VariantRole = Qt.UserRole + 7
    ArenaRole = Qt.UserRole + 8
    SavedRole = Qt.UserRole + 9

    _ROLES = {
        IdRole: b"cardId",
        NameRole: b"name",
        RarityRole: b"rarity",
        KindRole: b"kind",
        CostRole: b"cost",
        CostLabelRole: b"costLabel",
        VariantRole: b"variant",
        ArenaRole: b"arena",
        SavedRole: b"saved",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def roleNames(self):
        return self._ROLES

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role == self.IdRole:
            return row["id"]
        if role == self.NameRole:
            return row["name"]
        if role == self.RarityRole:
            return row["rarity"]
        if role == self.KindRole:
            return row["kind"]
        if role == self.CostRole:
            return row["cost"] if row.get("cost") is not None else -1
        if role == self.CostLabelRole:
            return row.get("costLabel") or (str(row["cost"]) if row.get("cost") is not None else "?")
        if role == self.VariantRole:
            return row.get("variant", "base")
        if role == self.ArenaRole:
            return row.get("arena", "")
        if role == self.SavedRole:
            return bool(row.get("saved", False))
        return None

    def card_id_at(self, row: int) -> str:
        if 0 <= row < len(self._rows):
            return self._rows[row]["id"]
        return ""

    def sync(self, cards):
        """Synchronize rows with minimal model churn."""
        new_rows = [dict(c) for c in cards]
        if new_rows == self._rows:
            return
        if len(new_rows) == len(self._rows) and all(a["id"] == b["id"] for a, b in zip(new_rows, self._rows)):
            for i, (old, new) in enumerate(zip(self._rows, new_rows)):
                if old != new:
                    self._rows[i] = new
                    idx = self.index(i, 0)
                    self.dataChanged.emit(idx, idx, [self.SavedRole])
            return
        old_len = len(self._rows)
        new_len = len(new_rows)
        if old_len == 0:
            self.beginInsertRows(QModelIndex(), 0, new_len - 1)
            self._rows = new_rows
            self.endInsertRows()
            return
        if new_len == 0:
            self.beginRemoveRows(QModelIndex(), 0, old_len - 1)
            self._rows = []
            self.endRemoveRows()
            return
        self.beginResetModel()
        self._rows = new_rows
        self.endResetModel()
