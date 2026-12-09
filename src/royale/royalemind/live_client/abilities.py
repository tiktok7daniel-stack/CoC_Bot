"""Validated Goblinstein and Hero Ice Wizard controls for official160635010.

This decoder grants no controls by itself. Unknown/unvalidated controllers fail
closed. Charges and button state are read live, never inferred from a timer.
"""

# Live entity card identity differs from the deck ID for the hero form.
# Ice Wizard remains deck ID 26000023; its measured hero entity is 203000023.
import logging

from .game_build import layout, normalize_abi, pointer_mask

# arm64 (Mac) champion slots skipped because they did not decode, by reason: memory_play logs 'ability_slot_skipped'. On a Mac a
# bad ability read only stops that ability (nothing shown or pressed for the slot); LarryZero keeps playing its cards.
ARM64_SKIPPED_SLOTS: dict = {}

CHAMPIONS={
    'goblinstein_doctor':26000099,
    'GoblinHero_Flag_Building':203000002,
    'IceWizardHero':203000023,
    'ElectroWizardHero':203000042,
    'MiniPekkaHero':203000018,
    'KnightHero':203000000,
    'LittlePrince':26000093,
    'BerserkerHero':203000076,
    'MegaMinionHero':203000039,
    'ValkyrieHero':203000011,
    'BowlerHero':203000034,
    'MusketeerHero':203000014,
    'BalloonHero':203000006,
    'EliteArcherHero':203000062,
    'DarkPrinceHero':203000027,
    'IceGolemiteHero':203000038,
    'GiantHero':203000003,
    'WizardHero':203000017,
    'BossBandit':26000103,
    'ArcherQueen':26000072,
    'Monk':26000077,
    'GoldenKnight':26000074,
    'MightyMiner':26000065,
    'SkeletonKing':26000069,
    'BarbarianKing':26000108,
}
CHAMPION_COST={
    'goblinstein_doctor':2,
    'GoblinHero_Flag_Building':1,
    'IceWizardHero':2,
    'ElectroWizardHero':2,
    'MiniPekkaHero':1,
    'KnightHero':2,
    'LittlePrince':3,
    'BerserkerHero':3,
    'MegaMinionHero':2,
    'ValkyrieHero':3,
    'BowlerHero':2,
    'MusketeerHero':3,
    'BalloonHero':2,
    'EliteArcherHero':2,
    'DarkPrinceHero':3,
    'IceGolemiteHero':2,
    'GiantHero':2,
    'WizardHero':1,
    'BossBandit':1,
    'ArcherQueen':1,
    'Monk':1,
    'GoldenKnight':1,
    'MightyMiner':1,
    'SkeletonKing':2,
    'BarbarianKing':3,
}
CHAMPION_MAX_CHARGES={'BossBandit':2}
# Heroes whose live entity switches to a transformed character row on the same object after activation.
CHAMPION_FORMS={
    'BerserkerHero':('BerserkerHero_BearForm',),
    'DarkPrinceHero':('DarkPrinceHero_Walking',),
    'WizardHero':('WizardHero_air',),
}
# Death-spawned Hero carriers whose live object may carry 0 instead of the Hero spell card ID;
# exact name + owner + character_data pointer match still uniquely identify the live carrier.
CHAMPION_ALLOW_ZERO_CARD_ID=frozenset({'GoblinHero_Flag_Building'})
# Direct troop Heroes enabled from 16.635.8 table calibration without a full live own-side activation
# capture yet: any button-state, cooldown, charges, member-vector, card_id, form, or character_data
# mismatch fails soft (unit=-1, ready=False, calibrated=False) instead of raising ValueError and
# stopping the live match.
CHAMPION_FAIL_SOFT=frozenset({'DarkPrinceHero','IceGolemiteHero','GiantHero','WizardHero','BarbarianKing'})
# Champions added in 16.635.8-s90-bk: stay uncalibrated under the base 1466/265 schema so base-model
# decoding remains byte-identical, and activate automatically under 16.635.8-s90-bk.
SCHEMA_GATED_CHAMPIONS={'BarbarianKing':'16.635.8-s90-bk'}
# Covers BarbarianKing_Ability's 999999 ms single-charge cooldown in character_abilities.json.
CHAMPION_MAX_COOLDOWN_MS={'BarbarianKing':1000000}

def signed(x):
    return x if x<0x80000000 else x-0x100000000


def _nonzero_ptr(v):
    if v is None or isinstance(v,bool):
        return False
    try:
        return (int(v,0) if isinstance(v,str) else int(v))!=0
    except (TypeError,ValueError):
        return False


def _uncalibrated(slot,c,name,state,cooldown,configured,charges,cost=2):
    return dict(slot=slot,controller=c['address'],champion=name,unit=-1,state=state,cooldown_ms=cooldown,
                configured_cooldown_ms=configured,charges=charges,cost=cost,ready=False,calibrated=False)


def decode_abilities(world,entities,candidates,own,version=160635010,abi='x86_64',schema=None):
    result=[]
    rows={r['address']:r for r in candidates}
    units={u['address']:u for u in entities}
    profile=layout(version,abi=abi)
    for slot in (0,1):
        c=world.get(f'champion_{slot}')
        if not c:continue # older observation fixture; ability mask remains closed
        words=c.get('words',[])
        if len(words)<44 or not profile.get('champion_vtable') or c.get('vtable_offset')!=profile['champion_vtable']:
            # Not the measured champion controller (seen 2026-11-29 on a Hog deck with Hero Musketeer and two
            # evolutions stopped every attach here). Its words are never read: no ability is shown or pressed for
            # this slot, and LarryZero plays the cards.
            continue
        try:
            entry=_decode_slot(slot,c,words,world,profile,rows,units,own,abi,schema=schema)
        except ValueError as ex:
            arm=normalize_abi(abi)!='x86_64'
            if profile.get('abilities_validated') and not arm:raise   # Windows: unchanged, the read fails
            # arm64 (Mac): a mismatch skips this slot like an unknown controller instead of failing the whole read, even
            # with abilities validated (2026-12-04): nothing is shown or pressed for it, the cards keep playing.
            if arm:
                reason=str(ex) or type(ex).__name__
                if reason not in ARM64_SKIPPED_SLOTS:
                    logging.getLogger(__name__).warning('arm64 ability slot skipped: %s',reason)
                ARM64_SKIPPED_SLOTS[reason]=ARM64_SKIPPED_SLOTS.get(reason,0)+1
            continue
        if entry is not None:result.append(entry)
    return result


def _decode_slot(slot,c,words,world,profile,rows,units,own,abi,schema=None):
    if hex((words[8]+(words[9]<<32))&pointer_mask(abi))!=world['player_address']:raise ValueError('Champion owner backlink changed')
    state=words[38];cooldown,configured,charges=words[30],words[31],signed(words[32])
    name=c.get('character_name')
    soft=name in CHAMPION_FAIL_SOFT
    max_cd=CHAMPION_MAX_COOLDOWN_MS.get(name,120000)
    if state not in (0,1,2,3,4,6,7,8,9,10,11,12,13):
        if soft:return _uncalibrated(slot,c,name,state,cooldown,configured,charges,cost=CHAMPION_COST[name])
        raise ValueError('Unknown champion button state')
    if not 0<=cooldown<=configured<=max_cd or not -1<=charges<=10:
        if soft:return _uncalibrated(slot,c,name,state,cooldown,configured,charges,cost=CHAMPION_COST[name])
        raise ValueError('Invalid champion resource state')
    members=c.get('members')
    if members is None or len(members)>1:
        if soft:return _uncalibrated(slot,c,name,state,cooldown,configured,charges,cost=CHAMPION_COST[name])
        raise ValueError('Unvalidated champion member vector')
    if state==0 and not members and name is None:return None
    req_schema=SCHEMA_GATED_CHAMPIONS.get(name)
    if name not in CHAMPIONS or (req_schema is not None and schema!=req_schema):
        # A champion or hero not yet validated live (or outside the active model schema): shown, never pressed.
        return _uncalibrated(slot,c,name,state,cooldown,configured,charges)
    uid=-1
    if members:
        address=members[0];u=units.get(address);row=rows.get(address)
        transformed=u is not None and u['name'] in CHAMPION_FORMS.get(name,())
        card_ok=u is not None and (u['card_id']==CHAMPIONS[name] or (name in CHAMPION_ALLOW_ZERO_CARD_ID and u['card_id']==0))
        if not u or not row or u['owner']!=own or (u['name']!=name and not transformed) or not card_ok:
            if soft:return _uncalibrated(slot,c,name,state,cooldown,configured,charges,cost=CHAMPION_COST[name])
            raise ValueError('Champion member not in own live world')
        if not transformed and (not _nonzero_ptr(c.get('character_data')) or row.get('data_address')!=c.get('character_data')):
            if soft:return _uncalibrated(slot,c,name,state,cooldown,configured,charges,cost=CHAMPION_COST[name])
            raise ValueError('Champion data identity changed')
        if u['hp']>0:uid=u['object_id']
    # Only live-verified finite-charge forms are enabled (unlimited charges==-1 never arm).
    allowed=profile.get('validated_champions')
    max_charges=CHAMPION_MAX_CHARGES.get(name,1)
    ready=profile['abilities_validated'] and (allowed is None or name in allowed) and slot==0 and state==2 and cooldown==0 and 1<=charges<=max_charges and uid>=0
    return dict(slot=slot,controller=c['address'],champion=name,unit=uid,state=state,
                cooldown_ms=cooldown,configured_cooldown_ms=configured,charges=charges,cost=CHAMPION_COST[name],ready=ready)
