"""A new explicit confirmation is required for every single friendly battle."""
from dataclasses import dataclass
from .session_limits import Limits,ALL_FIELDS
from .emote_weights import clean_emote_slot_weights


# Scheduled AFK breaks: allowed minutes (inclusive). Same ranges in desktop-ui/src/lib/prefs.ts.
AFK_PLAY_MINUTES=(15,720)
AFK_BREAK_MINUTES=(5,180)


def customer_bundle():
    """True in a customer copy (its bundle needs the access service); the owner's local copy and source runs are not."""
    import json
    from .install_config import ROOT
    manifest=ROOT/'bundle-manifest.json'
    try:return manifest.is_file() and json.loads(manifest.read_text(encoding='utf-8')).get('access_mode')=='server'
    except (OSError,ValueError):return True          # unreadable: treat as a customer copy (refuse)

def running_on_macos():
    """True on a Mac (a function, so tests can patch it)."""
    from .platform_os import IS_MACOS
    return IS_MACOS

@dataclass
class SessionRequest(Limits):
    mode: str='friendly'
    games: int|None=None
    manual_friendly_confirmed: bool=False
    deck_id: str|None=None          # the catalog deck confirmed in Setup (LarryZero's deck); 'any': the game's (mirror)
    drag_cards: bool=False
    friendly_emotes: bool=False
    emote_max_per_battle: int|None=None
    emote_slot_odds: str='default'
    # Relative chance of each of the 8 equipped emote slots (8 ints 0..100); None: uniform, as before.
    emote_slot_weights: list|None=None
    lobby_visits: bool=False
    play_again: bool=False
    # Streamer Mode reaction style for friendly emotes: 'standard' (as before) or 'hype'. Same safety gates either way.
    emote_style: str='standard'
    input_mode: str='adb'
    observer_mode: str='memory'
    target_mode: str='mumu'
    record_only: bool=False
    # The exact Evo/Hero setup the battle must hold ([card id, slot] x 8; the J-105 showcase). None: any slots.
    deck_slots: list|None=None
    # Scheduled AFK breaks (opt-in; automatic sessions only): after this many minutes of play, wait this many minutes
    # between two matches, sending no input. Both None: no breaks (as before).
    afk_play_minutes: int|None=None
    afk_break_minutes: int|None=None

    def validate(self):
        if type(self.record_only) is not bool:raise ValueError('Record-only mode must be on or off.')
        if type(self.drag_cards) is not bool or type(self.friendly_emotes) is not bool:raise ValueError('Card previews and friendly gestures must be on or off.')
        if type(self.emote_style) is not str or self.emote_style not in ('standard','hype'):raise ValueError('Reaction style must be standard or hype.')
        if self.emote_max_per_battle is not None and (type(self.emote_max_per_battle) is not int or self.emote_max_per_battle not in (2,4,8,12)):
            raise ValueError('Most emotes per battle must be default, 2, 4, 8, or 12.')
        if type(self.emote_slot_odds) is not str or self.emote_slot_odds not in ('less','default','more'):
            raise ValueError('Own-emote frequency must be less, default, or more.')
        self.emote_slot_weights=clean_emote_slot_weights(self.emote_slot_weights)
        if type(self.lobby_visits) is not bool or type(self.play_again) is not bool:raise ValueError('Between-match options must be on or off.')
        if self.target_mode not in ('pc','mumu'):raise ValueError('Target mode must be Official PC or MuMu emulator.')
        if self.input_mode not in ('adb','mouse','window'):raise ValueError('Input method must be Windows mouse, Cursor-free or ADB.')
        if self.observer_mode not in ('memory','vision_shadow','vision'):raise ValueError('Observer method must be Root memory, Vision shadow, or Screen vision.')
        if self.target_mode=='pc' and self.input_mode!='mouse':
            raise ValueError('Official PC mode uses Windows mouse directly (no ADB).')
        if self.record_only:
            if self.mode!='friendly':
                from .session_limits import MODES
                if self.mode not in MODES.values():raise ValueError('Choose a supported mode.')
        elif self.mode=='friendly':
            if self.lobby_visits or self.play_again:raise ValueError('Between-match actions apply only to automatic sessions.')
            if self.manual_friendly_confirmed is not True:raise ValueError('Confirm that you started or accepted this friendly battle yourself.')
            if any(getattr(self,k) is not None for k in ALL_FIELDS) or self.reenter_challenges or self.until_stopped is not False:
                raise ValueError('Friendly battles require a new manual invitation and confirmation for each battle.')
        else:
            super().validate()
        self.validate_afk_break()
        if self.deck_id=='any':
            # Auto-detect deck, Mirror and other given-deck modes: LarryZero plays the eight cards (and Evo/Hero slots)
            # that game memory shows when the battle starts. Game memory only, never screen vision; Windows MuMu only.
            if self.target_mode!='mumu' or self.observer_mode!='memory':raise ValueError('Mirror / any deck needs MuMu with the game-memory observer.')
            if running_on_macos():raise ValueError('Auto-detect / any deck needs Windows: on a Mac, choose and confirm a deck.')
            if customer_bundle():raise ValueError('Mirror / random decks are not in this version yet.')   # owner's copy only
        elif self.deck_id is not None:
            from .deck_catalog import DECK_CATALOG
            if self.deck_id not in DECK_CATALOG:raise ValueError('Choose one of the trained decks in Setup.')
        if self.deck_slots is not None:
            from .deck_catalog import DECK_CATALOG,playability
            pairs=self.deck_slots
            if (self.deck_id in (None,'any') or not isinstance(pairs,(list,tuple)) or len(pairs)!=8
                    or any(not isinstance(p,(list,tuple)) or len(p)!=2 or any(type(v) is not int for v in p) or p[1] not in (0,1,2) for p in pairs)
                    or {p[0] for p in pairs}!=set(DECK_CATALOG[self.deck_id][2]) or playability([p[0] for p in pairs],[p[1] for p in pairs])):
                raise ValueError('The deck setup to check is invalid. Choose the deck again in Setup.')
        return self

    def validate_afk_break(self):
        """Scheduled AFK breaks: both whole minutes in range, or both None. Friendly battles and record-only sessions
        never take breaks, so their values are dropped (they play one battle, or the person plays)."""
        play,rest=self.afk_play_minutes,self.afk_break_minutes
        if play is None and rest is None:return
        if self.record_only or self.mode=='friendly':
            self.afk_play_minutes=self.afk_break_minutes=None;return
        if type(play) is not int or not AFK_PLAY_MINUTES[0]<=play<=AFK_PLAY_MINUTES[1]:
            raise ValueError(f'AFK play time must be a whole number of minutes from {AFK_PLAY_MINUTES[0]} to {AFK_PLAY_MINUTES[1]}.')
        if type(rest) is not int or not AFK_BREAK_MINUTES[0]<=rest<=AFK_BREAK_MINUTES[1]:
            raise ValueError(f'AFK break time must be a whole number of minutes from {AFK_BREAK_MINUTES[0]} to {AFK_BREAK_MINUTES[1]}.')
