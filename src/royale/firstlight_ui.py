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
    """The page "7  Training": FirstLight's own deck editors and controls. The training itself runs in CRForge."""

    LEARN = (("The left deck (my specialist)", "left"), ("The right deck", "right"),
             ("Both sides (self-play, one model plays both decks)", "both"))
    LENGTH = ("rounds", "minutes")
    SHOW = (("Show one battle in CRForge", True), ("Hidden (fastest)", False))

    def __init__(self, ui, owner, file):
        self.ui, self.owner, self.file, self.stamp, self.known = ui, owner, file, None, {"models": [], "runs": []}
        self.rival_decks, self.selected = [], None
        self.build()
        self.poll()

    def build(self):
        import tkinter as tk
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

        decks = ttk.Frame(tab)
        decks.pack(fill="both", expand=True, pady=(10, 8))
        self.editors, presets = [], {d.name: d for d in ui.BUILTIN_DECKS}
        first = next((d for n, d in presets.items() if n.startswith("P.E.K.K.A")), ui.BUILTIN_DECKS[0])
        for n, (title, preset) in enumerate((("Deck to learn", first), ("Rival deck", ui.BUILTIN_DECKS[0]))):
            editor = ui.DeckEditor(decks, title=title, options=w.card_options, on_save=w.save_custom_deck,
                                   on_load=w.load_custom_deck, on_delete=w.delete_custom_deck)
            editor.frame.pack(side="left", fill="both", expand=True, padx=(6 if n else 0, 0 if n else 6))
            editor.set_deck(preset.deck, preset.forms, preset.tower_troop_id)
            w.deck_editors.append(editor)
            self.editors.append(editor)
        w._refresh_saved_deck_choices()

        both = ttk.Frame(tab)
        both.pack(fill="x", pady=(0, 8))
        box = ttk.LabelFrame(both, text="Rival decks (none added: only the rival deck above)", padding=8)
        box.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.deck_list = tk.Listbox(box, height=5, exportselection=False)
        self.deck_list.pack(side="left", fill="both", expand=True)
        buttons = ttk.Frame(box)
        buttons.pack(side="left", padx=(8, 0))
        for text, command in (("Add the rival deck", self.add_deck), ("Remove", self.remove_deck),
                              ("Add all built-in decks", self.add_all)):
            ttk.Button(buttons, text=text, command=command).pack(fill="x", pady=2)
        box = ttk.LabelFrame(both, text="Rival models (none chosen: the model it starts from)", padding=8)
        box.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.rivals = tk.Listbox(box, height=5, selectmode="multiple", exportselection=False)
        self.rivals.pack(fill="both", expand=True)

        row = w._row(tab, "Training")

        def choice(label, name, values, width):
            ttk.Label(row, text=label).pack(side="left")
            widget = w._input(row, name, value=values[0], values=values, width=width)
            widget.pack(side="left", padx=(4, 10))
            return widget
        choice("Trains", "training_learn", tuple(t for t, _ in self.LEARN), 30)
        ttk.Label(row, text="Length").pack(side="left")
        w._input(row, "training_length", value="5", width=6).pack(side="left", padx=(4, 2))
        w._input(row, "training_unit", value=self.LENGTH[0], values=self.LENGTH, width=8).pack(side="left", padx=(0, 10))
        self.parallel = choice("Battles at once", "training_parallel", ("Auto", "2", "4", "8", "12", "16"), 7)
        choice("View", "training_show", tuple(t for t, _ in self.SHOW), 24)
        w._note(tab, "Match: CRForge's normal 1v1 battle (2v2 and special modes are not supported). Each round is the "
                "battles at once, then one real update of the weights, then a save.", fill="x")

        row = w._row(tab, pady=(8, 0))
        w._buttons(row, (("training_start", "Start Training", self.start, "primary"),))
        ttk.Label(row, text="or go on with").pack(side="left", padx=(12, 6))
        self.runs = w._input(row, "training_run", values=(), width=40)
        self.runs.pack(side="left", padx=(0, 6))
        w._buttons(row, (("training_resume", "Continue Training", self.resume, ""),))
        w._status(tab, "training_status", "", fill="x", pady=(8, 0), align="w")

    # ---------------------------------------------------------------- the rival decks
    def name_of(self, given, editor=None):
        for d in self.ui.BUILTIN_DECKS:
            if (list(d.deck), list(d.forms)) == (given["deck"], given["forms"]):
                return d.name
        saved = editor.saved_deck_var.get() if editor else ""
        if saved:
            return saved
        names = {o.card_id: o.name for o in self.owner.card_options}
        return ", ".join(str(names.get(c, c)) for c in given["deck"][:3]) + "..."

    def put_deck(self, given, name):
        if any(d == given for d in self.rival_decks):
            return
        self.rival_decks.append(given)
        self.deck_list.insert("end", name)

    def add_deck(self):
        try:
            given = side(self.editors[1])
        except ValueError as error:
            self.owner._show_error(error)
            return
        self.put_deck(given, self.name_of(given, self.editors[1]))

    def add_all(self):
        for d in self.ui.BUILTIN_DECKS:
            self.put_deck({"deck": list(d.deck), "forms": list(d.forms), "tower": d.tower_troop_id}, d.name)

    def remove_deck(self):
        for n in reversed(self.deck_list.curselection()):
            self.deck_list.delete(n)
            del self.rival_decks[n]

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
            chosen = {self.rivals.get(n) for n in self.rivals.curselection()}
            names = tuple(n for n, _ in now["models"])
            self.model.configure(values=names)
            if w.training_model_var.get() not in names:
                w.training_model_var.set(next((n for n in names if "General" in n and "V4" in n), names[0] if names else ""))
            self.rivals.delete(0, "end")
            for n, name in enumerate(names):
                self.rivals.insert("end", name)
                if name in chosen:
                    self.rivals.selection_set(n)
            runs = tuple(n for n, _ in now["runs"])
            self.runs.configure(values=runs)
            if w.training_run_var.get() not in runs:
                w.training_run_var.set(runs[0] if runs else "")
            paths = tuple(Path(p) for p in now["checkpoints"])
            self.ui.discover_model_checkpoints = lambda: paths
            w.refresh_model_checkpoints()
            w.refresh_duel_checkpoints()
        self.known = now
        self.parallel.configure(values=(f"Auto ({now['battles']})", "2", "4", "8", "12", "16"))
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
                "parallel": 0 if parallel.startswith("Auto") else int(parallel),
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
                     "learn": dict(self.LEARN)[w.training_learn_var.get()], "sides": [side(e) for e in self.editors],
                     "rival_decks": self.rival_decks, "rivals": [models[self.rivals.get(n)] for n in self.rivals.curselection()],
                     **self.common()}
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
