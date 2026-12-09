"""Feeds the enemy's plays to EnemyView (training's rules) once the screen shows them, never before.

The observer's deployment queue holds each side's play commands, the enemy's included, from the
moment they are given: up to 20 ticks before the play runs and the screen shows anything. This
module keeps the enemy's commands to itself until then:

- a troop or building play is reported once a unit of it stands on the board (a new enemy unit of
  that card, or its evolved / hero body, near the placed point);
- an area, thrown or king-launched spell, and a tunnelling card, at its run (command tick + 20,
  training's PLAY_DELAY_TICKS); EnemyView itself then withholds what training withholds (a launched
  spell's point until it lands, a tunnelling card until its unit surfaces).

Each play is dated at its run (command tick + 21, the first observation that shows it), as
training dates it. ``delays`` records, for troops, how many ticks after the command the unit was
first seen, so the 20-tick run delay can be checked on the live client.
"""
import math

from .barrel_landing import BarrelLandings
from .early_plays import visible_variant
from .enemy_view import EnemyView, EnemyPlay, FORM_EVOLVED, PLAY_LAUNCHED, PLAY_TROOP, PLAY_TUNNEL
from .game_build import layout
from .tower_types import ARENA_TOWERS, KING_TOWERS

RUN_DELAY = 20      # training's PLAY_DELAY_TICKS
GIVE_UP = 32        # a troop play whose unit was never matched is reported anyway after this
MIRROR_LINE = 700   # game units: a projectile flying at a Mirror's point passes this close to it
NEAR = 2500         # game units between the placed point and a unit of the play

# G-813: an evolved area spell the deployment queue cannot tell from its base form (both carry the base card's id).
# The screen tells them apart by the evolved cast's own area objects, placed at the played point when the play runs
# (crforge: Zap_EV1 at the run, DummyZap_EV1_Visual 1 tick later, the second pulse Zap_EV1_SpawnAOE_medium 29 ticks
# later). Card -> (evolved cast row, its area objects). Training writes such a play as cast Zap_EV1, form 1.
EVOLVED_AREAS = {'Zap': ('Zap_EV1', frozenset(('Zap_EV1', 'DummyZap_EV1_Visual', 'Zap_EV1_SpawnAOE_medium')))}
AREA_NEAR = 1000    # game units between the placed point and an area object of the same play
AREA_FOLLOW = 40    # ticks after the run in which a matched cast's later area objects still appear (+29 in the tables)

# Vision-mode reverse map from YOLO entity/projectile names to EnemyView card rows.
# Entries may be 'CardName' or ('CardName', 'CastName', form).
VISION_UNIT_TO_CARD = {
    'ArrowsSpell': 'Arrows',
    'BarbLogBarbarianHero': ('BarbLog', 'BarbLog_hero', 2),
    'BarbLogProjectile': 'BarbLog',
    'BarbLogProjectileRolling': 'BarbLog',
    'BarrelGoblin': 'GoblinBarrel',
    'BerserkerHero_BearForm': ('Berserker', 'Berserker_hero', 2),
    'BrokenCannon': 'MovingCannon',
    'BushGoblin': 'SuspiciousBush',
    'DarkMagicAOE': 'DarkMagic',
    'DarkPrinceHero_Mount': ('DarkPrince', 'DarkPrince_hero', 2),
    'DeliveryRecruit': 'RoyalDelivery',
    'EarthquakeHiddenDamage': 'Earthquake',
    'ElixirCollector': 'Elixir Collector',
    'ElixirGolem1': 'ElixirGolem',
    'FireballSpell': 'Fireball',
    'Furnace_rework': 'FirespiritHut',
    'GoblinBarrelSpell': 'GoblinBarrel',
    'GoblinBarrelSpell_EV1': ('GoblinBarrel', 'GoblinBarrel_EV1', 1),
    'GoblinBrawler': 'GoblinCage',
    'GoblinCage_EV1_GoblinBrawler': ('GoblinCage', 'GoblinCage_EV1', 1),
    'GoblinDrillDig': 'GoblinDrill',
    'GoblinHut_Rework': 'GoblinHut',
    'Goblin_Stab': 'Goblins',
    'Graveyard_rework': 'Graveyard',
    'HealSpirit': 'Heal',
    'LogProjectile': 'Log',
    'LogProjectileRolling': 'Log',
    'MiniZapMachine': 'MiniSparkys',
    'Ram': 'RamRider',
    'RascalBoy': 'Rascals',
    'RascalGirl': 'Rascals',
    'Recruit': 'RoyalRecruits',
    'RocketSpell': 'Rocket',
    'RoyalDeliveryArea': 'RoyalDelivery',
    'RoyalHog_EV1_Grounded': ('RoyalHogs', 'RoyalHogs_EV1', 1),
    'SnowballSpell': 'Snowball',
    'SpearGoblin': 'SpearGoblins',
    'ThreeMusketeer_Rework_Character_1': 'ThreeMusketeers',
    'ThreeMusketeer_Rework_Character_2': 'ThreeMusketeers',
    'ThreeMusketeer_Rework_Character_3': 'ThreeMusketeers',
    'Vines_AeO': 'Vines',
    'Zap_EV1': ('Zap', 'Zap_EV1', 1),
    'goblinstein': 'Goblinstein',
    'goblinstein_doctor': 'Goblinstein',
}

# Death-spawns, spawner children, and normal attack projectiles never billed as standalone cards.
VISION_SKIP_NAMES = frozenset({
    'Golemite', 'LavaPups', 'ElixirGolem2', 'ElixirGolem4', 'BalloonBomb', 'BalloonHero_Bomb',
    'BombTowerBomb', 'GiantSkeletonBomb', 'Witch_EV1_Healing_Skeleton', 'Witch_EV1_Skeleton_Interval',
    'SkeletonKingSkeleton', 'TombstoneHeroSkeleton', 'TombstoneHero_Monster_Active',
    'Ghost_EV1_Summon_Left', 'Ghost_EV1_Summon_Right', 'SpearGoblinGiant', 'SpearGoblinGiant_EV1',
    'SpearGoblin_Dummy', 'GoblinDummy', 'Goblin_dummy', 'VoodooHog', 'BarbarianRage',
    'RageBarbarianEvoGhost', 'Graveyard_rework_Skeleton', 'GoblinHero_Flag_Building',
    'IceWizardHeroFloatingCube', 'IceWizardHero_IceCube', 'PhoenixEgg', 'SkeletonArmy_EV1_Spectral',
    'DummyZap_EV1_Visual', 'Zap_EV1_SpawnAOE_medium',
})

# Child unit card -> parent enemy cards that spawn it continuously/on death (avoid double-billing).
VISION_SPAWNER_PARENTS = {
    'Skeletons': frozenset({'Witch', 'Tombstone', 'Graveyard', 'SkeletonBalloon', 'SkeletonKing'}),
    'Bats': frozenset({'DarkWitch'}),
    'FireSpirits': frozenset({'FirespiritHut'}),
    'SpearGoblins': frozenset({'GoblinHut', 'GoblinGiant', 'GoblinGang'}),
    'Goblins': frozenset({'GoblinBarrel', 'GoblinDrill', 'GoblinGang', 'Mortar'}),
    'Barbarians': frozenset({'BattleRam', 'BarbLog'}),
    'Minions': frozenset({'MinionGiant'}),
}


# Cards that can legally spawn on our half of the arena (all other enemy troops/buildings
# spawn on the enemy half; a re-detected troop on our half is an existing unit after a blink).
VISION_ANYWHERE_CARDS = frozenset({
    'GoblinBarrel', 'Graveyard', 'Miner', 'GoblinDrill', 'Fireball', 'Arrows', 'Poison',
    'Rocket', 'Snowball', 'Lightning', 'Zap', 'Freeze', 'Rage', 'Earthquake', 'Tornado',
    'Vines', 'DarkMagic', 'Log', 'BarbLog', 'RoyalDelivery',
})


class EnemyFeed:
    def __init__(self, seat, vocabulary, data=None):
        self.seat = seat
        self.enemy = 1 - seat
        self.view = EnemyView(seat, data=data, vocabulary=vocabulary)
        self.commands = {}
        self.reported = set()
        self.seen_units = set()
        self.claimed = set()
        self.delays = []
        self.flights = {}
        self.barrels = BarrelLandings(self.view.enemy_king)  # memory path: enemy barrel landings, public data only
        self._barrel_cards = set()       # card ids of the enemy's Goblin Barrel plays (their projectiles carry it)
        self._barrel_goblins = set()     # BarrelGoblins already passed to barrels (once visible, never while hidden)
        self.played = []                # (lo, hi, card name or None if unreadable): the enemy's commands but Mirrors,
                                        # command tick in [lo, hi]
        self._area_seen = {}            # enemy evolved-area object id -> tick first read (EVOLVED_AREAS)
        self._area_claimed = set()      # those already matched to a play: never a second play's
        self._area_casts = []           # (x, y, run, names) of the evolved area plays matched: their later objects
        # Vision-mode enemy play inference state (unused in Memory mode).
        self._vis_unit_seen = {}        # oid -> dict(name, first_tick, count, x, y, billed)
        self._vis_recent_plays = []     # list of (tick, card, x, y)
        self._vis_parent_last = {}      # card -> last tick an enemy parent spawner was active
        self._vis_billed_projs = set()  # projectile object_ids already reported

    def resync_clock(self, tick):
        """Align enemy view and feed tick state after a confirmed lockstep clock rollback."""
        tick = int(tick)
        self.view.resync_clock(tick)
        self._barrel_goblins -= self.barrels.resync(tick)
        for index, fl in list(self.flights.items()):
            if fl.get('mirror'):
                del self.flights[index]     # its evidence window would move onto other plays: withheld
            elif fl.get('run', 0) > tick:
                fl['run'] = tick
        for rec in self._vis_unit_seen.values():
            if rec.get('first_tick', 0) > tick:
                rec['first_tick'] = tick
        for card, last_t in list(self._vis_parent_last.items()):
            if last_t > tick:
                self._vis_parent_last[card] = tick
        self._vis_recent_plays = [
            (min(pt, tick), pc, px, py) for pt, pc, px, py in self._vis_recent_plays
        ]
        self._area_seen = {oid: min(t, tick) for oid, t in self._area_seen.items()}
        self._area_casts = [(x, y, min(run, tick), n) for x, y, run, n in self._area_casts]

    def _resolve_vision_card(self, name):
        """Map a detected enemy entity or spell name to (card, cast, form) in EnemyView.cards."""
        if not name or name in ARENA_TOWERS or name in VISION_SKIP_NAMES:
            return None
        variant = visible_variant(name)
        if variant:
            card, cast, form = variant
            if card in self.view.cards:
                return card, cast, form
        mapped = VISION_UNIT_TO_CARD.get(name)
        if isinstance(mapped, tuple):
            card, cast, form = mapped
            return (card, cast, form) if card in self.view.cards else None
        if isinstance(mapped, str):
            return (mapped, None, 0) if mapped in self.view.cards else None
        if name in self.view.cards:
            return name, None, 0
        if (name + 's') in self.view.cards:
            return name + 's', None, 0
        return None

    def _vision_recently_billed(self, card, tick, x, y, window_ticks=130, radius=32000):
        # Clash Royale requires cycling 4 cards (~6.5s = 130 ticks minimum) before playing the
        # same card again, so billing the same card twice inside 130 ticks is always a blink/cluster.
        for pt, pc, px, py in self._vis_recent_plays:
            if pc == card and (tick - pt) <= window_ticks and (abs(px - x) + abs(py - y)) <= radius:
                return True
        return False

    def _vision_update(self, s):
        """Infer confirmed enemy plays from VisionObserver entities & projectiles (no deployment_queue)."""
        tick = int(s['tick'])
        reported = []
        enemy_units = [u for u in s.get('entities', []) if u['owner'] == self.enemy and u['name'] not in ARENA_TOWERS]
        enemy_projs = [p for p in s.get('projectiles', []) if p['owner'] == self.enemy]

        # Record currently active enemy parent spawners so their children are not double-billed.
        for u in enemy_units:
            res = self._resolve_vision_card(u['name'])
            if res is not None:
                self._vis_parent_last[res[0]] = tick

        # Detect GoblinGang when enemy Goblin_Stab + SpearGoblin appear together.
        spear_coords = [(u['x'], u['y']) for u in enemy_units if u['name'] == 'SpearGoblin']
        gob_coords = [(u['x'], u['y']) for u in enemy_units if u['name'] in ('Goblin_Stab', 'Goblin')]

        # 1. Track enemy spell projectiles/areas (GoblinBarrelSpell, FireballSpell, Poison, etc.).
        for p in enemy_projs:
            pid = p['object_id']
            if pid in self._vis_billed_projs:
                continue
            res = self._resolve_vision_card(p['name'])
            if res is None:
                continue
            card, cast, form = res
            self._vis_billed_projs.add(pid)
            if self._vision_recently_billed(card, tick, p['x'], p['y'], window_ticks=50, radius=18000):
                continue
            kind = int(self.view.cards.get(card, {}).get('kind', PLAY_TROOP))
            is_barrel = card == 'GoblinBarrel' and p['name'].startswith('GoblinBarrelSpell')
            play = EnemyPlay(
                tick=tick, card=card, x=int(p['x']), y=int(p['y']),
                cast=cast, form=form, defer_landing=is_barrel,
                landed_tick=None if is_barrel else tick,
            )
            idx = self.view.play(play)
            if is_barrel:
                self.flights[idx] = dict(card=card, card_id=None, run=tick, ids={pid}, last=(p['x'], p['y']))
            self._vis_recent_plays.append((tick, card, int(p['x']), int(p['y'])))
            reported.append(dict(card=card, command_tick=max(0, tick - RUN_DELAY), shown_tick=tick, kind=kind, form=form, source='vision_proj'))

        # 2. Track enemy board units; require multi-frame persistence + confidence + valid spawn zone.
        own_princess_down = sum(
            1 for u in s.get('entities', [])
            if u['owner'] == self.seat and u['name'] == 'PrincessTower' and u.get('hp', 0) > 0
        ) < 2
        active_ids = set()
        for u in enemy_units:
            oid = u['object_id']
            active_ids.add(oid)
            conf = float(u.get('confidence', 0.85))
            rec = self._vis_unit_seen.get(oid)
            if rec is None:
                self._vis_unit_seen[oid] = dict(
                    name=u['name'], first_tick=tick, count=1,
                    x=int(u['x']), y=int(u['y']), max_conf=conf, billed=False,
                )
                continue
            rec['count'] += 1
            rec['max_conf'] = max(rec['max_conf'], conf)
            if rec['billed']:
                continue
            res = self._resolve_vision_card(rec['name'])
            if res is None:
                rec['billed'] = True
                continue
            card, cast, form = res
            # Upgrade Goblin_Stab/SpearGoblin pair within 3.5 tiles to GoblinGang.
            if card == 'Goblins' and any(abs(sx - rec['x']) + abs(sy - rec['y']) <= 3500 for sx, sy in spear_coords):
                card = 'GoblinGang'
            elif card == 'SpearGoblins' and any(abs(gx - rec['x']) + abs(gy - rec['y']) <= 3500 for gx, gy in gob_coords):
                card = 'GoblinGang'
            already_seen = card in self.view.seen
            needed_frames = 2 if (already_seen or rec['name'] == 'BarrelGoblin') else 4
            min_conf = 0.38 if (already_seen or rec['name'] == 'BarrelGoblin') else 0.52
            if rec['count'] < needed_frames or rec['max_conf'] < min_conf:
                continue
            rec['billed'] = True
            # Normal enemy troops/buildings can only spawn on the enemy half (or pocket if a tower fell).
            # A unit first seen deep on our side is an existing unit re-detected after a brief occlusion.
            canon_y = self.view.to_seat_y(rec['y'])
            min_spawn_y = 11500 if own_princess_down else 15000
            if card not in VISION_ANYWHERE_CARDS and canon_y < min_spawn_y:
                continue
            # Skip spawned children when an enemy parent spawner was recently active.
            parents = VISION_SPAWNER_PARENTS.get(card)
            if parents and any((tick - self._vis_parent_last.get(par, -9999)) <= 80 for par in parents):
                continue
            if self._vision_recently_billed(card, tick, rec['x'], rec['y']):
                continue
            # If a flying GoblinBarrel flight was already registered, confirm its landing point instead of double-billing!
            if card == 'GoblinBarrel':
                matched_flight = next((idx for idx, fl in self.flights.items() if fl['card'] == 'GoblinBarrel' and tick - fl['run'] <= 100), None)
                if matched_flight is not None:
                    self.view.point_shown(matched_flight, tick, rec['x'], rec['y'])
                    self.flights.pop(matched_flight, None)
                    self._vis_recent_plays.append((tick, card, rec['x'], rec['y']))
                    continue
            kind = int(self.view.cards.get(card, {}).get('kind', PLAY_TROOP))
            play = EnemyPlay(
                tick=rec['first_tick'], card=card, x=rec['x'], y=rec['y'],
                cast=cast, form=form, units=(oid,),
                landed_tick=rec['first_tick'] if kind == 3 else None,
            )
            self.view.play(play)
            self._vis_recent_plays.append((tick, card, rec['x'], rec['y']))
            reported.append(dict(card=card, command_tick=max(0, rec['first_tick'] - RUN_DELAY), shown_tick=tick, kind=kind, form=form, source='vision_unit'))

        # Prune stale unit records and old recent-play history.
        if len(self._vis_recent_plays) > 32:
            self._vis_recent_plays = self._vis_recent_plays[-32:]
        for oid in [k for k, v in self._vis_unit_seen.items() if k not in active_ids and (tick - v['first_tick']) > 60]:
            del self._vis_unit_seen[oid]
        for idx, fl in list(self.flights.items()):
            if tick - fl['run'] > 120:
                self.flights.pop(idx, None)
        self.view.advance(tick, units=s['entities'])
        return reported

    def _matches(self, c, units):
        for u in units:
            if u['object_id'] in self.claimed:
                continue
            if abs(u['x'] - c['x']) > NEAR or abs(u['y'] - c['y']) > NEAR:
                continue
            variant = visible_variant(u.get('name'))
            if variant:
                card, cast, form = variant
                if card == c['name']:
                    return u, cast, form
            elif u.get('card_id') == c['card_id']:
                return u, None, 0
        return None

    def _resolve_mirror(self, c):
        """When a Mirror runs: it plays the card its player commanded last (by command tick), and is cast as that
        card (crforge LadderEnv). The queue cannot prove no command was missed (an entry can show for a single
        tick, at its run), so this is only a candidate: its point is shown only on public evidence of that card
        (the run loop); with no candidate, two at the latest tick or an unreadable command at or after it, the
        Mirror is ``unknown`` and its point is never shown."""
        if c['repeats'] is not None or c['unknown']:
            return
        known = [(lo, n) for lo, hi, n in self.played if n is not None and lo == hi and lo < c['ct']]
        last = max((t for t, _ in known), default=None)
        names = {n for t, n in known if t == last}
        unreadable = any(n is None and lo < c['ct'] and (last is None or hi >= last) for lo, hi, n in self.played)
        rep = self.view.cards.get(next(iter(names)), {}) if len(names) == 1 else {}
        if last is None or len(names) != 1 or unreadable or rep.get('card_id') is None:
            c['unknown'] = True
            return
        c.update(repeats=next(iter(names)), repeat_id=int(rep['card_id']), kind=int(rep.get('kind', c['kind'])))

    def _flight_clash(self, c):
        """True when a play of the Mirror's candidate card, or a command we could not read, ran within 4 ticks of
        the Mirror: its projectile could pass for the Mirror's (matched within 2 ticks of the run)."""
        run = c['ct'] + RUN_DELAY
        return any((n == c['repeats'] or n is None) and lo + RUN_DELAY - 4 <= run <= hi + RUN_DELAY + 4
                   for lo, hi, n in self.played)

    @staticmethod
    def _toward(points, x, y):
        """A projectile's reads (tick, x, y), oldest first: (flying at (x, y), could have reached it by the read
        after its last one). None when it was read fewer than twice or did not move."""
        (t0, x0, y0), (t1, x1, y1) = points[0], points[-1]
        dx, dy, ex, ey = x1 - x0, y1 - y0, x - x0, y - y0
        step = math.hypot(dx, dy)
        if t1 <= t0 or step == 0:
            return None
        along = (ex * dx + ey * dy) / step                  # how far (x, y) is along its line from the first read
        off = abs(ex * dy - ey * dx) / step                 # and how far off that line
        return off <= MIRROR_LINE and along >= step - MIRROR_LINE, step / (t1 - t0)

    def _mirror_flight(self, index, flight, projectiles, present, tick):
        """A Mirror's launched spell: its point is shown when a projectile of its candidate card's own id,
        launched within 2 ticks of its run and flying at its point, has gone (missing from two reads in a row) where
        it could have reached the point,
        while no projectile launched then (whatever its id: the Mirror's own may carry the Mirror's) that is flying
        at the point, or not yet read twice, is still in the air. The private point is only used to withhold."""
        for p in projectiles:
            if p['owner'] == self.enemy and p.get('spawn_tick') is not None and abs(p['spawn_tick'] - flight['run']) <= 2:
                tr = flight['tracks'].setdefault(p['object_id'], dict(card_id=p.get('card_id'), points=[]))
                tr['points'].append((tick, p['x'], p['y']))
        evidence, flying = False, False
        for pid, tr in flight['tracks'].items():
            way = self._toward(tr['points'], flight['x'], flight['y'])
            if pid in present:
                tr['gone'] = []
                flying |= way is None or way[0]
                continue
            tr.setdefault('gone', []).append(tick)
            if len(tr['gone']) < 2:
                flying |= way is None or way[0]     # missing from one read only: it may be a dropped read
            elif way is not None and way[0] and tr['card_id'] in flight['card_ids']:
                t1, x1, y1 = tr['points'][-1]
                left = math.hypot(flight['x'] - x1, flight['y'] - y1)
                evidence |= left <= way[1] * (tr['gone'][0] - t1)   # it could have reached the point when it went
        if evidence and not flying:
            if not self._flight_clash(dict(ct=flight['run'] - RUN_DELAY, repeats=flight['card'])):
                self.view.point_shown(index, tick)
            del self.flights[index]
        elif tick - flight['run'] > 200:
            del self.flights[index]


    def _evolved_areas(self, projectiles, tick):
        """The enemy's evolved-area objects read now (EVOLVED_AREAS), each with the tick it was first read. A new one
        near an evolved play already matched, and appearing as that play's own later objects do, is claimed by it."""
        names = frozenset().union(*(n for _, n in EVOLVED_AREAS.values()))
        out = []
        for p in projectiles:
            if p.get('owner') != self.enemy or p.get('kind') != 4 or p.get('name') not in names:
                continue
            oid = p['object_id']
            if oid not in self._area_seen:
                self._area_seen[oid] = tick
                if any(p['name'] in n and run <= tick <= run + AREA_FOLLOW
                       and abs(p['x'] - x) <= AREA_NEAR and abs(p['y'] - y) <= AREA_NEAR
                       for x, y, run, n in self._area_casts):
                    self._area_claimed.add(oid)
            out.append(p)
        self._area_casts = [a for a in self._area_casts if tick <= a[2] + AREA_FOLLOW]
        return out

    def _match_evolved_area(self, c, run, evolved, areas):
        """(cast, form) of an area play whose card has an evolved form told by its own area objects: the evolved
        row when an unclaimed object of that form, first read after the command, stands at the placed point; the
        card itself otherwise (the base form's area lasts one tick and is no evidence)."""
        cast_row, names = evolved
        found = [p for p in areas if p['name'] in names and p['object_id'] not in self._area_claimed
                 and self._area_seen.get(p['object_id'], -1) > c['ct']
                 and abs(p['x'] - c['x']) <= AREA_NEAR and abs(p['y'] - c['y']) <= AREA_NEAR]
        if not found:
            return None, 0
        self._area_claimed.update(p['object_id'] for p in found)
        self._area_casts.append((c['x'], c['y'], run, names))
        return cast_row, FORM_EVOLVED

    def update(self, s):
        """One snapshot. Returns the plays reported now (for the recording)."""
        if s.get('deployment_queue') is None and s.get('vision_hud') is not None:
            return self._vision_update(s)
        tick = s['tick']
        queue = s.get('deployment_queue') or {}
        vtable = layout(s.get('game_version', 160635010), abi=s.get('abi') or 'x86_64').get('deployment_vtable')
        for c in queue.get('entries', []):
            if c.get('vtable_offset') != vtable or c.get('owner') != self.enemy:
                continue
            cid, ct = c.get('card_id') or -1, c.get('command_tick_candidate')
            ident = (c.get('address'), ct, cid, c.get('x'), c.get('y'))
            if ident in self.commands or ident in self.reported:
                continue
            try:
                if cid < 0 or ct is None or not (0 <= c.get('x', -1) <= 18000 and 0 <= c.get('y', -1) <= 32000):
                    raise KeyError(cid)
                name = self.view.name_of(cid)
            except KeyError:
                # An enemy command we cannot read whole: it may be what a later Mirror repeats.
                self.reported.add(ident)
                at = (int(ct), int(ct)) if isinstance(ct, int) else (tick - RUN_DELAY, tick)
                self.played.append((*at, None))
                continue
            kind = int(self.view.cards.get(name, {}).get('kind', PLAY_TROOP))
            mirror = bool(self.view.cards.get(name, {}).get('mirror'))
            self.commands[ident] = dict(card_id=cid, name=name, ct=int(ct), x=int(c['x']), y=int(c['y']), kind=kind,
                                        repeats=None, repeat_id=None, card_ids={cid}, mirror=mirror, unknown=False)
            if not mirror:
                self.played.append((int(ct), int(ct), name))
        enemy_units = [u for u in s['entities'] if u['owner'] == self.enemy]
        new = [u for u in enemy_units if u['object_id'] not in self.seen_units]
        self.seen_units.update(u['object_id'] for u in enemy_units)
        areas = self._evolved_areas(s.get('projectiles') or (), tick)
        reported = []
        for ident, c in sorted(self.commands.items(), key=lambda kv: kv[1]['ct']):
            run = c['ct'] + RUN_DELAY
            if tick < run:
                continue                    # not run: the screen shows nothing of it yet
            evolved = EVOLVED_AREAS.get(c['name']) if not c['mirror'] else None
            if evolved is not None and tick <= run:
                # Its area objects show from the run's step on (header tick run + 1). The play is dated run + 1,
                # so EnemyView places it no earlier: waiting for that read changes nothing the observation shows.
                continue
            if c['mirror']:
                self._resolve_mirror(c)
            units, cast, form = (), None, 0
            if evolved is not None:
                cast, form = self._match_evolved_area(c, run, evolved, areas)
            if c['repeats'] is not None:
                # Shown only on public evidence of the repeated card: a projectile carrying that card's own id
                # (a Mirror's id says nothing) launched at the Mirror's run, that no known play of the card can
                # have launched. A unit is no evidence: units spawn, clone and morph (evolved Skeletons, a drill's
                # digger), so a mirrored troop, building or tunnel play's point is withheld, as are area and thrown
                # cards (shown at their run) and untracked builds (a timing estimate).
                cast = c['repeats']
                if (c['kind'] != PLAY_LAUNCHED or s.get('game_version') not in (160635013, 172612006)
                        or self._flight_clash(c)):
                    c['unknown'] = True
            elif c['kind'] == PLAY_TROOP:
                found = self._matches(c, new) or self._matches(c, enemy_units)
                if found is None and tick - c['ct'] <= GIVE_UP:
                    continue
                if found is not None:
                    unit, cast, form = found
                    self.claimed.add(unit['object_id'])
                    units = (unit['object_id'],)
                    self.delays.append(tick - c['ct'])
            elif c['kind'] == PLAY_TUNNEL:
                units = tuple(u['object_id'] for u in new if u.get('card_id') == c['card_id'])
            tracked=s.get('game_version') in (160635013, 172612006) and c['kind']==3
            if c['unknown']:
                cast = None                         # what it repeated is not known: shown as the Mirror alone
            if c['mirror']:
                barrel = self.view.cards.get('GoblinBarrel', {}).get('card_id')
                if barrel is not None:
                    c['card_ids'].add(int(barrel))  # it may repeat a Goblin Barrel never read
            play = EnemyPlay(tick=run + 1, card=c['name'], x=c['x'], y=c['y'], cast=cast, form=form, units=units,
                             mirror=c['repeats'] is not None and not c['unknown'], defer_landing=tracked,
                             withhold=c['unknown'])
            index=self.view.play(play)
            barrel_play=(c['repeats'] or c['name'])=='GoblinBarrel'
            if s.get('game_version') in (160635013, 172612006) and (barrel_play or c['mirror']):
                # Every Mirror may fire a barrel (its candidate's, or one never read) the screen cannot tell from
                # the one it repeats: a play that is a possible source but is never matched.
                self.barrels.add(index,run,matchable=not c['mirror']);self._barrel_cards|=c['card_ids']
            if tracked and not barrel_play and not c['unknown']:
                self.flights[index]=dict(card=c['repeats'] or c['name'],run=run,ids=set(),last=None,mirror=c['mirror'],
                                         card_ids={c['repeat_id']} if c['mirror'] else c['card_ids'],
                                         x=c['x'],y=c['y'],tracks={})
            del self.commands[ident]
            self.reported.add(ident)
            event = dict(card=c['name'], command_tick=c['ct'], shown_tick=tick, kind=c['kind'], form=form)
            if evolved is not None and form == FORM_EVOLVED:
                event['cast'] = cast
            reported.append(event)
        # Do not reveal the command's private destination on a flight-time estimate.
        # A Goblin Barrel's landing is its goblins appearing; barrel_landing matches them to the play from
        # public observations only and shows their observed centroid.
        projectiles=s.get('projectiles',[]);present={p['object_id'] for p in projectiles}
        # A goblin still waiting to deploy is not on screen: it is first seen when it is visible.
        goblins=[u for u in enemy_units if u.get('name')=='BarrelGoblin' and u['object_id'] not in self._barrel_goblins and self.view.sees(u)]
        self._barrel_goblins.update(u['object_id'] for u in goblins)
        # A goblin whose health read failed is ignored, not in the entities: this read is not whole.
        read=set() if 'BarrelGoblin' in (s.get('ignored') or ()) else {u['object_id'] for u in s['entities']}
        kings={u['object_id'] for u in s['entities'] if u.get('name') in KING_TOWERS}
        for index,t,x,y in self.barrels.update(tick,[p for p in projectiles if p['owner']==self.enemy and p.get('card_id') in self._barrel_cards],goblins,read,kings):
            self.view.point_shown(index,t,x,y)
        for index,flight in list(self.flights.items()):
            if flight.get('mirror'):
                self._mirror_flight(index,flight,projectiles,present,tick);continue
            for p in projectiles:
                if p['owner']==self.enemy and p['card_id'] in flight.get('card_ids',(flight.get('card_id'),)) and p['spawn_tick'] is not None and abs(p['spawn_tick']-flight['run'])<=2:
                    flight['ids'].add(p['object_id']);flight['last']=(p['x'],p['y'])
            if flight['ids'] and not flight['ids']&present and flight['last'] is not None:
                # G-292 #3: any other launched spell (Fireball, Arrows, Rocket, Snowball...) shows its point when its
                # projectile lands, as crforge's LadderEnv does; live it stayed hidden for the rest of the game.
                self.view.point_shown(index,tick)
                del self.flights[index]
                continue
            if not flight['ids'] and tick-flight['run']>100:
                # Its projectile was never decoded (a form the observer does not know): show the point late, never not.
                self.view.point_shown(index,tick);del self.flights[index];continue
            if tick-flight['run']>200:self.flights.pop(index,None)
        self.view.advance(tick, units=s['entities'])
        return reported
