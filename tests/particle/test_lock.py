"""Lock-on at a camp before every plate is read: what it needs, and that nothing is hit before they are"""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from tasks.combat import field
from tasks.combat.field import FieldCombat, FieldWorldGuard
from tasks.explore.minigames import challenge_plates
from tasks.kibo.plate import KiboPlate
from tasks.particle import farm, lock
from tasks.particle.farm import ParticleFarm, ParticleSpecialStop
from tasks.particle.keywords import ParticleCamp
from tasks.particle.lock import LOCK_FIGHTS
from tests.particle.test_gate import CAMP

OWN, OTHER, UNREAD = (500156, '火花雀', ''), (500518, '森浮浮', ''), (0, '火', 'text')
WORD, COLOUR, SPECIAL = (0, '火花雀', 'word'), (0, '火花雀', 'colour'), (0, '星彩火花雀', 'special')
# The plate of what the star is on, one beside it, the star at the left edge of its band
OVER, BESIDE, EDGE = (653, 290), (900, 300), (481, 420)
STAR = 640, 400


class Camp:
    """field_fight()'s looks before a fight. Each is {place: reading}, the pictures in between show the same"""

    def __init__(self, monkeypatch, star=STAR, cameras=(90., 90.), fights=()):
        self.done, self.lines, self.seen, self.now = [], {}, {}, 100.
        self.star, self.on, self.cameras, self.visible = star, False, list(cameras), True
        self.ui = ui = ParticleFarm.__new__(ParticleFarm)
        ui.config = SimpleNamespace(SpecialKibo=SimpleNamespace(Unproven='usual'), config_name='test')
        ui.device = SimpleNamespace(image=None, frame_time=None, screenshot=self.picture)
        ui.__dict__['minimap'] = SimpleNamespace(
            plane=100000, position=(10., 20.), minimap_visible=lambda image: self.visible,
            update=lambda image, rotation: SimpleNamespace(camera=self.cameras.pop(0)))
        ui._particle_lock_fights = [list(row) for row in fights]
        ui.special_seen_since = lambda: 0.
        ui.is_field_locked_on = lambda: self.on
        ui.field_special_now = self.special_now
        ui.loop = lambda timeout: [self.picture() for _ in range(3)]
        ui.particle_turn = lambda degree: (self.done.append('turn'), ui.particle_moved())
        ui.joystick_hold = lambda **kwargs: self.done.append('walk')
        ui.particle_closer = lambda: False
        clock = SimpleNamespace(time=lambda: self.now, strftime=lambda form: '')
        for module in (farm, field, lock):
            monkeypatch.setattr(module, 'time', clock)
            monkeypatch.setattr(module, 'lock_star', lambda image: self.star if self.on else None)
        monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: self.seen[plate.icon])
        monkeypatch.setattr(challenge_plates, 'read_labels', lambda image, area=None: [])
        monkeypatch.setattr(challenge_plates, 'special_plates', lambda image: [])
        monkeypatch.setattr(FieldCombat, 'field_kibo_plates', lambda ui: self.plates())
        monkeypatch.setattr(FieldCombat, 'field_tap', lambda ui, button: self.tap())
        monkeypatch.setattr(FieldCombat, 'field_attack', lambda ui, taps=3: self.done.append('attack'))
        monkeypatch.setattr(FieldCombat, 'field_start_held', lambda ui: '')
        monkeypatch.setattr(FieldWorldGuard, 'field_special_kibo', lambda ui: None)
        monkeypatch.setattr(farm, 'in_corridor', lambda *args: False)
        monkeypatch.setattr(farm, 'plate_scale', lambda image, plate: 1.5)
        monkeypatch.setattr(farm.logger, 'attr', lambda name, text: self.lines.update({name: str(text)}))
        self.last = None

    def picture(self):
        self.now += .3
        self.ui.device.image = np.zeros((720, 1280, 3), np.uint8)
        return self.ui.device.image

    def plates(self):
        return [KiboPlate(icon, 1., 1.5, level=True) for icon in self.seen]

    def tap(self):
        self.on = not self.on
        self.done.append('lock' if self.on else 'let go')

    def special_now(self):
        self.picture()
        if self.last is not None:
            self.seen = dict(self.last)
        return False

    def looks(self, *looks, target=CAMP, last=None):
        """
        Args:
            last (dict): What the picture right before a lock-on shows, None for the same as the look
        """
        self.last = last
        with self.ui.particle_gate(target) as self.gate:
            self.ui._field_starting, locked = True, False
            for look in looks:
                self.seen = dict(look)
                self.picture()
                near = self.ui.field_kibo_plates()
                if near:
                    self.ui._field_kibo_at = self.now
                locked = self.ui.field_start(near, locked)
                self.done.append('|')
        return self.done


def test_the_look_that_reads_them_all_attacks(monkeypatch):
    camp = Camp(monkeypatch)
    assert camp.looks({OVER: OWN, BESIDE: UNREAD}, {OVER: OWN, BESIDE: OWN}) == ['lock', '|', 'attack', '|']
    assert camp.ui._particle_locks == 1


def test_no_turn_before_the_lock_on(monkeypatch):
    look = {BESIDE: OWN}
    assert Camp(monkeypatch).looks(look)[0] == 'lock'
    done = Camp(monkeypatch, fights=[()] * LOCK_FIGHTS).looks(look)
    assert 'turn' in done and 'lock' not in done


@pytest.mark.parametrize('looks', [
    [{OVER: OWN, BESIDE: UNREAD}] * 6,
    [{OVER: UNREAD}] * 6,
    # Out of the picture without having been read
    [{OVER: OWN, BESIDE: UNREAD}, {OVER: OWN}, {OVER: OWN}, {OVER: OWN}],
])
def test_nothing_is_hit_before_every_plate_is_read(monkeypatch, looks):
    done = Camp(monkeypatch, cameras=[90.] * 40).looks(*looks)
    assert done[0] == 'lock' and 'attack' not in done


def test_as_before_where_its_kibo_begin_by_themselves(monkeypatch):
    looks = {OVER: OWN, BESIDE: UNREAD}, {OVER: OWN, BESIDE: OWN}
    monkeypatch.setattr(ParticleCamp.instances[CAMP.ref], 'wary', True)
    assert Camp(monkeypatch).looks(*looks) == ['|', 'lock', '|']


def test_the_third_fight_brings_the_order_of_before_back(monkeypatch):
    looks = {OVER: OWN, BESIDE: UNREAD}, {OVER: OWN, BESIDE: OWN}
    assert Camp(monkeypatch, fights=[()] * (LOCK_FIGHTS - 1)).looks(*looks)[0] == 'lock'
    assert Camp(monkeypatch, fights=[()] * LOCK_FIGHTS).looks(*looks) == ['|', 'lock', '|']


@pytest.mark.parametrize('look, last', [
    # What may be the word SPECIAL, and a colour that is not that of an ordinary one: on the look, or on the picture
    # right before the tap
    ({OVER: OWN, BESIDE: WORD}, None),
    ({OVER: OWN, BESIDE: COLOUR}, None),
    ({OVER: OWN, BESIDE: UNREAD}, {OVER: OWN, BESIDE: WORD}),
    ({OVER: OWN, BESIDE: UNREAD}, {OVER: OWN, BESIDE: COLOUR}),
    # Nothing on it to tell, and none of its own here
    ({OVER: OWN, BESIDE: UNREAD}, {}),
])
def test_no_lock_on_beside_what_may_be_special(monkeypatch, look, last):
    assert 'lock' not in Camp(monkeypatch).looks(look, last=last)


def test_no_lock_on_by_a_picture_that_cannot_be_read(monkeypatch):
    camp = Camp(monkeypatch)
    camp.visible = False
    assert 'lock' not in camp.looks({OVER: OWN, BESIDE: UNREAD})


def test_a_special_name_right_before_the_tap_ends_the_camp(monkeypatch):
    camp = Camp(monkeypatch)
    with pytest.raises(ParticleSpecialStop):
        camp.looks({OVER: OWN, BESIDE: UNREAD}, last={OVER: OWN, BESIDE: SPECIAL})
    assert not camp.done


def test_one_of_no_camp_is_let_go_at_once(monkeypatch):
    camp = Camp(monkeypatch)
    look = {OVER: OTHER, BESIDE: UNREAD}
    done = camp.looks({OVER: UNREAD, BESIDE: UNREAD}, look, look, look)
    assert done[:4] == ['lock', '|', 'let go', '|'] and done.count('lock') == 1 and camp.ui._field_idle


@pytest.mark.parametrize('star, cameras, places', [
    (STAR, (90., 93.), {BESIDE}),
    # The view turned until the star was in the picture, how far the minimap tells
    (EDGE, (90., 75.), {(964, 292)}),
    (STAR, (90., 75.), {(964, 292)}),
    (STAR, (90., 84.), {(926, 297)}),
    (EDGE, (None, 75.), {(None, None)}),
])
def test_where_a_plate_is_after_a_lock_on(monkeypatch, star, cameras, places):
    camp = Camp(monkeypatch, star=star, cameras=cameras)
    camp.looks({BESIDE: UNREAD}, {})
    assert {(plate.x, plate.y) for plate in camp.ui._particle_unsure} == places


@pytest.mark.parametrize('calm, known, moved, struck, leaves, counts', [
    # Not every plate was read when it began
    (1., False, False, False, True, True),
    (1., True, False, False, False, True),
    (5., False, False, False, False, True),
    (12., False, False, False, False, False),
    # She walked since, or hit
    (1., False, True, False, True, False),
    (1., False, False, True, False, False),
])
def test_a_fight_after_a_lock_on(monkeypatch, tmp_path, calm, known, moved, struck, leaves, counts):
    monkeypatch.setattr(lock, 'ConfigFile', lambda config, name: SimpleNamespace(
        save=lambda data: (tmp_path / name).write_text(json.dumps(data))))
    camp = Camp(monkeypatch)
    with camp.ui.particle_gate(CAMP):
        ui = camp.ui
        ui._particle_lock_at, ui._particle_lock_still = 100., not moved
        ui._particle_known = (99., True), (100. + calm, known), (100. + calm + 1., False)
        ui._field_calm_at = 100. + calm
        ui._particle_hit_at = 101. if struck else 0.
        assert ui.is_field_lock_fight() == leaves
        assert len(ui._particle_lock_fights) == counts == (tmp_path / 'lock_fights').exists()
        assert ('ParticleLockFight' in camp.lines) == (not struck and calm < 10)


def test_which_camps_begin_by_themselves():
    wary = {camp.cn for camp in ParticleCamp.instances.values() if camp.wary}
    assert {'嘻哈蝠', '黑白无安/小黑小白', '迅狼'} <= wary
    assert not wary & {'雾粘蛙', '小黑小白', '火花雀', '木兜兜'}
