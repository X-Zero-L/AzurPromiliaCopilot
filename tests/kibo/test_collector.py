import math
import os
import uuid
from types import SimpleNamespace

import msgspec
import pytest
from alasio.base.timer import getnow
from alasio.config.table.config import AlasioConfigTable, ConfigRow
from alasio.ext import env

from module.config.config import Config
from module.config.config_file import ConfigFile
from module.main import Scheduler
from tasks.explore.panel import RegionExploreStats
from tasks.kibo import collector
from tasks.kibo.catch_record import KiboCatchRecord
from tasks.kibo.collector import (
    CITY, KiboCollect, VALLEY, area_species, collect_planes, collect_species, hatch_text, panel_differences,
    species_gains)
from tasks.kibo.hunt import HUNT_PLANES
from tasks.kibo.keywords import KiboSpecies
from tasks.map.route.extra import nest_hatch_chances, reborn_egg_targets, regional_explore_kibos
from tasks.map.route.record import RouteRecord


class TestPlan:
    def test_scope(self):
        explore = collect_species('explore')
        assert len(explore) == 154 and explore < collect_species('all')

    def test_map_order(self):
        valley, city = regional_explore_kibos(plane=VALLEY), regional_explore_kibos(plane=CITY)
        half = {s: 1 for s in city[:40]} | {s: 1 for s in valley[:10]}
        assert collect_planes('lowest', half.get)[:2] == (VALLEY, CITY)
        half = {s: 1 for s in valley}
        assert collect_planes('lowest', half.get)[:2] == (CITY, VALLEY)
        assert collect_planes('valley', half.get)[:2] == (VALLEY, CITY)
        assert collect_planes('city', half.get)[:2] == (CITY, VALLEY)

    def test_area_species(self):
        city, valley = area_species('city'), area_species('valley')
        assert set(regional_explore_kibos(plane=CITY)) <= city and set(regional_explore_kibos(plane=VALLEY)) <= valley
        # Living on both maps, on the list of one
        assert (city & valley) - set(regional_explore_kibos(plane=CITY)) and valley - city
        assert collect_species('explore') <= area_species('all')
        # 500047 has no placement of its own there, it is met in a camp
        assert 500047 in city and not any(plane == CITY for plane, _ in KiboSpecies.instances[500047].wild)

    def test_hatch_text(self):
        # 燃喵, its next stage is in no egg
        assert hatch_text(500214).startswith('燃喵 (普通奇波蛋·火 [弗利斯城邦] 23%, ')
        assert hatch_text(500215) == '' and hatch_text(1) == ''

    def test_nest_chances(self):
        """Better eggs on a higher level; the nests of a map have eggs of its own kibo only"""
        five = {500713, 500254, 500516, 500419, 500214}
        low, high = (sum(nest_hatch_chances(CITY, level)[s] for s in five) for level in (2, 7))
        assert 0.10 < low < 0.11 and 0.15 < high < 0.16
        assert nest_hatch_chances(CITY) == nest_hatch_chances(CITY, 1)
        # The two maps share the rare eggs 灼华之蛋 and 绒雪之蛋 only
        assert nest_hatch_chances(VALLEY, 2).get(500214, 0) < 0.01 and nest_hatch_chances(200000) == {}

    def test_area(self):
        assert collect_planes('valley', {}.get, 'city') == (CITY,)
        assert collect_planes('lowest', {}.get, 'valley') == (VALLEY,)
        assert set(collect_planes('city', {}.get, 'all')) == set(HUNT_PLANES)


# 迷迹森林, 融冬湖
FOREST, LAKE = 101003, 101002


class _Store:
    """ExplorePanelStore of some regions"""
    def __init__(self, counts, time=100., **pairs):
        self.counts, self.time, self.pairs = counts, time, pairs

    def region_stats(self, plane, region_id):
        if region_id not in self.counts:
            return None
        return RegionExploreStats(plane=plane, region_id=region_id, region_cn='', percent=None,
                                  kibo_catch=self.counts[region_id], **self.pairs)

    def plane_updated_at(self, plane):
        return self.time


class TestPanel:
    @pytest.fixture
    def record(self, tmp_path):
        return KiboCatchRecord(ConfigFile('t', 'kibo_catch', folder=str(tmp_path)))

    def test_gains(self):
        assert set(species_gains(None)) == collect_species('explore')
        lists = {r: set(regional_explore_kibos(region_id=r)) for r in (FOREST, LAKE)}
        lake = min(lists[LAKE] - set(regional_explore_kibos(plane=VALLEY)) - lists[FOREST])
        # 绒心布里尼 is on the lists of three regions
        gains = species_gains(None)
        assert gains[lake] == 1 and gains[500313] == 3
        # One of the few kibo of a small region brings more points
        gains = species_gains(_Store({FOREST: (0, 40), LAKE: (0, 10)}, puzzle=(0, 10)))
        only = min(lists[FOREST] - set(regional_explore_kibos(plane=VALLEY)) - lists[LAKE] - {500313})
        assert gains[lake] > 1 > gains[only]

    def test_differences(self, record):
        species = regional_explore_kibos(region_id=LAKE)
        for ident, count in zip(species, (5, 5, 2)):
            record.set(ident, count, sure=ident == species[0])
        total = len(species)

        def found(panel, time=100., total=total):
            return [(d.region.id, d.panel, d.written, d.species) for d in
                    panel_differences(_Store({LAKE: (panel, total)}, time), record, 50.)]
        assert found(3) == []
        # One is missing in the record, also if the panel is old
        assert found(4, time=10.) == [(LAKE, 4, 3, tuple(species[3:]))]
        # One too many, only against a panel read later. What a codex page confirmed is right
        assert found(2) == [(LAKE, 2, 3, tuple(species[1:3]))] and found(2, time=10.) == []
        # The list of another game version
        assert found(4, total=total + 1) == []


def test_open_gains(tmp_path, monkeypatch):
    """Not a species whose number nobody read: it may have been caught long ago"""
    zero, done, unread, unseen = regional_explore_kibos(region_id=LAKE)[:4]
    record = KiboCatchRecord(ConfigFile('t', 'kibo_catch', folder=str(tmp_path)))
    record.set(zero, 0)
    record.set(done, 2)
    monkeypatch.setattr(collector.KiboCatchRecord, 'for_config', lambda config: record)
    monkeypatch.setattr(collector.ExplorePanelStore, 'for_config', lambda config: None)
    codex = SimpleNamespace(known=True, has=lambda s: s != unseen)
    monkeypatch.setattr(collector.CodexRecord, 'for_config', lambda config: codex)
    assert set(collector.open_gains('t')) == {zero, unseen}
    codex.known = False
    assert set(collector.open_gains('t')) == {zero}


class _Task(KiboCollect):
    def __init__(self, blocked=None, wanted=(set(), set())):
        self.delays, self.calls = [], []
        self.config = SimpleNamespace(
            is_template_config=True, config_name='t',
            KiboCollect=SimpleNamespace(Scope='explore', Goal=5, MapOrder='lowest', Area='all', Card='cheapest',
                                        CardReserve=20, TimeLimit=30, WildEggs=False),
            task_delay=lambda **kw: self.delays.append(kw),
            task_call=lambda task, force_call=True: self.calls.append(task),
            cross_get=lambda *args, default=None: True,
        )
        self.blocked, self.wanted = blocked or {}, wanted
        self.runs = []

    def collect_counts_read(self, species):
        pass

    def collect_pages_read(self, species, limit):
        return 0

    def kibo_collect_wanted(self, species, goal):
        return self.wanted

    def collect_report(self, species, goal):
        return self.blocked

    def map_level_restore(self):
        pass

    def ui_goto_main(self):
        pass

    def kibo_catch_record(self):
        return SimpleNamespace(count=lambda s: None, unsure=set)

    def kibo_collect(self, species, **kwargs):
        self.runs.append((species, kwargs))


class TestCounts:
    @pytest.fixture
    def task(self, monkeypatch, tmp_path):
        ran = []

        class Task(_Task):
            collect_counts_read = KiboCollect.collect_counts_read
            collect_pages_read = KiboCollect.collect_pages_read

            def kibo_catch_record(self):
                return KiboCatchRecord(ConfigFile('t', 'kibo_catch', folder=str(tmp_path)))

            def codex_stars_read(self, species, limit=None):
                ran.append((set(species), limit.limit))
        monkeypatch.setattr(collector.CodexRecord, 'for_config', lambda config: SimpleNamespace(
            known=True, has=lambda s: s != 9))
        task = Task(wanted=({3}, set()))
        task.ran = ran
        return task

    def test_a_done_species_is_read_once_more(self, task):
        record = task.kibo_catch_record()
        for species, count, sure in ((1, 5, False), (2, 5, True), (3, 4, False), (4, 5, False), (5, 0, False)):
            record.set(species, count, sure=sure)
        record.save()
        # 4 is not collected, 6 was never read, the codex does not have 9
        task.collect_counts_read({1, 2, 3, 5, 6, 9})
        assert task.ran == [({6}, 1800), ({1}, collector.CODEX_CHECK_SECONDS)]

    def test_the_chosen_map_first(self, task):
        """The pages of species that live on other maps only do not take the time of the hunt"""
        city, valley = min(area_species('city')), min(area_species('valley') - area_species('city'))
        task.config.KiboCollect.Area = 'city'
        task.collect_counts_read({city, valley})
        assert task.ran == [({city}, 1800)]
        # The others after it, for the progress on the dashboard
        task.run()
        assert task.runs and task.ran[-1] == (collect_species('explore'), collector.CODEX_CHECK_SECONDS)

    def test_nothing_left_is_checked_before_the_rest(self, task):
        """All that is done rests on numbers no codex page confirmed"""
        record = task.kibo_catch_record()
        species = sorted(collect_species('explore'))
        for ident in species:
            record.set(ident, 5, sure=ident != species[0])
        record.save()

        def read(wanted, limit=None):
            task.ran.append((set(wanted), limit.limit))
            task.wanted = ({species[0]}, set())
            return len(wanted)
        task.collect_counts_read, task.codex_stars_read, task.wanted = lambda species: None, read, (set(), set())
        task.run()
        assert task.ran == [({species[0]}, 1800)] and [wanted for wanted, _ in task.runs] == [{species[0]}]

    def test_the_numbers_of_the_locks_are_read_after_the_run(self, task):
        def collect(species, **kwargs):
            task._farm_full |= {5, 9}
        task.collect_counts_read, task.kibo_collect = lambda species: None, collect
        task.run()
        assert task.ran[0] == ({5}, 120) and not task._farm_full

    def test_a_region_the_panel_counts_higher(self, task, monkeypatch, tmp_path):
        """A kibo hatched without a note: its page is read, once more after the whole codex if that was older"""
        species = regional_explore_kibos(region_id=LAKE)
        record = task.kibo_catch_record()
        for ident in species:
            record.set(ident, 0)
        record.save()
        pages, codex = {species[1]: 1}, SimpleNamespace(known=True, time=50., has=lambda s: s not in new)
        new = {species[2]}

        def read(wanted, limit=None):
            task.ran.append(set(wanted))
            record = task.kibo_catch_record()
            for ident in wanted:
                record.set(ident, pages.get(ident, 0), sure=True)
            record.save()
            return len(wanted)

        def read_all():
            task.ran.append('codex')
            new.clear()
        task.codex_stars_read, task.codex_read = read, read_all
        monkeypatch.setattr(collector.CodexRecord, 'for_config', lambda config: codex)
        monkeypatch.setattr(collector, 'ConfigFile', lambda config, name: ConfigFile('t', name, folder=str(tmp_path)))
        store = _Store({LAKE: (1, len(species))})
        monkeypatch.setattr(collector.ExplorePanelStore, 'for_config', lambda config: store)

        # Of a map not chosen: not before the hunt
        task.config.KiboCollect.Area = 'valley'
        task.collect_panel_check(SimpleNamespace(reached=lambda: False))
        assert task.ran == []
        task.config.KiboCollect.Area = 'city'
        # Pages that could not be read explain nothing: the next run looks again
        task.codex_stars_read = lambda wanted, limit=None: 0
        task.collect_panel_check(SimpleNamespace(reached=lambda: False))
        task.codex_stars_read = read

        def check():
            task.ran.clear()
            task.collect_panel_check(SimpleNamespace(reached=lambda: False))
            return task.ran
        assert check() == [set(species) - {species[2]}] and check() == []
        # The next one is new in the codex
        store.counts[LAKE], pages[species[2]] = (2, len(species)), 1
        assert check() == [set(species) - {species[1], species[2]}, 'codex', {species[2]}] and check() == []
        # Not explained by any page: looked at once
        store.counts[LAKE], codex.time = (3, len(species)), 200.
        assert check() == [set(species) - {species[1], species[2]}] and check() == []
        # A file of 0.4.35 has two numbers: written after all the pages were read
        file = ConfigFile('t', 'kibo_collect_panel', folder=str(tmp_path))
        file.save({'regions': {region: seen[:2] for region, seen in file.load()['regions'].items()}})
        assert file.load()['regions'] and check() == []
        # One page that can never be read is no reason to read the others in every run
        store.counts[LAKE] = (4, len(species))
        task.codex_stars_read = lambda wanted, limit=None: read(wanted) - 1
        assert [bool(check()) for _ in range(collector.PANEL_TRIES + 2)] == [True] * collector.PANEL_TRIES + [False] * 2


class TestNests:
    @pytest.fixture
    def task(self, monkeypatch, tmp_path):
        """燃喵 was never star-linked, an egg of 弗利斯城邦 can hatch it"""
        monkeypatch.setattr(collector.RouteRecord, 'for_config', lambda config: RouteRecord(
            ConfigFile('t', 'route', folder=str(tmp_path))))

        class Task(_Task):
            nests = {}
            visited = ()
            walks = True

            def kibo_goto(self, plane, position, threshold=None, height=None, allow_teleport=True):
                assert not allow_teleport
                self.visited += (position,)
                self.minimap.position = position
                return self.walks

            def gather_stop(self, stop):
                return self.nests.get(stop.object_id, 'skip')

            def world_teleports_load(self):
                pass

            def world_teleports_save(self, record):
                pass

            def map_level_get(self, plane):
                return 2

            def gather_eggs(self, planes, record, deadline, guide=False):
                self.gathered = planes
                for nest in record.filter(reborn_egg_targets(planes[0])):
                    record.done(nest)
                record.save()
                return 7
        task = Task(wanted=({500214}, set()))
        task.minimap = SimpleNamespace(plane=CITY, position=None)
        task.config.KiboCollect.WildEggs = True
        task.config.KiboCollect.Area = 'city'
        return task

    def test_maps(self, task):
        assert task.nest_planes({500214}) == [CITY]
        # 炎豹 is in no egg. 燃喵 is in a rare one of 新芽山谷, that is no reason to go there
        assert task.nest_planes({500215}) == [] and 0 < nest_hatch_chances(VALLEY)[500214] < collector.NEST_CHANCE
        task.config.KiboCollect.Area = 'valley'
        assert task.nest_planes({500214}) == []
        task.config.KiboCollect.Area, task.config.KiboCollect.WildEggs = 'city', False
        assert task.nest_planes({500214}) == []

    def test_close_to_a_stop(self, task):
        nests = reborn_egg_targets(CITY)
        # Two nests of 丰饶谷地, 60 m apart at most, and the others far from there
        first = nests[0]
        near = sorted((n for n in nests if math.dist(n.position, first.position) <= collector.NEST_NEAR_M),
                      key=lambda n: math.dist(n.position, first.position))
        task.minimap.position = first.position
        task.nests = {first.object_id: 'done'}
        task.collect_stop_left(SimpleNamespace(plane=CITY))
        assert task.visited == tuple(n.position for n in near) and task.nest_eggs == 1
        # Looked at once until they are filled anew
        task.collect_stop_left(SimpleNamespace(plane=CITY))
        assert len(task.visited) == len(near)
        # No walk there from the stop: nothing written, the round after the last stop gets there by teleport
        task.walks, task.minimap.position, task.visited = False, nests[10].position, ()
        task.collect_stop_left(SimpleNamespace(plane=CITY))
        assert nests[10].position in task.visited and nests[10] in task.nests_open([CITY])
        assert nests[10].key not in collector.RouteRecord.for_config('t').entries
        # Once a run is enough
        task.minimap.position, task.visited = nests[10].position, ()
        task.collect_stop_left(SimpleNamespace(plane=CITY))
        assert task.visited == ()

    def test_not_taken(self, task):
        """She stood at it and did not get the egg: tried again later, as in Gather"""
        nest = reborn_egg_targets(CITY)[0]
        task.nests = {nest.object_id: 'failed'}
        assert task.nest_visit(nest) == 'failed'
        assert collector.RouteRecord.for_config('t').entries[nest.key]['status'] == 'failed'

    def test_after_the_last_stop(self, task):
        task.run()
        assert task.runs and task.gathered == [CITY] and task.calls[0] == 'Home'
        assert task.delays == [{'minute': collector.NEXT_RUN, 'server_update': True}]

    def test_only_nests_left(self, task):
        """燃喵 can not be caught now: the nests are looked at, then the next day looks again"""
        task.blocked = {500214: 'boss'}
        task.run()
        assert task.runs[0][0] == set() and task.gathered == [CITY] and task.delays == [{'server_update': True}]
        task.gathered = None
        task.run()
        assert len(task.runs) == 1 and task.gathered is None and task.delays == [{'server_update': True}] * 2

    def test_box_full(self, task):
        task.kibo_collect = lambda species, **kwargs: setattr(task, 'kibo_box_full', True)
        task.gathered = None
        task.run()
        assert task.gathered is None and task.delays == [{'server_update': True}]


class TestSchedule:
    def test_done_stays_home(self):
        task = _Task()
        task.run()
        assert task.runs == [] and task.delays == [{'server_update': 'weekday1-04:00'}]

    def test_only_blocked_left(self):
        task = _Task(blocked={1: 'boss', 2: 'locked'}, wanted=({1, 2}, set()))
        task.run()
        # A region may open any day
        assert task.runs == [] and task.delays == [{'server_update': True}]

    def test_too_strong_ones_left(self):
        # The team may have grown by tomorrow
        task = _Task(blocked={1: 'boss', 2: 'level'}, wanted=({1, 2}, set()))
        task.run()
        assert task.runs == [] and task.delays == [{'server_update': True}]

    def test_level_of_the_map_read_in_the_run(self):
        # By the lowest level it looked possible: not every 45 minutes again
        task = _Task(wanted=({3}, set()))
        task.kibo_collect = lambda species, **kwargs: task.blocked.update({3: 'level'})
        task.run()
        assert task.delays == [{'server_update': True}]

    def test_every_stop_closed_for_the_day(self):
        task = _Task(wanted=({3}, set()))
        task.kibo_collect = lambda species, **kwargs: setattr(task, 'collect_closed', True)
        task.run()
        assert task.delays == [{'server_update': True}]

    def test_closed_for_the_day_and_nests_left(self, monkeypatch):
        """Nests need no stop: they go on with the next slice"""
        monkeypatch.setattr(collector, 'turn_delay', lambda config, more: config.task_delay(more=more))
        task = _Task()
        task.kibo_collect_deadline = 1.
        task.collect_schedule(rest=True, nests_left=True)
        task.collect_schedule(rest=True)
        assert task.delays == [{'more': True}, {'server_update': True}]

    def test_run(self):
        task = _Task(blocked={1: 'boss'}, wanted=({1, 3}, {4}))
        task.run()
        (species, kwargs), = task.runs
        assert species == {3, 4} and kwargs['goal'] == 5 and kwargs['reserve'] == 20
        assert task.delays == [{'minute': collector.NEXT_RUN, 'server_update': True}] and task.calls == []

    def test_time_up(self, monkeypatch):
        # Stops are left: due again, the others have their turn first
        task = _Task(wanted=({3}, set()))
        task.kibo_collect = lambda species, **kwargs: setattr(task.kibo_collect_deadline, 'limit', 0)
        task.run()
        (delay,), = [d.items() for d in task.delays]
        assert delay[0] == 'target' and (delay[1] - getnow()).total_seconds() <= 0

    def test_no_card(self):
        task = _Task()
        task.kibo_no_card = True
        task.collect_schedule()
        assert task.calls == ['HomeProduce'] and task.delays == [{'server_update': True}]

    def test_box_full(self):
        task = _Task()
        task.kibo_box_full = True
        task.collect_schedule()
        assert task.calls == ['KiboBox'] and task.delays == [{'server_update': True}]


def test_changed_settings_make_it_due(tmp_path, monkeypatch):
    """Nothing left on the chosen map: the task rests until Monday, not after the player chose another one"""
    settings = {'Scope': 'all', 'Goal': 5, 'Area': 'city', 'Enable': True, 'TimeLimit': 30, 'WildEggs': False}
    monkeypatch.setattr(collector, 'ConfigFile', lambda config, name: ConfigFile('t', name, folder=str(tmp_path)))
    config = SimpleNamespace(cross_get=lambda task, group, arg, default=None: settings[arg])
    assert collector.collect_settings_changed(config) is False
    task = _Task()
    task.config.KiboCollect = SimpleNamespace(**settings)
    task.config.is_template_config = False
    task.run()
    assert collector.collect_settings_changed(config) is False
    settings['Area'] = 'all'
    assert [collector.collect_settings_changed(config) for _ in range(3)] == [True, False, False]
    settings.update(Area='valley', Enable=False)
    assert collector.collect_settings_changed(config) is False


def test_changed_settings_after_a_wait(tmp_path, monkeypatch):
    """The scheduler releases the config before it waits, the settings are read from the file again"""
    monkeypatch.setattr(collector, 'ConfigFile', lambda config, name: ConfigFile('t', name, folder=str(tmp_path)))
    name = f'test_collector_{uuid.uuid4().hex[:8]}'
    table = AlasioConfigTable(name)

    def write(group, **values):
        table.upsert_row(ConfigRow(task='KiboCollect', group=group, value=msgspec.msgpack.encode(values)),
                         conflicts=('task', 'group'), updates='value')

    try:
        write('Scheduler', Enable=True)
        write('KiboCollect', Area='city')
        config, called = Config(name, task='KiboCollect'), []
        monkeypatch.setattr(config, 'task_call', lambda task, force_call=True: called.append(task))
        ConfigFile('t', 'kibo_collect_settings', folder=str(tmp_path)).save(
            {key: getattr(config.KiboCollect, key) for key in KiboCollect.SETTINGS})
        scheduler = SimpleNamespace(config=config)
        for area, due in (('city', 0), ('valley', 1), ('valley', 1), ('city', 2)):
            write('KiboCollect', Area=area)
            config.release()
            Scheduler._collect_settings_changed(scheduler)
            assert called == ['KiboCollect'] * due
    finally:
        for suffix in ('', '-wal', '-shm'):
            file = os.path.join(str(env.PROJECT_ROOT), 'config', f'{name}.db{suffix}')
            if os.path.exists(file):
                os.remove(file)
