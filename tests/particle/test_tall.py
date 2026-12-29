"""
A tall kibo right next to her: its plate is above the picture, and so is the word SPECIAL. As on 12-28 08:58, when the
hit landed on a 小黑小白 whose plate only the look right before the hit had shown.
"""
import math
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from assets.kibo.plate.asset import KIBO_PLATE_LEVEL
from module.base.base import get_button
from tasks.combat import field
from tasks.combat.field import FieldCombat
from tasks.kibo import plate as plate_module, plate_view
from tasks.kibo.plate import KiboPlate
from tasks.particle import farm
from tests.particle.test_gate import CAMP
from tests.particle.test_lock import OVER, OWN, SPECIAL, UNREAD, Camp

# The plate of the one next to her, large and near the top, one farther off that comes near its place, and one beside
NEAR, FAR_NEAR_IT, BESIDE = (470, 100), (500, 160), (900, 300)
SIZE = {NEAR: 2.4}


@pytest.fixture
def camp(monkeypatch):
    camp = Camp(monkeypatch, cameras=[90.] * 80)
    camp.sizes = dict(SIZE)
    monkeypatch.setattr(farm, 'plate_scale', lambda image, plate: camp.sizes.get(plate.icon, 1.1))
    # What the picture right before the hit shows, once for each
    camp.last_ones = []

    def held(ui):
        camp.picture()
        if camp.last_ones:
            seen, why = camp.last_ones.pop(0)
            camp.seen = dict(seen)
            return why
        return ''

    monkeypatch.setattr(FieldCombat, 'field_start_held', held)
    return camp


def attacks(camp, *looks):
    """Strikes on each of these looks, 1.3 s apart, with the lock on from the start"""
    ui, done = camp.ui, []
    with ui.particle_gate(CAMP):
        ui._field_starting = camp.on = locked = True
        for look in looks:
            camp.seen, before = dict(look), camp.done.count('attack')
            camp.picture()
            camp.now += 1.
            near = ui.field_kibo_plates()
            if near:
                ui._field_kibo_at = camp.now
            camp.on = True
            ui.field_start(near, locked)
            done.append(camp.done.count('attack') - before)
    return done


def test_one_that_every_look_reads_is_struck(camp):
    assert attacks(camp, {OVER: OWN}, {OVER: OWN}) == [1, 1]


@pytest.mark.parametrize('why', ['new plate', 'word', ''])
def test_a_plate_that_only_the_last_picture_shows(camp, why):
    """It is above the picture on every look after it: the one farther off says nothing about it"""
    camp.last_ones = [({OVER: OWN, NEAR: UNREAD}, why)]
    done = attacks(camp, *[{OVER: OWN}] * 20)
    # KIBO_QUIET seconds
    assert done[:14] == [0] * 14 and sum(done[17:]) == 3


def test_a_plain_name_that_had_no_time_to_show_its_word(camp):
    """The word SPECIAL comes a moment after the plate, and a 闪光 kibo has the plain name"""
    camp.last_ones = [({OVER: OWN, NEAR: OWN}, 'new plate')]
    assert not sum(attacks(camp, *[{OVER: OWN}] * 14))


def test_a_plain_name_on_a_look_that_is_gone_on_the_next(camp):
    # Only the plate beside it holds the first look back
    looks = {OVER: OWN, NEAR: OWN, BESIDE: UNREAD}, *[{OVER: OWN, BESIDE: OWN}] * 12
    assert not sum(attacks(camp, *looks))
    camp.done.clear()
    assert sum(attacks(camp, looks[0], *[{OVER: OWN, NEAR: OWN, BESIDE: OWN}] * 12)) > 6


def test_a_plain_name_on_the_look_that_is_gone_right_before_the_hit(camp):
    """Nothing holds the look back, and the plate leaves through the top while she waits for the word"""
    camp.last_ones = [({OVER: OWN}, '')]
    assert not sum(attacks(camp, {OVER: OWN, NEAR: OWN}, *[{OVER: OWN}] * 14))
    assert camp.ui._particle_held == {'a plate is gone': 1}


@pytest.mark.parametrize('size, struck', [(1.1, False), (2.2, True)])
def test_the_plate_of_one_farther_off_is_not_the_one_that_is_gone(camp, size, struck):
    camp.sizes[FAR_NEAR_IT] = size
    camp.last_ones = [({OVER: OWN, FAR_NEAR_IT: OWN}, '')]
    assert bool(attacks(camp, {OVER: OWN, NEAR: OWN})[0]) == struck


def test_a_plate_that_stays_is_read_and_struck_soon(camp):
    camp.last_ones = [({OVER: OWN, NEAR: UNREAD}, 'new plate')]
    done = attacks(camp, *[{OVER: OWN, NEAR: OWN}] * 5)
    assert done[0] == 0 and sum(done) >= 2


@pytest.mark.parametrize('near, size, struck', [(2.4, 1.1, False), (2.4, 2.2, True), (0, 1.1, False), (2.4, 0, False)])
def test_the_plate_of_one_farther_off_does_not_answer_for_it(camp, near, size, struck):
    """Within UNSURE_PX of the place, look after look, but the plate is only half as large, or nobody knows"""
    camp.sizes = {NEAR: near, FAR_NEAR_IT: size}
    done = attacks(camp, {OVER: OWN, NEAR: UNREAD}, *[{OVER: OWN, FAR_NEAR_IT: OWN}] * 8)
    assert bool(sum(done)) == struck


def test_one_look_is_not_enough_for_a_plate_near_the_top(camp):
    camp.sizes[NEAR] = 1.1
    assert attacks(camp, {OVER: OWN, NEAR: UNREAD}, {OVER: OWN, NEAR: OWN}, {OVER: OWN, NEAR: OWN}) == [0, 0, 1]


def test_the_lock_went_over_to_another_one(camp, monkeypatch):
    """The look has the plate under the star, the picture right before the hit has the star elsewhere"""
    def held(ui):
        camp.picture()
        camp.star = 1000, 420
        return ''

    monkeypatch.setattr(FieldCombat, 'field_start_held', held)
    assert attacks(camp, {OVER: OWN}) == [0] and camp.ui._particle_held == {'its own not locked on': 1}


def test_a_special_name_on_the_last_picture_ends_the_camp(camp):
    camp.last_ones = [({OVER: OWN, NEAR: SPECIAL}, 'new plate')]
    with pytest.raises(farm.ParticleSpecialStop):
        attacks(camp, {OVER: OWN})
    assert 'attack' not in camp.done


@pytest.mark.parametrize('last', [False, True])
@pytest.mark.parametrize('why', ['text', 'icon', 'size'])
def test_an_unread_plate_where_the_camp_stands_is_gone(camp, monkeypatch, why, last):
    """Towards the camp such a plate holds nothing back while it is there, it may be one of its own"""
    monkeypatch.setattr(farm, 'in_corridor', lambda *args: True)
    looks = {OVER: OWN, NEAR: (0, '', why)}, *[{OVER: OWN}] * 14
    if last:
        # Gone on the picture right before the hit, that of a look that has nothing unread itself
        looks, camp.last_ones = ({OVER: OWN},) * 15, [({OVER: OWN, NEAR: (0, '', why)}, '')]
    assert not sum(attacks(camp, *looks))


@pytest.mark.parametrize('size, struck', [(2.4, 0), (1.1, 0), (2.5, 3)])
def test_a_plate_at_the_place_of_another_one_that_was_not_read(camp, monkeypatch, size, struck):
    """One not read is waited for already, one of another size comes to its place and is gone: it has its own time"""
    first, second = (470, 100), (480, 110)
    camp.sizes.update({first: 2.4, second: size})
    ui = camp.ui
    with ui.particle_gate(CAMP):
        ui._particle_unsure = farm.UnsurePlate(*first, 1, camp.now, camp.now, 2.4, high=True),
        camp.now += 5.
        camp.seen = {second: OWN}
        camp.picture()
        seen = camp.plates()
        monkeypatch.setattr(ui._particle_gate, 'is_proven', lambda image, plates: False)
        ui.particle_new_look(seen)
        new = ui._particle_new
        assert len(new) == (size == 1.1) and all(plate.at == camp.now for plate in new)


# The plate of the 小黑小白 beside her of 12-28 19:17:15, its icon 11 px below the edge of the picture, and one before
# her, from 10:43:59
BESIDE_HER, BEFORE_HER = ((479, 11), 2.8), ((561, 4), 1.71)


@pytest.mark.parametrize('place, size', [BESIDE_HER, BEFORE_HER])
@pytest.mark.parametrize('why', ['text', 'edge', 'icon', 'word'])
def test_no_lock_on_while_a_plate_is_over_the_top(camp, place, size, why):
    camp.sizes[place] = size
    camp.looks({OVER: OWN, place: (0, '', why)})
    assert not camp.ui.is_particle_lock_ready() and 'lock' not in camp.done


def test_lock_on_with_another_one_that_is_not_read(camp):
    assert camp.looks({OVER: OWN, BESIDE: UNREAD})[0] == 'lock'


@pytest.mark.parametrize('place, size, turned', [(*BESIDE_HER, 1), (*BEFORE_HER, 0)])
def test_a_plate_over_the_top_is_turned_to_where_that_shows_it(camp, place, size, turned):
    camp.sizes[place] = size
    done = attacks(camp, {OVER: OWN, place: (0, '', 'edge')}, *[{OVER: OWN}] * 20)
    assert camp.done.count('turn') == turned
    # KIBO_QUIET seconds
    assert done[:14] == [0] * 14


@pytest.mark.parametrize('icon, size, topped, kept', [
    (*BESIDE_HER, True, False), (*BEFORE_HER, True, True), ((749, 28), 2.6, True, False),
    ((1248, 15), 3.22, True, False),
    # The word above it is in the picture
    ((640, 60), 2.8, False, False), ((640, 20), 1., False, False), ((640, 18), 1., True, True),
    # Of unknown size it may be as large as one beside her, and a turn may help
    ((640, 18), 0, True, False), ((640, 60), 0, True, False), ((640, 70), 0, False, False)])
def test_which_plates_are_over_the_top(icon, size, topped, kept):
    assert plate_view.is_plate_topped(icon, size) is topped
    assert plate_view.is_plate_kept_up(icon, size, plate_view.OPEN_X) is kept


def test_a_plate_is_looked_for_up_to_the_edge(monkeypatch):
    """The template of 「Lv.」 where the picture of 12-28 19:17:15 has it, that one shows the account"""
    button = get_button(KIBO_PLATE_LEVEL).templates[0]
    text = cv2.resize(button.image_luma, None, fx=2.8 * plate_module.LEVEL_FAR, fy=2.8 * plate_module.LEVEL_FAR)
    x, y = (int(at - off * 2.8 - side / 2) for at, off, side in zip(
        BESIDE_HER[0], plate_module.LEVEL_ICON, text.shape[1::-1]))
    image = np.full((720, 1280, 3), 40, np.uint8)
    image[max(y, 0):y + text.shape[0], x:x + text.shape[1]] = text[max(-y, 0):, :, None]
    ui = FieldCombat.__new__(FieldCombat)
    ui.device = SimpleNamespace(image=image)
    # Only before a fight: in one the bar of a boss stands up there, and nothing is to wait for it
    assert ui.field_kibo_plates() == []
    ui._field_starting = True
    plate, = ui.field_kibo_plates()
    assert max(abs(at - to) for at, to in zip(plate.icon, BESIDE_HER[0])) <= 6 and 2.3 <= plate.scale <= 3.3


def overlooked(plate_size):
    return KiboPlate((1145, 191), .7, scale=plate_size, level=True)


@pytest.mark.parametrize('size, why, struck', [
    (1.2, 'text', False), (1.2, 'special', False), (1.2, '', True),
    # Beside the camera, so large that no word before the name was ever seen on one
    (3.5, '', False)])
def test_a_plate_that_every_look_overlooked(camp, monkeypatch, size, why, struck):
    kept, first = [], [True]

    def missed(image, area, known):
        assert area[:2] == (0, 0) and [plate.icon for plate in known] == [OVER]
        return [overlooked(size)] if first and first.pop() else []

    monkeypatch.setattr(field, 'guard_missed', missed)
    monkeypatch.setattr(field, 'plate_ordinary', lambda image, plate: ('小黑小白', why))
    monkeypatch.setattr(field, 'save_frame', lambda *args, **kwargs: kept.append(args[1:]))
    monkeypatch.setattr(camp.ui, 'field_plates_shown', camp.plates)
    done = attacks(camp, *[{OVER: OWN}] * 20)
    if struck:
        assert sum(done) == 20 and not kept
        return
    # KIBO_QUIET seconds, and it is never one of the plates of a look
    assert done[:14] == [0] * 14 and sum(done[17:]) == 3 and len(kept) == 1
    assert camp.ui._particle_held == {'special' if why == 'special' else 'overlooked': 1, 'hit': sum(done)}


def test_others_that_are_read_do_not_end_the_time_of_one_that_was_overlooked(camp, monkeypatch):
    first = [True]
    monkeypatch.setattr(field, 'guard_missed',
                        lambda *args, **kwargs: [overlooked(3.5)] if first and first.pop() else [])
    monkeypatch.setattr(field, 'plate_ordinary', lambda image, plate: ('', 'text'))
    monkeypatch.setattr(field, 'save_frame', lambda *args, **kwargs: '')
    monkeypatch.setattr(camp.ui, 'field_plates_shown', camp.plates)
    # One beside it is not read on the second look and is on those after it
    done = attacks(camp, {OVER: OWN}, {OVER: OWN, BESIDE: UNREAD}, *[{OVER: OWN, BESIDE: OWN}] * 18)
    assert done[:14] == [0] * 14 and sum(done[17:]) == 3


def picture(size, icon):
    """The template of 「Lv.」 at a size"""
    text = cv2.resize(get_button(KIBO_PLATE_LEVEL).templates[0].image_luma, None,
                      fx=size * plate_module.LEVEL_FAR, fy=size * plate_module.LEVEL_FAR)
    x, y = (int(at - off * size - side / 2) for at, off, side in zip(icon, plate_module.LEVEL_ICON, text.shape[1::-1]))
    image = np.full((720, 1280, 3), 40, np.uint8)
    image[y:y + text.shape[0], x:x + text.shape[1]] = text[:, :, None]
    return image


@pytest.mark.parametrize('size', [3.95, 4.5])
def test_a_plate_beside_the_camera(size):
    """Larger than those a look before a fight finds (3.5, 12-29 10:34:02)"""
    image, icon = picture(size, (1145, 191)), (1145, 191)
    assert plate_module.guard_levels(image, area=field.KIBO_START_AREA) == []
    plate, = plate_module.guard_missed(image, area=field.KIBO_START_AREA)
    assert math.dist(plate.icon, icon) <= 6 * size and abs(plate.scale / size - 1) < .15
    assert plate_module.guard_missed(image, area=field.KIBO_START_AREA, known=[plate]) == []
