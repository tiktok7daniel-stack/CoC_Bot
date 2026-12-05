"""Shared Clash Royale perception for every Clash Farmer model.

Model-agnostic: works on screen pixels and detector boxes, and knows no deck. Model adapters
(CR-Bot in royale.cr_battle_capture, the native engine) apply their own deck and contract rules on top.
Every reader abstains (None / no change) when the screen does not show the answer.
"""
