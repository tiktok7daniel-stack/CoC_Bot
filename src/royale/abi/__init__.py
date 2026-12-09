"""Advanced Battle Intelligence: one decision path wrapped around a base model (never replacing it).

  state           BattleState: the board as the seat knows it, every field with its provenance
  cards           what each card does (roles, reach, counters, synergies) and what a deck is for
  opponent        the opponent's elixir, cycle and likely cards, as probabilities
  candidates      a handful of plays worth checking (the model's, other tiles, other cards, waiting, two-step plans)
  counterfactual  plays them out in CRForge forks of the battle AS THE SEAT KNOWS IT (unseen enemy cards re-dealt
                  from our own guess), the base model playing on after the first action (policy rollout)
  evaluate        a balanced score of the outcome (towers, elixir, units left, counter-attack, other lane, time)
  strategy        which plan the match calls for now (defend, counter, pressure, protect a lead, finish...)
  planner         multi-step plans with timing, cost, conditions, and cancellation when the board changes
  arbiter         keeps the model's decision unless an alternative is better by a margin the forks agree on
  contract        an action's life (proposed -> validated -> planned -> executed -> confirmed / failed / cancelled)
                  with the evidence and the failing layer

Coordinates: Farmer tiles (royale.spatial). Runs in the app's Python with CRForge's packages appended (abi.runtime).
"""
