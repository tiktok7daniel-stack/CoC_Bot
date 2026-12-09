"""Pinned deck adapter for read-only official-client observations.

Measured fields: own hand/queue/elixir/evolution progress; live entity identities,
coordinates and HP; manager tick; common combat states/deployment countdown;
world finalization. The combat observer supplies target references and attack/
load timers. Projectiles, effects, buffs and visibility parity remain incomplete.
Goblinstein and Hero Ice Wizard ability readiness is
validated for this pinned build; other champion types are unsupported. Enemy elixir is an
estimate from observed troop spawns, never read from the enemy player structure.
This is an experimental observation adapter, not simulator-state equivalence.
"""
import json
import re
from pathlib import Path
import time
import numpy as np
from .memory_observe import decode
from .monk import unsafe_tiles
from .abilities import decode_abilities,CHAMPIONS,CHAMPION_FORMS
from .combat_fields import charge_flag_set,decode_common,decode_status,decode_targeting
from .game_build import build_offsets,field_verified,layout
from .tower_types import KING_TOWERS,ARENA_TOWERS

# Every deck card of the game data (live_client/tools/extract_cards.py): id -> (row name, cost,
# evolution need), the level offset of the client's slot word, the kind. The first two decks were
# validated live on earlier builds; the 20 catalog decks are the decks LarryZero trained on.
from .data_files import data_path
from .schema_tables import (
    BASE_SCHEMA,
    S90_BK_SCHEMA,
    cards_data,
    enemy_view_data,
    extra_characters,
    normalize_schema,
    overlay as schema_overlay,
    resolve_schema,
)
_CARD_DATA=json.loads(data_path('cards-16.635.8.json').read_text(encoding='utf-8'))['cards']
CARDS={int(k):(v['name'],v['cost'],v['evo_need']) for k,v in _CARD_DATA.items()}
CARD_KIND={int(k):v['kind'] for k,v in _CARD_DATA.items()}
CHAMPION_CARDS=frozenset(int(k) for k,v in _CARD_DATA.items() if v['rarity']=='Champion')
_CARD_MAPS_CACHE={}


def _card_maps(schema=None):
    norm=normalize_schema(schema)
    if norm==BASE_SCHEMA:
        return CARDS,CARD_KIND,CHAMPION_CARDS,RELATIVE_LEVEL
    cached=_CARD_MAPS_CACHE.get(norm)
    if cached is None:
        raw=cards_data(norm)
        cached=(
            {int(k):(v['name'],v['cost'],v['evo_need']) for k,v in raw.items()},
            {int(k):v['kind'] for k,v in raw.items()},
            frozenset(int(k) for k,v in raw.items() if v['rarity']=='Champion'),
            {int(k):v['relative_level'] for k,v in raw.items()},
        )
        _CARD_MAPS_CACHE[norm]=cached
    return cached
from .deck_catalog import DECK_CATALOG
DECKS={
    'goblinstein':frozenset((26000001,26000099,26000010,27000004,28000010,26000030,28000015,28000009)),
    **{key:frozenset(ids) for key,(_,_,ids,_) in DECK_CATALOG.items()},
}
DECK_SLOTS={key:dict(zip(ids,slots)) for key,(_,_,ids,slots) in DECK_CATALOG.items()}
ENEMY_COST={k:v[1] for k,v in CARDS.items()}
RELATIVE_LEVEL={int(k):v['relative_level'] for k,v in _CARD_DATA.items()}
MAX_ENTITY_LEVEL=18
# G-515: a tower whose HP reading falls from more than this above to a level-sized number (1..MAX_ENTITY_LEVEL) in one
# read is a misread (the King Tower's level read as its HP), not damage: the last good reading is kept.
TOWER_HP_MISREAD_DROP=1500
MAX_MINI_PEKKA_HERO_LEVEL=16+5
OVERHEAL_PERCENT={'Witch_EV1':173,'Pekka_EV1':150,'Bat_EV1':200}
# These two non-damageable visual bodies have base Hitpoints=999999 in
# 16.635.8. Level scaling legitimately exceeds the ordinary one-million guard
# (3,719,996 observed at level 15). Six million covers the supported levels
# through 18; retain the normal cap for the real Tombstone/monster/skeletons.
HIGH_HP_VISUALS=frozenset(('TombstoneHero_visual_dummy','TombstoneHero_broken_visual_dummy'))
SUSPICIOUS_BUSHES=frozenset(('SuspiciousBush','SuspiciousBush_Crazy1','SuspiciousBush_Crazy2','SuspiciousBush_Crazy3'))
ROYAL_GHOST_INVIS_BUFFS={
    'Ghost':'Invisibility',
    'Ghost_EV1':'Ghost_EV1_Invisibility',
    'Ghost_EV1_Clone':'Invisibility',
    'Ghost_EV1_Summon_Left':'Ghost_EV1_Summon_Invisibility',
    'Ghost_EV1_Summon_Right':'Ghost_EV1_Summon_Invisibility',
}
ROYAL_GHOST_START_VISIBLE=frozenset(('Ghost_EV1_Summon_Left','Ghost_EV1_Summon_Right'))
ROYAL_GHOST_DEFAULT_HIT_SPEED=1800
ROYAL_GHOST_RECLOAK_TICKS=40
ROYAL_GHOST_INVIS_REMAINING_MS=99500
# G-834: ArcherQueen Cloak ability (character_abilities.json ArcherQueenRapid: CastTime=933 ms ~19 ticks
# in state==10, BuffTime=3500 ms = 70 ticks; character_buffs.json ArcherQueenRapid: Invisible=true,
# HitSpeedMultiplier=280, SpeedMultiplier=-25 -> speed_percent=75). Emulated from state==10 on x86_64.
ARCHER_QUEEN_NAMES=frozenset(('ArcherQueen','ArcherQueen_EV1'))
ARCHER_QUEEN_CAST_TICKS=19
ARCHER_QUEEN_CLOAK_TICKS=70
ARCHER_QUEEN_CLOAK_SPEED_PERCENT=75
ARCHER_QUEEN_CLOAK_HIT_SPEED_PERCENT=280
# P0 OTA entity aliases: Supercell activated Evo Archer Queen (ArcherQueen_EV1 + ArcherQueen_EV1_Ranger)
# live before the model vocabulary/classic tables include them. Map onto their trained counterparts so
# Encoder.known_entities() exposes them to the AI instead of dropping them as unknown_entity_skipped.
LIVE_ENTITY_ALIASES={
    'ArcherQueen_EV1':'ArcherQueen',
    'ArcherQueen_EV1_Ranger':'Archer',
}
CURSE_AREAS=frozenset(('GoblinCurse','GoblinCurseBase'))   # G-711: the areas whose reach curses enemy units


# The Hero/Champion ability button sits over the bottom-right arena corner (screen ~900-1060 x 1375-1530, with its
# cost badge): rows 0-2, columns 16-17 in the player's frame. While an own Hero/Champion is on the field a card
# tapped there presses the button instead ("Ability not available" once it is used) and is never played, so the
# policy kept choosing it (ticket 2026-12-02). Those tiles stay closed while the button can be shown.
ABILITY_BUTTON_TILES=np.array([row*18+col for row in range(3) for col in (16,17)])
# Every own unit with an ability cost in the bundled 16.635.8 game data, not only the heroes whose button is pressed:
# the button shows for those too, even when its controller is not read.
ABILITY_CARRIERS=(frozenset(CHAMPIONS)|frozenset(f for forms in CHAMPION_FORMS.values() for f in forms)|frozenset((
    'ArcherQueen_Chess','BarbLogBarbarianHero',
    'MegaMonk','SuperHogRider_Terry','TombstoneHero_Monster_Passive')))
UNMODELLED_WATCH=re.compile(r'Bomb|Barrel|Siege|Hero|Zap_EV1',re.I)   # hero abilities too: one raw row per name, to calibrate them
# G-813: the evolved Zap's three area objects (crforge Zap_EV1 -> DummyZap_EV1_Visual at +1 tick -> the second pulse
# Zap_EV1_SpawnAOE_medium at +29 ticks). Live 172612006 captures (x86_64 0x1cabf58 and arm64-v8a 0x1be2ab0, both
# seats) confirmed all three carry the evolved card GlobalID 13000085 at entity_card_word (words[50]), not base Zap
# 28000008. Kept in TABLE_CALIBRATED_AREAS / UNMODELLED_WATCH so any future build layout shift degrades safely.
EVO_ZAP_AREAS=frozenset(('Zap_EV1','DummyZap_EV1_Visual','Zap_EV1_SpawnAOE_medium'))
TABLE_CALIBRATED_AREAS=frozenset(('GoblinCurseBase','BarbarianKing_Pull_AeO','BarbarianKing_Damage_AeO'))|EVO_ZAP_AREAS


ONE_ENTITY_PER_CAST=frozenset()   # spells collapsed to one row per cast (ArrowsSpell is emitted in full, matching training)
# Our own spell projectiles' aim (G-280), measured in crforge on 2026-11-27 (plays at four tiles, both seats' frames):
# the aim is the played tile's centre, plus this many units forward (away from our king) for a rolling stage.
# crforge scatters each Arrows arrow round the centre; each own Arrows row here gets the cast's centre.
OWN_AIM_FORWARD={'FireballSpell':0,'ArrowsSpell':0,'RocketSpell':0,'GoblinBarrelSpell':0,'GoblinBarrelSpell_EV1':0,
                 'SnowballSpell':0,'SnowballSpell_EV1':0,'LogProjectile':0,'BarbLogProjectile':0,
                 'BarbLogHeroProjectile':0,'LogProjectileRolling':10100,'BarbLogProjectileRolling':4500,
                 'BarbLogHeroProjectileRolling':4500,'SnowballSpell_EV1_Rolling':4000}
OWN_AIM_CARDS=frozenset({28000000,28000001,28000003,28000004,28000011,28000015,28000017})
OWN_AIM_WINDOW=240   # ticks from the play to the last of its stages appearing (a Log's roll starts about 1 s after it)
# G-828: Log and BarbLog (incl. Hero BarbLog) are SpellAsDeploy=true spells whose touchdown (x, y) is immediately
# shown in enemy_play_history (crforge LadderEnv never masks their aim_x/aim_y to -1).
ENEMY_ROLLING_AIM={
    'LogProjectile':('Log',0),'LogProjectileRolling':('Log',10100),
    'BarbLogProjectile':('BarbLog',0),'BarbLogProjectileRolling':('BarbLog',4500),
    'BarbLogHeroProjectile':('BarbLog',0),'BarbLogHeroProjectileRolling':('BarbLog',4500),
}
REROLL_AIM_FORWARD={'BarbLogHeroProjectileReRolling':3000}   # hero ability reroll: no card play, starts at current y
ENEMY_ROLLING_X_TOL=500   # rolling logs travel strictly vertically (dx=0); slack for rounding/jitter


def match_deck(card_ids,slot_forms=None):
    # Custom entries may be added or renumbered while the desktop worker is running. With the slot words read
    # (0 base, 1 Evo slot, 2 Hero slot) the deck whose Evo/Hero slots match too wins: an own deck may hold a
    # trained deck's eight cards with other slots. Without them, or when no slots match, the eight cards decide.
    card_ids=list(card_ids);ids=frozenset(card_ids)
    found=[key for key,cards in DECKS.items() if not key.startswith('custom-') and ids==cards]
    found+=[key for key,row in DECK_CATALOG.items() if key.startswith('custom-') and ids==frozenset(row[2])]
    if slot_forms is not None and len(found)>1:
        from .deck_catalog import form_key
        seen=form_key(card_ids,list(slot_forms))
        exact=[key for key in found if key in DECK_CATALOG and form_key(DECK_CATALOG[key][2],DECK_CATALOG[key][3])==seen]
        # A sweep variant describes the observed forms; ordinary play still uses the
        # trained policy identity for those eight cards. Keep exact personal presets.
        if exact:
            if exact[0].startswith('meta-'):
                bundled = next((k for k in found if k.startswith('deck-')), None)
                if bundled:
                    return next((k for k in exact if k.startswith('custom-')), bundled)
            return exact[0]
    # Preserve the pre-sweep identity when observed forms do not match any catalog setup.
    return next((k for k in found if k.startswith('deck-') or
                 (k.startswith('meta-') and len(k) == 7 and k[5:].isdigit())), found[0] if found else None)


_MODEL_NAMES={}


def model_knows(name,schema=None):
    """Whether the active schema's model vocabulary has a row named ``name``. Without the bundled metadata every
    name counts as known: the checks stay as strict as before."""
    norm=normalize_schema(schema)
    if norm not in _MODEL_NAMES:
        try:
            if norm==S90_BK_SCHEMA:
                ov=schema_overlay(norm)
                _MODEL_NAMES[norm]=frozenset(ov['vocabulary']['names']) if ov is not None else None
            else:
                from .model_source import bundled_metadata
                _MODEL_NAMES[norm]=frozenset(bundled_metadata()['vocabulary']['names'])
        except Exception:
            _MODEL_NAMES[norm]=None
    names=_MODEL_NAMES[norm]
    return names is None or name in names


def parse_snapshot(snapshot,own=1,allowed_card_levels=(11,),allow_any_deck=False,schema=None):
    norm_schema=normalize_schema(schema)
    cards,_card_kind,champion_cards,relative_level=_card_maps(norm_schema)
    version=snapshot.get('game_version',160635010)
    explicit_abi=snapshot.get('abi')
    abi=explicit_abi or 'x86_64'
    layout(version,abi=abi)
    offs=build_offsets(version,abi)   # unknown version or an unverified ABI (arm64 before calibration) fails closed here
    worlds=[r for r in snapshot['rows'] if r.get('kind')=='world']
    states=[r for r in snapshot['rows'] if r.get('kind')=='state']
    if len(worlds)!=1 or len(states)!=1:raise ValueError('Ambiguous world/state')
    w,st=worlds[0],states[0]
    if w['own']!=own:raise ValueError('Player orientation changed')
    if st['tick']!=st['tick_after']:raise ValueError('Snapshot crossed simulation tick')
    tick=st['tick']
    if not 0<=tick<=12000:raise ValueError('Unsupported battle duration')
    if w['finalized_candidate'] not in (0,1):raise ValueError('Invalid finalization flag')
    deck=w.get('deck',[]);hand=w.get('hand_slots',[]);queue=w.get('queue_slots',[])
    if len(deck)!=8 or any(not c for c in deck):
        readable=sum(1 for c in deck if c)
        detail=f' ({readable}/8 cards)' if deck else ''
        raise ValueError('Deck not calibrated'+detail)
    unknown_ids=[c['card_id'] for c in deck if c['card_id'] not in cards]
    if unknown_ids:raise ValueError(f'Deck not calibrated (unknown card {unknown_ids[0]})')
    if len({c['card_id'] for c in deck})!=8:raise ValueError('Repeated/invalid deck')
    deck_name=match_deck([c['card_id'] for c in deck],[c['slot_words'][1] for c in deck])
    if deck_name is None:
        if not allow_any_deck:raise ValueError('Unsupported eight-card combination')
        deck_name='custom'
    if len(hand)!=4 or len(set(hand))!=4 or any(not 0<=c<8 for c in hand):raise ValueError('Hand transitioning')
    if len(queue) not in (2,3,4) or len(set(hand+queue))!=len(hand+queue) or any(not 0<=i<8 for i in queue):raise ValueError('Queue transitioning')
    missing=set(range(8))-set(hand+queue)
    # Champions and hero-slot cards leave the cycle while their unit lives (up to two at once).
    if missing and (len(missing)>2 or any(deck[i]['card_id'] not in champion_cards and deck[i]['slot_words'][1]!=2 for i in missing)):raise ValueError('Unknown card missing from cycle')
    elixir=w['elixir_raw_candidate']
    if not 0<=elixir<=100000:raise ValueError('Invalid elixir')
    progress=w.get('evolution_progress',[])
    if len(progress)!=8:raise ValueError('Missing evolution progress')
    levels=[]
    for i,c in enumerate(deck):
        level=c['slot_words'][0]+relative_level[c['card_id']]
        if level not in allowed_card_levels:raise ValueError(f'Card level {level} outside this mode profile')
        levels.append(level)
        if not 0<=progress[i]<=cards[c['card_id']][2]:raise ValueError('Invalid evolution progress')
        if c['slot_words'][1] not in (0,1,2):raise ValueError('Unknown card slot form')
        # Hero slots: validated live for Ice Wizard; the other heroes of the 20 decks read the same slot word.
    level_w=offs['entity_level_word']
    flags0_w=offs['entity_flags0_word']
    flags1_w=offs['entity_flags1_word']
    state_w=offs['entity_state_word']
    deflectors=[]
    entities=[];unknown_dropped=[];projectiles=[];bombs=[];ability_flights=[];ignored=[];ignored_samples={};ids=set();managers=set()
    candidates=[r for r in snapshot['rows'] if r.get('candidate')]
    row_by_address={}
    for r in candidates:
        row_by_address.setdefault(r['address'],r)
        if r.get('manager_vector_count')!=len(candidates):raise ValueError('Object vector changed during read')
        if r.get('membership_matches')!=1:raise ValueError('Object vector identity changed')
        managers.add(r['manager_address'])
        if 'hp' not in r:
            from .projectiles import decode as decode_projectile
            from .projectiles import decode_bomb,decode_ability_marker
            mark=decode_ability_marker(r,version,abi,schema=norm_schema)
            if mark is not None:ability_flights.append(mark)   # a mark only: the row is still decoded below as before
            bomb=decode_bomb(r,version,tick,abi)
            if bomb is not None:
                if bomb['object_id'] in ids:raise ValueError('Repeated bomb identity')
                ids.add(bomb['object_id']);bombs.append(bomb);continue
            from .projectiles import decode_ability_flight
            shot=decode_ability_flight(r,version,abi)
            if shot is not None:ability_flights.append(shot)   # mark only; siege projectiles still decode below
            try:projectile=decode_projectile(r,version,tick,abi,verified_abi=explicit_abi,schema=norm_schema)
            except ValueError:
                # Table-calibrated area effects not yet confirmed on a live capture: if a read does not match the
                # calibrated layout, leave the row ignored rather than fail the snapshot.
                if r.get('data_name_candidate') not in TABLE_CALIBRATED_AREAS:raise
                projectile=None
            if projectile is not None:
                if projectile['object_id'] in ids:raise ValueError('Repeated projectile identity')
                ids.add(projectile['object_id'])
                if projectile['name']=='Deflect':deflectors.append(projectile)
                else:projectiles.append(projectile)
                continue
            name=r.get('data_name_candidate','unnamed non-health object');ignored.append(name)
            # Bombs and barrels that no decoder models yet: keep one raw row each, so the layout can be calibrated
            # from a real match instead of guessed (see UNMODELLED_WATCH).
            if UNMODELLED_WATCH.search(name) and name not in ignored_samples:
                ignored_samples[name]=dict(name=name,vtable_offset=r.get('vtable_offset'),words=list(r.get('words',[]))[:64],
                                           data_words=list(r.get('data_words',[]))[:32],tick=tick)
            continue
        e=decode(r,version=version,abi=abi)
        if e['object_id'] in ids:raise ValueError('Repeated object identity')
        ids.add(e['object_id'])
        try:
            # These evolutions can heal beyond base maximum HP in this game build.
            absolute_hp_cap=6000000 if e['name'] in HIGH_HP_VISUALS else 1000000
            # Lethal damage can leave signed negative current HP in the manager
            # for a death frame (Golem -217/8180 captured on 160635013). Never
            # encode or clamp that frame: retry a read after the object is removed.
            if 0<r['max_hp']<=absolute_hp_cap and r['hp']<0:
                raise ValueError('Entity health transitioning')
            hp_cap=r['max_hp']*OVERHEAL_PERCENT.get(e['name'],100)//100
            if not (0<=r['max_hp']<=absolute_hp_cap and 0<=r['hp']<=min(hp_cap,absolute_hp_cap)):
                raise ValueError(f'Invalid HP for {e["name"]}')
            # Entity level word (+0x120 on 16063501x, +0x148 on 172612006) is the absolute zero-based level.
            # Breakfast Boost can add five levels to a level 16 Hero Mini P.E.K.K.A.
            max_level=MAX_MINI_PEKKA_HERO_LEVEL if e['name']=='MiniPekkaHero' else MAX_ENTITY_LEVEL
            if len(r['words'])<=level_w or not 0<=r['words'][level_w]<max_level:
                raise ValueError(f'Invalid entity level for {e["name"]}')
            e.update(hp=r['hp'],max_hp=r['max_hp'],shield=max(0,r.get('shield',0)),
                     shield_max=max(0,r.get('max_shield',0) or 0),level=r['words'][level_w]+1)
            if e['name']=='ValkyrieHero' and field_verified(version,abi,'valk_whirlwind') and len(r['words'])>flags0_w and (r['words'][flags0_w]&1024):
                e['valk_whirlwind']=True
            if charge_flag_set(r,e['name'],version,explicit_abi,flags0_w):
                # CHARGING game tag (16.635.8 game_tags.json index 3): raw flags0 & 8 -> schema F_CHARGED = 2048.
                # Verified per build/ABI in combat_fields.CHARGE_FLAG_BITS; unknown builds never set it.
                e['charged']=True
            if version in (160635013,172612006) and e['name']=='Monk' and field_verified(version,abi,'monk_deflect') and len(r['words'])>flags1_w:
                # Deflect.GameTagsWhileAbilityActive: AVOIDANCE_AS_OBSTACLE (53)
                # and NO_MOVE_ALLOW_ATTRACT (57). Both mark the active carrier.
                active_tags=(1 << (53-32)) | (1 << (57-32))
                e['deflecting']=e['hp']>0 and r['words'][flags1_w] & active_tags == active_tags
            if version in (160635013,172612006) and e['name']=='BowlerHero' and field_verified(version,abi,'bowler_hero'):
                words=r['words']
                # Calibrated on live 160635013 (7c8aca14/game-0012, 3/3 abilities + 3/3 non-abilities)
                # against 16.635.8 game_tags.json: state 10 (CASTING), flags1 bits 17/18
                # (ABILITY_CASTED/CASTING_ABILITY), bit 29 (IGNORE_RANGE_EXTENSION_TO_KEEP_TARGET,
                # unique to BowlerHero_ability_buff), flags0 bit 10 (NO_ATTACK during 2300 ms wind-up).
                if (len(words)>state_w and words[state_w]==10) or (len(words)>flags1_w and (words[flags1_w]&0x60000)):
                    e['bowler_casting']=True
                if len(words)>flags1_w and (words[flags1_w]&0x20000000):
                    e['bowler_ability_buff']=True
                if len(words)>flags0_w and (words[flags0_w]&0x400):
                    e['bowler_no_attack']=True
            e.update(decode_common(r,version,abi,verified_abi=explicit_abi))
        except ValueError:
            # A unit a new game update added (no row in the model's vocabulary): its row is left out, never a stop.
            # Every unit the model knows is checked exactly as before.
            if model_knows(e['name'],schema=norm_schema):raise
            unknown_dropped.append(dict(name=e['name'],owner=e['owner']));continue
        entities.append(e)
    by_address={e['address']:e for e in entities}
    for e in entities:
        try:e.update(decode_targeting(row_by_address[e['address']],by_address,version,abi))
        except ValueError:
            if model_knows(e['name'],schema=norm_schema):raise   # an unknown unit keeps no target (the encoder leaves it out anyway)
    if len(managers)!=1:raise ValueError('Mixed object worlds')
    kings=[e for e in entities if e['name'] in KING_TOWERS]
    if not w['finalized_candidate'] and (len(kings)!=2 or {e['owner'] for e in kings}!={0,1}):raise ValueError('Battle towers not ready')
    queues=[r for r in snapshot['rows'] if r.get('kind')=='deployment_queue']
    if len(queues)>1 or (queues and queues[0]['tick']!=tick):raise ValueError('Deployment queue crossed simulation tick')
    return dict(pid=snapshot['pid'],game_version=version,abi=abi,captured_ns=snapshot['started_ns'],ended_ns=snapshot['ended_ns'],
                state_address=st['address'],world_address=w['address'],tick=tick,own=own,
                finalized=bool(w['finalized_candidate']),deck_name=deck_name,deck=deck,deck_levels=levels,hand_slots=hand,queue_slots=queue,
                elixir=elixir,evolution_progress=progress,entities=entities,unknown_dropped=unknown_dropped,deflectors=deflectors,projectiles=projectiles,bombs=bombs,ability_flights=ability_flights,ignored=ignored,ignored_samples=ignored_samples,
                abilities=decode_abilities(w,entities,candidates,own,version,abi,schema=norm_schema),deployment_queue=queues[0] if queues else None)


_CLASSIC_TABLES_CACHE={}


def _load_classic_tables(schema=None):
    norm=normalize_schema(schema)
    base=Path('runtime/classic-tables').resolve()
    key=(base,norm)
    cached=_CLASSIC_TABLES_CACHE.get(key)
    if cached is not None:
        return cached
    tables={};buildings=set()
    for n in ('characters','buildings'):
        t=json.loads((base/f'{n}.json').read_text())['rows']
        tables.update(t)
        if n=='buildings':buildings.update(t)
    if norm==S90_BK_SCHEMA:
        tables.update(extra_characters(norm))
    cached=(tables,frozenset(buildings))
    _CLASSIC_TABLES_CACHE[key]=cached
    return cached


class IncompleteTowerBaseline(ValueError):
    pass


# Training's clock (crforge's Default timeline, the ladder's): 1x elixir for ticks 0-2399, 2x for 2400-4799, 3x from
# 4800; regular time ends at tick 3600 and overtime at tick 6000 (50 ms ticks). Full-bar times per rate.
LADDER_RATE_START={1:0,2:2400,3:4800}
FULL_BAR_MS={1:28000,2:14000,3:9300}


class MatchClock:
    """Which clock the battle really runs, measured from our own elixir, and the clock the model is shown.

    Training only knows the ladder's Default timeline. Some friendly battles run another one (measured 2026-12-03:
    1x to 3:00, 2x to 5:00, 3x after, past 5:00; and a type already at 3x by 2:30). Shown the ladder clock there,
    the model saw the wrong elixir rate for most of the battle and, from tick 6000, ``section_left_ms`` 0 (the battle
    over), so it stopped playing.

    The rate is read from our elixir: each 50 ms tick adds 10 elixir / full bar, 178 / 357 / 537 ten-thousandths at
    1x / 2x / 3x. A sample is two consecutive memory reads at most ``MAX_SAMPLE_TICKS`` apart whose elixir rose by a
    rate within ``RATE_BANDS`` and stayed below the cap; plays (elixir falls), payouts (a jump far above 3x over a
    short gap) and the full bar give no sample. The rate only moves forward, after ``CONFIRM`` samples in a row agree.

    Until the battle contradicts the ladder timeline it is taken as the ladder's and the encoder writes exactly the
    old header (ladder games are unchanged bit for bit). It contradicts it (``deviated``) when ``CONFIRM`` samples in a
    row, each starting at least ``GRACE`` ticks past a ladder rate change, show a slower rate than the ladder's at
    that tick; when a faster rate is confirmed starting at least ``GRACE`` ticks before the ladder's change to it; or
    when the battle is still live past tick ``LIVE_PAST_LADDER`` (no Default-timeline battle reached it: at most 6188 in 14.9k recorded battles).
    Then the model is shown the point of training's timeline in the measured phase: 1x -> ticks up to 2399, 2x ->
    2400 + ticks since 2x began (to 4799), 3x -> 4800 + ticks since 3x began (held at ``PHASE3_HOLD``, 20 s before
    training's end, so the model never reads the battle as over while it is live)."""

    RATE_BANDS={1:(150,210),2:(320,395),3:(480,600)}
    MAX_SAMPLE_TICKS=10
    CONFIRM=3
    RUN_GAP=20                 # samples further apart than this are not "in a row"
    GRACE=20
    LIVE_PAST_LADDER=6300
    PHASE3_HOLD=5600

    def __init__(self):
        self.prev=None             # (tick, elixir) of the last memory read
        self.phase=1               # measured rate (1x/2x/3x), forward only
        self.start={1:0}           # tick each measured rate began (the first sample of its confirming run)
        self.run=None              # [rate, first sample's start tick, count] of the samples agreeing in a row
        self.slow=None             # [first start tick, count] of samples in a row slower than the ladder's rate
        self.samples=0             # samples that read a rate
        self.last_sample=None      # tick the last sample ended
        self.deviated=False
        self.reason=None
        self.deviated_tick=None

    @staticmethod
    def ladder_phase(tick):
        return 3 if tick>=LADDER_RATE_START[3] else 2 if tick>=LADDER_RATE_START[2] else 1

    def rate_of(self,per_tick):
        for rate,(lo,hi) in self.RATE_BANDS.items():
            if lo<=per_tick<=hi:return rate
        return None

    def _deviate(self,tick,reason):
        if not self.deviated:self.deviated=True;self.reason=reason;self.deviated_tick=tick

    def observe(self,tick,elixir,measurable=True):
        """One read of our elixir (ten-thousandths) at ``tick``. ``measurable``: False for screen-vision reads, too
        coarse to time the rate (they still get the live-past-the-ladder rule)."""
        if not self.deviated and tick>self.LIVE_PAST_LADDER:self._deviate(tick,'live past the ladder timeline')
        prev=self.prev
        if not measurable:self.prev=None;return
        if prev is not None and tick<=prev[0]:
            if tick<prev[0]:   # a clock rollback: start sampling again from here
                self.prev=(tick,elixir);self.run=None;self.slow=None;self.last_sample=None
            return
        self.prev=(tick,elixir)
        if prev is None:return
        t0,e0=prev;dt=tick-t0
        if dt>self.MAX_SAMPLE_TICKS or elixir<=e0 or elixir>=100000:return
        rate=self.rate_of((elixir-e0)/dt)
        if rate is None:return
        self.samples+=1
        if self.last_sample is not None and t0-self.last_sample>self.RUN_GAP:self.run=None;self.slow=None
        self.last_sample=tick
        # Forward-only rate, confirmed by CONFIRM agreeing samples in a row.
        if rate>self.phase:
            if self.run is not None and self.run[0]==rate:self.run[2]+=1
            else:self.run=[rate,t0,1]
            if self.run[2]>=self.CONFIRM:
                began=self.run[1]
                for r in range(self.phase+1,rate+1):self.start[r]=began
                self.phase=rate;self.run=None
                if began<LADDER_RATE_START[rate]-self.GRACE:self._deviate(tick,f'{rate}x before the ladder timeline')
        else:
            self.run=None
        # Slower than the ladder's rate at least GRACE ticks after the ladder's change: not the ladder timeline.
        if rate<self.ladder_phase(t0-self.GRACE):
            if self.slow is None:self.slow=[t0,0]
            self.slow[1]+=1
            if self.slow[1]>=self.CONFIRM:self._deviate(tick,f'{rate}x after the ladder timeline\'s {self.ladder_phase(t0-self.GRACE)}x')
        else:
            self.slow=None

    def observe_rollback(self,tick):
        """A confirmed clock rollback to ``tick``: sample again from the next read; measured rates stay."""
        if self.prev is not None and tick<self.prev[0]:self.prev=None
        self.run=None;self.slow=None;self.last_sample=None

    def phase_at(self,tick):
        """The measured rate at ``tick`` (for a deviated battle; the ladder's when no rate was ever read)."""
        if not self.samples:return self.ladder_phase(tick)
        return 3 if 3 in self.start and tick>=self.start[3] else 2 if 2 in self.start and tick>=self.start[2] else 1

    def rate_now(self,tick):
        """The rate the battle runs at now (for a deviated battle; the ladder's when no rate was ever read)."""
        return self.phase if self.samples else self.ladder_phase(tick)

    def model_tick(self,tick):
        """The training tick shown for battle tick ``tick`` once deviated."""
        if not self.samples:return min(tick,self.PHASE3_HOLD)   # no rate read (screen vision): the ladder clock, held
        if self.phase==1:return min(tick,LADDER_RATE_START[2]-1)
        if self.phase==2:return min(LADDER_RATE_START[2]+max(0,tick-self.start[2]),LADDER_RATE_START[3]-1)
        return min(LADDER_RATE_START[3]+max(0,tick-self.start[3]),self.PHASE3_HOLD)

    def summary(self):
        return dict(timeline='measured' if self.deviated else 'ladder',reason=self.reason,deviated_tick=self.deviated_tick,
                    rate=self.phase,rate_start_ticks={f'{r}x':t for r,t in sorted(self.start.items())})


class Encoder:
    def __init__(self,metadata,early_deployments=False,classic_profile=False):
        self.schema=metadata['schema'];self.h={}
        for i,n in enumerate(self.schema['header_fields']):self.h.setdefault(n,[]).append(i)
        self._h_scalar={k:v[0] for k,v in self.h.items() if len(v)==1}
        self._header_ints=self.schema['header_ints']
        self._entity_ints=self.schema['entity_ints']
        self._max_entities=self.schema['max_entities']
        self.e={n:i for i,n in enumerate(self.schema['entity_fields'])}
        self.ids={n:i for i,n in enumerate(metadata['vocabulary']['names'])}
        self.buff_ids={n:i for i,n in enumerate(metadata['vocabulary'].get('buff_names',[]))}
        self.vocabulary=metadata['vocabulary']['names'];self.feed=None
        self.awake_flag=1<<self.schema['flag_names'].index('awake')
        self.invisible_flag=1<<self.schema['flag_names'].index('invisible') if 'invisible' in self.schema['flag_names'] else 4
        self.clone_flag=1<<self.schema['flag_names'].index('clone') if 'clone' in self.schema['flag_names'] else 128
        self.state_ids={n:i for i,n in enumerate(self.schema.get('state_names',[]))}
        self.standing_state=self.state_ids.get('standing',0)
        self.moving_state=self.state_ids.get('moving',1)
        self.attacking_state=self.state_ids.get('attacking',2)
        self.deploying_state=self.schema['state_names'].index('deploying')   # 4
        self.casting_state=self.state_ids.get('casting',10)
        self.waiting_state=self.schema['state_names'].index('waiting_to_deploy') if 'waiting_to_deploy' in self.schema['state_names'] else 11
        # Emulated buffs by crforge BuffSlots priority (G-711): Bowler's ability buff stops it (a stun), the Minion
        # Horde ghost slows it; every other emulated buff is a timed one.
        self.schema_id=resolve_schema(metadata)
        self._cards,self._card_kind,_,_=_card_maps(self.schema_id)
        self.stun_buffs={self.buff_ids[b] for b in ('BowlerHero_ability_buff','BarbarianKing_Stun','BarbarianKing_Pull_Landing_Stun_Buff') if b in self.buff_ids}
        self.slow_buffs={self.buff_ids[b] for b in ('MinionHorde_EV1_GhostBuff','ArcherQueenRapid') if b in self.buff_ids}
        tables,buildings=_load_classic_tables(self.schema_id)
        self.tables=dict(tables);self.buildings=set(buildings)
        self.key=None;self.last_tick=None;self.towers={};self.last_entities={};self.seen=[]
        self.clock=MatchClock()
        self.awake_kings=set()
        self.tower_hp_faults={}   # 'enemy_king' etc. -> first rejected misread and how many reads were rejected (G-515)
        # Objects a new game update added that the model has no row (or no classification) for: name -> first sight and
        # how many reads skipped it. They are left out of the observation and the match goes on (never a stop).
        self.unknown_skipped={}
        self.own_king_level=-1;self.own_card_levels={};self.enemy_king_level=-1;self.enemy_card_levels={}
        self.ability_ran={}      # hero unit id -> the tick its ability was first seen to run
        self.bowler_buff_start={}  # BowlerHero unit id -> tick BowlerHero_ability_buff began (7300 ms)
        self.mh_ghost_start={}     # MinionHorde_EV1 unit id -> tick first damage triggered MinionHorde_EV1_GhostBuff (3000 ms)
        self.bush_spawn={}         # SuspiciousBush unit id -> tick first seen (START_BUFF_TIME_MS = 100000 ms)
        self.wizard_shield_start={}    # Wizard_EV1 unit id -> tick Wizard_EV1_ShieldVFX was first active (999999 ms)
        self.recruit_shield_seen={}    # Recruit_EV1 unit id -> tick raw shield > 0 was first observed
        self.recruit_shield_broken={}  # Recruit_EV1 unit id -> tick shield broke for RecruitsCharge_EV1 (999999 ms)
        self._ghost_state={}               # Royal Ghost unit id -> (uncloaked, last_visible_tick, recloak_ticks, last_seen_tick, last_atk)
        self._aq_cloak={}                  # G-834: ArcherQueen unit id -> dict(phase='casting'|'cloaked', cast_start, cloak_end)
        self.bomb_seen={}          # dropped bomb id -> tick first seen (its fuse, the row's DeployTime, runs from there)
        self.enemy_elixir=5.;self.enemy_spawns={};self.play_history=[]
        self.policy_positions={};self.policy_tick=None
        self.own_casts=[];self.own_aims={}   # our spell plays (card, tile centre, tick) and the aim given to each projectile
        self.enemy_aims={};self._enemy_aim_used=set()   # G-828: enemy rolling-spell aims keyed by object_id / claimed play stages
        self.evo_decoy_ids=set()             # paired evolved Goblin Barrel decoy object_ids (G-595 / Q-001)
        self._evo_decoy_tick={}              # decoy object_id -> tick first paired (for resync_clock rollback hygiene)
        from .projectiles import FlightView
        self.flight_view=FlightView()
        self.classic_profile=classic_profile
        from .early_plays import EarlyPlays
        self.early_plays=EarlyPlays() if early_deployments else None
        self.revealed_plays=EarlyPlays(confirm_on_board=True) if classic_profile and not early_deployments else None

    @staticmethod
    def canonical(e,own):
        # Client turns the arena180 degrees for owner0. Canonical x is screen-left
        # to right, y grows away from the own king at the bottom of the display.
        return (e['x'],32000-e['y']) if own==1 else (18000-e['x'],e['y'])

    @classmethod
    def enemy_deflectors(cls,s):
        centers={cls.canonical(a,s['own']) for a in s.get('deflectors',()) if a['owner']!=s['own']}
        centers.update(cls.canonical(u,s['own']) for u in s.get('entities',())
                       if u.get('deflecting') and u['owner']!=s['own'])
        return centers

    def skip_unknown(self,name,kind,owner,s):
        rec=self.unknown_skipped.get(name)
        if rec is None:
            rec=self.unknown_skipped[name]=dict(name=name,object_kind=kind,side='own' if owner==s['own'] else 'enemy',
                                                tick=s.get('tick',-1),skipped=0)
        rec['skipped']+=1

    def known_entities(self,s):
        """The snapshot with only the health-bearing objects the model has a row and a classification for. A unit a new
        game update added (one the bundled game data does not hold) is skipped and noted once, never a stop."""
        ids,tables=self.ids,self.tables
        entities=s['entities']
        aliased=False
        mapped=[]
        for u in entities:
            target=LIVE_ENTITY_ALIASES.get(u['name'])
            if target is not None and target in ids and target in tables:
                u=dict(u,name=target)
                aliased=True
            mapped.append(u)
        known=[u for u in mapped if u['name'] in ids and u['name'] in tables]
        for u in s.get('unknown_dropped',()):   # units the reader already left out (their checks failed)
            self.skip_unknown(u['name'],'entity',u['owner'],s)
        if len(known)==len(mapped) and not aliased:return s
        for u in mapped:
            if u['name'] not in ids or u['name'] not in tables:
                self.skip_unknown(u['name'],'entity' if u['name'] not in ids else 'unclassified entity',u['owner'],s)
        return dict(s,entities=known)

    @staticmethod
    def tower_label(name,side,x,y):
        if name in KING_TOWERS:
            if (x,y)==(9000,3000 if side==0 else 29000):return 'king'
        elif x in (3500,14500) and y==(6500 if side==0 else 25500):
            return 'left' if x<9000 else 'right'
        raise ValueError('Arena tower outside its verified anchor')

    def note_cast(self,card_id,x,y,tick):
        """One of our plays was sent: its card, the played tile's centre in the policy's frame, and the tick it was sent."""
        if card_id in OWN_AIM_CARDS:self.own_casts.append(dict(card_id=card_id,x=int(x),y=int(y),tick=int(tick)))

    def own_aim(self,projectile,x,tick,y=None):
        """Where our own spell projectile lands, as crforge writes it on our rows (LadderEnv.writeOther: the
        projectile's aim in the seat's frame). Measured in crforge 2026-11-27 (G-280): a spell that flies to a
        point aims at the played tile's centre; a rolling stage at that centre moved forward by its roll;
        the evolved Goblin Barrel's decoy at the centre mirrored across the arena. None when no play of ours
        explains it (an enemy spell, a hero's projectile, or a card we did not send)."""
        oid=projectile['object_id']
        if oid in self.own_aims:return self.own_aims[oid]
        name=projectile['name']
        if name in REROLL_AIM_FORWARD:
            if y is None:return None
            self.own_aims[oid]=(x,y+REROLL_AIM_FORWARD[name])
            return self.own_aims[oid]
        if name not in OWN_AIM_FORWARD:return None
        launched=projectile.get('spawn_tick')
        born=launched or tick
        # The latest play of this card sent before the projectile appeared (the sent tick is an estimate: a
        # little slack), and not so long before that it cannot be its flight or its roll: a projectile with a
        # launch tick leaves within 3 s of the play; a rolling stage (no launch tick) within OWN_AIM_WINDOW.
        # Each play gives one projectile of each stage, so a second Fireball (one we did not send) is not
        # given an earlier play's aim.
        window=60 if launched is not None else OWN_AIM_WINDOW
        casts=[c for c in self.own_casts if c['card_id']==projectile.get('card_id') and c['tick']<=born+10 and born-c['tick']<=window
               and name not in c.setdefault('used',set())]
        if not casts:
            self.own_aims[oid]=None   # seen before any play of ours could explain it: not ours to aim, now or later
            return None
        c=max(casts,key=lambda c:c['tick']);ax,ay=c['x'],c['y']+OWN_AIM_FORWARD[name]
        # The evolved Barrel's real one and decoy share a name; Arrows emits all arrows across its 3 waves per cast.
        if name not in ('GoblinBarrelSpell_EV1','ArrowsSpell'):c['used'].add(name)
        if name=='GoblinBarrelSpell_EV1' and (oid in self.evo_decoy_ids or (x-9000)*(ax-9000)<0):ax=18000-ax   # decoy mirrors across arena
        self.own_aims[oid]=(ax,ay)
        return ax,ay

    def enemy_aim(self,projectile,x,y,tick,own):
        """Exact crforge aim_x/aim_y for enemy SpellAsDeploy=true rolling projectiles (G-828: Log, BarbLog, Hero
        BarbLog). King-launched enemy spells (Fireball, Arrows, Rocket, Barrel, Snowball) stay None -> (-1, -1)."""
        oid=projectile['object_id']
        if oid in self.enemy_aims:return self.enemy_aims[oid]
        name=projectile['name']
        if name in REROLL_AIM_FORWARD:
            self.enemy_aims[oid]=(x,y-REROLL_AIM_FORWARD[name])
            return self.enemy_aims[oid]
        spec=ENEMY_ROLLING_AIM.get(name)
        if spec is None:return None
        card_name,roll_dist=spec
        launched=projectile.get('spawn_tick')
        born=launched or tick
        window=60 if launched is not None else OWN_AIM_WINDOW
        matches=[]
        if self.feed is not None:
            for p in self.feed.view.play_rows():
                if not p.point_shown:continue
                if p.card_name!=card_name and p.cast_name!=card_name:continue
                if p.tick>born+10 or born-p.tick>window:continue
                px,py=self.canonical(dict(x=p.x,y=p.y),own)
                if abs(px-x)>ENEMY_ROLLING_X_TOL:continue
                play_key=(p.tick,p.x,p.y,p.card_name,p.cast_name)
                if (play_key,name) in self._enemy_aim_used:continue
                matches.append((p,px,py,play_key))
        if matches:
            _,px,py,play_key=max(matches,key=lambda item:(item[0].tick,-abs(item[1]-x)))
            self._enemy_aim_used.add((play_key,name))
            self.enemy_aims[oid]=(px,py-roll_dist)
            return self.enemy_aims[oid]
        if roll_dist>0:
            # Joined mid-roll or play not in feed: never emit OOD (-1, -1) on an active rolling Log/BarbLog.
            self.enemy_aims[oid]=(x,y-roll_dist)
            return self.enemy_aims[oid]
        self.enemy_aims[oid]=None
        return None

    @staticmethod
    def curse_zones(s):
        """Active Goblin Curse areas (outer GoblinCurse or its child GoblinCurseBase, co-located, same Radius):
        (owner, x, y, radius) in raw game units."""
        return [(p['owner'],p['x'],p['y'],p.get('radius') or 3000) for p in s.get('projectiles',[])
                if p.get('kind')==4 and p['name'] in CURSE_AREAS]

    def cursed(self,u,col,building,curses):
        """Training (crforge CommonAreaDamageFilter) curses an alive unit of the other side that the area reaches,
        deploying ones too (AreaEffectEntity.onHitActions has no deploy check): a troop when its centre is closer than Radius + CollisionRadius, a building or tower when the
        area's centre, clamped into the square of +-CollisionRadius around it, is closer than Radius."""
        if u['hp']<=0 or u.get('state',-1)==self.waiting_state:return False   # waiting its turn: hidden in training
        reach=int(col.get('CollisionRadius',0) or 0)
        for owner,x,y,radius in curses:
            if owner==u['owner']:continue
            if building:
                dx=x-max(u['x']-reach,min(x,u['x']+reach));dy=y-max(u['y']-reach,min(y,u['y']+reach))
                if dx*dx+dy*dy<radius*radius:return True
            elif (u['x']-x)**2+(u['y']-y)**2<(radius+reach)**2:return True
        return False

    def mark_mega_minion(self,s,ents,tick):
        """Our Mega Minion hero's mark on one enemy troop, as crforge keeps it (G-290; SetIndicatorOnTarget with
        actions.json MegaMinion_hero_mark_target @ tables 16.635.8): the network presses the ability only when it
        sees the mark's buff, MegaMinionHeroBuffForBots, on that troop's row. The game draws the mark but the
        client reads no buff from memory, so the rule is emulated:
        - the mark starts 1,500 ms after the hero appears (MegaMinion_hero_start_actions);
        - with no target it searches on its first step, then once 1,000 ms have passed without one (50 ms a
          step), not while the hero's ability has cooldown left; with a target it never searches again;
        - candidates: enemy characters only (default_targets_no_towers: no towers, no buildings), alive; the
          lowest maximum hit points plus shield, then the largest squared distance from the hero, then id order;
        - the target is kept until it leaves; once the ability has been spent (charge 0) nothing new is marked;
        - the buff lasts 999,999 ms from the pick and goes with the hero (ControlledByParent)."""
        hero=next((u for u in s['entities'] if u['owner']==s['own'] and u['name']=='MegaMinionHero' and u['hp']>0),None)
        mark=getattr(self,'mega_mark',None)
        if hero is None or 'MegaMinionHeroBuffForBots' not in self.buff_ids:
            self.mega_mark=None;return
        if mark is None or mark['hero']!=hero['object_id']:
            mark=self.mega_mark=dict(hero=hero['object_id'],start=tick+30,target=None,counter=-1,last=tick,picked=None,max_shield={})
        steps=max(1,tick-mark['last']);mark['last']=tick
        if tick<mark['start']:return
        rows={u['id']:u for u in ents if u['side']==1 and u['kind']==1 and u['hp']>0 and not u['flags']&32}
        for oid,u in rows.items():mark['max_shield'][oid]=max(mark['max_shield'].get(oid,0),u.get('shield',0) or 0)
        if mark['target'] is not None and mark['target'] not in rows:mark['target']=None   # it left: search again later
        ability=next((a for a in s.get('abilities',[]) if a.get('champion')=='MegaMinionHero'),None)
        spent=ability is not None and ability.get('charges',1)<1
        paused=ability is not None and (ability.get('cooldown_ms') or 0)>=1
        if mark['target'] is None:
            if not spent and not paused and rows and (mark['counter']==-1 or mark['counter']>=1000):
                hx,hy=self.canonical(hero,s['own'])
                mark['target']=min(rows,key=lambda oid:(rows[oid]['max_hp']+mark['max_shield'][oid],
                                                       -((rows[oid]['x']-hx)**2+(rows[oid]['y']-hy)**2),oid))
                mark['counter']=0;mark['picked']=tick
            else:
                mark['counter']+=50*steps
                return
        u=rows[mark['target']]
        mark_buff=(self.buff_ids['MegaMinionHeroBuffForBots'],max(0,999999-50*(tick-mark['picked'])))
        slots=[(u.get(f'buff_{i}',-1),u.get(f'buff_ms_{i}',0)) for i in range(3)]
        slots=[b for b in slots if b[0] is not None and b[0]>=0]
        curse=self.buff_ids.get('GoblinCurse')
        at=next((i for i,b in enumerate(slots) if b[0]==curse),None) if curse is not None else None
        if at is not None:
            # A timed buff older than the curse (G-711): ahead of GoblinCurse, as crforge BuffSlots lists them.
            slots=(slots[:at]+[mark_buff]+slots[at:]+[(-1,0)]*3)[:3]
            u['buff_count']=(u.get('buff_count',0) or 0)+1
            for i,(b,m) in enumerate(slots):u[f'buff_{i}']=b;u[f'buff_ms_{i}']=m
            return
        k=min(u.get('buff_count',0) or 0,2)
        u['buff_count']=k+1;u[f'buff_{k}']=mark_buff[0];u[f'buff_ms_{k}']=mark_buff[1]

    def note_policy_observation(self,s):
        self.policy_positions={u['object_id']:self.canonical(u,s['own']) for u in [*s['entities'],*s.get('projectiles',[])]}
        self.policy_tick=s['tick']

    def resync_clock(self,tick):
        """Reconcile monotonic encoder and enemy-view tick state after a confirmed lockstep rollback."""
        tick=int(tick)
        if getattr(self,'clock',None) is not None:self.clock.observe_rollback(tick)
        if self.last_tick is not None and tick<self.last_tick:
            self.last_tick=tick
        if self.policy_tick is not None and tick<self.policy_tick:
            self.policy_tick=tick
        if getattr(self,'refill_tick',None) is not None and tick<self.refill_tick:
            self.refill_tick=tick
        for oid,t in list(self.ability_ran.items()):
            if t>tick:self.ability_ran[oid]=tick
        for oid,t in list(self.bowler_buff_start.items()):
            if t>tick:self.bowler_buff_start[oid]=tick
        for oid,t in list(self.mh_ghost_start.items()):
            if t>tick:self.mh_ghost_start.pop(oid,None)
        for oid,t in list(self.bush_spawn.items()):
            if t>tick:self.bush_spawn[oid]=tick
        for oid,t in list(self.wizard_shield_start.items()):
            if t>tick:self.wizard_shield_start[oid]=tick
        for oid,t in list(self.recruit_shield_seen.items()):
            if t>tick:self.recruit_shield_seen[oid]=tick
        for oid,t in list(self.recruit_shield_broken.items()):
            if t>tick:self.recruit_shield_broken.pop(oid,None)
        for oid,(uncloaked,last_vis,recloak_ticks,last_seen,last_atk) in list(self._ghost_state.items()):
            new_vis=tick if last_vis>=0 and last_vis>tick else last_vis
            new_seen=tick if last_seen>tick else last_seen
            new_atk=None if (last_atk is not None and last_atk[0]>tick) else last_atk
            if new_vis!=last_vis or new_seen!=last_seen or new_atk!=last_atk:
                self._ghost_state[oid]=(uncloaked,new_vis,recloak_ticks,new_seen,new_atk)
        for oid,latch in list(self._aq_cloak.items()):
            if latch['cast_start']>tick:
                self._aq_cloak.pop(oid,None)
            elif latch['cloak_end'] is not None and latch['cloak_end']-ARCHER_QUEEN_CLOAK_TICKS>tick:
                latch['phase']='casting';latch['cloak_end']=None
        for oid,t in list(self.bomb_seen.items()):
            if t>tick:self.bomb_seen[oid]=tick
        for oid,t in list(self._evo_decoy_tick.items()):
            if t>tick:
                self._evo_decoy_tick.pop(oid,None)
                self.evo_decoy_ids.discard(oid)
        mark=getattr(self,'mega_mark',None)
        if mark is not None:
            if mark.get('last') is not None and mark['last']>tick:mark['last']=tick
            if mark.get('start') is not None and mark['start']>tick+30:mark['start']=tick+30
            if mark.get('picked') is not None and mark['picked']>tick:mark['picked']=tick
        for cast in self.own_casts:
            if cast.get('tick',0)>tick:cast['tick']=tick
        if getattr(self,'flight_view',None) is not None and getattr(self.flight_view,'seen',None):
            self.flight_view.seen={k:(fx,fy,min(ft,tick)) for k,(fx,fy,ft) in self.flight_view.seen.items()}
        if self.feed is not None and hasattr(self.feed,'resync_clock'):
            self.feed.resync_clock(tick)

    def _fallback_state(self,tower,building,dx,dy,target,deploy_ms,attack_ms):
        """Infer a valid crforge entity state when combat_decode is inactive and raw state < 0 (G-804).

        Matches crforge LadderEnv conventions:
        - Arena towers (kind 2): attacking (2) if attack_ms > 0, else standing (0). Idle towers hold a
          non-zero target id in Clash Royale memory while standing, so target alone does not imply attacking.
        - Placed buildings (flags & 32): deploying (4) if deploy_ms > 0, attacking (2) if attack_ms > 0,
          else standing (0).
        - Troops: deploying (4) if deploy_ms > 0, moving (1) if dx/dy != 0, attacking (2) if attack_ms > 0
          or target > 0, else moving (1) so live troops never enter the model with out-of-distribution -1.
        """
        has_deploy=deploy_ms is not None and deploy_ms>0
        has_attack=attack_ms is not None and attack_ms>0
        if tower:
            return self.attacking_state if has_attack else self.standing_state
        if building:
            if has_deploy:return self.deploying_state
            if has_attack:return self.attacking_state
            return self.standing_state
        if has_deploy:return self.deploying_state
        if abs(dx)+abs(dy)>0:return self.moving_state
        if has_attack or (target is not None and target>0):return self.attacking_state
        return self.moving_state

    def encode(self,s,policy_observation=True,own_waiting=()):
        if s['finalized']:raise ValueError('Match finished')
        if s['own'] not in (0,1):raise ValueError('Unknown owner')
        s=self.known_entities(s)
        key=(s['pid'],s['state_address'],s['world_address'])
        if not self.towers:
            anchors=set()
            for unit in s['entities']:
                if unit['name'] in ARENA_TOWERS:
                    x,y=self.canonical(unit,s['own'])
                    side=int(unit['owner']!=s['own'])
                    anchors.add((side,self.tower_label(unit['name'],side,x,y)))
            if len(anchors)!=6:
                raise IncompleteTowerBaseline(f'Waiting for the initial tower positions ({len(anchors)}/6 visible)')
        if self.key is None:self.key=key
        if self.key!=key:raise ValueError('Match changed')
        tick=s['tick']
        if self.last_tick is not None and tick<self.last_tick:raise ValueError('Clock reset')
        dt=0 if self.last_tick is None else (tick-self.last_tick)*.05
        raw=np.zeros(self._header_ints+self._max_entities*self._entity_ints,dtype=np.int32)
        h_scalar=self._h_scalar;h_map=self.h
        def put(k,v):
            idx=h_scalar.get(k)
            if idx is not None:raw[idx]=v
            else:raw[h_map[k]]=v
        for k in ('enemy_seen','pending_card','ability_champion','ability_unit','enemy_play_card','enemy_play_cast',
                  'enemy_play_x','enemy_play_y','enemy_play_point_ticks','queue','enemy_seen_evolution','next_card'):
            put(k,-1)
        # The battle's clock, measured from our elixir (MatchClock): a battle on the ladder's timeline gets exactly
        # the old header; another timeline gets training's tick for the measured elixir phase instead.
        clock=self.clock;clock.observe(tick,s['elixir'],measurable=s.get('vision_hud') is None)
        shown=clock.model_tick(tick) if clock.deviated else tick
        elapsed=shown*50;overtime=elapsed>=180000;remaining=(300000 if overtime else 180000)-elapsed
        for k,v in dict(tick=shown,time_ms=elapsed,episode_step=shown//5,section=int(overtime),section_type=int(overtime),
                        section_left_ms=max(0,remaining),full_bar_ms=28000 if shown<2400 else 14000 if shown<4800 else 9300,
                        overtime=int(overtime),elixir=s['elixir'],decision_ticks=5,play_delay_ticks=20).items():put(k,v)
        deck=s['deck'];cards=self._cards;names=[cards[c['card_id']][0] for c in deck];hand=s['hand_slots'];q=s['queue_slots']
        forms=[2 if deck[i]['slot_words'][1]==2 else int(deck[i]['slot_words'][1]==1 and cards[deck[i]['card_id']][2]>0 and
                   s['evolution_progress'][i]>=cards[deck[i]['card_id']][2]) for i in hand]
        card_id=lambda n:self.ids.get(n,-1)   # -1: a card the model has no row for (its slot stays closed below)
        put('deck',[card_id(n) for n in names]);put('deck_slot',[c['slot_words'][1] for c in deck]);put('deck_level',s['deck_levels'])
        put('deck_evolution',s['evolution_progress']);put('hand_card',[card_id(names[i]) for i in hand]);put('hand_form',forms)
        costs=[cards[deck[i]['card_id']][1] for i in hand];put('hand_cost',costs)
        put('queue',[card_id(names[i]) for i in q]+[-1]*(4-len(q)));put('next_card',card_id(names[q[0]]))
        # G-292 #5: the hand's next-card cooldown (crforge Hand.refill, LadderEnv H_HAND_REFILL_MS). Each refill of a
        # slot restarts it at the Default timeline's NextSpellCooldownMS (1000 ms for the first 120 s, 500 ms to 240 s,
        # 350 ms after) and it falls 50 ms a tick to 0. Live, a refill is a hand slot taking a new card.
        if getattr(self,'hand_seen',None) is not None and tuple(hand)!=self.hand_seen:self.refill_tick=tick
        self.hand_seen=tuple(hand)
        refill=getattr(self,'refill_tick',None)
        if refill is not None:
            if clock.deviated:cooldown={1:1000,2:500,3:350}[clock.phase_at(refill)]
            else:cooldown=1000 if refill<2400 else 500 if refill<4800 else 350
            put('hand_refill_ms',max(0,cooldown-50*(tick-refill)))
        # Training's seat (the game side; the canonical frame above is that seat's frame) and the
        # seat's own plays given and not yet run (LadderEnv.header): pending rows, the hand slots
        # still holding a pending card, and the elixir held back for them.
        put('seat',s['own'])
        # A real command is often still in flight at ticks 21-24. Its caller
        # owns acknowledgement/timeout; the schema's delay is not an expiry.
        rows=[w for w in own_waiting if tick>=w['tick'] and not w.get('late') and
              (not w.get('confirmed') or w.get('settling'))][:self.schema['pending_rows']]
        put('pending_count',len(rows))
        put('pending_card',[self.ids.get(w['name'],-1) for w in rows]+[-1]*(4-len(rows)))
        put('pending_x',[w['x'] for w in rows]+[0]*(4-len(rows)));put('pending_y',[w['y'] for w in rows]+[0]*(4-len(rows)))
        put('pending_ticks',[max(self.schema['play_delay_ticks']-(tick-w['tick']),1) for w in rows]+[0]*(4-len(rows)))
        still=[w for w in rows if hand[w['slot']]==w['deck_slot']]
        put('hand_pending',[int(any(w['slot']==k for w in still)) for k in range(4)])
        reserved=[w for w in still if not w.get('confirmed')]
        put('elixir_reserved',sum(w['cost'] for w in reserved)*10000)
        # What LarryZero's player is shown of the enemy, by training's rules (enemy_view, fed by
        # enemy_feed only with plays that have run): elixir count, plays, cards seen, evolution
        # diamonds, health bars, units waiting to deploy, tunnelling trails.
        if self.feed is None:
            from .enemy_feed import EnemyFeed
            self.feed=EnemyFeed(s['own'],self.vocabulary,data=enemy_view_data(self.schema_id))
        if clock.deviated and getattr(self,'feed_rate',None)!=clock.rate_now(tick):
            # The enemy regenerates at the battle's measured rate, not the ladder timeline's, from the next tick counted.
            self.feed_rate=clock.rate_now(tick);self.feed.view.full_bar_ms(self.feed.view.tick+1,FULL_BAR_MS[self.feed_rate])
        enemy_reported=self.feed.update(s)
        # Calibrated live BowlerHero ability state (160635013): stamp ability_ran immediately on cast start
        # (state 10 / CASTING_ABILITY) instead of waiting 46 ticks for the first siege projectile.
        for u in s['entities']:
            if u['name']=='BowlerHero':
                if u.get('bowler_ability_buff'):
                    self.ability_ran.setdefault(u['object_id'],max(0,tick-4))
                elif u.get('bowler_casting'):
                    self.ability_ran.setdefault(u['object_id'],tick)
        # A hero whose ability throws something: ticks since it first ran, as training writes it (-1 until then).
        for shot in s.get('ability_flights',[]):
            matching=[hero for hero in s['entities'] if hero['owner']==shot['owner'] and hero['name']==shot['hero']]
            if shot['hero']=='BowlerHero' and any(
                hero['object_id'] in self.ability_ran or hero.get('bowler_casting') or hero.get('bowler_ability_buff')
                for hero in matching
            ):
                continue
            for hero in matching:
                self.ability_ran.setdefault(hero['object_id'],max(0,s['tick']-shot.get('lead_ticks',0)))
        from .projectiles import ABILITY_FORMS
        for u in s['entities']:
            if u['name'] in ABILITY_FORMS:self.ability_ran.setdefault(u['object_id'],s['tick']-ABILITY_FORMS[u['name']])
        ability_ran=self.ability_ran
        view=self.feed.view
        motion_ticks=None if self.policy_tick is None else tick-self.policy_tick
        def delta(oid,x,y):
            prev=self.policy_positions.get(oid)
            if prev is None:return 0,0
            dx,dy=x-prev[0],y-prev[1]
            if motion_ticks is None or motion_ticks==5:return dx,dy
            if motion_ticks<=0:return 0,0
            return round(dx*5/motion_ticks),round(dy*5/motion_ticks)
        ents=[];new_positions={};live_ghost_ids=set();live_aq_ids=set()
        combat_decode_active=decode_status(s.get('game_version',160635010),s.get('abi'))['active']
        curses=self.curse_zones(s)
        shown_ids={u['object_id'] for u in s['entities'] if u['owner']==s['own'] or view.sees(u)}
        for u in s['entities']:
            side=int(u['owner']!=s['own']);x,y=self.canonical(u,s['own']);name=u['name'];oid=u['object_id']
            tower=name in ARENA_TOWERS;building=tower or name in self.buildings
            col=self.tables[name].get('columns',{});air=bool(col.get('FlyingHeight',0)>0)
            if tower:
                label=self.tower_label(name,side,x,y)
                last=self.towers.get((side,label))
                if (last is not None and last[2]==oid and 0<u['hp']<=MAX_ENTITY_LEVEL
                        and last[0]-u['hp']>TOWER_HP_MISREAD_DROP):
                    fault=self.tower_hp_faults.setdefault(('own_' if side==0 else 'enemy_')+label,dict(
                        side='own' if side==0 else 'enemy',tower=label,name=name,tick=tick,read_hp=u['hp'],
                        read_max_hp=u['max_hp'],kept_hp=last[0],kept_max_hp=last[1],level=u.get('level',-1),
                        rejected=0))
                    fault['rejected']+=1
                    u['hp'],u['max_hp']=last[0],last[1]
                self.towers[(side,label)]=(u['hp'],u['max_hp'],oid)
                if label=='king' and u.get('level',-1)>0:
                    if side==0:self.own_king_level=u['level']
                    else:self.enemy_king_level=u['level']
            shown=view.entity(u) if side and not tower else None
            if side and not tower and shown is None:continue   # waiting its turn to deploy: not on the screen
            if side==0 and u.get('level',-1)>0 and u.get('card_id'):
                self.own_card_levels[u['card_id']]=u['level']
            if shown is not None and shown['level']>0 and u.get('card_id'):
                self.enemy_card_levels[u['card_id']]=shown['level']
            dx,dy=delta(oid,x,y)
            new_positions[oid]=(x,y)
            flags=int(u['hp']>0)+(16 if air else 0)+(32 if building else 0)+(64 if name in KING_TOWERS else 0)
            if u.get('charged'):
                flags|=2048
            target=u.get('target',-1)
            if target>=0 and target not in shown_ids:target=-1   # a target the screen does not show
            tx,ty=(-1,-1) if target<0 else self.canonical(dict(x=u['target_x'],y=u['target_y']),s['own'])
            # Placed buildings are characters in the simulator schema. Only the
            # six arena towers have kind2; the building flag is independent.
            speed_percent=100;hit_speed_percent=100;buff_count=0;buff_0=buff_1=buff_2=-1;buff_ms_0=buff_ms_1=buff_ms_2=0
            if name=='ValkyrieHero' and u.get('valk_whirlwind'):
                # Calibrated on live 160635013 (9156001e/game-0001): words[42] & 1024 marks Hero
                # Valkyrie's active whirlwind charge (matches crforge F_NO_ATTACK, speed 250, 3 buffs).
                flags|=1024
                speed_percent=250
                vb=[self.buff_ids[b] for b in ('ValkyrieHero_Charge','ValkyrieHero_Damage_Reduction_Buff','ValkyrieHero_AttackChain') if b in self.buff_ids]
                buff_count=len(vb)
                if len(vb)>0:buff_0,buff_ms_0=vb[0],99000
                if len(vb)>1:buff_1,buff_ms_1=vb[1],99000
                if len(vb)>2:buff_2,buff_ms_2=vb[2],99000
            if name=='BowlerHero':
                if u.get('bowler_no_attack'):
                    flags|=1024
                # G-600 / Q-006: on build 172612006 raw flags1 bit 29 (bowler_ability_buff) never fires,
                # whereas ability_ran (from bowler_casting / state==10 or siege shots) fires reliably.
                # In crforge, BowlerHero_ability_buff + speed_percent=0 is 100% deterministic for
                # ability_ticks 4..149 (7300 ms = 146 ticks) and 0% from tick 150 onward.
                ran=ability_ran.get(oid)
                raw_buff=bool(u.get('bowler_ability_buff'))
                buff_start=self.bowler_buff_start.get(oid)
                if raw_buff:
                    if buff_start is None:
                        buff_start=min(tick,ran+4) if ran is not None else tick
                        self.bowler_buff_start[oid]=buff_start
                    buff_active=True
                elif ran is not None:
                    if buff_start is None and tick>=ran+4:
                        buff_start=ran+4
                        self.bowler_buff_start[oid]=buff_start
                    buff_active=buff_start is not None and buff_start<=tick<buff_start+146
                else:
                    buff_active=False
                if buff_active:
                    speed_percent=0
                    if 'BowlerHero_ability_buff' in self.buff_ids:
                        buff_count=1
                        buff_0=self.buff_ids['BowlerHero_ability_buff']
                        buff_ms_0=max(0,7300-50*(tick-buff_start))
            if name=='MinionHorde_EV1' and u['hp']>0:
                # G-604 / 16.635.8 actions.json (MinionHorde_EV1_OnDamage_Group): on first damage
                # (0 < hp < max_hp), MinionHorde_EV1 gains MinionHorde_EV1_GhostBuff for 3,000 ms
                # (60 ticks): Invisible=True (F_INVISIBLE), SpeedMultiplier=-33 (speed=67),
                # HitSpeedMultiplier=-33 (hit_speed=67). Triggers once per unit oid and never
                # re-triggers. Uses shown['hp']/shown['max_hp'] on enemy rows so hidden HP never leaks.
                eff_hp=shown['hp'] if shown is not None else u['hp']
                eff_max_hp=shown['max_hp'] if shown is not None else u['max_hp']
                ghost_start=self.mh_ghost_start.get(oid)
                if ghost_start is None and 0<eff_hp<eff_max_hp:
                    ghost_start=tick
                    self.mh_ghost_start[oid]=ghost_start
                if ghost_start is not None and ghost_start<=tick<ghost_start+60:
                    flags|=self.invisible_flag
                    speed_percent=67
                    hit_speed_percent=67
                    if 'MinionHorde_EV1_GhostBuff' in self.buff_ids:
                        buff_count=1
                        buff_0=self.buff_ids['MinionHorde_EV1_GhostBuff']
                        buff_ms_0=max(0,3000-50*(tick-ghost_start))
            if name in SUSPICIOUS_BUSHES and u['hp']>0:
                # crforge (J-111): SuspiciousBush has BuffWhenNotAttacking='BushInvisibility' (Invisible=True),
                # StartWithBuffWhenNotAttacking=True (applied on spawn for START_BUFF_TIME_MS=100000 ms), and
                # Kamikaze=True (pops on attack). Set F_INVISIBLE + BushInvisibility on every live frame.
                flags|=self.invisible_flag
                if 'BushInvisibility' in self.buff_ids:
                    born=self.bush_spawn.setdefault(oid,tick)
                    buff_count=1
                    buff_0=self.buff_ids['BushInvisibility']
                    buff_ms_0=max(0,100000-50*(tick-born))
            ghost_buff_name=ROYAL_GHOST_INVIS_BUFFS.get(name)
            if ghost_buff_name is not None:
                if u['hp']<=0:
                    self._ghost_state.pop(oid,None)
                else:
                    live_ghost_ids.add(oid)
                    g_state=u.get('state',-1)
                    if g_state is None:g_state=-1
                    if g_state>=0:
                        g_attack_ms=u.get('attack_ms',-1)
                        if g_attack_ms is None:g_attack_ms=-1
                        hit_speed=int(col.get('HitSpeed') or ROYAL_GHOST_DEFAULT_HIT_SPEED)
                        recloak_ms=col.get('BuffWhenNotAttackingTime')
                        recloak_ticks=int(recloak_ms)//50 if recloak_ms else ROYAL_GHOST_RECLOAK_TICKS
                        prev=self._ghost_state.get(oid)
                        if prev is None:
                            uncloaked=name in ROYAL_GHOST_START_VISIBLE
                            last_vis=tick if uncloaked else -1
                            last_atk=None
                        else:
                            uncloaked,last_vis,_,_,last_atk=prev
                        if uncloaked:
                            if g_state==self.attacking_state:
                                last_vis=tick
                                last_atk=(tick,g_attack_ms) if g_attack_ms>=0 else None
                            else:
                                last_atk=None
                                if tick-last_vis>=recloak_ticks:
                                    uncloaked=False
                        else:
                            if g_state==self.attacking_state and g_attack_ms>=hit_speed:
                                uncloaked=True
                                last_vis=tick
                            elif last_atk is not None:
                                t0,a0=last_atk
                                if ((g_state!=self.attacking_state or (g_attack_ms>=0 and g_attack_ms<a0))
                                        and tick>t0 and a0+50*(tick-t0-1)>=hit_speed):
                                    hit_tick=t0+max(1,(hit_speed-a0+49)//50)
                                    if g_state==self.attacking_state:
                                        uncloaked=True
                                        last_vis=tick
                                    elif tick-hit_tick<recloak_ticks:
                                        uncloaked=True
                                        last_vis=hit_tick
                            last_atk=(tick,g_attack_ms) if g_state==self.attacking_state and g_attack_ms>=0 else None
                        self._ghost_state[oid]=(uncloaked,last_vis,recloak_ticks,tick,last_atk)
                        if not uncloaked:
                            flags|=self.invisible_flag
                            ghost_buff_id=self.buff_ids.get(ghost_buff_name)
                            if ghost_buff_id is not None and ghost_buff_id not in (buff_0,buff_1,buff_2):
                                if buff_0<0:
                                    buff_0,buff_ms_0=ghost_buff_id,ROYAL_GHOST_INVIS_REMAINING_MS
                                    buff_count+=1
                                elif buff_1<0:
                                    buff_1,buff_ms_1=ghost_buff_id,ROYAL_GHOST_INVIS_REMAINING_MS
                                    buff_count+=1
                                elif buff_2<0:
                                    buff_2,buff_ms_2=ghost_buff_id,ROYAL_GHOST_INVIS_REMAINING_MS
                                    buff_count+=1
            if name in ARCHER_QUEEN_NAMES:
                if u['hp']<=0:
                    self._aq_cloak.pop(oid,None)
                else:
                    live_aq_ids.add(oid)
                    aq_state=u.get('state',-1)
                    if aq_state is None:aq_state=-1
                    latch=self._aq_cloak.get(oid)
                    if aq_state==self.casting_state:
                        if latch is None:
                            latch=self._aq_cloak[oid]=dict(phase='casting',cast_start=tick,cloak_end=None)
                            self.ability_ran[oid]=tick
                        elif latch['phase']=='casting':
                            if tick-latch['cast_start']>=ARCHER_QUEEN_CAST_TICKS:
                                latch['phase']='cloaked'
                                latch['cloak_end']=tick+ARCHER_QUEEN_CLOAK_TICKS
                        elif tick>=latch['cloak_end']:
                            latch=self._aq_cloak[oid]=dict(phase='casting',cast_start=tick,cloak_end=None)
                            self.ability_ran[oid]=tick
                    elif latch is not None:
                        if latch['phase']=='casting':
                            latch['phase']='cloaked'
                            latch['cloak_end']=tick+ARCHER_QUEEN_CLOAK_TICKS
                        if latch['phase']=='cloaked' and tick>=latch['cloak_end']:
                            self._aq_cloak.pop(oid,None)
                            latch=None
                    if latch is not None and latch['phase']=='cloaked' and tick<latch['cloak_end']:
                        flags|=self.invisible_flag
                        aq_buff=self.buff_ids.get('ArcherQueenRapid')
                        if aq_buff is not None and aq_buff not in (buff_0,buff_1,buff_2):
                            rem_ms=(latch['cloak_end']-tick)*50
                            if buff_0<0:
                                buff_0,buff_ms_0=aq_buff,rem_ms;buff_count+=1
                            elif buff_1<0:
                                buff_1,buff_ms_1=aq_buff,rem_ms;buff_count+=1
                            elif buff_2<0:
                                buff_2,buff_ms_2=aq_buff,rem_ms;buff_count+=1
                        if hit_speed_percent==100:hit_speed_percent=ARCHER_QUEEN_CLOAK_HIT_SPEED_PERCENT
                        if speed_percent==100:speed_percent=ARCHER_QUEEN_CLOAK_SPEED_PERCENT
            if name=='Wizard_EV1' and u['hp']>0 and u.get('shield',0)>0:
                # G-812 / 16.635.8 actions.json (Wizard_EV1_ShieldON -> Wizard_EV1_ShieldVFX,
                # SpawnTime=999999, AliveIfTrue=HAS_SHIELD()): visible to both seats while raw
                # shield > 0, even when enemy hp/shield are masked -1 by HideHealthbar.
                vfx_buff=self.buff_ids.get('Wizard_EV1_ShieldVFX')
                if vfx_buff is not None and vfx_buff not in (buff_0,buff_1,buff_2):
                    start=self.wizard_shield_start.setdefault(oid,tick)
                    rem=max(0,999999-50*(tick-start))
                    if buff_0<0:buff_0,buff_ms_0=vfx_buff,rem;buff_count+=1
                    elif buff_1<0:buff_1,buff_ms_1=vfx_buff,rem;buff_count+=1
                    elif buff_2<0:buff_2,buff_ms_2=vfx_buff,rem;buff_count+=1
            if name=='Recruit_EV1' and u['hp']>0 and u.get('state',-1)!=self.waiting_state:
                # G-812 / 16.635.8 actions.json (Recruit_EV1_StartCharge -> RecruitsCharge_EV1,
                # SpawnTime=999999): applied on shield break for both seats. Guard against
                # deploy/uninitialized frames where shield_max == 0 and no shield was seen yet.
                raw_shield=u.get('shield',0)
                if raw_shield>0:
                    self.recruit_shield_seen.setdefault(oid,tick)
                elif (oid in self.recruit_shield_broken
                      or oid in self.recruit_shield_seen
                      or (u.get('shield_max',0) or 0)>0):
                    break_tick=self.recruit_shield_broken.setdefault(oid,tick)
                    recruit_buff=self.buff_ids.get('RecruitsCharge_EV1')
                    if recruit_buff is not None and recruit_buff not in (buff_0,buff_1,buff_2):
                        rem=max(0,999999-50*(tick-break_tick))
                        if buff_0<0:buff_0,buff_ms_0=recruit_buff,rem;buff_count+=1
                        elif buff_1<0:buff_1,buff_ms_1=recruit_buff,rem;buff_count+=1
                        elif buff_2<0:buff_2,buff_ms_2=recruit_buff,rem;buff_count+=1
            if curses and 'GoblinCurseDamage' in self.buff_ids and self.cursed(u,col,building,curses):
                # G-711: the client reads no buffs, so the Goblin Curse is emulated from its decoded area (row 585/586,
                # 100% visible live) as training writes it (IL replays, 2026-12-06: 97% of in-range rows): an alive
                # unit of the other side (deploying or not) the area reaches gets GoblinCurseDamage (100 ms, a slow:
                # SpeedMultiplier -15) and, troops only (IgnoreBuildings), GoblinCurse (100 ms, a timed buff).
                # crforge BuffSlots order: stuns, slows, timed buffs (oldest first, so the curse after the ones
                # emulated above); BuffComponent speed: the largest boost times (100 - the largest slow) / 100.
                held=[(b,m) for b,m in ((buff_0,buff_ms_0),(buff_1,buff_ms_1),(buff_2,buff_ms_2)) if b>=0]
                stuns=[h for h in held if h[0] in self.stun_buffs];slows=[h for h in held if h[0] in self.slow_buffs]
                timed=[h for h in held if h not in stuns and h not in slows]
                curse=[(self.buff_ids['GoblinCurse'],100)] if not building and 'GoblinCurse' in self.buff_ids else []
                order=stuns+[(self.buff_ids['GoblinCurseDamage'],100)]+slows+timed+curse
                (buff_0,buff_ms_0),(buff_1,buff_ms_1),(buff_2,buff_ms_2)=(order+[(-1,0)]*3)[:3]
                buff_count+=1+len(curse)
                speed_percent=speed_percent*85//100 if speed_percent>=100 else min(speed_percent,85)
            raw_state=u.get('state',-1)
            if raw_state is None:raw_state=-1
            deploy_ms_val=u.get('deploy_ms',-1)
            attack_ms_val=u.get('attack_ms',-1)
            if not combat_decode_active and raw_state<0 and u['hp']>0:
                is_trail=shown is not None and shown['trail']
                enc_state=self._fallback_state(
                    tower,building,dx,dy,
                    -1 if is_trail else target,
                    -1 if is_trail else deploy_ms_val,
                    -1 if is_trail else attack_ms_val,
                )
            else:
                enc_state=raw_state
            vals=dict(id=oid,kind=2 if tower else 1,side=side,row=self.ids[name],x=x,y=y,hp=u['hp'],max_hp=u['max_hp'],
                      shield=u['shield'],state=enc_state,deploy_ms=deploy_ms_val,flags=flags,level=u['level'],dx=dx,dy=dy,target=target,target_x=tx,target_y=ty,
                      attack_ms=attack_ms_val,load_ms=u.get('load_ms',-1),speed_percent=speed_percent,hit_speed_percent=hit_speed_percent,
                      buff_count=buff_count,buff_0=buff_0,buff_ms_0=buff_ms_0,buff_1=buff_1,buff_ms_1=buff_ms_1,buff_2=buff_2,buff_ms_2=buff_ms_2,
                      ability_ticks=s['tick']-ability_ran[oid] if oid in ability_ran else -1)
            if shown is not None:
                vals.update(hp=shown['hp'],max_hp=shown['max_hp'],shield=shown['shield'],level=shown['level'])
                if shown['trail']:
                    # Match crforge LadderEnv.writeTrail + BufferedEnv zero-cleared row exactly:
                    # target=-1, buff ids=-1, ability_ticks=-1; target_x/y, timers, and speeds stay 0.
                    vals.update(row=shown['row'],flags=shown['flags'],deploy_ms=0,
                                target=-1,target_x=0,target_y=0,
                                attack_ms=0,load_ms=0,speed_percent=0,hit_speed_percent=0,
                                buff_count=0,buff_0=-1,buff_ms_0=0,buff_1=-1,buff_ms_1=0,buff_2=-1,buff_ms_2=0,
                                ability_ticks=-1)
            ents.append(vals)
        if self._ghost_state:
            for stale_oid,(_,_,stale_recloak,last_seen,_) in list(self._ghost_state.items()):
                if stale_oid not in live_ghost_ids and tick-last_seen>=stale_recloak:
                    del self._ghost_state[stale_oid]
        if self._aq_cloak:
            for stale_oid in list(self._aq_cloak):
                if stale_oid not in live_aq_ids:
                    del self._aq_cloak[stale_oid]
        # Dropped bombs are characters in the training schema (a building row with no hit points, alive). As crforge
        # writes them (ticket 075, runs/coord/habits/ticket-075): deploying (state 4) for the whole fuse, deploy_ms the
        # fuse left (the row's DeployTime in the 16.635.8 tables, 50 ms a tick from when the bomb is first seen, floored
        # at 0), the level of the card that dropped it, and zero timers and target point.
        bomb_levels=None
        for bomb in s.get('bombs',[]):
            if bomb['name'] not in self.ids or 'DeployTime' not in self.tables.get(bomb['name'],{}).get('columns',{}):
                self.skip_unknown(bomb['name'],'bomb',bomb['owner'],s);continue
            oid=bomb['object_id'];x,y=self.canonical(bomb,s['own']);dx,dy=delta(oid,x,y);new_positions[oid]=(x,y)
            if bomb_levels is None:
                bomb_levels={**self.own_card_levels,**{c['card_id']:lvl for c,lvl in zip(s['deck'],s['deck_levels'])}}
            mine=bomb['owner']==s['own']
            level=bomb_levels.get(bomb['card_id'],self.own_king_level) if mine else self.enemy_card_levels.get(bomb['card_id'],self.enemy_king_level)
            fuse=int(self.tables[bomb['name']]['columns']['DeployTime'])
            left=max(0,fuse-50*(tick-self.bomb_seen.setdefault(oid,tick)))
            flags=1+32
            if bomb.get('is_clone'):flags|=self.clone_flag
            ents.append(dict(id=oid,kind=1,side=int(not mine),row=self.ids[bomb['name']],x=x,y=y,hp=0,max_hp=0,shield=0,
                state=self.deploying_state,deploy_ms=left,flags=flags,level=level,dx=dx,dy=dy,
                target=-1,target_x=0,target_y=0,attack_ms=0,load_ms=0,speed_percent=100,hit_speed_percent=100,
                buff_0=-1,buff_1=-1,buff_2=-1,ability_ticks=-1))
        self.mark_mega_minion(s,ents,tick)
        for side in (0,1):
            prefix='own' if side==0 else 'enemy'
            for label in ('king','left','right'):
                if (side,label) not in self.towers:raise ValueError('Initial six-tower baseline missing')
                hp,mx,oid=self.towers[(side,label)]
                if oid not in new_positions:hp=0
                put(prefix+'_'+label+'_hp',hp);put(prefix+'_'+label+'_max_hp',mx)
            tower_hp=raw[self.h[prefix+'_king_hp'][0]]
            if (0<tower_hp<raw[self.h[prefix+'_king_max_hp'][0]]
                    or any(raw[self.h[prefix+'_'+label+'_hp'][0]]==0 for label in ('left','right'))):
                self.awake_kings.add(side)
        for u in ents:
            if u['kind']==2 and u['hp']>0 and (not u['flags']&64 or u['side'] in self.awake_kings):
                u['flags']|=self.awake_flag
        put('crowns',sum(raw[self.h['enemy_'+n+'_hp'][0]]==0 for n in ('left','right')))
        put('crowns_enemy',sum(raw[self.h['own_'+n+'_hp'][0]]==0 for n in ('left','right')))
        view.write_header(raw,self.h)
        # Schema 4 writeOther/moved, crforge LadderEnv.java @
        # 69277c1002499da7c23932c303c41ac00bd82eaa. Only calibrated enemy
        # Barrel/Fireball flights; unmeasured level stays UNKNOWN. No native aim.
        # Training (crforge LadderEnv.entities/writeOther) writes every projectile and area effect of BOTH sides, so
        # the policy sees its own rolling Log or Poison too. Dropping the own ones made it cast a Log and then answer
        # the same push again, because the Log vanished from its view mid-roll (owner audit, 2026-11-24).
        projectile_rows=[]
        # Training emits every in-flight ArrowsSpell arrow (up to 30 across 3 waves), appended after troops,
        # buildings, and towers so projectiles never evict real units from the leading entity slots.
        # Keep ONE_ENTITY_PER_CAST deduplication for any spell explicitly opted in.
        casts=set();live_projectiles=[]
        for projectile in sorted(s.get('projectiles',[]),key=lambda p:p['object_id']):
            if projectile['name'] in ONE_ENTITY_PER_CAST:
                key=(projectile['name'],projectile['owner'],projectile.get('spawn_tick'))
                if key in casts:continue
                casts.add(key)
            live_projectiles.append(projectile)
        # G-595 / Q-001: Clash Royale always spawns the real evolved Goblin Barrel first (object_id = N)
        # and its mirrored decoy second (object_id = N + 1), verified 384/384 across 5,978 live replays.
        has_decoy_id='GoblinBarrelSpell_EV1_Decoy' in self.ids
        if has_decoy_id:
            evo_by_owner={}
            for p in live_projectiles:
                if p['name']=='GoblinBarrelSpell_EV1' and p.get('kind',3)==3:
                    evo_by_owner.setdefault(p['owner'],[]).append(p)
            for group in evo_by_owner.values():
                idx=0
                while idx+1<len(group):
                    lo,hi=group[idx],group[idx+1]
                    st_lo,st_hi=lo.get('spawn_tick'),hi.get('spawn_tick')
                    ticks_ok=(st_lo is None or st_hi is None or abs(st_hi-st_lo)<=2)
                    if (lo['object_id'] not in self.evo_decoy_ids
                            and hi['object_id']==lo['object_id']+1 and ticks_ok):
                        hid=hi['object_id']
                        self.evo_decoy_ids.add(hid)
                        self._evo_decoy_tick.setdefault(hid,tick)
                        idx+=2
                    else:
                        idx+=1
        own_card_levels={**self.own_card_levels,**{c['card_id']:lvl for c,lvl in zip(deck,s['deck_levels'])}}
        for projectile in reversed(live_projectiles):
            if projectile['name'] not in self.ids:
                self.skip_unknown(projectile['name'],'projectile',projectile['owner'],s);continue
            mine=projectile['owner']==s['own']
            oid=projectile['object_id'];x,y=self.canonical(projectile,s['own'])
            dx,dy=delta(oid,x,y);new_positions[oid]=(x,y)
            kind=projectile.get('kind',3)
            card_id=projectile.get('card_id')
            level=projectile.get('level',-1)
            if level<=0:
                if mine:level=own_card_levels.get(card_id,self.own_king_level)
                else:level=self.enemy_card_levels.get(card_id,self.enemy_king_level)
            elif not mine and card_id:
                self.enemy_card_levels.setdefault(card_id,level)
            # Our own spell's aim (G-280) and enemy SpellAsDeploy rolling projectiles' aim (G-828);
            # King-launched enemy spells keep (-1, -1) (matching crforge LadderEnv aimHidden).
            aim=(self.own_aim(projectile,x,tick,y=y) if mine else self.enemy_aim(projectile,x,y,tick,s['own'])) if kind==3 else None
            if aim is None:aim=(-1,-1) if kind==3 else (0,0)
            row_name=('GoblinBarrelSpell_EV1_Decoy'
                      if has_decoy_id and kind==3 and projectile['name']=='GoblinBarrelSpell_EV1'
                      and oid in self.evo_decoy_ids else projectile['name'])
            projectile_rows.append(dict(id=oid,name=projectile['name'],kind=kind,side=0 if mine else 1,row=self.ids[row_name],
                x=x,y=y,dx=dx,dy=dy,
                state=-1,level=level,flags=1,target=-1,aim_x=aim[0],aim_y=aim[1],
                radius=projectile.get('radius',0),time_left_ms=projectile.get('time_left_ms',-1 if kind==4 else 0),
                buff_0=-1,buff_1=-1,buff_2=-1,ability_ticks=-1))
        targets=[]
        for unit in ents:
            if unit['side'] or unit['hp']<=0 or not (unit['kind']==2 or unit['flags']&32):continue
            name=self.vocabulary[unit['row']]
            radius=int(self.tables.get(name,{}).get('columns',{}).get('CollisionRadius',600)) or 600
            targets.append((unit['x'],unit['y'],radius))
        flights=self.flight_view.update([row for row in projectile_rows if row['side']],targets,tick)   # the shown paths stay the enemy's
        ents.extend({key:value for key,value in row.items() if key!='name'} for row in projectile_rows)
        # As training writes them (LadderEnv.entities): up to max_entities (200) rows, the rest counted as
        # overflow; the network reads the first rows it was built for (80 for p52), in this order.
        overflow=max(0,len(ents)-self._max_entities);ents=ents[:self._max_entities]
        put('entity_count',len(ents));put('entity_overflow',overflow)
        header_ints=self._header_ints;entity_ints=self._entity_ints;e_map=self.e
        for i,u in enumerate(ents):
            base=header_ints+i*entity_ints
            for k,v in u.items():raw[base+e_map[k]]=v
        mask=np.zeros(self.schema['actions'],dtype=np.bool_);mask[0]=True
        for a in s.get('abilities',[]):
            k=a['slot']
            if a['champion'] not in self.ids:continue   # an uncalibrated champion: no row, as before
            for field,value in dict(ability_champion=self.ids[a['champion']],ability_unit=a['unit'],
                ability_state=a['state'],ability_cooldown_ms=a['cooldown_ms'],ability_charges=a['charges'],ability_command_ticks=0).items():
                raw[self.h[field][k]]=value
            mask[1+4*576+k]=a['ready'] and s['elixir']>=a['cost']*10000+1200
        # Training's legal spots (LadderEnv.mask, mask rule 2), ported exactly (crforge_mask): a slot
        # opens when the client's try passes (no fractional elixir margin, own waiting plays promised,
        # a waiting card not offered again, nothing before tick 90), then only the tiles its card
        # lands on unmoved against the buildings and towers the player sees.
        from . import crforge_mask as cm
        own=s['own']
        arena=cm.arena()
        mask_data=cm.data(self.schema_id)
        mask_units=mask_data['mask_units']
        same_frame=arena.width_units==18000 and arena.height_units==32000
        mask_entities_list=[]
        for u in s['entities']:
            if u['hp']<=0:continue
            mu=mask_units.get(u['name'])
            if mu is None:continue
            side=own if u['owner']==own else 1-own
            if same_frame:
                gx,gy=int(u['x']),int(u['y'])
            else:
                cx,cy=self.canonical(u,own)
                gx,gy=arena.to_seat_x(own,int(cx)),arena.to_seat_y(own,int(cy))
            mask_entities_list.append((True,side,gx,gy,mu['summoner_tower'],mu['king'],mu['building'],
                                       mu['no_deploy_w'],mu['no_deploy_h'],mu['footprint']))
        for w in still:   # an own building counts from the moment it is queued
            if self._card_kind.get(deck[w['deck_slot']]['card_id'])=='building':
                mu=mask_units.get(w['name'])
                if mu is not None:
                    gx,gy=arena.to_seat_x(own,int(w['x'])),arena.to_seat_y(own,int(w['y']))
                    mask_entities_list.append((True,own,gx,gy,mu['summoner_tower'],mu['king'],mu['building'],
                                               mu['no_deploy_w'],mu['no_deploy_h'],mu['footprint']))
        mask_entities=tuple(mask_entities_list)
        deflectors=self.enemy_deflectors(s)
        button_shown=bool(s.get('abilities')) or any(u['owner']==own and u['hp']>0 and u['name'] in ABILITY_CARRIERS
                                                    for u in s['entities'])
        promised=sum(w['cost'] for w in reserved)
        for slot,i in enumerate(hand):
            name=names[i];form=forms[slot]
            # A card the model or the placement tables do not know: its slot stays closed (never played, never a stop).
            if name not in self.ids or name not in mask_data['cards']:
                self.skip_unknown(name,'hand card',s['own'],s);continue
            entry=cm.card_entry(name,schema=self.schema_id)
            # The Mirror (repeats the last card) and the Merge Maiden (picked by elixir) need the own last play,
            # which this live port does not track yet: their slot stays closed (seen 2026-11-29, a Mirror-mode
            # deck holding the Mirror stopped the session on the first decision).
            if entry.get('mirror') or entry.get('variant'):continue
            pending=any(w['deck_slot']==i for w in still)
            if not cm.client_try_ok(s['elixir'],tick,cm.form_cost(name,form,schema=self.schema_id),promised=promised,card_pending=pending):continue
            tiles=mask[1+slot*576:1+(slot+1)*576]
            tiles[:]=cm.landing_tiles_rows_prepared(cm.search_rows(name,form,schema=self.schema_id),mask_entities,seat=own,schema=self.schema_id)
            unsafe=unsafe_tiles(name,form,deflectors)
            if unsafe is not None:tiles[unsafe]=False
            if button_shown:tiles[ABILITY_BUTTON_TILES]=False
        early_new=[]
        queue=s.get('deployment_queue')
        if queue is None and self.early_plays is not None:
            raise ValueError('Early deployment observation missing')
        plays=self.early_plays   # experimental; the enemy view writes the enemy rows otherwise
        if plays is not None:
            if queue is None:queue=dict(tick=s['tick'],entries=[])
            known_queue=dict(queue,entries=[c for c in queue['entries']
                if c.get('card_name') in self.ids])
            new_plays=plays.update(s,known_queue)
            plays.encode(raw,self,s)
            if self.early_plays is not None:early_new=new_plays
        self.last_tick=tick;self.last_entities=new_positions
        if policy_observation:self.note_policy_observation(s)
        return raw,mask,dict(hand=[names[i] for i in hand],forms=forms,costs=costs,entity_count=len(ents),
                             observation_profile=f"official-{s.get('game_version',160635010)}/common-combat-v1",motion_interval_ticks=motion_ticks,
                             mapped_combat_entities=sum(u.get('state',-1)>=0 for u in s['entities']),
                             mapped_targeting_entities=sum('targeting_profile' in u for u in s['entities']),
                             ignored_nonhealth=s['ignored'],projectiles=flights,enemy_elixir_count=int(raw[self.h['enemy_elixir'][0]]),enemy_reported=enemy_reported,
                             early_new=early_new,early_history=[] if self.early_plays is None else self.early_plays.history,
                             tower_hp_faults={k:dict(v) for k,v in self.tower_hp_faults.items()},
                             unknown_skipped={k:dict(v) for k,v in self.unknown_skipped.items()})
