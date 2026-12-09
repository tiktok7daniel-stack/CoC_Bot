"""Observed enemy troop/building cards in the existing enemy-play token group.

Classic waits for the deployment on the board. Experimental early timing uses
receipt instead. Cast forms are identified when a distinctive body is visible.
"""
from .game_build import layout

# Game data 16.635.8. For each troop/building's enabled EvolvedSpells,
# these are the cast's SummonCharacter and SummonCharactersList entries
# that differ from the base cast. Unlinked placeholder casts are excluded.
VARIANT_CAST_BY_UNIT = {
    "AngryBarbarian_EV1": "AngryBarbarians_EV1",
    "AngryBarbarian_EV1_2": "AngryBarbarians_EV1",
    "Archer_EV1": "Archer_EV1",
    "AxeMan_EV1": "AxeMan_EV1",
    "BabyDragon_EV1": "BabyDragon_EV1",
    "BalloonHero": "Balloon_hero",
    "Barbarian_EV1": "Barbarians_EV1",
    "Bat_EV1": "Bats_EV1",
    "BattleRam_EV1": "BattleRam_EV1",
    "BerserkerHero": "Berserker_hero",
    "BlowdartGoblin_EV1": "BlowdartGoblin_EV1",
    "Bomber_EV1": "Bomber_EV1",
    "BowlerHero": "Bowler_hero",
    "Cannon_EV1": "Cannon_EV1",
    "DarkPrinceHero": "DarkPrince_hero",
    "ElectroGiant_EV1": "ElectroGiant_EV1",
    "ElectroWizardHero": "ElectroWizard_hero",
    "EliteArcherHero": "EliteArcher_hero",
    "Firecracker_EV1": "Firecracker_EV1",
    "Furnace_EV1": "FirespiritHut_EV1",
    "Ghost_EV1": "Ghost_EV1",
    "GiantHero": "Giant_hero",
    "Giant_EV1": "Giant_EV1",
    "GoblinCage_EV1_TEMPNAME": "GoblinCage_EV1",
    "GoblinDrill_EV1_Dig": "GoblinDrill_EV1",
    "GoblinGiant_EV1": "GoblinGiant_EV1",
    "GoblinHero": "Goblins_hero",
    "Hunter_EV1": "Hunter_EV1",
    "IceGolemiteHero": "IceGolemite_hero",
    "IceSpirits_EV1": "IceSpirits_EV1",
    "IceWizardHero": "IceWizard_hero",
    "InfernoDragon_EV1": "InfernoDragon_EV1",
    "KnightHero": "Knight_hero",
    "Knight_EV1": "Knight_EV1",
    "MegaKnight_EV1": "MegaKnight_EV1",
    "MegaMinionHero": "MegaMinion_hero",
    "MiniPekkaHero": "MiniPekka_hero",
    "MinionHorde_EV1": "MinionHorde_EV1",
    "Mortar_EV1": "Mortar_EV1",
    "MusketeerHero": "Musketeer_hero",
    "Musketeer_EV1": "Musketeer_EV1",
    "Pekka_EV1": "Pekka_EV1",
    "Princess_EV1": "Princess_EV1",
    "RageBarbarian_EV1": "RageBarbarian_EV1",
    "Recruit_EV1": "RoyalRecruits_EV1",
    "RoyalGiant_EV1": "RoyalGiant_EV1",
    "RoyalHog_EV1": "RoyalHogs_EV1",
    "SkeletonArmy_EV1_General": "SkeletonArmy_EV1",
    "SkeletonArmy_EV1_Soldier": "SkeletonArmy_EV1",
    "SkeletonBalloon_EV1": "SkeletonBalloon_EV1",
    "Skeleton_EV1": "Skeletons_EV1",
    "Tesla_EV1": "Tesla_EV1",
    "TombstoneHero": "Tombstone_hero",
    "TombstoneHero_Monster_Passive": "Tombstone_hero",
    "TombstoneHero_visual_dummy": "Tombstone_hero",
    "ValkyrieHero": "Valkyrie_hero",
    "Valkyrie_EV1": "Valkyrie_EV1",
    "Wallbreaker_EV1": "Wallbreakers_EV1",
    "Witch_EV1": "Witch_EV1",
    "WizardHero": "Wizard_hero",
    "Wizard_EV1": "Wizard_EV1",
    "electro_dragon_ev1": "ElectroDragon_EV1",
}


def visible_variant(unit_name):
    cast = VARIANT_CAST_BY_UNIT.get(unit_name)
    if cast is None:
        return None
    card, _, suffix = cast.rpartition("_")
    return card, cast, 1 if suffix == "EV1" else 2


class EarlyPlays:
    def __init__(self,confirm_on_board=False):
        self.key=None;self.seen=set();self.history=[];self.total=0
        self.confirm_on_board=confirm_on_board
        self.pending=[]
        self.observed_entities=set()


    def update(self,s,queue):
        key=(s['pid'],s['state_address'],s['world_address'])
        if self.key is None:self.key=key
        if self.key!=key:raise ValueError('Early deployment world changed')
        if queue.get('tick')!=s['tick']:raise ValueError('Deployment queue crossed simulation tick')
        fresh=[]
        for c in queue.get('entries',[]):
            if c.get('vtable_offset')!=layout(s.get('game_version',160635010),abi=s.get('abi') or 'x86_64')['deployment_vtable'] or c.get('owner')!=1-s['own']:continue
            cid=c.get('card_id') or -1;name=c.get('card_name')
            # Spell launch/landing/hidden-point rules are not calibrated yet.
            if cid//1000000 not in (26,27) or not name:continue
            if not 0<=c['x']<=18000 or not 0<=c['y']<=32000:
                if self.confirm_on_board:continue
                raise ValueError('Invalid pending deployment coordinates')
            ct=c['command_tick_candidate']
            if not 0<=s['tick']-ct<=22:continue
            identity=(c['address'],ct,cid,c['x'],c['y'])
            if identity in self.seen:continue
            self.seen.add(identity)
            x,y=(c['x'],32000-c['y']) if s['own']==1 else (18000-c['x'],c['y'])
            event=dict(identity=list(identity),card=name,card_id=cid,x=x,y=y,
                first_tick=s['tick'],first_host_ns=s['ended_ns'],command_tick_candidate=ct,
                raw_x=c['x'],raw_y=c['y'],owner=c['owner'],form=-1,cast=-1,kind=1,flags=3)
            fresh.append(event)
        if self.confirm_on_board:fresh=self.confirm(s,fresh)
        self.total+=len(fresh)
        self.history=[*reversed(fresh),*self.history][:8]
        return fresh

    def confirm(self,s,fresh):
        # The normal Classic policy sees a placement only after the matching
        # deploying troop or building appears on the board.
        self.pending.extend(fresh)
        opponents=[u for u in s['entities'] if u['owner']!=s['own']]
        deploying=[u for u in opponents if u['state']==4 and u['object_id'] not in self.observed_entities]
        self.observed_entities.update(u['object_id'] for u in opponents)
        confirmed=[];pending=[]
        for p in self.pending:
            if s['tick']-p['command_tick_candidate']>32:continue
            for unit in deploying:
                if abs(unit['x']-p['raw_x'])>2000 or abs(unit['y']-p['raw_y'])>2000:
                    continue
                variant = visible_variant(unit.get('name'))
                if variant:
                    card, cast, form = variant
                    if card != p['card']:
                        continue
                elif unit['card_id'] == p['card_id']:
                    cast, form = -1, -1
                else:
                    continue
                deploying.remove(unit)
                confirmed.append(dict(p, cast=cast, form=form, first_tick=s['tick'], first_host_ns=s['ended_ns']))
                break
            else:
                pending.append(p)
        self.pending=pending
        return confirmed

    def encode(self,raw,encoder,s):
        for index,p in enumerate(self.history):
            if p['card'] not in encoder.ids:continue
            age=max(1,s['tick']-p['first_tick'])
            for field,value in dict(enemy_play_card=encoder.ids[p['card']],enemy_play_cast=encoder.ids.get(p['cast'],-1),
                enemy_play_form=p['form'],enemy_play_ticks=age,enemy_play_x=p['x'],enemy_play_y=p['y'],
                enemy_play_kind=1,enemy_play_flags=3,enemy_play_point_ticks=age).items():
                raw[encoder.h[field][index]]=value
        raw[encoder.h['enemy_play_count'][0]]=self.total
