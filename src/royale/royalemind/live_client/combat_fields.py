"""Measured common combat fields for official x86_64 160635010.

Offsets are valid only behind Reader.verify_build's full libg SHA256 pin.
State 0/1/2/4/10 and the deployment countdown were checked in real sequences and
the client's state-update code. Other states and combat timers stay unknown.
"""
from .game_build import build_offsets, layout, normalize_abi, pointer_mask

PROFILE='official-160635010/common-combat-v1'
TARGETING_VTABLE='0x1b1c1b0'
STATES={0:'standing',1:'moving',2:'attacking',4:'deploying',10:'casting'}
# Live-verified (native_state, data_name_candidate) pairs observed on official x86_64 160635013
# character class 0x1b165b8 (object_id in [5000000, 5100000), membership_matches == 1).
# Maps crforge GridEntityState values 3, 5, 6, 7, 8, 11, 12, 13, 14, 16 without loosening
# unverified builds, ABIs, classes, or unit types.
CHARACTER_VTABLE_160635013='0x1b165b8'
VERIFIED_EXTENDED_STATES_160635013={
    3: frozenset(('Assassin','BossBandit','ChampionGuard','GoldenKnight','MegaKnight','MegaKnight_EV1')),
    5: frozenset(('DarkPrince','DarkPrinceHero','HogRider','Prince','Ram','RoyalHog','RoyalHog_EV1_Grounded','VoodooHog')),
    6: frozenset(('GoblinDrillDig','GoblinDrill_EV1','GoblinDrill_EV1_Dig','Miner')),
    7: frozenset(('MightyMiner',)),
    8: frozenset(('AngryBarbarian','AngryBarbarian_EV1','AngryBarbarian_EV1_2','BabyDragon','Bat','DarkWitch',
                  'DartBarrell','GiantSkeleton','Golem','IceWizardHero','IceWizardHeroFloatingCube','LavaHound',
                  'RageBarbarian','RageBarbarian_EV1','SkeletonBalloon')),
    11: frozenset(('AngryBarbarian','AngryBarbarian_EV1_2','Archer','Archer_EV1','Barbarian','Barbarian_EV1',
                   'Bat','Bat_EV1','GoblinHero','Goblin_Stab','MiniZapMachine','Minion','MinionHorde_EV1',
                   'RascalGirl','Recruit','Recruit_EV1','RoyalHog','RoyalHog_EV1','SkeletonDragon',
                   'SkeletonWarrior','SpearGoblin','ThreeMusketeer_Rework_Character_2',
                   'ThreeMusketeer_Rework_Character_3','Wallbreaker','Wallbreaker_EV1','goblinstein_doctor')),
    12: frozenset(('Barbarian','FireSpirits','Furnace_rework','IceWizard','IceWizardHero','Knight',
                   'Knight_EV1','MovingCannon','Skeleton')),
    13: frozenset(('Fisherman',)),
    14: frozenset(('Fisherman',)),
    16: frozenset(('Monk',)),
}

# Official x86_64 172612006 (17.456.261206), measured 2026-12-02 from 161 recorded games (Trem desktop
# sessions 2026-12-01/02, 5,005,651 character rows): troops and Princess Towers have class 0x1cac170
# (game_build bomb_vtable, as 0x1b165b8 is on 160635013), all but 237 rows of class 0x1cac5b0 that were
# all in state 0; every row in an extended state was class 0x1cac170 with countdown 0. Membership was 1
# in all but 10 rows of six listed pairs (MegaKnight 3: 720 of 721, HogRider 5: 558 of 560, VoodooHog 5:
# 189 of 190, Barbarian 11: 2,314 of 2,317, Barbarian_EV1 11: 1,772 of 1,773, Minion 11: 190 of 192);
# _verified_character rejects those rows. A pair is listed only when it has rows of that class with
# membership 1 and countdown 0; the state numbers match 160635013 for every pair seen.
# x86_64 provenance per pair (G-485 audit, runs/coord/replay-audits/.../combat-172612006/provenance.json):
# 31 pairs are seen in the 29 games whose snapshots record abi x86_64; 12 more in games of the same
# emulator process (same process_start, cr3 and libg_base) that predate the abi field; the last 6
# (DarkPrince 5, VoodooHog 5, MiniZapMachine 11, Recruit_EV1 11, ThreeMusketeer_Rework_Character_2/3 11)
# only in a second emulator process without the abi field, which the PC reader still labels 172612006 only
# through the exact x86_64 libg vtable-anchor match (172612006 has no arm64 table). Behaviour checks: state 3 moves at
# 4-6x walking speed (Bandit 498 vs 89 units/tick, n=1,406), state 5 sits on the river, state 6 travels
# underground (Miner 648 vs 89). Monk 16 (Deflect) was added from one later explicit-ABI game (Trem
# c673bf87/game-0003, 154 Monk rows): ability cast (state 10, 13 rows) -> state 16 for 75 rows -> state 0 for one
# row (Deflect tags still set) -> attack;
# a Deflect area object is present in 75 of those 75 snapshots, the Deflect tags (flags1 53/57) are set on
# 74 of 75, class 0x1cac170, membership 1, countdown 0. Pairs of the 160635013 table never seen on
# 172612006 (most of state 8, most of state 12) are left out and stay unknown (-1).
CHARACTER_VTABLE_172612006='0x1cac170'
VERIFIED_EXTENDED_STATES_172612006={
    3: frozenset(('Assassin','BossBandit','ChampionGuard','GoldenKnight','MegaKnight','MegaKnight_EV1')),
    5: frozenset(('DarkPrince','DarkPrinceHero','HogRider','Prince','Ram','RoyalHog','RoyalHog_EV1_Grounded','VoodooHog')),
    6: frozenset(('GoblinDrillDig','GoblinDrill_EV1','GoblinDrill_EV1_Dig','Miner')),
    7: frozenset(('MightyMiner',)),
    8: frozenset(('SkeletonBalloon',)),
    11: frozenset(('AngryBarbarian','AngryBarbarian_EV1_2','Archer','Archer_EV1','Barbarian','Barbarian_EV1',
                   'Bat','Bat_EV1','GoblinHero','Goblin_Stab','MiniZapMachine','Minion','MinionHorde_EV1',
                   'RascalGirl','Recruit','Recruit_EV1','RoyalHog','RoyalHog_EV1','SkeletonDragon',
                   'SkeletonWarrior','SpearGoblin','ThreeMusketeer_Rework_Character_2',
                   'ThreeMusketeer_Rework_Character_3','Wallbreaker','Wallbreaker_EV1','goblinstein_doctor')),
    12: frozenset(('Skeleton',)),
    13: frozenset(('Fisherman',)),
    14: frozenset(('Fisherman',)),
    16: frozenset(('Monk',)),
}

# Character class (vtable offset from libg base) for each verified build and ABI.
CHARACTER_VTABLES={
    (160635013,'x86_64'):CHARACTER_VTABLE_160635013,
    (172612006,'x86_64'):CHARACTER_VTABLE_172612006,
}
# Verified (native_state -> unit names) per build and ABI. A build or ABI not listed here gets no
# extended-state decoding (fail closed).
VERIFIED_EXTENDED_STATES={
    (160635013,'x86_64'):VERIFIED_EXTENDED_STATES_160635013,
    (172612006,'x86_64'):VERIFIED_EXTENDED_STATES_172612006,
}
# CHARGING game tag in the raw flags0 word (entity_flags0_word of the build's layout: word 42 on
# 160635013, word 52 on 172612006). Schema flag F_CHARGED = 2048. 172612006 measured on the same 161
# games: flagged moving rows run at 2x walking speed (Ram 119.5 vs 59.4 units/tick, n=431/729), the bit
# rises 43-51 ticks into a run as on 160635013, and it is set on 4 of 4 Ram first tower hits (867/718/542
# HP, later hits 433 with the bit on 0 of 6).
CHARGE_FLAG_BITS={
    (160635013,'x86_64'):8,
    (172612006,'x86_64'):8,
}
CHARGE_UNITS=frozenset(('Ram','BattleRam','BattleRam_EV1','Prince','DarkPrince',
                        'DarkPrinceHero','DarkPrinceHero_Mount','DarkPrinceHero_Walking','Recruit_EV1'))

def decode_status(version,abi):
    """Whether this read's game build and ABI have the verified extended combat decode (charge, dash, jump,
    dig and the other states of VERIFIED_EXTENDED_STATES) and the CHARGING flag. abi is the snapshot's own
    explicit ABI: a read without one never gets extended states (decode_common's verified_abi)."""
    key=(version,abi)
    if abi is None:
        reason='the read carries no ABI'
    elif key not in VERIFIED_EXTENDED_STATES:
        reason=f'no verified combat profile for game build {version} ({abi})'
    else:
        reason=None
    return dict(active=reason is None,game_build=version,abi=abi,
                extended_states=key in VERIFIED_EXTENDED_STATES,charge_flag=key in CHARGE_FLAG_BITS,reason=reason)

def _verified_character(row,version,abi):
    """The row is a live character of the build's verified character class, or False."""
    vtable=CHARACTER_VTABLES.get((version,abi))
    if vtable is None:
        return False
    if 'hp' not in row or row.get('membership_matches')!=1:
        return False
    if row.get('vtable_offset')!=vtable:
        return False
    words=row.get('words',[])
    if not words or not 5000000<=words[0]<5100000:
        return False
    return True

def _extended_state_verified(row,state,version,abi):
    allowed=VERIFIED_EXTENDED_STATES.get((version,abi),{}).get(state)
    if not allowed or row.get('data_name_candidate') not in allowed:
        return False
    return _verified_character(row,version,abi)

def charge_flag_set(row,name,version,abi,flags0_word):
    """F_CHARGED for a charging unit: only on a build/ABI with a verified CHARGING bit, else False."""
    bit=CHARGE_FLAG_BITS.get((version,abi))
    if bit is None or name not in CHARGE_UNITS:
        return False
    if not _verified_character(row,version,abi):
        return False
    words=row.get('words',[])
    return len(words)>flags0_word and bool(words[flags0_word]&bit)

def word(row,offset):
    words=row.get('words',[]);index=(offset-8)//4
    if offset<8 or offset%4 or index>=len(words):raise ValueError('Combat field outside captured entity')
    value=words[index]
    return value if value<0x80000000 else value-0x100000000

def decode_common(row,version=160635010,abi='x86_64',verified_abi=None):
    layout(version,abi=abi)
    offs=build_offsets(version,abi)
    if normalize_abi(abi)!='x86_64' and not layout(version,abi=abi).get('combat_states_verified'):
        # arm64 before its recordings verify the state words: unknown, never guessed from x86_64, and never a reason
        # to refuse the whole read (an unverified word must not start a failure streak).
        try:
            native=word(row,offs['entity_state_off'])
        except ValueError:
            native=None
        return dict(state=-1,deploy_ms=-1,native_state=native,combat_profile=f'official-{version}/common-combat-v1')
    state=word(row,offs['entity_state_off']);countdown=word(row,offs['entity_deploy_off'])
    if not 0<=state<=32:raise ValueError('Native combat state outside pinned layout')
    if not -1000<=countdown<=120000:raise ValueError('Native deployment countdown outside pinned layout')
    if normalize_abi(abi)!='x86_64' and not layout(version,abi=abi).get('combat_states_verified'):
        # arm64 before its recordings verify the state words: unknown, never guessed from x86_64.
        out_state=-1
        deploy_ms=-1
    elif state in STATES:
        out_state=state
        deploy_ms=max(0,countdown)
    elif _extended_state_verified(row,state,version,verified_abi):
        out_state=state
        # Every narrow-census row in these states had signed countdown 0; never leak nonzero timers into deploy_ms.
        deploy_ms=0 if countdown==0 else -1
    else:
        out_state=-1
        deploy_ms=-1
    return dict(state=out_state,
                deploy_ms=deploy_ms,
                native_state=state,combat_profile=f'official-{version}/common-combat-v1')

def decode_targeting(row,entities_by_address,version=160635010,abi='x86_64'):
    """Native target reference plus elapsed attack and remaining load time.

    Component0 +0x10 is the reference (getter0x1109000 and setter0x1109020).
    +0x24/+0x28 are serialized and advanced as attack/load milliseconds.
    Resolve through this snapshot's entity set; never dereference an old target.
    """
    candidates=[c for c in row.get('combat_components',[]) if c.get('slot')==0]
    if not candidates:return {}
    if len(candidates)!=1:raise ValueError('Repeated targeting component')
    c=candidates[0]
    expected=layout(version,abi=abi).get('targeting_vtable')
    if not expected or c.get('vtable_offset')!=expected:return {}
    w=c.get('words',[])
    if len(w)<11:raise ValueError('Incomplete targeting component')
    owner=(w[2]+(w[3]<<32))&pointer_mask(abi)
    if owner!=int(row['address'],16):raise ValueError('Targeting owner backlink changed')
    attack=w[9] if w[9]<0x80000000 else w[9]-0x100000000
    load=w[10] if w[10]<0x80000000 else w[10]-0x100000000
    if not -1000<=attack<=3600000 or not -1000<=load<=120000:raise ValueError('Invalid targeting timer')
    ref=hex((w[4]+(w[5]<<32))&pointer_mask(abi));target=entities_by_address.get(ref)
    result=dict(attack_ms=max(0,attack),load_ms=max(0,load),target=-1,target_x=-1,target_y=-1,
                targeting_profile=f'official-{version}/targeting-v1')
    if target is not None and target['hp']>0:
        result.update(target=target['object_id'],target_x=target['x'],target_y=target['y'])
    return result
