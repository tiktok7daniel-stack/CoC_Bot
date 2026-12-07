"""Context-aware spatial intelligence for card placement (branch local/advanced-battle-intelligence).

Every module here works in Farmer tiles, the convention the brain, pro.json, atlas.json and royale.simulation already
share: x 0..17 from the left, y 0..31 from OUR back edge. CR-Bot's board cells (row 0 at the top) are converted once,
through royale.perception.board_space.farmer_tile; no other coordinate system is defined here.

  tactics      geometry of one board: tower coverage, lanes, enemy reach, what a building can pull
  knowledge    placement evidence from pro.json (frequency), atlas.json (simulated value), recorded sessions
               (observed, confirmed or not) and CRForge runs, kept apart, each with its counts and confidence
  validation   is this placement legal, fresh and correctly converted; which of the four layers failed
  shadow       reviews a model's proposal and logs alternatives, without ever changing the decision
"""
