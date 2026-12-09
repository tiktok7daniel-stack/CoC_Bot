"""Visible spell-flight observations; native destination fields are never decoded.

Layout calibrated on official x86_64 160635013 recordings. Other builds/forms
remain unsupported. Position is the moving ground-plane position used by schema 4.
"""
import math
import json
from .data_files import data_path
from .game_build import build_offsets, field_verified, layout
from .schema_tables import S90_BK_SCHEMA, normalize_schema, spell_observers_data

_CALIBRATED_VERSIONS=frozenset((160635013,172612006))
REGISTRY=json.loads(data_path('spell-observers-16.635.8.json').read_text())
LABELS={entry['public_name']:entry['label'] for group in ('projectiles','areas') for entry in REGISTRY[group].values()}
_EXTRA_LABELS={'BarbarianKing_Pull_AeO':'Barbarian King','BarbarianKing_Damage_AeO':'Barbarian King'}


def _vtable(version, key, abi='x86_64'):
    try:
        return layout(version, abi=abi).get(key)
    except ValueError:
        return None


def decode(row,version,tick,abi='x86_64',verified_abi=None,schema=None):
    if version not in _CALIBRATED_VERSIONS or 'hp' in row:return None
    registry=REGISTRY if normalize_schema(schema)!=S90_BK_SCHEMA else spell_observers_data(S90_BK_SCHEMA)
    name=row.get('data_name_candidate');profile=registry['projectiles'].get(name);kind=3
    if profile is None:profile=registry['areas'].get(name);kind=4
    if name=='Deflect':profile={'public_name':'Deflect','radius':1500,'card_id':26000077}
    if profile is None:return None
    if 'versions' in profile and version not in profile['versions']:return None
    if 'abis' in profile and verified_abi not in profile['abis']:return None
    words=row.get('words',[])
    expected=_vtable(version,'projectile_vtable' if kind==3 else 'area_effect_vtable',abi)
    # Released/transitional non-health objects are not the calibrated class.
    if not expected or row.get('vtable_offset')!=expected:return None
    offs=build_offsets(version,abi)
    owner_w,x_w,y_w,born_w,card_w=offs['entity_owner_word'],offs['entity_x_word'],offs['entity_y_word'],offs['entity_born_word'],offs['entity_card_word']
    if len(words)<=card_w:raise ValueError('Visible spell layout changed')
    oid,owner,x,y,born,card=words[0],words[owner_w],words[x_w],words[y_w],words[born_w],words[card_w]
    x=x if x<0x80000000 else x-0x100000000;y=y if y<0x80000000 else y-0x100000000
    if born==0xffffffff:born=None  # rolling/child effects have no command tick
    if card!=profile['card_id']:return None  # an uncalibrated caster/form, never guess
    minimum=4000000 if kind==3 else 3000000
    if not (minimum<=oid<minimum+100000 and owner in (0,1) and -5000<=x<=23000 and -5000<=y<=37000
            and (born is None or 0<=born<=tick and (kind==4 or tick-born<=200))):
        raise ValueError('Visible spell identity or position changed')
    if row.get('membership_matches')!=1:raise ValueError('Visible projectile left the current object vector')
    level=-1;time_left_ms=-1 if kind==4 else 0
    ae_lvl_w,ae_time_w=offs['entity_ae_level_word'],offs['entity_ae_time_word']
    # Area-effect objects store 0-based level and remaining duration ms at ae_lvl_w / ae_time_w.
    if kind==4 and len(words)>ae_time_w and field_verified(version,abi,'area_effect_timers'):
        if 0<=words[ae_lvl_w]<=19:level=words[ae_lvl_w]+1
        if 0<=words[ae_time_w]<=1000000:time_left_ms=words[ae_time_w]
    return dict(object_id=oid,name=profile['public_name'],owner=owner,x=x,y=y,spawn_tick=born,
                card_id=card,kind=kind,radius=profile.get('radius',0),level=level,time_left_ms=time_left_ms,
                profile=f'official-{version}/spell-flight-v1')


# Placed bombs: a non-health object of its own class (vtable 0x1b165b8) with the same word layout as a spell
# (owner 28, x 29, y 30, caster card 41). Calibrated on live Giant Skeleton, Balloon, Hero Balloon, Bomb Tower,
# and Mighty Miner bombs, official 160635013 (2026-11-23 / 2026-11-25, sessions 47add6a4, fed1bda6, f1c4b5e4).
# Cloned troops (GiantSkeleton, Balloon, BalloonHero) stamp Clone's card_id (28000013) on their death bomb.
CLONE_CARD_ID=28000013
BOMBS={
    'GiantSkeletonBomb':dict(card_id=26000020,vtable='0x1b165b8',cloneable=True),
    'BalloonBomb':dict(card_id=26000006,vtable='0x1b165b8',cloneable=True),
    'BalloonHero_Bomb':dict(card_id=203000006,vtable='0x1b165b8',cloneable=True),
    'BombTowerBomb':dict(card_id=27000004,vtable='0x1b165b8',cloneable=False),
    'MightyMinerBomb':dict(card_id=26000065,vtable='0x1b165b8',cloneable=False),
}


def decode_bomb(row,version,tick,abi='x86_64'):
    """A dropped bomb as a plain position record, or None for anything not calibrated."""
    if version not in _CALIBRATED_VERSIONS or 'hp' in row:return None
    profile=BOMBS.get(row.get('data_name_candidate'))
    expected=_vtable(version,'bomb_vtable',abi)
    if profile is None or not expected or row.get('vtable_offset')!=expected:return None
    offs=build_offsets(version,abi)
    owner_w,x_w,y_w,card_w=offs['entity_owner_word'],offs['entity_x_word'],offs['entity_y_word'],offs['entity_card_word']
    words=row.get('words',[])
    if len(words)<=card_w:raise ValueError('Visible bomb layout changed')
    oid,owner,x,y,card=words[0],words[owner_w],words[x_w],words[y_w],words[card_w]
    x=x if x<0x80000000 else x-0x100000000;y=y if y<0x80000000 else y-0x100000000
    is_clone=bool(profile.get('cloneable')) and card==CLONE_CARD_ID
    if card!=profile['card_id'] and not is_clone:return None
    if not (5000000<=oid<5100000 and owner in (0,1) and -5000<=x<=23000 and -5000<=y<=37000):
        raise ValueError('Visible bomb identity or position changed')
    if row.get('membership_matches')!=1:raise ValueError('Visible bomb left the current object vector')
    return dict(object_id=oid,name=row['data_name_candidate'],owner=owner,x=x,y=y,card_id=card,is_clone=is_clone)


# A hero's ability that throws something shows up as a projectile of the hero's own card. The Bowler hero's
# catapult (BowlerHero_SiegeProjectile, a volley about every 38 ticks) is the first calibrated one: the same
# layout as a spell projectile, caster card 203000034 (the hero entity), seen live on official 160635013, 2026-11-23.
# Training stamps the ability when its command runs (runs/coord/hero-abilities-crforge.md, 1.2), not at the first effect.
# The Bowler cannot attack for 2300 ms after that (3.5), so its first shot comes ABILITY_LEAD_TICKS (46) later.
ABILITY_FLIGHTS={'BowlerHero_SiegeProjectile':dict(card_id=203000034,hero='BowlerHero',lead_ticks=46),
                 'BowlerHero_SiegeProjectile_CloseRange':dict(card_id=203000034,hero='BowlerHero',lead_ticks=46)}


def decode_ability_flight(row,version,abi='x86_64'):
    """One shot of a hero ability as (owner, hero name), or None for anything not calibrated."""
    if version not in _CALIBRATED_VERSIONS or 'hp' in row:return None
    profile=ABILITY_FLIGHTS.get(row.get('data_name_candidate'))
    expected=_vtable(version,'projectile_vtable',abi)
    if profile is None or not expected or row.get('vtable_offset')!=expected:return None
    offs=build_offsets(version,abi)
    owner_w,x_w,y_w,card_w=offs['entity_owner_word'],offs['entity_x_word'],offs['entity_y_word'],offs['entity_card_word']
    words=row.get('words',[])
    if len(words)<=card_w:raise ValueError('Visible ability layout changed')
    oid,owner,x,y,card=words[0],words[owner_w],words[x_w],words[y_w],words[card_w]
    x=x if x<0x80000000 else x-0x100000000;y=y if y<0x80000000 else y-0x100000000
    if card!=profile['card_id']:return None
    if not (4000000<=oid<4100000 and owner in (0,1) and -5000<=x<=23000 and -5000<=y<=37000):
        raise ValueError('Visible ability identity or position changed')
    if row.get('membership_matches')!=1:raise ValueError('Visible ability left the current object vector')
    return dict(object_id=oid,name=row['data_name_candidate'],owner=owner,x=x,y=y,hero=profile['hero'],lead_ticks=profile['lead_ticks'])


def predict(first,now,targets):
    """Port of modern/aim_predict.py:predict @ 2152559ed5f9d982807bd41db5bf1d98a641a2fb
    in the owner's clash-royale-rl repo. Geometry only; no destination input.
    """
    fx,fy=first;px,py=now;dx,dy=px-fx,py-fy
    norm=math.hypot(dx,dy)
    if norm==0:return None
    ux,uy=dx/norm,dy/norm;best=None;best_t=None
    for tx,ty,radius in targets:
        cx,cy=tx-px,ty-py;along=cx*ux+cy*uy
        off2=cx*cx+cy*cy-along*along
        if off2>radius*radius:continue
        half=math.sqrt(max(0,radius*radius-off2));t_in,t_out=along-half,along+half
        if t_out<0:continue
        distance=max(t_in,0.)
        if best_t is None or distance<best_t:best,best_t=(int(tx),int(ty)),distance
    return best


class FlightView:
    """Visible paths/active areas. Only Barrel predicts a building destination."""
    def __init__(self):self.seen={}

    def update(self,rows,targets,tick):
        live=set();flights=[]
        for row in rows:
            oid=row['id'];live.add(oid);x,y=row['x'],row['y']
            fx,fy,first_tick=self.seen.setdefault(oid,(x,y,tick))
            direction=None;prediction=None
            is_area=row.get('kind',3)==4
            if not is_area and tick-first_tick>=5 and (x,y)!=(fx,fy):
                dx,dy=x-fx,y-fy;length=math.hypot(dx,dy)
                # Direction ray clipped to the arena, not a claimed landing point.
                distance=5000.
                if dx>0:distance=min(distance,(18000-x)/(dx/length))
                if dx<0:distance=min(distance,-x/(dx/length))
                if dy>0:distance=min(distance,(32000-y)/(dy/length))
                if dy<0:distance=min(distance,-y/(dy/length))
                distance=max(0,distance)
                direction=dict(x=round(x+dx/length*distance),y=round(y+dy/length*distance))
                if row['name'].startswith('GoblinBarrelSpell'):prediction=predict((fx,fy),(x,y),targets)
            # crforge LadderEnv keeps aim_x=aim_y=-1 (UNKNOWN) on enemy king-launched spell projectiles;
            # keep prediction in the UI/telemetry flight summary only without mutating the policy row.
            flights.append(dict(id=oid,name=row['name'],label=LABELS.get(row['name'],_EXTRA_LABELS.get(row['name'],row['name'])),
                                kind='area' if is_area else 'flight',radius=row.get('radius',0),x=x,y=y,direction=direction,
                                prediction=None if prediction is None else dict(x=prediction[0],y=prediction[1]),
                                landingKnown=is_area,source='visible_effect' if is_area else 'visible_trajectory',tick=tick))
        self.seen={key:value for key,value in self.seen.items() if key in live}
        return flights


# Other heroes' abilities leave a mark of their own in the object list: an area effect, a placed dummy or a projectile
# that only the ability makes. Seen live on official 160635013 (2026-11-23, 245 logged games); each is stamped like the
# Bowler's, `lead_ticks` before the first sighting (the command's run tick, hero-abilities-crforge.md 1.2). Where the
# lead is a guess it is the smallest the hero's data allows. Heroes with no mark (Electro Wizard, Mini P.E.K.K.A,
# Berserker, Giant, Ice Golem, Mega Minion) are not decoded for the enemy; unlike the flights these rows are never taken
# out of the ordinary spell decoding and a mismatch is skipped, not an error.
_MARK_CLASSES={'0x1b163a0':3000000,'0x1b16d48':4000000,'0x1b165b8':5000000}
ABILITY_MARKERS={
    'ValkyrieHero_AEO':dict(hero='ValkyrieHero',card_id=203000011,vtable='0x1b163a0',lead_ticks=0),            # first spin pulse; the charge before it varies
    'Knight_hero_TauntAEO':dict(hero='KnightHero',card_id=203000000,vtable='0x1b163a0',lead_ticks=2),         # measured 2026-11-24 (game c2fe17bc/game-0001): button went ready -> used (state 6, charge 0, -2 elixir) at t3552 and TauntAEO first showed 2 ticks later, t3554
    'IceWizardHero_FreezeAeo_Dummy':dict(hero='IceWizardHero',card_id=203000023,vtable='0x1b163a0',lead_ticks=6),  # measured 2026-11-24 (game 10532f60/game-0002): the button went ready -> pressed (state 7, charge 0) at t3452 and the freeze dummy first showed 6 ticks later, t3458 (state 6 too)
    'SkeletonTrooper_Landing_AEO':dict(hero='BalloonHero',card_id=203000006,vtable='0x1b163a0',lead_ticks=5),   # measured 2026-11-24 (1a89f11c/game-0004): t2722 -> t2727
    'Musketeer_hero_DummyBuilding':dict(hero='MusketeerHero',card_id=203000014,vtable='0x1b165b8',lead_ticks=3),  # measured 2026-11-24 (1a89f11c/game-0003): t704 -> t707
    'BarbLogHeroProjectileReRolling':dict(hero='BarbLogBarbarianHero',card_id=28000015,vtable='0x1b16d48',lead_ticks=1),
    'EliteArcherHero_Ability_Power_Shot_Projectile_Middle':dict(hero='EliteArcherHero',card_id=203000062,vtable='0x1b16d48',lead_ticks=19),
    'IceGolemiteHero_Damage_AEO':dict(hero='IceGolemiteHero',card_id=203000038,vtable='0x1b163a0',lead_ticks=0),
}
ABILITY_MARKERS_S90_BK={
    'BarbarianKing_Pull_AeO':dict(hero='BarbarianKing',card_id=26000108,vtable='0x1b163a0',lead_ticks=6),
}
# The ability turns the hero into another row on the same object id; the first sighting of that row is the stamp.
ABILITY_FORMS={'DarkPrinceHero_Walking':0,'WizardHero_air':0,'TombstoneHero_Monster_Active':0,'BerserkerHero_BearForm':5}


def decode_ability_marker(row,version,abi='x86_64',schema=None):
    """A mark that a hero's ability ran, as (owner, hero name), or None. Never raises."""
    if version not in _CALIBRATED_VERSIONS or 'hp' in row:return None
    name=row.get('data_name_candidate')
    profile=ABILITY_MARKERS.get(name)
    if profile is None and normalize_schema(schema)==S90_BK_SCHEMA:
        profile=ABILITY_MARKERS_S90_BK.get(name)
    if profile is None:return None
    vt_key={'0x1b163a0':'area_effect_vtable','0x1b16d48':'projectile_vtable','0x1b165b8':'bomb_vtable'}[profile['vtable']]
    expected=_vtable(version,vt_key,abi)
    if not expected or row.get('vtable_offset')!=expected:return None
    try:
        offs=build_offsets(version,abi)
    except ValueError:
        return None
    owner_w,card_w=offs['entity_owner_word'],offs['entity_card_word']
    words=row.get('words',[])
    if len(words)<=card_w or words[card_w]!=profile['card_id'] or words[owner_w] not in (0,1):return None
    low=_MARK_CLASSES[profile['vtable']]
    if not low<=words[0]<low+100000:return None
    return dict(object_id=words[0],name=row['data_name_candidate'],owner=words[owner_w],x=0,y=0,hero=profile['hero'],lead_ticks=profile['lead_ticks'])
