"""Best decks: the 184 decks of the public meta list, in RoyaleMind's ranking order, with the results of RoyaleMind's
simulator sweep (Dec 4: each finalist against a shared 124-deck field, 2000 games) when RoyaleMind is installed.

Compositions come from ``assets/royale/decks/meta_decks.json`` (already in Crownlab, in the same order). The sweep's
names, archetypes and win rates are RoyaleMind's results: they are READ from the user's own RoyaleMind install at run
time (its showcase file, checked by SHA-256) and never copied into Crownlab's repository or package, because RoyaleMind
has no licence. without RoyaleMind, Crownlab uses its own bundled showcase file (SHA-256 verified).
"""
import hashlib
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
META = ROOT / "assets/royale/decks/meta_decks.json"
_ROYALEMIND = Path.home() / "AppData/Local/RoyaleMind"
_BUNDLED_SHOWCASE = Path(__file__).resolve().parent / "royalemind/live_client/data/showcase-decks.json"
SHOWCASE = [_BUNDLED_SHOWCASE,
            _ROYALEMIND / "backend-resources/payload/live_client/data/showcase-decks.json",
            _ROYALEMIND / "Royalmind/backend-resources/payload/live_client/data/showcase-decks.json"]
MODES = [{"key": "1v1", "name": "1v1 battle", "about": "RoyaleMind's simulator sweep: 1v1 battles"}]
_lock = threading.Lock()
_cache = None


def _showcase(expected):
    """(rows, path) of RoyaleMind's showcase file whose SHA-256 starts with `expected`, or ([], None)."""
    for path in SHOWCASE:
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if hashlib.sha256(raw).hexdigest().startswith(expected):
            return json.loads(raw.decode("utf-8")).get("decks") or [], path
    return [], None


def _title(row, cards):
    """RoyaleMind's catalog name, or the same pattern it uses: win condition · its biggest spell."""
    if row and row.get("catalogName"):
        return row["catalogName"]
    from royale import card_intel
    rows = [card_intel.get(c.split(":")[0]) or {} for c in cards]
    win = row.get("winCondition") if row else None
    first = next((r.get("name") for r in rows if win and r.get("key", "").replace("_", "") == win.lower()), None)
    spells = sorted((r for r in rows if (r.get("kind") or "").lower() == "spell"),
                    key=lambda r: -(r.get("crforge_cost", r.get("cost")) or 0))
    parts = [p for p in (first or (rows[0].get("name") if rows else None), spells[0]["name"] if spells else None) if p]
    return " · ".join(parts) or "Deck"


def _pct(block):
    if not block or block.get("winRate") is None:
        return None
    return {k: block.get(k) for k in ("winRate", "low", "high", "games")}


def best_decks():
    """{"modes", "decks": [{rank, id, title, archetype, cards, average_elixir, tests, ...}], "source"}."""
    global _cache
    with _lock:
        if _cache is not None:
            return _cache
        from royale import deck_library as L
        meta = json.loads(META.read_text(encoding="utf-8"))
        rows, path = _showcase(meta.get("source_file_sha256", ""))
        by = {(tuple(r.get("ids") or []), tuple(r.get("slots") or [])): r for r in rows}
        out = []
        for i, d in enumerate(meta["decks"], 1):
            row = by.get((tuple(d["card_ids"]), tuple(d["slots"])))
            kind = row.get("archetype") if row else None
            if not kind:
                try:
                    kind = L.archetype(d["cards"])[0]
                except Exception:                     # no archetype for this deck: said as unknown
                    kind = None
            out.append({"rank": row.get("rank", i) if row else i, "id": d["id"], "title": _title(row, d["cards"]),
                        "archetype": kind, "cards": d["cards"], "average_elixir": L.average_elixir(d["cards"]),
                        "tests": _pct(row.get("sweep")) if row else None,
                        "qualifying": _pct(row.get("stage1")) if row else None,
                        "playable": row.get("playable") if row else None, "mode": "1v1"})
        out.sort(key=lambda r: r["rank"])
        _cache = {"modes": MODES, "decks": out, "total": len(out),
                  "source": {"compositions": "assets/royale/decks/meta_decks.json",
                             "results": ("RoyaleMind imported simulator results (bundled)" if path == _BUNDLED_SHOWCASE
                                         else "RoyaleMind simulator results (local installation)") if path else None,
                             "results_file": str(path) if path else None,
                             "about": "December 4 simulator sweep across 184 decks: 25 finalists against a shared "
                                      "124-deck field (2000 games each), then the qualifying-round scores"
                                      if path else "RoyaleMind is not installed here: no test results"}}
        return _cache
