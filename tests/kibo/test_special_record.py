"""
The place of a special kibo that was seen and not caught. Live 12-24: seen 23:08, the walk ended as stuck at 23:14, the
game was started again at 23:19, and nothing knew of it. It still stood there at 23:42.

Live 12-26 three stood within 90 m of each other. 04:07 a 星彩苗鸡 was left for a full house, the other two showed and
got no row. 05:39 she went back, met a 闪光猪古力 on the way, and the row of the 苗鸡 ended with that catch.
"""
import math
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from module.base.server_day import SERVER_TZ
from module.config.config import Config
from module.exception import GameStuckError, RequestHumanTakeover
from tasks.kibo import special, special_catch
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.marker import SpecialMarker
from tasks.kibo.special import BACK_SECONDS, FLASH, LEFT_SECONDS, OFF_COLOR, STAR_COLOR, SpecialSight, special_kind
from tasks.kibo.special_catch import SpecialKiboCatch, SpecialSeen
from tasks.kibo.special_record import (
    PLACE_EMPTY, PLACE_SECONDS, PLACE_TRIES, PLACE_WAIT, SpecialPlaces, is_other, place_end, species_told)
from tasks.map.resource.resource import distance
from tasks.map.world.world import World
from tests.kibo.test_special import Catcher, Device, tracker
from tests.kibo.test_special_approach import Place, on_the_minimap  # noqa: F401

VALLEY = 100000
# 蓝羽西格尼, the 星彩 elite of 12-26
ELITE_PLANE, ELITE, ELITE_PET = 101000, (19.61, 308.78), 500187
SPOT = (710., -128.)
# Where they were caught in the end, and the row of the first one
HEN, PIG, BIRD = '星彩苗鸡', '猪古力', '星彩黄羽阿尔比'
THREE = {HEN: (-89.6, -451.6), PIG: (-137.6, -423.), BIRD: (-119.5, -375.7)}
HEN_ROW = (-96.4, -453.4)
# Where she landed on the way back, and the place one marker told from there
LANDED = (-105.6, -435.)


class File:
    """ConfigFile in memory"""

    def __init__(self):
        self.data = None

    def exists(self):
        return self.data is not None

    def load(self):
        return self.data

    def save(self, data):
        self.data = data


@pytest.fixture
def file(monkeypatch):
    kept = File()
    monkeypatch.setattr(SpecialPlaces, 'for_config', classmethod(lambda cls, config: cls(kept)))
    monkeypatch.setattr(special, '_LEFT', [])
    return kept


@pytest.fixture
def config():
    return Config('template')


def write(file, now=None, tries=0, position=SPOT, name=''):
    places = SpecialPlaces(file)
    row = places.add(VALLEY, position, now=now, species=species_told(name), kind=special_kind(name) if name else '')
    row['tries'] = tries
    places.save(now=now)
    return row


class TestPlaces:
    def test_kept_over_a_restart(self, file):
        write(file, now=1000.)
        row = SpecialPlaces(file).due(now=1000. + PLACE_WAIT)
        assert (row['plane'], row['x'], row['z'], row['tries']) == (VALLEY, *SPOT, 0)
        # How long one stays nobody knows, a day at most counts
        assert SpecialPlaces(file).due(now=1000. + PLACE_SECONDS) is None

    @pytest.mark.parametrize('seen, end', [
        # 12-26: seen at 02:51 it is another one at 04:00, seen at 07:10 the day after
        ((26, 2, 51), (26, 4, 0)), ((26, 7, 10), (27, 4, 0)), ((26, 4, 0), (27, 4, 0))])
    def test_an_elite_until_the_reset(self, file, seen, end):
        day, hour, minute = seen
        seen = datetime(2026, 12, day, hour, minute, tzinfo=SERVER_TZ).timestamp()
        end = datetime(2026, 12, *end, tzinfo=SERVER_TZ).timestamp()
        places = SpecialPlaces(file)
        places.add(ELITE_PLANE, (19.3, 311.9), now=seen, species=ELITE_PET, kind=STAR_COLOR)
        places.save(now=seen)
        assert SpecialPlaces(file).due(now=end - 1) is not None
        assert SpecialPlaces(file).due(now=end) is None
        places.save(now=end)
        assert not SpecialPlaces(file).places

    @pytest.mark.parametrize('name, spot, hours', [
        # Another species beside it, one 15 m off, and no species told
        (PIG, (19.3, 311.9), 24), ('', (19.6, 324.), 24), ('', (19.3, 311.9), 21)])
    def test_what_is_an_elite(self, name, spot, hours):
        seen = datetime(2026, 12, 26, 7, 0, tzinfo=SERVER_TZ).timestamp()
        row = {'plane': ELITE_PLANE, 'x': spot[0], 'z': spot[1], 'species': species_told(name), 'kind': '',
               'seen': seen}
        assert place_end(row) == seen + hours * 3600

    def test_an_elite_does_not_walk_far(self, file):
        # A wild one 40 m from it is another one, a marker tells the place of the elite 12 m wrong
        places = SpecialPlaces(file)
        places.no_more(places.add(ELITE_PLANE, ELITE))
        assert places.add(ELITE_PLANE, (ELITE[0] + 40, ELITE[1]))['tries'] == 0 and len(places.places) == 2
        assert places.near(ELITE_PLANE, (ELITE[0], ELITE[1] - 12))[0]['tries'] == PLACE_TRIES

    def test_an_elite_tried_enough(self, file):
        now = datetime(2026, 12, 26, 7, 0, tzinfo=SERVER_TZ).timestamp()
        places = SpecialPlaces(file)
        row = places.add(ELITE_PLANE, ELITE, now=now)
        assert not places.is_elite_over(ELITE_PLANE, (19.3, 311.9), now=now)
        places.no_more(row)
        assert places.due(now=now + PLACE_WAIT) is None
        assert places.is_elite_over(ELITE_PLANE, (19.3, 311.9), now=now)
        assert not places.is_elite_over(ELITE_PLANE, (60., 311.9), now=now)
        assert not places.is_elite_over(ELITE_PLANE, (19.3, 311.9), now=now + 21 * 3600)

    def test_a_limited_number_of_tries(self, file):
        write(file, now=1000.)
        now, tries = 1000., 0
        while (row := (places := SpecialPlaces(file)).due(now=now)) is not None:
            places.count(row, now=now)
            places.save(now=now)
            assert SpecialPlaces(file).due(now=now + PLACE_WAIT - 1) is None
            now, tries = now + PLACE_WAIT, tries + 1
        assert tries == PLACE_TRIES

    @pytest.mark.parametrize('place, most', [
        ((ELITE_PLANE, ELITE), PLACE_TRIES * PLACE_EMPTY), ((VALLEY, SPOT), PLACE_TRIES)])
    def test_tries_that_told_nothing(self, file, place, most):
        """Three count as one at an elite, and they end before the reset all the same"""
        now = datetime(2026, 12, 26, 7, 0, tzinfo=SERVER_TZ).timestamp()
        places = SpecialPlaces(file)
        places.add(*place, now=now)
        places.save(now=now)
        tries = 0
        while (row := (places := SpecialPlaces(file)).due(now=now)) is not None:
            places.count(row, now=now)
            places.nothing_told(row)
            places.save(now=now)
            now, tries = now + PLACE_WAIT, tries + 1
        assert tries == most

    def test_rows_of_before(self, file):
        """A file of 0.4.48"""
        write(file, position=ELITE)
        for row in file.data['places']:
            row.pop('empty')
            row['plane'], row['tries'] = ELITE_PLANE, 1
        places = SpecialPlaces(file)
        row, = places.places
        places.nothing_told(row)
        assert (row['tries'], row['empty']) == (0, 1)

    def test_the_same_one_seen_again(self, file):
        # It walks: no new tries for it, its new place
        write(file, now=1000., tries=2)
        places = SpecialPlaces(file)
        assert places.add(VALLEY, (SPOT[0] + 40, SPOT[1]), now=1500.)['tries'] == 2 and len(places.places) == 1
        assert places.add(VALLEY, (SPOT[0] + 200, SPOT[1]), now=1500.)['tries'] == 0 and len(places.places) == 2
        # The day after it is another one
        assert places.add(VALLEY, (SPOT[0] + 40, SPOT[1]), now=1500. + PLACE_SECONDS)['tries'] == 0

    def test_its_height_stays(self, file):
        places = SpecialPlaces(file)
        assert places.add(VALLEY, SPOT)['y'] is None
        assert places.add(VALLEY, SPOT, y=304.86)['y'] == 304.9
        assert places.add(VALLEY, SPOT)['y'] == 304.9
        places.save()
        assert SpecialPlaces(file).places[0]['y'] == 304.9

    def test_out_of_reach_one_more_try(self, file):
        places = SpecialPlaces(file)
        row = places.add(VALLEY, SPOT)
        places.count(row, now=time.time() - PLACE_WAIT)
        places.last_try(row)
        assert places.due() is row
        places.count(row, now=time.time() - PLACE_WAIT)
        assert places.due() is None
        places.last_try(row)
        assert row['tries'] == PLACE_TRIES

    def test_a_place_belongs_to_the_one_that_stood_there(self, file):
        """The 闪光猪古力 stood 51 m from the place of the 星彩苗鸡"""
        write(file, now=1000., position=HEN_ROW, name=HEN)
        places = SpecialPlaces(file)
        pig = dict(species=species_told(PIG), kind=FLASH)
        assert 50 < math.dist(HEN_ROW, THREE[PIG]) < 52
        assert places.near(VALLEY, THREE[PIG]) and not places.near(VALLEY, THREE[PIG], **pig)
        row = places.add(VALLEY, THREE[PIG], now=1500., **pig)
        assert [r['species'] for r in places.places] == [species_told(HEN), species_told(PIG)] and row['tries'] == 0
        # Only its kind was read, or nothing: then the nearest one it may be
        assert not places.near(VALLEY, HEN_ROW, metres=20., kind=OFF_COLOR)
        assert places.add(VALLEY, (-100., -450.), now=1600.)['species'] == species_told(HEN)
        # One that is known to stand there too is another one
        assert places.add(VALLEY, (-110., -445.), now=1700., apart=[(VALLEY, -100., -450.), (VALLEY, *THREE[PIG])])[
            'species'] == 0 and len(places.places) == 3

    def test_files_of_before(self, file):
        """Rows without a name, as 0.4.41 wrote them"""
        file.data = {'places': [
            {'plane': VALLEY, 'x': -96.4, 'z': -453.4, 'y': 119.5, 'seen': 1000, 'tries': 1, 'tried': 1000}]}
        places = SpecialPlaces(file)
        row = places.due(now=1000. + PLACE_WAIT)
        assert (row['species'], row['kind'], row['y']) == (0, '', 119.5) and not is_other(row, 500057, FLASH)
        places.save(now=2000.)
        assert SpecialPlaces(file).places == [row]

    def test_which_one_it_is(self):
        assert KiboSpecies.instances[species_told('星彩黄羽阿尔比')].cn == '黄羽阿尔比'
        assert species_told('星彩の' + KiboSpecies.instances[species_told(PIG)].jp) == species_told(PIG)
        assert species_told('') == species_told('星彩菌鸡') == 0
        row = {'species': species_told(HEN), 'kind': STAR_COLOR}
        assert is_other(row, species_told(HEN), FLASH) and is_other(row, species_told(PIG), STAR_COLOR)
        assert not is_other(row, species_told(HEN)) and not is_other(row, 0, STAR_COLOR) and not is_other(row)

    def test_the_order_of_a_round(self, file):
        """First one that is known by its plate, then the nearest on this map, then the one seen last"""
        for n, (position, name) in enumerate([
                ((0., 500.), ''), ((0., 100.), ''), ((0., 900.), HEN), ((0., 300.), PIG)]):
            write(file, now=1000. + n, position=position, name=name)
        places = SpecialPlaces(file)
        places.places.append({**places.places[0], 'plane': 101000, 'seen': 1100})
        order, now = [], 2000.
        while (row := places.due(now=now, plane=VALLEY, position=(0., 0.))) is not None:
            order.append((row['plane'], row['z']))
            places.count(row, now=now)
        assert order == [(VALLEY, 300.), (VALLEY, 900.), (VALLEY, 100.), (VALLEY, 500.), (101000, 500.)]
        # Where she is unknown
        places = SpecialPlaces(file)
        assert places.due(now=now)['z'] == 300. and places.due(now=now, kinds={STAR_COLOR})['z'] == 900.
        assert places.due(now=now, kinds={OFF_COLOR})['z'] == 100. and places.due(now=now, kinds=set()) is None
        assert places.due(now=now, done=[(VALLEY, 0., 300.), (VALLEY, 0., 900.)])['z'] == 100.

    def test_place_unknown(self, file):
        assert SpecialPlaces(file).add(VALLEY, None) is None and SpecialPlaces(file).add(0, SPOT) is None

    def test_the_template_is_not_written(self, config):
        places = SpecialPlaces.for_config(config)
        assert places.readonly and not places.places


class TestGoBack:
    @pytest.fixture
    def world(self, config, monkeypatch):
        main = World(config, device=Device())
        main.__dict__['minimap'] = tracker()
        main.ran, main.does = [], lambda row: 'left'

        def back(self, row):
            main.ran.append((row['x'], row['z']))
            return main.does(row)

        monkeypatch.setattr(SpecialKiboCatch, 'special_back', back)
        monkeypatch.setattr(World.__mro__[1], 'teleport', lambda self, node: main.ran.append('teleport') or True,
                            raising=False)
        monkeypatch.setattr('tasks.kibo.box_full.kibo_box_room', lambda ui: main.room())
        monkeypatch.setattr('tasks.combat.boss_catch.mask_and_save_boss_screenshot', lambda image, prefix='': '')
        main.room, main.ui_goto_main = lambda: True, lambda: None
        return main

    # On a line, the first one farthest from her
    LINE = [(100., 100. + 100 * n) for n in (4, 3, 2, 1)]

    @pytest.fixture
    def line(self, file):
        for place in self.LINE:
            write(file, position=place)

    def test_once_per_task(self, file, world):
        write(file)
        world.special_go_back()
        world.special_go_back()
        assert world.ran == [SPOT]

    def test_all_places_on_the_way(self, line, world):
        """12-26: seven places waited, and each task went to one"""
        def there(row):
            world.minimap.position = row['x'], row['z']
            return 'caught'

        world.does = there
        world.special_go_back()
        assert world.ran == self.LINE[::-1]

    def test_a_name_first(self, file, line, world):
        write(file, position=(100., 900.), name=HEN)
        world.special_go_back()
        assert world.ran[0] == (100., 900.) and len(world.ran) == 5

    @pytest.mark.parametrize('seconds, places', [(120, 4), (187, 4), (310, 2), (1200, 1)])
    def test_the_rest_is_for_the_next_task(self, line, world, clock, seconds, places):
        """No task is held up by them all, and none is broken off"""
        world.does = lambda row: clock.tick(seconds) or 'caught'
        world.special_go_back()
        assert len(world.ran) == places and BACK_SECONDS == 600

    def test_a_stop_between_two_places(self, line, world, monkeypatch):
        monkeypatch.setattr(special, 'turn_stopped', lambda config: len(world.ran) >= 2)
        world.special_go_back()
        assert len(world.ran) == 2

    def test_an_error_at_one_place(self, line, world):
        def wrong(row):
            if len(world.ran) == 1:
                raise TypeError('NoneType')
            return 'left'

        world.does, world.nav_riding = wrong, True
        world.special_go_back()
        assert world.ran == self.LINE[::-1] and not world.nav_riding

    def test_errors_at_every_place(self, line, world):
        def wrong(row):
            raise TypeError('NoneType')

        world.does = wrong
        world.special_go_back()
        assert len(world.ran) == special.BACK_ERRORS

    def test_the_game_is_stuck(self, file, line, world, monkeypatch):
        """That is for the scheduler: the place it was at waits, the task that runs again goes to the others"""
        monkeypatch.undo()
        monkeypatch.setattr(SpecialPlaces, 'for_config', classmethod(lambda cls, config: cls(file)))
        monkeypatch.setattr('tasks.kibo.box_full.kibo_box_room', lambda ui: True)
        ran = []

        def stuck(self, sight):
            ran.append((sight['x'], sight['z']))
            raise GameStuckError('Wait too long')

        monkeypatch.setattr(SpecialKiboCatch, 'special_back_way', stuck)
        for _ in range(2):
            world._special_went_back = False
            with pytest.raises(GameStuckError):
                world.special_go_back()
        assert ran == self.LINE[:1:-1]
        assert sorted(row['tries'] for row in SpecialPlaces(file).places) == [0, 0, 1, 1]

    @pytest.mark.parametrize('end, places', [('no_card', 1), ('weak', 1), ('stopped', 1), ('knocked', 4)])
    def test_nothing_more_can_be_caught(self, line, world, monkeypatch, end, places):
        monkeypatch.setattr(SpecialKiboCatch, '_special_end', end)
        world.special_go_back()
        assert len(world.ran) == places

    def test_the_house_and_the_settings_before_every_place(self, line, config, world):
        world.room = lambda: len(world.ran) < 2
        world.special_go_back()
        assert len(world.ran) == 2
        world.room, world._special_went_back, world.ran = lambda: True, False, []

        def changed(row):
            config.SpecialKibo.OffColor = config.SpecialKibo.Flash = config.SpecialKibo.StarColor = 'notify'

        world.does = changed
        world.special_go_back()
        assert len(world.ran) == 1

    def test_only_the_kinds_the_player_wants(self, file, config, world):
        write(file, position=(100., 500.), name=HEN)
        write(file, position=(100., 700.), name=PIG)
        config.SpecialKibo.Flash = 'notify'
        world.special_go_back()
        assert world.ran == [(100., 500.)]

    def test_nothing_is_known(self, file, world):
        world.room = lambda: pytest.fail('no look at the house without a place')
        world.special_go_back()
        assert not world.ran

    @pytest.mark.parametrize('choice', ['notify', 'wait'])
    def test_only_where_the_player_wants_it_caught(self, file, config, world, choice):
        write(file)
        config.SpecialKibo.OffColor = config.SpecialKibo.Flash = config.SpecialKibo.StarColor = choice
        world.special_go_back()
        assert not world.ran

    def test_not_from_a_challenge(self, file, world):
        write(file)
        with world.special_watch_off():
            world.special_go_back()
        assert not world.ran

    def test_the_reaction_does_not_send_itself(self, file, config):
        write(file)
        main = Catcher(config)
        main.special_back = lambda row: pytest.fail('back from within')
        main.special_go_back()


class TestBack:
    """SpecialKiboCatch.special_back"""

    @pytest.fixture
    def main(self, file, config, monkeypatch):
        main = Catcher(config, name='星彩椒鸡', results=['caught'])
        main.ways, main.ran = [], []
        main.kibo_goto = lambda plane, place, **kwargs: main.ways.append(place)
        main.special_run = lambda sight: main.ran.append(sight) or main.special_place_keep(VALLEY, SPOT) or 'caught'
        return main

    SIGHT = SpecialSight(SpecialMarker((640, 300), 30), VALLEY, SPOT, 0.)

    def test_seen_on_the_way(self, file, main):
        def goto(plane, place, **kwargs):
            assert main.SPECIAL_WATCH
            raise SpecialSeen(self.SIGHT)

        main.kibo_goto = goto
        special.special_left_add(VALLEY, SPOT)
        assert main.special_back(write(file)) == 'caught' and main.ran == [self.SIGHT]
        # The way was the try
        assert SpecialPlaces(file).places[0]['tries'] == 1 and not main.SPECIAL_WATCH
        # One that was left a while ago is tried again
        assert not special.is_special_left(VALLEY, SPOT)

    @pytest.mark.parametrize('result', ['left', 'caught'])
    def test_the_limits_of_the_player_count_once(self, file, main, result):
        """The walks of the same task see it again: as many cards once more, if it was not left"""
        main.special_check = lambda sight: self.SIGHT
        main.special_run = lambda sight: (
            main.special_place_keep(VALLEY, SPOT) or setattr(main, '_special_at', (800., -128.)) or result)
        assert main.special_back(write(file)) == result
        for place in (SPOT, (800., -128.)):
            assert special.is_special_left(VALLEY, place) == (result == 'left')

    @pytest.mark.parametrize('there, kept', [(False, True), (True, False)])
    def test_not_seen(self, file, main, there, kept):
        def check(sight):
            assert sight.position == SPOT
            main._special_not_there = there

        main.special_check = check
        assert main.special_back(write(file)) == ('left' if kept else 'gone')
        assert len(SpecialPlaces(file).places) == kept and not main.ran

    @pytest.mark.parametrize('place, tries', [((ELITE_PLANE, ELITE), 0), ((VALLEY, SPOT), 1)])
    def test_not_looked_at(self, file, main, place, tries):
        """She did not come near enough: at an elite a third of a try, the way back was counted before"""
        places = SpecialPlaces(file)
        row = places.add(*place)
        places.save()
        main.special_check = lambda sight: None
        assert main.special_back(row) == 'left' and not main.ran
        row, = SpecialPlaces(file).places
        assert (row['tries'], row['empty']) == (tries, 1 - tries) and row['tried']

    @pytest.mark.parametrize('off, ways', [(10., 1), (80., 2)])
    def test_no_way_to_its_layer(self, file, main, off, ways):
        """On its map or not: once more to that place, on whatever ground"""
        def goto(plane, place, height=None, **kwargs):
            main.ways.append(height)
            main.minimap.plane, main.minimap.position = VALLEY, (SPOT[0] + off, SPOT[1])

        main.kibo_goto, main.special_check = goto, lambda sight: None
        main.special_layer_start = lambda plane, place, height, metres: (metres, True)
        main.special_back({**write(file), 'y': 304.})
        assert main.ways == [304., None][:ways]

    def test_an_error_on_the_way_is_a_try(self, file, main):
        def goto(plane, place, **kwargs):
            raise GameStuckError('Wait too long')

        main.kibo_goto = goto
        with pytest.raises(GameStuckError):
            main.special_back(write(file))
        assert SpecialPlaces(file).places[0]['tries'] == 1 and not main.SPECIAL_WATCH


class TestRun:
    def run(self, file, config, results=('caught',), name='星彩椒鸡', approach=None, special_at=(130., 120.)):
        main = Catcher(config, name=name, results=results)
        near = main.special_approach

        def way(position=None, around=False):
            # Written down before the way: whatever happens on it
            assert [row['tries'] for row in SpecialPlaces(file).places] == [1]
            main._special_at = special_at
            return near(position, around) if approach is None else approach()

        main.special_approach = way
        return main

    def test_caught(self, file, config):
        assert self.run(file, config).special_run() == 'caught'
        assert SpecialPlaces(file).places == []

    def test_a_failed_task_does_not_end_it(self, file, config):
        def stuck():
            raise GameStuckError('Wait too long')

        with pytest.raises(GameStuckError):
            self.run(file, config, approach=stuck).special_run()
        row, = SpecialPlaces(file).places
        # Where it was found to be, not where she was
        assert (row['x'], row['z'], row['tries']) == (130., 120., 1)

    @pytest.mark.parametrize('floats, tries', [(True, 2), (False, 1)])
    def test_its_layer_is_kept(self, file, config, floats, tries):
        main = self.run(file, config)
        main.special_catch = lambda marker, kind: 'knocked'
        way = main.special_approach

        def layer(position=None, around=False):
            main._special_y, main._special_floats = 304.9, floats
            return way(position, around)

        main.special_approach = layer
        assert main.special_run() == 'left'
        row, = SpecialPlaces(file).places
        assert (row['y'], row['tries']) == (304.9, tries)

    def elite(self, config, file, result='left', rated=False, way=True, tries=0, empty=0):
        """A sighting of the 星彩 elite, `result` of its star-links, or no way up to it"""
        if tries or empty:
            places = SpecialPlaces(file)
            places.add(ELITE_PLANE, ELITE, species=ELITE_PET, kind=STAR_COLOR).update(tries=tries, empty=empty)
            places.save()
        main = Catcher(config, name='星彩蓝羽西格尼')
        main.minimap.plane, main.tried = ELITE_PLANE, []
        if not way:
            main.special_approach = lambda position=None, around=False: main.tried.append('no way')
            main.special_gone = lambda: None

        def star_link(marker, kind):
            main.tried.append(result)
            main._special_rated, main._special_at = rated, ELITE
            return result

        main.special_catch = star_link
        main.special_run(SpecialSight(None, ELITE_PLANE, (0., 300.), None, on_minimap=ELITE))
        rows = SpecialPlaces(file).places
        return main.tried, [(row['tries'], row['empty']) for row in rows]

    def test_an_elite_without_a_way(self, file, config):
        """Three sightings from below a cliff, at the fourth one she stands beside it"""
        for n in range(1, 4):
            tried, rows = self.elite(config, file, way=False)
            assert tried and rows == [(n // PLACE_EMPTY, n)]
        assert self.elite(config, file, result='caught', rated=True) == (['caught'], [])

    def test_an_elite_never_reached(self, file, config):
        for _ in range(PLACE_TRIES * PLACE_EMPTY):
            tried, rows = self.elite(config, file, way=False)
            assert tried
        # No more until the reset
        assert self.elite(config, file, way=False) == ([], rows) and rows == [(PLACE_TRIES, 9)]

    @pytest.mark.parametrize('result, rated, rows', [
        # Another fight threw her out before a rate was read, and after
        ('knocked', False, [(1, 2)]), ('knocked', True, [(2, 1)]), ('left', True, [(2, 1)]),
        # No side of it locks: that is told
        ('far', False, [(2, 1)]), ('zero', True, [(PLACE_TRIES, 1)]),
        # Given back once
        ('box_full', False, [(1, 1)]), ('box_full', True, [(1, 1)]), ('no_card', True, [])])
    def test_what_counts_at_an_elite(self, file, config, result, rated, rows):
        assert self.elite(config, file, result, rated, tries=1, empty=1) == ([result], rows)

    def test_no_card_is_no_better_the_next_time(self, file, config):
        assert self.run(file, config, results=['no_card']).special_run() == 'left'
        assert SpecialPlaces(file).places == []

    def test_the_player_takes_over(self, file, config):
        config.SpecialKibo.StarColor = 'wait'
        with pytest.raises(RequestHumanTakeover):
            self.run(file, config).special_run()
        assert SpecialPlaces(file).places == []

    def test_gone_from_its_known_place(self, file, config):
        main = self.run(file, config, approach=lambda: None)
        main.special_gone = lambda: True
        assert main.special_run() == 'left' and SpecialPlaces(file).places == []

    def test_only_a_message(self, file, config):
        config.SpecialKibo.OffColor = config.SpecialKibo.Flash = config.SpecialKibo.StarColor = 'notify'
        main = Catcher(config)
        main.special_face = lambda: None
        assert main.special_run() == 'left' and SpecialPlaces(file).places == []


class Herd(Place):
    """
    Several of them at one time, their markers as the game draws them. The way to the nearest one, its plate and the
    cards are not looked at here.

    Args:
        herd (dict): Name on the plate: (x, z)
        ends (dict): What becomes of a try, 'caught' without one
    """

    def __init__(self, herd, at, camera=0., ends=None):
        super().__init__((*at, 0.), camera=camera)
        self.herd, self.ends, self.tried, self.ways = dict(herd), ends or {}, [], []
        self.at = self.minimap.position = at
        self.minimap.plane, self.minimap.result = VALLEY, None
        self.sets = []

    def shown(self):
        markers = []
        for place in self.herd.values():
            self.kibo = (*place, 0.)
            # Closer than about 12 m it is out
            markers.append(Place.special_marker(self) if self.metres() > 12 else None)
        return [marker for marker in markers if marker]

    special_marker = SpecialKiboCatch.special_marker
    special_end = SpecialKiboCatch.special_end

    def special_ride_look(self, *args):
        pass

    def kibo_card_stock(self):
        return SimpleNamespace(save=lambda: None)

    def special_follower_away(self):
        self.kibo_follower_was_out = True
        return True

    def follower_set(self, out):
        self.sets.append((out, tuple(self.herd)))

    def kibo_goto(self, plane, place, **kwargs):
        self.ways.append(place)
        if distance(self.at, place) > 50:
            self.walk(LANDED, 0.)
        return True

    def special_layer_start(self, plane, place, y, metres, teleport=True):
        return metres, True

    def special_approach(self, position=None, around=False):
        self.sign_markers()
        name = min(self.herd, key=lambda name: distance(self.herd[name], position or self.at))
        self.walk(self.herd[name], 0.)
        self._special_at, self.name = self.herd[name], name
        return SpecialMarker((640, 300), 1)

    def special_name_here(self, sign=None):
        return self.name

    def special_catch(self, marker, kind):
        self.tried.append(self.name)
        end = self.ends.get(self.name, 'caught')
        if end == 'caught':
            self.herd.pop(self.name)
            self.caught_kibo = KiboSpecies.instances[species_told(self.name)]
        return end


@pytest.fixture
def herd(file, on_the_minimap, monkeypatch):  # noqa: F811
    monkeypatch.setattr('tasks.combat.boss_catch.mask_and_save_boss_screenshot', lambda image, prefix='': '')
    monkeypatch.setattr(special_catch, 'server_now', lambda: SimpleNamespace(hour=12, minute=0))

    def make(names=(HEN, PIG, BIRD), at=LANDED, **kwargs):
        main = on_the_minimap.place = Herd({name: THREE[name] for name in names}, at, **kwargs)
        monkeypatch.setattr(special_catch, 'special_markers', lambda image: main.shown())
        return main

    return make


class TestThree:
    @pytest.mark.parametrize('camera', range(0, 360, 45))
    def test_each_has_its_place(self, herd, camera):
        """12-26 05:40:56: 63, 38 and 21 m, one in the picture and one on either side of it"""
        main = herd(camera=camera)
        sights = main.special_sights()
        assert main._special_most == 3 and len(sights) == 3 and not main.riding
        for place in THREE.values():
            assert min(distance(sight.position, place) for sight in sights) < 8
        # The nearest one first
        ways = [distance(sight.position, main.at) for sight in main.special_others()]
        assert len(ways) == 3 and ways == sorted(ways)

    @pytest.mark.parametrize('name', [HEN, ''])
    def test_the_way_back_catches_all_three(self, file, herd, name):
        """The follower kibo comes out after the last one only"""
        main = herd()
        assert main.special_back(write(file, position=HEN_ROW, name=name)) == 'caught'
        assert sorted(main.tried) == sorted(THREE) and SpecialPlaces(file).places == []
        assert main.sets == [(True, ())] and not special._LEFT

    @pytest.mark.parametrize('name', [HEN, ''])
    def test_another_one_on_the_way(self, file, herd, name):
        """
        The 闪光猪古力 was caught 51 m off, the place of the 星彩苗鸡 ended with it. A fight hides what else is there
        """
        main = herd(names=(PIG, HEN))
        looks, own = [], main.special_others
        main.special_others = lambda: looks.append(1)
        assert main.special_back(write(file, position=HEN_ROW, name=name)) == 'caught'
        # To its own place all the same, and that is one try at it
        assert main.tried == [PIG, HEN] and main.ways == [HEN_ROW] * 2 and len(looks) == 2
        assert SpecialPlaces(file).places == [] and own() == []

    def test_a_place_without_a_name_ends_when_nothing_shows(self, file, herd):
        """It walked: seen in passing here and caught there"""
        write(file, position=(-150., -400.))
        write(file, position=HEN_ROW, name=HEN)
        main = herd(names=(PIG,), at=THREE[PIG])
        assert main.special_all(None) == 'caught'
        row, = SpecialPlaces(file).places
        assert row['species'] == species_told(HEN)

    @pytest.mark.parametrize('end', ['no_card', 'weak', 'stopped'])
    def test_nothing_more_for_it(self, file, herd, end):
        """The other one took the last card: nobody was at its place, that is no try"""
        main = herd(names=(PIG, HEN), ends={PIG: end})
        assert main.special_back(write(file, position=HEN_ROW, name=HEN)) == 'left' and main.tried == [PIG]
        hen = SpecialPlaces(file).near(VALLEY, HEN_ROW, metres=1.)[0]
        assert hen['tries'] == 0 and hen['tried'] and main._special_end == end

    def test_one_that_was_left_is_not_tried_twice(self, file, herd):
        """It knocks her out, the other two are caught, and the walk leaves it alone"""
        main = herd(ends={BIRD: 'knocked'})
        assert main.special_back(write(file, position=HEN_ROW, name=HEN)) == 'left'
        assert sorted(main.tried) == sorted(THREE)
        row, = SpecialPlaces(file).places
        assert (row['x'], row['z'], row['tries']) == (*THREE[BIRD], 1) and row['species'] == species_told(BIRD)
        assert special.is_special_left(VALLEY, THREE[BIRD]) and not main.sets

    @pytest.mark.parametrize('unread', [(HEN,), (PIG,), (HEN, PIG)])
    @pytest.mark.parametrize('second', ['knocked', 'caught'])
    def test_the_next_one_does_not_take_its_place(self, file, herd, unread, second):
        """56 m from the one that was left, and the plate of one of them is not read"""
        main = herd(names=(HEN, PIG), ends={HEN: 'knocked', PIG: second})
        main.special_name_here = lambda sign=None: '' if main.name in unread else main.name
        first = SpecialSight(None, VALLEY, main.at, None, on_minimap=THREE[HEN])
        assert main.special_all(first) == 'left' and main.tried == [HEN, PIG]
        rows = {(row['x'], row['z']): row for row in SpecialPlaces(file).places}
        assert set(rows) == {THREE[name] for name in ((HEN,) if second == 'caught' else (HEN, PIG))}
        for name in (HEN, PIG):
            row = rows.get(THREE[name])
            assert row is None or row['tries'] == 1 and row['species'] == (0 if name in unread else species_told(name))

    @pytest.mark.parametrize('end, rows', [('limit', 0), ('knocked', 1)])
    def test_one_that_walks_gets_no_second_try(self, file, herd, end, rows):
        """The other one is gone, and the one that was left stands 45 m on: the cards of the player are for one try"""
        main = herd(names=(HEN, PIG), ends={HEN: end})
        before = main.special_others
        throw = main.special_catch

        def walks(marker, kind):
            end = throw(marker, kind)
            main.herd = {HEN: (THREE[HEN][0], THREE[HEN][1] - 45)}
            return end

        main.special_catch = walks
        main.special_others = lambda: looks.append(1) or before()
        looks = []
        assert main.special_all(SpecialSight(None, VALLEY, main.at, None, on_minimap=THREE[HEN])) == 'left'
        assert main.tried == [HEN] and len(looks) == 1
        assert [(row['x'], row['z'], row['tries']) for row in SpecialPlaces(file).places] == [
            (THREE[HEN][0], THREE[HEN][1] - 45, 1)] * rows

    def test_the_wrong_one_at_its_place(self, file, herd):
        """Taken for the one that was left until its plate is read: that row is as it was"""
        before = dict(write(file, position=HEN_ROW, name=HEN, tries=1, now=time.time() - 900))
        main = herd(names=(PIG,), at=THREE[PIG], ends={PIG: 'knocked'})
        assert main.special_all(None) == 'left'
        hen, pig = sorted(SpecialPlaces(file).places, key=lambda row: row['kind'] == FLASH)
        assert hen == before
        assert (pig['species'], pig['kind'], pig['tries']) == (species_told(PIG), FLASH, 1)

    @pytest.mark.parametrize('names, rows', [((HEN, PIG), 2), ((HEN,), 1)])
    def test_two_at_one_time_are_two(self, file, herd, names, rows):
        """Without a name: a second marker is another one, else it was seen from elsewhere before"""
        write(file, position=THREE[PIG], tries=2)
        main = herd(names=names, ends={HEN: 'knocked', PIG: 'knocked'})
        main.special_run(SpecialSight(None, VALLEY, main.at, None, on_minimap=(-75., -470.)))
        places = SpecialPlaces(file).places
        assert len(places) == rows and max(row['tries'] for row in places) == 2


class TestFullHouse:
    """04:07 the house was full, 04:08 the markers of the other two showed behind her on the ride"""

    @pytest.mark.parametrize('known', [True, False])
    def test_each_place_is_kept(self, file, herd, monkeypatch, known):
        main = herd(at=(-97., -446.), ends={name: 'box_full' for name in THREE})
        monkeypatch.setattr(special_catch, 'kibo_box_is_full', lambda config, old=False: known)
        # Its marker was at the edge of the picture: so far to that side, but it stood on the other one
        sight = SpecialSight(SpecialMarker((1050, 408), 25, 'right'), VALLEY, main.at, 200.)
        assert main.special_all(sight) == 'left' and len(main.tried) == (not known)
        rows = SpecialPlaces(file).places
        assert len(rows) == 3 and all(row['tries'] == 0 for row in rows)
        for place in THREE.values():
            assert min(distance((row['x'], row['z']), place) for row in rows) < 8
            # Nor does the walk stop for each of them again
            assert special.is_special_left(VALLEY, place)
        assert not main.sets

    def test_full_since_she_left(self, file, herd, monkeypatch):
        """The way back was counted as a try before it began"""
        monkeypatch.setattr(special_catch, 'kibo_box_is_full', lambda config, old=False: True)
        main = herd(names=(HEN,))
        assert main.special_back(write(file, position=HEN_ROW, name=HEN, tries=1)) == 'left' and main.tried == []
        row, = SpecialPlaces(file).places
        assert row['tries'] == 1 and row['tried']

    def test_the_same_places_the_next_time(self, file, herd, monkeypatch):
        monkeypatch.setattr(special_catch, 'kibo_box_is_full', lambda config, old=False: True)
        for name in THREE:
            write(file, position=THREE[name], name=name)
        main = herd(at=(-97., -446.))
        main.special_all(None)
        assert sorted(row['species'] for row in SpecialPlaces(file).places) == sorted(map(species_told, THREE))


def test_the_walk_stops_for_all_of_them(file, herd, config, monkeypatch):
    """The one that is left is left alone, and nothing is attacked near it"""
    main = herd(names=(HEN, PIG), ends={HEN: 'knocked'})
    world = World(config, device=Device())
    monkeypatch.setattr(world, '_special_react', lambda run: run(main))
    world.special_sight = SpecialSight(None, VALLEY, LANDED, None, on_minimap=THREE[PIG])
    assert world.handle_special_marker() is False and main.tried == [PIG, HEN]
    assert [row[1:3] for row in special._LEFT] and not special.is_special_left(
        VALLEY, THREE[PIG], metres=special_catch.APART_METRES)
    assert special.is_special_left(VALLEY, THREE[HEN], now=time.time() + LEFT_SECONDS - 60)
