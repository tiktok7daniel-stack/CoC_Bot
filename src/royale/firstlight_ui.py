"""FirstLight's own interface, as it is, with its matches played by CRForge.

Run by FirstLight's Python, never imported by the app. No file of FirstLight is changed. In this process only: the
list of models is the one Clash Farmer gives, and the buttons that would start a match in FirstLight's modified game say
what was chosen instead, as one JSON object a line on stdout. Clash Farmer then opens that match in CRForge.

    FIRSTLIGHT_VISUAL_ORIGINAL=... FIRSTLIGHT_VISUAL_STAGE=... python firstlight_ui.py --models models.json [--hidden]
"""
import argparse
import json
import os
import sys
from pathlib import Path


def say(**event):
    sys.__stdout__.write(json.dumps(event) + "\n")
    sys.__stdout__.flush()


def side(editor):
    deck, forms = editor.values()
    return {"deck": [int(c) for c in deck], "forms": [int(f) for f in forms], "tower": int(editor.tower_troop_id())}


def builtin(ui):
    """FirstLight's own decks, for Clash Farmer's lists."""
    return [{"name": d.name, "deck": list(d.deck), "forms": list(d.forms), "tower": d.tower_troop_id}
            for d in ui.BUILTIN_DECKS]


class Row:
    """A battle recorded by CRForge, as FirstLight's replay page shows one."""

    def __init__(self, number, row):
        self.path, self.completed_match_index = Path(row["path"]), number
        self.seed, self.result, self.ticks, self.created_at = row["seed"], row["result"], row["ticks"], row["created"]


class Training:
    """The page "7  Training": FirstLight's own deck editor and controls. The training itself runs in CRForge, and the
    rivals are chosen there (royale.league)."""

    LENGTH = ("rounds", "minutes")
    SPEED = (("Auto", "auto"), ("Maximum", "max"), *((str(n), n) for n in (2, 4, 8, 12, 16)))
    SHOW = (("Show one battle in CRForge", True), ("Hidden (fastest)", False))
    BEGIN = (("Improve this model (recommended)", False), ("From scratch (very slow)", True))

    def __init__(self, ui, owner, file):
        self.ui, self.owner, self.file, self.stamp, self.known = ui, owner, file, None, {"models": [], "runs": []}
        self.selected = None
        self.build()
        self.poll()

    def build(self):
        from tkinter import ttk
        w, ui = self.owner, self.ui
        book = w.replay_tab.master
        self.page, tab = ui.scrollable_tab(book)
        book.add(self.page, text="7  Training")

        row = w._row(tab, "New model")
        ttk.Label(row, text="Start from").pack(side="left")
        self.model = w._input(row, "training_model", values=(), width=46)
        self.model.pack(side="left", fill="x", expand=True, padx=8)
        ttk.Label(row, text="Name").pack(side="left")
        w._input(row, "training_name", value="ClashFarmer-PEKKA-Specialist-v1", width=38).pack(side="left", padx=8)

        first = next((d for d in ui.BUILTIN_DECKS if d.name.startswith("P.E.K.K.A")), ui.BUILTIN_DECKS[0])
        self.editor = ui.DeckEditor(tab, title="My deck (the model becomes its specialist)", options=w.card_options,
                                    on_save=w.save_custom_deck, on_load=w.load_custom_deck,
                                    on_delete=w.delete_custom_deck)
        self.editor.frame.pack(fill="both", expand=True, pady=(10, 8))
        self.editor.set_deck(first.deck, first.forms, first.tower_troop_id)
        w.deck_editors.append(self.editor)
        w._refresh_saved_deck_choices()
        w._note(tab, "Rivals: automatic. The other models here and older versions of yours, with every kind of deck; those "
                "that still beat yours come up more often. One rival and five decks are kept out of the training, to "
                "measure it fairly.", fill="x")

        row = w._row(tab, "Training")

        def choice(label, name, values, width):
            ttk.Label(row, text=label).pack(side="left")
            widget = w._input(row, name, value=values[0], values=values, width=width)
            widget.pack(side="left", padx=(4, 10))
            return widget
        choice("How", "training_begin", tuple(t for t, _ in self.BEGIN), 32)
        ttk.Label(row, text="Length").pack(side="left")
        w._input(row, "training_length", value="10", width=6).pack(side="left", padx=(4, 2))
        w._input(row, "training_unit", value=self.LENGTH[0], values=self.LENGTH, width=8).pack(side="left", padx=(0, 10))
        row = w._row(tab, "Speed")
        self.parallel = choice("Battles at once", "training_parallel", tuple(t for t, _ in self.SPEED), 10)
        choice("View", "training_show", tuple(t for t, _ in self.SHOW), 26)
        choice("Measure every (rounds)", "training_every", ("5", "10", "25", "50"), 5)
        w._note(tab, "CRForge's normal 1v1 battle. Each round: the battles at once, one real update of the weights, a save.",
                fill="x")

        row = w._row(tab, pady=(8, 0))
        w._buttons(row, (("training_start", "Start Training", self.start, "primary"),))
        ttk.Label(row, text="or go on with").pack(side="left", padx=(12, 6))
        self.runs = w._input(row, "training_run", values=(), width=40)
        self.runs.pack(side="left", padx=(0, 6))
        w._buttons(row, (("training_resume", "Continue Training", self.resume, ""),))
        w._status(tab, "training_status", "", fill="x", pady=(8, 0), align="w")

    # ---------------------------------------------------------------- what Clash Farmer says
    def poll(self):
        """The models, the trainings and how the one that runs is getting on, from Clash Farmer's file."""
        try:
            stamp = self.file.stat().st_mtime_ns
            if stamp == self.stamp:
                return
            now = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):                     # it is being written
            return
        self.stamp, w = stamp, self.owner
        if [now["models"], now["runs"]] != [self.known["models"], self.known["runs"]]:
            names = tuple(n for n, _ in now["models"])
            self.model.configure(values=names)
            if w.training_model_var.get() not in names:
                w.training_model_var.set(next((n for n in names if "General" in n and "V4" in n), names[0] if names else ""))
            runs = tuple(n for n, _ in now["runs"])
            self.runs.configure(values=runs)
            if w.training_run_var.get() not in runs:
                w.training_run_var.set(runs[0] if runs else "")
            paths = tuple(Path(p) for p in now["checkpoints"])
            self.ui.discover_model_checkpoints = lambda: paths
            w.refresh_model_checkpoints()
            w.refresh_duel_checkpoints()
        self.known = now
        self.parallel.configure(values=(f"Auto ({now['battles']})", *(t for t, _ in self.SPEED[1:])))
        if w.training_parallel_var.get().startswith("Auto"):
            w.training_parallel_var.set(f"Auto ({now['battles']})")
        w.training_status_var.set(now["status"])
        wanted = now.get("select")
        if wanted and wanted != self.selected:
            self.selected = wanted
            w.replay_tab.master.select(self.page)
            for names, variable, key in ((now["models"], w.training_model_var, "model"),
                                         (now["runs"], w.training_run_var, "run")):
                name = next((n for n, v in names if v == wanted.get(key)), None)
                if name:
                    variable.set(name)

    # ---------------------------------------------------------------- the two buttons
    def common(self):
        w = self.owner
        count = int(w.training_length_var.get())
        if not 1 <= count <= 100000:
            raise ValueError("The length is a whole number, 1 or more.")
        unit, parallel = w.training_unit_var.get(), w.training_parallel_var.get()
        return {"rounds": count if unit == "rounds" else None, "minutes": count if unit == "minutes" else None,
                "parallel": dict(self.SPEED)[parallel.split(" ")[0]], "every": int(w.training_every_var.get()),
                "show": dict(self.SHOW)[w.training_show_var.get()]}

    def start(self):
        w = self.owner
        try:
            models = dict(self.known["models"])
            name = w.training_name_var.get().strip()
            if not name:
                raise ValueError("Give the new model a name.")
            if w.training_model_var.get() not in models:
                raise ValueError("Choose the model to start from.")
            event = {"model": models[w.training_model_var.get()], "name": name,
                     "side": side(self.editor), "scratch": dict(self.BEGIN)[w.training_begin_var.get()], **self.common()}
        except (ValueError, OSError) as error:
            w._show_error(error)
            return
        self.ask(event)

    def resume(self):
        runs = dict(self.known["runs"])
        try:
            if self.owner.training_run_var.get() not in runs:
                raise ValueError("There is no training to go on with yet.")
            event = {"resume": runs[self.owner.training_run_var.get()], **self.common()}
        except ValueError as error:
            self.owner._show_error(error)
            return
        self.ask(event)

    def ask(self, event):
        say(event="train", **event)
        self.owner._append_log("Clash Farmer: the training opens in the CRForge section.")


def english_modes():
    """The game modes' names, the only ones the English interface leaves in Chinese."""
    import dataclasses

    from native_runner import duel_modes
    names = ("Normal 1v1", "7x elixir, random decks, all evolutions", "Ramp up", "All evolutions", "Elixir barrel (not yet)")
    if len(duel_modes.DUEL_MODES) != len(names):
        return
    duel_modes.DUEL_MODES = tuple(dataclasses.replace(
        m, name=n, unavailable_reason=m.unavailable_reason and "This game mode cannot be played yet.")
        for m, n in zip(duel_modes.DUEL_MODES, names))
    duel_modes.DUEL_MODE_BY_NAME = {m.name: m for m in duel_modes.DUEL_MODES}


def patch(ui, models, replays=(), training=None):
    """Only what would touch FirstLight's modified game is stood in for."""
    window = ui.CRHarnessInterface
    kept = tuple(Row(n, r) for n, r in enumerate(replays, 1))
    ui.discover_replay_runs = lambda: (ui.ReplayRun("CRForge", Path(replays[0]["path"]).parent),) if replays else ()
    ui.load_replay_entries = lambda directory: kept

    def ask(kind, models_of, editors):
        def start(self):
            try:
                if kind == "duel" and ui.resolve_duel_mode(self.duel_game_mode_var.get()) is not ui.DUEL_MODES[0]:
                    raise ValueError("CRForge plays normal 1v1 battles only. Choose the first game mode.")
                event = {"models": models_of(self), "sides": [side(getattr(self, e)) for e in editors]}
            except (ValueError, OSError) as error:
                self._show_error(error)
                return
            say(event="match", kind=kind, **event)
            self._append_log("Clash Farmer: the match opens in the CRForge section.")
        return start

    def elsewhere(text):
        def tell(self, *_):
            from tkinter import messagebox
            messagebox.showinfo("Clash Farmer", text, parent=self.root)
        return tell
    duel = ask("duel", lambda s: [s.duel_checkpoint0_var.get(), s.duel_checkpoint1_var.get()],
               ("duel_deck0_editor", "duel_deck1_editor"))
    window.start_ai_duel = duel
    window.start_model_match = ask("human", lambda s: [s.model_checkpoint_var.get(), None],
                                   ("model_deck0_editor", "model_deck1_editor"))
    window.start_match = ask("manual", lambda s: [None, None], ("deck0_editor", "deck1_editor"))
    window.reset_vm3 = elsewhere("Matches are played by CRForge here. Restart them in the CRForge section.")

    def replay(self, kind):
        entry = self._selected_replay() if kind == "training" else None
        if entry is not None:
            say(event="replay", path=str(entry.path))
        else:
            elsewhere("Choose a battle first." if kind == "training" else
                      "These are battles of other players collected from RoyaleAPI for FirstLight's modified game. "
                      "CRForge cannot play that format.")(self)
    window._start_replay = replay
    ui.discover_model_checkpoints = lambda: tuple(Path(p) for p in models)
    ui.ensure_offline_runner = None                       # nothing here may start the modified game
    ui.collect_preflight_report = lambda check_vm=False: ui.PreflightReport(
        vm=ui.VmStatus(False, False, False, None, None, ""), memory=ui.query_memory_status(),
        gpu=ui.GpuStatus(False, None, (), None, None, None, ""), training_processes=(), warnings=())
    made = window.__init__

    def build(self, root, **kw):
        made(self, root, **kw)
        self.clash_farmer_training = Training(ui, self, training) if training else None
        root.after(300, lambda: shown(self, root))
        follow(self, root)
        book = self.replay_tab.master
        book.bind("<<NotebookTabChanged>>", lambda _e: say(event="page", page=book.index("current")), add="+")
    window.__init__ = build


def shown(self, root):
    root.update_idletasks()
    say(event="window", hwnd=int(root.wm_frame(), 16), pid=os.getpid())


PAGES = (("human", ("model_checkpoint_var", None), ("model_deck0_editor", "model_deck1_editor")),
         ("duel", ("duel_checkpoint0_var", "duel_checkpoint1_var"), ("duel_deck0_editor", "duel_deck1_editor")),
         ("manual", (None, None), ("deck0_editor", "deck1_editor")))


def follow(self, root, last=None):
    """Says what is chosen on the page in front whenever it changes: the models and decks to play or train with."""
    now = last
    try:
        page = self.replay_tab.master.index("current")
        if page < len(PAGES):
            kind, models, editors = PAGES[page]
            now = {"kind": kind, "models": [getattr(self, m).get() if m else None for m in models],
                   "sides": [side(getattr(self, e)) for e in editors]}
    except ValueError:                                    # a deck is being changed
        now = last
    if self.clash_farmer_training is not None:
        self.clash_farmer_training.poll()
    if now != last:
        say(event="selection", **now)
    root.after(700, lambda: follow(self, root, now))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path)
    parser.add_argument("--replays", type=Path)
    parser.add_argument("--training", type=Path, help="what the Training page offers, kept up to date by Clash Farmer")
    parser.add_argument("--decks", action="store_true", help="only says which decks FirstLight comes with")
    parser.add_argument("--hidden", action="store_true", help="opened off the screen, for a test")
    args = parser.parse_args()
    root, stage = Path(os.environ["FIRSTLIGHT_VISUAL_ORIGINAL"]), Path(os.environ["FIRSTLIGHT_VISUAL_STAGE"])
    sys.path[0] = str(stage / "bootstrap")
    sys.path.insert(1, str(root))
    os.chdir(root)
    sys.stdout = sys.stderr
    from visual_translation import install
    install()
    english_modes()
    from native_runner import user_interface as ui
    say(event="builtin", decks=builtin(ui))
    if args.decks:
        return 0
    patch(ui, json.loads(args.models.read_text(encoding="utf-8")),
          json.loads(args.replays.read_text(encoding="utf-8")) if args.replays else (), args.training)
    if args.hidden:
        import tkinter
        show = tkinter.Tk.deiconify
        tkinter.Tk.deiconify = lambda self: (self.geometry("+-6000+100"), show(self))
    sys.argv = ["user_interface", "--skip-preflight-dialog"]
    return ui.main()


if __name__ == "__main__":
    sys.exit(main())
