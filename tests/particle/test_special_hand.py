"""A special kibo that its plate tells at a camp is handed to the catch, as one that its marker shows"""
from types import SimpleNamespace

import numpy as np
import pytest

from tasks.combat import field
from tasks.combat.field import SpecialNamed
from tasks.explore.minigames import challenge_plates
from tasks.kibo import special
from tasks.kibo.plate import KiboPlate
from tasks.particle import farm
from tests.particle.test_gate import CAMP, OVER, _ui

PLATE = KiboPlate((700, 200), .8, 1.2, level=True)
WORD = SpecialNamed('SPECIAL', True, 95., PLATE, 1.)
TAGGED = SpecialNamed('星彩火花雀', False, 95., PLATE, 1.)
RARE = SpecialNamed('星云伊欧', False, 95., PLATE, 1.)


@pytest.fixture
def camp(monkeypatch):
    """`again`: (icon, size, text, why, frame_time) of the plate on the picture after the one that was read"""
    ui = _ui(monkeypatch)
    ui.log, ui.end, ui.fights, ui.calm, ui.again, ui.marker = [], 'caught', False, True, None, None
    ui.again_fights = False
    monkeypatch.setattr(special, '_LEFT', [])
    monkeypatch.setattr(special, '_PLATE_GONE', [])

    def screenshot():
        if ui.again is not None:
            ui.device.frame_time = ui.again[4]

    def leave():
        ui.log.append('leave')
        ui.fights = not ui.calm or ui.again_fights
        return ui.calm

    def spot(name, bearing, word=False):
        ui.log.append((name, bearing, word))
        return ui.end

    ui.device.screenshot, ui.device.screenshot_interval_set = screenshot, lambda *args: None
    ui.loop = lambda timeout: [None] * 2
    ui.control_release = lambda: ui.log.append('release')
    ui.field_kibo_away = lambda: ui.log.append('away')
    ui.special_after_fight, ui.particle_let_go = lambda: ui.marker, lambda: None
    ui.field_leave_combat, ui.special_plate_spot, ui.is_special_hidden = leave, spot, lambda: ui.fights
    ui.field_plates_shown = lambda: [KiboPlate(ui.again[0], .8, ui.again[1])] if ui.again else []
    monkeypatch.setattr(field, 'guard_missed', lambda image, area, known: [])
    monkeypatch.setattr(field, 'plate_scale', lambda image, plate: plate.scale)
    monkeypatch.setattr(field, 'plate_word', lambda image, plate: '')
    monkeypatch.setattr(field, 'plate_ordinary', lambda image, plate: ui.again[2:4])
    return ui


def visit(ui, named):
    """What is done after the first thing, which is to let go of every button"""
    def fight(provoke):
        with ui.particle_gate(CAMP):
            raise farm.ParticleSpecialStop(('name', named.name), named)

    ui.field_fight = fight
    assert ui.particle_camp_fight(CAMP, provoke=True) == 'special'
    # special_look() of the catch is not to end in the same stop once more
    assert ui._particle_gate is None and ui.log[0] == 'release'
    return [step for step in ui.log if step != 'release']


@pytest.mark.parametrize('end, away, left', [('caught', [], 0), ('gone', [], 1), ('left', ['away'], 0)])
def test_the_word_goes_to_the_catch(camp, end, away, left):
    camp.end = end
    assert visit(camp, WORD) == [('SPECIAL', 95., True), *away]
    # Gone is no proof without its marker: nothing is struck and nothing searched here for a while
    # A marker that shows there later is not one that was left
    assert not special._LEFT and len(special._PLATE_GONE) == left


@pytest.mark.parametrize('again, sure', [
    (((710, 210), 1.2, '星彩火花雀', 'special', 2.), True),
    # The same picture once more, another place, another size, an ordinary name, nothing read, no plate
    (((710, 210), 1.2, '星彩火花雀', 'special', 1.), False),
    (((300, 210), 1.2, '星彩火花雀', 'special', 2.), False),
    (((710, 210), 2.4, '星彩火花雀', 'special', 2.), False),
    (((710, 210), 1.2, '火花雀', '', 2.), False), (((710, 210), 1.2, '', 'text', 2.), False), (None, False)])
def test_a_name_alone_is_read_on_two_pictures(camp, again, sure):
    camp.again = again
    camp._field_kibo_at = camp._field_special_at = 0.
    assert visit(camp, TAGGED) == ([('星彩火花雀', pytest.approx(95.5, abs=6), False)] if sure else ['away'])
    # On the way to a camp the walk goes on: no strike there right after it
    assert (camp._field_kibo_at > 0, camp._field_special_at > 0) == (not sure, not sure)


@pytest.mark.parametrize('text, handed', [('星彩星云伊欧', '星彩星云伊欧'), ('星云伊欧', None)])
def test_the_tag_before_the_name_of_a_rare_one_is_not_lost(camp, text, handed):
    # Without it on the second picture it would be a plain 珍迹 one, that may be weakened
    camp.again = (710, 210), 1.2, text, 'special', 2.
    done = visit(camp, SpecialNamed('星彩星云伊欧', False, 95., PLATE, 1.))
    assert done == ['away'] if handed is None else done[0][0] == handed and not done[0][2]


def test_a_marker_after_the_fight_makes_it_no_plain_rare_one(camp):
    camp.fights, camp.marker = True, SimpleNamespace()
    assert visit(camp, RARE) == ['leave', ('SPECIAL', None, True)]


@pytest.mark.parametrize('fights, calm, done', [
    (False, True, [('星云伊欧', 95., False)]),
    # She ran, where it was is behind her now
    (True, True, ['leave', ('星云伊欧', None, False)]), (True, False, ['leave', 'away'])])
def test_a_fight_is_left_before_a_rare_one(camp, fights, calm, done):
    camp.fights, camp.calm = fights, calm
    assert visit(camp, RARE) == done


def test_no_plain_rare_one_while_a_fight_hides_its_marker(camp):
    # The next one attacks before the marker had the time to show again
    camp.fights = camp.again_fights = True
    assert visit(camp, RARE) == ['leave', 'away']


def test_the_catch_of_the_others_leaves_the_fight_itself(camp):
    camp.fights = True
    assert visit(camp, WORD) == [('SPECIAL', 95., True)]


@pytest.mark.parametrize('starting', [True, False])
@pytest.mark.parametrize('why, word, stops', [
    ('special', 'special', True), ('special', '', True), ('word', 'word', False), ('colour', '', False),
    ('text', '', False), ('place', '', False)])
def test_what_is_handed_over(monkeypatch, starting, why, word, stops):
    ui = _ui(monkeypatch, plates=[KiboPlate(OVER, 1., level=True)])
    monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: (0, '星彩火花雀', why))
    monkeypatch.setattr(farm, 'lock_star', lambda image: None)
    monkeypatch.setattr(farm, 'plate_name', lambda image, plate: '')
    monkeypatch.setattr(field, 'plate_scale', lambda image, plate: 1.)
    monkeypatch.setattr(field, 'plate_word', lambda image, plate: word)
    ui._field_starting = starting
    with ui.particle_gate(CAMP):
        if not stops:
            # Not read is no sign: it holds back, and nothing is thrown at it
            ui.field_kibo_plates()
            assert not ui._field_own
            return
        with pytest.raises(farm.ParticleSpecialStop) as stop:
            ui.field_kibo_plates()
    named = stop.value.args[1]
    assert (named.name, named.word) == (('SPECIAL', True) if word else ('星彩火花雀', False))
    # The view looks to 90, the plate is near the middle of the picture
    assert named.bearing == pytest.approx(90., abs=5.)


def test_an_overlooked_one_before_the_strike(monkeypatch):
    ui = _ui(monkeypatch)
    monkeypatch.setattr(field.FieldCombat, 'field_start_held', lambda self: '')
    monkeypatch.setattr(field, 'guard_missed', lambda image, area, known: [PLATE])
    monkeypatch.setattr(field, 'plate_ordinary', lambda image, plate: ('火花雀', 'special'))
    monkeypatch.setattr(field, 'plate_scale', lambda image, plate: 1.)
    monkeypatch.setattr(field, 'plate_word', lambda image, plate: 'special')
    monkeypatch.setattr(field, 'save_frame', lambda *args, **kwargs: '')
    ui.particle_last_look, ui.field_plates_shown = lambda: '', lambda: []
    ui.device.image = np.zeros((720, 1280, 3), np.uint8)
    with ui.particle_gate(CAMP), pytest.raises(farm.ParticleSpecialStop) as stop:
        ui.field_start_held()
    assert stop.value.args[1].word and stop.value.args[1].name == 'SPECIAL'


def test_the_place_is_not_known(monkeypatch):
    ui = _ui(monkeypatch)
    ui.minimap.update = lambda image, rotation: SimpleNamespace(camera=None)
    monkeypatch.setattr(field, 'plate_scale', lambda image, plate: 0)
    monkeypatch.setattr(field, 'plate_word', lambda image, plate: 'special')
    named = ui.field_special_named(PLATE, '火花雀')
    assert named.bearing is None and named.plate.scale == 1.2
