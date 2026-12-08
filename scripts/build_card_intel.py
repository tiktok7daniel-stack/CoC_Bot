"""Builds assets/royale/card_intel.json: one card table for every system (cards, forms, heroes, projectiles).

  python scripts/build_card_intel.py [RoyaleFish data_16635 folder] [CRForge tables folder]

Sources (both open):
  RoyaleFish data_16635 (Apache-2.0, game data 16.635.1): every card spec (cost, hitpoints, damage, hit speed,
      speed, range, radius, deploy time, projectile speed, count, spawned units, evolution, hero ability),
      the hero ability table and the projectile table.
  CRForge game tables 17.456 (Apache-2.0 simulator, its own cached tables): the newer cost of every card and
      whether the game shows it (NotVisible / NotInUse): the cross-check column and the "playable" flag.
  assets/royale/cards.json (this app; RoyaleFish numbers joined with ClashRoyaleBuildABot names, MIT): the card
      keys and names the vision and the brain use.

The join is by the game's card id. A card both sources know keeps the app's key and name; a number the two
disagree on is listed in "conflicts" with the value kept and why (never silently overwritten); a rarity or
kind that disagrees means the two sources joined different cards on one id and is listed as an id conflict. Cards only RoyaleFish has get a key from their
internal name. Nothing here is read from any other product.
"""
import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "royale" / "card_intel.json"
DISPLAY = {"BarbLog": "Barbarian Barrel", "Pekka": "P.E.K.K.A", "MiniPekka": "Mini P.E.K.K.A", "Xbow": "X-Bow",
           "ZapMachine": "Sparky", "SuspiciousBush": "Suspicious Bush", "DarkMagic": "Void",
           "AngryBarbarians": "Elite Barbarians", "RoyalRecruits": "Royal Recruits", "Rage": "Rage",
           "ElixirCollector": "Elixir Collector", "BattleHealer": "Battle Healer", "SkeletonWarriors": "Guards",
           "SkeletonBalloon": "Skeleton Barrel", "MovingCannon": "Cannon Cart", "MegaMinion": "Mega Minion",
           "Heal": "Heal Spirit", "SpearGoblins": "Spear Goblins", "AxeMan": "Executioner", "GiantBuffer": "Rune Giant",
           "MergeMaiden": "Spirit Empress"}


def key(name):
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def words(name):
    return DISPLAY.get(name) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(name))


def crforge_rows(tables):
    """{internal name: columns} of every card row of the CRForge tables (or {} when they are not on this PC)."""
    rows = {}
    for f in ("spells_characters", "spells_buildings", "spells_other"):
        path = Path(tables) / f"{f}.json"
        if path.exists():
            for name, r in json.loads(path.read_text(encoding="utf-8"))["rows"].items():
                rows[name] = r["columns"]
    return rows


def main(data_dir, tables="C:/AI/crforge-cache/tables/17.456.261209"):
    data_dir = Path(data_dir)
    cr = crforge_rows(tables)
    cr_version = Path(tables).name.rsplit(".", 1)[0] if cr else None
    specs = json.load(gzip.open(data_dir / "card_specs.json.gz"))
    abilities = {a["ability_id"]: a for a in specs["abilities"]}
    projectiles = {p["projectile_name"]: p for p in json.load(gzip.open(data_dir / "projectiles.json.gz"))["projectiles"]}
    ours = json.loads((ROOT / "assets/royale/cards.json").read_text(encoding="utf-8"))["cards"]
    ours_by_id = {c["id"]: (k, c) for k, c in ours.items() if c.get("id")}
    cards, conflicts = {}, []
    for s in specs["specs"]:
        cid = s["card_id"]
        mine = ours_by_id.get(cid)
        k = key(mine[0]) if mine else key(s["name"])
        name = DISPLAY.get(s["name"]) or (mine[0].replace("_", " ").title() if mine else words(s["name"]))
        attrs = s.get("attributes") or {}
        evo = s.get("evolution") or None
        hero_id = attrs.get("HeroAbility") or next((a for a in s.get("ability_ids") or [] if a in abilities), None)
        hero = None
        if hero_id and hero_id in abilities:
            a = abilities[hero_id]
            d = (a.get("attributes") or {}).get("definition") or {}
            hero = {"ability": hero_id, "elixir": d.get("ManaCost"), "charges": a.get("charges"),
                    "cooldown_ms": a.get("cooldown_ms") or d.get("Cooldown"), "cast_ms": a.get("cast_time_ms"),
                    "buff_ms": d.get("BuffTime")}
        proj = None
        pname = attrs.get("Projectile") or (attrs.get("resolved_summoned_form") or {}).get("Projectile") \
            if isinstance(attrs.get("resolved_summoned_form"), dict) else attrs.get("Projectile")
        if pname and pname in projectiles:
            r = projectiles[pname].get("resolved_record") or {}
            proj = {"name": pname, "speed": r.get("Speed"), "radius": r.get("Radius"), "damage": r.get("Damage"),
                    "homing": r.get("Homing")}
        cat = s.get("categorical_features") or {}
        row = {
            "id": cid, "key": k, "name": name, "internal": s["name"], "kind": s["kind"],
            "rarity": attrs.get("Rarity"), "cost": s.get("elixir_cost"), "hitpoints": s.get("hitpoints"),
            "shield": s.get("shield_hitpoints"), "damage": s.get("damage"), "hit_ms": s.get("hit_speed_ms"),
            "speed": s.get("move_speed"), "range_tiles": s.get("range_tiles"), "radius_tiles": s.get("radius_tiles"),
            "deploy_ms": s.get("deploy_time_ms"), "duration_ms": s.get("duration_ms"), "count": s.get("count"),
            "projectile_speed": s.get("projectile_speed"), "projectile": proj,
            "attacks_air": cat.get("attacks_air"), "attacks_ground": cat.get("attacks_ground"),
            "tags": [t for t in str(attrs.get("CardPropertyTags") or "").split(",") if t],
            "spawns": s.get("summoned_forms") or [], "summons_cards": s.get("summoned_cards") or [],
            "placement": (s.get("target_schema") or {}).get("placement_mask_key"),
            "evolution": {"form": evo.get("evolution_form_id"), "cycles": evo.get("cycle_required")} if evo else None,
            "hero": hero, "vision_name": mine[0] if mine else None,
            "version": "16.635.1", "source": "RoyaleFish data_16635 (Apache-2.0)",
        }
        c = cr.get(s["name"])
        row["crforge_cost"] = c.get("ManaCost") if c else None
        row["playable"] = bool(c and not c.get("NotVisible") and not c.get("NotInUse")) if cr else None
        if c and row["crforge_cost"] is not None and row["cost"] is not None                 and float(row["crforge_cost"]) != float(row["cost"]):
            conflicts.append({"card": k, "field": "cost", "royalefish": row["cost"], "crforge": row["crforge_cost"],
                              "kept": row["crforge_cost"], "why": f"newer game version {cr_version}"})
            row["cost_by_version"] = {"16.635.1": row["cost"], cr_version: row["crforge_cost"]}
            row["cost"] = row["crforge_cost"]
        if mine:
            for field, theirs in (("rarity", "rarity"), ("kind", "kind")):
                a, b = row[field], mine[1].get(theirs)
                if a and b and str(a).lower() != str(b).lower() and not (field == "kind" and b == "hero"):
                    troopish = row["spawns"] or row["summons_cards"] or {"Melee", "Ranged", "Flying"} & set(row["tags"])
                    if field == "kind" and a == "spell" and b == "troop" and troopish:
                        conflicts.append({"card": k, "field": "kind", "royalefish": a, "cards.json": b, "kept": b,
                                          "why": "the game files it as a spell card that deploys troop forms"})
                        row["kind"] = b
                        continue
                    conflicts.append({"card": k, "field": "id", "royalefish": f"{s['name']} {field} {a}",
                                      "cards.json": f"{mine[0]} {field} {b}", "kept": "royalefish",
                                      "why": "the two sources hold different cards under one id"})
            for field, theirs in (("cost", "cost"), ("hitpoints", "hp"), ("damage", "damage"), ("speed", "speed")):
                a, b = row[field], mine[1].get(theirs)
                if a is not None and b is not None and abs(float(a) - float(b)) > 1e-6:
                    agree = field == "cost" and row["crforge_cost"] is not None and float(row["crforge_cost"]) == float(a)
                    why = ("RoyaleFish and CRForge agree" if agree else "rounding" if abs(float(a) - float(b)) < 1
                           else "cards.json -1 marks a cost that copies the last card" if b == -1
                           else "per-wave damage (RoyaleFish) against all waves (cards.json)" if field == "damage"
                           else "unresolved")
                    conflicts.append({"card": k, "field": field, "royalefish": a, "cards.json": b, "kept": a,
                                      "why": why})
        cards[k] = row
    # Cards released after 16.635.1 (e.g. Barbarian King, December 2026) are only in the newer CRForge tables. They get
    # a row with what those tables say (cost, rarity, shown or not); stats stay unknown. Their id is INFERRED: the game
    # numbers each card by its row in spells_<kind> (every known card matches, e.g. Ronin row 106 = 26000106).
    known = {c["internal"] for c in cards.values()}
    base_id = {"spells_characters": 26000000, "spells_buildings": 27000000, "spells_other": 28000000}
    for f, first in base_id.items():
        path = Path(tables) / f"{f}.json"
        if not path.exists():
            continue
        for i, (name, r) in enumerate(json.loads(path.read_text(encoding="utf-8"))["rows"].items()):
            c = r["columns"]
            if name in known or c.get("NotInUse") or c.get("NotVisible") or not str(c.get("IconFile") or "").endswith("_card"):
                continue
            k = key(words(name))
            cards[k] = {"id": first + i, "id_inferred": True, "key": k, "name": words(name), "internal": name,
                        "kind": "hero" if c.get("Rarity") == "Champion" else
                                {"spells_characters": "troop", "spells_buildings": "building"}.get(f, "spell"),
                        "rarity": c.get("Rarity"), "cost": c.get("ManaCost"), "crforge_cost": c.get("ManaCost"),
                        "tags": [t for t in str(c.get("CardPropertyTags") or "").split(",") if t],
                        "evolution": None, "hero": None, "vision_name": None, "playable": True,
                        "version": cr_version, "source": f"CRForge game tables {cr_version} only (no stats yet)"}
    out = {"version": "16.635.1", "checked_against": cr_version, "sources": {
        "royalefish": "https://github.com/fabiospalla9-tech/RoyaleFish data_16635, Apache-2.0",
        "cards.json": "assets/royale/cards.json (RoyaleFish + ClashRoyaleBuildABot MIT names)",
        "crforge": f"CRForge game tables {cr_version} (Apache-2.0)" if cr else None},
        "count": len(cards), "conflicts": conflicts, "cards": cards}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(cards)} cards, {sum(1 for c in cards.values() if c['evolution'])} with evolutions, "
          f"{sum(1 for c in cards.values() if c['hero'])} with hero abilities, "
          f"{sum(1 for c in cards.values() if c['playable'])} playable, {len(conflicts)} conflicts -> {OUT}")


if __name__ == "__main__":
    main(*(sys.argv[1:] or ["C:/AI/External-Survey/RoyaleFish/data_16635"]))
