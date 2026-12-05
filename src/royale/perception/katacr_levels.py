"""Clash-AI's KataCR HUD worker, also reporting troop level badges ("bar-level").

Run as: python katacr_levels.py <clash-ai root> <katacr source> <overlay> <device>
"""
import sys

if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    from clashai import katacr_hud

    katacr_hud.CLASSES = katacr_hud.CLASSES | {"bar-level"}
    katacr_hud._worker(*sys.argv[2:])
