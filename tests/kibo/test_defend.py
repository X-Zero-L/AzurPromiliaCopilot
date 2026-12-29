"""The hunt under attack at a spot: star-link mode stays shut in a fight, so that is ended first."""
from types import SimpleNamespace

import pytest

from module.config.config import Config
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.plate import KiboPlate


class Attacked(KiboCatch):
    """
    `looks`: a look round each, the name on a plate in sight, else the number of HP bars. `results`: of catch().
    `special`: what a special kibo ends with, and if one is near after the fight
    """

    def __init__(self, looks, results=(), over=True, strict=False, special='', near=False):
        self.config = Config('template')
        self.config.KiboCatch.Card = 'blue'
        self.minimap = SimpleNamespace(plane=1, position=(0., 0.))
        self.device = SimpleNamespace(image=None)
        self.kibo_log = None
        self.kibo_team = 0
        self.kibo_caught, self.kibo_need = 0, 9
        self.kibo_sighted, self.kibo_sighted_plate = {'plate_y': 400}, None
        self.looks, self.results = list(looks), list(results)
        self.over, self.strict, self.special, self.near = over, strict, special, near
        self.bars = 0
        self.log, self.results_seen = [], []

    def field_special_kibo(self):
        return None

    def kibo_follower_away(self):
        pass

    def kibo_look(self, **kwargs):
        look = self.looks.pop(0) if self.looks else 0
        self.log.append('look')
        if isinstance(look, str):
            self.kibo_sighted_plate = KiboPlate((640, 300), 0.8)
            self.kibo_sighted_plate.name = look
            return 10.
        self.kibo_sighted_plate, self.bars = None, look
        # The look after a catch ends at a bar
        assert kwargs['pack'] == ('caught' in self.results_seen)
        self.kibo_bar_bearing = 20. if look and kwargs['pack'] else None
        return None

    def farm_special_spot(self, name, bearing, word=False):
        assert (name, bearing) in (('异色普隆', 10.), ('星云伊欧', 10.), ('SPECIAL', 20.))
        self.log.append('special')
        return self.special

    def is_special_here(self):
        return self.near

    def kibo_beatable(self, spot, plate=None):
        return True

    def kibo_approach(self, *args, **kwargs):
        return 0

    def _kibo_spot_bars(self):
        return ['bar'] * self.bars

    def _kibo_catch_plateless(self, min_idx=0):
        return self.catch()

    def field_tap(self, button):
        pass

    def catch(self, **kwargs):
        self.log.append('catch')
        self.results_seen.append(self.results.pop(0) if self.results else 'none')
        return self.results_seen[-1]

    def field_strict(self, boss=None):
        return self.strict

    def field_leave_combat(self, fight=False, **kwargs):
        assert fight
        self.log.append('fight')
        self.bars = 0 if self.over else self.bars
        return self.over

    def kibo_caught_add(self, spot, times=1):
        self.kibo_caught += times


@pytest.mark.parametrize('looks, results, log', [
    # Live 12-25 05:24: a second kibo and an elite after the first catch
    (['kibo', 2, 'kibo'], ['caught', 'caught'], ['look', 'catch', 'look', 'fight', 'look', 'catch', 'look']),
    (['kibo', 2], ['caught'], ['look', 'catch', 'look', 'fight', 'look']),
    # One bar alone may be the kibo to catch: star-link first, and the fight when that does not open
    ([1, 'kibo'], ['refused', 'caught'], ['look', 'catch', 'fight', 'look', 'catch', 'look']),
    ([1], ['caught'], ['look', 'catch', 'look']),
    # One bar after a catch: another one of the camp, star-link stays shut while it fights her
    (['kibo', 1, 'kibo'], ['caught'], ['look', 'catch', 'look']),
    # Nobody attacks
    ([0], [], ['look']),
])
def test_what_attacks_is_fought_before_the_next_look(looks, results, log):
    main = Attacked(looks, results)
    assert main.kibo_try_here(None) == results.count('caught')
    assert main.log == log


def test_one_fight_a_spot():
    main = Attacked([2, 2, 2], ['refused'] * 3)
    assert main.kibo_try_here(None) == 0
    assert main.log == ['look', 'fight', 'look', 'catch']


def test_a_fight_that_goes_on_ends_the_spot():
    main = Attacked([1, 'kibo'], ['refused', 'caught'], over=False)
    assert main.kibo_try_here(None) == 0
    assert main.log == ['look', 'catch', 'fight']


@pytest.mark.parametrize('looks, results, over, held', [
    # Fought back: on from where she stands
    ([1, 'kibo'], ['refused', 'caught'], True, ''),
    # The fight goes on, before star-link or after it: the next camp is a teleport away
    ([1], ['refused'], False, 'unseen'),
    ([2], [], False, 'fight'),
    # Nothing in sight that could be fought
    (['kibo'], ['refused'], True, 'unseen'),
    (['kibo'], ['caught'], True, ''),
])
def test_the_next_camp_is_a_teleport_away(looks, results, over, held):
    main = Attacked(looks, results, over=over)
    main.kibo_try_here(None)
    assert main.world_held == held


@pytest.mark.parametrize('looks, results, strict', [
    ([2], [], False), ([1], ['refused'], False), (['kibo'], ['refused'], False), ([1], ['refused'], True)])
def test_no_teleport_away_from_a_special_one(looks, results, strict):
    # Seen by code-b: the fight was left for it, its marker is on the screen, and the next way began with a teleport
    main = Attacked(looks, results, strict=strict, near=True)
    main.kibo_try_here(None)
    assert main.world_held == ''


def test_strict_protection_hits_nothing():
    main = Attacked([2, 'kibo'], ['refused'], strict=True)
    assert main.kibo_try_here(None) == 0
    assert main.log == ['look', 'catch']


def test_no_card_beside_a_special_one_after_the_fight():
    # Seen by code-b 12-25: field_fight() leaves it as the player chose, and the hunt went on beside it
    for looks, results, log in (([2, 'kibo'], [], ['look', 'fight']),
                                ([1, 'kibo'], ['refused'], ['look', 'catch', 'fight'])):
        main = Attacked(looks, results, near=True)
        assert main.kibo_try_here(None) == 0
        assert main.log == log


@pytest.mark.parametrize('special, looks, log', [
    # Left as the player chose: nothing more here
    ('special', ['异色普隆', 'kibo'], ['look', 'special']),
    # Caught or gone: the next one is the hunt's, but nothing is fought where its name was read
    ('missed', ['异色普隆', 'kibo', 2], ['look', 'special', 'look', 'catch', 'look', 'catch']),
])
# A 珍迹 one has nothing but its species on its plate
@pytest.mark.parametrize('name', ['异色普隆', '星云伊欧'])
def test_a_special_name_is_for_its_own_settings(name, special, looks, log):
    main = Attacked([name, *looks[1:]], ['missed', 'refused'], special=special)
    assert main.kibo_try_here(None) == 0
    assert main.log == log


@pytest.mark.parametrize('bars', [1, 2])
@pytest.mark.parametrize('special, log', [
    ('special', ['look', 'catch', 'look', 'special']),
    ('missed', ['look', 'catch', 'look', 'special', 'look', 'catch', 'look']),
])
def test_a_bar_beside_the_special_sign_is_for_its_own_settings(bars, special, log):
    # A bar has no name. Not fought, and not left behind either
    main = Attacked(['kibo', bars, 'kibo'], ['caught', 'caught'], special=special, near=True)
    main.farm_special_spot = lambda name, bearing: setattr(main, 'near', False) or (
        Attacked.farm_special_spot(main, name, bearing))
    assert main.kibo_try_here(None) == log.count('catch')
    assert main.log == log


def test_refused_without_an_enemy_is_no_fight():
    main = Attacked(['kibo'], ['refused'])
    assert main.kibo_try_here(None) == 0
    assert main.log == ['look', 'catch']
