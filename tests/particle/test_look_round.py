"""The look behind her before the first strike: what it reads, what ends it, and what a camp does with it"""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from tasks.combat import field, look_round
from tasks.combat.field import FieldWorldGuard, SpecialNamed
from tasks.combat.look_round import LookRound, SidePlate
from tasks.kibo.plate import KiboPlate
from tasks.kibo import special
from tasks.map.control.joystick import Turned
from tasks.particle import farm
from tests.particle.test_lock import OVER, OWN, Camp

PLAIN, UNREAD = ('火花雀', ''), ('', 'text')


class Around:
    """`sides`: {degrees: [plates of the first picture, of the second]}, a plate is (icon, size, text, why)"""

    def __init__(self, monkeypatch, sides=None, turns=(), took=2.):
        self.now, self.at, self.sides, self.turns, self.took = 100., 0, sides or {}, list(turns), took
        self.marker, self.bar, self.hp, self.watched, self.set, self.again = None, None, {}, 0, [], False
        # Her HP on the next picture, what special_look_now() finds
        self.after, self.finds = {}, True
        self.ui = ui = FieldWorldGuard.__new__(FieldWorldGuard)
        ui.device = SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8), frame_time=None,
                                    screenshot=lambda: self.hp.update(self.after))
        ui.minimap = SimpleNamespace(position=(10., 20.),
                                     update=lambda image, rotation: SimpleNamespace(camera=(90. + self.at) % 360))
        self.look = lambda: None
        ui.joystick = SimpleNamespace(look=self.look, camera_turn_rest=self.turn)
        ui.loop = self.loop
        ui.special_look = lambda interval, fight: setattr(self, 'watched', self.watched + 1)
        ui.is_hp_bar, ui.hp_ratio = lambda: True, lambda: self.hp.get(self.at, 1.)
        ui.field_plates_shown = self.plates
        ui.field_marker_sign = lambda since: self.marker == self.at
        ui.special_look_now = lambda: setattr(ui, 'special_sight', 'seen' if self.finds else None)
        ui.is_special_here, ui.is_special_hidden = lambda: False, lambda: False
        ui.is_special_once_near, ui.is_special_once = lambda: False, lambda: False
        ui.field_special_named = lambda plate, text: SpecialNamed(text, False, 90. + self.at)
        ui.camera_set = lambda bearing, threshold: self.set.append(bearing) or True
        monkeypatch.setattr(look_round, 'time', SimpleNamespace(time=lambda: self.now))
        monkeypatch.setattr(look_round, 'guard_missed', lambda image, area, known: [])
        monkeypatch.setattr(look_round, 'plate_scale', lambda image, plate: plate.scale)
        monkeypatch.setattr(look_round, 'plate_ordinary', lambda image, plate: plate.name)
        monkeypatch.setattr(look_round, 'save_frame', lambda *args, **kwargs: '')
        monkeypatch.setattr(look_round, 'enemy_bars', lambda image, near: [1] if self.bar == self.at else [])

    def turn(self, degree):
        self.now += self.took
        self.again = False
        self.ui.joystick.look()
        turned = self.turns.pop(0) if self.turns else Turned(degree, True)
        self.at = round(self.at + turned.degrees) % 360
        return turned

    def loop(self, timeout):
        self.now += timeout
        self.again = True
        return [None]

    def plates(self):
        looks = self.sides.get(self.at, [[]])
        rows = looks[min(self.again, len(looks) - 1)]
        return [KiboPlate(icon, .8, size, True, (text, why)) for icon, size, text, why in rows]

    def round(self):
        look = self.ui.look_round()
        # The walk's own look at the cone is back whatever happened
        assert self.ui.joystick.look is self.look and getattr(self.ui, 'map_camera', None) is None
        return look


def test_three_sides_and_back(monkeypatch):
    around = Around(monkeypatch, {180: [[((600, 200), 1.2, *PLAIN)]]})
    look = around.round()
    assert [side for side, _ in look.sides] == [90, 180, 270] and around.at == 0 and not around.set
    assert look.whole and look.read == look.soon == 1 and not look.unread and around.watched == 4
    # The oldest picture is of the first side, 6 s before the end
    assert look.age() == 6. and look.is_valid((12., 20.)) and not look.is_valid((14., 20.))
    around.now += 5.
    assert not look.is_valid((10., 20.))


@pytest.mark.parametrize('first, second, why, after, held', [
    # (icon, size, text, why)
    (((600, 200), 1.2, *UNREAD), ((610, 210), 1.2, *PLAIN), None, None, (False, False, False)),
    (((600, 200), 1.2, *UNREAD), ((610, 210), 1.2, *UNREAD), 'text', 'still', (True, True, False)),
    (((600, 200), .8, *UNREAD), ((610, 210), .8, *UNREAD), 'text', 'still', (True, False, False)),
    # It comes nearer, it is gone: the size it had
    (((600, 200), .8, *UNREAD), ((610, 210), .95, *UNREAD), 'text', 'larger', (True, True, True)),
    (((600, 200), 1.4, *UNREAD), None, 'text', 'gone', (True, True, True)),
    # One that is read elsewhere is another one
    (((600, 200), .8, *UNREAD), ((900, 210), .8, *PLAIN), 'text', 'gone', (True, False, False)),
    # A sign that is not sure holds at any size, gone or not
    (((600, 200), .8, '火花雀', 'word'), None, 'word', 'gone', (True, True, True)),
    (((600, 200), .8, '火花雀', 'colour'), ((600, 200), .8, *UNREAD), 'colour', 'still', (True, True, True)),
    (((600, 200), .8, *UNREAD), ((600, 200), .8, '火花雀', 'word'), 'word', 'still', (True, True, True))])
def test_what_is_not_read_on_a_side(monkeypatch, first, second, why, after, held):
    look = Around(monkeypatch, {180: [[first], [second] if second else []]}).round()
    assert look.whole and tuple(look.held().values()) == held
    assert [(plate.side, plate.why, plate.after) for plate in look.unread] == ([(180, why, after)] if why else [])


@pytest.mark.parametrize('side', [90, 180, 270])
@pytest.mark.parametrize('sign', ['first', 'second', 'marker'])
def test_a_special_one_on_a_side(monkeypatch, side, sign):
    plate = (600, 200), 1.2, '星彩火花雀', 'special'
    around = Around(monkeypatch, {side: {'first': [[plate]], 'second': [[((600, 200), 1.2, *UNREAD)], [plate]]}.get(
        sign, [[]])})
    around.marker = side if sign == 'marker' else None
    look = around.round()
    # The view stays on it
    assert look.end == 'sign' and not look.whole and around.at == side
    named = SpecialNamed('星彩火花雀', False, 90. + side)
    assert look.sign == (('marker', None) if sign == 'marker' else ('name', named))


def test_a_marker_on_the_way_back(monkeypatch):
    around = Around(monkeypatch)
    around.ui.field_marker_sign = lambda since: around.watched == 4
    look = around.round()
    assert look.sign == ('marker', None) and look.end == 'sign' and not look.whole and around.ui.special_sight


def test_one_that_only_the_second_picture_shows(monkeypatch):
    first, new = ((600, 200), 1.2, *UNREAD), ((900, 200), 1.4, *UNREAD)
    look = Around(monkeypatch, {90: [[first], [first, new]]}).round()
    assert [(plate.icon, plate.after) for plate in look.unread] == [((600, 200), 'still'), ((900, 200), 'new')]


def test_a_special_one_in_a_fight(monkeypatch):
    around = Around(monkeypatch, {90: [[((600, 200), 1.2, '火花雀', 'special')]]})
    around.bar = 90
    assert around.round().end == 'sign'


@pytest.mark.parametrize('begins', ['bar', 'hp'])
def test_a_fight_ends_it_at_once(monkeypatch, begins):
    around = Around(monkeypatch)
    around.bar, around.hp = (180, {}) if begins == 'bar' else (None, {180: .9})
    look = around.round()
    assert look.end == 'fight' and not look.whole and around.at == 180 and not around.set


def test_her_hp_misread_on_one_picture(monkeypatch):
    around = Around(monkeypatch)
    around.hp, around.after = {180: .5}, {180: 1.}
    assert around.round().whole


@pytest.mark.parametrize('rows', ['_LEFT', '_PLATE_GONE'])
def test_one_that_only_a_record_knows_is_not_handed_over(monkeypatch, rows):
    around = Around(monkeypatch)
    monkeypatch.setattr(special, rows, [])
    special.special_left_add(100000, (10., 40.), rows=getattr(special, rows))
    around.ui.minimap.plane, around.finds = 100000, False
    around.ui._special_hits, around.ui.special_once = 0, None
    around.ui.is_special_here = lambda: special.SpecialWatch.is_special_here(around.ui, census=False)
    look = around.round()
    # No turn, no search
    assert look.end == 'near' and look.sign is None and look.wary and not look.sides and not around.watched


@pytest.mark.parametrize('here, at', [(True, None), (False, 180)])
def test_a_sign_that_went_out(monkeypatch, here, at):
    around = Around(monkeypatch)
    around.ui.is_special_here, around.marker, around.finds = lambda: here, at, False
    look = around.round()
    # The view is to the front again, and nothing is struck
    assert look.end == 'near' and look.sign is None and look.wary and look.back and around.at == 0
    around.finds = True
    assert around.round().sign == ('marker', None)


@pytest.mark.parametrize('turns, took, end, stands, turned_by_the_map', [
    # The second turn did not come: how far she looks aside is not known by the turns any more
    ([Turned(90., True), Turned(20., False)], 2., 'turn', 1, [90.]),
    # A slow device: back the short way
    ([], 11., 'time', 1, []),
    # The turn back did not come
    ([Turned(90., True)] * 3 + [Turned(0., False)], 2., '', 3, [90.]),
    # Each fell short, the last one is by what is left
    ([Turned(80., True)] * 3, 2., '', 3, [])])
def test_the_way_back(monkeypatch, turns, took, end, stands, turned_by_the_map):
    around = Around(monkeypatch, turns=turns, took=took)
    look = around.round()
    assert look.end == end and look.back and len(look.sides) == stands and around.set == turned_by_the_map
    assert turned_by_the_map or around.at == 0


def test_the_view_that_does_not_come_back(monkeypatch):
    around = Around(monkeypatch, turns=[Turned(90., True)] * 3 + [Turned(40., True)])
    around.ui.camera_set = lambda bearing, threshold: False
    look = around.round()
    assert not look.back and not look.whole


def visit(monkeypatch, looks, rounds=1, seen=None):
    camp = Camp(monkeypatch, cameras=[90.] * 80)
    monkeypatch.setattr(farm, 'LOOK_ROUNDS', rounds)

    def around():
        camp.done.append('round')
        camp.now += 8.
        look = seen or LookRound(place=(10., 20.), sides=[(90, camp.now - 6.)], back=True)
        return look

    camp.ui.look_round = around
    camp.ui.look_round_struck = lambda look: camp.done.append('struck' if look else 'struck unseen')
    return camp, lambda: camp.visit(*looks)


def test_before_the_lock_on_and_only_once(monkeypatch):
    camp, go = visit(monkeypatch, [{OVER: OWN}] * 9)
    done = go()
    assert done[:2] == ['round', 'lock'] and done.count('round') == 1
    assert done.count('struck') == 1 and done.index('struck') == done.index('attack') - 1
    # What a turn showed is not hit unread
    assert camp.ui._particle_since > 100.


def test_no_look_behind_her_without_a_kibo_of_the_camp(monkeypatch):
    _, go = visit(monkeypatch, [{}] * 4)
    assert 'round' not in go()


@pytest.mark.parametrize('sign, stop', [
    (('name', SpecialNamed('SPECIAL', True, 200.)), ('name', 'SPECIAL')), (('marker', None), ('marker', 10., 20.))])
def test_a_special_one_ends_the_camp(monkeypatch, sign, stop):
    camp, go = visit(monkeypatch, [{OVER: OWN}] * 3, seen=LookRound(end='sign', sign=sign))
    with pytest.raises(farm.ParticleSpecialStop) as stopped:
        go()
    assert stopped.value.args[0][:len(stop)] == stop and camp.done == ['round']


@pytest.mark.parametrize('why', ['word', 'colour'])
@pytest.mark.parametrize('stays', [True, False])
def test_what_may_be_a_special_one_holds_the_strike(monkeypatch, why, stays):
    looks = [LookRound(place=(10., 20.), back=True, unread=[SidePlate(180, OVER, .8, why, '')])] * (1 + stays) + [
        LookRound(place=(10., 20.), back=True)]
    camp, go = visit(monkeypatch, [{OVER: OWN}] * 60)
    camp.ui.look_round = lambda: (camp.done.append('round'), looks.pop(0))[1]
    done = go()
    # Another look after the time of a plate that is not read. Still there: never
    assert done[0] == 'round' and done.count('round') == 2 and ('attack' in done) is not stays


def test_one_known_near_here_is_not_searched_for(monkeypatch):
    camp, go = visit(monkeypatch, [{OVER: OWN}] * 60, seen=LookRound(end='near', back=True))
    assert 'attack' not in go() and camp.done.count('round') <= 2


def test_what_is_not_read_there_holds_nothing_yet(monkeypatch):
    look = LookRound(place=(10., 20.), sides=[(90, 100.)], back=True, unread=[SidePlate(180, OVER, 2., 'text', '')])
    camp, go = visit(monkeypatch, [{OVER: OWN}] * 9, seen=look)
    assert 'attack' in go() and not camp.ui._field_kibo_at


def test_ages_at_the_strike(monkeypatch):
    around, lines = Around(monkeypatch), []
    monkeypatch.setattr(look_round.logger, 'attr', lambda name, text: lines.append((name, text)))
    look = around.round()
    around.ui.look_round_struck(look)
    around.ui.look_round_struck(None)
    assert lines[1][0] == 'LookRoundStrike' and lines[1][1].startswith('90: 6.0s, 180: 4.0s, 270: 2.0s, 0.0 m')
    assert LookRound().metres((0., 0.)) == math.inf and not LookRound(back=True).is_valid(None)
    assert field.FieldWorldGuard.look_round is look_round.LookRoundMixin.look_round
