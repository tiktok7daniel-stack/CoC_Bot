"""Local Royale model inventory and read-only adapter selection."""
from dataclasses import dataclass
import importlib.util
import os
import sys
from pathlib import Path

from royale.deck_catalog import signature, variant_key
from royale.firstlight_decks import load_reviewed_deck


CLASH_AI = Path(os.environ.get("CLASH_FARMER_CLASH_AI", "C:/AI/clash-ai"))
FIRSTLIGHT = Path(os.environ.get("CLASH_FARMER_FIRSTLIGHT", "C:/AI/FirstLight-CR-Next"))
FIRSTLIGHT_RELEASE = Path(os.environ.get("CLASH_FARMER_FIRSTLIGHT_RELEASE",
                                         "C:/FirstLight_CR-main/FirstLight_CR-main"))
SCRCPY = Path(os.environ.get("CLASH_FARMER_SCRCPY", "C:/AI/scrcpy-4.1/scrcpy-win64-v4.1"))
WORKER = Path(__file__).with_name("model_worker.py")
EVERLIGHT_RUNTIME = Path(os.environ.get("CLASH_FARMER_EVERLIGHT_RUNTIME",
                                        str(FIRSTLIGHT / "runtime/everlight-yes-delay")))
EVERLIGHT = Path.home() / ".CoC_Bot/models/everlight/v15-general-il100-kl5e-2-v80.pt"

HOG = ("hog-rider", "cannon", "musketeer", "skeletons", "ice-golem", "ice-spirit", "fireball", "the-log")
NATIVE = ("giant", "knight", "mini-pekka", "cannon", "musketeer", "witch", "minions", "fireball")
SHARED_LIVE_MODELS = frozenset({"native", "cr-bot"})


@dataclass(frozen=True)
class Model:
    key: str
    name: str
    architecture: str
    checkpoint: Path | None = None
    cards: tuple[str, ...] = ()
    deck_name: str = ""
    mode: str = "inventory"
    reason: str = ""                    # why it does not play the game from this app (a text's key)
    plays: str = ""                     # the network that plays in CRForge (mode "crforge"), and the weights of one
    trained: str = ""                   # trained here ("" = the released ones)

    @property
    def available(self):
        return self.checkpoint is not None and self.checkpoint.is_file()

    @property
    def status(self):
        if not self.available:
            return "needs_files"
        if self.mode in ("simulator", "policy") and importlib.util.find_spec("onnxruntime") is None:
            return "needs_files"
        if self.mode == "inventory":
            return "incompatible"
        if self.mode == "crforge":
            return "simulation"
        if self.key == "everlight" and not (EVERLIGHT_RUNTIME / "native_runner/contracts.py").is_file():
            return "needs_files"
        if self.mode == "reviewed" and not firstlight_python().is_file():
            return "needs_files"
        if self.mode == "replay" and any(not path.is_file() for path in clash_ai_runtime()):
            return "needs_files"
        # 6.9.60: CR-Bot plays Live matches through royale.crbot_play; 6.9.64: Native plays Training Camp
        # (royale.native_training). Both are working models, not previews.
        return "ready" if self.mode == "simulator" or self.key in SHARED_LIVE_MODELS else "experimental"


def firstlight_python():
    return FIRSTLIGHT / "upstream/firstlight/.venv/Scripts/python.exe"


def clash_ai_runtime():
    return (CLASH_AI / ".venv-yolo/Scripts/python.exe", CLASH_AI / "scripts/analyze_readonly.py",
            CLASH_AI / "models/yolo/clashai_yolo11s.pt")


def firstlight_checkpoint(relative):
    for root in (FIRSTLIGHT / "upstream/firstlight", FIRSTLIGHT_RELEASE):
        checkpoint = root / "checkpoints" / relative
        if checkpoint.is_file():
            return checkpoint
    return FIRSTLIGHT / "upstream/firstlight/checkpoints" / relative


def models():
    output = [
        Model("original", "Clash Farmer Original AI", "Rule Brain / ONNX",
              Path(__file__).resolve().parents[2] / "assets/royale/board.onnx", mode="simulator"),
        Model("native", "Clash-AI Native Brain", "Tactical rules / learned placement",
              CLASH_AI / "models/placement/model.pt", NATIVE, "Native starter deck", "replay"),
        Model("cr-bot", "CR-Bot v0.5 PPO + GRU", "RecurrentHybridPolicy",
              CLASH_AI / "models/neural/cr-bot-v0.5.pt", HOG, "Hog 2.6 (base cards)", "replay"),
    ]
    releases = (
        ("general", "General (step 460)", "General/checkpoint-step-00000460.pt"),
        ("il", "Imitation Learning (step 29396)", "IL/checkpoint-step-00029396.pt"),
        ("active-il", "Active IL (step 30)", "active IL/checkpoint-step-00000030.pt"),
        ("hog-specialist-1", "Hog 2.6 Specialist 1", "2_6hog_expert/hog26-specialist1.pt"),
        ("hog-specialist-2", "Hog 2.6 Specialist 2", "2_6hog_expert/hog26-specialist2.pt"),
    )
    for key, name, path in releases:
        checkpoint = firstlight_checkpoint(path)
        root = FIRSTLIGHT / "upstream/firstlight"
        mode = "reviewed" if checkpoint.is_relative_to(root) else "inventory"
        cards = HOG if key.startswith("hog-specialist-") else ()
        output.append(Model(key, f"FirstLight V4 {name}", "FirstLight V4 / ruleset 15.535",
                            checkpoint, cards, "Hog 2.6 (base cards)", mode))
    output.append(Model("everlight", "Everlight v15 General (v80)", "FirstLight yes-delay · 20 ticks", EVERLIGHT, mode="reviewed"))
    model_dir = Path.home() / ".CoC_Bot/models"
    for family in ("policy", "board"):
        prefix = f"royale_{family}_"
        for checkpoint in sorted(model_dir.glob(f"{prefix}*.onnx")):
            name = checkpoint.stem.removeprefix(prefix)
            if not name.endswith("_prev"):
                mode = "simulator" if family == "board" else "policy"
                output.append(Model(checkpoint.stem, f"Clash Farmer trained {family} · {name}",
                                    "ONNX", checkpoint, mode=mode))
    return output


def crforge_decks(model):
    """The decks this network plays in CRForge: the one it was trained for, else every deck known here, its best first."""
    from royale import bridge, simulation
    known = bridge.decks()
    if model.cards:
        same = [n for n, d in known.items() if sorted(simulation.cards_of(d)) == sorted(simulation.cards_of(model.cards))]
        exact = [n for n in same if list(known[n]) == list(model.cards)]
        if model.trained:
            return [{"name": model.deck_name or bridge.name_of(model.cards) or model.name, "cards": tuple(model.cards)}]
        return [{"name": bridge.deck_title(n), "cards": tuple(known[n])} for n in exact + [n for n in same if n not in exact]]
    first = [name for name, *_ in simulation.best_decks(model.plays)]
    names = first + [n for n in known if n not in first and not n.startswith("chosen:")]
    out = []
    for n in names:                                       # the same deck under two names is one deck
        if all(sorted(known[n]) != sorted(row["cards"]) for row in out):
            out.append({"name": bridge.deck_title(n), "cards": tuple(known[n])})
    return out


def picture_names(cards):
    """A deck's cards as display_cards and signature spell them ("knight:evo" -> "knight-ev1"), the tower troop left out."""
    return tuple(str(c).replace(":evo", "-ev1").replace(":hero", "-hero") for c in cards
                 if not str(c).startswith("tower:"))


def compatible_decks(model, catalogue):
    if model.mode == "crforge":
        return crforge_decks(model)
    if model.mode == "simulator":
        return [{"name": "Hog 2.6 (base cards)", "cards": HOG},
                {"name": "Native starter deck", "cards": NATIVE}]
    if not model.cards:
        return []
    expected = signature(model.cards)
    matches = [
        row for row in catalogue
        if row.get("forms_known") and signature(row.get("cards", ())) == expected
    ]
    return matches or [{"name": model.deck_name, "cards": model.cards}]


def training_deck(cards):
    """Resolve a selected base deck exactly, before the C++ trainer can add filler cards."""
    from royale import engine

    keys = [variant_key(card) for card in cards]
    names = {variant_key(name): name for name, ids in engine.card_ids().items() if ids[0] is not None}
    if len(keys) != 8 or len(set(keys)) != 8 or not all(key in names for key in keys):
        return None
    deck = [names[key] for key in keys]
    native = engine.module()
    if native is None:
        return None
    base = engine.card_ids()
    if set(engine._deck_ids(native, deck)) != {base[name][0] for name in deck}:
        return None
    return deck


def reviewed_deck_label(card_ids, forms):
    from royale.brain import cards_db

    known = {value["id"]: value.get("name") or key
             for key, value in cards_db().items() if value.get("id")}
    suffixes = ("", " Evolution", " Hero", " Evolution + Hero")
    return ", ".join(f"{known.get(card, card)}{suffixes[form]}"
                     for card, form in zip(card_ids, forms, strict=True))


def analysis_command(model, cards, device, source, evidence, output, *, live=False, mumu=None, phone_feed=False):
    """Build the command for the model's admitted input. Only the local read-only runner is used."""
    if model.mode == "policy":
        if live or device != "cpu" or source is None or not source.is_file() or source.suffix.lower() != ".json":
            raise ValueError("Select a local Clash Farmer self-play JSON record and CPU.")
        if not model.available:
            raise ValueError(f"Local Clash Farmer policy checkpoint missing: {model.checkpoint}")
        return str(Path(sys.executable).with_name("python.exe") if sys.executable.lower().endswith("pythonw.exe")
                   else sys.executable), [str(WORKER.with_name("policy_preview.py")),
                                          "--checkpoint", str(model.checkpoint), "--record", str(source)]
    if model.mode == "simulator":
        deck = training_deck(cards or ())
        if device != "cpu" or deck is None or not model.available:
            raise ValueError("Board preview requires CPU, a supported deck and a local checkpoint.")
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        return str(python), [str(WORKER.with_name("board_preview.py")),
                             "--checkpoint", str(model.checkpoint), "--deck", *deck]
    if model.mode == "reviewed":
        if source is None or not source.is_file() or source.suffix.lower() != ".json":
            raise ValueError("Select a reviewed FirstLight V4 replay record in JSON format.")
        if device not in ("cpu", "cuda"):
            raise ValueError("Select CPU or CUDA for FirstLight.")
        if model.cards and signature(cards or ()) != signature(model.cards):
            raise ValueError("Select the compatible Hog 2.6 deck.")
        load_reviewed_deck(source, model.key)
        python = firstlight_python()
        if not python.is_file() or not model.available:
            raise ValueError(f"Local FirstLight runtime or checkpoint missing: {python}")
        worker = WORKER.with_name("firstlight_worker.py")
        args = [str(worker), str(FIRSTLIGHT), "--model", model.key,
                "--device", device, "--record", str(source)]
        if model.key == "everlight":
            args += ["--runtime", str(EVERLIGHT_RUNTIME), "--checkpoint", str(model.checkpoint)]
        return str(python), args
    if model.mode != "replay" or not model.available:
        raise ValueError("This adapter or checkpoint is unavailable.")
    if signature(cards or ()) != signature(model.cards):
        raise ValueError("Select the exact supported base-card deck.")
    if device not in ("cpu", "cuda") or (model.key == "native" and device != "cuda"):
        raise ValueError("The selected device is unavailable for this adapter.")
    if not live and (source is None or not source.is_file()):
        raise ValueError("Select a local recording.")
    if evidence is not None and (live or model.key != "cr-bot" or not evidence.is_file()):
        raise ValueError("Select a reviewed CR-Bot JSON file for the exact recording.")
    python, *runtime = clash_ai_runtime()
    for path in (python, *runtime):
        if not path.is_file():
            raise ValueError(f"Local Clash-AI runtime file missing: {path}")
    if mumu and not live:
        raise ValueError("A MuMu instance is only used for live analysis.")
    if phone_feed and (not live or mumu):
        raise ValueError("The Android frame feed requires an exclusive live source.")
    if live and not mumu and not phone_feed:
        for path in (SCRCPY / "adb.exe", SCRCPY / "scrcpy-server"):
            if not path.is_file():
                raise ValueError(f"Local scrcpy file missing: {path}")
    args = [str(WORKER), str(CLASH_AI), "--engine", model.key, "--policy-device", device,
            "--out", str(output)]
    if not live:
        args += ["--source", str(source)]
    elif phone_feed:
        args += ["--phone-feed"]
    elif mumu:
        manager, index = mumu
        args += ["--mumu-manager", str(manager), "--mumu-instance", str(index)]
        if (SCRCPY / "scrcpy-server").is_file():
            args += ["--scrcpy", str(SCRCPY)]
    else:
        args += ["--scrcpy", str(SCRCPY)]
    if evidence is not None:
        args += ["--evidence", str(evidence)]
    elif model.key == "cr-bot":
        hud = (FIRSTLIGHT / "runtime/vision/.venv/Scripts/python.exe",
               FIRSTLIGHT / "upstream/katacr", FIRSTLIGHT / "runtime/katacr-deps")
        if hud[0].is_file() and all(path.is_dir() for path in hud[1:]):
            args += ["--katacr-hud", *map(str, hud)]
        ocr = Path(os.environ.get("CLASH_FARMER_TESSERACT", "C:/Program Files/Tesseract-OCR/tesseract.exe"))
        if ocr.is_file():
            args += ["--opening-ocr", str(ocr)]
    return str(python), args
