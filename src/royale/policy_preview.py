"""Replay recorded Clash Farmer policy inputs with the explicitly selected checkpoint."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

from model_stop import StopSignal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from royale.policy import load_checkpoint


def decisions(session, meta, steps):
    history = meta["n_en"] + meta["n_own"]
    hand_size = meta["n_hand"]
    names = {card_id: name for name, card_id in meta["vocab"].items() if name}
    for step in steps:
        if step.get("o"):
            continue
        x = np.asarray([step["x"]], np.float32)
        ids = np.asarray([step["ids"]], np.int64)
        if (x.shape != (1, 5 + 4 * history) or not np.isfinite(x).all()
                or ids.shape != (1, history + hand_size)
                or not ((ids >= 0) & (ids <= max(names))).all()):
            raise ValueError("The record contains a row outside the Farmer policy input contract.")
        play, cards, _ = session.run(None, {"x": x, "ids": np.pad(ids, ((0, 0), (0, 1)))})
        hand = [card_id for card_id in ids[0, history:] if card_id in names]
        event = {"frame": step["t"], "execution_preview": {"status": "control_disabled", "space": "farmer_tile"}}
        if not hand or float(play[0]) < 0:
            yield dict(event, outcome="neural_wait")
            continue
        card_id = max(hand, key=lambda value: cards[0, value])
        _, _, tiles = session.run(None, {"x": x, "ids": np.column_stack((ids, [card_id]))})
        y, x_tile = divmod(int(np.argmax(tiles[0])), 18)
        yield dict(event, outcome="proposal", decision={"card": names[card_id], "x": x_tile, "y": y})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--stop-file", type=Path)
    args = parser.parse_args()
    stop = StopSignal(args.stop_file)

    def send(event):
        print(json.dumps(event, allow_nan=False), flush=True)

    try:
        data = args.checkpoint.read_bytes()
        session, meta = load_checkpoint(args.checkpoint, data=data)
        digest = hashlib.sha256(data).hexdigest()
        steps = json.loads(args.record.read_text(encoding="utf-8-sig"))["steps"]
        if not isinstance(steps, list) or not any(not step.get("o") for step in steps):
            raise ValueError("The record has no first-person Farmer policy inputs.")
        send({"status": f"{args.checkpoint.name} · SHA-256 {digest} · CPU · read-only replay"})
        for event in decisions(session, meta, steps):
            if stop.is_set():
                return
            send(event)
        send({"status": "Clash Farmer policy replay complete · 0 game inputs"})
    except Exception as error:
        sys.exit(f"{args.checkpoint.name}: {error}")


if __name__ == "__main__":
    main()
