"""Placement knowledge from every source the project already has, never mixed into one number.

  frequency   assets/royale/pro.json (royale.pro): where real players put a card, 252k games of the IL_Replay set.
              How often, not how well: a tile is common because it is easy, safe, or habit.
  simulated   assets/royale/atlas.json (royale.atlas): the best defending tiles against a threat, tried in royale.sim,
              with the tower hit points they lost. One engine's answer: CRForge results are a second, kept apart.
  observed    Clash Farmer's own recorded sessions (royale.action_diagnosis): the tile each sent play landed on and
              whether the game took it. That is execution success, not tactical success: the sessions do not record
              what the play achieved, so no win rate is invented from them.
  opponent    replay tracker events (CR-Bot's EnemyCardTracker): the cell it gives is the deploy clock's when it saw
              one and the unit's first sighting otherwise; the export does not say which, so every such tile is
              tagged drop_or_first_seen, never 'drop'.

The local part is versioned and split by session (a session is wholly train or wholly test), so a later change can be
measured on sessions it never saw.
"""
import hashlib
import json
import math
import time
import zlib
from collections import Counter, defaultdict
from pathlib import Path

from royale.perception.board_space import farmer_tile
from royale.spatial import tactics

SCHEMA = "placement-knowledge/1"
TEST_SHARE = 4                                         # one session in four is held out


def wilson(k, n, z=1.96):
    """Lower bound of the 95% Wilson interval of k successes in n (0 with no data)."""
    if n <= 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    return max(0.0, (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d)


def split_of(session_id):
    return "test" if zlib.crc32(str(session_id).encode()) % TEST_SHARE == 0 else "train"


def _tiles(top, lane):
    out = []
    for key, share in top or ():
        x, y = (int(v) for v in key.split("|"))
        out.append(((x if lane == "left" else tactics.mirror(x), y), float(share)))
    return out


def pro_frequency(card, lane, threat=None, threat_y=None):
    """-> {"n": games behind it, "tiles": [((x, y), share)], "context"} or None. With a threat: the tiles players
    answered that threat with this card; without: where they started an attack with it."""
    from royale import pro
    data = pro.data()
    if threat is not None:
        row = pro._row(threat, threat_y if threat_y is not None else 16)
        tiles = (row or {}).get("tiles", {}).get(pro.key(card))
        if not tiles:
            return None
        return {"n": int(row.get("n") or 0), "tiles": _tiles(tiles, lane), "context": f"answer {threat}",
                "kind": "frequency", "source": "pro.json"}
    row = data.get("place", {}).get(pro.key(card))
    if not row:
        return None
    return {"n": int(row.get("n") or 0), "tiles": _tiles(row.get("top"), lane), "context": "attack",
            "kind": "frequency", "source": "pro.json"}


def atlas_value(card, threat, threat_xy, lane):
    """-> [{"tile", "delay_s", "score", "tower_hp_lost"}] best first, or [] (royale.sim, one engine)."""
    from royale import atlas
    found = atlas.answers(tactics.norm(threat), threat_xy, lane, [tactics.norm(card)])
    return [{"tile": (int(x), int(y)), "delay_s": d, "score": s, "tower_hp_lost": lost, "kind": "simulated",
             "source": "atlas.json (royale.sim)"} for x, y, d, s, lost in found.get(tactics.norm(card), [])]


def atlas_none_cost(threat, threat_xy, lane):
    from royale import atlas
    return atlas.none_cost(tactics.norm(threat), threat_xy, lane)


def opponent_tile_kind(card, tile):
    """What an opponent tile from the tracker can be. A troop or building on OUR half (y <= 14, Farmer tiles) cannot
    have been dropped there while our towers stand: that is where it was first seen after walking. Elsewhere the
    tracker may have used the deploy clock or the first sighting: it does not say."""
    if tile is None:
        return "no_tile"
    if tactics.facts(card).kind in ("troop", "building") and tile[1] <= 14:
        return "first_seen_after_moving"
    return "drop_or_first_seen"


class Observed:
    """Own plays per card and tile from recorded sessions, with execution confirmation; versioned and split."""

    def __init__(self):
        self.cards = defaultdict(lambda: defaultdict(lambda: Counter()))
        self.sessions = {}
        self.opponent = defaultdict(lambda: Counter())
        self.opponent_kinds = defaultdict(lambda: Counter())

    def add_session(self, session_dir, mask=None):
        from royale import action_diagnosis
        session_dir = Path(session_dir)
        split = split_of(session_dir.name)
        plays = action_diagnosis.diagnose(session_dir, mask)
        self.sessions[session_dir.name] = {"split": split, "plays": len(plays)}
        for play in plays:
            if play.landed is None:
                continue
            tile = farmer_tile(*play.landed)
            entry = self.cards[tactics.norm(play.card)][tile]
            entry[f"{split}_n"] += 1
            entry[f"{split}_confirmed"] += bool(play.confirmed)
        return len(plays)

    def add_replay_opponents(self, frames_jsonl, label):
        """Opponent plays a replay's tracker reported (the last history row holds them all)."""
        last = None
        for line in open(frames_jsonl, encoding="utf-8", errors="replace"):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("visible_enemy_event_details"):
                last = row["visible_enemy_event_details"]
        for event in last or ():
            card, cell = tactics.norm(event.get("card")), event.get("cell")
            tile = None if cell is None else farmer_tile(*cell)
            self.opponent[card]["no_cell" if tile is None else "|".join(map(str, tile))] += 1
            self.opponent_kinds[card][opponent_tile_kind(card, tile)] += 1
        self.sessions[f"replay:{label}"] = {"split": split_of(label), "opponent_plays": len(last or ())}
        return len(last or ())

    def tiles(self, card, split="train"):
        """-> [((x, y), n, confirmed, wilson_low_of_confirmation)] most used first."""
        rows = []
        for tile, c in self.cards.get(tactics.norm(card), {}).items():
            n, k = c[f"{split}_n"], c[f"{split}_confirmed"]
            if n:
                rows.append((tile, n, k, round(wilson(k, n), 3)))
        return sorted(rows, key=lambda r: -r[1])

    def as_json(self):
        cards = {card: {f"{x}|{y}": dict(c) for (x, y), c in tiles.items()} for card, tiles in self.cards.items()}
        body = {"cards": cards, "opponent": {k: dict(v) for k, v in self.opponent.items()},
                "opponent_tile_kinds": {k: dict(v) for k, v in self.opponent_kinds.items()},
                "sessions": self.sessions}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
        return {"schema": SCHEMA, "version": digest, "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "kinds": {"cards": "observed own plays: landed tile, confirmed by the game (execution only)",
                          "opponent": "tracker cell: deploy clock or first sighting, not distinguished"},
                "split": f"crc32(session) % {TEST_SHARE} == 0 -> test", **body}

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = self.as_json()
        path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        return doc["version"]
