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

## Phase 1, part 2: official sources (2026-12-08)

Sources read (user-directed, one page per second, no bot check met):
- supercellstats.com/clash-royale/cards: catalog built from the official Supercell API, "updated 10 November 2026",
  127 card pages. robots.txt: `User-agent: *` allowed, `Content-Signal: search=yes, ai-train=no, use=reference`.
  Every picture link is on Supercell's server `api-assets.clashroyale.com/{cards,cardevolutions,cardheroes}/300/`.
- Official release notes (supercell.com): 27 Oct 2026 "King vs. King!" (Giant and Mirror Evolutions);
  1 Dec 2026 "Fight the Holiday Spirit!" (new Champion Barbarian King, Archer Queen Evolution).
- royaletools.com: hosts its own copies (`/cards/barbarian-king-v1.png`), not links to Supercell's server; not used.
- github.com/ecomte/royale-report: "All rights reserved" (no reuse); its data has no picture links and holds other
  players' battles; not used.
- developer.clashroyale.com: needs a developer account/key; the updater can use YOUR key (`--source api`).
- Fan Kit (creators.supercell.com): open to all, "Users must read and follow the Supercell Fan Content Policy".

### Licence finding (blocks bundling)

Supercell Fan Content Policy (last updated 27 Sep 2023), "No bad stuff": Supercell Assets may not be used "on or in
connection with any Fan Content that promotes or contains cheats, hacks, exploits, automation software, bots ...".
Clash Farmer plays matches by itself, so it is automation software. The pictures were therefore obtained and verified
but NOT copied into the product. This also applies to the 176 pictures already in `assets/royale/display/`
(cr-api-assets, also Supercell art), which were added under the same policy in 7.1.0-dev: a decision for the owner
(keep for private local use, remove, or ask Supercell for written permission).

### Pictures (official server, checked by download, SHA-256 and pixel size)

| Card | Variant ID | Release | Link (api-assets.clashroyale.com/...) | SHA-256 | Size | State |
|---|---|---|---|---|---|---|
| Minion Giant | 26000107:base | confirmed | `cards/300/VRjL0yVLzrnoe-IBh2l2fDHDok0L-UoM9cG-X_8xbMk.png` | `db173917b98539bc…` | 285x420 | obtained, verified, not bundled |
| Ronin | 26000106:base | confirmed | `cards/300/X0dTFs7OGUavreDEzOtYd_YNZ8Zly6qgAE-dd-bNfWU.png` | `f923549f678492e9…` | 285x420 | obtained, verified, not bundled |
| Giant | 26000003:evo | confirmed | `cardevolutions/300/Axr4ox5_b7edmLsoHxBX3vmgijAIibuF6RImTbqLlXE.png` | `c4f41b9b293607c6…` | 285x420 | obtained, verified, not bundled |
| Minion Horde | 26000022:evo | confirmed | `cardevolutions/300/Wyjq5l0IXHTkX9Rmpap6HaH08MvjbxFp1xBO9a47YSI.png` | `4d4af52ce611343d…` | 285x420 | obtained, verified, not bundled |
| Electro Giant | 26000085:evo | confirmed | `cardevolutions/300/_uChZkNHAMq6tPb3v6A49xinOe3CnhjstOhG6OZbPYc.png` | `829e2bb04fad8757…` | 285x420 | obtained, verified, not bundled |
| Elite Barbarians | 26000043:evo | confirmed | `cardevolutions/300/C88C5JH_F3lLZj6K-tLcMo5DPjrFmvzIb1R2M6xCfTE.png` | `863d360f6bedea42…` | 285x420 | obtained, verified, not bundled |
| Princess | 26000026:evo | confirmed | `cardevolutions/300/bAwMcqp9EKVIKH3ZLm_m0MqZFSG72zG-vKxpx8aKoVs.png` | `57893970fbf6d83e…` | 285x420 | obtained, verified, not bundled |
| Mirror | 28000006:evo | confirmed | `cardevolutions/300/wC6Cm9rKLEOk72zTsukVwxewKIoO4ZcMJun54zCPWvA.png` | `19b5103d3c03d246…` | 285x420 | obtained, verified, not bundled |
| Archer Queen | 26000072:evo | confirmed | no link in the official catalog (10 Nov 2026) | – | – | still missing |
| Balloon | 26000006:hero | confirmed | `cardheroes/300/qBipxLo-3hhCnPrApp2Nn3b2NgrSrvwzWytvREev0CY.png` | `cd3a7ac7c3cbc650…` | 285x420 | obtained, verified, not bundled |
| Berserker | 26000102:hero | confirmed | `cardheroes/300/NA6W8S1JBYBlOPwD3dNvJLFvVDKq-UuBs_J3i3ewLFI.png` | `618f76ebbb523abf…` | 285x420 | obtained, verified, not bundled |
| Bowler | 26000034:hero | confirmed | `cardheroes/300/SU4qFXmbQXWjvASxVI6z9IJuTYolx4A0MKK90sTIE88.png` | `7fb3d89db4203a04…` | 285x420 | obtained, verified, not bundled |
| Dark Prince | 26000027:hero | confirmed | `cardheroes/300/M7fXlrKXHu2IvpSGpk36kXVstslbR08Bbxcy0jQcln8.png` | `fa7e27e5f7effe9e…` | 285x420 | obtained, verified, not bundled |
| Electro Wizard | 26000042:hero | confirmed | `cardheroes/300/RsFaHgB3w6vXsTjXdPr3x8l_GbV9TbOUCvIx07prbrQ.png` | `fea4c5f5c8de0693…` | 285x420 | obtained, verified, not bundled |
| Ice Wizard | 26000023:hero | confirmed | `cardheroes/300/W3dkw0HTw9n1jB-zbknY2w3wHuyuLxSRIAV5fUT1SEY.png` | `3e8968cb20c58e38…` | 285x420 | obtained, verified, not bundled |
| Tombstone | 27000009:hero | confirmed | `cardheroes/300/LjSfSbwQfkZuRJY4pVxKspZ-a0iM5KAhU8w-a_N5Z7Y.png` | `c871eab1b4628815…` | 285x420 | obtained, verified, not bundled |
| Valkyrie | 26000011:hero | confirmed | `cardheroes/300/0lIoYf3Y_plFTzo95zZL93JVxpfb3MMgFDDhgSDGU9A.png` | `927ee6dc05ef4f4f…` | 285x420 | obtained, verified, not bundled |
| Barbarian King | 26000108:base (inferred id) | confirmed | no link in the official catalog (10 Nov 2026) | – | – | still missing |

All 16 obtained pictures were looked at: each shows the right card (Minion Giant: the big blue minion with the spiked
collar; Ronin: the samurai with the straw hat; Evolutions have the purple frame, Heroes the gold frame); no two are
the same picture. They sit in the local cache `~/.CoC_Bot/official_art/` (outside Git and the product).

### Release status changes

- Mirror Evolution: unverified -> confirmed (game files + official API + release notes 27 Oct 2026).
- Archer Queen Evolution: unverified -> confirmed (game files + release notes 1 Dec 2026). The official catalog of
  10 Nov does not have it yet, so no picture link: still missing.
- Barbarian King: new row in the card table (CRForge tables 17.456: Champion, 7 elixir, shown). Id 26000108 is
  INFERRED from the table order (every known card matches); stats unknown until a newer data set; no picture link.
- Confirmed release is not support: vision, models and simulator are separate answers (Barbarian King and Archer
  Queen Evo: vision "Not yet", no models). The Simulator column now says "In tables" (the CRForge tables have the
  form; how the simulator plays it is not checked).
- Other December cards: the 10 Nov catalog lists no card missing from our table except 4 tower troops (Cannoneer,
  Dagger Duchess, Royal Chef, Tower Princess), which are not deck cards.

### Asset updater

`scripts/update_official_assets.py` (`--source catalog` or `--source api` with your key from `CR_API_TOKEN` or
`~/.CoC_Bot/cr_api_token`, never in Git): lists new cards, new forms and changed picture links against the card
table, `--verify` downloads to the local cache and records SHA-256 and size in `assets/royale/official_assets.json`.
It stops on 403/429/503 (no bot-check workaround) and never copies pictures into the product.
Rebuild order: `update_official_assets.py --write` -> `build_card_intel.py` -> `build_card_forms.py`.
