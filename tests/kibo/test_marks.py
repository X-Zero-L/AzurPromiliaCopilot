"""Who carries a kibo and who works is forgotten before a task of APC gives one a place: every task that does"""
import time

import pytest

from module.config.config import Config
from module.config.config_file import ConfigFile
from tasks.home.home import Home
from tasks.home.ranch import RanchKibo
from tasks.kibo import box_record
from tasks.kibo.box_record import BoxKibo, BoxRecord, marks_drop
from tasks.kibo.keywords import KiboSpecies
from tasks.tool.team import TeamSet
from tasks.tool.team_guide import Owned
from tests.kiboduel.test_duel import Filling
from tests.sim import SimDevice

BUG, BIRD = KiboSpecies.find('小浮蝶').id, KiboSpecies.find('火花雀').id


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(box_record, 'ConfigFile', lambda config, name: ConfigFile(config, name, folder=str(tmp_path)))
    return tmp_path


@pytest.fixture
def config(folder):
    """A box with a 小浮蝶 and two 火花雀 looked at just now, one of them at work"""
    config = Config('template')
    record = BoxRecord.for_config(config)
    record.house_set(1, [BoxKibo(house=1, row=0, col=col, species_id=species, marked=int(time.time()), working=col == 2)
                         for col, species in enumerate((BUG, BIRD, BIRD))])
    record.save()
    return config


def marked(config):
    return [bool(kibo.marked) for kibo in BoxRecord.for_config(config).kibo]


@pytest.mark.parametrize('species, left', [
    (BIRD, [True, False, False]), ('小浮蝶', [False, True, True]), (0, [False] * 3), ('', [False] * 3),
    ('没有这种奇波', [False] * 3)])
def test_drop(config, species, left):
    marks_drop(config, species)
    assert marked(config) == left
    # One that worked still counts as working
    assert [kibo.working for kibo in BoxRecord.for_config(config).kibo] == [False, False, True]


def test_no_record(folder):
    marks_drop(Config('template'))
    assert not list(folder.iterdir())


def test_team(clock, config, monkeypatch):
    """Before the slot is touched, whatever becomes of the tap"""
    main = TeamSet(config, device=SimDevice(clock))
    monkeypatch.setattr(main, 'team_kibo_open', lambda slot: False)
    monkeypatch.setattr(main, 'team_keep_frame', lambda name: None)
    assert not main.team_kibo_put(1, Owned(1, 0, 0, '小浮蝶', 1))
    assert marked(config) == [False, True, True]


@pytest.mark.parametrize('change', [1, -1])
def test_homestead(clock, config, monkeypatch, change):
    home = Home(config, device=SimDevice(clock))
    pool = {'used': 12}
    home.device.on_click = lambda button: pool.update(used=pool['used'] + change)
    monkeypatch.setattr(home, 'labour_pool', lambda: (pool['used'], 32))
    monkeypatch.setattr(home, 'ranch_pool', lambda: (pool['used'], 30))
    left = [change < 0] * 3
    assert home.labour_tile_tap((0, 0), change, '浇水') and marked(config) == left
    marks = BoxRecord.for_config(config)
    for kibo in marks.kibo:
        kibo.marked = 1
    marks.save()
    ranch = RanchKibo(species=BIRD, box=1, tile=(400, 200))
    assert home.ranch_tap(ranch, change) and marked(config) == left


@pytest.mark.parametrize('level', [19, 20])
def test_duel(config, monkeypatch, level):
    """The deck is filled every other day, with raised kibo: they are no partners anyway"""
    main = Filling(empty=1, look=1.)
    card = main.duel_box_candidates()[0][1]
    main.duel_box_candidates = lambda: [(level, card)]
    monkeypatch.setattr(time, 'perf_counter', lambda: main.now)
    main.config = config
    assert main.duel_team_fill() and marked(config) == [level == 20] * 3
