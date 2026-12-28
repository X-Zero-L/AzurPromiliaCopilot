"""
Star-link collection (补图鉴 / 补五只): every species once for the panel 星结奇波 of 探索度, then LIMIT catches of each
for the 星识经验. A job with an end, unlike the farm of tasks/kibo/farm.py.

What is wanted is a number of star-link catches per species (KiboCatchRecord), owning a kibo says nothing about it. The
camps of all wanted species are put together into stops: evolution lines share their camps, so one
stop may serve several species. The next stop is the one with the most wanted species per second of travel and look:

- species never caught first; as long as one of them has a stop, only they decide the way, and the more points of 探索度
  a species brings its region the farther she goes for it;
- at a stop every kibo below its goal is caught, that is where the catches two to five come from without a detour;
- a kibo whose lock panel shows the goal reached gets no card (KiboCatchUI.catch(goal=...)).

Or the hardest to get first (`collect_hardest`): the way goes to the hardest HARDEST_AT_ONCE of those that still have a
stop in this round. With fewer places in the house than such species, the easier ones get no card (collect_spared()).

    stops = collect_stops({500128, 500468}, locked=locked)
    collect_value(stops[0], first={500128}, more=set(), occupancy=0.3)
"""
import math
import operator
import time
from dataclasses import dataclass, field, replace

from alasio.logger import logger

from module.base.frames import save_frame
from module.config.config_file import ConfigFile
from module.turns import time_up, turn_found
from tasks.combat.boss_catch import is_boss_catchable
from tasks.combat.squad_record import team_level
from tasks.kibo.box_full import (
    KiboBoxFull, kibo_box_room, kibo_room_doubt, kibo_room_first, kibo_room_kept, kibo_room_special, last_room_text)
from tasks.kibo.camp_story import CampStory, condition_at
from tasks.kibo.catch import KIBO_OVER
from tasks.kibo.farm import (
    FarmSpot, FarmState, _camp_height, _camp_heights, _region_id, log_plan, select_next_farm_spot)
from tasks.kibo.high import high_camps
from tasks.kibo.hunt import HUNT_PLANES, LANDINGS_PER_SPOT, fogged_regions, route_metres, usable_landings
from tasks.kibo.keywords import KiboSource, KiboSpecies
from tasks.kibo.keywords.pack import PACKS
from tasks.kibo.mimic import MIMIC_SPECIES, is_day, is_hidden_left
from tasks.kibo.progress import LIMIT
from tasks.kibo.special import LEFT_SECONDS, RARE_SPECIES
from tasks.kibo.stand import attackers_near
from tasks.kibo.target import (
    LEVEL_MARGIN, LEVEL_UNSURE, PLATELESS_SPECIES, SPOT_LINK, camp_fights, camp_reborn, near_camps, species_around)
from tasks.kibo.walk_limit import DETOUR
from tasks.map.keywords import MapPlane, Teleport
from tasks.map.route.target import RouteTarget
from tasks.world.keywords import WorldBoss

# Share of the camps with a kibo when the player comes by (live 12-17..12-21): 2 of 7 camps nobody had touched
OCCUPANCY = 0.3
# Seconds of a look round
LOOK_SECONDS = 10.
# What a stop really takes, for the numbers of a round: its way against the planned one (23 stops of 12-25/26, 690 s
# planned, 1,095 s with the look), the seconds at one where something was, caught or not, and the share of those stops
# with a catch (56 of 95, 22 with one). Without them a round promised 0.31 to 0.36 catches a minute and brought 0.16
WAY_TAKES = 1.3
KIBO_SECONDS = 50.
CAUGHT_SHARE = 0.4
# Seconds of the sweep for a kibo without a plate (PLATELESS_SPECIES), an empty stop takes them too
SWEEP_SECONDS = 45.
# Of the star-link at a lump and the way over it and past, see farm_hidden() (not measured yet)
HIDDEN_SECONDS = 25.
# A catch two to five of a species against its first one, when no first one is left to go for
MORE_WORTH = 0.2
# First catch of a species no region counts, against the average one of 探索度 (species_gains() in collector.py)
UNCOUNTED_WORTH = 0.5
# Kibo with the goal reached met in a row at a stop whose plates could not be read
FULL_IN_ROW = 2
# Routes planned at most for one choice of the next stop
ROUTES_PLANNED = 6
# Seconds the maps are compared over (collect_fastest)
COMPARE_SECONDS = 1800
# Kibo caught at one stop
STOP_CATCHES = 6
# Pictures kept of look rounds that found nobody where a species never caught lives, log/empty_camp
EMPTY_FRAMES_KEEP = 100
# Before last_room_text()
SPECIAL_ROOM_TEXT = '[KiboCollect] 这一轮结束 / the round ends: '
# Seconds before a stop is looked at again: found empty, and a kibo that got away from the throws
EMPTY_RETRY = 2700
MISSED_RETRY = 300
# Visits in a row without a catch of the kibo there: the second one waits as long as an empty stop, after the last one
# the stop is left for the day. Each visit costs up to five cards, eight at a good rate
MISSED_VISITS = 3
# Visits of a day that count as none of those: at a camp whose kibo disguise themselves the cards all came back or the
# view stayed up, the kibo is still there; and at an elite never caught that was seen by its name. About one card of a
# visit hits that one, at 51 % (羊面悍狼, live 12-28)
UNCOUNTED_HIDDEN = 2
UNCOUNTED_ELITE = 3
# Cards used up in a day on an elite never caught, over all visits, those that came back not counted: at 51 % ten hits
# fail together in less than 1 of 1,000 days
ELITE_CARDS = 10
# Results of a visit no card could fly at: they tell nothing of how hard the kibo is to get
NOT_TRIED = ('no_card', 'card_unreadable', 'strong')
# Species the way goes to at a time with the hardest to get first: for one alone she would go back and forth
HARDEST_AT_ONCE = 4


@dataclass
class CollectStop(FarmSpot):
    """A stop of the collection; `species` is the one looked for first, `wants` all that may stand here"""
    # KiboSpecies id -> camps here with that species, one that has it by day only is half a camp; and -> kibo of it in
    # them: all of a camp stand there at once
    wants: dict = field(default_factory=dict)
    members: dict = field(default_factory=dict)
    occupancy: float = OCCUPANCY
    # The landings nearest to it, the first one is `teleport`
    landings: tuple = ()
    # If the tables have it a little too strong for the team: after all others, the plate there decides
    late: bool = False

    @property
    def way_key(self):
        return f'{self.key}@{"/".join(str(t.id) for t in self.landings)}'

    def way_plan(self):
        """
        Returns:
            float: Metres of the route from a landing, -1 if there is none
        """
        for landing in self.landings:
            metres = route_metres(self.plane, tuple(landing.landing[:2]), self.position)
            if math.isfinite(metres):
                return round(metres, 1)
        return -1.


def _placements(species, planes, trial=None):
    """
    Returns:
        dict: (plane, x, z) -> dict of all species standing there -> [CampFight.share, how many of it], of the
            placements of the wanted species
    """
    out = {}
    for src in KiboSource.instances.values():
        for fight in camp_fights(src, trial):
            if fight.plane in planes:
                there = sum(m[1] for m in PACKS.get(fight.group, ()) if m[0] == src.id) or 1
                here = out.setdefault(fight[:3], {}).setdefault(src.id, [0., 0.])
                here[0] += fight.share
                here[1] += fight.share * there
    return {k: v for k, v in out.items() if species & set(v)}


def collect_stops(species, locked=(), planes=HUNT_PLANES, teleports=None, trial=None):
    """
    Args:
        species (iterable[int]): KiboSpecies ids with catches left to do
        locked (iterable[Teleport | int]): Teleports found locked
        planes (tuple[int]):
        teleports (iterable[Teleport]): All of the keywords if None
        trial (bool | None): If 群星的试炼·一 is done, see camp_fights()

    Returns:
        list[CollectStop]: Where they stand, out of the fog, on a map with a usable landing
    """
    # 珍迹 has rules of its own (SpecialKibo.Rare), its few spots are no stop for a plain throw
    species = {s for s in species if s in KiboSpecies.instances and KiboSpecies.instances[s].catchable}
    species -= RARE_SPECIES
    teleports = list(Teleport.instances.values()) if teleports is None else list(teleports)
    landings = usable_landings(teleports, locked, planes)
    fog = fogged_regions(teleports, locked)
    heights = _camp_heights([p for p in planes if p in landings])
    groups = []
    for (plane, x, z), there in sorted(_placements(species, landings, trial).items()):
        # One high above the ground is looked at from elsewhere than the one beside it
        high = (x, z) in high_camps(plane)
        for g in groups:
            if (g['plane'], g['high']) == (plane, high) and math.dist(g['points'][0], (x, z)) <= SPOT_LINK:
                break
        else:
            g = {'plane': plane, 'high': high, 'points': [], 'wants': {}, 'members': {}}
            groups.append(g)
        g['points'].append((x, z))
        for s, (camps, count) in there.items():
            g['wants'][s] = g['wants'].get(s, 0) + camps
            g['members'][s] = g['members'].get(s, 0) + count
    out = []
    for g in groups:
        points = g['points']
        middle = (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
        # A placement, not the middle between two: it can be stood on
        pos = min(points, key=lambda p: math.dist(p, middle))
        pos = (round(pos[0], 1), round(pos[1], 1))
        region = _region_id(g['plane'], *pos)
        if region in fog:
            continue
        near = sorted(landings[g['plane']], key=lambda t: math.dist(t.landing[:2], pos))[:LANDINGS_PER_SPOT]
        first = max(g['wants'], key=lambda s: (s in species, g['wants'][s]))
        out.append(CollectStop(
            key=f'fight:{g["plane"]}:{pos[0]:.0f},{pos[1]:.0f}',
            kind='fight',
            species=KiboSpecies.instances[first],
            plane=g['plane'],
            position=pos,
            reborn_seconds=camp_reborn(g['plane'], pos),
            target=RouteTarget(position=pos, kind='fight', object_id=0, spawner=0, plane=g['plane'],
                               region=region, item_id=len(points), ref=first,
                               height=_camp_height(heights, g['plane'], pos)),
            teleport=near[0],
            metres=round(math.dist(near[0].landing[:2], pos) * DETOUR, 1),
            detail='/'.join(KiboSpecies.instances[s].cn for s in sorted(g['wants'])) + f' ({len(points)})',
            wants=g['wants'],
            members=g['members'],
            landings=tuple(near),
        ))
    return out


def stops_for_team(stops, team, map_levels, trial=None):
    """
    What the team can go to, by the tables and with the limits of KiboCatch (kibo_spots() in target.py).

    Args:
        stops (list[CollectStop]):
        team (int | None): Level of the weakest character, None if not known: then every stop stays
        map_levels (dict[int, int]): Map -> its level, a map that is not in it counts with the lowest it has
        trial (bool | None): The one of collect_stops()

    Returns:
        list[CollectStop]: Without the species far above the team, and those without a plate above it at all
    """
    if not team:
        return stops
    out = []
    for stop in stops:
        levels = {}
        for camp in near_camps(stop.target, trial=trial):
            level = camp.level(map_levels.get(stop.plane, 0))
            for s in camp.species:
                levels[s] = min(level, levels.get(s, level))
        over = {s: levels.get(s, 0) - team - LEVEL_MARGIN for s in stop.wants}
        wants = {s: n for s, n in stop.wants.items() if over[s] <= (0 if s in PLATELESS_SPECIES else LEVEL_UNSURE)}
        if wants:
            out.append(replace(stop, wants=wants, late=min(over[s] for s in wants) > 0))
    return out


def look_seconds(stop, wanted):
    """
    Returns:
        float: Of an empty stop with these species wanted
    """
    seen = wanted & set(stop.wants)
    if seen & PLATELESS_SPECIES:
        return LOOK_SECONDS + SWEEP_SECONDS
    return LOOK_SECONDS + (HIDDEN_SECONDS if seen & MIMIC_SPECIES else 0.)


def collect_value(stop, first, more, occupancy, travel=0., gains=None):
    """
    Args:
        stop (CollectStop):
        first (set[int]): Species never caught
        more (set[int]): Species caught, below the goal; only looked at when no stop serves `first`
        occupancy (float): Chance that a placement of the stop has its kibo
        travel (float): Seconds to the stop
        gains (dict[int, float]): Species -> what its first catch is worth, 1 for the average; None if all are alike

    Returns:
        float: Wanted species met per second, for the order of the stops. The seconds of a catch are not counted: they
            are the same whenever she comes, and with them the way would weigh less, she would go back and forth. What
            it brings a minute is collect_yield()
    """
    def there(s):
        return 1 - (1 - occupancy) ** stop.wants[s]
    found = sum(there(s) * (gains.get(s, UNCOUNTED_WORTH) if gains else 1.) for s in stop.wants if s in first)
    # Of these each one counts, and a camp has up to three
    found += MORE_WORTH * sum(there(s) * stop.members.get(s, 1) / stop.wants[s] for s in stop.wants if s in more)
    return found / (travel + look_seconds(stop, first | more))


def collect_yield(stop, first, more, occupancy, travel=0., gains=None):
    """
    Args:
        As for collect_value()

    Returns:
        tuple[float, float]: Wanted species caught at the stop on average, and the seconds with the way there
    """
    look = look_seconds(stop, first | more)
    met = collect_value(stop, first, more, occupancy, gains=gains) * look
    camps = max((stop.wants[s] for s in (first | more) & stop.wants.keys()), default=0.)
    return CAUGHT_SHARE * met, WAY_TAKES * travel + look + KIBO_SECONDS * (1 - (1 - occupancy) ** camps)


def collect_blockers(species, stops, trial=None):
    """
    Why a wanted species has no stop, for the report.

    Args:
        species (iterable[int]):
        stops (list[CollectStop]):
        trial (bool | None): The one of collect_stops()

    Returns:
        dict[int, str]: KiboSpecies id -> 'uncatchable' (not caught in the wild) | 'rare' (珍迹, see SpecialKibo.Rare) |
            'boss' (a world boss only) |
            'locked' (its map or region is not open yet) | 'trial' (only after 群星的试炼·一) |
            'evolution' (nowhere in the world)
    """
    served = {s for stop in stops for s in stop.wants}
    out = {}
    for ident in sorted(set(species) - served):
        src = KiboSource.instances.get(ident)
        kibo = KiboSpecies.instances.get(ident)
        if kibo is None or not kibo.catchable:
            out[ident] = 'uncatchable'
        elif ident in RARE_SPECIES:
            out[ident] = 'rare'
        elif any(is_boss_catchable(b) and b.pet == ident for b in WorldBoss.all()):
            out[ident] = 'boss'
        elif src is not None and any(f[0] in HUNT_PLANES for f in (*src.fights, *camp_fights(src, trial))):
            out[ident] = 'locked'
        elif trial is False and camp_fights(src, True):
            out[ident] = 'trial'
        else:
            out[ident] = 'evolution'
    return out


class KiboCollectMixin:
    """
    The visit loop of the collection, on top of KiboFarmMixin (walk, look, approach, catch).
    """
    # Timer or time.time() after which no new stop is started, None for no limit
    kibo_collect_deadline = None
    # If every stop that is left is closed for the day, after kibo_collect()
    collect_closed = False
    # KiboSpecies id -> what its first catch is worth, see collect_value()
    collect_gains = None
    # New species a minute the last stop was good for, the way to it counted: the next one is about as good
    collect_pace = 0.
    # (species, stops) -> list of them, the hardest to get first. None to go by what a stop brings a minute
    collect_hardest = None
    # The species never caught, and those of them that can still be reached in this round, the hardest first
    collect_missing = frozenset()
    collect_ranked = ()
    # Hour of the game clock at the last look in this round, None if not read; and if collect_hidden_over() looked
    game_hour = None
    _hidden_asked = False
    # Stop key -> time.time() when it is worth its next visit, of those whose last one in this round did not count
    collect_again = {}
    # FarmState of this round, None outside of one
    _collect_state = None
    # What the cards of this visit came to, KiboThrows results
    _collect_thrown = ()
    # KiboSpecies id never caught -> when cards in this round likely caught one, see collect_likely()
    _collect_likely = {}

    def kibo_collect_state(self):
        if getattr(self.config, 'is_template_config', False):
            return FarmState()
        return FarmState(ConfigFile(self.config, 'kibo_collect'))

    def collect_locked(self):
        """
        Returns:
            set[int]: Teleport ids found locked
        """
        from tasks.map.world.teleports import TeleportRecord
        locked = {getattr(t, 'id', t) for t in getattr(self, 'teleport_locked', ())}
        if not getattr(self.config, 'is_template_config', False):
            locked |= {t.id for t in TeleportRecord.for_config(self.config.config_name).teleports()}
        return locked

    def kibo_collect_wanted(self, species, goal):
        """
        Returns:
            tuple[set[int], set[int]]: Species never caught, species caught fewer than `goal` times
        """
        record = self.kibo_catch_record()
        counts = {s: record.count(s) or 0 for s in species}
        return {s for s, n in counts.items() if n == 0}, {s for s, n in counts.items() if 0 < n < goal}

    def collect_left(self, stop, goal):
        """
        Returns:
            tuple[set[int], set[int]]: Of kibo_collect_wanted() what may stand at the stop and no lock showed as done
        """
        first, more = self.kibo_collect_wanted(stop.wants, goal)
        return first - self._farm_full - self._farm_spared, more - self._farm_full

    def collect_species(self, stop, goal):
        """
        Returns:
            KiboSpecies: The species to look for at the stop: below its goal, never caught before others, one without
                a plate before others (only a sweep finds it)
        """
        first, more = self.collect_left(stop, goal)
        ident = max(stop.wants, key=lambda s: (
            s in first, s in more, s in PLATELESS_SPECIES, stop.members.get(s, stop.wants[s])))
        return KiboSpecies.instances[ident]

    def collect_visit(self, stop, card, reserve, goal, max_throws=5):
        """
        Catch the wanted kibo at a stop, one after the other.

        Returns:
            str: 'caught' | 'none' (no wanted kibo in sight) | 'missed' | 'strong' (too strong for the team by its
                plate) | 'special' (a special kibo was left here) | 'bar' (something with an HP bar fights her and
                star-link did not select it) | 'hidden' (nobody in sight where one never caught may lie in disguise) |
                'unnamed' (no name was read where one lives that gets no card now) |
                one of KIBO_OVER, or a result that ends the run: 'no_card' | 'card_unreadable' | 'box_full'

        Pages:
            in: page_main, at the stop
            out: page_main
        """
        caught = 0
        full = 0
        sighted = self.kibo_hidden_locked = self.kibo_elite_seen = self.kibo_view_lost = False
        self._collect_thrown = []
        # If the wanted one stood here, and the lock went to another kibo
        beside = False
        result = 'none'
        for look in range(STOP_CATCHES * 2):
            before = time.time()
            self.knocked_out = 0
            self.aim_late = False
            # A catch may have taken the last place but those of harder ones
            self._farm_spared = self.collect_spared()
            if look and self.throws_log and not any(self.collect_left(stop, goal)):
                # That card may have taken the place of the one here: live 12-28 10 s of looks, and nothing got a card
                break
            stop.species = self.collect_species(stop, goal)
            # Of catch(), a look that finds nobody never calls it
            self.throws_log, self.aim_beside = [], False
            try:
                result = self.farm_wild_spot(stop, card=card, reserve=reserve, max_throws=max_throws, goal=goal,
                                             pack=caught > 0)
            finally:
                # A run that ends with an error has used its cards too
                self.collect_elite_cards(stop)
            self.collect_likely(stop, result)
            self._collect_thrown += [row['result'] for row in self.throws_log]
            if self._throws_with('likely'):
                self._farm_used |= {stop.key}
            logger.info(f'[KiboCollect] {stop.detail}: {result} {self.caught_kibo if result == "caught" else ""} '
                        f'{time.time() - before:.0f}s')
            if result == 'caught':
                caught += self.caught_times
                full = 0
                self.kibo_caught_add(stop.target, self.caught_times)
                if caught >= STOP_CATCHES or not any(self.collect_left(stop, goal)) or kibo_room_special(self.config):
                    # Nothing to look for: a look round is 13 to 15 s, and others of the camp may fight her
                    break
                continue
            if result == 'full':
                full += 1
                if full >= FULL_IN_ROW:
                    break
                continue
            if self.kibo_spot_bar and result in ('none', 'refused') and not self.kibo_seen and not self.knocked_out:
                # A bar has no name, and a fight mostly keeps star-link mode shut: one try, 3 of 32 were a catch
                result = 'bar'
                break
            beside |= self.aim_beside
            missed = result == 'none' or result == 'missed' and self.aim_beside
            if missed and (self.kibo_spot_sighted or self.aim_beside) and not sighted and not self.knocked_out:
                # A plate, and nothing or only the kibo beside it came under the crosshair: it is here. A second aim is
                # 40 s, the next stop minutes
                logger.info('[KiboCollect] in sight and not selected, once more')
                sighted = True
                continue
            break
        if result in ('no_card', 'card_unreadable', 'box_full'):
            return result
        if caught:
            return 'caught'
        if result in ('strong', 'special', 'bar', *KIBO_OVER):
            return result
        if result == 'none' and not sighted and not self.kibo_spot_sighted and self.collect_left(stop, goal)[0]:
            # Live 12-27: 蓝晶刺, three visits, and nothing told an empty camp from one that was looked past
            for camera, image in self.kibo_look_views:
                save_frame(image, 'empty_camp', '_'.join(map(str, (
                    stop.plane, *map(round, stop.position), '-' if camera is None else round(camera)))),
                           keep=EMPTY_FRAMES_KEEP, quick=True)
        if result == 'none' and self.kibo_spot_unnamed:
            # Left on purpose: no miss, and no empty camp
            return 'unnamed'
        if result == 'none' and (sighted or self.kibo_spot_sighted) or result in ('none', 'full') and beside:
            # Not an empty camp (live 12-25: 蓝角刺, 25 s of aiming, and it was booked as empty)
            return 'missed'
        if result == 'none' and not self.knocked_out and not self.aim_late and (lying := self.farm_hidden_here(stop)):
            self.collect_hidden(stop, lying)
            return 'hidden'
        # Knocked out before a card flew: a kibo is there, MISSED_VISITS counts it
        return 'none' if result in ('none', 'full') and not self.knocked_out else 'missed'

    def collect_hidden(self, stop, lying):
        """
        What tells later if those that disguise themselves lie there by night only: the hour of the game.

        Args:
            stop (CollectStop):
            lying (set[int]): KiboSpecies ids that may
        """
        names = ' '.join(KiboSpecies.instances[s].cn for s in sorted(lying))
        hour = self.collect_hour()
        shown = f'{int(hour)}:{int(hour % 1 * 60):02d}' if hour is not None else '?'
        logger.info(f'[KiboHidden] {stop.detail}: 没看到，但 {names} 会伪装成石头，不算空的，游戏时间 {shown} / '
                    f'not in sight, it may lie there in disguise: no empty camp. Game time {shown}')

    def collect_hour(self):
        """
        Returns:
            float | None: Of the game clock. No menu opens in a fight, None then

        Pages:
            in: page_main
            out: page_main
        """
        from tasks.story.game_time import GameTime
        free = not self.world_held and not self.is_field_combat()
        self.game_hour = GameTime(self.config, device=self.device).game_time_look() if free else None
        return self.game_hour

    def collect_hidden_over(self, stops, state, wanted):
        """
        The stops where nobody was seen often enough today, and only those are wanted that may lie there in disguise.
        If it depends on day or night in the game, the clock is looked at once in a round.

        Args:
            wanted (set[int]): KiboSpecies ids

        Returns:
            tuple[set[str], set[str]]: Keys of those left out now, and of those left out for the rest of the day
        """
        proven = {is_day(hour) for hour in state.hidden_locks}
        rows = {}
        for stop in stops:
            here = wanted & set(stop.wants)
            if here and here <= MIMIC_SPECIES and (visits := state.hidden.get(stop.key)):
                rows[stop.key] = visits, [is_hidden_left(visits, day, proven) for day in (True, False)]
        if not self._hidden_asked and any(
                left[0] != left[1] and state.ready.get(key, 0.) <= time.time() for key, (_, left) in rows.items()):
            self._hidden_asked = True
            self.collect_hour()
        day = is_day(self.game_hour)
        return ({key for key, (visits, _) in rows.items() if not is_hidden_left(visits, day, proven)},
                {key for key, (_, left) in rows.items() if not any(left)})

    def collect_spent(self):
        """
        Returns:
            frozenset[int]: KiboSpecies ids of elites never caught that used up their ELITE_CARDS of today
        """
        cards = self._collect_state.elite_cards if self._collect_state is not None else {}
        spent = {s for s, used in cards.items() if used >= ELITE_CARDS}
        return frozenset(s for s in spent if not self.kibo_catch_record().count(s))

    def collect_elite_left(self, stop):
        """
        Returns:
            int | None: Cards that may still be used up today on the elites never caught at the stop, None without one
        """
        elites = self.farm_elites(stop) & self.farm_new_here(stop) if self._collect_state is not None else ()
        return min((ELITE_CARDS - self._collect_state.elite_cards.get(s, 0) for s in elites), default=None)

    def collect_elite_cards(self, stop):
        """
        Write down what the last catch() used up on the elites never caught at the stop.
        """
        used = self.cards_used_new() if self._collect_state is not None and self.throws_log else 0
        elites = self.farm_elites(stop) & self.farm_new_here(stop) if used else set()
        if not elites:
            return
        count = self.kibo_catch_record().count
        if not self.kibo_elite_seen and any(not count(s) for s in self._farm_around - elites):
            # Another one never caught lives here, only the aim at the elite bar tells
            used = sum(row['how'] == 'elite' and not row['panel'] and row['result'] != 'miss_refunded'
                       for row in self.throws_log)
        cards = self._collect_state.elite_cards
        for s in elites:
            cards[s] = cards.get(s, 0) + used
            if cards[s] >= ELITE_CARDS:
                name = KiboSpecies.instances[s].cn
                logger.info(f'[KiboCollect] {name} 今天已经用掉 {cards[s]} 张卡，04:00 之后再抓 / '
                            f'{cards[s]} cards used up on it today, on again after 04:00')
        self._collect_state.save()

    def collect_uncounted(self, stop, state, result):
        """
        A visit without a catch that says the kibo is there, or nothing at all, does not bring the stop nearer to
        MISSED_VISITS: UNCOUNTED_ELITE and UNCOUNTED_HIDDEN times a day.

        Args:
            result (str): Of collect_visit()

        Returns:
            int: Seconds until its next visit, 0 if this one counts
        """
        if result not in ('missed', 'refunded', 'hidden'):
            return 0
        if self.kibo_elite_seen and self.farm_elites(stop) - self.collect_spent():
            # It is there, or back by then
            most, wait = UNCOUNTED_ELITE, min(stop.reborn_seconds or MISSED_RETRY, EMPTY_RETRY)
        elif self.farm_hidden_here(stop) and (
                self.kibo_view_lost or self._collect_thrown and set(self._collect_thrown) == {'miss_refunded'}):
            most, wait = UNCOUNTED_HIDDEN, MISSED_RETRY
        else:
            return 0
        times = state.uncounted.get(stop.key, 0)
        if times >= most:
            return 0
        state.uncounted[stop.key] = times + 1
        logger.info(f'[KiboCollect] 这次不算，{wait // 60} 分钟后再来 / this visit does not count '
                    f'({times + 1}/{most} today), again in {wait // 60} min')
        return wait

    def collect_new_here(self, stop):
        """
        Returns:
            int | None: KiboSpecies id of the one around the stop that was never caught, None if there are none or more
        """
        record = self.kibo_catch_record()
        there = species_around(stop.target, trial=self.kibo_trial) | set(getattr(stop, 'members', ()))
        new = [s for s in there if not record.count(s)]
        return new[0] if len(new) == 1 else None

    def collect_likely(self, stop, result):
        """
        A card that was used up and may have caught its kibo takes a place in the house. If the kibo was of a species
        never caught, its first catch later in the round proves that none of those cards did. Live 12-27: four of them
        at 灼加野猪 before its first catch, a stop with one still missing was passed over, and the round ended with four
        places free.

        Args:
            stop (CollectStop):
            result (str): Of farm_wild_spot() there
        """
        species = self.caught_kibo.id if result == 'caught' and self.caught_kibo is not None else None
        if self.caught_count == 1 and (times := self._collect_likely.pop(species, None)):
            KiboBoxFull.for_config(self.config).came_not(times)
            logger.info(f'[KiboCollect] 之前那几张没抓到，奇波小屋多出 {len(times)} 个空位 / the first catch of '
                        f'{self.caught_kibo.cn}: the cards before it caught none, {len(times)} places more')
        # No number beside the lock: never caught
        likely = sum(row['result'] == 'likely' and row['panel'] is None for row in self.throws_log)
        if likely and result != 'caught' and (new := self.collect_new_here(stop)) is not None:
            self._collect_likely.setdefault(new, []).extend(KiboBoxFull.for_config(self.config).came[-likely:])

    def collect_open(self, stops, state, done=()):
        """
        Returns:
            list[CollectStop]: Those that can be looked at now
        """
        now, unreachable = time.time(), state.unreachable
        return [s for s in stops if state.ready.get(s.key, 0.) <= now
                and s.key not in unreachable and s.key not in done
                and state.missed.get(s.key, 0) < MISSED_VISITS
                # A camp that came back shows its kibo only after a teleport
                and not (self._farm_synced_at and state.resync.get(s.key)
                         and state.ready.get(s.key, 0.) > self._farm_synced_at)]

    def collect_rank(self, first, stops, state, done=(), extra=()):
        """
        Sets `collect_missing` and `collect_ranked`.

        Args:
            first (set[int]): Species never caught
            extra (iterable[int]): Those of them that can be reached without a stop, from a world boss
        """
        reach = set(extra).union(*(
            stop.wants for stop in self.collect_open(stops, state, done) if math.isfinite(stop.metres)))
        self.collect_missing = frozenset(first)
        self.collect_ranked = tuple(s for s in self.collect_hardest(first, stops) if s in reach)

    def collect_spared(self):
        """
        Returns:
            frozenset[int]: Species never caught that get no card now: the places that are left are for the harder ones
                that can still be reached in this round. Empty with places for all of those, or if it is not known how
                many are left. And those of collect_spent()
        """
        spent = self.collect_spent()
        if self.collect_hardest is None:
            return spent
        record = self.kibo_catch_record()
        left = [s for s in self.collect_ranked if not record.count(s) and s not in self._farm_full | spent]
        room = kibo_room_first(self.config)
        if not room or room >= len(left):
            return spent
        return self.collect_missing - set(left[:room]) | spent

    def collect_name_needed(self, stop):
        """
        Returns:
            bool: If one that gets no card now lives at the stop too, and the plate can tell the two apart
        """
        wants = set(getattr(stop, 'wants', ()))
        return bool(wants & self._farm_spared) and not (wants - self._farm_spared) & self.collect_missing \
            & PLATELESS_SPECIES

    def collect_next(self, stops, planes, state, first, more, plane, here, done=()):
        """
        Returns:
            CollectStop | None: collect_pick(), with the hardest to get first among the stops of the hardest ones
        """
        if self.collect_hardest is None:
            return self.collect_pick(stops, planes, state, first, more, plane, here, done)
        without = set()
        while True:
            self.collect_rank(first - without, stops, state, done)
            self.collect_missing = frozenset(first)
            spared = self.collect_spared()
            if spared - self.collect_spent() and spared != self._farm_spared:
                names = ' '.join(KiboSpecies.instances[s].cn for s in self.collect_ranked if s not in spared)
                logger.info(f'[KiboCollect] 空位不多，先只抓 / few places left, only the hardest to get: {names}')
            self._farm_spared = spared
            group = {s for s in self.collect_ranked[:HARDEST_AT_ONCE] if s not in spared}
            stop = self.collect_pick(stops, planes, state, group, set() if group else more, plane, here, done)
            if stop is not None or not group:
                return stop
            # No way leads to any of them, the plan of it was just made
            without |= group

    def collect_ready(self, stops, planes, state, first, more, done=()):
        """
        Returns:
            list[CollectStop]: Ready ones of the first map that has any, those with a species never caught if any does
        """
        wanted = first | more
        ready = [s for s in self.collect_open(stops, state, done) if wanted & set(s.wants)]
        ready = [s for s in ready if not s.late] or ready
        ready = [s for s in ready if first & set(s.wants)] or ready
        plane = min((planes.index(s.plane) for s in ready), default=0)
        return [s for s in ready if s.plane == planes[plane]]

    @staticmethod
    def collect_all_closed(stops, state, wanted, unseen=()):
        """
        Returns:
            bool: If there are stops with a wanted species, and none of them opens again before tomorrow: left after
                MISSED_VISITS, too strong by the plate there, given up on the way, or without a way. Or one of `unseen`,
                the keys of those without a place that shows them
        """
        left = [s for s in stops if wanted & set(s.wants)]
        return bool(left) and all(state.missed.get(s.key, 0) >= MISSED_VISITS or s.key in state.unreachable
                                  or s.key in unseen or math.isinf(s.metres) for s in left)

    @staticmethod
    def collect_chance(stop, state):
        """
        Returns:
            float: Chance that a placement of the stop has its kibo, OCCUPANCY and the visits so far
        """
        visits, found = state.learned.get(stop.key, (0, 0))
        return (found + stop.occupancy * 3) / (visits + 3)

    def collect_worth(self, state, first, more, value=collect_value):
        """
        Args:
            value (callable): collect_value() or collect_yield()

        Returns:
            callable: (stop, travel seconds) -> what `value` returns
        """
        def worth(stop, travel):
            serves = bool(first & set(stop.wants))
            return value(stop, first if serves else set(), set() if serves else more,
                         self.collect_chance(stop, state), travel, gains=self.collect_gains)
        return worth

    def collect_pick(self, stops, planes, state, first, more, plane, here, done=()):
        """
        Returns:
            CollectStop | None: The next stop, None if no one is ready
        """
        ready = self.collect_ready(stops, planes, state, first, more, done)
        value = self.collect_worth(state, first, more)
        for _ in range(ROUTES_PLANNED):
            stop = select_next_farm_spot(ready, {}, 0., current_plane=plane, current_pos=here, value=value,
                                         pace=self.kibo_pace())[0]
            if stop is None or math.isinf(stop.way(plane, here, self.kibo_pace())[0]):
                # Those without a way come last
                return None
            if not stop.landings or stop.way_key in state.ways:
                return stop
            # The length of the walk was a guess from the straight line. A plan takes a second, one for each of the
            # hundreds of stops is too much: only what comes out first, until it stays first
            state.ways[stop.way_key] = stop.way_plan()
            self.collect_way(stop, state)
        return stop

    @staticmethod
    def collect_way(stop, state):
        metres = state.ways.get(stop.way_key)
        if metres is not None:
            stop.metres = math.inf if metres < 0 else metres

    def collect_rate(self, stops, state, first, more):
        """
        What a map brings: the best stop after the best stop, by the straight way where no route was planned yet, and
        after each one its species are less likely to be still wanted.

        Args:
            stops (list[CollectStop]): Ready ones of one map

        Returns:
            float: Wanted species caught a second, by their worth, over the first COMPARE_SECONDS or until nothing is
                left
        """
        gains = {s: self.collect_gains.get(s, UNCOUNTED_WORTH) if self.collect_gains else 1. for s in first}
        chances = {stop.key: self.collect_chance(stop, state) for stop in stops}
        left = {stop.key: stop for stop in stops}
        pace = self.kibo_pace()
        plane, here, seconds, caught = 0, None, 0., 0.
        while left and seconds < COMPARE_SECONDS:
            ways = {key: stop.way(plane, here, pace)[0] for key, stop in left.items()}
            rates = {key: collect_value(stop, first, more, chances[key], ways[key], gains=gains)
                     for key, stop in left.items()}
            key = max(rates, key=rates.get)
            if not rates[key]:
                break
            stop = left.pop(key)
            brings, took = collect_yield(stop, first, more, chances[key], ways[key], gains=gains)
            caught += brings
            seconds += took
            for s in gains.keys() & stop.wants.keys():
                gains[s] *= 1 - CAUGHT_SHARE * (1 - (1 - chances[key]) ** stop.wants[s])
            plane, here = stop.plane, stop.position
        return caught / seconds if seconds else 0.

    def collect_fastest(self, stops, planes, state, first, more):
        """
        Returns:
            tuple[int]: The maps, the one with the most new species a minute first
        """
        rates = {}
        for plane in planes:
            ready = self.collect_ready([s for s in stops if s.plane == plane], planes, state, first, more)
            # Those never caught before any second catch, on whatever map
            serves = any(first & set(s.wants) for s in ready)
            rate = self.collect_rate(ready, state, first if serves else set(), set() if serves else more)
            rates[plane] = serves, rate
        logger.info('Kibo collect, catches a minute: ' + ', '.join(
            f'{MapPlane.find(plane).cn} {rate * 60:.2f}' for plane, (_, rate) in rates.items() if rate))
        return tuple(sorted(planes, key=rates.get, reverse=True))

    def collect_plan(self, stops, planes, state, first, more):
        brings = self.collect_worth(state, first, more, collect_yield)
        log_plan(
            lambda done, plane, here: self.collect_pick(stops, planes, state, first, more, plane, here, done),
            lambda stop, travel: operator.truediv(*brings(stop, travel)),
            lambda stop: self.collect_chance(stop, state),
            self.minimap.plane, self.minimap.position, self.kibo_pace(), unit='catches')
        state.save()

    def collect_room_over(self):
        """
        Returns:
            bool: If only the places are left that are kept for special kibo

        Pages:
            in: page_main
            out: page_main
        """
        if not kibo_room_special(self.config):
            return False
        # The kibo page is not opened in a fight, the last one counts as caught then
        if kibo_room_doubt(self.config) and not self.world_held and not self.is_field_combat():
            logger.info('[KiboCollect] 不确定刚才那只抓到没有，数一下奇波小屋 / '
                        'the last one may have got away, the houses are counted')
            if not kibo_box_room(self, kept=True):
                return True
            if not kibo_room_special(self.config):
                return False
        logger.info(SPECIAL_ROOM_TEXT + last_room_text(self.config))
        return True

    def collect_stop_left(self, stop):
        """
        A stop is looked at and she still stands there: what else is close by. Nothing here.

        Pages:
            in: page_main
            out: page_main
        """

    def kibo_collect(self, species, goal=LIMIT, card='cheapest', reserve=5, limit=None, planes=HUNT_PLANES,
                     fastest=False):
        """
        Collect star-link catches of `species` until all have `goal`, nothing is ready, or the time is up.

        Args:
            species (iterable[int]): KiboSpecies ids
            goal (int): Catches wanted of each, 1 to LIMIT
            limit (int): Stops with a catch in this run, None for no limit
            planes (tuple[int]): Maps, one after the other: the next one once no stop of a map is ready
            fastest (bool): The map with the most new species a minute first, see collect_fastest()

        Returns:
            int: Species caught for the first time in this run

        Pages:
            in: Any
            out: page_main
        """
        species = set(species)
        first, more = self.kibo_collect_wanted(species, goal)
        self.kibo_trial = self.kibo_trial_done() if first or more else None
        stops = collect_stops(first | more, locked=self.collect_locked(), planes=planes, trial=self.kibo_trial)
        self.kibo_team = team_level(self.config)
        self.kibo_map_levels = {plane: self.kibo_map_level(plane) for plane in sorted({s.plane for s in stops})}
        stops = stops_for_team(stops, self.kibo_team, self.kibo_map_levels, trial=self.kibo_trial)
        stops = CampStory.for_config(self.config).open(stops)
        start = len(first)
        logger.hr(f'Kibo collect: {len(species) - start} / {len(species)} caught once, {len(more)} below {goal}, '
                  f'{len(stops)} stops', level=2)
        self.kibo_no_card = self.kibo_card_unreadable = self.kibo_box_full = self.collect_closed = False
        # On the way too, only what is proven ordinary is fought
        self.farm_cards_only = True
        self._farm_card_min = {}
        self._farm_spared = frozenset()
        self._collect_likely = {}
        self._farm_used = frozenset()
        state = self._collect_state = self.kibo_collect_state()
        caught = 0
        # Stops left in a fight in this round, and those left out of it: high above the ground, no place shows them
        barred, unseen = set(), set()
        self.game_hour, self._hidden_asked, self.collect_again = None, False, {}
        unreached = 0
        if first or more:
            for stop in stops:
                self.collect_way(stop, state)
            ahead = first - self.collect_spent()
            if self.collect_hardest is not None:
                self.collect_rank(ahead, stops, state)
                logger.info('[KiboCollect] 先抓最难抓的 / the hardest to get first: '
                            + ' '.join(KiboSpecies.instances[s].cn for s in self.collect_ranked))
                ahead = set(self.collect_ranked[:HARDEST_AT_ONCE]) - self.collect_spared() or ahead
            if fastest and len(planes) > 1:
                planes = self.collect_fastest(stops, planes, state, ahead, more)
            self.collect_plan(stops, planes, state, ahead, more)
        while first or more:
            if time_up(self.kibo_collect_deadline):
                logger.info('Kibo collect: time is up')
                break
            if self.collect_room_over():
                self.kibo_box_full = True
                break
            # Not for those a lock showed as done: their codex page is read after the run
            # Held in a fight every stop is a teleport away, the ones beside her too
            here = None if self.world_held else self.minimap.position
            over, today = self.collect_hidden_over(stops, state, (first | more) - self._farm_full)
            wanted, spent = (first | more) - self._farm_full, self.collect_spent()
            today |= {s.key for s in stops if wanted & set(s.wants) and wanted & set(s.wants) <= spent}
            stop = self.collect_next(stops, planes, state, first - self._farm_full - spent, more - self._farm_full,
                                     self.minimap.plane, here, unseen | over)
            if stop is None:
                self.collect_closed = self.collect_all_closed(stops, state, wanted, unseen | today)
                logger.info(f'Kibo collect: no stop ready{", none before tomorrow" if self.collect_closed else ""}')
                break
            logger.hr(f'Kibo stop {stop.detail} {stop.position}', level=2)
            self.collect_pace = 60 * operator.truediv(*collect_yield(
                stop, first - self._farm_full, set(), self.collect_chance(stop, state),
                stop.way(self.minimap.plane, here, self.kibo_pace())[0]))
            if not self.farm_goto_spot(stop):
                if self.kibo_no_stand:
                    # Nobody was there to look: its next visit is due as before
                    unseen.add(stop.key)
                    continue
                if self.special_elite_at(stop.plane, stop.position):
                    # No way leads there, that tells nothing of the other stops
                    state.wait_kibo(stop, time.time() + LEFT_SECONDS)
                    state.save()
                    continue
                state.ready[stop.key] = time.time() + EMPTY_RETRY
                if self.walk_given_up:
                    state.walk_given_up(stop)
                state.save()
                unreached += 1
                if unreached >= self.FAILURES_IN_ROW:
                    logger.warning('Too many stops not reached in a row')
                    break
                continue
            unreached = 0
            result = self.collect_visit(stop, card=card, reserve=reserve, goal=goal)
            if result == 'box_full':
                # No card catches anything: that tells nothing of the stop, it stays ready
                self.kibo_box_full = True
                break
            near_only = self.farm_near_only and result in ('none', 'hidden')
            # Nothing is known of the kibo of the stop beside a special kibo, with a bar that may be an enemy's, where a
            # name was not read, where it may lie in disguise, where a camp up high is not in sight, and where the
            # picture was seconds late
            unknown = result in ('special', 'bar', 'unnamed', 'hidden') or result == 'none' and (
                self.aim_late or self.kibo_unsure())
            # It is there, and was not aimed at in time. Cards that missed count, and so does a kibo that beat her:
            # MISSED_VISITS keeps the cards from being thrown away
            late = result == 'missed' and self.aim_late and not self._collect_thrown and not self.knocked_out
            self.collect_again.pop(stop.key, None)
            again = 0 if near_only or late else self.collect_uncounted(stop, state, result)
            if again:
                pass
            elif result == 'hidden' and not near_only:
                state.hidden.setdefault(stop.key, []).append(self.game_hour)
            elif result == 'caught' and self.kibo_hidden_locked and self.caught_kibo is not None \
                    and self.caught_kibo.id in MIMIC_SPECIES and (hour := self.collect_hour()) is not None:
                # From here on the camps of these are worth every visit at such an hour. A lock alone may have been on
                # anything whose plate or number was not read, and this lifts the limit of all of them for good
                logger.info(f'[KiboHidden] star-link caught one in disguise at {hour:.1f} h')
                state.hidden_locks.append(hour)
            if not near_only and not unknown:
                state.learn(stop, result != 'none', refill=stop.reborn_seconds)
            missed = state.missed.get(stop.key, 0)
            if not unknown and not again and not late:
                missed = missed + 1 if result == 'missed' else 0
            if result == 'strong' or result in KIBO_OVER and not again:
                # The team may have grown by tomorrow, or another one stands there
                missed = MISSED_VISITS
            state.missed[stop.key] = missed
            now = time.time()
            if result == 'caught':
                state.wait_respawn(stop, stop.back(now))
            elif again:
                # After a teleport, if she beat it or it went away
                state.wait_respawn(stop, now + again)
                self.collect_again[stop.key] = now + again
            elif result == 'special':
                # Nothing is thrown beside it for so long
                state.wait_kibo(stop, now + LEFT_SECONDS)
            elif result == 'bar':
                # Where some attack by themselves they are the ones: back once in this round, their alarm is over by
                # then. To beat them took 44 to 118 s at the camp of 笑面蝠 (six fights), and that is the one to catch
                soon = stop.key not in barred and attackers_near(stop.plane, stop.position)
                barred.add(stop.key)
                state.wait_kibo(stop, now + (MISSED_RETRY if soon else EMPTY_RETRY))
            else:
                state.wait_kibo(stop, now + (MISSED_RETRY if missed == 1 or late else EMPTY_RETRY))
            if near_only:
                state.walk_given_up(stop)
            if result == 'strong':
                logger.info('[KiboCollect] too strong for the team, no more today')
            elif missed >= MISSED_VISITS and not again:
                logger.info(f'[KiboCollect] {missed} visits without a catch, no more today')
            state.save()
            if result == 'none' and condition_at(stop.plane, stop.position):
                # The others of the same quest may be empty as well
                stops = CampStory.for_config(self.config).open(stops)
            before = first
            if goal > 1 and kibo_room_kept(self.config):
                logger.info('[KiboCollect] 奇波小屋剩下的空位留给特殊奇波，接下来只抓没星结过的种类 / '
                            'the last places are kept for special kibo, only first catches from here')
                goal = 1
            first, more = self.kibo_collect_wanted(species, goal)
            # One whose name was not read may be a first catch as well
            unnamed = result == 'caught' and self.caught_kibo is None and before & set(stop.wants)
            if before - first or unnamed:
                turn_found(self.config, 1)
            for s in before & set(stop.wants):
                if s not in first:
                    state.tried.pop(s, None)
                elif not near_only and not unknown and s not in self._farm_spared and result not in NOT_TRIED:
                    # Of those after which a world boss of its kind is worth its cards, see collect_bosses()
                    state.tried[s] = state.tried.get(s, 0) + 1
            state.save()
            for s in sorted(before - first):
                logger.info(f'[KiboCollect] first catch of {KiboSpecies.instances[s].cn}, '
                            f'{len(species) - len(first)} / {len(species)}')
            if result in ('no_card', 'card_unreadable'):
                self.kibo_no_card = result == 'no_card'
                self.kibo_card_unreadable = result == 'card_unreadable'
                break
            caught += int(result == 'caught')
            if limit is not None and caught >= limit:
                break
            self.collect_stop_left(stop)
        if self.kibo_follower_was_out:
            self.ui_goto_main()
            self.follower_set(True)
        logger.attr('KiboCollect', f'{len(species) - len(first)} / {len(species)} caught once, '
                                   f'{len(more)} below {goal}')
        return start - len(first)

    def collect_plate_wanted(self, plate, goal):
        """
        Returns:
            int: 0 if the plate names a species that has its goal, 1 for an unreadable name, that may be a wanted one, 2
                for the name of a wanted one: it comes before the others of its camp. 3 for a special kibo, 珍迹 too
        """
        from tasks.kibo.shiny import is_rare_name, is_shiny_name, plate_name
        # Without the icon its name was read when it was found
        name = plate.name or plate_name(self.device.image, plate)
        if is_shiny_name(name) or is_rare_name(name):
            return 3
        kibo = self.farm_name_read(name)
        if kibo is None:
            return 1
        if kibo.id in self._farm_full | self._farm_spared:
            return 0
        return 2 if (self.kibo_catch_record().count(kibo) or 0) < goal else 0
