"""
One-button auto play on the Live device:
  deck   the selected model's deck is put into the game with the game's own copy-deck link (Copy, then its OK)
  mode   "training": lobby -> menu -> Training Camp -> its battle button   (no trophies)
         "ladder"  : lobby -> Battle -> matchmaking                        (real players, trophies at stake)
  battle the MODEL plays; the loop does not tap
  result OK (a reward to choose: the first one, then Claim) -> again, N battles

The loop only navigates; inside a battle it never taps. Whichever model is selected plays through its own battle player
(today CR-Bot: royale.crbot_play.CrBotPlayer fed by the worker's proposals), so a future model plugs in by providing a
battle player - the menus, safety rules and match counting stay here.

Every screen is recognised from the words on it (OCR), so the buttons are found wherever the screen size puts them;
the only button without words, the lobby menu (three dots / lines at the top right), is placed with the top-anchored
layout of royale.screen_geometry's measured profile.

Safety (same rules as the Original bot, royale.game.NEVER):
  - Training Camp by default (the trainer, no trophies); ladder only when the user picks it; nothing is ever bought
  - a word button (OK, Battle, ...) is never pressed while the middle of the screen shows a NEVER word (gems, buy,
    offer, log out, ...): the loop stops (the lobby's tab bar "Shop" and the top resource bar are not the middle)
  - a screen it does not know for UNKNOWN_LIMIT seconds stops the loop with a message (never random taps)
  - dry run (the user's switch, or a layout not verified on a device yet): every tap is computed, shown and drawn,
    nothing is sent
  - stop() ends it at once (the Stop button); the battle player is switched off with it
"""
import threading, time

UNKNOWN_LIMIT = 25.0        # s on screens it does not recognise before it gives up
BATTLE_START_LIMIT = 45.0   # s from Training Camp's battle button to the battle
MATCHMAKING_LIMIT = 120.0   # s of ladder matchmaking
DECK_LIMIT = 20.0           # s for the game's copy-deck window
DECK_PAGE_LIMIT = 40.0      # s to open the Decks page and read the eight cards on it
DECK_READS = 4              # readings of the Decks page that must fail before its deck is refused
FIRST_FRAME_LIMIT = 150.0   # s for the emulator + game to show a first picture
READY_LIMIT = 120.0         # s for the model to analyse its first frames (6.9.87)
BATTLE_LIMIT = 6 * 60.0     # s a battle may last (3 min + overtime + margin)
RESULT_WAIT_S = 8.0         # s the last battle's result screen is read before the loop ends (nothing is tapped)
MAX_GAME_RESTARTS = 2       # 6.9.88: game restarts in a row (no battle between) before the loop gives up
BATTLE_END_S = 2.0          # s without the battle HUD before a battle counts as over (6.9.88: a HUD message can
                            # hide it for a moment; the end screen stays for many seconds)
STEP = 0.8                  # s between two looks at the screen when navigating

NEVER = ("gem", "buy", "purchase", "speed up", "open now", "open for", "skip", "pass royale", "offer", "shop", "$", "€",
         "subscribe", "upgrade now", "log out", "logout", "exit game", "quit")
MENU_WORDS = ("training camp", "battle log", "leaderboards", "settings", "tv royale", "news")


def find_word(words, *names, y_min=0.0, y_max=1.0):
    """Centre (x, y) of the first word that is or starts with one of names, inside y_min..y_max (frame fractions)."""
    for text, x0, y0, x1, y1, _conf in words:
        t = text.strip().lower()
        cy = (y0 + y1) / 2
        if y_min <= cy <= y_max and any(t == n or t.startswith(n) for n in names):
            return (x0 + x1) / 2, cy
    return None


def risky(words, top=0.1, bottom=0.88):
    """A NEVER word in the middle of the screen (popups, offers) - not the tab bar or the resource bar."""
    return any(any(n in text.lower() for n in NEVER) for text, x0, y0, x1, y1, _c in words
               if top <= (y0 + y1) / 2 <= bottom)


def menu_button(width, height, viewport=None):
    """The lobby menu (top right, no words). The Original bot taps (0.93, 0.10) of 720x1280; the top bar is anchored to
    the top and scales with the width, so it keeps 0.93 of the width and 128/720 of the width from the top."""
    x0, y0, x1, y1 = viewport or (0, 0, width, height)
    vw = x1 - x0
    return (x0 + 0.93 * vw) / width, (y0 + 0.10 * 1280 / 720 * vw) / height


def tab_button(name, width, height, viewport=None):
    """A tab of the lobby's bottom bar (royale.account TABS at y 0.955 of 720x1280): bottom-anchored, width-scaled."""
    from royale.account import TABS
    x0, y0, x1, y1 = viewport or (0, 0, width, height)
    vw = x1 - x0
    return (x0 + TABS[name] * vw) / width, (y1 - (1 - 0.955) * 1280 / 720 * vw) / height


def deck_page(words):
    """The Decks page: one of its two headings, at the top (its cards are what is checked, not its name)."""
    return any(find_word(words, name, y_max=0.15) for name in ("decks", "collection"))


def cards_with_special_forms():
    """card_key of every card that has an Evolution or Hero form in the game (a `<card>_ev1` / `<card>_hero`
    picture in assets/royale/cards)."""
    from pathlib import Path
    from royale.crbot_play import card_key
    from royale.vision.constants import IMAGES_DIR
    special = set()
    for path in (Path(IMAGES_DIR) / "cards").glob("*.jpg"):
        stem = path.stem.removesuffix("_user")
        for mark in ("_ev1", "_hero"):
            if mark in stem:
                special.add(card_key(stem.split(mark)[0]))
    return special


def base_form_order(cards):
    """6.9.70: the deck's first slots are the game's Evolution / Hero slots, so a card copied there plays in its
    Evolution or Hero form when the account owns it (the Hog deck copied as Hog, Cannon, ... became Evo Cannon,
    which CR-Bot rejects on every frame: "unsupported card form"). Cards that have no such form go first; the rest
    keep their order. A model that wants base cards gets base cards."""
    from royale.crbot_play import card_key
    special = cards_with_special_forms()
    plain = [card for card in cards if card_key(card) not in special]
    return plain + [card for card in cards if card_key(card) in special]


def model_deck_link(cards):
    """The game's copy-deck link for a model's 8 base cards (cards without Evolution / Hero forms first), or None
    when a card id is unknown."""
    from royale.brain import cards_db
    from royale.crbot_play import card_key
    from royale.deck_pick import deck_link
    ids = {card_key(name): value.get("id") for name, value in cards_db().items() if value.get("id")}
    picked = [ids.get(card_key(card)) for card in base_form_order(cards)]
    return deck_link(picked) if len(picked) == 8 and all(picked) else None


def battle_result(words):
    """6.9.88: "win" / "loss" from the result screen's words, None when they do not say. The game writes "Winner!"
    over the winner's banner: the opponent's at the top, the player's in the middle (a lost Training Camp match,
    LDPlayer 2026-12-06: "WINNeR!" at height 0.10, the player's name at 0.57). The win layout is inferred (no win recorded
    yet); a draw shows no Winner and stays None."""
    winners = [(y0 + y1) / 2 for text, _x0, y0, _x1, y1, *_ in words if "winner" in text.lower()]
    if len(winners) != 1:
        return None
    return "loss" if winners[0] < 0.4 else "win" if winners[0] < 0.8 else None


def trainer_battle(rgb):
    """Is the battle on the screen Training Camp's? Its opponent is "Trainer ..." of the clan "Royal Trainers" (LDPlayer
    2026-12-06). Both words, at the top left: a player may call themself Trainer."""
    h, w = rgb.shape[:2]
    top = rgb[:round(h * .075), :round(w * .6)]
    words = [text.strip().lower() for text, *_ in read_words(top.copy())]
    return any(t.startswith("trainer") for t in words) and any(t.startswith("royal trainers") for t in words)


def read_words(rgb):
    """[(text, x0, y0, x1, y1, conf)] frame fractions: PaddleOCR (the bot's reader), else utils.ocr_boxes."""
    import cv2
    h, w = rgb.shape[:2]
    small = cv2.resize(rgb, (w // 2, h // 2), interpolation=cv2.INTER_AREA) if w > 1300 else rgb
    try:
        import paddle_ocr
        if paddle_ocr.available():
            return [b for b in paddle_ocr.read(small) if b[5] > 0.4]
    except (ImportError, OSError, RuntimeError):
        pass
    import utils
    return [b for b in utils.ocr_boxes(small) if b[5] > 0.4]


class MatchLoop:
    """frames() -> (rgb, received monotonic, viewport or None) of the newest Live frame, or None
    words(rgb) -> OCR words;  tap(point) -> one tap at a frame fraction;  in_battle(rgb) -> bool
    battle_player: object with .enabled (switched on only while a battle runs)
    dry() -> True when taps must not be sent;  report(text) -> status line for the UI
    mark(point) -> draw a planned / sent tap on the Live picture
    verify_deck(rgb) -> the cards on the Decks page, ValueError when they are not the model's: no battle without it
    choose() -> None while the user decides, {"mode", "matches"} once they pressed Start, False when they cancelled:
                asked after the deck is verified, no battle without it
    ready() -> True once the model analyses the Live frames: no battle is started before (6.9.87: a battle started
               while CR-Bot was still loading began unseen, and a match whose opening was not seen is never played)"""

    def __init__(self, frames, words, tap, in_battle, battle_player, *, matches=1, dry=lambda: False,
                 report=lambda text: None, mark=lambda point, dry: None, clock=time.monotonic, sleep=time.sleep,
                 mode="training", deck_link=None, open_link=None, ready=lambda: True, restart_game=None,
                 verify_deck=None, choose=None, trainer_battle=None):
        self.frames, self.words, self.tap_point, self.in_battle = frames, words, tap, in_battle
        self.ready = ready
        self.verify_deck, self.choose = verify_deck, choose
        self.trainer_battle = trainer_battle
        self.joined = False                 # a battle that was already running when Start was pressed
        self.verified = ()                  # the model's cards, as read off the game's Decks page
        self.restart_game = restart_game
        self.restarts = 0                   # game restarts in a row
        self.results = []                   # one record per finished battle: battle, seconds, result
        self.player, self.matches, self.dry, self.report, self.mark = battle_player, matches, dry, report, mark
        self.clock, self.sleep = clock, sleep
        if mode not in ("training", "ladder"):
            raise ValueError(f"unknown auto play mode: {mode}")
        self.mode, self.deck_link, self.open_link = mode, deck_link, open_link
        self.stop_event = threading.Event()
        self.done = 0
        self.state = "idle"
        self.reason = ""
        self._thread = None

    # ------------------------------------------------------------------------------------------------ control
    def start(self):
        self.stop_event.clear()
        self._thread = threading.Thread(target=self.run, daemon=True, name="royale-autoplay")
        self._thread.start()

    def stop(self, reason="stopped"):
        self.reason = self.reason or reason
        self.stop_event.set()
        self.player.enabled = False

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------------------------------------ helpers
    def _look(self):
        sample = self.frames()
        if sample is None:
            return None, ()
        rgb = sample[0]
        return sample, (self.words(rgb) if not self.in_battle(rgb) else ())

    def _unverified(self):
        """A session that began dry was not verified: it does not turn into a real one."""
        return not self.joined and self.verify_deck is not None and not self.verified and self.state not in ("deck", "verify")

    def _press(self, point, what):
        dry = self.dry()
        if not dry and self._unverified():
            self.stop("the deck was not verified: press Start again")
            return
        self.mark(point, dry)
        if dry:
            self.report(f"DRY · would tap {what} at ({point[0]:.2f}, {point[1]:.2f})")
            return
        self.report(f"tap {what}")
        self.tap_point(point)

    def _say(self, state, text):
        self.state = state
        self.report(f"{self.done}/{self.matches} · {text}")

    # ------------------------------------------------------------------------------------------------ loop
    def _copy_deck(self):
        """Open the copy-deck link and confirm the game's Copy (then its OK). -> True when copied or dry."""
        self._say("deck", "putting the model's deck into the game")
        if self.dry():
            self.report(f"DRY · would open {self.deck_link}")
            return True
        self.open_link(self.deck_link)
        copied, start = False, self.clock()
        while not self.stop_event.is_set() and self.clock() - start < DECK_LIMIT:
            self.sleep(1.0)
            sample, words = self._look()
            if sample is None:
                continue
            button = find_word(words, "copy", "use deck", y_min=0.3)
            if not button and copied:
                button = find_word(words, "ok", "confirm", "yes", y_min=0.3)
            if button and risky(words, top=0.25):       # the lobby's Pass Royale banner may show above it
                self._refuse()
                return False
            if button:
                self._press(button, "Copy deck")
                copied = True
                continue
            if copied:
                return True
        if not copied:
            self.stop("the game's copy-deck window did not open: put the model's deck in the game by hand")
        return copied

    def _verify(self):
        """Open the Decks page and read the model's eight cards on it. -> True when they are there, or dry."""
        self._say("verify", "checking the eight cards in the game")
        if self.dry():
            self.report("DRY · would open the Decks page and check the eight cards")
            return True
        start, failed, why = self.clock(), 0, ""
        while not self.stop_event.is_set() and self.clock() - start < DECK_PAGE_LIMIT:
            self.sleep(1.2)
            sample, words = self._look()
            if sample is None:
                continue
            rgb, _received, viewport = sample
            if self.in_battle(rgb):
                self.stop("a battle is already running: finish it, then press Start again")
                return False
            if deck_page(words):
                try:
                    cards = tuple(self.verify_deck(rgb))
                except ValueError as error:
                    failed, why = failed + 1, str(error)
                    self.report(f"checking the deck · {why}")
                    if failed >= DECK_READS:
                        break
                    continue
                self.verified = cards
                self._say("verify", "deck verified: " + ", ".join(cards))
                height, width = rgb.shape[:2]
                x = viewport or (0, 0, width, height)
                # the open tab is the wide one, which moves the Battle tab right
                self._press(((x[0] + 0.59 * (x[2] - x[0])) / width, tab_button("battle", width, height, viewport)[1]),
                            "the Battle tab")
                return True
            if find_word(words, "battle", y_min=0.55, y_max=0.92) and not risky(words, top=0.3, bottom=0.7):
                self._press(tab_button("cards", rgb.shape[1], rgb.shape[0], viewport), "the Cards tab")
                continue
            if risky(words, top=0.25):
                self._refuse()
                return False
            ok = find_word(words, "ok", "continue", "close", y_min=0.5)
            if ok:
                self._press(ok, "OK")
        self.stop("the deck in the game is not verified, no battle was started: "
                  + (why or "its Decks page did not open"))
        return False

    def _ask(self):
        """Wait for the user's choice of match. -> True when they pressed Start."""
        self._say("choose", "deck ready · choose the match in Clash Farmer")
        while not self.stop_event.is_set():
            choice = self.choose()
            if choice is False:
                self.stop("cancelled")
                return False
            if choice is not None:
                if choice["mode"] not in ("training", "ladder") or not 1 <= choice["matches"] <= 50:
                    raise ValueError(f"unknown match choice: {choice}")
                self.mode, self.matches = choice["mode"], choice["matches"]
                return True
            self.sleep(0.3)
        return False

    def _running_battle(self):
        """A battle on the screen at Start that the model may play: Training Camp's. One against a player is the user's."""
        sample = self.frames()
        if self.stop_event.is_set() or self.dry() or sample is None or not self.in_battle(sample[0]):
            return False
        if self.trainer_battle is None:
            return False
        for _ in range(3):
            if self.trainer_battle(sample[0]):
                return True
            self.sleep(0.4)
            sample = self.frames() or sample
        return False

    def _play_joined(self):
        """Start pressed inside a Training Camp battle: it is played at once, and the deck is checked after it. A hand
        that is not the model's still stops the session (the model manager's check)."""
        self.joined = True
        self._say("battle", "battle · the model plays")
        self.player.enabled = not self.stop_event.is_set()
        start = seen = self.clock()
        while not self.stop_event.is_set():
            sample, now = self.frames(), self.clock()
            if sample is not None and self.in_battle(sample[0]):
                seen = now
            elif now - seen > BATTLE_END_S:
                break
            if now - start > BATTLE_LIMIT:
                self.stop("the battle did not end in time")
            self.sleep(0.5)
        self.player.enabled = self.joined = False
        self._say("result", "battle over")

    def run(self):
        unknown_since = away_since = finish_t = None
        battle_t = asked_t = None
        try:
            start = self.clock()
            while self.frames() is None and not self.stop_event.is_set():   # the emulator / game still starting
                if self.clock() - start > FIRST_FRAME_LIMIT:
                    self.stop("no Live picture from the device")
                    return
                self._say("waiting", "waiting for the game picture")
                self.sleep(1.0)
            start = self.clock()
            while self._running_battle():
                self._play_joined()
            if self.deck_link and not self.stop_event.is_set() and not self._copy_deck():
                return
            if self.verify_deck and not self.stop_event.is_set() and not self._verify():
                return
            start = self.clock()                # the model loads while the deck is put in and checked
            while not self.ready() and not self.stop_event.is_set():
                if self.clock() - start > READY_LIMIT:
                    self.stop("the model did not start")
                    return
                self._say("waiting", "the model is loading")
                self.sleep(0.3)
            if self.choose and not self.stop_event.is_set() and not self._ask():
                return
            while not self.stop_event.is_set():
                sample, words = self._look()
                now = self.clock()
                if sample is None:
                    self._say("waiting", "waiting for the Live picture")
                    self.sleep(STEP)
                    continue
                rgb, _received, viewport = sample
                if self._unverified() and not self.dry():
                    self.stop("the deck was not verified: press Start again")
                    break
                if self.in_battle(rgb):
                    unknown_since = asked_t = away_since = None
                    if battle_t is None:
                        battle_t = now
                        self.player.enabled = not self.stop_event.is_set()
                        self._say("battle", "battle · the model plays")
                    elif now - battle_t > BATTLE_LIMIT:
                        self.stop("the battle did not end in time")
                        break
                    self.sleep(0.5)
                    continue
                if battle_t is not None and (away_since is None or now - away_since < BATTLE_END_S):
                    away_since = away_since if away_since is not None else now
                    self.sleep(0.5)                            # the HUD gone for a moment: not yet the end
                    continue
                if battle_t is not None:                       # the battle just ended
                    self.results.append({"battle": self.done + 1, "seconds": round(away_since - battle_t, 1),
                                         "result": None})
                    battle_t = away_since = None
                    self.restarts = 0
                    self.player.enabled = False
                    self.done += 1
                    self._say("result", "battle over")
                    if self.done >= self.matches:
                        self.reason = f"done · {self.done} battles"
                        finish_t = now
                if self.results and self.results[-1]["result"] is None:
                    self.results[-1]["result"] = battle_result(words)
                if finish_t is not None:                       # the last battle: only its result is still read
                    if self.results[-1]["result"] is not None or now - finish_t > RESULT_WAIT_S:
                        break
                    self.sleep(STEP)
                    continue
                limit = MATCHMAKING_LIMIT if self.mode == "ladder" else BATTLE_START_LIMIT
                if asked_t is not None and now - asked_t > limit:
                    if self._recover("no battle started after the battle button"):
                        asked_t = unknown_since = None
                        continue
                    self.stop("no battle started after the battle button")
                    break
                step = self._navigate(words, rgb.shape[1], rgb.shape[0], viewport)
                if step:
                    unknown_since = None
                    if step == "battle asked":
                        asked_t = asked_t or now
                        # ready to play before the battle shows: a play still needs the battle's own hand and clock
                        self.player.enabled = not self.stop_event.is_set() and not self._unverified()
                elif unknown_since is None:
                    unknown_since = now
                elif now - unknown_since > UNKNOWN_LIMIT:
                    if self._recover("an unknown screen"):
                        unknown_since = None
                        continue
                    self.stop("an unknown screen: open the lobby (Battle tab) and press Start again")
                    break
                self.sleep(STEP * (3 if self.dry() else 1))
        finally:
            self.player.enabled = False
            self.state = "stopped"
            stats = self.stats()
            self.report(f"{self.done}/{self.matches} · {self.reason or 'stopped'} · W {stats['wins']} / L "
                        f"{stats['losses']}")

    def stats(self):
        """The session so far: battles, wins, losses, unknown results, game restarts."""
        counts = {"win": 0, "loss": 0, None: 0}
        for record in self.results:
            counts[record["result"]] += 1
        return {"battles": len(self.results), "wins": counts["win"], "losses": counts["loss"],
                "unknown": counts[None], "restarts": self.restarts}

    def _recover(self, why):
        """Bounded recovery: the game is closed and opened again, at most MAX_GAME_RESTARTS times in a row (never in a
        dry run, never without a device that can do it). -> True when the game was restarted."""
        if self.restart_game is None or self.dry() or self.restarts >= MAX_GAME_RESTARTS:
            return False
        self.restarts += 1
        self.player.enabled = False
        self.report(f"{self.done}/{self.matches} · {why} · restarting the game ({self.restarts}/{MAX_GAME_RESTARTS})")
        try:
            self.restart_game()
        except (OSError, RuntimeError, ValueError) as error:
            self.stop(f"{why}; the game could not be restarted: {error}"[:200])
            return False
        return True

    def _refuse(self):
        self.stop("a popup with gems / buy / offer words: not touched")
        return "stopped"

    def _navigate(self, words, width, height, viewport):
        """One step through the menus. -> what was done, or None for a screen it does not know."""
        if find_word(words, "cancel", y_min=0.3):           # matchmaking: wait (never Cancel)
            self._say("search", "looking for an opponent")
            return "battle asked"
        if any("training match" in text.lower() for text, *_ in words):     # "Do you want to start a training match?"
            # the lobby's Battle button shows behind it, so it is recognised before the lobby
            buttons = [row for row in words if len(row[0].strip()) <= 3]            # not the "Note:" above "No"
            answer = find_word(buttons, *(("ok", "yes") if self.mode == "training" else ("no",)), y_min=0.4, y_max=0.8)
            if answer is None or risky(words, top=0.3, bottom=0.7):
                return None
            self._say("camp", "Training Camp · its question")
            self._press(answer, "OK" if self.mode == "training" else "No")
            return "battle asked" if self.mode == "training" else "menu"
        over = find_word(words, "ok", y_min=0.5) if any("winner" in text.lower() for text, *_ in words) else None
        if over and not risky(words):                       # before the menus: the opponent's name says "Trainer"
            self._say("result", "result · OK")
            self._press(over, "OK")
            return "ok"
        if find_word(words, "choose") and find_word(words, "reward", "rewards"):
            self._say("result", "a reward to choose · the first one")
            self._press((0.3, 0.5), "the first reward")
            return "ok"
        claim = find_word(words, "claim", "collect", y_min=0.4)
        if claim and not risky(words):
            self._press(claim, "Claim")
            return "ok"
        menu_open = sum(1 for n in MENU_WORDS if find_word(words, n)) >= 2
        camp = find_word(words, "training camp", y_max=0.9)
        if menu_open and self.mode == "ladder":              # a menu left open: its button closes it
            self._press(menu_button(width, height, viewport), "the menu button (close)")
            return "menu"
        if menu_open and camp:
            self._say("menu", "menu open · Training Camp")
            self._press(camp, "Training Camp")
            return "menu"
        if menu_open:                                      # the menu without Training Camp: close it, never guess
            self._say("menu", "Training Camp not in the menu · closing it")
            self._press(menu_button(width, height, viewport), "the menu button")
            return "menu"
        if find_word(words, "training camp", "training", y_max=0.4) or find_word(words, "trainer", y_max=0.6):
            go = find_word(words, "battle", "play", "start", "fight", "ok", "yes", y_min=0.3)
            if go and risky(words):
                return self._refuse()
            if go:
                self._say("camp", "Training Camp · its battle button")
                self._press(go, "Training Camp battle")
                return "battle asked"
        lobby = find_word(words, "battle", y_min=0.55, y_max=0.92)
        if lobby and self.mode == "ladder":
            self._say("lobby", "lobby · Battle (ladder)")
            self._press(lobby, "Battle")
            return "battle asked"
        if lobby:
            self._say("lobby", "lobby · opening the menu")
            self._press(menu_button(width, height, viewport), "the menu (top right)")
            return "lobby"
        if find_word(words, "shop", "cards", "collection", "clan", "events", "social", y_min=0.88):
            self._say("lobby", "another lobby tab · back to Battle")    # never anything on the Shop page
            self._press(tab_button("battle", width, height, viewport), "the Battle tab")
            return "lobby"
        ok = find_word(words, "ok", "continue", "tap to continue", "close", y_min=0.5)
        if ok and risky(words):
            return self._refuse()
        if ok:
            self._say("result", "result / popup · OK")
            self._press(ok, "OK")
            return "ok"
        if any(text.lower().startswith("you got") for text, *_ in words):
            self._press((0.5, 0.85), "continue")
            return "ok"
        return None
