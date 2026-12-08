# Phase 1: card art and forms (7.1.0-dev, 2026-12-08)

Brief: "Clash Farmer Ultimate — Product Evolution & Native Integration", phase 1 of 18. Restore point before this
phase: tag `backup/pre-phase1-03ce9e2` (commit 03ce9e2).

## Phase plan (only phase 1 done; each next phase waits for approval)

1. Card assets and variants (this document)
2. Window and navigation
3. Decks and Play
4. Setup, game modes, Scan My Cards
5. Match History
6. Native integration of FirstLight Lab and CRForge, Watch Battle
7. Unified Training Lab
8. Simulation
9. Model Registry
10. AI development workflow
11. Feasibility report
12. UI/UX
13. Remove the legacy UI
14. Performance
15. Safety
16. QA
17. Packaging
18. Docs

## What was wrong

- A form the game has but with no original picture (RoyaleAPI/cr-api-assets art stops at its March 2026 commit
  b4530a1) was drawn with the **normal** card picture plus an Evo/Hero badge, so it looked like real Evo/Hero art.
- Forms present only in the game files (unreleased or placeholder rows) were labelled "not in the card data" and
  could still be picked.
- The Elixir badge was not a fixed blue; the Champion mark looked like a form badge.
- Minion Giant: the alias chain is correct (`Minion Giant` 26000107, not Giant 26000003 / Minions 26000005 /
  Minion Horde 26000022), but its only picture is a low-resolution capture from the vision set, shown as card art.
- Audit (SHA-256 + 16x16 dHash): no two cards or forms share one original picture; no picture belongs to a different
  card. Contact sheets: `../intel-results/v710/phase1/sheet-1.png`, `sheet-2.png`.

## One source per (card id, variant, game version)

`assets/royale/card_forms.json`, built by `scripts/build_card_forms.py` (read-only inputs: card_intel.json, display
manifest, meta decks, CRForge tables 17.456.261206, a clone of RoyaleAPI/cr-api-assets). Each form answers apart:

| Field | Question | Values |
|---|---|---|
| `release` | Is the form in the game? | `confirmed` = game files have it as a real card (own card icon, `_EVO_`/`_HERO_` text, in use) **and** public art or public meta decks use it; otherwise `unverified` |
| `art` | Is there original art? | `original`, `unavailable` (confirmed but no picture), `capture` (low-res vision crop), `missing` |
| `vision` | Does the card reader have this form? | bool (`assets/royale/cards`, read only) |
| `simulation` | Does CRForge have it? | bool |
| models | Which models were trained with it? | answered at run time: `royale/deck_support.form_models` |

A PNG name or a table row alone is not proof. Champions have no Hero form (the ability is part of the card).
`card_intel.forms()` reads the registry; `check_deck()` notes an unverified form is "not used for automatic play".

Counts: base 121 original + 1 capture + 1 unavailable; evo 39 original + 5 unavailable + 2 unverified;
hero 10 original + 8 unavailable.

## Cards with a problem

| Card | ID | Form | Original problem | Correct source | Fix | Verified |
|---|---|---|---|---|---|---|
| Minion Giant | 26000107 | Normal | Low-res vision capture shown as card art | No original art in cr-api-assets b4530a1 | Shown with a camera mark, "Screen capture" in the detail | VERIFIED (alias, screenshot) |
| Ronin | 26000106 | Normal | No picture | None available | "No art" tile, Art "Not available" | VERIFIED (screenshot) |
| Giant | 26000003 | Evo | Normal picture shown as Evo | Game files Giant_EV1 + 3 meta decks; no art | Normal picture faded, "No Evo art" | VERIFIED |
| Minion Horde | 26000022 | Evo | Same | MinionHorde_EV1 + 4 decks | Same | VERIFIED |
| Electro Giant | 26000085 | Evo | Same | ElectroGiant_EV1 + 2 decks | Same | VERIFIED (data) |
| Elite Barbarians | 26000043 | Evo | Same | AngryBarbarians_EV1 + 10 decks | Same | VERIFIED (data) |
| Princess | 26000026 | Evo | Same | Princess_EV1 + 5 decks | Same | VERIFIED (data) |
| Balloon | 26000006 | Hero | Normal picture shown as Hero | Balloon_hero + 6 decks | "No Hero art" | VERIFIED (data) |
| Berserker | 26000102 | Hero | Same | Berserker_hero + 3 decks | Same | VERIFIED (screenshot) |
| Bowler | 26000034 | Hero | Same | Bowler_hero + 12 decks | Same | VERIFIED (data) |
| Dark Prince | 26000027 | Hero | Same | DarkPrince_hero + 4 decks | Same | VERIFIED (data) |
| Electro Wizard | 26000042 | Hero | Same | ElectroWizard_hero + 7 decks | Same | VERIFIED (data) |
| Ice Wizard | 26000023 | Hero | Same | IceWizard_hero + 13 decks | Same | VERIFIED (data) |
| Tombstone | 27000009 | Hero | Same | Tombstone_hero + 1 deck | Same | VERIFIED (data) |
| Valkyrie | 26000011 | Hero | Same | Valkyrie_hero + 13 decks | Same | VERIFIED (screenshot) |
| Mirror | 28000006 | Evo | Only in game files, could be picked | Mirror_EV1 only | Unverified badge, kept out of automatic play | VERIFIED |
| Archer Queen | 26000072 | Evo | Same | ArcherQueen_EV1 only | Same | VERIFIED (data) |

Missing originals can come only from the official API (`iconUrls`, needs the user's developer key) or the Supercell
Fan Kit (manual download, Supercell ID). royaleapi.com is behind a bot check: not bypassed. No AI-made or upscaled
pictures; YOLO / training / vision pictures untouched.

## Interface

- Elixir: blue drop badge (`--elixir`, white text, both themes). Evo purple, Hero gold, Champion teal mark.
- Cards page detail: per-form table In the game / Art / Vision / Simulator / Models.
- Deck builder: an unverified form says "Unverified" with the reason; variants save and reopen
  (`Knight:hero`, `Cannon:evo` test).

## Tests and screenshots

- `tests/test_card_forms_registry.py` (10): registry fields, no shared original art, no Champion hero, Minion
  Giant/Giant/Minions/Minion Horde IDs and aliases, single-form card, confirmed form without art, unverified form
  kept out of automatic play, card with no art, custom deck reopened with Evo/Hero.
- Real app window (Qt WebEngine `WebWindow`, `scripts/shoot_cards.py`), both themes:
  before `../intel-results/v710/phase1/before/` (package 03ce9e2), after `../intel-results/v710/phase1/after/`.
- Results: see `docs/changelog.md`.
