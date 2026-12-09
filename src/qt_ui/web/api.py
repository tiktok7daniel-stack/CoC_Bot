"""What the web face of Crownlab asks for, answered from the real modules (no invented data).

Every public function takes plain arguments and returns JSON-ready data. The same functions serve two callers:
  - the app: ``bridge.Bridge`` (Qt WebChannel) adds the actions that need the running window (Start, Stop, F9,
    choosing a model or deck, the Training Lab buttons) on top of these;
  - the test server ``scripts/web_bridge_server.py`` (Playwright, Storybook), which has no window: those actions
    answer ``{"error": "needs the app"}`` there.
Paths of pictures are given relative to the repository root (``file`` keys); the caller turns them into URLs.
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]           # the repository / package app folder
HOME = Path.home() / ".CoC_Bot"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class NeedsApp(Exception):
    """An action that only the running app can do (it owns the model manager and the device)."""


def rel(path):
    """A picture path as the web face asks for it: relative to ROOT with forward slashes, or None."""
    if not path:
        return None
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return None


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------------------------------------ about the app
def info():
    import version
    from royale import display_assets
    return {"version": getattr(version, "VERSION", ""), "root": ROOT.as_posix(),
            "official_root": display_assets.OFFICIAL_DIR.as_posix(),
            "screen_only": False, "notes": "Device-bound screen capture, optional read-only memory observations, and confirmed input."}


# ------------------------------------------------------------------------------------------------ cards
def _pic(card, variant="base"):
    from royale import display_assets
    return display_assets.picture(card, variant)


def _models_for(card, variant):
    try:
        from royale import deck_support
        return deck_support.form_models(card, variant)
    except Exception:                               # no model data here: the answer is "unknown", not "none"
        return None


def _forms(card):
    """Each form of a card with its own answers: in the game (release), art, vision, simulation, models."""
    from royale import card_intel
    out = []
    for f in card_intel.forms(card):
        pic = _pic(card, f["variant"])
        out.append(dict(f, picture=pic["file"] if pic else None, exact=bool(pic and pic["exact"]),
                        art=("original" if pic and pic["kind"] == "official" and pic["exact"] else None) or
                        f.get("art") or ("capture" if pic and pic["kind"] == "vision" else
                                             "original" if pic and pic["exact"] else "unavailable"),
                        models=_models_for(card, f["variant"])))
    return out


def _card_row(c):
    pic = _pic(c["key"])
    return {"key": c["key"], "id": c.get("id"), "id_inferred": bool(c.get("id_inferred")), "name": c.get("name"), "kind": c.get("kind"), "rarity": c.get("rarity"),
            "cost": c.get("crforge_cost", c.get("cost")), "hitpoints": c.get("hitpoints"), "damage": c.get("damage"),
            "hit_ms": c.get("hit_ms"), "range_tiles": c.get("range_tiles"), "speed": c.get("speed"),
            "count": c.get("count"), "air": c.get("attacks_air"), "ground": c.get("attacks_ground"),
            "tags": c.get("tags") or [], "forms": _forms(c["key"]),
            "playable": bool(c.get("playable")), "version": c.get("version"), "source": c.get("source"),
            "cost_by_version": c.get("cost_by_version"), "file": pic["file"] if pic else None}


def cards(playable=True):
    from royale import card_intel
    rows = [_card_row(c) for c in card_intel.cards(playable=playable)]
    return {"meta": card_intel.meta(), "cards": sorted(rows, key=lambda r: (r["cost"] or 0, r["name"] or "")),
            "conflicts": card_intel.conflicts()}


def card(key):
    from royale import card_intel
    c = card_intel.get(key)
    if not c:
        raise KeyError(f"no card '{key}' in assets/royale/card_intel.json")
    row = _card_row(c)
    row["detail"] = {k: v for k, v in c.items() if k not in ("key",)}
    return row


# ------------------------------------------------------------------------------------------------ decks
def _deck_out(d):
    from royale import card_intel, deck_library as L
    pics = []
    for name in d["cards"]:
        form = L.form_of(name) or "base"
        row = card_intel.get(name) or {}
        pic = _pic(name, form)
        f = next((x for x in card_intel.forms(name) if x["variant"] == form), {}) if row else {}
        pics.append({"card": name, "key": row.get("key"), "id": row.get("id"), "name": row.get("name") or name,
                     "cost": row.get("crforge_cost", row.get("cost")), "variant": form,
                     "variant_id": f"{row.get('id')}:{form}" if row else None,
                     "file": pic["file"] if pic else None, "exact": bool(pic and pic["exact"]),
                     "art": ("original" if pic and pic["kind"] == "official" and pic["exact"] else None) or f.get("art") or ("capture" if pic and pic["kind"] == "vision" else None),
                     "verified": f.get("verified", True)})
    out = dict(d)
    out["pictures"] = pics
    out["check"] = card_intel.check_deck(d["cards"])
    return out


def decks(query="", source=None, limit=None):
    from royale import deck_library as L, deck_support as S
    rows, notes = L.all_decks(query or "", source or None)
    all_rows, _ = L.all_decks(source="archived" if source == "archived" else None)
    shown = rows[:limit] if limit else rows
    return {"decks": [_deck_out(d) for d in shown], "total": len(rows), "notes": notes,
            "matrix": S.matrix(all_rows)}


def deck_choices(query="", source="everything"):
    from royale import deck_library
    rows, _ = deck_library.all_decks(query, source)
    return [{"id": row["id"], "name": row["name"], "cards": row["cards"]} for row in rows]


def deck_details(deck_id):
    from royale import deck_library
    if not deck_id:
        return None
    rows, _ = deck_library.all_decks(source="everything")
    return next((_deck_out(row) for row in rows if row["id"] == deck_id), None)


def player_scan(tag, key=""):
    from royale import card_intel, cr_api
    from requests import RequestException
    try:
        profile = cr_api.player_by_tag(tag, key)
    except cr_api.ApiError as error:
        return {"error": str(error), "code": error.code}
    except (RequestException, ValueError):
        return {"error": "Could not read the Clash Royale API. Try again.", "code": "network"}

    def card_key(row):
        game_card = card_intel.by_id(row["id"]) if isinstance(row.get("id"), int) else None
        return game_card["key"] if game_card else cr_api.key_of(row.get("name"))

    owned = profile.get("cards") or []
    levels = {}
    for card in owned:
        name = card_key(card)
        level, cap = card.get("level"), card.get("maxLevel")
        if name and type(level) is int and type(cap) is int and 0 < level <= cap <= 16:
            levels[name] = level + 16 - cap
    deck, ambiguous = [], False
    for card in profile.get("currentDeck") or []:
        name = card_key(card)
        mode = card.get("evolutionLevel", 0)
        if mode not in (0, None, 1, 2):
            ambiguous = True
        form = {1: ":evo", 2: ":hero"}.get(mode, "")
        if name:
            deck.append(name + form)
    return {"name": profile.get("name", ""), "tag": profile.get("tag", ""),
            "card_count": len(owned), "levels": levels, "deck": deck, "ambiguous": ambiguous}


def deck_favorite(deck_id, on):
    from royale import deck_library as L
    L.set_favorite(deck_id, bool(on))
    return {"ok": True}


def deck_delete(deck_id):
    from royale import deck_library as L
    L.delete_custom(deck_id)
    return {"ok": True}


def deck_import(link, name=""):
    from royale import deck_library as L
    try:
        cards_ = L.parse_link(link)
    except ValueError as e:
        return {"error": str(e)}
    L.save_custom(name.strip() or " · ".join(cards_[:2]), cards_)
    return {"ok": True, "cards": cards_}


def deck_save(name, cards_, activate=False):
    from royale import deck_library as L
    try:
        from royale import card_intel
        cards_ = list(cards_)
        problems = card_intel.check_deck(cards_)["problems"]
        if problems:
            return {"error": " · ".join(problems)}
        deck = L.save_custom(name, cards_, activate=bool(activate))
    except ValueError as e:
        return {"error": str(e)}
    return {"ok": True, "id": deck["id"]}


def builder_cards():
    """Every playable card ONCE, with the forms the game data gives it (the picker chooses the form)."""
    from royale import card_intel
    out = []
    for c in card_intel.cards(playable=True):
        pic = _pic(c["key"])
        out.append({"key": c["key"], "id": c["id"], "name": c["name"], "cost": c.get("crforge_cost", c.get("cost")),
                    "rarity": c.get("rarity"), "kind": c.get("kind"), "file": pic["file"] if pic else None,
                    "forms": _forms(c["key"])})
    return {"cards": sorted(out, key=lambda r: (r["cost"] or 0, r["name"])), "rules": card_intel.DECK_RULES}


def deck_check(cards_):
    from royale import card_intel, deck_library as L
    res = card_intel.check_deck(list(cards_))
    res["average_elixir"] = L.average_elixir(cards_)
    res["cycle"] = L.cycle_cost(cards_)
    if len(cards_) == 8:
        from royale import deck_support
        res["support"] = deck_support.support(list(cards_), "custom:check")
        kind, win = L.archetype(cards_)
        res["archetype"], res["win_condition"] = kind, win
    return res


def deck_pictures(cards_):
    """Pictures, forms and the rule check of any 8 card names (the deck chosen in Play, a custom deck)."""
    from royale import deck_library as L
    d = _deck_out({"cards": list(cards_)})
    return {"pictures": d["pictures"], "check": d["check"], "average_elixir": L.average_elixir(cards_),
            "cycle": L.cycle_cost(cards_), "copy_url": L.describe(cards_)["copy_url"]}


def assets():
    from royale import display_assets
    return {"manifest": display_assets.manifest(), "verify": display_assets.verify()}


# ------------------------------------------------------------------------------------------------ models
def models():
    from royale import model_library, sim_train
    out = []
    for m in model_library.roster(sim_train.checkpoints()):
        ck = m.checkpoint
        try:
            status = m.status
        except Exception as e:                      # a broken entry is shown, not hidden
            status = f"error: {e}"
        size = ck.stat().st_size if ck and ck.is_file() else None
        problem = "weights missing" if status == "needs_files" else (
            "listed, not playable from here" if m.mode == "inventory" else "")
        out.append({"key": m.key, "name": m.name, "architecture": m.architecture, "mode": m.mode, "status": status,
                    "ready": not problem, "problem": problem, "trained": bool(m.trained),
                    "checkpoint": str(ck) if ck else None, "size_mb": round(size / 1e6, 1) if size else None,
                    "cards": list(m.cards or ()), "deck_name": m.deck_name})
    from royale.memory_runtime import capabilities
    weight = capabilities()['larryzero']
    out.append(dict(key='larryzero', name='LarryZero', architecture='RoyaleMind ONNX', mode='inventory',
                    status='needs_files' if not weight['present'] else 'unverified', ready=False,
                    problem=weight['reason'], trained=False, checkpoint=weight['path'], size_mb=None,
                    cards=[], deck_name='Requires compatible weights and a verified memory session'))
    return {"models": out, "ready": sum(1 for m in out if m["ready"]), "provider": provider()}


def provider():
    try:
        import onnxruntime as ort
        ps = ort.get_available_providers()
        return "CUDA (GPU)" if "CUDAExecutionProvider" in ps else ps[0] if ps else "none"
    except ImportError:
        return "onnxruntime not in this Python (the model worker has its own)"


# ------------------------------------------------------------------------------------------------ training
def training():
    from royale import sim_train
    eyes = _read(HOME / "royale_train" / "status.json")
    selfplay = _read(HOME / "royale_ai" / "exit" / "progress.json")
    health = _read(HOME / "health.json")
    try:
        from royale import trainer
        eyes_running = bool(trainer.running())
    except Exception:
        eyes_running = False
    try:
        from royale import exit_train
        self_running = bool(exit_train.running())
    except Exception:
        self_running = False
    cks = []
    for c in sim_train.checkpoints():
        ev = c.get("evaluation") or {}
        cks.append({"model": c.get("model"), "iteration": c.get("iteration"), "deck": c.get("deck"),
                    "engine": c.get("engine"), "data_version": c.get("data_version"), "licence": c.get("licence"),
                    "created": c.get("created") or c.get("time"), "evaluation": ev, "path": c.get("path")})
    return {"eyes": {"running": eyes_running, "stage": eyes.get("stage"), "note": eyes.get("note"),
                     "base_map50": eyes.get("base_map50"), "new_map50": eyes.get("new_map50"),
                     "used": eyes.get("used"), "finished": eyes.get("finished"), "error": eyes.get("error"),
                     "data": {k: int(v.get("n", 0)) for k, v in (eyes.get("data") or {}).items()}},
            "selfplay": {"running": self_running, "iteration": selfplay.get("iteration"),
                         "answers": selfplay.get("answers"), "accepted": selfplay.get("accepted"),
                         "last_score": selfplay.get("last_score"), "t": selfplay.get("t")},
            "health": {"ok": health.get("ok"), "t": health.get("t"), "items": [
                {"name": i.get("name"), "value": i.get("value"), "state": i.get("state", "warn")}
                for i in health.get("items") or []]},
            "checkpoints": cks}


# ------------------------------------------------------------------------------------------------ simulation
def simulation():
    rep = _read(ROOT / "assets/royale/decks/meta_decks_crforge.json")
    try:
        from royale import firstlight_sim
        fl = bool(firstlight_sim.available())
    except Exception:
        fl = False
    crforge = Path("C:/AI/crforge-venv/Scripts/python.exe").is_file()
    evals = []
    for name in ("projectile_eval.json", "opponent_eval.json"):
        d = _read(ROOT / "assets/royale/evidence" / name)
        if d:
            evals.append({"file": name, "what": d.get("what"), "label": d.get("label"), "scope": d.get("scope"),
                          "script": d.get("script"), "summary": d.get("summary") or {}})
    names = {}
    meta = _read(ROOT / "assets/royale/decks/meta_decks.json")
    for d in meta.get("decks") or []:
        names[d.get("id")] = d.get("cards")
    rows = [{"id": k, "cards": names.get(k), **v} for k, v in (rep.get("decks") or {}).items()]
    return {"crforge_available": crforge, "firstlight_available": fl, "meta_eval": {"what": rep.get("what"),
            **(rep.get("summary") or {})}, "meta_rows": rows, "evaluations": evals}


# ------------------------------------------------------------------------------------------------ knowledge
def knowledge():
    from royale import evidence
    items = evidence.items()
    counts = {}
    for i in items:
        counts[i["label"]] = counts.get(i["label"], 0) + 1
    return {"items": items, "counts": counts}


# ------------------------------------------------------------------------------------------------ history / replays
def history():
    from royale import match_history as H
    rows = H.history()
    return {"rows": rows, "totals": H.totals(rows)}


def replays():
    from royale import match_history as H, replay_center as R
    rows = H.history()
    return {"patterns": R.patterns(rows), "cases": [str(c) for c in R.cases()], "folder": str(R.CASES)}


def make_case(kind):
    from royale import match_history as H, replay_center as R
    for p in R.patterns(H.history()):
        if p["kind"] == kind:
            return {"ok": True, "path": str(R.make_case(p))}
    return {"error": f"no repeated problem '{kind}' now"}


def history_export(kind):
    from royale import match_history as H
    rows = H.history()
    path = Path.home() / f"clash-farmer-history.{'csv' if kind == 'csv' else 'json'}"
    path.write_text(H.to_csv(rows) if kind == "csv" else H.to_json(rows), encoding="utf-8")
    return {"ok": True, "path": str(path)}


# ------------------------------------------------------------------------------------------------ performance
def _gpu():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3,
                             creationflags=NO_WINDOW).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    name, util, used, total = [x.strip() for x in out[0].split(",")]
    return {"name": name, "util_pct": float(util), "mem_used_mb": float(used), "mem_total_mb": float(total)}


def percentiles(values):
    v = sorted(values)
    if not v:
        return None
    pick = lambda q: round(v[min(len(v) - 1, int(round(q * (len(v) - 1))))], 1)
    return {"n": len(v), "p50": pick(0.5), "p95": pick(0.95), "p99": pick(0.99)}


def performance(inference_ms=()):
    import psutil
    proc = psutil.Process()
    kids = proc.children(recursive=True)
    rss = proc.memory_info().rss + sum(_safe(lambda c=c: c.memory_info().rss) for c in kids)
    vm = psutil.virtual_memory()
    return {"t": time.time(), "cpu_pct": psutil.cpu_percent(interval=None), "cores": psutil.cpu_count(),
            "ram_used_pct": vm.percent, "ram_total_gb": round(vm.total / 2 ** 30, 1),
            "app_rss_mb": round(rss / 2 ** 20, 1), "app_processes": 1 + len(kids), "gpu": _gpu(),
            "inference": percentiles(list(inference_ms))}


def _safe(fn, default=0):
    try:
        return fn()
    except Exception:
        return default


# ------------------------------------------------------------------------------------------------ device
def device_scan():
    from ..ultimate.pages import detect
    return detect()


# ------------------------------------------------------------------------------------------------ dashboard
def dashboard():
    from royale import card_intel, deck_library as L, deck_support as S, match_history as H, evidence
    all_rows, _ = L.all_decks()
    rows = H.history()
    items = evidence.items()
    m = models()
    return {"cards": card_intel.meta(), "decks": len(all_rows), "matrix": S.matrix(all_rows),
            "history": H.totals(rows), "recent": rows[:6], "models_ready": m["ready"], "models": len(m["models"]),
            "evidence": {lab: sum(1 for i in items if i["label"] == lab) for lab in
                         ("VERIFIED", "RECORDED", "EXPERIMENTAL", "NOT RUN", "REJECTED")}}


# ------------------------------------------------------------------------------------------------ Crownlab 8.0
# Unified Game State, model readiness, component versions and the FirstLight / CRForge jobs (royale.jobs).
def game_state():
    """The newest unified state of each source (screen vision, CRForge seat view, Game Observer) and their fidelity."""
    from royale import game_state as G
    return G.HUB.snapshot()


def vision_runs():
    from royale import game_state as G
    return [{"path": str(p), "name": f"{p.parent.parent.name}/{p.parent.name}", "size_kb": round(p.stat().st_size / 1024)}
            for p in G.recorded_vision_runs()[:40]]


def vision_replay(path, limit=400):
    """A recorded screen-vision run read through the unified state (the same path the live worker's shadow uses)."""
    from royale import game_state as G
    p = Path(str(path))
    if p.name != "frames.jsonl" or not p.is_file():
        raise ValueError("choose a recorded frames.jsonl")
    states, summary = G.vision_states(p, limit=int(limit))
    for st in states[-1:]:
        G.HUB.publish(st)
    step = max(1, len(states) // 120)
    return {"summary": summary, "states": states[::step]}


def readiness(verify=False):
    from royale import readiness as R
    return {"models": R.models(verify=bool(verify)), "statuses": list(R.STATUSES)}


def components():
    from royale import readiness as R
    return {"components": R.components(), "statuses": list(R.STATUSES)}


def game_version_check():
    from royale import readiness as R
    return R.game_version(check=True)


def sim_options():
    """What the FirstLight / CRForge forms may choose: engines, policies, decks (with their cards), replays."""
    from royale import bridge, firstlight_sim, simulation as S, sim_session
    decks = bridge.decks()
    fl = {r["key"]: r for r in firstlight_sim.available()}
    replays = sorted(sim_session.REPLAYS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]         if sim_session.REPLAYS.is_dir() else []
    return {"engines": list(S.BATTLES), "primary": S.PRIMARY,
            "policies": [{"key": k, "name": k.title(), "firstlight": False, "why": ""} for k in ("board", "random", "wait")] +
                        [{"key": k, "name": r["name"], "firstlight": True, "hog_only": r["hog_only"], "why": r["why"]}
                         for k, r in fl.items()],
            "decks": [{"key": k, "name": bridge.deck_title(k), "cards": [str(c) for c in v]} for k, v in decks.items()],
            "replays": [{"path": str(p), "name": p.stem} for p in replays]}


def best_decks(mode="1v1", limit=None):
    """The 184 meta decks in RoyaleMind's ranking order, with their pictures and RoyaleMind's test results."""
    from royale import best_decks as B
    data = B.best_decks()
    rows = [d for d in data["decks"] if d["mode"] == mode]
    rows = rows[:int(limit)] if limit else rows
    return {"modes": data["modes"], "source": data["source"], "total": len(rows),
            "decks": [_deck_out(d) for d in rows]}


def crforge_replays():
    """Replay files CRForge's own replay viewer opens: its examples and the replays it saved for Crownlab."""
    from royale import simulation as S, sim_session
    found = []
    for folder in (sim_session.REPLAYS / "crforge", S.CRFORGE / "examples"):
        if folder.is_dir():
            for f in sorted(folder.rglob("*")):
                if f.is_file() and (f.suffix in (".json", ".jsonl", ".gz", ".zst")) and f.name != "README.md":
                    found.append({"path": str(f), "name": str(f.relative_to(folder.parent)).replace("\\", "/"),
                                  "size_kb": round(f.stat().st_size / 1024)})
    return found[:200]


def sim_checkpoints():
    from royale import sim_train
    return [{k: c.get(k) for k in ("name", "run", "model", "iteration", "deck", "engine", "data_version", "licence",
                                   "created", "evaluation", "path", "goes_on", "comparison")}
            for c in sim_train.checkpoints()]


def crforge_engine():
    """What the CRForge engine is here and which game systems it has (each checked on its own, from its tables)."""
    from royale import simulation as S, card_intel
    tables = sorted(Path(os.environ.get("CLASH_FARMER_CRFORGE_CACHE", "C:/AI/crforge-cache")).glob("tables/*"))
    rows = {}
    if tables:
        for f in ("spells_characters", "spells_buildings", "spells_other"):
            t = tables[-1] / f"{f}.json"
            if t.is_file():
                rows[f] = len(json.loads(t.read_text(encoding="utf-8")).get("rows", {}))
    forms = card_intel.meta()
    return {"python": str(S.CRFORGE_PYTHON), "python_ok": Path(S.CRFORGE_PYTHON).is_file(),
            "tables": tables[-1].name if tables else None, "table_rows": rows, "grid": [S.WIDTH, S.HEIGHT],
            "engines": list(S.BATTLES), "primary": S.PRIMARY, "cards": forms,
            "evidence": simulation().get("meta_eval")}


def job_start(kind, options=None, title=""):
    from royale import jobs
    return jobs.JOBS.start(kind, options or {}, title)


def job_poll(job_id, since=0):
    from royale import jobs
    return jobs.JOBS.poll(job_id, since)


def job_command(job_id, cmd, value=None):
    from royale import jobs
    return jobs.JOBS.command(job_id, cmd, value)


def job_stop(job_id):
    from royale import jobs
    return jobs.JOBS.stop(job_id)


def job_list():
    from royale import jobs
    return jobs.JOBS.list()


def setup_check(account="", *, preview=False):
    """The Setup page's device checks on every emulator copy here (read-only: royale.setup_check)."""
    from royale import setup_check as S
    return S.run(str(account or ""), preview=preview)


def gpu_status():
    from gpu_setup import status
    gpu = status()
    return {"name": (gpu.get("card") or {}).get("name"), "active": gpu.get("active"),
            "ready": gpu.get("ready"), "installing": gpu.get("installing")}


def update_status():
    """Whether the installed Crownlab folder has a newer build waiting in its source folder (royale.updater)."""
    from royale import updater
    return updater.status()


def session_replays():
    from royale.session_log import ROOT
    from royale.action_diagnosis import action_lifecycle
    rows = []
    for folder in sorted(ROOT.glob('*'), reverse=True)[:20]:
        if folder.is_dir():
            actions = action_lifecycle(folder)
            if actions or (folder / 'capture.jsonl').is_file():
                rows.append(dict(name=folder.name, actions=actions, folder=str(folder)))
    return rows


# what the bridges may call: name -> function (actions that need the window are added by bridge.Bridge)
CALLS = {f.__name__: f for f in (info, cards, card, decks, deck_choices, deck_details, player_scan, deck_favorite, deck_delete, deck_import, deck_save,
                                  builder_cards, deck_check, deck_pictures, assets, models, training, simulation, knowledge, history, replays,
                                  make_case, history_export, performance, device_scan, dashboard,
                                  game_state, vision_runs, vision_replay, readiness, components, game_version_check,
                                  sim_options, sim_checkpoints, crforge_replays, best_decks, crforge_engine, setup_check, gpu_status, update_status, job_start, job_poll, job_command,
                                  job_stop, job_list, session_replays)}
