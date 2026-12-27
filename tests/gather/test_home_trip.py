"""A homestead that is short of something gets a trip for just that (tasks/gather/home_trip.py)"""
from types import SimpleNamespace

import msgspec
import pytest

from module.config.config_file import ConfigFile
from tasks.gather import gather, home_trip
from tasks.gather.gather import Gather
from tasks.gather.home_trip import TRIP_SECONDS, HomeTrips, item_planes
from tasks.gather.keywords import GatherItem
from tasks.home.base import HomeUI

COTTON, STONE = GatherItem.find('云棉'), GatherItem.find('尘石')
VALLEY, FRIS = 100000, 101000


class Limit:
    """10 minutes are up when the test says so"""
    seconds = None

    def __init__(self, config, seconds):
        Limit.seconds = seconds
        self.config = config

    def start(self):
        return self

    def part(self, seconds):
        return Limit(self.config, seconds)

    def reached(self):
        return self.config.over


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(home_trip, 'ConfigFile', lambda config, name: ConfigFile('apc', name, folder=str(tmp_path)))
    now = [1_800_000_000.]
    monkeypatch.setattr(home_trip, 'server_day', lambda: str(int(now[0] // 86400)))
    needs, settings = {}, {'HomeNeeds': 'all', 'Planes': ('MapPlane_100000',), 'Enable': True}
    monkeypatch.setattr(home_trip, 'load_needs', lambda name: dict(needs))
    monkeypatch.setattr(gather, 'load_needs', lambda name: dict(needs))
    return SimpleNamespace(
        config_name='apc', is_template_config=False, needs=needs, settings=settings, now=now, over=False, turn=None,
        cross_get=lambda task, group, arg, default=None: settings.get(arg, default),
        delays=(delays := []), task_delay=lambda **kwargs: delays.append(*kwargs),
        task_call=lambda task, force_call=True: None,
        Gather=SimpleNamespace(Targets=('GatherItem_5003',), Order='efficient', Planes=('MapPlane_100000',),
                               TimeLimit=30, EggTimeLimit=10))


@pytest.fixture
def main(config, monkeypatch):
    """`brings`: what a map gives of an item, `trips`: (item, map) of each trip"""
    monkeypatch.setattr(gather, 'home_coin_guide', lambda config: False)
    monkeypatch.setattr(gather, 'TurnLimit', Limit)
    monkeypatch.setattr(gather, 'time_up', lambda limit: limit.reached())
    record = SimpleNamespace(filter=lambda targets: targets)
    monkeypatch.setattr(gather.RouteRecord, 'for_config', classmethod(lambda cls, name: record))
    out = Gather.__new__(Gather)
    out.config = config
    out.world_teleports_load = lambda: {}
    out.world_teleports_save = lambda teleports: None
    out.ui_goto_main = lambda: None
    out.trips, out.brings = [], {}

    def gather_targets(plane, targets, record, deadline, enough=None, label=''):
        out.trips.append((label, plane))
        if label:
            item = GatherItem.find(label)
            amount = out.brings.get((item, plane), 0)
            out.gather_amounts[item] = out.gather_amounts.get(item, 0) + amount
            return SimpleNamespace(done=min(amount, 5), aborted=None)

    out.gather_targets = gather_targets
    return out


def test_the_maps_of_an_item():
    assert item_planes(COTTON) == [FRIS] and item_planes(STONE) == [VALLEY, FRIS]


def test_the_homestead_calls_only_for_what_a_trip_fetches(config):
    calls = []
    home = HomeUI.__new__(HomeUI)
    home.config = config
    config.task_call = lambda task, force_call=True: calls.append((task, force_call))

    def short(*items):
        config.needs.clear()
        config.needs.update(dict.fromkeys(items, 115))
        home.home_needs = {('common_item', item.item): 115 for item in items} or {('currency', 700): 5}
        home.home_needs_save('orders')
        calls_now = calls[:]
        calls.clear()
        return calls_now

    HomeTrips(config).general_done()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr('tasks.home.base.needs_save', lambda *args, **kwargs: None)
        # Nothing that lies in the field
        assert not short()
        assert short(COTTON) == [('Gather', False)]
        # Fetched, or there is no more of it: nobody goes again today
        HomeTrips(config).made(COTTON, 115, 115, 24, 90)
        assert not short(COTTON) and short(COTTON, STONE)
        # The player does not want it
        config.settings['HomeNeeds'] = 'off'
        assert not short(STONE)
        config.settings['HomeNeeds'] = 'all'
        config.now[0] += 86400
        assert short(COTTON)


@pytest.mark.parametrize('got, taken, left, again', [
    (40, 8, 30, True), (60, 8, 30, False), (40, 8, 7, False), (0, 0, 117, False)])
def test_a_second_trip(config, got, taken, left, again):
    config.needs[COTTON] = 115
    trips = HomeTrips(config)
    trips.made(COTTON, 115, got, taken, left)
    assert bool(trips.due()) is again
    # Never a third one
    trips.made(COTTON, 115, got, taken, left)
    assert not trips.due()


def test_the_general_trip_once_a_day(main, config):
    config.needs[COTTON] = 115
    main.brings[COTTON, FRIS] = 115
    trips = HomeTrips(config)
    # First what the homestead lacks, on a map the player did not choose, then what he chose
    main.run()
    assert main.trips == [('云棉', FRIS), ('', VALLEY)] and Limit.seconds == TRIP_SECONDS and trips.is_general_done
    # Called again, for something else: just that
    main.trips.clear()
    config.needs[STONE] = 30
    main.brings[STONE, VALLEY] = 30
    assert trips.ask()
    main.run()
    assert main.trips == [('尘石', VALLEY)] and not trips.is_asked and not trips.due()
    # Started by the player: what he chose
    main.trips.clear()
    main.run()
    assert main.trips == [('', VALLEY)]


@pytest.mark.parametrize('minutes, seconds', [(5, 150), (10, 300), (20, 600), (30, 600)])
def test_a_short_time_limit_is_shared(main, config, minutes, seconds):
    config.needs[COTTON] = 115
    config.Gather.TimeLimit = minutes
    main.run()
    assert main.trips == [('云棉', FRIS), ('', VALLEY)] and Limit.seconds == seconds


def test_switched_off(main, config):
    config.settings['HomeNeeds'] = 'off'
    config.needs[COTTON] = 115
    main.run()
    assert main.trips == [('', VALLEY)]


def test_only_the_chosen_maps(main, config, monkeypatch):
    # The default, and what a config without the value has
    said = []
    monkeypatch.setattr(home_trip.logger, 'info', said.append)
    del config.settings['HomeNeeds']
    config.needs.update({COTTON: 115, STONE: 30})
    trips = HomeTrips(config)
    assert trips.planes(COTTON) == [] and trips.planes(STONE) == [VALLEY]
    for _ in range(3):
        assert trips.ask() and list(trips.due()) == [STONE]
    # Once a day: the item, where it grows, the setting that fetches it
    line, = [text for text in said if '云棉' in text]
    assert '弗利斯城邦' in line and '有这种材料的地图都去' in line and not [text for text in said if '尘石' in text]
    main.run()
    assert main.trips == [('尘石', VALLEY), ('', VALLEY)]
    config.now[0] += 86400
    trips.ask()
    assert len([text for text in said if '云棉' in text]) == 2
    # Chosen, or allowed everywhere
    config.settings['Planes'] = ('MapPlane_100000', 'MapPlane_101000')
    assert trips.planes(COTTON) == [FRIS]
    config.settings.update(HomeNeeds='all', Planes=('MapPlane_100000',))
    assert trips.planes(COTTON) == [FRIS]


def test_a_config_without_the_value():
    from module.config.explore.explore_model import Gather as Settings
    assert msgspec.convert({}, Settings).HomeNeeds == 'chosen'
    assert msgspec.convert({'TimeLimit': 45}, Settings).HomeNeeds == 'chosen'


def test_the_time_is_up(main, config):
    # The second item was not looked for, it keeps its trip
    config.needs.update({COTTON: 115, STONE: 30})
    trips = HomeTrips(config)
    trips.general_done()
    trips.ask()
    inner = main.gather_targets

    def slow(*args, **kwargs):
        config.over = True
        return inner(*args, **kwargs)

    main.gather_targets = slow
    main.run()
    assert main.trips == [('云棉', FRIS)] and list(trips.due()) == [STONE]


def test_a_stop(main, config):
    # Ended by a stop of the scheduler: nothing counts as done, the next turn goes on
    config.needs[COTTON] = 115
    trips = HomeTrips(config)
    config.turn = SimpleNamespace(stop_requested=lambda: True)
    main.run()
    assert not trips.is_general_done and trips.due()
    trips.general_done()
    trips.ask()
    main.run()
    assert trips.is_asked and trips.due()


def test_over_the_reset(main, config):
    config.needs[COTTON] = 115
    trips = HomeTrips(config)
    trips.general_done()
    trips.ask()
    inner = main.gather_targets

    def late(*args, **kwargs):
        config.now[0] += 86400
        return inner(*args, **kwargs)

    main.gather_targets = late
    main.run()
    # Not only tomorrow: the general trip of the day that began meanwhile
    assert main.trips == [('云棉', FRIS)] and config.delays == ['target']
    # And that one over the next reset: the same
    main.run()
    assert main.trips[-1] == ('', VALLEY) and config.delays[-1] == 'target'
    assert not HomeTrips(config).is_general_done
    main.gather_targets = inner
    main.run()
    assert main.trips[-1] == ('', VALLEY) and config.delays[-1] == 'server_update'
    assert HomeTrips(config).is_general_done
