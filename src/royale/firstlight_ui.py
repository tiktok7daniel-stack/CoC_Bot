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


def patch(ui, models):
    """Only what would touch FirstLight's modified game is stood in for."""
    window = ui.CRHarnessInterface

    def ask(kind, models_of, editors):
        def start(self):
            try:
                if kind == "duel" and ui.resolve_duel_mode(self.duel_game_mode_var.get()) is not ui.DUEL_MODES[0]:
                    raise ValueError("CRForge plays normal 1v1 battles only. Choose the first game mode.")
                event = {"models": models_of(self), "sides": [side(getattr(self, e)) for e in editors]}
            except (ValueError, OSError) as error:
                self._show_error(error)
                return
            say(event="match", **event)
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
    window._start_replay = elsewhere("CRForge's replays are opened in the CRForge section.")
    ui.discover_model_checkpoints = lambda: tuple(Path(p) for p in models)
    ui.ensure_offline_runner = None                       # nothing here may start the modified game
    ui.collect_preflight_report = lambda check_vm=False: ui.PreflightReport(
        vm=ui.VmStatus(False, False, False, None, None, ""), memory=ui.query_memory_status(),
        gpu=ui.GpuStatus(False, None, (), None, None, None, ""), training_processes=(), warnings=())
    made = window.__init__

    def build(self, root, **kw):
        made(self, root, **kw)
        root.after(300, lambda: shown(self, root))
        follow(self, root)
    window.__init__ = build


def shown(self, root):
    root.update_idletasks()
    say(event="window", hwnd=int(root.wm_frame(), 16), pid=os.getpid())


def follow(self, root, last=None):
    """Says what is chosen in the AI-against-AI page whenever it changes: the decks and models to train with."""
    try:
        now = {"models": [self.duel_checkpoint0_var.get(), self.duel_checkpoint1_var.get()],
               "sides": [side(self.duel_deck0_editor), side(self.duel_deck1_editor)]}
    except ValueError:                                    # a deck is being changed
        now = last
    if now != last:
        say(event="selection", **now)
    root.after(700, lambda: follow(self, root, now))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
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
    patch(ui, json.loads(args.models.read_text(encoding="utf-8")))
    if args.hidden:
        import tkinter
        show = tkinter.Tk.deiconify
        tkinter.Tk.deiconify = lambda self: (self.geometry("+-6000+100"), show(self))
    sys.argv = ["user_interface", "--skip-preflight-dialog"]
    return ui.main()


if __name__ == "__main__":
    sys.exit(main())
