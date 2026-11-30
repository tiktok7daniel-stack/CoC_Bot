"""Mission 020: state-representation diagnostics for the inputs policy.onnx / board.onnx consume
(royale.policy.features, royale.board_net.tokens). Synthetic moments only; invariants, not quality.
Usage: python -B mission020_state.py <repo_root> <out.json>"""
import hashlib, json, platform, sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve(); sys.path.insert(0, str(ROOT / "src"))
from royale import policy, board_net as B

meta = json.loads((ROOT / "assets/royale/policy.json").read_text(encoding="utf-8"))
bmeta = json.loads((ROOT / "assets/royale/board.json").read_text(encoding="utf-8"))
R = {"env": {"python": platform.python_version(), "platform": platform.platform(),
             "policy_py_sha256": hashlib.sha256((ROOT / "src/royale/policy.py").read_bytes()).hexdigest(),
             "board_net_py_sha256": hashlib.sha256((ROOT / "src/royale/board_net.py").read_bytes()).hexdigest(),
             "policy_json_sha256": hashlib.sha256((ROOT / "assets/royale/policy.json").read_bytes()).hexdigest()},
     "checks": {}}
ck = R["checks"]
key, voc = policy.key, meta["vocab"]
hand = ["hog_rider", "musketeer", "the_log", "fireball"]
en = [(55.0, "giant", 4, 20), (58.0, "minions", 10, 18)]; own = [(50.0, "knight", 4, 10)]

f, ids = policy.features(60.0, 7.0, 6.0, en, own, hand, meta)
exp_f = 5 + 4 * (meta["n_en"] + meta["n_own"])
ck["policy_float_len"] = {"got": len(f), "expected_n_float": meta["n_float"], "pass": len(f) == meta["n_float"] == exp_f}
ck["policy_id_len"] = {"got": len(ids), "expected": meta["n_en"] + meta["n_own"] + meta["n_hand"], "pass": len(ids) == meta["n_en"] + meta["n_own"] + meta["n_hand"]}
ck["policy_floats_in_0_1"] = {"pass": all(0.0 <= v <= 1.0 for v in f)}
f2, ids2 = policy.features(60.0, 7.0, 6.0, en, own, hand[::-1], meta)
ck["policy_hand_order_invariant"] = {"pass": (f, ids) == (f2, ids2)}
fo, _ = policy.features(60.0, 7.0, 6.0, [(60.0 - meta["horizon"] - 1, "giant", 4, 20)], [], hand, meta)
ck["policy_event_beyond_horizon_dropped"] = {"pass": fo[5] == 0.0}
_, idu = policy.features(60.0, 7.0, 6.0, [(59.0, "no_such_card_xyz", 4, 20)], [], hand, meta)
ck["policy_unknown_card_maps_to_1"] = {"pass": idu[0] == 1}
ft, _ = policy.features(400.0, 7.0, 6.0, [], [], hand, meta)
ck["policy_time_clamped"] = {"pass": ft[0] == 1.0 and ft[1] == 1.0 and ft[2] == 1.0}
ck["policy_hand_cards_known"] = {"unknown": [c for c in hand if key(c) not in voc], "pass": all(key(c) in voc for c in hand)}

rows = [(True, "knight", 4.5, 10.5, 1.0, False, False, False, 3.0), (False, "giant", 4.5, 20.5, 0.6, False, False, False, 1.0),
        (False, "minions", 10.5, 18.5, 1.0, True, False, False, 40.0)]
tok, tid = B.tokens(rows, bmeta.get("vocab", voc), key)
ck["board_token_shape"] = {"got": [len(tok), len(tok[0])], "expected": [B.NB, B.TOK], "pass": (len(tok), len(tok[0])) == (B.NB, B.TOK)}
ck["board_sorted_our_half_first"] = {"pass": [t[2] for t in tok[:3]] == sorted(t[2] for t in tok[:3])}
ck["board_age_clamped"] = {"pass": max(t[7] for t in tok) <= 1.0}
ck["board_padding_zero"] = {"pass": all(v == 0.0 for t in tok[3:] for v in t) and all(i == 0 for i in tid[3:])}
mir = [(not m, c, 17.0 - x, 31.0 - y, l, a, b, fr, ag) for m, c, x, y, l, a, b, fr, ag in rows]
mm = [(not m, c, 17.0 - x, 31.0 - y, l, a, b, fr, ag) for m, c, x, y, l, a, b, fr, ag in mir]
ck["board_mirror_involution"] = {"pass": B.tokens(mm, bmeta.get("vocab", voc), key) == (tok, tid)}
over = [(True, "knight", 4.5, float(y), 1.0, False, False, False, 0.0) for y in range(40)]
ck["board_truncates_to_NB"] = {"pass": len(B.tokens(over, voc, key)[0]) == B.NB}

R["summary"] = {"checks": len(ck), "passed": sum(v["pass"] for v in ck.values())}
R["scope"] = "input-encoding invariants on synthetic moments; says nothing about decision quality"
Path(sys.argv[2]).write_text(json.dumps(R, indent=2), encoding="utf-8")
print(R["summary"]); sys.exit(0 if R["summary"]["checks"] == R["summary"]["passed"] else 1)
