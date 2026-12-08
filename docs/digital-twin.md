# Digital twin (6.13.0-dev, Phase C)

`src/royale/abi/twin.py` rebuilds a CRForge battle at a moment of a real battle from what OUR seat saw. It reads no
game memory, injects nothing and changes no APK: its inputs are the screen's plays (card, tile, second seen), our
deck, and our hand and elixir as read. CRForge is Apache-2.0; its game tables are version 17.456 (`17.456.261209`).

## How it works (probed, VERIFIED on CRForge 17.456)

- `VectorBattle.start_from_replays` builds a battle from a replay document's setup and drives it to a tick with the
  document's commands. A document built from the twin's own reset (setup) plus commands made from seen plays
  restores the real battle exactly.
- Command fields: `t2` = tick the card appeared (the command ran), `t = t2 - 20` (CRForge refuses any other delay);
  `px, py` game units, seat 0 at the bottom, seat 1 mirrored (`17999 - x, 31999 - y`); `sel.os` = game card id;
  `sel.pd = cost << 28 | (deck index + 1) << 22 | level field << 10`, level field = deck level + rarity
  RelativeLevel (Common 0, Rare 2, Epic 5, Legendary 8, Champion 10), the layout of CRForge's `ScenarioItems`.
- CRForge deals the deck with a permutation fixed by seed and seat (the same for any cards). The twin chooses the
  deck order `sp` so the deal gives the cycle the plays imply: our first hand as read, the rest from the cycle rule
  (`cycle_order`, a depth-first search bounded at 20,000 nodes).
- A command whose card is not in the hand at its tick is DROPPED SILENTLY. So every twin is checked after it starts:
  plays run on each side (each seat numbers the other's plays), our hand, our elixir (within 1), the tick. A twin
  that fails a check is refused (`Twin.ok = False`, `why` names the check).

## Measured (round trip: a CRForge battle, the twin built from one seat's view, enemy's unseen cards guessed)

| case | result |
|---|---|
| exact seen times, either seat, true or guessed enemy deck | units, towers, hand, elixir identical |
| all times +1 tick (50 ms) | max unit position error 0.09 tile |
| all times +2 / -3 ticks | 0.12-0.18 / 0.27 tile; one -3 tick twin let a play run early: refused by its checks |
| all x +0.3 tile | identical (CRForge snaps to the tile) |
| all x +1 tile | 1.4 tile error |
| unseen enemy card swapped | identical until that card is played |
| build time | 56-180 ms a hypothesis (first one loads tables), ~450 ms for 4 |

The vision-to-twin fidelity (screen timing and tile noise, missed plays) is measured in Phase D.

## 6.13 integration round: why the twin refuses under vision noise (`scripts/twin_fidelity.py --noises ...`)

Each part of the INFERRED vision noise model alone, seeds 4000-4005 x hog:native / hog:pekka_bridge_spam (72 moments
each, `intel-results/v613/twin/`):

| noise | refused before | refused after the river fix | main reason |
|---|---|---|---|
| exact | 1.4% | 1.4% | own hand / elixir read at the edge of a play |
| late reads (enemy 0-4 ticks, own 0-2) | 2.8% | 2.8% | (position error p95 1.36 tiles: units placed late) |
| tile noise N(0, 0.35) | 29.2% | 12.5% | troops read on the river rows: CRForge drops the play |
| missed enemy plays (5%) | 27.8% | 29.2% | no deck order lets every seen play happen (cycle rule) |
| all together | 45.8% | 38.9% | missed plays, then dropped plays |

Fix kept (`twin.legal_spot`): a troop read on the river rows (15-16 of the placing side) cannot have run there, so it
moves to the nearest legal row (14.5 or 17.5). Nothing else moves (tower footprints differ between the screen's zones
and CRForge, which runs plays behind the King Tower; spells go anywhere). Not fixed, on purpose: a missed play cannot
be invented, so the twin refuses (it is the honest answer). Position error under tile noise (p95 1.2 tiles at the
moment) is the noise itself. Gates C1-C3 still FAIL: the twin stays out of decisions. What would move it: a measured
(not modelled) vision error rate and fewer missed plays, i.e. a better play reader, not a looser twin.

## Not reconstructed (refused with the reason)

Evolution and hero slots, Mirror and variant cards, champion abilities, a play whose tile was never read
(`seen_plays` lists it in `left`; the twin's plays-run check then refuses the twin). Enemy levels and unseen cards are
hypotheses, and the real game's random seed is unknown: randomness after the moment may differ from the game.

## Use

```python
twin = DigitalTwin(width=4)
plays, left = seen_plays(state.opponent, contract_actions)
for t in twin.build(seat=0, own_deck=deck, plays=plays, t=state.t, hypotheses=[Hypothesis("guess", enemy_deck)],
                    own_hand=first_hand, own_hand_now=[h[1] for h in state.hand], elixir_now=state.elixir):
    if t.ok:
        ...  # fork t.fight with Lookahead (never step it as the real battle)
```

Not wired into the live path: the deep path (Phase E) is where it would run, in shadow, after the fidelity gates.
