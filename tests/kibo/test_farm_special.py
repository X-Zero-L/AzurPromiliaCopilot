"""A special kibo at a spot of the farm: SpecialKibo decides, the farm throws nothing of its own."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from module.config.config import Config
from tasks.kibo.farm import FarmSpot
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.plate import KiboPlate
from tasks.kibo.special import LEFT_SECONDS
from tests.kibo.test_farm import StubFarmKibo, _FakeDev


def camp(key='camp', position=(0., 0.)):
    target = SimpleNamespace(key=key, item_id=1)
    return FarmSpot(key, 'fight', KiboSpecies.find('普隆'), 100000, position, target=target)


@pytest.fixture
def main(monkeypatch):
    ui = KiboCatch(config=Config('template', task='KiboCatch'), device=_FakeDev())
    ui.kibo_follower_away = ui.control_release = lambda: None
    ui.kibo_look = lambda **look: 10.
    ui.kibo_sighted = {'plate_y': 300, 'bearing': 10}
    ui.kibo_sighted_plate = KiboPlate((640, 300), 0.8)
    ui.kibo_approach = Mock(return_value=0)
    ui._kibo_spot_has_aggro_bar = lambda: False
    ui.catch = Mock(return_value='missed')
    ui.special_look = Mock(return_value=None)
    ui.joystick.camera_rest = lambda: None
    ui.camera_set = Mock(return_value=True)
    monkeypatch.setattr('tasks.kibo.special._LEFT', [])
    monkeypatch.setattr('tasks.kibo.plate.plate_level', lambda image, plate: 45)
    return ui


@pytest.mark.parametrize('ended, result', [('caught', 'missed'), ('gone', 'missed'), ('left', 'special')])
@pytest.mark.parametrize('name', ['异色普隆', '星彩普隆', '闪光普隆'])
def test_the_special_path_takes_over(main, monkeypatch, name, ended, result):
    runs = []

    class Catcher:
        def special_run(self, sight):
            runs.append(sight)
            return ended

    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: name)
    monkeypatch.setattr(main, '_special_react', lambda run: run(Catcher()))
    assert main.farm_wild_spot(camp(), card='cheapest', reserve=5, goal=5) == result
    # Also with no marker in sight, and not even walked up to by the farm
    assert runs == [None]
    main.catch.assert_not_called()
    main.kibo_approach.assert_not_called()


@pytest.mark.parametrize('special, result, log', [(False, 'none', []), (True, 'special', [('SPECIAL', 20.)])])
def test_what_fights_her_after_a_catch_is_left(main, special, result, log):
    # Star-link mode stays shut in a fight. A bar has no name, so the sign of a special kibo comes first
    looks, asked = [], []

    def look(**kwargs):
        looks.append(kwargs)
        main.kibo_bar_bearing = 20.
        return None

    main.kibo_look, main._kibo_spot_has_aggro_bar = look, lambda: True
    main.is_special_here = lambda: special
    main.farm_special_spot = lambda name, bearing: asked.append((name, bearing)) or 'special'
    assert main.farm_wild_spot(camp(), pack=True) == result and asked == log
    assert looks == [{'pack': True}]
    main.catch.assert_not_called()


@pytest.mark.parametrize('goal, team, ended', [(5, 40, 'strong'), (5, None, 'missed'), (None, 40, 'missed')])
@pytest.mark.parametrize('bar', [False, True])
def test_too_strong_for_the_team_gets_no_card(main, bar, goal, team, ended):
    # The collection only: the farm has the species the player chose
    main.kibo_team, main.kibo_beatable = team, Mock(return_value=False)
    if bar:
        main.kibo_look = lambda **look: None
        main._kibo_spot_has_aggro_bar = lambda: True
        main.field_tap = Mock()
    assert main.farm_wild_spot(camp(), goal=goal) == ended
    assert main.catch.called == (ended == 'missed')


def test_what_comes_at_her_beside_a_special_one_is_not_swept(main):
    main._kibo_spot_has_aggro_bar = main.is_special_here = lambda: True
    main.farm_special_spot = Mock(return_value='special')
    assert main.farm_wild_spot(camp()) == 'special'
    # She faces it after the approach
    main.farm_special_spot.assert_called_once_with('SPECIAL', None)
    main.catch.assert_not_called()


def test_one_that_was_left_gets_no_second_round_of_cards(main, monkeypatch):
    # Seen by code-b 12-25: three visits with no marker in sight, CatchCards for each
    runs = []

    class Catcher:
        def special_run(self, sight):
            runs.append(sight)
            return 'left'

    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: '异色普隆')
    monkeypatch.setattr(main, '_special_react', lambda run: run(Catcher()))
    main.minimap.plane, main.minimap.position = 100000, (0., 0.)
    assert [main.farm_wild_spot(camp()) for _ in range(3)] == ['special'] * 3
    # A neighbour spot sees the same one
    main.minimap.position = (30., 0.)
    assert main.farm_wild_spot(camp()) == 'special' and runs == [None]
    main.minimap.position = (300., 0.)
    assert main.farm_wild_spot(camp()) == 'special' and runs == [None, None]
    main.catch.assert_not_called()


def test_it_is_looked_at_where_its_plate_was(main, monkeypatch):
    # The look round turns on while the plate is read
    turned = []
    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: '异色普隆')
    monkeypatch.setattr(main, '_special_react', lambda run: 'left')
    main.camera_set = lambda bearing, threshold: turned.append(bearing)
    main.special_look = Mock(side_effect=lambda **kwargs: turned.append('look'))
    main.farm_wild_spot(camp())
    assert turned == [10., 'look']


def test_a_sign_seen_once_beside_the_plate_is_searched_for(main, monkeypatch):
    # The plate was the second sign: not the check of a lone glimpse, whose "nothing there" lets the farm go on here
    ran = []

    class Catcher:
        def special_run(self, sight):
            ran.append(('run', sight))
            return 'left'

        def special_check(self, once):
            ran.append(('check', once))

    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: '异色普隆')
    monkeypatch.setattr(main, '_special_react', lambda run: run(Catcher()))
    main.special_look = Mock(side_effect=lambda **kwargs: setattr(main, 'special_once', object()))
    assert main.farm_wild_spot(camp()) == 'special'
    assert ran == [('run', None)]


def test_a_sight_of_the_walk_is_not_the_one_of_the_plate(main, monkeypatch):
    # One that was left on the way, nobody takes it: the new one is tried all the same
    ran = []

    class Catcher:
        def special_run(self, sight):
            ran.append(sight)
            return 'caught'

    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: '异色普隆')
    monkeypatch.setattr(main, '_special_react', lambda run: run(Catcher()))
    main.special_sight = SimpleNamespace(left=True)
    assert main.farm_wild_spot(camp()) == 'missed' and ran == [None]


@pytest.mark.parametrize('species, bar', [('普隆', True), ('小夜蝠', False)])
def test_no_plate_and_a_special_one_near(main, species, bar):
    # Its name was not read, or it stands beside one without a plate: SpecialKibo decides, no card of the farm
    main.kibo_look, main._kibo_spot_has_aggro_bar = lambda **look: None, lambda: bar
    main.is_special_here, main.field_tap = Mock(return_value=True), Mock()
    main.farm_special_spot = Mock(return_value='special')
    spot = camp()
    spot.species = KiboSpecies.find(species)
    assert main.farm_wild_spot(spot, goal=5) == 'special'
    main.farm_special_spot.assert_called_once_with('SPECIAL', None)
    main.catch.assert_not_called()
    main.field_tap.assert_not_called()
    # What the big map showed a day ago counts in a fight only, the marker shows by itself without one
    main.is_special_here.assert_called_once_with(census=bar)
    main.is_special_here = lambda census: False
    assert main.farm_wild_spot(spot, goal=5) == 'missed' and main.catch.called


@pytest.mark.parametrize('special', [False, True])
def test_a_bar_of_an_earlier_view_is_a_kibo_there(main, special):
    # Live 12-25: two camps of bats attacked at the landing. The last view of the look had no bar, booked as empty
    order = []

    def look(**kwargs):
        main.kibo_bar_bearing = 20.
        return None

    main.kibo_look, main.field_tap = look, Mock()
    main.camera_set = lambda bearing, threshold: order.append(bearing)
    main.is_special_here = lambda census: order.append(('special', census)) or special
    main.farm_special_spot = Mock(return_value='special')
    assert main.farm_wild_spot(camp(), goal=5) == ('special' if special else 'missed')
    assert order == [20., ('special', True)] and main.kibo_spot_bar and not main.kibo_spot_sighted
    if special:
        main.farm_special_spot.assert_called_once_with('SPECIAL', 20.)
        main.catch.assert_not_called()
    else:
        # Star-link and nothing else
        assert main.catch.call_args.kwargs['use_plates'] is False and main.catch.call_args.kwargs['goal'] == 5
        main.field_tap.assert_not_called()


def test_the_word_over_a_bar_is_read_before_a_card(main, monkeypatch):
    # A fight hides the marker, close by the word SPECIAL over the bar is all there is
    main.kibo_look = lambda **look: setattr(main, 'kibo_bar_bearing', 20.)
    main._kibo_spot_bars, main.is_special_here, asked = lambda: ['bar'], lambda census: False, []
    monkeypatch.setattr('tasks.kibo.special_plate.special_fight_plates',
                        lambda image, bars: asked.append(bars) or ['plate'])
    main.farm_special_spot = Mock(return_value='special')
    assert main.farm_wild_spot(camp(), goal=5) == 'special' and asked == [['bar']]
    main.farm_special_spot.assert_called_once_with('SPECIAL', 20.)
    main.catch.assert_not_called()


def test_a_bar_of_an_earlier_view_is_nothing_to_the_farm(main):
    main.kibo_look = lambda **look: setattr(main, 'kibo_bar_bearing', 20.)
    assert main.farm_wild_spot(camp()) == 'none'
    main.catch.assert_not_called()


def test_a_plain_one_is_the_farm_s(main, monkeypatch):
    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: '普隆')
    monkeypatch.setattr(main, '_special_react', Mock(side_effect=AssertionError('No special kibo here')))
    assert main.farm_wild_spot(camp(), card='cheapest', reserve=5) == 'missed'
    main.catch.assert_called_once()


def test_the_number_of_a_lock_is_not_written_for_the_plate(main, monkeypatch):
    # The lock may be on the kibo beside it: 普隆 with 5/5 next to a 磐甲兽 that was never caught (live 12-25 07:39)
    monkeypatch.setattr('tasks.kibo.shiny.plate_name', lambda image, plate: '磐甲兽')
    main.catch = Mock(return_value='full')
    main.aim_progress = 5
    plate, species = main.kibo_sighted_plate, KiboSpecies.find('磐甲兽')
    assert main.collect_plate_wanted(plate, 5)
    assert main.farm_wild_spot(camp(), goal=5) == 'full'
    assert main.kibo_catch_record().count(species) is None
    # Passed over for this run only
    assert not main.collect_plate_wanted(plate, 5) and not KiboCatch._farm_full


def test_the_farm_leaves_the_spot_alone_for_a_while(tmp_path, monkeypatch):
    ui = StubFarmKibo(tmp_path, wild_results=['special', 'caught'])
    monkeypatch.setattr('tasks.kibo.farm.resolve_farm_spots', lambda *args, **kwargs: [
        camp('left'), camp('other', (300., 0.))])
    now = []
    state = ui.kibo_farm_state
    monkeypatch.setattr(ui, 'kibo_farm_state', lambda: now.append(state()) or now[-1])
    assert ui.kibo_farm('普隆', count=1, now_fn=lambda: ui.now[0],
                        sleep_fn=lambda s: ui.now.__setitem__(0, ui.now[0] + s)) == 1
    first, second = ui.wild_calls
    assert first != second
    assert now[0].ready[first] >= 1000. + LEFT_SECONDS
    assert first not in now[0].learned
