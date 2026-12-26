"""SpecialKibo.KeepRoom: the last places of 奇波小屋 are for special kibo, 珍迹 and the first catch of a species"""
import time
from types import SimpleNamespace

import numpy as np
import pytest

from module.config.config import Config
from module.config.config_file import ConfigFile
from module.main import Scheduler
from tasks.codex.keywords import EggHatch
from tasks.combat.boss_catch import BossCatchOutcome
from tasks.combat.boss_daily import BossDaily
from tasks.combat.world_fight import WorldFight
from tasks.home import hatch, home as home_module
from tasks.home.home import HomeHatchTask
from tasks.kibo import box_full, catch, collect, collector, farm, kibo
from tasks.kibo.box import KiboBox
from tasks.kibo.box_full import (
    BOX_FULL_DELAY, EXACT_DAYS, FILL_HOURS, NUMBER_ROOM, KiboBoxFull, kibo_box_free, kibo_box_is_full,
    kibo_box_room, kibo_room_kept, kibo_room_special, kibo_room_unknown)
from tasks.kibo.catch_record import KiboCatchRecord, first_catches
from tasks.kibo.farm import species_family
from tasks.kibo.keywords import KiboEgg, KiboSpecies
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.target import KiboSpotLog
from tasks.world.keywords import WorldBoss
from tests.conftest import MemoryFile
from tests.kibo.test_catch import _StubCatchUI, _StubTimer
from tests.kibo.test_collector import _Task
from tests.kibo.test_kibo import StubKibo, record_at

BUTTERFLY = KiboSpecies.find('小浮蝶')


@pytest.fixture
def houses(monkeypatch):
    """The count of 奇波盘点, an hour ago: 8 of 600 places free"""
    file = MemoryFile()
    file.save({'fill': {'time': int(time.time()) - 3600, 'occupied': 592, 'capacity': 600}})
    monkeypatch.setattr(box_full, 'ConfigFile', lambda config, name: file)
    return file


@pytest.fixture
def config():
    config = Config('template')
    config.override(SpecialKibo_KeepRoom=5)
    return config


@pytest.fixture
def kept(monkeypatch):
    for module in (box_full, catch, collect, collector, farm, hatch, kibo):
        monkeypatch.setattr(module, 'kibo_room_kept', lambda config, least=0: True)


@pytest.fixture
def left(houses):
    """left(free): so many places are free by a count of a minute ago"""
    def count(free):
        houses.save({'fill': {'time': int(time.time()) - 60, 'occupied': 600 - free, 'capacity': 600}})
    return count


class TestCount:
    def test_what_came_in_since(self, houses, kibo_box_file, config):
        assert kibo_box_free(config) == 8 and not kibo_room_kept(config)
        KiboBoxFull(kibo_box_file).came_in(2)
        assert kibo_box_free(config) == 6 and not kibo_room_kept(config)
        KiboBoxFull(kibo_box_file).came_in()
        assert kibo_box_free(config) == 5 and kibo_room_kept(config)
        # The next count has them in it
        houses.save({'fill': {'time': int(time.time()) + 1, 'occupied': 580, 'capacity': 600}})
        assert kibo_box_free(config, now=time.time() + 2) == 20
        KiboBoxFull(kibo_box_file).came_in(40)
        assert kibo_box_free(config, now=time.time() + 2) == 20

    def test_a_full_house(self, houses, kibo_box_file, config):
        """The toast knows better than the count"""
        KiboBoxFull(kibo_box_file).add()
        assert kibo_box_free(config) == 0 and kibo_room_kept(config)

    @pytest.mark.parametrize('data', [{}, {'houses': {}}, {'fill': {}}])
    def test_not_counted(self, houses, config, data):
        houses.save(data)
        assert kibo_box_free(config) is None and not kibo_room_kept(config)

    @pytest.mark.parametrize('hours, known', [(FILL_HOURS - 1, True), (FILL_HOURS + 1, False), (-1, False)])
    def test_an_old_count(self, houses, config, hours, known):
        houses.save({'fill': {'time': int(time.time() - hours * 3600), 'occupied': 600, 'capacity': 600}})
        assert kibo_room_kept(config) == known

    def test_nothing_is_kept(self, houses, config):
        houses.save({'fill': {'time': int(time.time()) - 60, 'occupied': 600, 'capacity': 600}})
        config.override(SpecialKibo_KeepRoom=0)
        assert not kibo_room_kept(config)

    @pytest.mark.parametrize('keep, free, numbers, others', [
        (5, 21, False, False), (5, 20, True, False), (5, 5, True, True), (30, 28, True, True), (0, 3, False, False)])
    def test_the_numbers_end_before(self, houses, config, keep, free, numbers, others):
        config.override(SpecialKibo_KeepRoom=keep)
        houses.save({'fill': {'time': int(time.time()) - 3600, 'occupied': 600 - free, 'capacity': 600}})
        assert (kibo_room_kept(config, NUMBER_ROOM), kibo_room_kept(config)) == (numbers, others)

    @pytest.mark.parametrize('keep, free, kept_now, special', [
        (5, 6, False, False), (5, 5, True, False), (5, 2, True, False), (5, 1, True, True), (5, 0, True, True),
        (1, 2, False, False), (1, 1, True, True), (0, 1, False, False), (0, 0, False, False)])
    def test_the_last_one(self, left, config, keep, free, kept_now, special):
        """Live 12-26: first catches took all five, seven minutes later nobody could catch a special kibo"""
        config.override(SpecialKibo_KeepRoom=keep)
        left(free)
        assert (kibo_room_kept(config), kibo_room_special(config)) == (kept_now, special)
        # Full for an ordinary one, not for a special one
        assert (kibo_box_is_full(config, ordinary=True), kibo_box_is_full(config)) == (special, False)

    def test_the_last_one_not_counted(self, houses, config):
        houses.save({})
        assert not kibo_room_special(config) and not kibo_box_is_full(config, ordinary=True)

    def test_the_times_do_not_pile_up(self, kibo_box_file):
        now = time.time()
        KiboBoxFull(kibo_box_file).came_in(3, now=now - FILL_HOURS * 3600 - 1)
        KiboBoxFull(kibo_box_file).came_in(now=now)
        assert KiboBoxFull(kibo_box_file).came == [int(now)]

    def test_first_catches(self, monkeypatch):
        record = KiboCatchRecord(MemoryFile())
        record.counts = {1: 0, 2: 3}
        monkeypatch.setattr(KiboCatchRecord, 'for_config', classmethod(lambda cls, config: record))
        codex = SimpleNamespace(known=True, has=lambda s: s != 4)
        monkeypatch.setattr('tasks.codex.record.CodexRecord.for_config', lambda config: codex)
        # 3 is in the codex and was never read: nothing tells that it would be the first
        assert first_catches(None, {1, 2, 3, 4}) == {1, 4}
        codex.known = False
        assert first_catches(None, {1, 2, 3, 4}) == {1}


class TestCountedAnew:
    """The player may have made room since the count of 奇波盘点"""

    @pytest.fixture
    def look(self, monkeypatch, houses, config):
        ui = SimpleNamespace(config=config, device=None, pages=[], free=20, ui_ensure=lambda page: None)
        ui.ui_goto_main = lambda: ui.pages.append('main')

        def count(box):
            if ui.free is not None:
                houses.save({'fill': {'time': int(time.time()), 'occupied': 600 - ui.free, 'capacity': 600}})
            return ui.free

        monkeypatch.setattr(KiboBox, '__init__', lambda self, config, device=None: None)
        def least(box, enough):
            ui.least.append(enough)
            return ui.free // 30 * 30 if (ui.free or 0) // 30 * 30 >= enough else None

        ui.least = []
        monkeypatch.setattr(KiboBox, 'box_count', count)
        monkeypatch.setattr(KiboBox, 'box_free_least', least)
        monkeypatch.setattr(KiboBox, 'box_free_look', lambda self: ui.free > 0)
        self.filled(houses, hours=3, free=4)
        return ui

    @staticmethod
    def filled(houses, hours, free):
        houses.save({'fill': {'time': int(time.time() - hours * 3600), 'occupied': 600 - free, 'capacity': 600}})

    def test_room_was_made(self, look, config):
        assert kibo_room_kept(config)
        # A run that may use the last places does not look
        assert kibo_box_room(look) and not look.pages
        assert kibo_box_room(look, kept=True) and look.pages == ['main']
        assert kibo_box_free(config) == 20 and not kibo_room_kept(config)
        assert kibo_box_room(look, kept=True) and len(look.pages) == 1

    @pytest.mark.parametrize('hours', [None, FILL_HOURS + 1])
    def test_nobody_counted(self, look, houses, kibo_box_file, config, hours):
        """12-25 20:38, 奇波盘点 was off: nobody knew how many places were left, and nothing was kept"""
        houses.save({}) if hours is None else self.filled(houses, hours=hours, free=4)
        look.free = 4
        assert not kibo_room_kept(config) and kibo_room_unknown(config)
        # Not for a run that may use the last places
        assert kibo_box_room(look) and not look.pages
        assert kibo_box_room(look, kept=True) and look.pages == ['main']
        assert kibo_room_kept(config) and not kibo_room_unknown(config)

    def test_many_free_places_are_not_counted(self, look, houses, kibo_box_file, config):
        """JP 12-26: a count of all 20 houses before the eggs took 67-80 s, with places enough"""
        self.filled(houses, hours=FILL_HOURS + 1, free=140)
        before = houses.load()
        look.free = 130
        assert kibo_box_room(look, kept=True, least=NUMBER_ROOM) and look.least == [NUMBER_ROOM + 30]
        # So many or more: not written down as the count, and enough for every run
        assert houses.load() == before and kibo_box_free(config) == 120
        assert not kibo_room_unknown(config) and not kibo_room_kept(config, NUMBER_ROOM)
        assert kibo_box_room(look, kept=True, least=NUMBER_ROOM) and len(look.pages) == 1
        # What came in is taken off, until it tells nothing any more: then they are counted at once
        KiboBoxFull(kibo_box_file).came_in(99)
        assert kibo_box_free(config) == 21
        KiboBoxFull(kibo_box_file).came_in(1)
        assert kibo_box_free(config) is None and kibo_room_unknown(config)
        assert not kibo_room_kept(config, NUMBER_ROOM)
        look.free = 30
        assert kibo_box_room(look, kept=True, least=NUMBER_ROOM) and len(look.pages) == 2
        assert KiboBoxFull(kibo_box_file).least == {} and houses.load()['fill']['occupied'] == 570

    def test_one_long_run_after_an_early_end(self, look, houses, kibo_box_file, config):
        """Nobody counts in the middle of a run: at the last places it stops all the same, the next run counts"""
        self.filled(houses, hours=FILL_HOURS + 1, free=140)
        look.free = 60
        kibo_box_room(look, kept=True)
        stopped = []
        for _ in range(60):
            KiboBoxFull(kibo_box_file).came_in(1)
            stopped.append((kibo_room_kept(config), kibo_room_special(config)))
        assert stopped == [(False, False)] * 54 + [(True, False)] * 4 + [(True, True)] * 2
        look.free = 90
        assert kibo_box_room(look, kept=True) and len(look.pages) == 2 and not kibo_room_kept(config)

    def test_an_early_end_gets_old_too(self, look, houses, kibo_box_file, config):
        self.filled(houses, hours=FILL_HOURS + 1, free=140)
        look.free = 130
        kibo_box_room(look, kept=True)
        assert kibo_box_free(config, now=time.time() + FILL_HOURS * 3600 - 60) == 120
        assert kibo_box_free(config, now=time.time() + FILL_HOURS * 3600 + 60) is None
        # A whole count after it is the better one
        self.filled(houses, hours=-0.001, free=7)
        assert kibo_box_free(config, now=time.time() + 60) == 7

    @pytest.mark.parametrize('days, short', [(None, False), (2, True), (EXACT_DAYS + 1, False)])
    def test_the_dashboard_gets_a_count_every_week(self, look, houses, config, days, short):
        houses.save({}) if days is None else self.filled(houses, hours=days * 24, free=140)
        look.free = 130
        assert kibo_box_room(look, kept=True) and bool(look.least) == short
        assert kibo_box_free(config) == (120 if short else 130)

    def test_the_most_a_player_keeps(self, look, houses, config):
        config.override(SpecialKibo_KeepRoom=60)
        self.filled(houses, hours=FILL_HOURS + 1, free=140)
        look.free = 70
        assert kibo_box_room(look, kept=True) and look.least == [90]
        assert kibo_box_free(config) == 70 and not kibo_room_kept(config)

    def test_the_way_fails_after_places_were_used_up(self, look, houses, kibo_box_file, config):
        """Counted at once, but not at every task"""
        self.filled(houses, hours=FILL_HOURS + 1, free=140)
        look.free = 60
        kibo_box_room(look, kept=True)
        KiboBoxFull(kibo_box_file).came_in(50)
        look.free = None
        for _ in range(3):
            assert kibo_box_room(look, kept=True)
        assert len(look.pages) == 2

    def test_nobody_has_to_count(self, houses, kibo_box_file, config):
        houses.save({})
        config.override(SpecialKibo_KeepRoom=0)
        assert not kibo_room_unknown(config)
        # Full by a toast, or a throw is to tell
        config.override(SpecialKibo_KeepRoom=5)
        record = KiboBoxFull(kibo_box_file)
        record.add(now=time.time() - 86400)
        assert not kibo_room_unknown(config)

    def test_nobody_counted_and_the_look_fails(self, look, houses, config):
        houses.save({})
        look.free = None
        for _ in range(3):
            assert kibo_box_room(look, kept=True)
        # Not at every task
        assert len(look.pages) == 1

    def test_a_page_that_does_not_open(self, look, houses, config):
        """One run ends in that error, not each of them"""
        houses.save({})

        def ensure(page):
            raise RuntimeError(page)

        look.ui_ensure = ensure
        with pytest.raises(RuntimeError):
            kibo_box_room(look, kept=True)
        assert kibo_box_room(look, kept=True)

    def test_a_fresh_count(self, look, houses, config):
        self.filled(houses, hours=1, free=4)
        assert kibo_box_room(look, kept=True) and not look.pages and kibo_room_kept(config)

    def test_a_count_that_fails(self, look, config, kibo_box_file):
        look.free = None
        for _ in range(3):
            assert kibo_box_room(look, kept=True) and kibo_box_free(config) == 4
        assert len(look.pages) == 1
        record = KiboBoxFull(kibo_box_file)
        record.looked -= BOX_FULL_DELAY * 60
        record.save()
        assert kibo_box_room(look, kept=True) and len(look.pages) == 2

    def test_a_full_one(self, look, config, kibo_box_file):
        look.free = 0
        assert not kibo_box_room(look, kept=True) and KiboBoxFull(kibo_box_file).full
        assert not kibo_box_room(look, kept=True) and len(look.pages) == 1

    def test_a_full_one_with_room_again(self, look, houses, config, kibo_box_file):
        """Known by a toast, the count is of an hour ago: the look writes a new one"""
        self.filled(houses, hours=1, free=0)
        record = KiboBoxFull(kibo_box_file)
        record.add(now=time.time() - 3600)
        assert kibo_room_kept(config)
        assert kibo_box_room(look, kept=True) and look.pages == ['main']
        assert not KiboBoxFull(kibo_box_file).full and not kibo_room_kept(config)

    def test_a_throw_is_to_prove_it(self, look, config, kibo_box_file):
        """The count may be wrong each time: then nothing is kept for one throw"""
        look.free = 0
        rooms = []
        for _ in range(3):
            record = KiboBoxFull(kibo_box_file)
            record.told -= BOX_FULL_DELAY * 60
            record.save()
            assert kibo_room_kept(config)
            rooms.append(kibo_box_room(look, kept=True))
        assert rooms == [False, False, True] and not kibo_room_kept(config)

    @pytest.mark.parametrize('kept_now, unknown, full, looks', [
        (True, False, False, 1), (True, False, True, 1), (False, False, False, 0), (False, True, False, 1)])
    def test_before_the_hatcheries(self, monkeypatch, config, kibo_box_file, kept_now, unknown, full, looks):
        asked = []
        monkeypatch.setattr(home_module, 'kibo_room_unknown', lambda config: unknown)
        monkeypatch.setattr(home_module, 'kibo_room_kept', lambda config, least: kept_now)
        monkeypatch.setattr(home_module, 'kibo_box_room', lambda ui, kept, least: asked.append(kept))
        monkeypatch.setattr(home_module, 'chore_delay', lambda *args: None)
        if full:
            KiboBoxFull(kibo_box_file).add()
        home = HomeHatchTask.__new__(HomeHatchTask)
        home.config, home.hatch, home.hatch_cards_out = config, lambda: 0, False
        home.loop_begin, home.loop_end = lambda: None, lambda task: None
        home.run()
        assert asked == [True] * looks


class TestCatch:
    @pytest.fixture(autouse=True)
    def timers(self, monkeypatch):
        monkeypatch.setattr(catch, 'Timer', _StubTimer)

    @staticmethod
    def ui(progress):
        return _StubCatchUI(aim_rate=100., card_counts=(23, 22), locked_seq=[False] * 60, progress=progress)

    @pytest.mark.parametrize('progress, extra, result', [
        # The run ends as with a full house
        (3, {}, 'box_full'),
        # One that goes for the species that have none looks on
        (3, {'goal': 5}, 'full'),
        (0, {}, 'caught'), (0, {'goal': 1}, 'caught'),
        # Nothing on the panel: as without the setting
        (None, {}, 'caught'),
        # A special kibo
        (3, {'keep_room': False}, 'caught')])
    def test_only_a_first_one(self, kept, kibo_box_file, progress, extra, result):
        ui = self.ui(progress)
        assert ui.catch(card='blue', reserve=5, throws=1, **extra) == result
        record = KiboBoxFull(kibo_box_file)
        # That is no sign of a full house, and what was caught is counted
        assert not record.full and len(record.came) == (result == 'caught')

    @pytest.mark.parametrize('free, keep, extra, result', [
        (1, 5, {}, 'box_full'), (1, 5, {'goal': 1}, 'box_full'), (1, 5, {'boss': True}, 'box_full'),
        (2, 5, {}, 'caught'), (1, 0, {}, 'caught'),
        # A special kibo
        (1, 5, {'keep_room': False}, 'caught')])
    def test_the_last_place(self, left, kibo_box_file, config, free, keep, extra, result):
        left(free)
        config.override(SpecialKibo_KeepRoom=keep)
        ui = self.ui(0)
        ui.config = config
        assert ui.catch(card='blue', reserve=5, throws=1, **extra) == result
        record = KiboBoxFull(kibo_box_file)
        # No sign of a full house: that would send the special ones away too
        assert not record.full and len(record.came) == len(ui.throws_log) == (result == 'caught')

    def test_as_before_with_room(self, monkeypatch):
        monkeypatch.setattr(catch, 'kibo_room_kept', lambda config: False)
        assert self.ui(3).catch(card='blue', reserve=5, throws=1) == 'caught'


class TestTasks:
    @pytest.fixture
    def main(self, monkeypatch, kept, config):
        main = KiboCatch(config, device=SimpleNamespace(image=None))
        main.delays, main.ran = [], []
        for name in ('map_level_restore', 'ui_goto_main'):
            monkeypatch.setattr(main, name, lambda: None)
        monkeypatch.setattr(kibo, 'kibo_box_room', lambda ui, kept, least: kept)
        monkeypatch.setattr(main, 'kibo_farm_run', lambda: main.ran.append('farm'))
        monkeypatch.setattr(main, 'kibo_hunt', lambda need: main.ran.append('hunt') or 0)
        monkeypatch.setattr(main, '_kibo_post_run', lambda *args: None)
        monkeypatch.setattr(main, 'kibo_missing', lambda: 3)
        monkeypatch.setattr(config, 'task_delay', lambda **kwargs: main.delays.append(kwargs))
        return main

    @pytest.mark.parametrize('mode, action, wanted, ran', [
        ('farm', 'catch', set(), []), ('farm', 'catch', {BUTTERFLY.id}, ['farm']),
        # That one fights for drops
        ('farm', 'hunt', set(), ['farm']),
        ('codex', 'catch', set(), []), ('codex', 'catch', {BUTTERFLY.id}, ['hunt'])])
    def test_kibo_catch(self, monkeypatch, main, mode, action, wanted, ran):
        main.config.override(KiboCatch_Mode=mode, KiboCatch_FarmAction=action, KiboCatch_Species='any',
                             KiboCatch_FarmSpecies=f'KiboSpecies_{BUTTERFLY.id}', KiboCatch_CodexHunt=False)
        monkeypatch.setattr(kibo, 'first_catches', lambda config, species: set(species) & wanted)
        monkeypatch.setattr(main, 'kibo_codex_missing', lambda: wanted)
        main.run()
        assert main.ran == ran
        assert main.delays == ([] if ran else [{'minute': BOX_FULL_DELAY, 'server_update': True}])

    @pytest.mark.parametrize('mode, action, free, ran', [
        ('codex', 'catch', 2, ['hunt']), ('codex', 'catch', 1, []), ('farm', 'catch', 2, ['farm']),
        ('farm', 'catch', 1, []), ('planner', 'catch', 1, []),
        # That one fights for drops
        ('farm', 'hunt', 1, ['farm'])])
    def test_the_last_place(self, monkeypatch, main, left, mode, action, free, ran):
        """Also not for a first catch"""
        left(free)
        main.config.override(KiboCatch_Mode=mode, KiboCatch_FarmAction=action, KiboCatch_Species='any',
                             KiboCatch_FarmSpecies=f'KiboSpecies_{BUTTERFLY.id}', KiboCatch_CodexHunt=False)
        monkeypatch.setattr(kibo, 'first_catches', lambda config, species: set(species))
        monkeypatch.setattr(main, 'kibo_codex_missing', lambda: {BUTTERFLY.id})
        monkeypatch.setattr(kibo, 'load_planner_catch_queue', lambda config: [
            {'species': BUTTERFLY.id, 'family': False, 'boss_id': 0, 'count': 1, 'method': 'auto'}])
        main.run()
        assert main.ran == ran
        assert main.delays == ([] if ran else [{'minute': BOX_FULL_DELAY, 'server_update': True}])

    @pytest.mark.parametrize('free, catches', [(1, 1), (2, 2)])
    def test_a_hunt_ends_at_the_last_place(self, tmp_path, left, free, catches):
        main = StubKibo(results=['caught'] * 2)
        main.config.override(SpecialKibo_KeepRoom=5)
        # Only first catches while the last places are kept
        main.kibo_codex_missing = lambda: set(KiboSpecies.instances)
        left(free)
        main.kibo_log = KiboSpotLog(ConfigFile('test', 'kibo', folder=str(tmp_path)))
        main.kibo_hunt(need=2, record=record_at(tmp_path))
        assert (main.catches, main.kibo_box_full) == (catches, catches == 1)

    @pytest.mark.parametrize('mode, ran', [('codex', []), ('farm', ['farm'])])
    def test_only_the_numbers_end(self, monkeypatch, main, mode, ran):
        # 20 places left: a species the player farms goes on until the last ones
        main.config.override(KiboCatch_Mode=mode, KiboCatch_FarmAction='catch', KiboCatch_Species='any',
                             KiboCatch_FarmSpecies=f'KiboSpecies_{BUTTERFLY.id}', KiboCatch_CodexHunt=False)
        monkeypatch.setattr(kibo, 'kibo_room_kept', lambda config, least=0: least >= 20)
        monkeypatch.setattr(kibo, 'first_catches', lambda config, species: set())
        monkeypatch.setattr(main, 'kibo_codex_missing', set)
        main.run()
        assert main.ran == ran

    def test_the_species_of_a_run(self, monkeypatch, main):
        main.config.override(KiboCatch_FarmSpecies=f'KiboSpecies_{BUTTERFLY.id}', KiboCatch_FarmFamily=True,
                             KiboCatch_FarmRotation=False)
        family = {s.id for s in species_family(BUTTERFLY)}
        assert len(family) > 1 and main.kibo_run_species('farm') == family
        boss = WorldBoss.instances[1001004]
        monkeypatch.setattr(kibo, 'load_planner_catch_queue', lambda config: [
            {'species': None, 'family': False, 'boss_id': boss.id}])
        assert main.kibo_run_species('planner') == {boss.pet}

    def test_a_queue_goes_on_with_what_is_new(self, monkeypatch, main):
        old, new = KiboSpecies.find('库库尔'), BUTTERFLY
        entry = {'method': 'auto', 'family': False, 'boss_id': 0, 'count': 2}
        monkeypatch.setattr(kibo, 'load_planner_catch_queue', lambda config: [
            {'species': s.id, **entry} for s in (old, new)])
        monkeypatch.setattr(kibo, 'first_catches', lambda config, species: set(species) & {new.id})
        monkeypatch.setattr(main, 'kibo_farm', lambda species, **kwargs: main.ran.append(species) or 0)
        main.config.override(KiboCatch_Mode='planner')
        main.run()
        assert main.ran == [new.id]

    @pytest.mark.parametrize('action, new, spots', [
        ('catch', True, 1), ('catch', False, 0), ('hunt', False, 2)])
    def test_a_family_with_one_that_is_new(self, monkeypatch, main, action, new, spots):
        family = species_family(BUTTERFLY)[:2]
        monkeypatch.setattr(farm, 'resolve_farm_spots', lambda *args, **kwargs: [
            farm.FarmSpot(key=f'camp:{s.id}', kind='wild', species=s, plane=100000, position=(0., 0.)) for s in family])
        monkeypatch.setattr(farm, 'first_catches', lambda config, species: {family[0].id} if new else set())
        planned = []

        def over(plan, *args):
            planned.append(1)
            raise InterruptedError

        monkeypatch.setattr(farm, 'log_plan', over)
        first_sweep = farm.FarmState.first_sweep
        monkeypatch.setattr(farm.FarmState, 'first_sweep', lambda self, spots_list, blocked: planned.extend(
            spots_list) or first_sweep(self, spots_list, blocked))
        try:
            assert main.kibo_farm(BUTTERFLY.id, action=action) == 0
        except InterruptedError:
            planned.pop()
        assert len(planned) == spots and main.kibo_box_full == (not spots)

    def test_the_next_of_a_queue(self, monkeypatch, main, left):
        """The entry before it took the last but one"""
        monkeypatch.setattr(farm, 'resolve_farm_spots', lambda *args, **kwargs: [farm.FarmSpot(
            key='camp:1', kind='wild', species=BUTTERFLY, plane=100000, position=(0., 0.))])
        monkeypatch.setattr(farm, 'first_catches', lambda config, species: set(species))
        monkeypatch.setattr(farm, 'log_plan', lambda *args: pytest.fail('on the way'))
        left(1)
        assert main.kibo_farm(BUTTERFLY.id) == 0 and main.kibo_box_full

    def test_a_hunt_plans_for_first_catches(self, monkeypatch, main):
        asked = []
        monkeypatch.setattr(main, 'kibo_codex_missing', lambda: {BUTTERFLY.id})
        monkeypatch.setattr(main, 'kibo_species', lambda: None)
        monkeypatch.setattr(main, 'kibo_trial_done', lambda: True)
        monkeypatch.setattr(main, 'kibo_map_level', lambda plane: 0)
        monkeypatch.setattr(main, 'kibo_plan_spots', lambda plane, species=None, **kwargs: asked.append(species) or [])
        record = SimpleNamespace(filter=lambda spots: spots)
        for first_only, species in ((False, None), (True, [BUTTERFLY])):
            asked.clear()
            main.kibo_first_only = first_only
            assert list(main.kibo_plans(record, 3)) == []
            assert asked == [species] * len(kibo.KIBO_PLANES)
        # Nothing is new: no spot at all, not any
        asked.clear()
        monkeypatch.setattr(main, 'kibo_codex_missing', set)
        assert list(main.kibo_plans(record, 3)) == [] and asked == []

    def test_kibo_collect_leaves_one(self, monkeypatch, houses, kibo_box_file):
        # Counted a minute ago: 2 of 600 places free, a first catch takes one of them
        houses.save({'fill': {'time': int(time.time()) - 60, 'occupied': 598, 'capacity': 600}})
        task = _Task(wanted=({3}, set()))
        task.config.SpecialKibo = SimpleNamespace(KeepRoom=5)
        assert kibo_room_kept(task.config) and not kibo_room_special(task.config)
        task.run()
        assert [species for species, _ in task.runs] == [{3}]
        KiboBoxFull(kibo_box_file).came_in()
        assert kibo_room_special(task.config)
        task.run()
        assert [species for species, _ in task.runs] == [{3}]
        assert task.delays[-1] == {'minute': BOX_FULL_DELAY, 'server_update': True}
        # The player keeps none
        task.config.SpecialKibo.KeepRoom = 0
        assert not kibo_room_special(task.config)
        # Not counted: the game tells when it is full
        task.config.SpecialKibo.KeepRoom = 5
        houses.save({})
        assert not kibo_room_special(task.config) and kibo_room_unknown(task.config)

    @pytest.mark.parametrize('goal', [1, 5])
    def test_kibo_collect_counts_first(self, monkeypatch, houses, goal):
        """Nobody counted: before the plan with a goal of more than one, before the way in any case"""
        houses.save({})
        asked = []

        def look(ui, kept=False):
            asked.append(kept)
            houses.save({'fill': {'time': int(time.time()), 'occupied': 596, 'capacity': 600}})
            return True

        monkeypatch.setattr(collector, 'kibo_box_room', look)
        task = _Task(wanted=({3}, set()))
        task.config.SpecialKibo = SimpleNamespace(KeepRoom=5)
        task.config.KiboCollect.Goal = goal
        task.run()
        assert asked == [True] and [kwargs['goal'] for _, kwargs in task.runs] == [1]

    @pytest.mark.parametrize('kept_now, goal', [(True, 1), (False, 5)])
    def test_kibo_collect(self, monkeypatch, kept_now, goal):
        monkeypatch.setattr(collector, 'kibo_room_kept', lambda config: kept_now)
        task = _Task(wanted=({3}, set()))
        task.config.KiboCollect.Goal = 5
        task.run()
        assert [kwargs['goal'] for _, kwargs in task.runs] == [goal]

    @pytest.mark.parametrize('known, catches', [(True, 1), (False, 5)])
    def test_a_boss_of_the_day(self, monkeypatch, config, known, catches):
        """Caught once: beaten for its drops, not weakened for a card"""
        monkeypatch.setattr('tasks.combat.boss_daily.kibo_room_kept', lambda config: known)
        main = BossDaily.__new__(BossDaily)
        main.config, goals = config, []
        main.kibo_follower_away = lambda: None
        main.boss_daily_should_catch = lambda boss, action, goal, record: goals.append(goal) or True
        main.farm_boss_spot = lambda *args: BossCatchOutcome(status='caught')
        main.boss_daily_fight_spot(SimpleNamespace(boss=WorldBoss.instances[1001004], detail=''), 'catch_then_kill', 5,
                                   None, 'boss', 5, 5)
        assert goals == [catches]


    @pytest.mark.parametrize('hours, looks', [(1, 0), (3, 1)])
    def test_kibo_collect_counts_anew(self, monkeypatch, houses, hours, looks):
        """A goal of one: near the last place the number has to be right, and what the player put in is not known"""
        houses.save({'fill': {'time': int(time.time() - hours * 3600), 'occupied': 597, 'capacity': 600}})
        counted = []
        monkeypatch.setattr(KiboBox, '__init__', lambda self, config, device=None: None)
        monkeypatch.setattr(KiboBox, 'box_free_least', lambda self, enough: None)
        monkeypatch.setattr(KiboBox, 'box_count', lambda self: counted.append(True) or 3)
        task = _Task(wanted=({3}, set()))
        task.config.SpecialKibo = SimpleNamespace(KeepRoom=5)
        task.config.KiboCollect.Goal = 1
        task.device, task.ui_ensure = None, lambda page: None
        task.run()
        assert len(counted) == looks and [species for species, _ in task.runs] == [{3}]

    @pytest.mark.parametrize('free, calls', [(2, ['catch']), (1, ['fight'])])
    def test_a_boss_at_the_last_place(self, left, config, free, calls):
        """Beaten for its drops, before it is weakened for a card"""
        left(free)
        boss, ran = WorldBoss.instances[1001004], []
        day = BossDaily.__new__(BossDaily)
        day.config = config
        day.kibo_follower_away = lambda: None
        day.boss_daily_should_catch = lambda *args: True
        day.farm_boss_spot = lambda *args: ran.append('catch') or BossCatchOutcome(status='caught')
        day.field_fight = lambda **kwargs: ran.append('fight') or 'win'
        day.field_boss_result = lambda result, boss: result
        day.boss_daily_fight_spot(SimpleNamespace(boss=boss, detail=''), 'catch_then_kill', 5, None, 'boss', 5, 5)
        assert ran == calls

    def test_a_boss_is_not_weakened_for_it(self, left, config):
        left(1)
        main = WorldFight.__new__(WorldFight)
        main.config = config
        main.field_must_leave = lambda boss=None: False
        main.field_fight = lambda **kwargs: pytest.fail('hit')
        assert main.boss_weaken_and_catch(WorldBoss.instances[1001004]).status == 'box_full'


class TestHatch:
    @pytest.fixture
    def home(self, monkeypatch, kept, config):
        home = HomeHatchTask.__new__(HomeHatchTask)
        home.config, home.device = config, SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8))
        home.title = '普通奇波蛋·火'
        monkeypatch.setattr(hatch, 'OCR_EGG_TITLE', SimpleNamespace(ocr_single_line=lambda image: home.title))
        return home

    def test_which_egg_is_taken(self, monkeypatch, home):
        eggs = {egg.id for egg in KiboEgg.find_all('普通奇波蛋·火')}
        new = set()
        monkeypatch.setattr(hatch, 'first_catches', lambda config, species: new)
        assert eggs and not home.hatch_room_for_egg()
        # One that can hatch a species never star-linked
        monkeypatch.setattr(hatch, 'egg_gains', lambda gains: dict.fromkeys(eggs, 1.))
        assert home.hatch_room_for_egg()
        # Not read: as without the setting
        monkeypatch.setattr(hatch, 'egg_gains', lambda gains: {})
        home.title = ''
        assert home.hatch_room_for_egg()

    @pytest.mark.parametrize('free, taken', [(2, True), (1, False)])
    def test_the_last_place(self, monkeypatch, home, left, free, taken):
        """Not for an egg of a new species either, and its name is not read"""
        left(free)
        eggs = {egg.id for egg in KiboEgg.find_all('普通奇波蛋·火')}
        monkeypatch.setattr(hatch, 'first_catches', lambda config, species: set())
        monkeypatch.setattr(hatch, 'egg_gains', lambda gains: dict.fromkeys(eggs, 1.))
        assert home.hatch_room_for_egg() == taken

    def test_with_room(self, monkeypatch, home):
        monkeypatch.setattr(hatch, 'kibo_room_kept', lambda config, least=0: False)
        assert home.hatch_room_for_egg()

    def test_which_eggs_are_wanted(self, monkeypatch, home):
        new, plan, other = KiboEgg.find_all('普通奇波蛋·火')[0].id, KiboEgg.find_all('普通奇波蛋·冰')[0].id, 1
        monkeypatch.setattr(hatch, 'first_catches', lambda config, species: set())
        monkeypatch.setattr(hatch, 'egg_gains', lambda gains: {new: .2})
        home._hatch_egg_priority = {plan: 1.}
        assert home.hatch_wanted() == {new, plan} and other not in home.hatch_wanted()
        # An egg of one species has no part in the gains of the random ones
        wolf = KiboEgg.find_all('小雪狼蛋')[0].id
        species = EggHatch.instances[wolf].species
        monkeypatch.setattr(hatch, 'first_catches', lambda config, all_species: set(species))
        assert wolf in home.hatch_wanted() and other not in home.hatch_wanted()
        monkeypatch.setattr(hatch, 'kibo_room_kept', lambda config, least=0: False)
        assert home.hatch_wanted() is None

    def test_a_hatched_one_is_counted(self, monkeypatch, home, kibo_box_file):
        monkeypatch.setattr(hatch, 'OCR_SHOWCASE_NAME', SimpleNamespace(ocr_single_line=lambda image: ''))
        assert home.hatch_showcase_note() is None
        assert len(KiboBoxFull(kibo_box_file).came) == 1


def test_the_player_is_told_once(monkeypatch, kibo_box_file):
    sent, kept_now, part = [], [False], [False]
    monkeypatch.setattr(box_full, 'kibo_room_kept', lambda config: kept_now[0])
    monkeypatch.setattr(box_full, 'kibo_box_seen_part', lambda config: part[0])
    main = Scheduler.__new__(Scheduler)
    main.config = None
    main.history = SimpleNamespace(tell=lambda key, send: sent.append(key) or True)
    for now in (False, True, True, False, True):
        kept_now[0] = now
        main._kibo_box_full('KiboCollect', None)
    # Again only after there was room
    assert sent == ['kibo_room_kept'] * 2
    # Few by a count that ended early: not before all houses are counted
    kept_now[0] = False
    main._kibo_box_full('KiboCollect', None)
    for part[0] in (True, False):
        kept_now[0] = True
        main._kibo_box_full('KiboCollect', None)
        assert len(sent) == 2 + (not part[0])
    # A full house has its own message
    sent.clear()
    KiboBoxFull(kibo_box_file).add()
    main.config = SimpleNamespace(task_call=lambda *args, **kwargs: None)
    monkeypatch.setattr('module.main.notify.notify_lang', lambda config: 'cn')
    main._kibo_box_full('KiboCollect', None)
    assert sent == ['kibo_box_full']
