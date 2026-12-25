"""
全图锄大地 for 元素微粒 (ParticleFarm, GitHub issue #43): defeat the wild kibo camps of the maps whose kibo drop the
particles the account needs most, on a route from the landings, within a time budget.

One run:
1. The amounts and caps of the nine particles are read from the game (tasks/particle/ui.py) and shown on the
   dashboard; the weights and the camps follow from them (tasks/particle/plan.py).
2. With CombatSquad on, the strongest trio becomes the active squad (TeamSet.team_combat), and goes back at the end.
3. The route planner orders each map's camps into legs, and the legs of both maps go by weighted particles per
   second. Before a leg the big map around its way is looked at for special and rare kibo (异色 / 珍迹, the
   census), again after KIBO_RESCAN seconds (across runs); legs near them are skipped. The time budget starts with
   the first leg.
4. At each camp the field fight provokes the camp (its kibo stand still until attacked) and fights it out; camps
   beaten on the way count for their stop. A cleared camp is back in 600 s (RouteRecord, spawnerReborn 6|600).
   Elites (头目) come first where they are worth more a second: a leg each, up again 60 s after a kill until the kills
   of the day are used (BossDailyRecord, shared with the kibo farm). The game shows a respawn only after a teleport,
   the legs in between bring it.
5. The run ends on the time budget, when the expected amounts reach the targets, when no camp is left, or when the
   team is low. The amounts are read again: the gain of the run goes to the dashboard.

The owner's rule (never attack a 异色 / 星彩 / 珍迹 / special kibo) holds as in every open-world fight: camps within
PROTECTED_CAMP_M of a census sighting are not planned, and a special kibo near a camp ends its fight at once. The
camp's kibo show name plates before they engage: at a planned camp the plate gate of the challenges
(challenge_plates.PlateGate) lets the plates whose tag names the camp's species through, untagged ones only inside
its spawn corridor, any other kibo's plate keeps FieldCombat's guard (no provoke, away from it). No card is thrown,
nothing is bought.

WorldFight (tasks/combat/world_fight.py) is the model: route_run over a RoutePlan, a stop handler that provokes
the field fight, a fight on the way near the stop counting for it.
"""
import math
import time
from collections import Counter
from contextlib import contextmanager

from alasio.base.exception import GameTooManyClickError
from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import Timer
from alasio.logger import logger

from module.base.frames import save_frame, save_sheet
from module.base.private import PrivateSheet
from module.config.config_file import ConfigFile
from module.turns import TurnLimit, turn_delay, turn_stopped
from tasks.chest.indicator import SCREEN_CENTRE_X
from tasks.combat.boss_count import BossCountMixin, BossUsedUp
from tasks.combat.enemy import enemy_bars
from tasks.combat.field import FIELD_RETREAT_HP, KIBO_QUIET, FieldCombat, FieldWorldGuard
from tasks.combat.keywords import CharacterKit
from tasks.combat.state import JOYSTICK_RADIUS
from tasks.combat.world_fight import elite_boss, elite_options
from tasks.explore.minigames.camp_defeat import in_corridor
from tasks.explore.minigames.challenge_plates import PlateGate
from tasks.home.base import home_coin_guide
from tasks.kibo.farm import BOSS_DAILY_LIMIT, BossDailyRecord, species_family
from tasks.kibo.kibo import FOCAL_PX
from tasks.kibo.plate import plate_scale
from tasks.kibo.shiny import is_shiny_name, plate_name, unproven_strict
from tasks.kibo.special import CLEAR_SECONDS
from tasks.map.bigmap.scan import areas_meet
from tasks.map.control.camera_drag import TURN_SECONDS
from tasks.map.control.lockon import FIGHT_LOCKON, lock_star
from tasks.map.keywords import MapMarkerType, MapPlane
from tasks.map.route.planner import RoutePlan, plan_route
from tasks.map.route.record import RouteRecord, respawn_time
from tasks.map.route.target import select_targets
from tasks.map.world.world import DONE, FAILED, SKIP, World
from tasks.particle.plan import (
    CURRENCY_PARTICLE, PARTICLE_OPTIONS, PARTICLE_PLANES, PROTECTED_CAMP_M, ParticleGain, camp_elements,
    element_particles, elite_targets, is_elite, leg_seconds, leg_value, particle_targets, particle_targets_of,
    particle_weights, particles_reached, sort_legs, target_camp,
)
from tasks.particle.ui import ParticleUI
from tasks.planner.particle import particle_need
from tasks.stroll.census import CENSUS_MERGE, KIBO_KINDS, NOTIFY_KINDS, PROTECTED_KINDS, Census

# A fight on the way this close to the camp the route goes to is that camp's (aggro range of a camp)
CAMP_DOMAIN = 20.
# A camp closer than this to where she stands is around her: one look in its direction does not show all of it
CAMP_AROUND = 8.
# Metres it may stand higher or lower: beyond, a ledge may hide it
CAMP_LEVEL = 4.
# Seconds its place is looked at after the fight next to it
NEIGHBOUR_SECONDS = 1.5
# Her place right after a fight: two readings this close to each other, within so many seconds
PLACE_METRES = 2.
PLACE_SECONDS = 2
# Seconds between the pictures of the two readings: the next one may show the very same moment
PLACE_APART = 0.5
# False: the look is only compared with what the visit finds (ParticleNeighbourCheck), the route goes there all the
# same. How far a plate is seen for sure is not known, True once no "nothing there" was followed by a fight or a plate:
# a visit also ends in 'none' beside kibo whose plates could not be read
NEIGHBOUR_SKIP = False
# Seconds after a kill until an elite stands again (spawnerReborn 6|60) and is planned again
ELITE_RESPAWN = 65
# Seconds between two looks at the big map for special kibo (as the 全图逛街)
KIBO_RESCAN = 1800
# Sightings of special kibo count this long (a 异色 kibo stays up to a day)
KIBO_FRESH = 86400
# Minutes to the next run when the targets are not reached (the camps are back 10 min after their fight)
NEXT_RUN_MINUTES = 60
KIBO_NAMES = {'special_kibo': '异色奇波', 'rare_kibo': '珍迹奇波'}
# Out of a fight before the menus: screenshots in a row without enemy bar, auto battle or combo, and seconds at most
CLEAR_FRAMES = 3
LEAVE_SECONDS = 40
# Sheets with the plates of a camp kept in log/plates, one per camp fought
PLATE_SHEETS = 30
# Other camps within this many metres: their kibo are enemies like those of the camp the route goes to
CAMPS_AROUND = 30.
# Seconds, and px the star of lock-on may move, in which what was read on the plate of the locked kibo still counts: its
# plate flickers, and that of a big one is above the picture from close by. On a slow computer that is less than two
# looks (12-25: up to 5 s each): with nothing special here so many looks count as well, up to so many seconds
OWN_SECONDS = 5
OWN_LOOKS = 2
OWN_MOST = 12
OWN_STAR_PX = 250
# A plate that was not read is read after all: px to a side its next one is off at most, looks that have to read it, and
# seconds from the first to the last of them: two quick pictures show the same moment
UNSURE_PX = 100
UNSURE_LOOKS = 2
UNSURE_APART = .5
# What was seen this many seconds ago is turned and walked to
SEEN_SECONDS = 8
# Degrees off the middle of the picture from which on the view is turned
FACE_DEGREES = 12
# Size of a plate up to which she walks, and how long
WALK_FAR = ((1.35, 1.4), (2., .8))
# Looks in a row that lock on something without a plate before she moves on: from the same place the next look says the
# same (12-24: 26 and 16 looks at a 重岩蹄 34 m off). A plate that is not sure is read on another look. That was
# measured with looks 1 to 3 s apart: at least so many seconds are from the first to the last
SAME_LOOKS = 2
SAME_APART = 1.
# Walks in a row to something locked on without a plate. In the two rounds of 12-24 the first showed a kibo to fight
# 6 times of 14, the second 3 of 7, a third or later one never (5): its plate is hidden by a tree or the ground, or
# it is far off
STAR_WALKS = 2
# Nor to one whose star is this low in the picture: a kibo so near would show its plate, this one stands below the
# ground she sees, down a slope or behind a rock. After none of 32 such walks the visit was won, after 17 of 39 to a
# higher one it was, the lowest of these at 295 (12-24, 12-25)
STAR_LOW = 330
# True: with nothing special here (particle_clear_look) what is locked on without a plate is attacked too, STAR_WALKS
# times. The ride there would be the only proof. Until that was seen to hold live (12-25) the line ParticleUnread and
# the picture <camp>_unread tell where it would have been done
ATTACK_UNREAD = False
# What plate_reading() makes of the HP bar under the 「Lv.N」 of an enemy that fights, no name
NO_NAME = frozenset('一二三十')
# plate_reading() gives these up before it reads a name. A second reading tells if there is one: on 29 pictures around
# special kibo 6 plates were given up, 4 had a name, a 星彩 among them (12-23)
NOT_READ = ('size', 'icon')
# How far from the place of the proof a fight may go on without the pauses: it covers COVER_METRES around that place
CALM_METRES = 10.
# Pictures of a plate without a name inside a fight, a camp and in all, and seconds between two of them
FIGHT_PICTURES = 2
FIGHT_FILES = 40
FIGHT_APART = 10.
# Turns to a kibo of the camp before the lock-on, a visit
LOCK_FACES = 2
# A camp without a fight is left so many seconds and looks after the last thing that brought one nearer: one of its kibo
# read, an attack, a walk to what is locked on. Seconds alone gave a slow computer half of the looks (12-24 02:37: 23 in
# a visit without a fight, 1.9 s each; 18:00 and later: 11 to 14, 3.4 to 4.0 s each). While a plate that is not read
# keeps her waiting (KIBO_QUIET) it takes longer
IDLE_SECONDS = 15
IDLE_LOOKS = 5
IDLE_QUIET_SECONDS = 25
# The same in all, whatever is seen, and the seconds after which it is left with fewer looks too
ALL_SECONDS = 45
ALL_LOOKS = 14
MOST_SECONDS = 75
# Bursts of attacks after which she steps up to what is locked on: they did not start a fight from there
MISSED_BURSTS = 2
STEP_SECONDS = .8
# A short push towards a kibo of the camp that is not locked on, before it is attacked: she looks there then
AIM_SECONDS = .3
# Seconds until the star is gone after a lock-on is let go
LET_GO_SECONDS = .5
# Degrees of a turn when nothing was seen, and how many
TURN_AROUND = 120
TURNS_AROUND = 2


def guide_particle_choices(characters):
    """Farm the planned attackers' elements and light/wood used by planned supports."""
    elements = set()
    for character in characters:
        kit = CharacterKit.find_or_none(character.name)
        if kit is None:
            continue
        currencies = element_particles((kit.element,))
        roles = ('爆发', '破坏', '猛攻')
        elements.update(CURRENCY_PARTICLE[currency] for currency in currencies
                        if kit.position_name in roles or CURRENCY_PARTICLE[currency] in ('light', 'wood'))
    return tuple(option for option in PARTICLE_OPTIONS if option in elements)


def is_plate_named(text, why):
    """
    Args:
        text (str): Read on a plate, as plate_reading() returns it
        why (str): Why it is not sure

    Returns:
        bool: If there is a name on it, or the picture ends where it would be
    """
    return why in ('special', 'place', 'edge') or why == 'text' and any(
        '\u3040' <= char <= '\u9fff' and char not in NO_NAME  # cn-only: strokes of a level tag, no word of the game
        for char in text)


class ParticleFarmOver(Exception):
    pass


def particle_leg_elites(leg):
    """
    Returns:
        list[WorldBoss]: The elites a leg goes to, [] for a leg to camps
    """
    return [elite_boss(t) for t in leg.targets if is_elite(t)]


class ParticleSpecialStop(Exception):
    """A special kibo near during a camp fight: no further input, the camp is left"""
    pass


class ParticleFarm(BossCountMixin, FieldWorldGuard, FieldCombat, World, ParticleUI):
    # Camp kibo start their fight within a few metres, a walk blocked closer than 12 m fights from there
    STOP_THRESHOLD = 3.
    STOP_BLOCKED = 12.

    particle_amounts: dict = None
    particle_caps: dict = None
    particle_weights: dict = None
    # Currency id -> amount the growth plan needs held, None if unknown or not asked for
    particle_plan_goal: dict = None
    particle_gain: ParticleGain = None
    particle_record: RouteRecord = None
    # The stop the route walks to, and the camp a fight on the way near it beat
    particle_walking = None
    particle_beaten_on_way = None
    # Targets of the leg that is run
    particle_leg_targets = ()
    # RouteTarget.key -> what the look at a camp next to one just won gave, until it is visited
    particle_looked: dict = None
    # The plate gate of the camp being fought (challenge_plates.PlateGate), None elsewhere
    _particle_gate: PlateGate = None
    # Every plate that was looked at before the fight of that camp was started, None elsewhere, and the looks
    _particle_sheet: PrivateSheet = None
    _particle_looks = 0
    _particle_seen: Counter = None
    # The first look after a lock-on at that camp, written when the camp is over
    _particle_locked = None
    # (time, star) of the last look that read the plate of the locked kibo as one of the camp
    _particle_own = None
    # x of all plates of the last look with one that was not read, the most plates of such a look, and the looks since
    # that read them all
    _particle_unsure = ()
    _particle_unsure_most = 0
    _particle_cleared = 0
    # _field_kibo_at when the camp began
    _particle_quiet_before = 0.
    # (time, x, size of the plate) of what is to be turned to, and the turns without anything
    _particle_target = None
    # The star of lock-on on the look that saw what to walk to
    _particle_target_star = None
    _particle_turns = 0
    # field_look_on(): the seconds of the visit are the limit
    FIELD_LOOKS = 1000
    # A camp stands around her, and the squad goes back right after the last one
    FIELD_LOOK_ROUND = True
    # A fight on the way was left by a teleport, the camp of that walk was not reached
    _particle_left = False
    # The first look before the fight, looks in a row to something locked on without a plate, walks in a row to that,
    # turns before the lock-on
    _particle_since = 0.
    # (time, looks) of the last step towards a fight
    _particle_step = 0., 0
    # (time, looks) of the last look that read a kibo of the camp
    _particle_own_read = 0., 0
    # If no special kibo can be here (is_special_seen_clear), and (x, size) of the plate to attack if something else is
    # locked on
    _particle_clear = False
    _particle_aim = None
    # If what is locked on is attacked without its plate, and the first look of this camp that would have attacked it
    # (ATTACK_UNREAD)
    _particle_blind = False
    _particle_unread = None
    _particle_same = 0
    _particle_same_at = 0.
    _particle_cleared_at = 0.
    _particle_star_walks = 0
    _particle_faces = 0
    # The look after bursts of attacks that did not start a fight, written when the camp is over
    _particle_missed = None
    # When a look before the fight told last that nothing special is here, and if a special name was read since
    _particle_clear_at = 0.
    _particle_clear_place = None
    _particle_named = False
    # Looks of the fight that waited for a plate, those that did not (particle_fight_plates), and pictures of plates
    # without a name: (what the look did, screenshot)
    _particle_pauses = 0
    _particle_passed = 0
    # Of the pauses, those of a name that only the second reading showed, and if the last look had no pauses
    _particle_second = 0
    _particle_calm = False
    _particle_shot_at = 0.
    _particle_shots = ()
    # What each look before the fight told (ParticleVisit), and the bursts of attacks that were to start it
    _particle_why = None
    _particle_attacks = 0

    """
    Settings
    """

    @property
    def particle_chosen(self):
        if self.config.ParticleFarm.ElementMode == 'custom':
            chosen = tuple(e for e in self.config.ParticleFarm.Elements if e in PARTICLE_OPTIONS)
            if chosen:
                return chosen
            logger.warning('No particle chosen, farming all of them')
        elif home_coin_guide(self.config):
            from tasks.planner.model import plan_load
            plan = plan_load(self.config)
            chosen = guide_particle_choices(plan.characters) if plan is not None else ()
            if chosen:
                return chosen
        return PARTICLE_OPTIONS

    @property
    def particle_target(self):
        """
        Returns:
            int | dict[int, int]: The target of the settings, or with ElementMode 'plan' what the growth plan needs in
                all, per currency id
        """
        if self.config.ParticleFarm.ElementMode == 'plan' and self.particle_plan_goal is not None:
            return self.particle_plan_goal
        return int(self.config.ParticleFarm.Target)

    """
    Amounts
    """

    def particle_update(self):
        """
        Read the particles and update the weights and the dashboard

        Pages:
            in: Any
            out: page_main
        """
        amounts, caps = self.particle_read()
        self.particle_amounts, self.particle_caps = amounts, caps
        self.particle_plan_goal = None
        if self.config.ParticleFarm.ElementMode == 'plan':
            need = particle_need(self.config, amounts=amounts) if amounts else None
            if need is None:
                logger.info('What the growth plan needs is not known, the target of the settings is used')
            else:
                logger.attr('ParticleNeed', {CURRENCY_PARTICLE[c]: n for c, n in need.items()})
                self.particle_plan_goal = {c: amounts.get(c, 0) + need[c] for c in CURRENCY_PARTICLE if c in need}
        self.particle_weights = particle_weights(amounts, caps, self.particle_target, self.particle_chosen)
        if not amounts:
            # What is short is still told by the last read, better than all the same
            last = particle_weights(*self.particle_last(), self.particle_target, self.particle_chosen)
            if any(last.values()):
                self.particle_weights = last
        self.particle_dashboard()
        self.ui_goto_main()

    def particle_dashboard(self, gain=0):
        amounts, caps = self.particle_amounts or {}, self.particle_caps or {}
        if not amounts:
            return
        goals = particle_targets_of(caps, self.particle_target)
        chosen = [c for c in CURRENCY_PARTICLE if CURRENCY_PARTICLE[c] in self.particle_chosen and goals[c]]
        if not chosen:
            return
        done = sum(min(amounts.get(c, 0), goals[c]) for c in chosen)
        total = sum(goals[c] for c in chosen)
        lowest = min(chosen, key=lambda c: amounts.get(c, 0) / max(goals[c], 1))
        eta = f'{self.particle_name(lowest)} {amounts.get(lowest, 0)}/{goals[lowest]}'
        with self.config.batch_set():
            card = self.config.ParticleOverall
            card.Progress = round(100 * done / total) if total else 0
            card.Eta = eta
            card.Value = sum(amounts.values())
            card.Total = sum(goals.values())
            from alasio.base.timer import getnow
            card.Time = getnow()
        if gain:
            self.config.ParticleFarmToday.update()
            self.config.ParticleFarmToday.add(gain)

    """
    Special kibo
    """

    def particle_census(self):
        return Census(ConfigFile(self.config, 'census'))

    def particle_kibo_scan(self, plane, areas):
        """
        Special and rare kibo of the big map into the census (as Stroll.stroll_kibo_scan): each new one is logged
        and sent to the owner, the camps around them are not farmed.

        Args:
            plane (MapPlane):
            areas (list[tuple]): (x1, z1, x2, z2) to look at

        Returns:
            list[tuple]: What was looked at: the views, and those of `areas` with nothing around them missed

        Pages:
            in: Any
            out: page_main
        """
        census = self.particle_census()
        since = time.time() - KIBO_FRESH
        wanted = [kind for kind in MapMarkerType.instances.values() if kind.id in KIBO_KINDS]
        for marker in self.bigmap_scan(plane, wanted=wanted, areas=areas):
            kind = KIBO_KINDS.get(marker.kind.id) if marker.kind is not None else None
            if kind is None or marker.position is None:
                continue
            if census.near(plane.id, marker.position, (kind,), CENSUS_MERGE, since=since) is None:
                x, z = marker.position
                logger.warning(f'发现{KIBO_NAMES[kind]} at ({x:.0f}, {z:.0f}) on {plane.cn}, never attacked')
                from module.notify import notify_special_kibo
                notify_special_kibo(self.config, kind=NOTIFY_KINDS[kind], plane=plane.cn, position=marker.position,
                             action='锄大地已避开它附近的奇波营地，零攻击')
            census.add(plane.id, kind, marker.position)
        census.save()
        self.ui_goto_main()
        # An area can reach past the last view at the edge of the map: it is looked at if no view of it is missing
        return list(self.bigmap_scanned) + [
            area for area in areas if not any(areas_meet(area, missed) for missed in self.bigmap_missed)]

    def particle_scan_fresh(self, plane, points, now=None):
        """
        Look at the big map around the way of a leg for special kibo unless that was done in the last KIBO_RESCAN
        seconds (by this run or the one before). Only where she goes: the whole of 弗利斯城邦 took 9 to 15 min (live
        12-15, 12-22)

        Args:
            plane (MapPlane):
            points (list[tuple]): (x, z) of the landing and the stops of a leg, fights on the way as well keep away
                from what the census has

        Returns:
            bool: If looked at now
        """
        now = time.time() if now is None else now
        file = self.particle_file
        looks = ((file.load() if file.exists() else {}).get('looks') or {}).get(str(plane.id)) or []
        # Rows [x1, z1, x2, z2, time]
        looks = [row for row in looks if 0 <= now - row[4] < KIBO_RESCAN]
        areas = [area for area in map(self._particle_area, points) if not self._particle_looked(looks, area)]
        if not areas:
            logger.info(f'{plane.cn}: big map around this leg looked at within {KIBO_RESCAN // 60} min')
            return False
        seen = self.particle_kibo_scan(plane, areas)
        data = file.load() if file.exists() else {}
        # Whole planes of versions before 0.4.15
        data.pop('scans', None)
        data.setdefault('looks', {})[str(plane.id)] = looks + [
            [round(float(value), 1) for value in area] + [int(now)] for area in seen]
        file.save(data)
        return True

    @staticmethod
    def _particle_area(point):
        """(x1, z1, x2, z2) around a camp in which a special kibo keeps her away"""
        x, z = point
        return x - PROTECTED_CAMP_M, z - PROTECTED_CAMP_M, x + PROTECTED_CAMP_M, z + PROTECTED_CAMP_M

    @staticmethod
    def _particle_looked(looks, area):
        """If the corners of an area lie in areas looked at, all of these are larger"""
        x1, z1, x2, z2 = area
        return all(any(row[0] - 0.1 <= x <= row[2] + 0.1 and row[1] - 0.1 <= z <= row[3] + 0.1 for row in looks)
                   for x in (x1, x2) for z in (z1, z2))

    def particle_protected(self, plane):
        """
        Returns:
            list[tuple]: (x, z) of the special and rare kibo of the census on a plane
        """
        since = time.time() - KIBO_FRESH
        return [(row[1], row[2]) for row in self.particle_census().rows(plane, since=since)
                if row[0] in PROTECTED_KINDS]

    """
    Route
    """

    """
    Plates at a camp (the rule of challenge_plates.py, apc-plate-guard-policy 12-15): the camp's kibo show name plates
    before they engage, FieldCombat would never provoke them. At a planned camp a plate whose tag names one of the
    camp's species is a target; a plate without a readable tag only inside the camp's spawn corridor (8 m); any other
    species' plate pauses (FieldCombat's guard); a special kibo near stops the camp at once, mid-fight too.
    """

    @contextmanager
    def particle_gate(self, target):
        """
        Install the plate gate of a camp while it is fought

        Yields:
            PlateGate | None: None for a target that is no particle camp
        """
        self._particle_sheet = self._particle_locked = self._particle_missed = None
        self._particle_since, self._particle_step, self._particle_own_read = 0., (0., 0), (0., 0)
        self._particle_clear = self._particle_blind = False
        self._particle_aim = self._particle_unread = None
        self._particle_same = self._particle_star_walks = self._particle_faces = 0
        self._particle_same_at = self._particle_cleared_at = 0.
        self._particle_own = self._particle_target = self._particle_target_star = None
        self._particle_unsure, self._particle_unsure_most = (), 0
        self._particle_quiet_before = self._field_kibo_at
        self._particle_clear_at, self._particle_clear_place, self._particle_named = 0., None, False
        self._particle_pauses = self._particle_passed = self._particle_second = 0
        self._particle_calm = False
        self._particle_shot_at, self._particle_shots = 0., []
        self._particle_cleared = self._particle_turns = self._particle_attacks = 0
        self._particle_why = Counter()
        camp = target_camp(target) if target is not None else None
        if camp is None:
            yield None
            return
        # Every other camp has kibo of another species within reach of a look (12-23, the spawns of all camps)
        bystanders = not unproven_strict(self.config)
        species = set(camp.species)
        if bystanders:
            species.update(kibo for near in self.particle_camps_around(target) for kibo in near.species)
        gate = PlateGate(None, species=species, label=f'ParticleCamp {camp.id} {camp.cn}')
        # The planned camp is the confirmation, there is no objective HUD
        gate.confirmed = True
        gate.bystanders = bystanders
        gate.corridor = lambda plate: in_corridor(self, target, target.position, plate)
        previous, self._particle_gate = self._particle_gate, gate
        self._particle_sheet, self._particle_looks = PrivateSheet(), 0
        self._particle_seen = Counter()
        try:
            yield gate
        finally:
            self._particle_gate = previous

    @staticmethod
    def particle_camps_around(target):
        """
        Returns:
            list[ParticleCamp]: The camps within CAMPS_AROUND metres, elites are none
        """
        near = (other for other in select_targets(target.plane, categories=('enemy_fixed',))
                if math.dist(other.position, target.position) <= CAMPS_AROUND)
        return [camp for other in near if not is_elite(other) and (camp := target_camp(other)) is not None]

    def particle_sheet_add(self, plates):
        """
        A cut-out of every plate of a look before the fight is started, with what was read. The names are in the log
        line of the gate at that time
        """
        image = self.device.image
        self._particle_looks += 1
        if not plates:
            return
        readings = [self._particle_gate.reading(image, plate) for plate in plates]
        self._particle_seen.update(why or 'read' for _, _, why in readings)
        now = time.strftime('%H:%M:%S')
        self._particle_sheet.add(image, [(plate.icon[0] - 15, plate.icon[1]) for plate in plates],
                                 [f'{now} {species or "? " + why}' for species, _, why in readings])

    def particle_sheet_keep(self, target, write=True):
        """
        Once the camp is over: a picture takes seconds to write on a small host (12-23: 1.7-3.5 s), half of the time a
        fight has to be started in

        Args:
            target (RouteTarget):
            write (bool): False for the line in the log alone
        """
        sheet, self._particle_sheet = self._particle_sheet, None
        locked, self._particle_locked = self._particle_locked, None
        missed, self._particle_missed = self._particle_missed, None
        unread, self._particle_unread = self._particle_unread, None
        shots, self._particle_shots = self._particle_shots, ()
        if sheet is None:
            return
        file = 'not written' if sheet.cells else 'no plate'
        if write:
            name = f'{target.plane}_{target.position[0]:.0f}_{target.position[1]:.0f}'
            if sheet.cells:
                file = save_sheet(sheet, 'plates', name, keep=PLATE_SHEETS)
            if locked is not None:
                save_frame(locked, 'particle', f'{name}_locked')
            if missed is not None:
                save_frame(missed, 'particle', f'{name}_missed')
            if unread is not None:
                save_frame(unread, 'particle', f'{name}_unread')
            for number, (did, image) in enumerate(shots):
                save_frame(image, 'particle_fight', f'{name}_{did}_{number}', keep=FIGHT_FILES)
        logger.attr('ParticlePlates', f'{self._particle_looks} looks, {dict(self._particle_seen)}, '
                                      f'{sheet.left_out} left out, {file}')

    def field_kibo_plates(self):
        seen = super().field_kibo_plates()
        gate = self._particle_gate
        if gate is None:
            return seen
        if not self._field_starting:
            return self.particle_fight_plates(seen)
        self.particle_sheet_add(seen)
        star = lock_star(self.device.image)
        unsure = gate.filter(self, seen, star=star, tags=False)
        names = [gate.reading(self.device.image, plate)[1:] for plate in seen]
        special = next((name for name, why in names if why == 'special' and name), None)
        if special is not None:
            self._particle_why['a special name'] += 1
            raise ParticleSpecialStop(('name', special))
        now = time.time()
        self._particle_since = self._particle_since or now
        if not self._particle_step[1]:
            self._particle_step = now, self._particle_looks
        since = self.particle_clear_look(names)
        self._particle_clear = bool(since)
        if self._particle_clear:
            self._particle_clear_at, self._particle_clear_place = since, self.minimap.position
            # A plate that is not read keeps nothing back then
            unsure, self._particle_unsure, self._particle_unsure_most = [], (), 0
            self._field_kibo_at = self._field_special_at
        if any(gate.is_own(self.device.image, plate) for plate in seen):
            self._particle_own_read = self._particle_step = now, self._particle_looks
            self._particle_star_walks = 0
        self.particle_same_look(seen, star)
        self._field_own = self.particle_own_look(seen, star)
        self.particle_unsure_look(seen, unsure)
        self.particle_target_look(seen, star)
        self._particle_why[self.particle_why(seen, unsure, star)] += 1
        if self.is_particle_same() and not self._field_own or self.particle_time_over():
            self._field_idle = True
        if gate.locked and not self._field_own and gate.locked not in gate.names.values():
            # A kibo of no camp is locked on, nothing comes of waiting beside it
            self._field_idle = True
        return unsure

    def particle_fight_plates(self, seen):
        """
        Plates of a look inside the fight. One that is not read stopped the fight for up to 5 s, and more than half of
        the time of a fight went into that (12-25: 290 of 516 s). What was not read had a name on it 10 times of 214
        (12-24, 12-25), the rest are the levels of the enemies she fights, over an HP bar that was not recognized, and
        lights that look like the icon.

        None of 309 pictures around a special kibo was told by a plate that is not read (12-22 to 12-25). In a fight on
        foot it is told by the word SPECIAL above it and the name, neither its marker nor its figure on the minimap
        shows. So without particle_calm_over() only a plate with a name on it stops the fight.

        Args:
            seen (list[KiboPlate]):

        Returns:
            list[KiboPlate]: Those that are to stop it
        """
        gate, image = self._particle_gate, self.device.image
        self._field_own = False
        if not seen:
            return seen
        over = self.particle_calm_over()
        if over and self._particle_calm:
            logger.attr('ParticleCalm', f'over: {over}')
        self._particle_calm = calm = not over
        unsure = gate.filter(self, seen, tags=not calm)
        self._field_own = gate.own
        readings = [gate.reading(image, plate) for plate in seen]
        if any(why == 'special' for _, _, why in readings):
            self._particle_named, calm = True, False
        if any(species in gate.names.values() for species, _, _ in readings):
            self._particle_own_read = time.time(), max(self._particle_looks, 1)
        named = [plate for plate, (species, text, why) in zip(seen, readings)
                 if not species and is_plate_named(text, why)]
        if calm and unsure and not named:
            # One is enough to stop, a reading takes up to seconds on a slow computer
            named = next(([plate] for plate, (species, _, why) in zip(seen, readings)
                          if not species and why in NOT_READ and self.is_particle_name(plate)), [])
            self._particle_second += bool(named)
        if calm:
            self._particle_passed += bool(unsure and not named)
            # With a name on one of them she keeps away from all that are not read, not only from that one
            unsure = (unsure or named) if named else []
        self._particle_pauses += bool(unsure)
        if not named and not gate.sure:
            self.particle_fight_shot('paused' if unsure else 'passed', seen)
        return unsure

    def is_particle_name(self, plate):
        """
        The second reading of a plate that plate_reading() gave up. The name of a special one ends the calm of the visit

        Returns:
            bool: If there is a name on it
        """
        name = plate_name(self.device.image, plate)
        if is_shiny_name(name):
            self._particle_named = True
        return is_plate_named(name, 'text')

    def particle_calm_over(self):
        """
        Returns:
            str: Why every plate that is not read stops this fight. '' if only one with a name does: the ride here
                showed that nothing special is near, not longer ago than that proof holds and not farther than
                CALM_METRES from here, no sign of one was seen since, and a kibo of the camp was read. Never under the
                strict setting or on JP (particle_clear_look)
        """
        if not self._particle_clear:
            return 'no proof'
        if not self._particle_own_read[1]:
            return 'no kibo of the camp was read'
        if self._particle_named:
            return 'the name of a special kibo'
        if self._special_sign_at >= self._particle_clear_at:
            return 'a sign of a special kibo'
        seconds = time.time() - self._particle_clear_at
        if seconds > CLEAR_SECONDS:
            return f'the proof is {seconds:.0f} s old'
        here, place = self.minimap.position, self._particle_clear_place
        if here is None or place is None:
            return 'her place is not known'
        metres = math.dist(here, place)
        return f'{metres:.0f} m from the place of the proof' if metres > CALM_METRES else ''

    def particle_fight_shot(self, did, plates):
        """
        Keep a picture of a plate without a name, what it is can only be seen on one. Written when the camp is over

        Args:
            did (str): 'paused' or 'passed'
            plates (list[KiboPlate]):
        """
        now = time.time()
        if len(self._particle_shots) >= FIGHT_PICTURES or now - self._particle_shot_at < FIGHT_APART:
            return
        self._particle_shot_at = now
        self._particle_shots.append((did, self.device.image.copy()))
        logger.attr('ParticleFight', f'{self._particle_gate.label}, {did} beside {plates}, picture kept')

    def particle_clear_look(self, names):
        """
        The camp's kibo stand among others, behind trees and buttons, and one plate of four that is not read kept every
        second visit without a fight (12-24, 12-25). What has to be sure is that nothing special is here, and the marker
        tells that better than the plates: it shows through everything, up to 100 m. Not under the strict setting.

        Args:
            names (list[tuple[str, str]]): Name and reason of the plates of this look

        Returns:
            float: Since when no special kibo can be here, by the looks of the way (special_seen_since) and by this
                one. 0. if one can
        """
        if not self._particle_gate.bystanders or any(why == 'special' for _, why in names):
            return 0.
        return self.special_seen_since()

    def particle_same_look(self, seen, star):
        """
        Count the looks in a row that lock on something without a plate
        """
        if star is None or seen and (self._particle_gate.locked or not self._particle_clear
                                     or self._particle_own_read[1] == self._particle_looks):
            self._particle_same = 0
            return
        self._particle_same += 1
        if self._particle_same == 1:
            self._particle_same_at = self.particle_shown_at()

    def is_particle_same(self):
        """
        Returns:
            bool: If the next look from here would only show the same star without a plate
        """
        return (self._particle_same >= SAME_LOOKS
                and self.particle_shown_at() - self._particle_same_at >= SAME_APART)

    def particle_shown_at(self):
        """
        Returns:
            float: When the picture came from the game, now if the device does not know it
        """
        return self.device.frame_time or time.time()

    def particle_why(self, seen, unsure, star):
        """
        Returns:
            str: Why this look attacks or not, for the line of the visit in the log
        """
        gate = self._particle_gate
        if not self._field_own and (unsure or seen and not gate.sure):
            return 'a plate not read'
        if time.time() - self._field_kibo_at < KIBO_QUIET:
            return 'quiet after a plate not read'
        if self._field_own:
            if self._particle_blind:
                return 'locked on, nothing special near'
            return 'its own, another one locked on' if self._particle_aim else \
                'its own' if seen and (gate.own or gate.locked) else 'its own, read before'
        if not seen:
            return 'no plate' if star is None else 'locked on, no plate'
        return 'another one locked on' if gate.locked else 'no plate at the star' if star is not None else 'not its own'

    def particle_time_over(self):
        """
        Returns:
            bool: If this camp had its seconds without a fight
        """
        if not self._particle_since:
            return False
        now, looks = time.time(), self._particle_looks
        seconds = now - self._particle_since
        if seconds >= MOST_SECONDS or seconds >= ALL_SECONDS and looks >= ALL_LOOKS:
            return True
        since, step = self._particle_step
        return (now - since >= (IDLE_SECONDS if self._particle_clear else IDLE_QUIET_SECONDS)
                and looks - step >= IDLE_LOOKS)

    def field_attack(self, taps=3):
        if not self._field_starting:
            super().field_attack(taps)
            return
        aim, self._particle_aim = self._particle_aim, None
        if aim is not None:
            # Away from what is locked on, to the kibo that was read
            self.particle_let_go()
            self.particle_go(*aim, least=AIM_SECONDS)
            if self.field_special_now():
                self._field_kibo_at = self._field_special_at = time.time()
                return
        self._particle_attacks += 1
        self._particle_step = time.time(), self._particle_looks
        star = lock_star(self.device.image)
        if self._particle_attacks == MISSED_BURSTS:
            self._particle_missed = self.device.image.copy()
        super().field_attack(taps)
        degree = 0. if star is None else math.degrees(math.atan((star[0] - SCREEN_CENTRE_X) / FOCAL_PX))
        if self._particle_blind:
            # How far it is off is not known
            self._particle_star_walks += 1
            self.particle_walk(degree, WALK_FAR[0][1])
        elif self._particle_attacks >= MISSED_BURSTS and (star is not None or aim is not None):
            # The burst before did not start a fight either: closer for the next one
            self.particle_walk(degree, STEP_SECONDS)

    def particle_own_look(self, seen, star):
        """
        Args:
            seen (list[KiboPlate]): Every plate of this look, read by the gate
            star (tuple[int, int] | None): lock_star()

        Returns:
            bool: If what an attack hits is surely an ordinary kibo of a camp: by its plate on this look, or on one
                before with the lock still on it. Never with a plate in the picture that was not read, unless nothing
                special can be here (particle_clear_look)
        """
        gate = self._particle_gate
        self._particle_aim, self._particle_blind = None, False
        if self._field_lock_new or gate.locked and gate.locked not in gate.names.values():
            # Another one may be locked on now
            self._particle_own = None
        if self._particle_clear:
            return self.particle_clear_own(seen, star)
        if gate.locked and not gate.own:
            self._particle_own = None
        if star is None and self._field_lock_kept:
            # The view did not turn to what is locked: what is next to the crosshair is not it
            return False
        if seen and gate.own:
            if star is not None:
                self._particle_own = time.time(), star
            return True
        if self._particle_own is None or star is None or seen and not gate.sure:
            return False
        since, place = self._particle_own
        return time.time() - since <= OWN_SECONDS and math.dist(place, star) <= OWN_STAR_PX

    def is_particle_recent(self, since, look):
        """
        Returns:
            bool: If a kibo of the camp that was read a moment ago still counts with nothing special here, by
                OWN_SECONDS or OWN_LOOKS
        """
        seconds = time.time() - since
        return seconds <= OWN_SECONDS or self._particle_looks - look <= OWN_LOOKS and seconds <= OWN_MOST

    def particle_clear_own(self, seen, star):
        """
        particle_own_look() with nothing special here: any kibo of the camp that is read is attacked, wherever the star
        is. With none in the picture it is the one locked on that was read a moment ago. With ATTACK_UNREAD it is
        whatever is locked on, if a kibo of the camp was read a moment ago, or after SAME_LOOKS looks at it, but not
        after a turn of the view (_field_turned).
        """
        gate, image = self._particle_gate, self.device.image
        if star is not None and gate.locked in gate.names.values():
            self._particle_own = time.time(), star
            return True
        own = [plate for plate in seen if gate.is_own(image, plate)]
        if own:
            sizes = {plate.icon: plate_scale(image, plate) or plate.scale for plate in own}
            plate = max(own, key=lambda p: sizes[p.icon])
            self._particle_aim = plate.icon[0], sizes[plate.icon]
            return True
        if star is None or gate.locked:
            return False
        if self._particle_own is not None and math.dist(self._particle_own[1], star) <= OWN_STAR_PX \
                and self.is_particle_recent(self._particle_own[0], self._particle_own_read[1]):
            return True
        if self._field_lock_kept or self._field_turned:
            return False
        unread = self._particle_star_walks < STAR_WALKS and (
            self._particle_own_read[1] > 0 and self.is_particle_recent(*self._particle_own_read)
            or self.is_particle_same())
        if unread and self._particle_unread is None:
            self._particle_unread = image.copy()
            shown = [look[0] for look in self._special_looks]
            logger.attr('ParticleUnread', f'{gate.label}, locked on without a plate: {star}, '
                                          f'{"attacked" if ATTACK_UNREAD else "not attacked"}, nothing special on '
                                          f'{len(shown)} looks from the mount within '
                                          f'{max(shown, default=0.) - min(shown, default=0.):.0f}s')
        self._particle_blind = unread and ATTACK_UNREAD
        return self._particle_blind

    def particle_unsure_look(self, seen, unsure):
        """
        No fight is started for KIBO_QUIET s after a plate that was not read, the kibo may stand beside the picture. If
        looks after it read as many plates at the same places, it was one of these. With one plate less, that one may
        be hidden behind another.
        """
        if unsure:
            self._particle_unsure, self._particle_cleared = tuple(plate.icon[0] for plate in seen), 0
            self._particle_unsure_most = max(self._particle_unsure_most, len(seen))
            return
        if not self._particle_unsure or not seen:
            return
        read = [plate.icon[0] for plate in seen] if self._particle_gate.sure else []
        if len(read) < self._particle_unsure_most:
            self._particle_cleared = 0
            return
        for x in sorted(self._particle_unsure):
            near = min(read, key=lambda other: abs(other - x), default=None)
            if near is None or abs(near - x) > UNSURE_PX:
                self._particle_cleared = 0
                return
            read.remove(near)
        shown = self.particle_shown_at()
        self._particle_cleared += 1
        if self._particle_cleared == 1:
            self._particle_cleared_at = shown
        if self._particle_cleared >= UNSURE_LOOKS and shown - self._particle_cleared_at >= UNSURE_APART:
            logger.info('The plates that were not read are read now')
            self._particle_unsure, self._particle_unsure_most, self._particle_cleared = (), 0, 0
            # Not that of a special kibo, nor one from before this camp
            self._field_kibo_at = max(self._field_special_at, self._particle_quiet_before)

    def particle_target_look(self, seen, star):
        """
        What to turn and walk to: a kibo of a camp, else one that was not read, else what is locked on, if it is not
        below the ground she sees (STAR_LOW)
        """
        gate, image = self._particle_gate, self.device.image
        middle = SCREEN_CENTRE_X
        own = [plate for plate in seen if gate.is_own(image, plate)]
        plates = own or [plate for plate in seen if not gate.species(image, plate)]
        if plates:
            plate = min(plates, key=lambda p: abs(p.icon[0] - middle))
            self._particle_target = time.time(), plate.icon[0], plate_scale(image, plate) or plate.scale
            self._particle_target_star = star
        elif star is not None and not seen:
            if star[1] < STAR_LOW:
                self._particle_target, self._particle_target_star = (time.time(), star[0], 0.), star
            elif self._particle_target_star is None or math.dist(self._particle_target_star, star) > OWN_STAR_PX:
                # The lock-on turned the view: what was seen before is not in that direction any more
                self._particle_target = None

    def field_look_on(self):
        """
        Turn and walk to what was seen. The plate of a kibo far off, behind the buttons or at the edge is not read, and
        an attack does not reach it. With nothing seen the view is turned.
        """
        if self.particle_time_over():
            logger.info(f'Camp: {time.time() - self._particle_since:.0f} s without a fight')
            return False
        self._particle_same = 0
        if self._field_own:
            if not self.particle_face():
                logger.info('Its own kibo is next to her or locked on, attack on')
            return True
        self.particle_let_go()
        target, self._particle_target = self._particle_target, None
        # A star without a plate has no size
        unseen = target is not None and not target[2]
        if target is not None and time.time() - target[0] <= SEEN_SECONDS \
                and not (unseen and self._particle_star_walks >= STAR_WALKS):
            self._particle_star_walks += unseen
            self.particle_go(*target[1:])
            if unseen:
                self._particle_step = time.time(), self._particle_looks
            return True
        if self._particle_turns >= TURNS_AROUND:
            return False
        self._particle_turns += 1
        logger.info('Camp: nothing seen here, turn')
        self._field_turned = True
        self.particle_turn(TURN_AROUND)
        return True

    def particle_let_go(self):
        """
        The view stays on what is locked, and the next lock-on is to take what stands in front of her then
        """
        if lock_star(self.device.image) is not None or not self._field_gold and self.is_field_locked_on():
            self.field_tap(FIGHT_LOCKON)
            # Its star is gone on the next look, or that would take the lock for one of before
            for _ in self.loop(timeout=Timer(LET_GO_SECONDS)):
                pass

    def field_lock_face(self):
        """
        With a kibo of the camp in the picture, but aside, the lock-on took another one (12-24 08:46: a kibo
        without a plate, and she walked away from the camp after it)
        """
        gate = self._particle_gate
        if gate is None or not (gate.own or self._particle_aim) or self._particle_faces >= LOCK_FACES:
            return False
        if not self.particle_face():
            return False
        self._particle_faces += 1
        return True

    def particle_face(self):
        """
        Returns:
            bool: If she turned to the kibo of the camp of this look, which stands aside with nothing locked on
        """
        target = self._particle_target
        if target is None or not target[2] or lock_star(self.device.image) is not None:
            return False
        _, x, size = target
        if abs(math.degrees(math.atan((x - SCREEN_CENTRE_X) / FOCAL_PX))) < FACE_DEGREES:
            return False
        self._particle_target = None
        self.particle_go(x, size)
        return True

    def particle_go(self, x, size, least=0.):
        """
        Args:
            x (int): Of the plate or the star on screen
            size (float): Of the plate, 0 for a star
            least (float): Seconds to walk at least, she looks where she walked
        """
        degree = math.degrees(math.atan((x - SCREEN_CENTRE_X) / FOCAL_PX))
        seconds = max(next((seconds for far, seconds in WALK_FAR if size <= far), 0.), least)
        logger.info(f'Camp: to the plate at {x}, {degree:.0f} degrees, size {size:.1f}, {seconds}s')
        if abs(degree) >= FACE_DEGREES:
            self.particle_turn(degree)
            self._particle_unsure = tuple(int(SCREEN_CENTRE_X + other - x) for other in self._particle_unsure)
            degree = 0.
        self.particle_walk(degree, seconds)

    def particle_walk(self, degree, seconds):
        if seconds:
            push = math.radians(degree)
            self.joystick_hold(dx=math.sin(push) * JOYSTICK_RADIUS, dy=-math.cos(push) * JOYSTICK_RADIUS,
                               duration=seconds)

    def particle_turn(self, degree):
        self.joystick.camera_turn(degree)
        # Where it points is read anew by the walk
        self.map_camera = None
        for _ in self.loop(timeout=Timer(TURN_SECONDS)):
            pass

    def field_locked_look(self):
        gate = self._particle_gate
        if gate is not None:
            name, off = gate.nearest
            star = lock_star(self.device.image)
            logger.attr('ParticleLock', f'{gate.label}, locked on: {star}, its plate or the nearest to the crosshair: '
                                        f'{name or "no plate"}, {off:.0f} px, surely its own: {self._field_own}')
            if self._particle_locked is None:
                self._particle_locked = self.device.image.copy()

    def field_special_kibo(self):
        special = super().field_special_kibo()
        if special is not None and self._particle_gate is not None:
            raise ParticleSpecialStop(special)
        return special

    def particle_camp_fight(self, target, provoke):
        """
        field_fight() with the camp's plate gate and elements

        Returns:
            str: field_fight()'s result, 'special' when a special kibo came near, 'left' after a teleport away
        """
        self.combat_enemies = camp_elements(target_camp(target)) if target is not None else ()
        # An elite of its own name: its bar is read, one that says 异色 / 星彩 is left
        boss = {'boss': elite_boss(target), 'shiny_action': 'abort'} if target is not None and is_elite(target) else {}
        try:
            with self.particle_gate(target):
                result = self.field_fight(provoke=provoke, **boss)
            if result == 'left':
                self.particle_go_away()
            return result
        except ParticleSpecialStop as e:
            logger.warning(f'A special kibo is near {e.args[0]}: the camp is left, nothing pressed')
            self.control_release()
            self.device.screenshot_interval_set()
            if e.args[0][0] == 'marker' and self.field_special_marker():
                logger.info('The special kibo is gone, the camp is fought at its next turn')
                return 'special'
            self.field_kibo_away()
            return 'special'
        finally:
            self.combat_enemies = ()

    def particle_go_away(self):
        """
        Away from an enemy that is not hit (field_fight() 'left')

        Raises:
            ParticleFarmOver: If no teleport works, the next walk would meet it again
        """
        self.particle_capture('left')
        if not self.field_go_away():
            raise ParticleFarmOver('no way out of a fight')

    def particle_team_ok(self):
        """
        Returns:
            bool: If the team can fight (as WorldFight.world_fight_team_ok, without the swap)

        Pages:
            in: page_main
        """
        self.device.screenshot()
        active = self.hp_ratio() if self.is_hp_bar() else None
        known = [hp for hp in [active] + self.team_side_hp() if hp is not None]
        if known and max(known) < FIELD_RETREAT_HP + 0.1:
            logger.warning('The whole team is low, no fight now')
            return False
        return True

    def route_walk(self, via, stop, threshold=None, height=None):
        self.particle_walking = stop
        try:
            return super().route_walk(via, stop, threshold=threshold, height=height)
        finally:
            self.particle_walking = None

    def handle_walk_combat(self):
        """
        A camp on the way attacked: fought; near the camp the route goes to, it is that camp
        """
        if self.field_must_leave():
            return super().handle_walk_combat()
        stop = self.particle_walking
        here = self.minimap.position
        near = (stop is not None and stop.target is not None and here is not None
                and math.dist(here, stop.target.position) <= CAMP_DOMAIN)
        result = self.particle_camp_fight(stop.target if near else None, provoke=False)
        here = self.minimap.position
        if result == 'win' and stop is not None and stop.target is not None and here is not None:
            if (math.dist(here, stop.target.position) <= CAMP_DOMAIN
                    and (not is_elite(stop.target) or self.field_boss_met(elite_boss(stop.target)))):
                self.particle_beaten_on_way = stop.target
        self._particle_left = result == 'left'
        return result in ('win', 'none', 'avoid', 'shiny', 'special')

    def handle_world_combat(self):
        result = self.field_fight()
        self._particle_left = result == 'left'
        if self._particle_left:
            self.particle_go_away()
        return result in ('win', 'none', 'avoid', 'shiny')

    def handle_world_stuck(self, stop):
        left, self._particle_left = self._particle_left, False
        # Not reached because she went away from a fight on the way: no failure of the camp, it rests SKIPPED_RETRY
        return SKIP if left else super().handle_world_stuck(stop)

    def particle_enough(self):
        """
        Returns:
            bool: If the expected amounts reach the targets
        """
        estimate = self.particle_gain.estimate(self.particle_amounts or {})
        return bool(estimate) and particles_reached(estimate, self.particle_caps or {}, self.particle_target,
                                                    self.particle_chosen)

    def particle_elite_look(self):
        """
        A fight hides the marker of a special kibo: look once more where an elite fell, before the route leads away,
        and react as the player set it (SpecialKibo).

        Returns:
            bool: If none is near, or it is caught or gone

        Pages:
            in: page_main, at the elite
            out: page_main
        """
        if self.special_after_fight() is None:
            return True
        self.control_release()
        if self.handle_special_marker():
            return True
        logger.warning('A special kibo stays near this elite, the route goes on without another fight here')
        return False

    def particle_neighbours(self, target):
        """
        A fight draws in the kibo of a camp next to it (12-23 20:49: 36 s at a camp 19 m from the one just won, nobody
        there). One look at the place of each from where she stands: with nothing there it rests until it respawns
        (NEIGHBOUR_SKIP), with a plate or an enemy, or if the look does not tell, the route goes there.

        Args:
            target (RouteTarget): The camp just won

        Pages:
            in: page_main
            out: page_main
        """
        for other in self.particle_leg_targets:
            if other.key == target.key or is_elite(other) or not other.reborn.startswith('6|') \
                    or not self.particle_record.available(other) \
                    or math.dist(other.position, target.position) > CAMP_DOMAIN:
                continue
            found = self.particle_neighbour_look(other)
            go = 'go' if found else 'skip' if NEIGHBOUR_SKIP else 'would skip'
            logger.attr('ParticleNeighbour', f'{target_camp(other).cn} at {other.position}: '
                                             f'{found or "nothing there"}, {go}')
            self.particle_looked = {**(self.particle_looked or {}), other.key: go}
            if not found and NEIGHBOUR_SKIP:
                now = time.time()
                self.particle_record.skipped(other, now=now, cooldown=respawn_time(other.reborn, now, other.kind) - now)

    def particle_place(self):
        """
        Returns:
            tuple[float, float]: Where she stands, read twice: right after a fight one reading may be metres off
                (12-23 20:48:59: 19.8 m and 14 m to the same camp in one second). None if it is not sure
        """
        timer = Timer(PLACE_SECONDS, count=3).start()
        last = None
        for _ in self.loop(skip_first=False):
            here = self.minimap.update(self.device.image).position
            now = self.particle_shown_at()
            if here is None:
                last = None
            elif last is None:
                last = now, here
            elif now - last[0] >= PLACE_APART:
                if math.dist(here, last[1]) <= PLACE_METRES:
                    return here
                last = now, here
            if timer.reached():
                return None

    def particle_height(self, here):
        """
        Returns:
            float | None: Her height: as the walk knows it. After a fight that took her away from there it is that
                of the ground, if the map has but one there
        """
        height = self.nav_height_here(here)
        if height is not None:
            return height
        walk = self.nav_walk()
        mesh = getattr(walk, 'mesh', None)
        if mesh is None:
            return None
        heights = [mesh.height(triangle, here) for triangle in mesh.candidates(here, radius=1.)]
        heights = [float(height) for height in heights if height is not None]
        return sum(heights) / len(heights) if heights and max(heights) - min(heights) <= CAMP_LEVEL / 2 else None

    def particle_neighbour_look(self, other):
        """
        Returns:
            str: What is seen there or why the look does not tell, '' if nothing is there
        """
        here = self.particle_place()
        if here is None:
            return 'her place is not known'
        height = self.particle_height(here)
        if height is None:
            return 'her height is not known'
        metres = math.dist(here, other.position)
        if not CAMP_AROUND <= metres <= CAMP_DOMAIN or abs(other.height - height) > CAMP_LEVEL:
            return f'not in sight, {metres:.0f} m, {other.height - height:+.0f} m up'
        bearing = math.degrees(math.atan2(other.position[0] - here[0], other.position[1] - here[1]))
        if not self.camera_set(bearing, threshold=8):
            return 'the view did not turn'
        turned = self.minimap.position
        if turned is None or math.dist(turned, here) > PLACE_METRES:
            return 'her place changed with the turn'
        timer = Timer(NEIGHBOUR_SECONDS, count=3).start()
        self._field_starting = True
        try:
            for _ in self.loop(skip_first=False):
                plates, bars = self.field_kibo_plates(), enemy_bars(self.device.image)
                if plates or bars:
                    return f'{len(plates)} plates, {len(bars)} enemies'
                if timer.reached():
                    return ''
        finally:
            self._field_starting = False

    def particle_stop(self, stop):
        """
        Route handler at a camp: provoke it and fight it out.

        Returns:
            str: DONE if cleared, SKIP if nobody is there (cleared lately, by someone else), FAILED otherwise

        Raises:
            ParticleFarmOver: When the team cannot go on

        Pages:
            in: page_main, at the camp
            out: page_main
        """
        target = stop.target
        camp = target_camp(target)
        logger.hr(f'Particle camp {camp.cn if camp else target.ref} at {stop}', level=2)
        if not self.particle_team_ok():
            raise ParticleFarmOver('team low')
        start = time.time()
        result = self.particle_camp_fight(target, provoke=True)
        logger.attr('ParticleVisit', f'{camp.cn if camp else target.ref}, {result}, {time.time() - start:.0f}s, '
                                     f'{self._particle_attacks} attacks to start it, {self._particle_turns} turns, '
                                     f'nothing special near: {self._particle_clear} '
                                     f'({len(self._special_looks)} from the mount), '
                                     f'{self._particle_pauses} pauses in the fight, {self._particle_second} of them by '
                                     f'a second reading, {self._particle_passed} passed, '
                                     f'looks {dict(self._particle_why or {})}')
        # Nothing is written while the team is low and enemies may still be near
        self.particle_sheet_keep(target, write=result != 'retreat')
        looked = (self.particle_looked or {}).pop(target.key, None)
        if looked:
            logger.attr('ParticleNeighbourCheck', f'the look said {looked}, the visit {result}, '
                                                  f'plates {dict(self._particle_seen or {})}')
        if result == 'special':
            # Rests SKIPPED_RETRY: the special kibo may have moved on by then
            return SKIP
        if is_elite(target):
            result = self.field_boss_result(result, elite_boss(target))
        if result == 'none' and self.particle_beaten_on_way is target:
            logger.info('Nothing here, the fight on the way was the camp')
            result = 'win'
        self.particle_beaten_on_way = None
        logger.attr('ParticleCamp', result)
        if result == 'left':
            # Not won and no failure of the camp: rests SKIPPED_RETRY
            return SKIP
        if result != 'win':
            # Evidence of camps found empty or fled from (live 12-15: 4 of 13 stops 'none')
            self.particle_capture(f'{target.plane}_{target.position[0]:.0f}_{target.position[1]:.0f}_{result}')
        if result == 'win':
            if camp is not None:
                self.particle_gain.add(camp)
            if is_elite(target):
                record = BossDailyRecord.for_config(self.config)
                boss = elite_boss(target)
                logger.attr('EliteToday', f'{boss.cn} {record.add(boss.id)}/{BOSS_DAILY_LIMIT}')
                record.save()
                self.particle_elite_look()
            logger.attr('ParticleFarmCleared', f'{self.particle_gain.cleared}, about {self.particle_gain.total} '
                                               f'particles')
            if camp is not None:
                self.particle_neighbours(target)
            return DONE
        if result == 'retreat':
            self.particle_record.failed(target, reached=True)
            raise ParticleFarmOver('retreat')
        if result == 'none':
            # Respawning, or beaten by another task: rests SKIPPED_RETRY, no failure day
            return SKIP
        # 'avoid' / 'shiny': a kibo stayed next to it, 'timeout'
        return FAILED

    def particle_plan(self, plane):
        """
        Returns:
            RoutePlan | None: The camps of a plane worth farming, the best legs first
        """
        targets = self.particle_record.filter(
            particle_targets(plane.id, self.particle_weights, protected=self.particle_protected(plane.id)))
        teleports = self.world_teleports(plane)
        if not targets or not teleports:
            logger.info(f'{plane.cn}: no particle camp to farm')
            return None
        plan = plan_route(targets, teleports, plane=plane)
        sort_legs(plan, self.particle_weights)
        logger.info(f'{plane.cn}: {len(targets)} camps in {len(plan.legs)} legs')
        return plan

    def particle_elites(self):
        """
        Returns:
            list[WorldBoss]: Elites with kills left today, without those the kibo farm is set to catch
        """
        if not self.config.ParticleFarm.Elites:
            return []
        wanted = set()
        if self.config.cross_get('KiboCatch', 'Scheduler', 'Enable', default=False) \
                and self.config.cross_get('KiboCatch', 'KiboCatch', 'Mode', default='codex') == 'farm':
            wanted = {s.id for s in species_family(
                self.config.cross_get('KiboCatch', 'KiboCatch', 'FarmSpecies', default=0),
                include_family=self.config.cross_get('KiboCatch', 'KiboCatch', 'FarmFamily', default=True))}
        record = BossDailyRecord.for_config(self.config)
        return [e for e in elite_options() if e.pet not in wanted and record.remaining(e.id)]

    def particle_elite_legs(self, plane, elites):
        """
        Returns:
            list[RouteLeg]: One for every elite of a plane worth farming
        """
        targets = self.particle_record.filter(elite_targets(
            plane.id, elites, self.particle_weights, protected=self.particle_protected(plane.id)))
        teleports = self.world_teleports(plane)
        if not targets or not teleports:
            return []
        logger.info(f'{plane.cn}: elites {[elite_boss(t).cn for t in targets]}')
        return plan_route(targets, teleports, plane=plane, max_leg_stops=1).legs

    def particle_legs(self):
        """
        The legs of every map, by weighted particles per second across the maps (弗利斯城邦's camps of three gave ~9.7
        a minute against ~6.7 on 新芽山谷 in the plan of 12-15). Planned with the census as it is, each map's big map
        is looked at around the way of a leg before it (particle_sweep).

        Returns:
            list[tuple[MapPlane, RouteLeg]]:
        """
        legs = []
        elites = self.particle_elites()
        for plane_id in PARTICLE_PLANES:
            plane = MapPlane.find(plane_id)
            legs += [(plane, leg) for leg in self.particle_elite_legs(plane, elites)]
            plan = self.particle_plan(plane)
            if plan is not None:
                legs += [(plane, leg) for leg in plan.legs]
        legs.sort(key=lambda p: leg_value(p[1], self.particle_weights) / leg_seconds(p[1]), reverse=True)
        return legs

    def particle_sweep(self, deadline):
        """
        Farm the camps of every map until the deadline or the targets. The deadline starts with the first leg: the
        reading, the squad and the first look at the big map are no farming time (live 12-15: 13 min of them took a
        whole 10 min budget).

        Args:
            deadline (Timer): Not started yet

        Returns:
            str: Why it ended: 'time', 'enough', 'team', 'camps'

        Pages:
            in: Any
            out: page_main
        """
        misses = 0
        legs = self.particle_legs()
        # id of a leg -> time.time() from when its elite stands again
        ready = {}
        try:
            while legs:
                # The best leg of now. Only elites that are not back yet: the one that is first, its teleport and walk
                # take part of the wait
                now = time.time()
                index = next((i for i, (_, leg) in enumerate(legs) if ready.get(id(leg), 0) <= now), None)
                if index is None:
                    index = min(range(len(legs)), key=lambda i: ready[id(legs[i][1])])
                    self.particle_wait(ready[id(legs[index][1])] - now, deadline)
                plane, leg = legs.pop(index)
                if turn_stopped(self.config) or deadline.started() and deadline.reached():
                    return 'time'
                if self.particle_enough():
                    return 'enough'
                # A special kibo may have come since the last look
                self.particle_scan_fresh(
                    plane, [leg.teleport.landing] + [stop.position for stop in leg.stops])
                if turn_stopped(self.config):
                    return 'time'
                protected = self.particle_protected(plane.id)
                if any(math.dist(t.position, p) <= PROTECTED_CAMP_M for t in leg.targets for p in protected):
                    logger.info(f'A special kibo near the leg of {leg.teleport.cn}, it is skipped')
                    continue
                if not deadline.started():
                    logger.info(f'Farming starts, {deadline.limit / 60:.0f} min')
                    deadline.start()
                self.particle_leg_targets, self.particle_looked = leg.targets, {}
                try:
                    # In the opening of the big map for its teleport: how often the elite can still be fought today
                    with self.boss_count_on_way(particle_leg_elites(leg),
                                                lambda: BossDailyRecord.for_config(self.config)):
                        run = self.route_run(RoutePlan(plane=plane.id, legs=[leg], unreachable=[]),
                                             self.particle_stop, record=self.particle_record, deadline=deadline,
                                             enough=self.particle_enough)
                except BossUsedUp:
                    continue
                self.ui_goto_main()
                if run.done:
                    misses = 0
                    if self.particle_elite_left(leg):
                        ready[id(leg)] = time.time() + ELITE_RESPAWN
                        legs.insert(index, (plane, leg))
                elif run.failed:
                    misses += 1
                if misses >= self.FAILURES_IN_ROW:
                    logger.warning('Too many legs without a camp cleared in a row')
                    return 'camps'
                if run.aborted in ('time', 'enough'):
                    return run.aborted
        except ParticleFarmOver as e:
            logger.info(f'Particle farm over: {e}')
            return 'team'
        return 'camps'

    def particle_elite_left(self, leg):
        """
        After a kill. When our own count says it was the last one of the day, the game is asked.

        Returns:
            bool: If a leg goes to an elite that comes back today

        Pages:
            in: page_main
            out: page_main
        """
        record = BossDailyRecord.for_config(self.config)
        for elite in particle_leg_elites(leg):
            if record.remaining(elite.id):
                return True
            self.boss_count_forget(elite)
            if self.boss_left_today(elite, record):
                return True
        return False

    def particle_wait(self, seconds, deadline):
        """
        Stand until an elite is back, nothing else is left to do meanwhile

        Pages:
            in: page_main
            out: page_main
        """
        wait = Timer(seconds).start()
        logger.info(f'Only elites are left, the next one is back in {seconds:.0f} s')
        for _ in self.loop(timeout=seconds + 5):
            self.device.stuck_record_clear()
            if wait.reached() or turn_stopped(self.config) or deadline.started() and deadline.reached():
                break

    def particle_leave_combat(self):
        """
        Out of the fight before any menu: a retreat at low HP leaves the camp's kibo on the character, and 编队
        does not open in combat (live 12-15 21:46: MENU_GOTO_TEAM tapped until GameTooManyClickError).

        Returns:
            bool: If out of the fight
        """
        return self.field_leave_combat(seconds=LEAVE_SECONDS, clear_frames=CLEAR_FRAMES)

    def particle_squad(self, enable):
        """
        The strongest trio for the camps, and back afterwards (TeamSet.team_combat). Going back is never fatal:
        the squad to go back to stays in the team file, the next run (or any task's combat scope) restores it.
        """
        if not self.config.ParticleFarm.CombatSquad:
            return
        from tasks.tool.team import TeamSet, combat_pending
        if not enable and not combat_pending(self.config.config_name):
            return
        try:
            TeamSet(config=self.config, device=self.device).team_combat(enable)
        except GameTooManyClickError as e:
            if enable:
                raise
            logger.warning(f'The squad could not be switched back ({e}), the next run does it')
            self.device.click_record_clear()
            self.ui_goto_main()

    def particle_capture(self, name):
        """A screenshot for the owner and the next fix, log/particle/<time>_<name>.png, the UID masked"""
        image = self.device.image
        if image is None:
            return ''
        file = save_frame(image, 'particle', name)
        logger.info(f'Saved {file}')
        return file

    @alasio_task('ParticleFarm')
    def run(self):
        # The camps that drop particles are all of groupType 0. Under SpecialKibo.Unproven strict each one is fought
        # only after a mount scan next to it showed no special kibo (field_fight, special_clear_scan)
        self.particle_update()
        before = dict(self.particle_amounts or {})
        if before and particles_reached(before, self.particle_caps, self.particle_target, self.particle_chosen):
            logger.info('Every chosen particle is at its target')
            self.config.task_delay(server_update=True)
            return
        weights = {CURRENCY_PARTICLE[c]: round(w, 2) for c, w in self.particle_weights.items()}
        logger.attr('ParticleWeights', weights)

        self.particle_record = RouteRecord.for_config(self.config.config_name)
        self.particle_gain = ParticleGain()
        # Started by particle_sweep with the first leg
        deadline = TurnLimit(self.config, self.config.ParticleFarm.TimeLimit * 60)
        teleports = self.world_teleports_load()
        ended = 'time'
        if not turn_stopped(self.config):
            self.particle_squad(True)
            ended = self.particle_sweep(deadline)
        self.particle_record.save()
        self.world_teleports_save(teleports)
        logger.attr('ParticleFarmEnd', f'{ended}, {self.particle_gain.cleared} camps')
        gain = 0
        if self.particle_leave_combat():
            self.particle_squad(False)
            if self.particle_gain.cleared or not turn_stopped(self.config):
                # The reading takes a minute, nothing changed if a stop came before the first camp
                self.particle_update()
            if before and self.particle_amounts:
                gain = sum(max(self.particle_amounts.get(c, 0) - before.get(c, 0), 0) for c in CURRENCY_PARTICLE)
                logger.attr('ParticleGain', {CURRENCY_PARTICLE[c]: self.particle_amounts.get(c, 0) - before.get(c, 0)
                                             for c in CURRENCY_PARTICLE})
        else:
            # No menu opens in a fight: the squad goes back and the gain is read on the next run
            logger.warning('Still in a fight: the squad and the particles wait for the next run')
        self.particle_dashboard(gain=gain)
        if self.particle_gain.cleared:
            self.config.task_call('DailyQuest', force_call=False)
            self.config.task_call('BattlePass', force_call=False)
        if self.particle_amounts and particles_reached(self.particle_amounts, self.particle_caps,
                                                       self.particle_target, self.particle_chosen):
            self.config.task_delay(server_update=True)
        elif not before and not self.particle_amounts:
            # Nothing tells when it is enough (no 元素石炉 yet, an unreadable panel): one run a day, not one an hour
            logger.warning('The particles were not readable before and after the run, next run tomorrow')
            self.config.task_delay(server_update=True)
        elif ended == 'time':
            turn_delay(self.config, more=True)
        else:
            self.config.task_delay(minute=NEXT_RUN_MINUTES, server_update=True)
