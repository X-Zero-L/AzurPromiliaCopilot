"""
KiboCatch: the daily 星结1只奇波 and the weekly 星结10只 / battle pass 星结20只, by catching kibo in the open
world.

Where: the camps of kibo within 200 m of the landings (tasks/kibo/target.py), ranked by APC's own visit log: the share
of visits that found a kibo, later after a catch there until the camp is back (KiboSpotLog.value), and by their time.
A camp far above the team (LEVEL_MARGIN) is left out by the level the tables have for it at the level of the map, one a
little above comes last, and the level on the plate decides before a kibo is walked to (kibo_beatable). The route
planner orders the spots in legs, the navigator runs them; a kibo plate seen on the way while on foot stops the walk and
is caught there (is_kibo_on_way).

When: the week's target is spread over the days left (week_days_left), a run lasts at most TimeLimit minutes and
comes back 4 hours later when the day's share is not caught yet.
"""
import math
import time
from contextlib import contextmanager
from copy import copy
from dataclasses import replace
from datetime import datetime

from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import Timer
from alasio.logger import logger

from module.base.lang import game_lang
from module.base.server_day import server_date
from module.turns import TurnLimit, time_up
from tasks.base.account import first_trial_load
from tasks.codex.record import CodexRecord
from tasks.combat.boss_catch import BossCatchMixin
from tasks.combat.boss_count import BossCountMixin
from tasks.combat.enemy import enemy_bars
from tasks.combat.field import FIGHT_LOCKON, FieldCombat, FieldWorldGuard
from tasks.combat.squad_record import team_level
from tasks.daily.calls import quests_call
from tasks.daily.keywords import ActivityQuest_6, ActivityQuest_7, ActivityQuest_11
from tasks.home.cards import needs_card_crafting
from tasks.kibo.box_full import (
    BOX_FULL_DELAY, NUMBER_ROOM, kibo_box_room, kibo_room_kept, kibo_room_special, last_room_text)
from tasks.kibo.camp_story import CampStory
from tasks.kibo.catch_record import first_catches
from tasks.kibo.catch import CROSSHAIR, KIBO_OVER, KNOCK_OUTS, VIEW_PITCH, KiboCatchUI, wild_fly_sweep
from tasks.kibo.collect import KiboCollectMixin
from tasks.kibo.farm import (
    KiboFarmMixin, farm_nowhere, farm_rotation, is_farmable, load_planner_catch_queue, planner_queue_caught,
    species_family)
from tasks.kibo.high import HIGH_LIFT, HIGH_LIFTS, is_flying_near, sight_of
from tasks.kibo.hunt import fogged_regions, missing_species
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.lost_cards import LostCards
from tasks.kibo.plate import PLATE_BODY, guard_plates, has_label, kibo_plates_fast, plate_level, plate_scale
from tasks.kibo.plate_view import PLATE_FAR_METRES, PLATE_NEAR, plate_metres
from tasks.kibo.shiny import catch_plates, is_rare_name, is_shiny_name, plate_name, plate_word
from tasks.kibo.shut import FIGHT
from tasks.kibo.special import RARE_SPECIES
from tasks.kibo.stand import CAMERA_BOOM
from tasks.kibo.stock import CardStockRecord
from tasks.kibo.target import (
    KIBO_PLANES, LEVEL_MARGIN, LEVEL_UNSURE, PLATELESS_SPECIES, SPOT_SECONDS, KiboSpotLog, camp_species, has_camp,
    kibo_camps, kibo_spots, near_camps, spot_prior, spot_seconds, target_species)
from tasks.map.control.camera_drag import TURN_SECONDS
from tasks.map.control.view_same import is_view_same
from tasks.map.keywords import Teleport
from tasks.map.resource.const import CAMERA_FOCAL
from tasks.map.resource.resource import angle_diff, view_angle, view_spot
from tasks.map.route.planner import plan_route
from tasks.map.route.record import RouteRecord
from tasks.map.route.target import RouteTarget
from tasks.map.world.world import DONE, FAILED, SKIP, World
from tasks.trial.level import MAP_LEVEL_BUTTON, MapLevel
from tasks.world.keywords import WorldBoss

# A leg walks at most this far from its landing point
LEG_LENGTH = 300.
# Kibo caught at one spot before going on, a spot rarely has more in reach
SPOT_CATCHES = 3
# Kibo tried at one spot, caught or not
SPOT_TRIES = 4
# Looks round for a name plate at a spot: a view shows the plates of KIBO_VIEW degrees, five make the circle. More, up
# to KIBO_LOOKS, if the view turned less than asked
KIBO_VIEW = 82
KIBO_LOOK_STEP = 72
KIBO_LOOKS = 7
# The turns of the look after a catch: ahead, then one view to each side
PACK_TURNS = (KIBO_LOOK_STEP, -2 * KIBO_LOOK_STEP)
# Frames for the bearing of the first view. After star-link mode, which hides the minimap, the first one only finds
# where she is again and the second one confirms it. Without a bearing the view was passed over, the one that faces the
# kibo: 54 looks of 12-24 to 12-26, 14 with a plate there, 4 of those never seen again
KIBO_LOOK_FRAMES = 4
# Seconds for them at most: a frame that searches the whole map for her takes 1 to 7 s, with a kibo beside her
KIBO_BEARING_SECONDS = 3
# Taps on the lock button until the view is free, and seconds each has to show
LOCK_OFF_TAPS = 3
LOCK_OFF_SECONDS = 2
# Steps towards a kibo before star-link, each a run of ~2.5 m while its plate is high on the screen (far), then a
# short walk that turns the character to it
KIBO_APPROACH_STEPS = 4
KIBO_APPROACH_SECONDS = 0.6
KIBO_FACE_SECONDS = 0.15
# At a Stand: frames looked at, and seconds for the walk into the camp when nothing is seen from there
STAND_LOOKS = 3
# Plates without a name looked at again after an empty look round, about 2 s each
UNREAD_LOOKS = 2
# A lifted view: seconds she looks for a plate in each of them, birds circle; and the drags at most until the view is
# seen to turn. All of an empty look takes 13 s
LIFT_LOOK_SECONDS = 2.5
LIFT_DRAGS = 2
# Seconds until the camera has come to rest after a landing, before the first drag
VIEW_REST_SECONDS = 2.5
# Turns of the lifted view to the side at a camp of kibo that fly, and seconds in each
FLYING_TURNS = 4
FLYING_LOOK_SECONDS = .8
# A plate whose icon is above this screen y belongs to a kibo still >~9 m away; approach closer before star-link.
# Note: floating plates of ~1.3-1.8 m tall wild kibos (`猪古力`, `红宝虫`, `迅狼`, `霜刃狼`) project at y=250..310
# even at 5-8 m (ideal Star-link throw range); setting this to 320 caused 4 blind runs (~13.5 m) past every kibo.
KIBO_FAR_Y = 250
# Focal length of the camera in px: screen x -> bearing
FOCAL_PX = CAMERA_FOCAL
# A plate level this near the one the tables have for a camp there was read right (76 plates of 12-20/21: those read
# right were within 2 of a camp there, four lost a digit or had a wrong one)
LEVEL_NEAR = 2
# Views for another reading of a plate, degrees from the bearing of the kibo, and how far from its place there the
# plate may be, px
LEVEL_VIEWS = (10, -10)
LEVEL_SAME_PLATE = 150
# Hours before the next try when the run's time is up or the kibo near the teleports ran out
RETRY_HOURS = 4
# FarmSpecies as it comes, see module/config/kibo/kibo.args.yaml
FARM_SPECIES_DEFAULT = 'KiboSpecies_500185'
# Metres from a landing to the camps of a species the codex lacks or the player chose: 12 of the 143 species with a camp
# have none within kibo_radius, 利牙虎 the farthest (411)
FAR_RADIUS = 420.
# A spot of a species the codex lacks weighs this many kibo in the order of the legs
MISSING_WEIGHT = 2
# Seconds between two looks for kibo plates on the frames of a walk (the navigator screenshots every ~0.3 s)
WAY_LOOK = 0.6
# A kibo met on the way that was not caught: plates seen within this many metres of where the character stood are
# left alone for WAY_FORGET seconds (it got away, or it is out of reach)
WAY_SKIP_METRES = 30.
WAY_FORGET = 900
# CodexHunt: the map, and the level it goes to for the species that have no camp at the one below
CODEX_HUNT_LEVEL = (100000, 2)
# Farm mode: seconds a run waits for a respawn before it hands the device back, minutes between runs at the most, but
# to the respawn itself if that is over so many minutes away (a camp that is back at 04:00), minutes before a run after
# the cards ran out (HomeProduce makes more)
FARM_MAX_WAIT = 150.
FARM_RUN_GAP = 10
FARM_LONG_WAIT = 120
FARM_NO_CARD_MINUTES = 60
# If the button of the own kibo was ever read. Else this player has none
FOLLOWER_READ = []


def week_days_left(now=None):
    """
    Returns:
        int: Server days left in the week, today included: 7 on Monday after 04:00, 1 on Sunday (until Monday 04:00)
    """
    return 7 - server_date(now).weekday()


class KiboHuntOver(Exception):
    """Enough kibo caught, or no card left to throw: the route stops"""
    pass


class KiboCatch(
    BossCatchMixin, BossCountMixin, KiboCollectMixin, KiboFarmMixin, FieldWorldGuard, FieldCombat, World, MapLevel,
    KiboCatchUI
):
    # Stand in the middle of a spot, star-link reaches 26 m around; blocked on the way this close is close enough
    STOP_THRESHOLD = 5.
    STOP_BLOCKED = 12.
    # A kibo of the data may have been caught by the player, or wander off: many misses in a row are normal
    FAILURES_IN_ROW = 15

    # Kibo to catch in this run, caught so far, and if cards ran out or box filled
    kibo_need = 0
    kibo_caught = 0
    kibo_no_card = False
    kibo_boss_no_card = False
    kibo_card_unreadable = False
    kibo_box_full = False
    # If the last kibo of this spot ended with one of KIBO_OVER
    _kibo_spot_over = False
    # If this hunt only wants first catches: the last places of the house are kept, see kibo_room_kept()
    kibo_first_only = False
    kibo_record: RouteRecord = None
    # If the follower kibo was out before the hunt put it away, None before the first spot
    kibo_follower_was_out = None
    kibo_log: KiboSpotLog = None
    # Level of the weakest character, None if not known, and the levels of the maps as read for this hunt
    kibo_team = None
    kibo_map_levels = None
    # If 群星的试炼·一 is done, None if not known: it changes the kibo of the random camps
    kibo_trial = None
    # World bearing of the HP bar that ended a look after a catch, None if none
    kibo_bar_bearing = None
    # If a lifted look came to nothing because the view did not turn up
    kibo_view_stuck = False
    # Plates of the last screenshot looked at whose name was not read
    _kibo_unread = ()
    # time.time() of the last plate whose name was not read, for a hunt that strikes (farm_kill_plain)
    kibo_unread_at = 0.
    # And those `wanted` refused; of a whole look round: (name, world bearing, metres or None if far) of each
    _kibo_refused = ()
    kibo_passed = ()
    # The plate kibo_look() turned to, None if none, and if the word SPECIAL is above it
    kibo_sighted_plate = None
    kibo_sighted_word = False
    # If the look round at the last spot of the farm or the collection found one
    kibo_spot_sighted = False
    # Of the last look round: (bearing, screenshot) of each view
    kibo_look_views = ()
    # If the last look of the collection found an HP bar instead: a kibo of the camp, or an enemy beside an empty one
    kibo_spot_bar = False
    # Level of the kibo in front by its plate and the tables, 0 if not known, see kibo_beatable()
    kibo_level = 0
    # {(plane, species id): the slot a catch of it ended with}, 'cheapest' starts there the next time
    _kibo_card_min = None
    # Kibo met on the way: 'catch' stops the walk and catches, 'observe' only writes them in the log, '' off.
    # kibo_hunt() turns it to 'catch' while it runs, the farm modes walk to their own targets
    kibo_on_way = ''
    # TurnLimit, no new spot is started once it is reached, None for no limit
    kibo_hunt_deadline = None
    # Spots farther than this from every landing point are left out, metres. 200 (not target.KIBO_RADIUS 80): the
    # navigator flies the legs, the visit log ranks the spots, and the 80 m ring held few spots with kibo
    kibo_radius = 200.

    def kibo_missing(self):
        """
        Returns:
            int: Kibo still to catch for the daily and the weekly target
        """
        self.config.KiboCaughtToday.update()
        self.config.KiboCaughtWeek.update()
        today = self.config.KiboCaughtToday.Value
        week = self.config.KiboCaughtWeek.Value
        weekly = self.config.KiboCatch.WeeklyTarget
        # The week's catches spread over the days left: a few each day instead of hours on one day
        days = week_days_left()
        share = -(-max(weekly - (week - today), 0) // days) - today
        need = max(self.config.KiboCatch.DailyTarget - today, min(share, weekly - week), 0)
        logger.attr('KiboCaught', f'today {today}, week {week}, {days} days left, need {need}')
        return need

    def kibo_species(self):
        """
        Returns:
            list[KiboSpecies] | None: The species to hunt, None for any
        """
        species = self.config.KiboCatch.Species
        if species == 'any':
            return None
        species = [KiboSpecies.find(species)]
        if not has_camp(species):
            logger.warning(f'{species[0].cn} has no camp in the open world, there is nothing to catch in this mode. '
                           + ('It has a boss: choose 定点刷种 and 刷种目标奇波' if is_farmable(species[0], False)
                              else 'Please choose another 奇波种类'))
            if not is_farmable(species[0], False):
                from tasks.kibo_planner.catalog import origin_log
                logger.warning(origin_log(species[0]))
        return species

    def kibo_codex_missing(self):
        """
        Returns:
            set[int]: KiboSpecies ids the codex lacks, or known to be never star-linked
        """
        missing = {s.id for s in missing_species(CodexRecord.for_config(self.config), self.kibo_catch_record())}
        # 珍迹 kibo stand at one of many places, KiboRare looks for them
        return missing - RARE_SPECIES

    @staticmethod
    def kibo_queue_species(entry):
        """
        Args:
            entry (dict): Of load_planner_catch_queue()

        Returns:
            set[int]: KiboSpecies ids it may catch
        """
        bosses = {boss.id: boss.pet for boss in WorldBoss.instances.values()}
        return {s.id for s in species_family(entry['species'] or bosses.get(entry['boss_id']), entry['family'])}

    def kibo_run_species(self, mode):
        """
        Args:
            mode (str): KiboCatch.Mode

        Returns:
            set[int]: KiboSpecies ids this run may catch
        """
        if mode == 'planner' and (queue := load_planner_catch_queue(self.config)):
            return set().union(*map(self.kibo_queue_species, queue))
        if mode == 'farm':
            species = self.config.KiboCatch.FarmSpecies
            species = farm_rotation(species) if self.config.KiboCatch.FarmRotation else [species]
            return {s.id for spec in species for s in species_family(spec, self.config.KiboCatch.FarmFamily)}
        missing, species = self.kibo_codex_missing(), self.kibo_species()
        return missing if species is None else missing & {s.id for s in species}

    def kibo_room_for(self, mode):
        """
        Args:
            mode (str): KiboCatch.Mode

        Returns:
            bool: False if the last places of the house are kept and nothing of this run would be a first catch, or if
                only the last one is left
        """
        if kibo_room_special(self.config):
            logger.warning(last_room_text(self.config))
            return False
        least = NUMBER_ROOM if mode == 'codex' else 0
        if not kibo_room_kept(self.config, least) or first_catches(self.config, self.kibo_run_species(mode)):
            return True
        logger.warning('奇波小屋剩下的空位留给特殊奇波，要抓的都星结过了，等你腾出位置 / '
                       'The last places are kept for special kibo, and what is wanted was caught before')
        return False

    def kibo_map_level(self, plane):
        """
        The level of a map, read only where it decides: not for a team that is strong enough for every camp at the
        highest level APC can read, nor without a known team.

        Returns:
            int: 0 if not read. Its camps then count with the lowest level they have

        Pages:
            in: Any
            out: page_bigmap if it was read
        """
        camps = kibo_camps(plane, trial=self.kibo_trial)
        if not self.kibo_team or not camps:
            return 0
        if all(camp.level(max(MAP_LEVEL_BUTTON)) <= self.kibo_team + LEVEL_MARGIN for camp in camps):
            return 0
        return self.map_level_get(plane)

    def kibo_trial_done(self):
        """
        Returns:
            bool | None: If 群星的试炼·一 is done. The big map says yes, where nothing is written about it yet

        Pages:
            in: Any
            out: page_bigmap if it was read
        """
        done = first_trial_load(self.config)
        if not done:
            self.map_level_get(KIBO_PLANES[0])
            done = first_trial_load(self.config)
        if done is None:
            logger.info('不知道群星的试炼·一是否完成：部分营地的奇波有两份名单，两份都算，到了以名牌为准 / '
                        'Not known if 群星的试炼·一 is done: camps with two lists of kibo count with both')
        return done

    def kibo_plan_spots(self, plane, species=None, map_level=0, missing=()):
        """
        Returns:
            list[RouteTarget]: Spots of a map for the team, out of the fog and open by the story, see kibo_spots()
        """
        locked = self.collect_locked()
        teleports = [t for t in self.world_teleports(plane) if t.id not in locked]
        spots = kibo_spots(plane, teleports, species=species, radius=FAR_RADIUS if species else self.kibo_radius,
                           far=FAR_RADIUS, log=self.kibo_log, missing=missing, team=self.kibo_team,
                           map_level=map_level, fog=fogged_regions(Teleport.instances.values(), locked),
                           trial=self.kibo_trial)
        return CampStory.for_config(self.config).open(spots)

    def kibo_plans(self, record, need):
        """
        One plan per map in the order of KIBO_PLANES, the legs with the most kibo per minute first. A map is looked at
        when its turn comes: its level may have to be read.

        Args:
            record (RouteRecord):
            need (int): Kibo to catch, the plan takes a few spots more than that per map

        Yields:
            RoutePlan:
        """
        species = self.kibo_species()
        log = self.kibo_log
        # Any species counts for the quests; one the codex lacks or that was never star-linked also
        # moves the codex, 探索度 and 奇波侦查队, its spots first
        missing = self.kibo_codex_missing() if species is None or self.kibo_first_only else set()
        if self.kibo_first_only:
            species = [s for s in species or KiboSpecies.instances.values() if s.id in missing]
            if not species:
                return
        self.kibo_team = team_level(self.config)
        self.kibo_map_levels = {}
        self.kibo_trial = self.kibo_trial_done()

        def value(leg):
            chance = log.value if log is not None else spot_prior
            kibo = sum(chance(t) * (MISSING_WEIGHT if t.ref in missing else 1) for t in leg.targets)
            return kibo / (spot_seconds(leg.length) + (len(leg.targets) - 1) * SPOT_SECONDS)

        for plane in KIBO_PLANES:
            level = self.kibo_map_levels[plane] = self.kibo_map_level(plane)
            spots = self.kibo_plan_spots(plane, species=species, map_level=level, missing=missing)
            spots = record.filter(spots)
            logger.info(f'Kibo camps of {plane}: {len(spots)} spots, team {self.kibo_team or "?"}, '
                        f'map level {level or "?"}')
            spots = spots[:max(need * 2, 8)]
            if not spots:
                continue
            plan = plan_route(spots, self.world_teleports(plane), plane=plane, max_leg_length=LEG_LENGTH)
            plan.legs.sort(key=value, reverse=True)
            if plan.legs:
                logger.info(f'Kibo plan of {plane}: {plan.legs[:3]}')
                yield plan

    @contextmanager
    def kibo_codex_level(self):
        """
        CodexHunt: 新芽山谷 at map level II for a hunt while the codex lacks a species that has a camp there and none at
        level I, by the tables for this account. The level it had comes back afterwards, also on an error (MapLevel.
        map_level_hold; the restart after a crash puts it back too).

        In the tables of client 1.0.1 there is no such species: the 12 that the level page names as new from II on
        stand at I too once 群星的试炼·一 is done, and before that no level can be chosen.

        Pages:
            in: Any
            out: page_bigmap when the level was changed and put back
        """
        if self.config.KiboCatch.CodexHunt is not True or self.kibo_species() is not None:
            yield
            return
        self.kibo_trial = first_trial_load(self.config)
        if not self.kibo_trial:
            logger.info('CodexHunt: the map levels open with 群星的试炼·一, which is not known to be done')
            yield
            return
        plane, level = CODEX_HUNT_LEVEL
        missing = self.kibo_codex_missing() & camp_species(plane, level, self.kibo_trial)
        missing -= camp_species(plane, level - 1, self.kibo_trial)
        self.kibo_team = team_level(self.config)
        # With a camp the team can take at that level
        spots = self.kibo_plan_spots(plane, species=missing, map_level=level, missing=missing) if missing else []
        wanted = missing & {spot.ref for spot in spots}
        # A map above it has them already
        if not wanted or self.map_level_get(plane) >= level:
            logger.info('CodexHunt: no missing species needs a higher map level')
            yield
            return
        logger.info(f'CodexHunt: {sorted(KiboSpecies.find(s).cn for s in wanted)} live from map level II on')
        with self.map_level_hold(plane, level):
            self.ui_goto_main()
            yield

    def kibo_caught_add(self, spot, times=1):
        self.kibo_caught += times
        with self.config.batch_set():
            self.config.KiboCaughtToday.add(times)
            self.config.KiboCaughtWeek.add(times)
        if self.kibo_log is not None and spot is not None:
            self.kibo_log.add(spot)
            self.kibo_log.save()

    def kibo_seen_add(self, spot):
        # A kibo locked on and not caught: it lives here, the spot is worth another look
        if self.kibo_log is not None and spot is not None:
            self.kibo_log.add(spot, caught=False)
            self.kibo_log.save()

    def kibo_follower_away(self):
        """
        Put the follower kibo away for the hunt/boss catch: a big follower stands next to the character, hides
        nearby kibo (live 12-04: the 2 m wolf filled a third of the screen), and can finish off a weakened boss.
        Re-checks on every call because revives or teleports can auto-summon the follower back out.

        Pages:
            in: page_main
        """
        if hasattr(self.device, 'screenshot'):
            self.device.screenshot()
        state = self.follower_state()
        if state:
            FOLLOWER_READ[:] = [True]
        if self.kibo_follower_was_out is None and state:
            self.kibo_follower_was_out = self.follower_due_take() or state == 'out'
        if state == 'out':
            self.follower_set(False)

    def world_hud_interrupts(self):
        interrupts = super().world_hud_interrupts()
        if self.kibo_on_way:
            interrupts = interrupts + [(self.is_kibo_on_way, self.handle_kibo_on_way)]
        return interrupts

    def on_route_stop_begin(self, stop, record=None, plane=None):
        # A kibo that comes at her near its camp is caught, FieldWorldGuard would fight it (_farm_engaged_target_boss)
        target = getattr(stop, 'target', None)
        self._farm_target_spot = target if target is not None and target.kind == 'kibo' else None
        self.kibo_stand = self.kibo_stand_next = None
        self.kibo_no_stand = False
        if self._farm_target_spot is not None:
            # Outside of the alarm of kibo that attack by themselves, the target stays what it is
            stand = self.kibo_stand_plan(target.plane or plane, target.position, target)
            if stand is not None:
                stop.position = stand.position
                if stand.rise is not None:
                    # The way goes to the ground there, not to the height of the camp
                    stop.target = self._farm_target_spot = replace(target, height=stand.height)
        return super().on_route_stop_begin(stop, record=record, plane=plane)

    def route_walk(self, via, stop, threshold=None, height=None):
        """
        A walk to a camp whose kibo came at her has arrived: what is to be caught is here. With little HP left it is
        a walk that failed, the next one starts at a landing
        """
        # Not for the walks of the farm, farm_goto_spot() sees to them
        if stop.target is None or stop.target is not self._farm_target_spot:
            return super().route_walk(via, stop, threshold=threshold, height=height)
        self._farm_boss_engaged = False
        result = super().route_walk(via, stop, threshold=threshold, height=height)
        if result == 'combat' and self._farm_boss_engaged and self.hp_ratio() >= self.FLEE_HP:
            return 'arrive'
        return result

    @property
    def _kibo_way_state(self):
        state = self.__dict__.get('_kibo_way')
        if state is None:
            state = self.__dict__['_kibo_way'] = {'last': 0., 'skip': [], 'plates': [], 'seen': 0, 'tries': 0}
        return state

    def kibo_way_skip_add(self):
        state = self._kibo_way_state
        here = self.minimap.position
        if here is not None:
            state['skip'].append((self.minimap.plane, here, time.time()))

    def is_kibo_on_way(self):
        """
        A kibo name plate on a frame of the walk, not near a place where one got away lately.

        Returns:
            bool:
        """
        state = self._kibo_way_state
        now = time.time()
        if now - state['last'] < WAY_LOOK:
            return False
        state['last'] = now
        image = self.device.image
        if self.is_flying():
            # From the air the kibo is far below, gone from view by the time she has landed (live 12-17: 3 of 3)
            return False
        plates = [p for p in kibo_plates_fast(image) if has_label(image, p)]
        if not plates:
            return False
        plane, here = self.minimap.plane, self.minimap.position
        state['skip'] = [s for s in state['skip'] if now - s[2] < WAY_FORGET]
        if here is not None and any(s[0] == plane and math.dist(s[1], here) < WAY_SKIP_METRES for s in state['skip']):
            return False
        state['seen'] += 1
        result = getattr(self.minimap, 'result', None)
        camera = getattr(result, 'camera', None)
        state['bearing'] = None
        if camera is not None:
            plate = min(plates, key=lambda p: abs(p.body[0] - CROSSHAIR[0]))
            state['bearing'] = (camera + math.degrees(math.atan((plate.body[0] - CROSSHAIR[0]) / FOCAL_PX))) % 360
        logger.info(f'[KiboWay] {plane} {here} camera {camera} bearing {state["bearing"]}: {plates}')
        if self.kibo_on_way != 'catch':
            # Observed: the walk goes on, the same kibo is not written again for a while
            self.kibo_way_skip_add()
            return False
        state['plates'] = plates
        return True

    def handle_kibo_on_way(self):
        """
        A kibo seen on the way: catch it where the walk stopped, then the walk goes on.

        Returns:
            bool: True, handled
        """
        state = self._kibo_way_state
        state['tries'] += 1
        self.kibo_way_skip_add()
        special = self.field_special_kibo()
        if special is not None and not (special[0] == 'marker' and self.field_special_marker()):
            logger.warning('Kibo on the way next to a special kibo, leaving it')
            return True
        self.device.screenshot()
        if self.is_mounted():
            self.mount_set(False)
        if state.get('bearing') is not None:
            # Landing or stopping turned the view, look where the plate was
            self.camera_set(state['bearing'], threshold=15)
        result = self.kibo_try_here(spot=None)
        logger.info(f'[KiboWay] try: {result}')
        return True

    def kibo_lock_off(self):
        """
        Let go of a locked enemy: the view holds on to it, a look round saw seven times the same (live 12-23).

        Returns:
            bool: If nothing is locked any more
        """
        for _ in range(LOCK_OFF_TAPS):
            if not self.is_field_locked_on():
                return True
            self.field_tap(FIGHT_LOCKON)
            timer = Timer(LOCK_OFF_SECONDS).start()
            while self.is_field_locked_on(self.device.screenshot()) and not timer.reached():
                pass
        if self.is_field_locked_on():
            logger.warning('The lock on an enemy stays, the look round may not turn')
            return False
        return True

    def kibo_plates_new(self, plates):
        """
        Args:
            plates (list[KiboPlate]): Of catch_plates()

        Returns:
            list[KiboPlate]: The special ones, 珍迹 too, else those of species the codex lacks, else all. A species
                never caught has no icon, but not every plate without one is new: a dim icon is missed too
        """
        if len(plates) < 2:
            return plates
        special = [p for p in plates if self.kibo_is_special(p)]
        return special or [p for p in plates if self.kibo_is_new(p)] or plates

    def kibo_is_special(self, plate):
        """
        Args:
            plate (KiboPlate): On this screenshot

        Returns:
            bool: If it tells a special kibo, 珍迹 too: by its name, or by the word SPECIAL above it, the only sign of a
                闪光 one, whose name is that of an ordinary kibo
        """
        # One with the icon was found without its name, and nothing but the name tells a 珍迹 kibo
        name = plate.name or plate_name(self.device.image, plate)
        return is_shiny_name(name) or is_rare_name(name) or plate_word(self.device.image, plate) == 'special'

    def kibo_is_new(self, plate):
        """
        Args:
            plate (KiboPlate): Of catch_plates()

        Returns:
            bool: If the codex lacks its species
        """
        return bool(plate.name) and any(
            plate.name == getattr(KiboSpecies.instances[k], game_lang()) for k in self.kibo_codex_missing())

    def kibo_look(self, wanted=None, pack=False, above=True):
        """
        Turn the camera round in steps until the name plate of a kibo shows on the world HUD.

        Args:
            wanted (callable): plate -> bool or int, plates it refuses are passed over, and of the others those with the
                highest number come first; None to take any
            pack (bool): After a catch. The others of a camp (1 to 3 kibo) stand near and mostly fight her, with an HP
                bar instead of the plate: the look ends at the first bar, `kibo_bar_bearing`. In 6 of 6 looks round
                after a catch (12-25) nothing had a plate, 13 to 15 s each, and a kibo with a bar hit her in 5.
                Without it a plate in a later view comes first, `kibo_bar_bearing` is the first bar if there is none
            above (bool): If an empty camp of kibo that fly gets a look up as well, about 15 s. The camps of the
                butterflies were never empty in 28 visits of the farm, so it costs hardly anything there

        Returns:
            float | None: World bearing of the kibo nearest to the middle of the screen, None if none in sight

        Pages:
            in: page_main
        """
        self.kibo_lock_off()
        self.kibo_bar_bearing = None
        self.kibo_look_views, self.kibo_passed = [], []
        # Of this look, a stand whose view needs no lift knows nothing of it
        self.kibo_view_stuck = False
        stand = self.kibo_stand_here()
        if stand is not None and stand.rise is None and not stand.hidden and not pack \
                and stand is self.kibo_stand_next and self.kibo_stand_into(wanted):
            # Where a plate came in sight, or None in the middle of the camp
            stand = self.kibo_stand
            if self._kibo_ahead and self._kibo_ahead_seen[0] is not None and not self.is_special_here(census=False):
                # Straight at it. Live 12-28 07:56: 羊面悍狼 by its name 11 m from the camp, 2 s later one more look had
                # nobody, and she walked on into the pack
                camera, plates, self.device.image = self._kibo_ahead_seen
                return self._kibo_sight_set(camera, plates, stand)
        if stand is not None:
            bearing = self._kibo_look_stand(stand, wanted)
            if bearing is not None or pack or self.kibo_bar_bearing is not None:
                return bearing
            if stand.rise is not None:
                logger.info('No kibo in sight up there' + ('' if not self.kibo_unsure() else ', that tells nothing'))
                return None
            if stand.hidden:
                # See farm_hidden()
                logger.info('No plate at a camp whose kibo disguise themselves')
                return None
            # Behind something, or nobody there: only from the middle an empty camp is one. With a special kibo here she
            # stays and looks round for it
            self.kibo_stand_into()
        unread, self._kibo_unread = [], []
        # The first step is not measured yet, a bit less
        turned, last, ask = 0, None, KIBO_LOOK_STEP - 4
        bearing_timer = Timer(KIBO_BEARING_SECONDS).start()
        for k in range(KIBO_LOOKS):
            if k:
                self.joystick.camera_rest()
            for _ in range(1 if k else KIBO_LOOK_FRAMES):
                camera = self.minimap.update(self.device.screenshot()).camera
                if camera is not None or bearing_timer.reached():
                    break
            if k:
                # What the view really turned: more views if it was less than asked, the next one closer if it was more
                step = max(angle_diff(camera, last), 0) if None not in (camera, last) else KIBO_LOOK_STEP
                turned += step
                if step >= ask / 2:
                    ask = min(max(ask * KIBO_LOOK_STEP / step, 55), KIBO_VIEW)
                # Else the drag was lost, right after a landing mostly (12-26, 12-27: 37 of 156 looks), and the next one
                # turns as far as any: 90 degrees left a gap beside the first view, which has KIBO_VIEW
            last = camera
            more = k < len(PACK_TURNS) if pack else turned < 360 - KIBO_VIEW and k < KIBO_LOOKS - 1
            if more:
                # The search takes half a second, the view turns on meanwhile. What it finds is on this frame, and
                # kibo_approach() faces the kibo anyway
                self.joystick.camera_turn(PACK_TURNS[k] if pack else ask)
            # Without the 「Lv.N」 box a match is a leaf edge or a glow (live 12-20: 0.74 on a dark leaf at a camp)
            plates = self._kibo_plates_wanted(wanted)
            self.kibo_look_views.append((camera, copy(self.device.image)))
            if camera is not None:
                unread += [self._kibo_bearing(camera, plate.body[0]) for plate in self._kibo_unread]
                self.kibo_passed += [(plate.name, *self.kibo_place(camera, plate)) for plate in self._kibo_refused]
            if not plates and camera is not None and self.kibo_bar_bearing is None and (bars := self._kibo_spot_bars()):
                bar = bars[0]
                self.kibo_bar_bearing = self._kibo_bearing(camera, bar.x + bar.w / 2)
                if pack:
                    logger.info(f'In a fight after the catch, no more looks: {bars}')
                    break
                logger.info(f'HP bar at bearing {self.kibo_bar_bearing:.0f}: {bars}')
            if not plates or camera is None:
                if not more:
                    break
                continue
            return self._kibo_sight_set(camera, plates)
        if unread and not pack and self.kibo_bar_bearing is None:
            bearing = self._kibo_look_unread(unread, wanted)
            if bearing is not None:
                return bearing
        if above and not pack and self.kibo_bar_bearing is None \
                and is_flying_near(self.minimap.plane, self.minimap.position):
            bearing = self._kibo_look_up(wanted)
            if bearing is not None:
                return bearing
        logger.info('No kibo in sight')
        self.kibo_sighted_plate = None
        if self.kibo_stand is not None and not pack and self.kibo_bar_bearing is None \
                and self.kibo_stand_into(wanted):
            # Stopped short of the place outside of their alarm, or gone from it
            return self.kibo_look(wanted, above=above)
        return None

    def _kibo_plates_wanted(self, wanted=None):
        """
        Args:
            wanted (callable): plate -> bool or int, see kibo_look(): 0 is passed over, of the others the highest are
                taken

        Returns:
            list[KiboPlate]: On this screenshot. Those of special kibo alone if there are any, whatever is wanted
        """
        self._kibo_unread, self._kibo_refused = [], []
        plates = catch_plates(self.device.image, unread=self._kibo_unread)
        if self._kibo_unread:
            self.kibo_unread_at = time.time()
        # The word may be read above a name that is not
        if special := [plate for plate in plates + self._kibo_unread if self.kibo_is_special(plate)]:
            return special
        if wanted is None:
            return plates
        ranks = [int(wanted(plate)) for plate in plates]
        self._kibo_refused = [plate for plate, rank in zip(plates, ranks) if not rank]
        return [plate for plate, rank in zip(plates, ranks) if rank and rank == max(ranks)]

    def _kibo_sight_set(self, camera, plates, stand=None, pitch=None):
        """
        Args:
            camera (float): Bearing of the view of this screenshot
            plates (list[KiboPlate]): On it, the one nearest to the middle is taken
            stand (Stand): Where she looks from outside of the camp, None in the middle of it: how far it is to the kibo
            pitch (float): Degrees the view looks up if it was lifted, None for the level view

        Returns:
            float: World bearing of its kibo
        """
        plate = min(self.kibo_plates_new(plates), key=lambda p: abs(p.body[0] - CROSSHAIR[0]))
        up = None
        if pitch is None:
            bearing, metres = self.kibo_place(camera, plate)
            if metres is None and stand is not None:
                bearing = (camera + view_angle(plate.body[0], stand.metres)) % 360
        else:
            away = stand.away if stand is not None else PLATE_FAR_METRES - CAMERA_BOOM
            aside, up = sight_of(plate.body, pitch, away)
            bearing, metres = (camera + aside) % 360, None
        logger.info(f'Kibo in sight: {plate}, bearing {bearing:.0f}'
                    + (f', {up:.0f} degrees up' if up is not None else '')
                    + (f', {metres:.0f} m away' if metres is not None else '')
                    + (f', {plate.name} by its name' if plate.level else ''))
        self.kibo_sighted = {'plate_y': plate.icon[1], 'bearing': round(bearing),
                             'metres': None if metres is None else round(metres, 1),
                             'screen': round(self._kibo_bearing(camera, plate.body[0]))}
        if up is not None:
            # For the aim, and nothing is looked for on the level view
            self.kibo_sighted['up'] = round(up)
        self.kibo_sighted_plate = plate
        self.kibo_sighted_word = plate_word(self.device.image, plate) == 'special'
        self.kibo_bar_bearing = None
        return bearing

    def _kibo_look_stand(self, stand, wanted=None):
        """
        The look at a camp from outside of its alarm: one view holds the 6 m its kibo walk about, no look round. For a
        camp above the picture the view is lifted, and level again afterwards. The screenshot stays the one of the look.

        Args:
            stand (Stand): Where she is
            wanted (callable): See kibo_look()

        Returns:
            float | None: See kibo_look()
        """
        here = self.minimap.position
        bearing = math.degrees(math.atan2(stand.camp[0] - here[0], stand.camp[1] - here[1])) % 360
        self.camera_set(bearing, threshold=10)
        self.kibo_sighted_plate = None
        if not stand.is_over:
            # A plate is missed on a frame now and then
            return self._kibo_look_frames(wanted, stand, frames=STAND_LOOKS)
        return self._kibo_look_lifted(wanted, stand)

    def _kibo_look_frames(self, wanted=None, stand=None, pitch=None, frames=None, seconds=0.):
        """
        Look without a turn.

        Args:
            wanted (callable): See kibo_look()
            stand (Stand): Where she looks from
            pitch (float): Degrees the view looks up if it was lifted, None for the level view
            frames (int): Screenshots at most, None for as many as fit in `seconds`
            seconds (float):

        Returns:
            float | None: See kibo_look()
        """
        timer, count = Timer(seconds).start(), 0
        while count < frames if frames is not None else not (count and timer.reached()):
            count += 1
            camera = self.minimap.update(self.device.screenshot()).camera
            if camera is None:
                continue
            if plates := self._kibo_plates_wanted(wanted):
                return self._kibo_sight_set(camera, plates, stand, pitch=pitch)
            if self.kibo_bar_bearing is None and (bars := self._kibo_spot_bars()):
                self.kibo_bar_bearing = self._kibo_bearing(camera, bars[0].x + bars[0].w / 2)
                logger.info(f'HP bar at bearing {self.kibo_bar_bearing:.0f}: {bars}')
        return None

    def _kibo_look_lifted(self, wanted=None, stand=None, turns=1):
        """
        Lift the view, look, lift it once more, look, and level it again. The screenshot stays the one of the look.

        Args:
            wanted (callable): See kibo_look()
            stand (Stand): Where she looks from. Without one right below, all of it lifted twice
            turns (int): Views to the side in the last lift

        Returns:
            float | None: See kibo_look()
        """
        found, lifts = None, 0
        self._kibo_view_rest()
        level = self.device.image
        for lift in range(1, HIGH_LIFTS + 1):
            if not self._kibo_view_turn(HIGH_LIFT):
                self.kibo_view_stuck = True
                break
            lifts = lift
            if stand is None and lift < HIGH_LIFTS:
                continue
            for k in range(turns if lift == HIGH_LIFTS else 1):
                if k and not self.joystick.camera_turn_rest(360 / turns).seen:
                    # That side was not looked at
                    self.kibo_view_stuck = True
                found = self._kibo_look_frames(
                    wanted, stand, pitch=VIEW_PITCH + HIGH_LIFT * lift,
                    seconds=LIFT_LOOK_SECONDS if turns == 1 else FLYING_LOOK_SECONDS)
                if found is not None:
                    break
            if found is not None:
                break
        image = self.device.image
        for _ in range(lifts):
            if not self._kibo_view_turn(-HIGH_LIFT):
                logger.warning('The view stays lifted')
                break
        if lifts and turns == 1 and not is_view_same(level, self.device.image):
            # Her head may have come into the picture, or a big kibo. The aim levels what it lifted itself
            logger.info('The view after the look is not the one from before it')
        self.device.image = image
        return found

    def _kibo_look_unread(self, bearings, wanted=None):
        """
        After a look round that found nobody: once more at the plates whose name was not read, half covered by grass or
        by her, or caught while the view turned. 12 empty looks of 12-25 to 12-27 had one.

        Args:
            bearings (list[float]): Where they were
            wanted (callable): See kibo_look()

        Returns:
            float | None: See kibo_look()
        """
        looked = []
        for bearing in bearings:
            if len(looked) >= UNREAD_LOOKS:
                break
            if any(abs(angle_diff(bearing, other)) < KIBO_VIEW / 2 for other in looked):
                continue
            looked.append(bearing)
            logger.info(f'A plate at bearing {bearing:.0f} without a name, once more')
            self.camera_set(bearing, threshold=10)
            found = self._kibo_look_frames(wanted, frames=STAND_LOOKS)
            if found is not None:
                return found
        return None

    def _kibo_look_up(self, wanted=None):
        """
        At a camp of kibo that fly, after nobody was in the level view: what flies above her.

        Returns:
            float | None: See kibo_look()
        """
        logger.info('No kibo in the level view, they fly here: a look up')
        return self._kibo_look_lifted(wanted, turns=FLYING_TURNS)

    def _kibo_view_rest(self):
        """
        Wait until the view stands: for a second after a landing the game moves the camera by itself, and a drag in
        that time was lost (live 12-27).
        """
        last = self.device.screenshot()
        for _ in self.loop(timeout=VIEW_REST_SECONDS):
            if is_view_same(last, self.device.image):
                break
            last = self.device.image

    def _kibo_view_turn(self, degrees):
        """
        Turn the view up, or down with negative degrees, and wait until it stands. A drag that was lost is seen by the
        picture and made once more: the view would be left looking at the ground after the way back.

        Returns:
            bool: If the view turned
        """
        for _ in range(LIFT_DRAGS):
            before = self.device.screenshot()
            self.camera_pitch(degrees)
            for _ in self.loop(timeout=TURN_SECONDS):
                pass
            if not is_view_same(before, self.device.image):
                return True
            logger.info(f'The view did not turn by {degrees:.0f} degrees')
        return False

    @staticmethod
    def _kibo_bearing(camera, x):
        """World bearing of what stands at screen x"""
        return (camera + math.degrees(math.atan((x - CROSSHAIR[0]) / FOCAL_PX))) % 360

    def kibo_place(self, camera, plate):
        """
        Args:
            camera (float): Bearing of the view of this screenshot
            plate (KiboPlate): On it

        Returns:
            tuple[float, float | None]: World bearing of the kibo from her, and metres to it, None for one whose plate
                has the size of a far one
        """
        scale = plate_scale(self.device.image, plate) or plate.scale
        if scale < PLATE_NEAR:
            return self._kibo_bearing(camera, plate.body[0]), None
        # The size of one found by its icon is only known now
        right, ahead = view_spot(plate.icon[0] + PLATE_BODY[0] * scale, plate_metres(scale))
        return (camera + math.degrees(math.atan2(right, ahead))) % 360, math.hypot(right, ahead)

    @staticmethod
    def _kibo_sight(camera, bearing, metres):
        """
        The way back from kibo_place(): what _kibo_bearing() has for a kibo there in a view of `camera`
        """
        if metres is None:
            return bearing
        view, ahead = math.radians(camera), math.radians(bearing)
        return math.degrees(math.atan2(metres * math.sin(ahead) + CAMERA_BOOM * math.sin(view),
                                       metres * math.cos(ahead) + CAMERA_BOOM * math.cos(view))) % 360

    @staticmethod
    def _kibo_approach_cap(plate_y):
        """
        Cap sprint steps (`~3.4 m` each) by initial plate elevation so mid-range kibos (`6-14 m`) are never
        overshot by 4 blind runs when their passive cyan plate vanishes or turns into an aggro HP bar.
        """
        if plate_y is None:
            return KIBO_APPROACH_STEPS
        if plate_y >= KIBO_FAR_Y:
            return 0
        if plate_y >= 205:
            return 1
        if plate_y >= 155:
            return 2
        return 3

    def kibo_approach(self, bearing, far=True, plate_y=None):
        """
        Close in on a kibo to ~5-9 m with it ahead, a few steps at a time: kibo walk about, a single long run ends
        beside or past them. Each step faces the kibo and looks for its plate again: a plate high on the screen is
        far, a run follows; a plate at/below `KIBO_FAR_Y` (`250`) is within ideal throw range, the approach ends.
        Stops immediately if the wild kibo aggros (`enemy_bars` appears) or a mid-range plate (`y >= 185`) vanishes
        so we never sprint past the target. One that kibo_place() has near is only turned to.
        The last step is a short walk that turns the character to the kibo, star-link mode opens facing it.

        Args:
            bearing (float): World bearing of the kibo when it was seen
            far (bool): If its plate was high on the screen when it was seen
            plate_y (int | float | None): Initial screen y of the spotted plate icon, used to cap max sprint steps

        Pages:
            in: page_main
            out: page_main
        """
        # The look round turns on while it searches
        self.joystick.camera_rest()
        steps = 0
        sighted = self.kibo_sighted or {}
        near = sighted.get('metres') is not None
        # One above her was seen from right below, on a lifted view: the height of its plate there tells no distance
        far = far and not near and sighted.get('up') is None
        # From outside of their alarm it is thrown from where she stands
        max_steps = self._kibo_approach_cap(plate_y) if far and self.kibo_stand_here() is None else 0
        last_y = plate_y
        for _ in range(max_steps):
            if not far:
                break
            result = self.minimap.update(self.device.screenshot())
            self.joystick.camera = result.camera if result.camera is not None else bearing
            with self.joystick:
                self.joystick.hold(bearing, KIBO_APPROACH_SECONDS, run=True)
            steps += 1
            self.camera_set(bearing, threshold=10)
            result = self.minimap.update(self.device.screenshot())
            if self._kibo_spot_has_aggro_bar():
                break
            plates = guard_plates(self.device.image)
            if plates and result.camera is not None:
                plate = min(plates, key=lambda p: abs(p.body[0] - CROSSHAIR[0]))
                bearing, metres = self.kibo_place(result.camera, plate)
                last_y = plate.icon[1]
                far = metres is None and last_y < KIBO_FAR_Y
            elif last_y is not None and last_y >= 185:
                # Plate was already mid-range before this 3.4 m run and disappeared: stop before overshooting
                break
        # Always align camera to the final `bearing` (even when `steps > 0` updated `bearing` on the last look),
        # because Star-link mode aims along the camera direction rather than character facing direction.
        self.camera_set(bearing, threshold=10)
        logger.info(f'Kibo approach: {steps} runs, then a turn to {bearing:.0f}')
        result = self.minimap.update(self.device.screenshot())
        if near and not self._kibo_in_view():
            # A wall behind her pushes the camera closer than CAMERA_BOOM, then kibo_place() is wrong
            bearing = sighted['screen']
            logger.info(f'Kibo approach: not there, a turn to {bearing} where the screen had it')
            self.camera_set(bearing, threshold=10)
            result = self.minimap.update(self.device.screenshot())
        self.joystick.camera = result.camera if result.camera is not None else bearing
        with self.joystick:
            self.joystick.hold(bearing, KIBO_FACE_SECONDS, run=False)
        return steps

    def _kibo_in_view(self, seconds=1):
        """
        If a plate or an HP bar is on the screenshot or on one of the next `seconds`: a plate is missed on a frame now
        and then, and the turn away from it is up to 78 degrees
        """
        timeout = Timer(seconds, count=2).start()
        while not guard_plates(self.device.image) and not self._kibo_spot_has_aggro_bar():
            if timeout.reached():
                return False
            self.device.screenshot()
        return True

    def _kibo_spot_bars(self) -> list:
        img = getattr(getattr(self, 'device', None), 'image', None)
        return enemy_bars(img, near=True) if img is not None else []

    def _kibo_spot_has_aggro_bar(self) -> bool:
        return bool(self._kibo_spot_bars())

    def kibo_defend(self):
        """
        Fight back what fights her at a spot: star-link mode stays shut until that is over, and leaving takes the fight
        along. Live 12-25 05:24, a kibo and an elite after a catch: 9 s of a star-link button that did nothing, then a
        flight under attack that lost its way for over a minute. A special kibo is never hit (field_fight).

        Returns:
            bool: If the fight is over and no special kibo is near: the kibo here can be looked for again

        Pages:
            in: page_main
            out: page_main
        """
        logger.info('In a fight at the spot, fought back first')
        # Quiet also after a fight that was left for a special kibo: no card of the hunt beside that one
        return self.field_leave_combat(fight=True) and not self.is_special_here()

    def _kibo_catch_plateless(self, min_idx: int = 0) -> str:
        """
        Catch a `behaviorType == 2` plate-less wild kibo (55 species lacking `KIBO_PLATE_ICON`) or an
        aggroed wild kibo showing red `enemy_bars` instead of a passive cyan nameplate, using the same
        3-row `wild_fly_sweep` (`use_plates=False`) + 180-deg retry proven in `KiboFarmMixin`.
        """
        if hasattr(self.device, 'screenshot'):
            self.device.screenshot()
        if self._kibo_spot_has_aggro_bar() and hasattr(self, 'field_tap'):
            self.field_tap(FIGHT_LOCKON)
        self.kibo_sighted = None
        card = self.config.KiboCatch.Card
        reserve = self.config.KiboCatch.CardReserve
        extra = {'card_min_index': min_idx} if min_idx > 0 else {}
        if self.kibo_first_only:
            extra['goal'] = 1
        res = self.farm_plain_catch(card=card, reserve=reserve, sweep=wild_fly_sweep, use_plates=False, **extra)
        if card == 'cheapest':
            min_idx = max(min_idx, int(getattr(self, 'last_card_min_index', 0) or 0))
        if res == 'none' and hasattr(self, 'joystick'):
            self.joystick.camera_turn_rest(180)
            if min_idx > 0:
                extra['card_min_index'] = min_idx
            res = self.farm_plain_catch(card=card, reserve=reserve, sweep=wild_fly_sweep, use_plates=False, **extra)
        return res

    def kibo_stop(self, stop):
        """
        Route handler at a spot: find a kibo by its name plate (or via `wild_fly_sweep` for `PLATELESS_SPECIES`
        and aggroed wild kibos whose cyan plate turned into a red HP bar), run towards it, catch it; the next one.

        Returns:
            str: 'done' if a kibo was caught here, 'skip' if no card reaches or catches the one here, 'failed' if not

        Raises:
            KiboHuntOver: When enough kibo are caught, or no card is left above the reserve

        Pages:
            in: page_main, in the middle of the spot
            out: page_main
        """
        spot = stop.target
        self._farm_target_spot = None
        kibo = target_species(spot) if spot is not None else None
        logger.hr(f'Kibo spot {kibo.cn if kibo else stop}', level=2)
        if self.kibo_stand_next is not None:
            self.kibo_stand_at(self.kibo_stand_next)
        self._kibo_spot_over = False
        caught = self.kibo_try_here(spot)
        # Nothing to come back for before the next kibo is there
        return DONE if caught else SKIP if self._kibo_spot_over else FAILED

    def kibo_here_target(self):
        """
        Returns:
            RouteTarget | None: Where the character stands as a target of the spot log, for a kibo met on the way
        """
        plane, here = self.minimap.plane, self.minimap.position
        if not plane or here is None:
            return None
        return RouteTarget(position=(round(here[0], 1), round(here[1], 1)), kind='kibo', object_id=0, spawner=0,
                           plane=plane)

    def kibo_level_again(self, bearing, plate, seen, sure):
        """
        Read the level of a kibo on two more views: a wrong digit comes from what is behind the plate. The look round
        turned on after the frame with the plate, so the view is set first.

        Args:
            bearing (float): World bearing of the kibo
            plate (KiboPlate): As it was seen, for its height on the screen
            seen (int): The level read there
            sure (callable): level -> bool, a level that needs no second reading

        Returns:
            int: The level read twice, or a sure one, 0 if every view gave another one or none
        """
        read = [seen]
        for turn in LEVEL_VIEWS:
            self.camera_set((bearing + turn) % 360, threshold=5)
            image = self.device.screenshot()
            camera = self.minimap.update(image).camera
            if camera is None:
                continue
            sight = self._kibo_sight(camera, bearing, (self.kibo_sighted or {}).get('metres'))
            place = (CROSSHAIR[0] + FOCAL_PX * math.tan(math.radians(angle_diff(sight, camera))), plate.body[1])
            plates = [p for p in guard_plates(image)
                      if has_label(image, p) and math.dist(p.body, place) <= LEVEL_SAME_PLATE]
            if not plates:
                continue
            level = plate_level(image, min(plates, key=lambda p: math.dist(p.body, place)))
            if level and (level in read or sure(level)):
                return level
            read.append(level)
        return 0

    def kibo_beatable(self, spot, plate=None):
        """
        If a kibo is not too strong for the team, by the level on its plate and the one the tables have for the camps
        around. Either may be wrong: a digit is lost or misread now and then, the tables may be behind the game.

        - A plate near the level of a camp there, or up to LEVEL_UNSURE below: the plate decides.
        - Farther below: a lost digit, the tables decide.
        - Farther above and too strong for the team: read again, twice the same number decides.

        Args:
            spot (RouteTarget | None): Where she stands
            plate (KiboPlate | None): On the last screenshot, None if none is in sight

        Returns:
            bool: True also when the team's level is not known
        """
        camps = near_camps(spot, trial=self.kibo_trial) if spot is not None else []
        map_level = (self.kibo_map_levels or {}).get(getattr(spot, 'plane', 0), 0)
        # At the level of the map, at every one APC can read where it is not known
        known = {camp.level(m) for camp in camps for m in ([map_level] if map_level else MAP_LEVEL_BUTTON)}
        table = max((camp.level(map_level) for camp in camps), default=0)
        level = plate_level(self.device.image, plate) if plate is not None else 0
        # Both of them at every camp, to see how good the tables are
        logger.attr('KiboLevel', f'plate {level or "?"}, tables {table or "?"} of '
                                 f'{sorted({camp.levels[:3] for camp in camps})} at map level {map_level or "?"}, '
                                 f'team {self.kibo_team or "?"}')

        def believed(number):
            return number if number and number >= table - LEVEL_UNSURE else table

        def fits(number):
            return any(abs(number - k) <= LEVEL_NEAR for k in known)
        self.kibo_level = believed(level)
        if not self.kibo_team:
            return True
        limit = self.kibo_team + LEVEL_MARGIN
        if level > limit >= table and not fits(level):
            again = self.kibo_level_again(self.kibo_sighted['bearing'], plate, level, sure=fits)
            logger.warning(f'A plate of level {level} where the tables have {table or "nothing"}, read again: '
                           f'{again or "not the same"}')
            self.kibo_level = believed(again)
        if self.kibo_level > limit:
            logger.warning(f'Kibo of level {self.kibo_level} here (tables {table or "?"}), too strong for a team of '
                           f'level {self.kibo_team}, leaving it')
            return False
        return True

    def kibo_try_here(self, spot):
        """
        Catch the kibo around where the character stands, up to SPOT_TRIES tries.

        Args:
            spot (RouteTarget | None): The spot of the route, None for a kibo met on the way

        Returns:
            int: Kibo caught here

        Raises:
            KiboHuntOver: When enough kibo are caught, or no card is left above the reserve
        """
        kibo = target_species(spot) if spot is not None else None
        on_way = spot is None
        if on_way:
            spot = self.kibo_here_target()
        plane = getattr(spot, 'plane', 0) if spot is not None else 0
        special = self.field_special_kibo()
        if special is not None and not (special[0] == 'marker' and self.field_special_marker()):
            # One known from the big map only, or left by the reaction the player set: its 40 m are left alone
            logger.warning('A special kibo is known near this spot, leaving it')
            return 0
        self.kibo_follower_away()
        caught = 0
        self.kibo_seen = False
        self.kibo_bar_bearing = None
        plateless = kibo is not None and kibo.id in PLATELESS_SPECIES
        cheapest = self.config.KiboCatch.Card == 'cheapest'
        # One met on the way may be any species: remembered for this spot only
        kind = (plane, kibo.id) if kibo is not None else None
        min_idx = (self._kibo_card_min or {}).get(kind, 0) if cheapest else 0

        def _remember_card():
            nonlocal min_idx
            if cheapest:
                min_idx = max(min_idx, self.last_card_min_index)
                if kind is not None and self._kibo_card_min is not None:
                    self._kibo_card_min[kind] = min_idx

        sighted = refused = False
        self.knocked_out = 0
        self.aim_late = False
        try:
            aggro_swept = False
            # One fight a spot, none with strict protection and none where a special kibo was seen: once it fights her
            # its name is gone
            defended = self.field_strict()
            for attempt in range(SPOT_TRIES):
                bearing = self.kibo_look(pack=caught > 0) if not plateless else None
                plate = self.kibo_sighted_plate if bearing is not None else None
                name = plate_name(self.device.image, plate) if plate is not None else ''
                if name:
                    logger.attr('KiboPlateName', name)
                word = plate is not None and self.kibo_sighted_word
                if word or is_shiny_name(name) or is_rare_name(name):
                    # Not the cards of the hunt: its own settings
                    sighted = defended = True
                    if self.farm_special_spot('SPECIAL' if word else name, bearing, word=word) == 'special':
                        break
                    continue
                if not self.kibo_beatable(spot, plate):
                    break
                sighted = sighted or bearing is not None
                attacked = bearing is None and caught > 0 and self.kibo_bar_bearing is not None
                at = self.kibo_bar_bearing if attacked else bearing
                if caught > 0 and at is not None and self._kibo_spot_bars() and self.is_special_here():
                    # A bar has no name: one of them may be a special kibo, that is up to its own settings
                    defended = True
                    if self.farm_special_spot('SPECIAL', at) == 'special':
                        break
                    continue
                if bearing is None and not defended and len(self._kibo_spot_bars()) > 1:
                    # One of them may be the kibo to catch, not with the other one at her back
                    defended = True
                    if self.kibo_defend():
                        continue
                    refused = True
                    # It is over as well when it was left for a special kibo: no teleport away from that one
                    self.world_held = '' if self.is_special_here() else FIGHT
                    break
                if attacked:
                    # A single one: star-link mode stays shut in a fight, 3 of 32 tries at an HP bar were a catch. The
                    # next camp takes less time
                    break
                if bearing is None:
                    has_aggro = not plateless and not aggro_swept and self._kibo_spot_has_aggro_bar()
                    if (attempt == 0 and plateless) or has_aggro:
                        if has_aggro:
                            aggro_swept = True
                        result = self._kibo_catch_plateless(min_idx=min_idx)
                        _remember_card()
                    else:
                        break
                else:
                    plate_y = self.kibo_sighted['plate_y']
                    steps = self.kibo_approach(bearing, far=plate_y < KIBO_FAR_Y, plate_y=plate_y)
                    self.kibo_sighted['runs'] = steps
                    extra = {'card_min_index': min_idx} if min_idx > 0 else {}
                    if self.kibo_first_only:
                        extra['goal'] = 1
                    if self._kibo_spot_has_aggro_bar():
                        if hasattr(self, 'field_tap'):
                            self.field_tap(FIGHT_LOCKON)
                        extra['sweep'] = wild_fly_sweep
                        extra['use_plates'] = False
                    result = self.farm_plain_catch(
                        card=self.config.KiboCatch.Card, reserve=self.config.KiboCatch.CardReserve,
                        level=self.kibo_level, **extra)
                    _remember_card()
                self.kibo_held(result)
                if result == 'special':
                    sighted = True
                    break
                if result == 'caught':
                    caught += self.caught_times
                    self.kibo_caught_add(spot, self.caught_times)
                    if self.kibo_caught >= self.kibo_need:
                        # The route stops here, the stop is not counted by route_run
                        if not on_way and spot is not None:
                            self.kibo_record.done(spot)
                        raise KiboHuntOver(f'Caught {self.kibo_caught} kibo')
                    if kibo_room_special(self.config):
                        # No way to the next one for nothing
                        self.kibo_box_full = True
                        raise KiboHuntOver(last_room_text(self.config))
                    if caught >= SPOT_CATCHES:
                        break
                    continue
                if result == 'no_card':
                    self.kibo_no_card = True
                    raise KiboHuntOver('No 星结卡 left above the reserve, or too many lost today')
                if result == 'card_unreadable':
                    self.kibo_card_unreadable = True
                    raise KiboHuntOver('Star-link card selection unconfirmed')
                if result == 'box_full':
                    self.kibo_box_full = True
                    logger.warning('奇波小屋没有空位可用，停止星结（不会自动放生）')
                    raise KiboHuntOver('奇波小屋没有空位可用')
                if self.kibo_seen:
                    self.kibo_seen_add(spot)
                if result == 'refused':
                    # Star-link does not open here, e.g. in a fight
                    if not defended and self._kibo_spot_has_aggro_bar():
                        defended = True
                        over = self.kibo_defend()
                        if over or self.is_special_here():
                            self.world_held = ''
                        if over:
                            continue
                    refused = True
                    break
                if result in KIBO_OVER:
                    self._kibo_spot_over = True
                    break
                if self.knocked_out >= KNOCK_OUTS:
                    logger.warning(f'Knocked out {self.knocked_out} times in a row, on to the next spot')
                    break
        finally:
            found = sighted or caught > 0 or self.kibo_seen
            # Enemies next to the camp kept her from looking: that says nothing about its kibo
            # and so does a camp up high that is not in sight, and an aim that ended because the picture was late
            if self.kibo_log is not None and spot is not None and (
                    found or not (refused or self.knocked_out or self.aim_late or self.kibo_unsure())):
                self.kibo_log.visit(spot, found)
                self.kibo_log.save()
        return caught

    def kibo_hunt(self, need, record=None):
        """
        Args:
            need (int): Kibo to catch
            record (RouteRecord): The route record of the config if None

        Returns:
            int: Kibo caught

        Pages:
            in: Any
            out: page_main
        """
        if record is None:
            record = RouteRecord.for_config(self.config.config_name)
        if self.kibo_log is None:
            self.kibo_log = KiboSpotLog.for_config(self.config)
        self.kibo_need = need
        self.kibo_caught = 0
        self.kibo_no_card = False
        self.kibo_boss_no_card = False
        self.kibo_card_unreadable = False
        self.kibo_box_full = False
        self.kibo_record = record
        self.kibo_follower_was_out = None
        self._kibo_card_min = {}
        self.kibo_first_only = kibo_room_kept(self.config, NUMBER_ROOM)
        on_way = self.kibo_on_way
        self.kibo_on_way = on_way or 'catch'
        try:
            for plan in self.kibo_plans(record, need):
                run = self.route_run(plan, self.kibo_stop, record=record, deadline=self.kibo_hunt_deadline)
                if run.aborted == 'time':
                    logger.info('Kibo hunt: time is up')
                    break
                if run.aborted == 'failures':
                    logger.warning('Too many kibo missed in a row, stop for now')
                    break
        except KiboHuntOver as e:
            logger.info(f'Kibo hunt over: {e}')
            record.save()
        else:
            if self.kibo_caught < need:
                logger.warning(f'Kibo left to catch: {need - self.kibo_caught}, try again later')
        finally:
            self.kibo_on_way = on_way
            self._farm_target_spot = None
            self.kibo_first_only = False
        if self.kibo_follower_was_out:
            # The follower as the player had it
            self.ui_goto_main()
            self.follower_set(True)
        return self.kibo_caught

    def kibo_craft_cards(self):
        """
        Returns:
            bool: If cards that ran out are made at home. After too many lost ones today they did not run out
        """
        return self.config.cross_get('HomeProduce', 'HomeProduce', 'CraftCards', default=True) and not (
            LostCards.for_config(self.config).is_over())

    def _kibo_post_run(self, caught, need, card_reserve_check=False):
        self.ui_goto_main()
        if caught:
            quests_call(self.config, ActivityQuest_6, ActivityQuest_7, ActivityQuest_11)
        if self.kibo_craft_cards():
            # A confirmed shortage on an earlier boss still counts if the
            # subsequent wild-card selection was interrupted.
            if self.kibo_no_card or self.kibo_boss_no_card or card_reserve_check or (
                caught and not self.kibo_card_unreadable
                and needs_card_crafting(self.config, stock_record=CardStockRecord.for_config(self.config))
            ):
                self.config.task_call('HomeProduce', force_call=False)
        if self.kibo_box_full:
            self.config.task_delay(minute=BOX_FULL_DELAY, server_update=True)
        elif caught >= need or self.kibo_no_card:
            self.config.task_delay(server_update=True)
        else:
            # The kibo near the teleports ran out or got away, try again later
            self.config.task_delay(minute=RETRY_HOURS * 60, server_update=True)

    def kibo_farm_run(self):
        """
        Farm mode: a run of at most TimeLimit minutes round the spots of FarmSpecies, FarmCount kibo a day. Between
        runs the scheduler has the device; the next run comes when the next spot respawns (the farm's clocks are
        kept in config/<config>.kibo_farm.json), at the latest FARM_RUN_GAP minutes later.

        Pages:
            in: Any
            out: page_main
        """
        state = self.kibo_farm_state()
        need = self.config.KiboCatch.FarmCount - state.caught_today
        if need <= 0:
            logger.info(f'Kibo farm: {state.caught_today} caught today, FarmCount reached')
            self.config.task_delay(server_update=True)
            return
        species = self.config.KiboCatch.FarmSpecies
        if self.config.KiboCatch.FarmRotation:
            species = farm_rotation(species)
        if farm_nowhere(species, include_family=self.config.KiboCatch.FarmFamily):
            self.config.task_delay(server_update=True)
            return
        self.kibo_caught = 0
        self.kibo_follower_was_out = None
        self.kibo_farm_deadline = TurnLimit(self.config, self.config.KiboCatch.TimeLimit * 60).start()
        self.farm_cards_only = True
        self.ui_goto_main()
        caught = self.kibo_farm(
            species,
            count=need,
            method=self.config.KiboCatch.FarmMethod,
            family=self.config.KiboCatch.FarmFamily,
            card=self.config.KiboCatch.Card,
            card_reserve=self.config.KiboCatch.CardReserve,
            boss_card='boss',
            boss_reserve=self.config.KiboCatch.BossCardReserve,
            shiny_action=self.config.KiboCatch.ShinyBossAction,
            max_wait=FARM_MAX_WAIT,
            action=self.config.KiboCatch.FarmAction,
        )
        self.kibo_farm_deadline = None
        state = self.kibo_farm_state()
        state.caught_today += caught
        state.save()
        self.ui_goto_main()
        if caught:
            quests_call(self.config, ActivityQuest_6, ActivityQuest_7, ActivityQuest_11)
        if self.kibo_no_card and self.kibo_craft_cards():
            # Cards are made at home, the farm goes on with them
            self.config.task_call('HomeProduce', force_call=False)
        if self.kibo_box_full:
            self.config.task_delay(minute=BOX_FULL_DELAY, server_update=True)
        elif state.caught_today >= self.config.KiboCatch.FarmCount:
            logger.info(f'Kibo farm: {state.caught_today} caught today, FarmCount reached')
            self.config.task_delay(server_update=True)
        elif self.kibo_no_card and LostCards.for_config(self.config).is_over():
            self.config.task_delay(server_update=True)
        elif self.kibo_no_card:
            self.config.task_delay(minute=FARM_NO_CARD_MINUTES)
        elif self.kibo_farm_closed:
            self.config.task_delay(server_update=True)
        elif self.kibo_farm_next is not None and not (
                FARM_RUN_GAP * 60 <= self.kibo_farm_next - time.time() < FARM_LONG_WAIT * 60):
            self.config.task_delay(target=datetime.fromtimestamp(max(self.kibo_farm_next, time.time() + 30)))
        else:
            self.config.task_delay(minute=FARM_RUN_GAP)

    @alasio_task('KiboCatch')
    def run(self):
        self.kibo_card_unreadable = False
        # A map a crashed run left at a level of its own
        self.map_level_restore()
        mode = getattr(self.config.KiboCatch, 'Mode', 'codex')
        logger.attr('KiboMode', mode)
        if mode == 'codex' and self.config.KiboCatch.FarmSpecies != FARM_SPECIES_DEFAULT:
            # A player chose 小黑小白 and wondered why it teleported all over the map (12-23)
            logger.warning('刷种目标奇波 is set, but 运行模式 is 图鉴补漏: it catches what the codex lacks, '
                           'all over the map. Choose 定点刷种 to farm one species')

        if not (mode == 'farm' and self.config.KiboCatch.FarmAction == 'hunt') and not (
                kibo_box_room(self, kept=True, least=NUMBER_ROOM if mode == 'codex' else 0)
                and self.kibo_room_for(mode)):
            self.ui_goto_main()
            self.config.task_delay(minute=BOX_FULL_DELAY, server_update=True)
            return

        if mode == 'planner':
            queue = load_planner_catch_queue(self.config)
            if queue and kibo_room_kept(self.config):
                queue = [entry for entry in queue if first_catches(self.config, self.kibo_queue_species(entry))]
            if queue:
                logger.info(f'KiboCatch planner mode: {len(queue)} queued target(s)')
                self.kibo_caught = 0
                self.kibo_no_card = False
                self.kibo_boss_no_card = False
                self.kibo_box_full = False
                self.kibo_follower_was_out = None
                self.farm_cards_only = True
                # One limit for the whole queue
                self.kibo_farm_deadline = TurnLimit(self.config, self.config.KiboCatch.TimeLimit * 60).start()
                self.ui_goto_main()
                total_need = sum(entry['count'] for entry in queue)
                total_caught = 0
                for entry in queue:
                    if self.kibo_no_card or self.kibo_card_unreadable or self.kibo_box_full \
                            or time_up(self.kibo_farm_deadline):
                        break
                    caught = self.kibo_farm(
                        entry['species'],
                        count=entry['count'],
                        method=entry['method'],
                        family=entry['family'],
                        card=self.config.KiboCatch.Card,
                        card_reserve=self.config.KiboCatch.CardReserve,
                        boss_card='boss',
                        boss_reserve=self.config.KiboCatch.BossCardReserve,
                        shiny_action=self.config.KiboCatch.ShinyBossAction,
                        boss_id=entry['boss_id'],
                    )
                    total_caught += caught
                    planner_queue_caught(self.config, entry.get('goal_id'), caught)
                self.kibo_farm_deadline = None
                self._kibo_post_run(total_caught, total_need)
                return
            logger.info('No catch_queue in kibo_planner state, falling back to codex mode')

        if mode == 'farm':
            self.kibo_farm_run()
            return

        need = self.kibo_missing()
        if need <= 0:
            logger.info('Kibo targets reached')
            self.config.task_delay(server_update=True)
            return

        self.ui_goto_main()
        self.kibo_hunt_deadline = TurnLimit(self.config, self.config.KiboCatch.TimeLimit * 60).start()
        with self.kibo_codex_level():
            caught = self.kibo_hunt(need)
        self._kibo_post_run(caught, need)
