"""
KiboCollect: the star-link collection as a job of its own. It ends: every species caught once (星结奇波 of 探索度), then
up to Goal times (星识经验), and nothing is left to schedule but a look now and then for new species and newly opened
regions, which needs no device. Repeated farming is KiboCatch (tasks/kibo/kibo.py).

What a species has is known from KiboCatchRecord: read once from its codex page, kept by every catch afterwards, and
read there once more when it is done. A species the codex does not show was never star-linked.

星结奇波 of a region is the number of species on its list (regional_explore_kibos) with one star-link or more, the place
does not matter, and a hatched kibo counts like a caught one. So the record and the panel must agree: where they do not,
the codex pages of that region are read again (panel_differences).

A hatched kibo counts, so the wild nests are a second way (WildEggs): 30 of the 47 of 弗利斯城邦 are filled anew every
three days, and one egg in seven to ten there hatches one of 蓝宝刺, 稚牙虎, 木兜兜, 粒粒蜥, 燃喵. The hatchery does
the rest.
"""
import math
import os
from dataclasses import dataclass

from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import Timer
from alasio.logger import logger

from module.config.config_file import ConfigFile
from module.turns import TurnLimit, time_up, turn_delay, turn_found
from tasks.base.account import first_trial_load
from tasks.codex.detail import KiboCodexDetailUI
from tasks.codex.record import CodexRecord
from tasks.combat.boss_catch import is_boss_catchable
from tasks.combat.squad_record import team_level
from tasks.daily.calls import quests_call
from tasks.daily.keywords import ActivityQuest_6, ActivityQuest_7, ActivityQuest_11
from tasks.explore.region_plan import ExplorePanelStore
from tasks.gather.gather import EGG_THRESHOLD, Gather
from tasks.home.cards import needs_card_crafting
from tasks.kibo.box_full import (
    BOX_FULL_DELAY, kibo_box_room, kibo_room_kept, kibo_room_special, kibo_room_unknown)
from tasks.kibo.catch_record import first_catches
from tasks.kibo.collect import SPECIAL_ROOM_TEXT, collect_blockers, collect_stops, stops_for_team
from tasks.kibo.hunt import HUNT_PLANES
from tasks.kibo.keywords import KiboEgg, KiboSpecies
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.stock import CardStockRecord
from tasks.map.keywords import MapPlane, MapRegion
from tasks.map.route.extra import (
    load_explore_extra, nest_hatch_chances, reborn_egg_targets, regional_egg_chances, regional_explore_kibos)
from tasks.map.route.planner import RouteStop
from tasks.map.route.record import RouteRecord
from tasks.kibo.target import LEVEL_MARGIN
from tasks.world.keywords import WorldBoss

VALLEY, VILLAGE, CITY = 100000, 200000, 101000
# KiboCollect.Area
AREAS = {'all': HUNT_PLANES, 'valley': (VALLEY,), 'village': (VILLAGE,), 'city': (CITY,)}
# Minutes until the next run when every stop was looked at: the camps are back by then, and the empty ones are looked
# at again (EMPTY_RETRY)
NEXT_RUN = 45
# Seconds a run spends on the codex pages of species that are done, until each was read once. Measured 12-22: 13 s to
# the first page, 3 s a page, 1.4 s for each five cards between two of them
CODEX_CHECK_SECONDS = 60
# Runs that read the pages of a difference between panel and record again while not all of them can be read
PANEL_TRIES = 3
# Eggs of one name are of two maps, the kibo in them too: KiboEgg.id // 100000 -> map
EGG_PLANES = {301: VALLEY, 302: CITY}
# Eggs named in the log for a species, the best chance first
EGGS_SHOWN = 2
# Metres from a stop to a nest that is looked at before going on: ten seconds by air
NEST_NEAR_M = 60.
# Measured on 12-25: seconds a nest takes on the round over a map and beside a stop, and the share of them with an egg
# (11 of 24, the others were picked or empty)
NEST_SECONDS, NEST_SIDE_SECONDS = 47, 39
NEST_FILLED = 0.45
# New species a minute the eggs of a map have to bring, one in twenty minutes: with less the round ends early. A camp
# brought 0.25 that evening, the 16 minutes at the nests after it 0.03. Gather picks eggs up too
NEST_FLOOR = 0.05
# One try at a world boss for its species: seconds after which no new visit is started, and tries a day
BOSS_SECONDS = 600
BOSS_TRIES = 2
# Why a species is not to be had now, for the log
BLOCKERS = {
    'boss': '野外只有头目或首领，见设置「抓只有野外头目才有的奇波」 / world boss only, see the setting Bosses',
    'evolution': '野外没有，只能进化或孵化 / not in the wild, evolve or hatch',
    'rare': '珍迹奇波，按「特殊奇波」的设置处理 / 珍迹 kibo, see the settings of Special Kibo',
    'locked': '地区未解锁 / region not open yet',
    'trial': '完成群星的试炼·一后野外才有 / in the wild only after 群星的试炼·一',
    'level': '比队伍强太多，升级队伍或调低地图等级后再去 / too strong: level up the team or lower the map level',
    'area': '不在所选地图 / not on the chosen map',
    'uncatchable': '不能星结 / can not be star-linked',
}


def collect_species(scope):
    """
    Args:
        scope (str): 'explore' (the species the panel 星结奇波 counts) or 'all' (every catchable one)

    Returns:
        set[int]: KiboSpecies ids
    """
    explore = set(regional_explore_kibos())
    if scope == 'explore':
        return explore
    return explore | {s.id for s in KiboSpecies.instances.values() if s.catchable}


def area_species(area):
    """
    Args:
        area (str): Key of AREAS

    Returns:
        set[int]: Species counted in the regions of these maps or with a stop there
    """
    planes = AREAS[area]
    listed = {s for plane in planes for s in regional_explore_kibos(plane=plane)}
    return listed | {s for stop in collect_stops(set(KiboSpecies.instances), planes=planes) for s in stop.wants}


def explore_regions():
    """
    Returns:
        dict[int, tuple[int, list[int]]]: MapRegion id -> (plane id, KiboSpecies ids its 星结奇波 counts)
    """
    out = {}
    for ident in sorted(int(i) for i in load_explore_extra().get('regional_kibos', {})):
        region = MapRegion.instances.get(ident)
        if region is not None:
            out[ident] = (region.plane_id, regional_explore_kibos(region_id=ident))
    return out


def species_gains(store):
    """
    Args:
        store (ExplorePanelStore | None): What the panel 探索度 showed last

    Returns:
        dict[int, float]: Species of 星结奇波 -> what its first star-link brings in points of 探索度, all its regions
            together, 1 for the average of a region. A region whose panel was not read counts as average
    """
    regions = explore_regions()
    points = {}
    for ident, (plane, _) in regions.items():
        stats = store.region_stats(plane, ident) if store is not None else None
        points[ident] = stats.percent_of_one('kibo_catch') if stats is not None else None
    read = [p for p in points.values() if p]
    average = sum(read) / len(read) if read else 1.
    out = {}
    for ident, (_, species) in regions.items():
        for s in species:
            out[s] = out.get(s, 0.) + (points[ident] or average) / average
    return out


def open_gains(config):
    """
    Args:
        config (Config | str): The config or its name

    Returns:
        dict[int, float]: species_gains() of the species never star-linked: by their number, or because the codex does
            not have them. One whose number was never read is left out
    """
    gains = species_gains(ExplorePanelStore.for_config(config))
    return {s: gains[s] for s in first_catches(config, gains)}


@dataclass(frozen=True)
class PanelDifference:
    """A region whose 星结奇波 on the panel is not what the record says"""
    region: MapRegion
    # Species star-linked, by the panel and by the record
    panel: int
    written: int
    # Species whose codex page can settle it
    species: tuple


def panel_differences(store, record, written_at, planes=HUNT_PLANES):
    """
    Args:
        store (ExplorePanelStore): What the panel 探索度 showed last
        record (KiboCatchRecord):
        written_at (float): Unix time the record was written last
        planes (tuple[int]): Maps whose regions are compared

    Returns:
        list[PanelDifference]:
    """
    out = []
    for ident, (plane, species) in explore_regions().items():
        if plane not in planes:
            continue
        stats = store.region_stats(plane, ident)
        # Another total: a list of another game version or server, nothing to compare
        if stats is None or stats.kibo_catch is None or stats.kibo_catch[1] != len(species):
            continue
        panel = stats.kibo_catch[0]
        caught = [s for s in species if record.count(s)]
        if panel > len(caught):
            # The numbers only grow: true whenever the panel was read
            suspects = [s for s in species if not record.count(s)]
        elif panel < len(caught) and (store.plane_updated_at(plane) or 0.) > written_at:
            suspects = [s for s in caught if s not in record.sure]
        else:
            continue
        out.append(PanelDifference(MapRegion.instances[ident], panel, len(caught), tuple(suspects)))
    return out


def hatch_text(species):
    """
    Args:
        species (int): KiboSpecies id

    Returns:
        str: E.g. '燃喵 (普通奇波蛋·火 [弗利斯城邦] 23%, 灼华之蛋 11%)', '' if it is in no egg
    """
    eggs = {}
    for ident, chance in regional_egg_chances(species):
        egg, plane = KiboEgg.instances.get(ident), EGG_PLANES.get(ident // 100000)
        if egg is None:
            continue
        # Several eggs of one name and the same content
        eggs.setdefault(egg.cn + (f' [{MapPlane.find(plane).cn}]' if plane else ''), chance)
    if not eggs:
        return ''
    text = ', '.join(f'{name} {chance:.0%}' for name, chance in list(eggs.items())[:EGGS_SHOWN])
    return f'{KiboSpecies.instances[species].cn} ({text})'


def collect_settings_changed(config):
    """
    What there is to collect depends on the settings. A task with nothing left rests until Monday, the player who
    chooses another map meanwhile should not wait for that. Asked by the scheduler before each task.

    Args:
        config (Config):

    Returns:
        bool: Once, if KiboCollect.SETTINGS are others than at its last run
    """
    if not config.cross_get('KiboCollect', 'Scheduler', 'Enable', default=False):
        return False
    file = ConfigFile(config, 'kibo_collect_settings')
    # It never ran: due anyway
    if not file.exists():
        return False
    now = {key: config.cross_get('KiboCollect', 'KiboCollect', key) for key in KiboCollect.SETTINGS}
    before = file.load()
    # In the file of a release before the setting it was off
    if all(before.get(key, False) == value for key, value in now.items()):
        return False
    file.save(now)
    return True


def collect_planes(order, counts, area='all'):
    """
    Args:
        order (str): 'lowest', 'valley' or 'city'; 'fastest' as 'lowest', see KiboCollectMixin.collect_fastest()
        counts (callable): KiboSpecies id -> star-link catches or None
        area (str): Key of AREAS

    Returns:
        tuple[int]: Maps in the order they are collected
    """
    if order == 'valley':
        first = [VALLEY, CITY]
    elif order == 'city':
        first = [CITY, VALLEY]
    else:
        def share(plane):
            species = regional_explore_kibos(plane=plane)
            return sum(1 for s in species if counts(s)) / max(len(species), 1)
        first = sorted((VALLEY, CITY), key=share)
    planes = tuple(first) + tuple(p for p in HUNT_PLANES if p not in first)
    return tuple(p for p in planes if p in AREAS[area])


class KiboCollect(KiboCatch, KiboCodexDetailUI, Gather):
    # Those that say what there is to collect
    SETTINGS = ('Scope', 'Goal', 'Area', 'WildEggs', 'Bosses')
    # Eggs taken out of nests in this run
    nest_eggs = 0
    # RouteTarget.key of the nests no walk from a stop got to in this run
    nests_missed = frozenset()

    def collect_counts_read(self, species):
        """
        Read the codex pages that decide where to go: species of the chosen maps whose catches were never read, those
        of regions whose panel shows another number, and once those of the species that are done: a wrong 5 keeps
        everybody away from a species for good.

        Pages:
            in: any
            out: any
        """
        if not CodexRecord.for_config(self.config).known:
            self.codex_read()
        limit = TurnLimit(self.config, self.config.KiboCollect.TimeLimit * 60).start()
        area = self.config.KiboCollect.Area
        self.collect_pages_read(self.collect_unread(species if area == 'all' else species & area_species(area)), limit)
        self.collect_panel_check(limit)
        # Those the time does not reach have their turn in the next run
        self.collect_pages_read(self.kibo_catch_record().unsure() & species, Timer(CODEX_CHECK_SECONDS).start())

    def collect_unread(self, species):
        """
        Returns:
            set[int]: Species whose catches were never read
        """
        record = self.kibo_catch_record()
        return {s for s in species if record.count(s) is None}

    def collect_pages_read(self, species, limit):
        """
        Args:
            species (set[int]): KiboSpecies ids, those the codex has no kibo of are left out: they have no page
            limit (Timer):

        Returns:
            int: Pages read

        Pages:
            in: any
            out: page_codex, or as it was if there is nothing to read
        """
        codex = CodexRecord.for_config(self.config)
        species = {s for s in species if codex.has(s)}
        if not species or limit.reached():
            return 0
        done = self.codex_stars_read(species, limit=limit)
        self._catch_record = None
        return done

    def collect_panel_check(self, limit):
        """
        Where the panel 探索度 of a chosen map counts another number of star-linked species than the record, a catch or
        a hatched kibo was not written down, or one was that is another: the codex pages say which. A difference that
        stays with all its pages read, or after PANEL_TRIES runs, is remembered and not looked at again before one of
        the two numbers changes.

        Pages:
            in: any
            out: any
        """
        store = ExplorePanelStore.for_config(self.config)
        if store is None:
            return
        # MapRegion id -> panel, record, runs that read its pages
        file = ConfigFile(self.config, 'kibo_collect_panel')
        known = file.load().get('regions', {}) if file.exists() else {}

        record = self.kibo_catch_record()
        written_at = os.path.getmtime(record.file.file) if record.file.exists() else 0.
        planes = AREAS[self.config.KiboCollect.Area]
        found, tries = {}, {}
        for d in panel_differences(store, record, written_at, planes):
            # Of two numbers in a file of 0.4.35: written once all the pages were read
            panel, written, tried = (*known.get(str(d.region.id), (0, 0, 0)), PANEL_TRIES)[:3]
            tries[d.region.id] = tried if [panel, written] == [d.panel, d.written] else 0
            if tries[d.region.id] < PANEL_TRIES:
                found[d.region.id] = d
        if not found:
            return
        for d in found.values():
            logger.info(f'[KiboCollect] {d.region.cn} 星结奇波: panel {d.panel}, record {d.written}, '
                        f'read {len(d.species)} codex pages again')
        codex = CodexRecord.for_config(self.config)
        pages = {s for d in found.values() for s in d.species if codex.has(s)}
        unread = len(pages) - self.collect_pages_read(pages, limit)

        def left():
            # The pages just read made the record newer than the panel, that explains nothing
            return {d.region.id: d for d in panel_differences(store, self.kibo_catch_record(), 0., planes)
                    if d.region.id in found}
        # New since the last read of the codex: no page is known for it yet
        missing = {s for d in left().values() for s in d.species if d.panel > d.written and not codex.has(s)
                   and codex.time < (store.plane_updated_at(d.region.plane_id) or 0.)}
        if missing and not unread:
            if limit.reached():
                return
            self.codex_read()
            codex = CodexRecord.for_config(self.config)
            missing = {s for s in missing if codex.has(s)}
            unread += len(missing) - self.collect_pages_read(missing, limit)
        after = left()
        for ident, d in found.items():
            now = after.get(ident)
            if now is None:
                logger.info(f'[KiboCollect] {d.region.cn} 星结奇波: record and panel agree now')
                known.pop(str(ident), None)
            else:
                why = f'{unread} codex pages not read' if unread else 'the codex pages do not explain it'
                logger.warning(f'[KiboCollect] {d.region.cn} 星结奇波: panel {now.panel}, record {now.written}, {why}')
                known[str(ident)] = [now.panel, now.written, tries[ident] + 1 if unread else PANEL_TRIES]
        file.save({'regions': known})

    def collect_rest_read(self, species):
        """
        Nothing is left to catch: before that is believed for days, the numbers it rests on are read, however many.

        Returns:
            bool: If a page was read, the numbers may be others now

        Pages:
            in: any
            out: any
        """
        open_pages = self.collect_unread(species) | self.kibo_catch_record().unsure() & species
        limit = TurnLimit(self.config, self.config.KiboCollect.TimeLimit * 60).start()
        return self.collect_pages_read(open_pages, limit) > 0

    def collect_report(self, species, goal):
        """
        Progress on the dashboard, and what is left and why in the log.

        Returns:
            dict[int, str]: Species with catches left that no stop serves -> key of BLOCKERS
        """
        first, more = self.kibo_collect_wanted(species, goal)
        locked = self.collect_locked()
        trial = first_trial_load(self.config)
        stops = collect_stops(first | more, locked=locked, trial=trial)
        blocked = collect_blockers(first | more, stops, trial)
        planes = AREAS[self.config.KiboCollect.Area]
        here = {s for stop in stops if stop.plane in planes for s in stop.wants}
        blocked |= {s: 'area' for s in first | more if s not in blocked and s not in here}
        # Before the maps were looked at with the lowest level they have
        fit = {s for stop in stops_for_team(stops, team_level(self.config), self.kibo_map_levels or {}, trial)
               if stop.plane in planes for s in stop.wants}
        blocked |= {s: 'level' for s in first | more if s not in blocked and s not in fit}
        self.config.KiboCollected.set(len(species) - len(first), len(species))
        logger.attr('KiboCollected', f'{len(species) - len(first)} / {len(species)}')
        for reason, text in BLOCKERS.items():
            names = [KiboSpecies.instances[s].cn for s in sorted(first) if blocked.get(s) == reason]
            if names:
                logger.info(f'[KiboCollect] {text}: {" ".join(names)}')
        names = [KiboSpecies.instances[s].cn for s in sorted(first - set(blocked))]
        if names:
            logger.info(f'[KiboCollect] 还没碰到 / not met yet: {" ".join(names)}')
        names = [text for text in map(hatch_text, sorted(first)) if text]
        if names:
            logger.info(f'[KiboCollect] 孵化也算，能孵出 / hatching counts too, can be hatched: {"; ".join(names)}')
        return blocked

    def collect_bosses(self, first, blocked):
        """
        Args:
            first (set[int]): Species never star-linked
            blocked (dict[int, str]): collect_report()

        Returns:
            list[WorldBoss]: Those of the chosen maps that are the only one of such a species in the wild. Not the
                幻域兽, they are the hardest fights there are
        """
        if not self.config.KiboCollect.Bosses:
            return []
        wanted = {s for s in first if blocked.get(s) == 'boss'}
        planes = AREAS[self.config.KiboCollect.Area]
        return [boss for boss in WorldBoss.all() if boss.pet in wanted and boss.plane_id in planes
                and boss.kind != 'phantom' and is_boss_catchable(boss)]

    def collect_boss_open(self, boss):
        """
        Returns:
            bool: If there is a try left today
        """
        return self.kibo_collect_state().missed.get(f'boss:{boss.id}', 0) < BOSS_TRIES

    def collect_boss_fits(self, boss):
        """
        Returns:
            bool: False for one far above the team. A team whose level was never read goes, as it does to the camps

        Pages:
            in: Any
            out: page_bigmap if the level of its map was read
        """
        team = team_level(self.config)
        if not team:
            return True
        # Not readable: the highest it has
        level = boss.level(self.map_level_get(boss.plane_id)) or max(level for _, level in boss.levels)
        if level <= team + LEVEL_MARGIN:
            return True
        logger.info(f'[KiboCollect] {boss.cn} Lv.{level} 比队伍 Lv.{team} 强太多，不去 / too strong for the team')
        return False

    def collect_boss(self, boss):
        """
        One try at a boss over the farm: the way, the look for a special kibo, the fight down to its catch HP, the
        cards, the clears of the day. A visit counts as a try whatever came of it, one that ends in an error or meets
        a special one closes the boss for the day.

        Args:
            boss (WorldBoss):

        Returns:
            bool: If it was star-linked

        Pages:
            in: Any
            out: page_main
        """
        logger.hr(f'Kibo collect boss {boss.cn} {boss.position}', level=2)
        state, key = self.kibo_collect_state(), f'boss:{boss.id}'
        tries = state.missed.get(key, 0)
        # Taken back below. Without it an error in the fight would come first in the next run again
        state.missed[key] = BOSS_TRIES
        state.save()
        caught = 0
        if self.collect_boss_fits(boss):
            # On the way only what is proven ordinary is fought, for the boss itself the setting decides
            self.farm_cards_only = True
            self.kibo_farm_deadline = self.kibo_collect_deadline.part(BOSS_SECONDS)
            self._farm_stats = None
            caught = self.kibo_farm(
                boss.pet, count=1, method='boss_only', family=False, boss_id=boss.id,
                # One visit: not again after a minute if it died, or if it stands there no more
                max_wait=0,
                boss_reserve=self.config.cross_get('KiboCatch', 'KiboCatch', 'BossCardReserve', default=5),
                shiny_action=self.config.cross_get('KiboCatch', 'KiboCatch', 'ShinyBossAction', default='abort'))
            self.kibo_farm_deadline = None
            self.ui_goto_main()
            stats = self._farm_stats
            if stats is None or not stats.shiny_seen:
                # No try: no landing for it, no clear left, or it respawns. Without cards it is one, HomeProduce is
                # called for them and that is enough twice a day
                visited = stats is not None and stats.visits > 0
                state.missed[key] = tries + int(visited or self.kibo_boss_no_card)
        else:
            state.missed[key] = tries + 1
        state.save()
        if caught:
            turn_found(self.config, 1)
        logger.info(f'[KiboCollect] {boss.cn}: {"caught" if caught else "not caught"}')
        return bool(caught)

    def nest_chances(self, plane, first):
        """
        Returns:
            dict[int, float]: Species of `first` -> chance that an egg of the map hatches it
        """
        chances = nest_hatch_chances(plane, (self.kibo_map_levels or {}).get(plane) or 0)
        return {s: chance for s, chance in chances.items() if s in first}

    def nest_pace(self, plane, first, seconds=NEST_SECONDS):
        """
        Returns:
            float: New species a minute the nests of the map bring, at so many seconds for each
        """
        return sum(self.nest_chances(plane, first).values()) * NEST_FILLED * 60 / seconds

    def nest_planes(self, first):
        """
        Args:
            first (set[int]): Species never star-linked

        Returns:
            list[int]: Chosen maps whose eggs hatch them fast enough (NEST_FLOOR)
        """
        if not self.config.KiboCollect.WildEggs:
            return []
        return [plane for plane in AREAS[self.config.KiboCollect.Area] if self.nest_pace(plane, first) >= NEST_FLOOR]

    def nests_open(self, planes):
        """
        Returns:
            list[RouteTarget]: Nests of the maps not looked at since they were filled
        """
        record = RouteRecord.for_config(self.config.config_name)
        return record.filter([nest for plane in planes for nest in reborn_egg_targets(plane)])

    def collect_stop_left(self, stop):
        """
        The nests a few seconds from the stop, if they bring as many new species a minute as the stops do.
        """
        if not self.config.KiboCollect.WildEggs or stop.plane not in AREAS[self.config.KiboCollect.Area]:
            return
        if self.world_held or self.minimap.plane != stop.plane or self.minimap.position is None:
            return
        first = self.kibo_collect_wanted(collect_species(self.config.KiboCollect.Scope), 1)[0]
        if self.nest_pace(stop.plane, first, NEST_SIDE_SECONDS) < max(NEST_FLOOR, self.collect_pace):
            return
        here = self.minimap.position
        near = [nest for nest in self.nests_open([stop.plane])
                if nest.key not in self.nests_missed and math.dist(here, nest.position) <= NEST_NEAR_M]
        for nest in sorted(near, key=lambda nest: math.dist(here, nest.position)):
            if time_up(self.kibo_collect_deadline):
                return
            self.nest_visit(nest)

    def nest_visit(self, nest):
        """
        Look at one nest from where she stands. Where the walk there ends before, nothing is written down: the round
        after the last stop, Gather and WorldExplore go there from a teleport point.

        Args:
            nest (RouteTarget):

        Returns:
            str: 'done', 'failed', 'skip' or 'missed' if she did not get there

        Pages:
            in: page_main
            out: page_main
        """
        logger.hr(f'Kibo nest {nest.object_id} {nest.position}', level=2)
        if not self.kibo_goto(nest.plane, nest.position, threshold=EGG_THRESHOLD, height=nest.height or None,
                              allow_teleport=False):
            logger.info(f'[KiboCollect] nest {nest.object_id}: no walk there from here')
            self.nests_missed |= {nest.key}
            return 'missed'
        result = self.gather_stop(
            RouteStop(position=nest.position, kind=nest.kind, object_id=nest.object_id, target=nest))
        record = RouteRecord.for_config(self.config.config_name)
        if result == 'done':
            self.nest_eggs += 1
            turn_found(self.config, 1)
            record.done(nest)
        elif result == 'failed':
            record.failed(nest, reached=True)
        else:
            record.skipped(nest)
        record.save()
        logger.info(f'[KiboCollect] nest {nest.object_id}: {result}')
        return result

    def collect_nests(self, first):
        """
        The nests of the chosen maps in the time left, over the egg route of Gather.

        Args:
            first (set[int]): Species never star-linked

        Pages:
            in: page_main
            out: page_main
        """
        if not self.config.KiboCollect.WildEggs or time_up(self.kibo_collect_deadline):
            return
        worth = self.nest_planes(first)
        planes = []
        for plane in AREAS[self.config.KiboCollect.Area]:
            chances, nests = self.nest_chances(plane, first), self.nests_open([plane])
            if not chances or not nests:
                continue
            names = ', '.join(f'{KiboSpecies.instances[s].cn} {chance:.1%}'
                              for s, chance in sorted(chances.items(), key=lambda pair: -pair[1]))
            logger.info(f'[KiboCollect] {MapPlane.find(plane).cn}: {len(nests)} nests, {sum(chances.values()):.0%} of '
                        f'their eggs hatch a new species, {self.nest_pace(plane, first):.2f} a minute: {names}')
            if plane in worth:
                planes.append(plane)
            else:
                logger.info(f'[KiboCollect] 太慢，不去捡蛋 / left alone, less than {NEST_FLOOR} a minute')
        if not planes:
            return
        teleports = self.world_teleports_load()
        eggs = self.gather_eggs(planes, RouteRecord.for_config(self.config.config_name), self.kibo_collect_deadline)
        self.nest_eggs += eggs
        turn_found(self.config, eggs)
        self.world_teleports_save(teleports)

    def collect_goal(self):
        """
        Returns:
            int: Star-link catches wanted of each species: KiboCollect.Goal, 1 while the last places of the house are
                kept for special kibo and first catches
        """
        goal = self.config.KiboCollect.Goal
        if goal > 1 and kibo_room_kept(self.config):
            logger.info('[KiboCollect] 奇波小屋剩下的空位留给特殊奇波，只抓没星结过的种类 / '
                        'the last places are kept for special kibo, only first catches')
            return 1
        return goal

    @alasio_task('KiboCollect')
    def run(self):
        """
        Pages:
            in: Any
            out: page_main
        """
        config = self.config.KiboCollect
        turn_found(self.config, 0)
        if not getattr(self.config, 'is_template_config', False):
            ConfigFile(self.config, 'kibo_collect_settings').save({key: getattr(config, key) for key in self.SETTINGS})
        species = collect_species(config.Scope)
        self.collect_counts_read(species)
        # While the last places are kept, or it is not known how many are left, it is asked before the plan: all houses
        # are counted then
        unknown = kibo_room_unknown(self.config)
        room = config.Goal > 1 and (unknown or kibo_room_kept(self.config)) and kibo_box_room(self, kept=True)
        goal = self.collect_goal()
        first, more = self.kibo_collect_wanted(species, goal)
        blocked = self.collect_report(species, goal)
        if not (first | more) - set(blocked) and self.collect_rest_read(species):
            first, more = self.kibo_collect_wanted(species, goal)
            blocked = self.collect_report(species, goal)
        catchable = (first | more) - set(blocked)
        nests = self.nest_planes(first)
        bosses = self.collect_bosses(first, blocked)
        if not catchable and not any(map(self.collect_boss_open, bosses)) and not self.nests_open(nests):
            logger.info('Kibo collect: nothing left that can be caught now')
            if goal < config.Goal:
                # But for the places that are kept: the player may make room any time
                self.config.task_delay(minute=BOX_FULL_DELAY, server_update=True)
                return
            # New species, newly opened regions, a grown team and nests filled anew: looked up in the records, without
            # the game
            soon = nests or bosses or {'locked', 'level'} & set(blocked.values())
            self.config.task_delay(server_update=True if soon else 'weekday1-04:00')
            return

        # Without room nothing is worth the way: a hatched kibo needs its place like a caught one
        full = not (room or kibo_box_room(self, kept=unknown or kibo_room_kept(self.config)))
        if full:
            logger.warning('[KiboCollect] 奇波小屋满了，等有空位再抓 / no room for kibo, nothing to do until there is')
        elif kibo_room_special(self.config):
            logger.info(SPECIAL_ROOM_TEXT)
            full = True
        self.map_level_restore()
        self.ui_goto_main()
        if full:
            self.config.task_delay(minute=BOX_FULL_DELAY, server_update=True)
            return
        self.kibo_caught = 0
        self.nest_eggs, self.nests_missed = 0, frozenset()
        self.kibo_boss_no_card = self.kibo_box_full = False
        self.kibo_follower_was_out = None
        self.collect_gains = species_gains(ExplorePanelStore.for_config(self.config))
        self.kibo_collect_deadline = TurnLimit(self.config, config.TimeLimit * 60).start()
        # Before the camps, their results are those the schedule goes by
        for boss in filter(self.collect_boss_open, bosses):
            if self.kibo_box_full or time_up(self.kibo_collect_deadline):
                break
            self.collect_boss(boss)
            if not self.kibo_box_full and kibo_room_special(self.config):
                logger.info(SPECIAL_ROOM_TEXT)
                self.kibo_box_full = True
        if not self.kibo_box_full:
            self.kibo_collect(
                catchable, goal=goal, card=config.Card, reserve=config.CardReserve,
                planes=collect_planes(config.MapOrder, self.kibo_catch_record().count, config.Area),
                fastest=config.MapOrder == 'fastest')
        if self._farm_full:
            # Their own number, from their codex pages. One the codex does not have was never caught, that was another
            codex = CodexRecord.for_config(self.config)
            self.codex_stars_read({s for s in self._farm_full if codex.has(s)}, limit=Timer(120).start())
            self._farm_full = frozenset()
            self._catch_record = None
        goal = self.collect_goal()
        first = self.kibo_collect_wanted(species, goal)[0]
        nests_left = False
        if not self.kibo_box_full:
            self.collect_nests(first)
            nests_left = bool(self.nests_open(self.nest_planes(first)))
        # Of the maps not chosen: only the progress on the dashboard needs them
        self.collect_pages_read(self.collect_unread(species), Timer(CODEX_CHECK_SECONDS).start())
        blocked = self.collect_report(species, goal)
        first, more = self.kibo_collect_wanted(species, goal)
        self.ui_goto_main()
        rest = not (first | more) - set(blocked)
        # What is left waits for room only
        self.kibo_box_full |= rest and goal < config.Goal
        self.collect_schedule(rest=self.collect_closed or rest, nests_left=nests_left)

    def collect_schedule(self, rest=False, nests_left=False):
        """
        Args:
            rest (bool): If nothing is left that can be caught today
            nests_left (bool): If there are nests this run did not get to, they need no card
        """
        if self.nest_eggs:
            logger.attr('NestEggs', self.nest_eggs)
            # New eggs for the hatchery (HomeHatch)
            self.config.task_call('Home', force_call=False)
        if self.kibo_caught:
            quests_call(self.config, ActivityQuest_6, ActivityQuest_7, ActivityQuest_11)
        if self.config.cross_get('HomeProduce', 'HomeProduce', 'CraftCards', default=True):
            if self.kibo_no_card or self.kibo_boss_no_card or (
                self.kibo_caught and not self.kibo_card_unreadable
                and needs_card_crafting(self.config, stock_record=CardStockRecord.for_config(self.config))
            ):
                self.config.task_call('HomeProduce', force_call=False)
        nests_left = nests_left and time_up(self.kibo_collect_deadline)
        if self.kibo_box_full and not nests_left:
            self.config.task_delay(minute=BOX_FULL_DELAY, server_update=True)
        elif (self.kibo_no_card or rest) and not nests_left:
            self.config.task_delay(server_update=True)
        elif time_up(self.kibo_collect_deadline):
            # Stops are left: the next slice in its turn
            turn_delay(self.config, more=True)
        else:
            self.config.task_delay(minute=NEXT_RUN, server_update=True)
