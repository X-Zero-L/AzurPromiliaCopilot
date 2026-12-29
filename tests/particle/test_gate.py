"""Plates at a particle camp: the camp's own kibo are targets, other kibo pause, a special kibo stops the camp."""
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from tasks.combat import field
from tasks.combat.field import FieldCombat, FieldWorldGuard
from tasks.explore.minigames import challenge_plates
from tasks.explore.minigames.camp_labels import Label
from tasks.kibo.keywords.rare_spot import RARE_SPOTS
from tasks.kibo.plate import KiboPlate
from tasks.map.control.joystick import Turned
from tasks.map.route.target import RouteTarget
from tasks.map.world.world import SKIP
from tasks.particle import farm
from tasks.particle.farm import ParticleFarm
from tasks.particle.lock import LOCK_FIGHTS
from tasks.particle.plan import ParticleGain

# Camp 5012 of 火花雀 (500156) on 新芽山谷
CAMP = RouteTarget(position=(10., 20.), kind='enemy_fixed', object_id=1, spawner=99015, plane=100000, ref=5012,
                   reborn='6|600')
# Its own kibo: Lv.12 火花雀, the card icon right of the tag
OWN = Label(12, '火花雀', 700, 180, 18), KiboPlate((746, 188), .8)
# One character misread (edit distance 1) still names it
OWN_MISREAD = Label(12, '火花鹊', 700, 180, 18), KiboPlate((746, 188), .8)
OWN_CUT = Label(12, '火花', 700, 180, 18), KiboPlate((746, 188), .8)
# Another kibo next to the camp
OTHER = Label(31, '小夜蝠', 700, 180, 18), KiboPlate((746, 188), .8)
# A plate whose tag was not read
UNTAGGED = KiboPlate((746, 188), .8)


def _ui(monkeypatch, labels=(), plates=(), special=None, corridor=True, species=(), unproven='usual', clear=False):
    ui = ParticleFarm.__new__(ParticleFarm)
    ui.config = SimpleNamespace(SpecialKibo=SimpleNamespace(Unproven=unproven))
    ui.device = SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8), frame_time=None, screenshot=lambda: None)
    ui.raw = list(plates)
    ui.special = special
    monkeypatch.setattr(challenge_plates, 'read_labels', Mock(side_effect=lambda image, area=None: list(labels)))
    monkeypatch.setattr(challenge_plates, 'plate_reading',
                        lambda image, plate, names: (dict(species).get(plate.icon, 0), '', ''))
    monkeypatch.setattr(FieldCombat, 'field_kibo_plates', lambda self: list(self.raw))
    monkeypatch.setattr(FieldWorldGuard, 'field_special_kibo', lambda self: self.special)
    monkeypatch.setattr(farm, 'in_corridor', lambda ui, target, guard, plate: corridor)
    # The looks of the way: tests/kibo/test_special_seen.py
    ui.clear, ui.ago = clear, 0.
    # Lock-on waits for every plate here, tests/particle/test_lock.py is about the camps where it does not
    ui._particle_lock_fights = [[]] * LOCK_FIGHTS
    # The scan before a camp shows nothing, see _scan()
    ui.special_clear_scan = lambda: True
    # The view stands still at a lock-on
    ui.__dict__['minimap'] = SimpleNamespace(plane=100000, position=(10., 20.),
                                             update=lambda image, rotation: SimpleNamespace(camera=90.))
    monkeypatch.setattr(ParticleFarm, 'special_seen_since',
                        lambda self: farm.time.time() - self.ago if self.clear else 0.)
    return ui


@pytest.mark.parametrize('tags,corridor,kept', [
    ([OWN], True, False),
    ([OWN_MISREAD], True, False),
    ([OWN_CUT], True, False),
    ([OTHER], True, True),
    # No readable tag: a target only inside the camp's spawn corridor
    ([(None, UNTAGGED)], True, False),
    ([(None, UNTAGGED)], False, True),
    ([OWN, (None, KiboPlate((300, 300), .8))], True, False),
])
def test_camp_plates(monkeypatch, tags, corridor, kept):
    labels = [label for label, _ in tags if label is not None]
    plates = [plate for _, plate in tags]
    ui = _ui(monkeypatch, labels, plates, corridor=corridor)
    # Away from a camp every plate keeps FieldCombat's guard
    assert ui.field_kibo_plates() == plates
    with ui.particle_gate(CAMP) as gate:
        assert gate.confirmed and set(gate.names.values()) == {500156}
        assert ui.field_kibo_plates() == (plates if kept else [])
        # A tag alone is no proof, a hidden 异色 before the name would not show in it
        assert not ui._field_own
    assert ui._particle_gate is None
    assert ui.field_kibo_plates() == plates


# Next to the crosshair, and farther off
NEAR, FAR = (660, 320), (300, 200)


@pytest.mark.parametrize('species,kept,own', [
    ({NEAR: 500156}, [], True),
    ({NEAR: 500156, FAR: 500156}, [], True),
    # One that is not read, or has a tag before its name
    ({NEAR: 500156, FAR: 0}, [], False),
    ({NEAR: 0, FAR: 500156}, [], False),
    # An ordinary kibo of another species beside the camp, and one that lock-on would take
    ({NEAR: 500156, FAR: 500518}, [], True),
    ({NEAR: 500518, FAR: 500156}, [], False),
    ({NEAR: 500518}, [], False),
])
def test_what_a_camp_may_attack(monkeypatch, species, kept, own):
    ui = _ui(monkeypatch, plates=[KiboPlate(icon, 1.) for icon in species], species=species)
    with ui.particle_gate(CAMP) as gate:
        assert ui.field_kibo_plates() == kept and ui._field_own == own
        assert gate.nearest[0] == {500156: '火花雀', 500518: '森浮浮', 0: '?'}[species.get(NEAR, 0)]


@pytest.mark.parametrize('species,own', [
    ({NEAR: 500156, FAR: 500156}, True), ({NEAR: 500156, FAR: 500518}, False)])
def test_no_other_kibo_near_under_strict(monkeypatch, species, own):
    ui = _ui(monkeypatch, plates=[KiboPlate(icon, 1.) for icon in species], species=species, unproven='strict')
    with ui.particle_gate(CAMP):
        assert ui.field_kibo_plates() == [] and ui._field_own == own


def test_a_frame_of_what_was_locked(monkeypatch):
    ui = _ui(monkeypatch, plates=[KiboPlate(NEAR, 1.)], species={NEAR: 500156})
    frames = []
    monkeypatch.setattr(farm, 'save_frame', lambda image, folder, name: frames.append((image[0, 0, 0], name)))
    ui.field_special_now = lambda: False
    ui.field_tap = ui.field_attack = lambda *args: None
    ui.is_field_locked_on = lambda: False
    ui.loop = lambda timeout: ()
    with ui.particle_gate(CAMP):
        for look, locked in enumerate((False, True, True)):
            ui.device.image[:] = look
            assert ui.field_start(ui.field_kibo_plates(), locked)
        # A picture takes longer to write than a look: not while the fight is started
        assert not frames
    ui.particle_sheet_keep(CAMP)
    (first, name), = frames
    assert first == 1 and name.endswith('_locked')
    ui.particle_sheet_keep(CAMP)
    assert len(frames) == 1


@pytest.mark.parametrize('read', [0., 7.])
@pytest.mark.parametrize('turned_to', ['own', 'other', 'special'])
def test_what_is_judged_after_a_lock_on_is_a_picture_of_after_the_turn(monkeypatch, turned_to, read):
    """Live 12-23 20:41: the picture came .8 s after the tap, its plates were read 7 s after it"""
    now, done = [100.], []
    ui = _ui(monkeypatch)
    turned = SimpleNamespace(at=0.)

    def screenshot():
        now[0] += .3
        turned.at = now[0]

    def loop(timeout):
        end = now[0] + timeout.limit
        while now[0] < end:
            screenshot()
            yield

    monkeypatch.setattr(field, 'time', SimpleNamespace(time=lambda: now[0]))
    ui.loop, ui.is_field_locked_on, ui.device.screenshot = loop, lambda: False, screenshot
    ui._particle_held = Counter()
    ui.field_special_now = lambda: turned_to == 'special' and turned.at > 101.
    ui.field_tap = lambda *args: done.append(('lock', now[0]))
    ui.field_attack = lambda *args: done.append(('attack', turned.at))
    locked = False
    for _ in range(2):
        # A look of field_fight(): the picture, then its plates
        screenshot()
        ui._field_own = turned.at < 101. or turned_to != 'other'
        now[0] += read
        locked = ui.field_start([], locked)
    assert [name for name, _ in done] == ['lock'] + ['attack'] * (turned_to == 'own')
    assert turned.at - done[0][1] >= field.LOCK_SECONDS


def test_no_gate_outside_camps(monkeypatch):
    ui = _ui(monkeypatch, [OWN[0]], [OWN[1]])
    other = RouteTarget(position=(0., 0.), kind='enemy_fixed', object_id=2, spawner=0, plane=100000, ref=1)
    with ui.particle_gate(other) as gate:
        assert gate is None
        assert ui.field_kibo_plates() == [OWN[1]]


def test_special_kibo_stops_the_camp_at_once(monkeypatch):
    ui = _ui(monkeypatch, [OWN[0]], [OWN[1]])
    ui.combat_enemies = ()
    ui.particle_beaten_on_way = None
    ui.particle_gain = ParticleGain()
    ui.particle_team_ok = lambda: True
    calls = []
    ui.control_release = lambda: calls.append('release')
    ui.field_kibo_away = lambda plates=(): calls.append('away')
    ui.device.screenshot_interval_set = lambda *a: None

    def field_fight(provoke=False, **kw):
        # Mid-fight: the census places a 异色 kibo within 40 m
        calls.append('fight')
        ui.special = ('special_kibo', 12., 18., 0)
        ui.field_special_kibo()
        calls.append('pressed on')
        return 'win'

    ui.field_fight = field_fight
    stop = SimpleNamespace(target=CAMP)
    assert ui.particle_stop(stop) == SKIP
    assert calls == ['fight', 'release', 'away']
    assert ui._particle_gate is None and ui.combat_enemies == ()
    # Outside a camp FieldCombat's own handling stays (steps away, looks again)
    assert ui.field_special_kibo() == ('special_kibo', 12., 18., 0)


def test_a_plate_without_a_tag_in_a_challenge(monkeypatch):
    """T03 / T29 have no corridor: such a plate does not pause the challenge, and it is no proof of an enemy"""
    ui = _ui(monkeypatch, [], [UNTAGGED])
    gate = challenge_plates.PlateGate(None, species=[500156], label='T03')
    gate.confirmed = True
    assert gate.filter(ui, ui.raw) == [] and not gate.own
    monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: (500156, '', ''))
    ui.device.image = ui.device.image.copy()
    assert gate.filter(ui, [OWN[1]]) == [] and gate.own
    assert gate.filter(ui, []) == [] and not gate.own
    # There a kibo of another species pauses by its tag, as before: a far one has none
    monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: (500518, '', ''))
    ui.device.image = ui.device.image.copy()
    assert gate.filter(ui, [OWN[1]]) == [] and not gate.own
    monkeypatch.setattr(challenge_plates, 'read_labels', lambda image, area=None: [OTHER[0]])
    ui.device.image = ui.device.image.copy()
    assert gate.filter(ui, [OTHER[1]]) == [OTHER[1]] and not gate.own


def test_a_sheet_of_the_plates_before_the_fight(monkeypatch):
    """12-23: 7 of 12 camps ended with nothing to fight, and one last frame does not say which plate kept it so"""
    ui = _ui(monkeypatch, [], [OWN[1], UNTAGGED], species={OWN[1].icon: 500156})
    kept, lines = [], []
    monkeypatch.setattr(farm, 'save_sheet', lambda sheet, folder, name, keep: kept.append((sheet, name, keep)) or name)
    monkeypatch.setattr(farm.logger, 'attr', lambda name, text: lines.append((name, text)))
    with ui.particle_gate(CAMP):
        ui.field_kibo_plates()
        assert not ui._particle_looks
        ui._field_starting = True
        ui.field_kibo_plates()
        ui.raw = []
        ui.field_kibo_plates()
    assert not kept
    ui.particle_sheet_keep(CAMP)
    (sheet, _, keep), = kept
    assert len(sheet.cells) == 2 and keep == 30
    assert lines[-1][0] == 'ParticlePlates' and lines[-1][1].startswith('2 looks')
    with ui.particle_gate(CAMP):
        ui.field_kibo_plates()
    ui.particle_sheet_keep(CAMP)
    assert len(kept) == 1 and lines[-1] == ('ParticlePlates', '1 looks, {}, 0 left out, no plate')
    # The team is low: the line alone
    ui.raw = [OWN[1]]
    with ui.particle_gate(CAMP):
        ui.field_kibo_plates()
    ui.particle_sheet_keep(CAMP, write=False)
    assert len(kept) == 1 and lines[-1][1].endswith('not written')


STAR = (640, 400)


def _start(monkeypatch, looks, clock=0., sign=None, **kw):
    """
    field_kibo_plates() before a fight is started, on looks of (species by place of the plate, star of lock-on). On look
    `sign` a sign of a special kibo shows, and is gone on the next picture
    """
    species = {}
    ui = _ui(monkeypatch, species=species, **kw)
    monkeypatch.setattr(challenge_plates, 'plate_reading',
                        lambda image, plate, names: species.get(plate.icon, (0, '', 'text')))
    now = [100.]
    monkeypatch.setattr(farm, 'time', SimpleNamespace(time=lambda: now[0], strftime=lambda form: ''))
    monkeypatch.setattr(field, 'time', farm.time)
    ui.control_release = lambda: None
    ui._field_starting = True
    results = []
    with ui.particle_gate(CAMP):
        # As field_fight() does on a look with a plate that was not read
        ui._field_kibo_at = clock
        for number, (seen, at, seconds) in enumerate(looks):
            now[0] += seconds
            if number == sign:
                ui.special_seen_first()
            species.clear()
            species.update({icon: (kibo, 'name', '') if kibo else (0, '', 'text') for icon, kibo in seen.items()})
            ui.raw = [KiboPlate(icon, 1., level=True) for icon in seen]
            # An empty picture is another one for the readings kept
            ui.device.image = np.zeros((720, 1280, 3), np.uint8)
            monkeypatch.setattr(farm, 'lock_star', lambda image: at)
            results.append((ui.field_kibo_plates(), ui._field_own))
            ui._field_lock_new = False
    return ui, results


# The plate of what wears the star, one beside it, and one next to the crosshair
OVER, BESIDE = (653, 290), (900, 300)
OWN_ID, OTHER_ID = 500156, 500518


@pytest.mark.parametrize('seen, star, own', [
    ({OVER: OWN_ID, BESIDE: OTHER_ID}, STAR, True),
    # Nearest to the crosshair, but another one is locked on
    ({OVER: OWN_ID, BESIDE: OTHER_ID}, (887, 420), False),
    # What is locked on has no plate in the picture
    ({OVER: OWN_ID}, (300, 300), False),
    ({OVER: OWN_ID, BESIDE: 0}, STAR, False),
    ({OVER: OWN_ID}, None, True),
])
def test_the_star_tells_what_an_attack_hits(monkeypatch, seen, star, own):
    _, ((_, result),) = _start(monkeypatch, [(seen, star, 1.)])
    assert result == own


@pytest.mark.parametrize('look, own', [
    (({OVER: OWN_ID}, STAR, 1.), True),
    # Its plate is above the picture, or flickers: it may as well be another one that is locked on now
    (({}, STAR, 1.), False),
    (({BESIDE: OTHER_ID}, STAR, 1.), False),
    (({}, (660, 420), 1.), False),
    # Another place, the lock is gone, or a plate is not read
    (({}, (980, 420), 1.), False),
    (({}, None, 1.), False),
    (({BESIDE: 0}, STAR, 1.), False),
    (({OVER: OTHER_ID}, STAR, 1.), False),
])
def test_what_was_read_on_the_look_before_does_not_count(monkeypatch, look, own):
    _, results = _start(monkeypatch, [({OVER: OWN_ID}, STAR, 1.), look])
    assert [result for _, result in results] == [True, own]


def test_a_new_lock_forgets_the_old_one(monkeypatch):
    ui, _ = _start(monkeypatch, [({OVER: OWN_ID}, STAR, 1.)])
    ui._particle_gate, ui._field_lock_new = SimpleNamespace(own=False, sure=False, locked=0), True
    assert not ui.particle_own_look([], STAR)


@pytest.mark.parametrize('looks, lifted', [
    ([{OVER: OWN_ID}, {OVER: OWN_ID}], True),
    ([{(700, 300): OWN_ID}, {(690, 300): OTHER_ID}], True),
    # One look is enough soon after it, also for the next one that is not read
    ([{OVER: OWN_ID}], True),
    ([{OVER: OWN_ID}, {}, {OVER: OWN_ID}], True),
    ([{OVER: OWN_ID}, {BESIDE: 0}, {BESIDE: OWN_ID}], True),
    # Nothing is seen, or the one that is read is not where it was
    ([{}], False),
    ([{BESIDE: OWN_ID}], False),
    # A plate at another place
    ([{BESIDE: OWN_ID}, {BESIDE: OWN_ID}], False),
])
def test_a_plate_that_is_read_after_all(monkeypatch, looks, lifted):
    ui, _ = _start(monkeypatch, [({OVER: 0}, STAR, 1.)] + [(look, STAR, 1.) for look in looks],
                   clock=1., corridor=False)
    assert (ui._field_kibo_at == 0.) == lifted


# Seconds after the look that did not read it, too many for one look to be enough
LATE = farm.SOON_SECONDS + .5


@pytest.mark.parametrize('apart, needed', [(0., None), (.1, 6), (.3, 3), (.5, 2), (2., 2)])
def test_quick_pictures_of_one_moment_do_not_lift_the_quiet(monkeypatch, apart, needed):
    """
    A while later the looks that read the plate are half a second apart from the first to the last, however many there
    are
    """
    for count in range(1, 9):
        later = [({OVER: OWN_ID}, STAR, apart + 1e-6 if apart else 0.)] * (count - 1)
        ui, _ = _start(monkeypatch, [({OVER: 0}, STAR, 1.), ({OVER: OWN_ID}, STAR, LATE)] + later,
                       clock=1., corridor=False)
        assert (ui._field_kibo_at == 0.) == (needed is not None and count >= needed), count


def test_the_second_look_is_measured_from_the_first_that_reads(monkeypatch):
    """One with a plate less starts anew: the look after it is a first one again"""
    looks = [({OVER: 0, BESIDE: OWN_ID}, 1.), ({OVER: OWN_ID, BESIDE: OWN_ID}, LATE), ({OVER: OWN_ID}, 1.),
             ({OVER: OWN_ID, BESIDE: OWN_ID}, 1.), ({OVER: OWN_ID, BESIDE: OWN_ID}, .3)]
    ui, _ = _start(monkeypatch, [(seen, STAR, seconds) for seen, seconds in looks], clock=1., corridor=False)
    assert ui._field_kibo_at == 1.


# Farther off than a plate moves from one look to the next
FAR = OVER[0] + farm.CROWD_PX + 10, OVER[1]


@pytest.mark.parametrize('moved', [False, True])
def test_one_look_is_not_enough_after_the_view_moved(monkeypatch, moved):
    ui, _ = _start(monkeypatch, [({OVER: 0, FAR: OWN_ID}, STAR, 1.)], clock=1., corridor=False)
    gate = SimpleNamespace(species=lambda image, plate: OWN_ID, reading=lambda image, plate: (OWN_ID, '', ''),
                           is_word_taken=lambda image, icon: False, is_word_coloured=lambda image, plate: False,
                           bystanders=True, doubt='', tracks=SimpleNamespace(most=1, moved=lambda: None))
    ui._particle_gate, ui.device.frame_time = gate, farm.time.time() + 1
    monkeypatch.setattr(FieldCombat, 'field_tap', lambda self, button: None)
    if moved:
        ui.field_tap(farm.FIGHT_LOCKON)
    ui.particle_unsure_look([KiboPlate(OVER, 1., level=True)], [])
    assert bool(ui._particle_unsure) == moved


def test_a_plate_that_went_behind_another_one(monkeypatch):
    """Two plates next to each other, one not read: with one left, the other may stand behind it"""
    near = OVER[0] + 60, OVER[1]
    ui, _ = _start(monkeypatch, [({OVER: 0, near: OWN_ID}, STAR, 1.), ({OVER: 0}, STAR, 1.)]
                   + [({OVER: OWN_ID}, STAR, 1.)] * 4, clock=1., corridor=False)
    assert ui._field_kibo_at == 1.
    ui, _ = _start(monkeypatch, [({OVER: 0, near: OWN_ID}, STAR, 1.)]
                   + [({OVER: OWN_ID, near: OWN_ID}, STAR, 1.)] * 2, clock=1., corridor=False)
    assert ui._field_kibo_at == 0.


@pytest.mark.parametrize('looks, lifted', [
    # The other one left the picture (12-25 19:45: 蒜绒, and one 430 px beside it)
    ([{OVER: 0, FAR: OWN_ID}, {OVER: OWN_ID}, {OVER: OWN_ID}], True),
    ([{OVER: 0, FAR: OWN_ID}, {OVER: OWN_ID, FAR: OWN_ID}, {OVER: OTHER_ID}], True),
    # One that could have come to its place did
    ([{OVER: 0, BESIDE: OWN_ID}, {OVER: OWN_ID}, {OVER: OWN_ID}], False),
    # A plate far off is not that one, however often it is read
    ([{OVER: 0, FAR: OWN_ID}, {FAR: OWN_ID}, {FAR: OWN_ID}, {FAR: OWN_ID}], False),
    # Each of two has to be read
    ([{OVER: 0, FAR: 0}, {OVER: OWN_ID}, {OVER: OWN_ID}], False),
    ([{OVER: 0, FAR: 0}, {OVER: OWN_ID, FAR: OWN_ID}, {OVER: OWN_ID, FAR: OWN_ID}], True),
    ([{OVER: 0}, {FAR: 0}, {FAR: OWN_ID}, {FAR: OWN_ID}], False),
    # The one beside it is not read now
    ([{OVER: 0}, {OVER: OWN_ID, BESIDE: 0}, {OVER: OWN_ID, BESIDE: 0}], False),
    # A little farther on each look, and too far at once
    ([{OVER: 0}, {(740, 290): OWN_ID}, {(830, 290): OWN_ID}], True),
    ([{OVER: 0}, {(653, 500): OWN_ID}, {(653, 500): OWN_ID}], False)])
def test_what_else_is_in_the_picture_when_a_plate_is_read(monkeypatch, looks, lifted):
    ui, _ = _start(monkeypatch, [(look, STAR, 1.) for look in looks], clock=1., corridor=False)
    assert (ui._field_kibo_at == 0.) == lifted


def _unsure(ui):
    return [(plate.x, plate.y) for plate in ui._particle_unsure]


def test_more_looks_from_the_same_place_before_she_moves(monkeypatch):
    ui, done = _look_on(monkeypatch)
    plates = [KiboPlate((640, 300), 1.)]
    ui._field_kibo_at, ui._particle_unsure = 100., (farm.UnsurePlate(640, 300, 1, 100., size=1.),)
    ui.field_tap = lambda button: done.append('let go')
    ui.is_field_locked_on = lambda: True
    # The lock-on stays as it is, on or off, until she moves
    for locked in (True, False):
        ui._particle_stays, ui._field_idle = 0, False
        assert [ui.field_start(plates, locked) for _ in range(farm.UNSURE_STAYS)] == [locked] * farm.UNSURE_STAYS
        assert not ui._field_idle and not done
    assert not ui.field_start(plates, True) and ui._field_idle and done == ['let go']
    ui._particle_target = 100., 640, 1.
    ui.is_field_locked_on = lambda: False
    assert ui.field_look_on() and done == ['let go', ('walk', 0, 1.4)]
    # And from the next place, while she knows where it is
    assert _unsure(ui) == [(640, None)] and ui.field_start_stay()
    ui.particle_moved()
    assert _unsure(ui) == [(None, None)] and not ui.field_start_stay()


def test_where_a_plate_that_was_not_read_is_after_a_turn_or_a_walk(monkeypatch):
    def after(x, size):
        ui, done = _look_on(monkeypatch)
        ui._particle_unsure = tuple(farm.UnsurePlate(place, 300, 1, 100., size=size, reads=1) for place in (640, 1043))
        ui.particle_go(x, size)
        assert all(plate.reads == (plate.x is not None) for plate in ui._particle_unsure)
        return _unsure(ui), done
    # Turned to it from here: it was near the camera behind her and is in front of her now, lower in the picture. So was
    # the other one, and is a little aside now
    assert after(1043, 3.) == ([(744, 326), (640, 338)], [('turn', 138)])
    # Up to it: that one is ahead of her, at a height that is not known. What was read of it before counts (12-24 20:15)
    assert after(1043, 1.) == ([(None, None), (640, None)], [('turn', 52), ('walk', 0, 1.4)])
    assert after(640, 1.)[0] == [(640, None), (None, None)]
    assert after(700, 1.)[0] == [(None, None)] * 2
    ui, _ = _look_on(monkeypatch)
    ui._particle_unsure = farm.UnsurePlate(640, 300, 1, 100., reads=1),
    monkeypatch.setattr(ParticleFarm, 'joystick', SimpleNamespace(camera_turn_rest=lambda degree: Turned(degree, True)))
    ParticleFarm.particle_turn(ui, farm.TURN_AROUND)
    assert _unsure(ui) == [(None, None)] and not ui._particle_unsure[0].reads and not ui.is_particle_stay()


def test_a_plate_whose_place_is_lost_holds_the_fight_back_for_its_time(monkeypatch):
    """12-24 21:08: a turn of 120 degrees, and another 菇噜噜 where the one that was not read had been on the screen"""
    ui, _ = _start(monkeypatch, [({OVER: 0}, STAR, 1.)], clock=1., corridor=False)
    ui.particle_moved()
    gate = SimpleNamespace(species=lambda image, plate: OWN_ID, reading=lambda image, plate: (OWN_ID, '', ''),
                           is_word_taken=lambda image, icon: False, is_word_coloured=lambda image, plate: False,
                           bystanders=True, doubt='', tracks=SimpleNamespace(most=1))
    ui._particle_gate, plate = gate, KiboPlate(OVER, 1., level=True)
    for _ in range(4):
        ui.particle_unsure_look([plate], [])
    assert ui._particle_unsure and ui._field_kibo_at == 1.
    now = farm.time.time()
    monkeypatch.setattr(farm, 'time', SimpleNamespace(time=lambda: now + farm.KIBO_QUIET + 1))
    ui.particle_unsure_look([plate], [])
    assert not ui._particle_unsure and ui._field_kibo_at == 1.


@pytest.mark.parametrize('special, before, clock', [(0., 0., 0.), (99., 0., 99.), (0., 98., 98.)])
def test_only_the_quiet_of_the_plate_is_lifted(monkeypatch, special, before, clock):
    """A special kibo seen for one look is behind a rock on the next, nothing that is read later tells it is gone"""
    monkeypatch.setattr(ParticleFarm, '_field_kibo_at', before)
    monkeypatch.setattr(ParticleFarm, '_field_special_at', special)
    ui, _ = _start(monkeypatch, [({OVER: 0}, STAR, 1.)] + [({OVER: OWN_ID}, STAR, 1.)] * 2, clock=100., corridor=False)
    assert ui._field_kibo_at == clock


@pytest.mark.parametrize('clear', [False, True])
@pytest.mark.parametrize('sign', [0, 1, 2])
def test_a_sign_of_a_special_kibo_on_one_look_holds_the_fight_back(monkeypatch, sign, clear):
    """Its marker shows on one look and the second misses it: the plates that are read after that are not its own"""
    looks = [({OVER: 0}, STAR, 1.)] + [({OVER: OWN_ID}, STAR, 1.)] * 3
    ui, _ = _start(monkeypatch, looks, clock=1., corridor=False, clear=clear, sign=sign)
    assert ui._field_kibo_at == 101. + sign
    ui, _ = _start(monkeypatch, looks, clock=1., corridor=False, clear=clear)
    assert ui._field_kibo_at == 0.


def test_a_name_with_a_special_word_ends_the_camp(monkeypatch):
    ui = _ui(monkeypatch, plates=[KiboPlate(OVER, 1.)])
    monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: (0, '星彩火花雀', 'special'))
    monkeypatch.setattr(farm, 'lock_star', lambda image: None)
    ui._field_starting = True
    with ui.particle_gate(CAMP), pytest.raises(farm.ParticleSpecialStop) as stop:
        ui.field_kibo_plates()
    assert stop.value.args[0] == ('name', '星彩火花雀')
    # In a fight too
    ui._field_starting = False
    with ui.particle_gate(CAMP), pytest.raises(farm.ParticleSpecialStop):
        ui.field_kibo_plates()


def _fight(monkeypatch, looks, clear=True, own=True, sign=0., ago=0., walked=0., name='', **kw):
    """
    field_kibo_plates() inside a fight that began after a look at the camp

    Args:
        looks (list): (what plate_reading() says of the one plate, seconds since the look before)
        clear (bool): If the ride showed that nothing special is near
        own (bool): If the look before the fight read a kibo of the camp
        sign (float): When a sign of a special kibo was seen, the look before the fight is at 100
        ago (float): Seconds before that look the oldest one of the ride that the proof needs was taken
        walked (float): Metres she goes in the fight
        name (str): What plate_name() reads

    Returns:
        tuple[ParticleFarm, list[bool]]: And if each look stopped the fight
    """
    ui = _ui(monkeypatch, clear=clear, corridor=False, **kw)
    ui.ago = ago
    monkeypatch.setattr(farm, 'plate_name', lambda image, plate: name)
    now, reading = [100.], [(OWN_ID, '火花雀', '') if own else (0, '', 'text')]
    monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: reading[0])
    monkeypatch.setattr(farm, 'time', SimpleNamespace(time=lambda: now[0], strftime=lambda form: ''))
    monkeypatch.setattr(farm, 'lock_star', lambda image: STAR)
    ui.raw, results = [KiboPlate(OVER, 1., level=True)], []
    with ui.particle_gate(CAMP):
        ui._field_starting = True
        ui.field_kibo_plates()
        ui._field_starting = False
        ui._special_sign_at = sign
        ui.minimap.position = 10. + walked, 20.
        for read, seconds in looks:
            now[0] += seconds
            reading[0] = read
            ui.device.image = np.zeros((720, 1280, 3), np.uint8)
            results.append(ui.field_kibo_plates() == ui.raw)
    return ui, results


BAR = (0, '', 'colour')


@pytest.mark.parametrize('read, stops', [
    # The level of an enemy over its HP bar, and a light like the icon
    (BAR, False), ((0, '', 'icon'), False), ((0, '', 'size'), False), ((0, '', 'no name'), False),
    ((0, '', 'text'), False), ((0, '一', 'text'), False), ((0, '10', 'text'), False), ((0, '一二', 'text'), False),
    # A name, something before the name, a special one, and one that ends at the edge of the picture
    ((0, '小白', 'text'), True), ((0, '来', 'text'), True), ((0, 'ウル', 'text'), True),
    ((0, '小黑小白', 'place'), True),
    ((0, '', 'edge'), True),
    # Surely ordinary ones, of the camp and of another species
    ((OWN_ID, '火花雀', ''), False), ((OTHER_ID, '森浮浮', ''), False)])
def test_only_a_name_stops_a_fight(monkeypatch, read, stops):
    ui, results = _fight(monkeypatch, [(read, 1.)])
    assert results == [stops]
    assert ui._particle_pauses == stops and ui._particle_passed == (not stops and not read[0])


@pytest.mark.parametrize('read, name, kw', [
    ((0, '星云伊欧', 'special'), '', {}), ((0, '星云伊欧', 'special'), '', {'clear': False}),
    # The plate gave no name, the second reading does
    ((0, '', 'size'), '星云伊区', {})])
def test_the_name_of_a_rare_one_ends_a_fight(monkeypatch, read, name, kw):
    with pytest.raises(farm.ParticleSpecialStop) as stop:
        _fight(monkeypatch, [(BAR, 1.), (read, 1.)], name=name, **kw)
    assert stop.value.args[0] == ('name', name or read[1])


@pytest.mark.parametrize('name, over, done', [
    # What the player set for 珍迹 kibo, then away if it stays. The others: test_special_hand.py
    ('星云伊欧', True, ['星云伊欧']), ('星云伊欧', False, ['星云伊欧', 'away'])])
def test_what_is_done_with_a_name_that_ends_the_camp(monkeypatch, name, over, done):
    ui, log = _ui(monkeypatch), []

    def fight(provoke):
        raise farm.ParticleSpecialStop(('name', name), field.SpecialNamed(name, False))

    ui.field_fight, ui.control_release = fight, lambda: None
    ui.device.screenshot_interval_set = lambda *args: None
    ui.handle_rare_plate = lambda read: log.append(read) or over
    ui.is_special_hidden, ui.special_look = lambda: False, lambda **kwargs: None
    ui.__dict__['joystick'] = SimpleNamespace(camera_rest=lambda: None)
    ui.field_kibo_away = lambda: log.append('away')
    assert ui.particle_camp_fight(CAMP, provoke=True) == 'special' and log == done


@pytest.mark.parametrize('kw', [
    # The ride proved nothing, no kibo of the camp was read, a sign was seen since
    {'clear': False}, {'own': False}, {'sign': 100.5}, {'unproven': 'strict'}])
def test_every_plate_stops_a_fight_without_the_proof(monkeypatch, kw):
    ui, results = _fight(monkeypatch, [(BAR, 1.), (BAR, 1.)], **kw)
    assert results == [True, True] and ui._particle_pauses == 2 and not ui._particle_passed


def _scan(monkeypatch, clear=True, sign=False, on=True, lang='cn', ride=False, proof=True, **kw):
    """
    particle_camp_fight() with what the scan from the mount shows

    Returns:
        tuple[ParticleFarm, list]: What was done, a fight with what particle_clear_look() said in it
    """
    ui, log = _ui(monkeypatch, clear=ride, **kw), []
    monkeypatch.setattr(farm, 'SCAN_CAMPS', on)
    monkeypatch.setattr(farm, 'SCAN_PROOF', proof)
    monkeypatch.setattr(farm, 'game_lang', lambda: lang)

    def scan():
        if ui._special_clear is not None:
            return True
        log.append('scan')
        ui._special_sign_at = farm.time.time() if sign else 0.
        ui._special_clear = (farm.time.time(), 100000, (10., 20.)) if clear else None
        return clear

    def fight(provoke):
        log.append(bool(ui.particle_clear_look([])))
        return 'win'

    ui.special_clear_scan, ui.field_fight, ui.control_release = scan, fight, lambda: None
    ui.device.screenshot_interval_set = lambda *args: None
    ui.field_special_marker = lambda: False
    ui.field_kibo_away = lambda: log.append('away')
    return ui, log


@pytest.mark.parametrize('kw, result, done', [
    ({}, 'win', ['scan', True]),
    # No mount here, or a fight: every plate has to be read, as without it
    ({'clear': False}, 'win', ['scan', False]),
    # A sign on one look is enough to press nothing
    ({'clear': False, 'sign': True}, 'special', ['scan', 'away']),
    # Not needed, or not to be believed
    ({'ride': True}, 'win', [True]), ({'on': False}, 'win', [False]), ({'lang': 'jp'}, 'win', [False]),
    ({'unproven': 'strict'}, 'win', [False]),
    # As it ships: a sign ends the visit, none proves nothing
    ({'proof': False}, 'win', ['scan', False]),
    ({'proof': False, 'clear': False, 'sign': True}, 'special', ['scan', 'away'])])
def test_the_scan_before_a_camp(monkeypatch, kw, result, done):
    ui, log = _scan(monkeypatch, **kw)
    assert ui.particle_camp_fight(CAMP, provoke=True) == result and log == done


def test_the_scan_is_no_proof_after_a_sign_or_too_long_ago(monkeypatch):
    ui, log = _scan(monkeypatch)
    ui.particle_camp_fight(CAMP, provoke=True)
    at = ui._special_clear[0]
    with ui.particle_gate(CAMP):
        assert ui.particle_clear_look([]) == at
        ui._special_sign_at = at + .1
        assert not ui.particle_clear_look([])
        ui._special_sign_at, ui._special_clear = 0., (at - 91., 100000, (10., 20.))
        assert not ui.particle_clear_look([])


@pytest.mark.parametrize('metres, done', [(49., [False]), (51., ['scan', True])])
def test_no_scan_proves_that_no_rare_kibo_is_near(monkeypatch, metres, done):
    ui, log = _scan(monkeypatch)
    x, _, z = min(RARE_SPOTS[100000][3])
    # West of the westernmost of its places, the others are farther
    ui.minimap.position = x - metres, z
    ui.special_clear_scan = lambda scan=ui.special_clear_scan: (
        scan(), setattr(ui, '_special_clear', (farm.time.time(), 100000, ui.minimap.position)))[0]
    ui.particle_camp_fight(CAMP, provoke=True)
    assert log == done
    # One made farther off is none here either
    ui._special_clear = farm.time.time(), 100000, ui.minimap.position
    with ui.particle_gate(CAMP):
        assert bool(ui.particle_clear_look([])) == done[-1]


def test_the_scan_ships_as_a_stop_only():
    assert farm.SCAN_CAMPS and not farm.SCAN_PROOF


@pytest.mark.parametrize('clear', [True, False])
@pytest.mark.parametrize('earlier', [None, 50.])
def test_a_scan_without_a_sign_leaves_nothing_behind(monkeypatch, clear, earlier):
    """An elite in the fight may be hit back after a clear scan (EliteHold), not after this one"""
    ui, log = _scan(monkeypatch, proof=False, clear=clear)
    ui._special_clear = before = earlier and (farm.time.time() - earlier, 100000, (10., 20.))
    told = ui.field_marker_clear()
    assert told == bool(earlier)
    ui.field_fight = lambda provoke: log.append(ui.field_marker_clear()) or 'win'
    ui.particle_camp_fight(CAMP, provoke=True)
    # The earlier one does not take the place of this scan either
    assert log == ['scan', told] and ui._special_clear == before


def test_a_scan_that_only_stops_is_made_near_a_rare_place_too(monkeypatch):
    ui, log = _scan(monkeypatch, proof=False)
    monkeypatch.setattr(ui, 'is_rare_place', lambda: True)
    ui.particle_camp_fight(CAMP, provoke=True)
    assert log == ['scan', False]


def test_a_fight_ends_what_the_scan_proved(monkeypatch):
    ui, log = _scan(monkeypatch)
    ui.particle_camp_fight(CAMP, provoke=True)
    at = ui._special_clear[0]
    with ui.particle_gate(CAMP):
        # The marker was hidden on a look from the mount
        ui._special_hidden_at = farm.time.time() - 5.
        assert not ui.particle_clear_look([]) and ui._particle_why['a fight after the scan'] == 1
        ui._special_hidden_at -= 2.
        assert ui.particle_clear_look([]) == at
        # Fought since, however long ago
        ui._special_clear, ui._special_fight_at = (at - 40., 100000, (10., 20.)), at - 20.
        assert not ui.particle_clear_look([])
    # The next camp is scanned anew
    ui.particle_camp_fight(CAMP, provoke=True)
    assert log == ['scan', True, 'scan', True]


def test_nothing_is_scanned_for_what_attacks_her_on_the_way(monkeypatch):
    ui, log = _scan(monkeypatch)
    ui.particle_camp_fight(CAMP, provoke=False)
    assert log == [False]


def test_a_special_name_ends_the_calm_of_a_fight(monkeypatch):
    # By the second reading, a sure one ends the fight (test_special_hand.py)
    _, results = _fight(monkeypatch, [(BAR, 1.), ((0, '', 'size'), 1.), (BAR, 1.), (BAR, 30.)], name='星彩火花雀')
    assert results == [False, True, True, True]


def test_the_proof_of_the_ride_wears_off_in_a_fight(monkeypatch):
    _, results = _fight(monkeypatch, [(BAR, 80.), (BAR, 9.), (BAR, 2.)])
    assert results == [False, False, True]


def test_the_looks_of_the_ride_count_not_the_last_one_at_the_camp(monkeypatch):
    _, results = _fight(monkeypatch, [(BAR, 30.), (BAR, 19.), (BAR, 2.)], ago=40.)
    assert results == [False, False, True]


@pytest.mark.parametrize('walked, stops', [(9., False), (11., True)])
def test_the_proof_holds_where_it_was_made(monkeypatch, walked, stops):
    assert _fight(monkeypatch, [(BAR, 1.)], walked=walked)[1] == [stops]


@pytest.mark.parametrize('why, name, stops', [
    # 12-23 17:42:47, a 星彩 beside the fight: its icon was not proven, nothing was read
    ('icon', '星彩松', True), ('size', '乐乐蛙乐乐', True), ('size', '', False), ('icon', 'A', False),
    ('icon', '一一', False), ('colour', '星彩松', False)])
def test_a_plate_that_was_given_up_is_read_once_more(monkeypatch, why, name, stops):
    assert _fight(monkeypatch, [((0, '', why), 1.)], name=name)[1] == [stops]


def test_a_special_name_of_the_second_reading_ends_the_calm(monkeypatch):
    lines = []
    monkeypatch.setattr(farm.logger, 'attr', lambda name, text: lines.append((name, text)))
    ui, results = _fight(monkeypatch, [(BAR, 1.), ((0, '', 'icon'), 1.), (BAR, 1.), (BAR, 1.)], name='星彩松')
    assert results == [False, True, True, True] and ui._particle_second == 1 and ui._particle_pauses == 3
    assert [text for name, text in lines if name == 'ParticleCalm'] == ['over: the name of a special kibo']


def test_the_second_reading_stops_at_the_first_name(monkeypatch):
    ui, _ = _fight(monkeypatch, [])
    read = []
    monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: (0, '', 'size'))
    monkeypatch.setattr(farm, 'plate_name', lambda image, plate: read.append(plate) or '小白')
    monkeypatch.setattr(ui, 'particle_calm_over', lambda: '')
    plates = [KiboPlate(place, 1., level=True) for place in ((300, 200), (500, 200), (700, 200))]
    with ui.particle_gate(CAMP):
        # She keeps away from all of them, the others may be a special one
        assert ui.particle_fight_plates(plates) == plates and read == plates[:1]


@pytest.mark.parametrize('inside', [False, True])
def test_a_name_beside_a_plate_that_is_not_read(monkeypatch, inside):
    """The one with the name inside the camp, where the gate alone lets it be, or not"""
    ui, _ = _fight(monkeypatch, [])
    plates = [KiboPlate(place, 1., level=True) for place in ((300, 200), (500, 200))]
    monkeypatch.setattr(challenge_plates, 'plate_reading',
                        lambda image, plate, names: (0, '小白', 'text') if plate is plates[0] else BAR)
    monkeypatch.setattr(ui, 'particle_calm_over', lambda: '')
    monkeypatch.setattr(farm, 'in_corridor', lambda ui, target, guard, plate: inside and plate is plates[0])
    with ui.particle_gate(CAMP):
        assert sorted(plate.icon for plate in ui.particle_fight_plates(plates)) == [(300, 200), (500, 200)]


def test_a_kibo_of_the_camp_read_in_the_fight_counts(monkeypatch):
    _, results = _fight(monkeypatch, [(BAR, 1.), ((OWN_ID, '火花雀', ''), 1.), (BAR, 1.)], own=False)
    assert results == [True, False, False]


@pytest.mark.parametrize('clear, did', [(True, 'passed'), (False, 'paused')])
def test_two_pictures_of_a_fight(monkeypatch, clear, did):
    files = []
    monkeypatch.setattr(farm, 'save_sheet', lambda *args, **kwargs: '')
    monkeypatch.setattr(farm, 'save_frame', lambda image, folder, name, keep=200: files.append((folder, name, keep)))
    ui, _ = _fight(monkeypatch, [(BAR, 1.), (BAR, 1.), (BAR, 10.), (BAR, 20.)], clear=clear)
    # Nothing is written while she fights
    assert not files
    ui.particle_sheet_keep(CAMP)
    kept = [row for row in files if row[0] == 'particle_fight']
    assert [name[-8:] for _, name, _ in kept] == [f'{did}_0', f'{did}_1'] and {keep for _, _, keep in kept} == {40}
    # One with a name on it is no question
    files.clear()
    ui, _ = _fight(monkeypatch, [((0, '小白', 'text'), 1.)], clear=clear)
    ui.particle_sheet_keep(CAMP)
    assert not [row for row in files if row[0] == 'particle_fight']


@pytest.mark.parametrize('unproven', ['usual', 'strict'])
def test_the_kibo_of_a_camp_next_to_it(monkeypatch, unproven):
    """12-24: a 雾粘蛙 of the camp 24.7 m away stood in that of 雾球蛙 and was left"""
    near, far = (RouteTarget(position=(10. + away, 20.), kind='enemy_fixed', object_id=2, spawner=1, plane=100000,
                             ref=ref, reborn='6|600') for away, ref in ((24.7, 5074), (31., 5012)))
    asked = []
    monkeypatch.setattr(farm, 'select_targets', lambda plane, categories: asked.append(plane) or [near, far])
    ui = _ui(monkeypatch, unproven=unproven)
    with ui.particle_gate(CAMP) as gate:
        species = set(gate.names.values())
    other = set(farm.target_camp(near).species)
    assert other and species == ({500156} | other if unproven == 'usual' else {500156})
    assert bool(asked) == (unproven == 'usual')


def test_the_log_names_the_camp_of_what_is_locked_on(monkeypatch):
    """12-28 06:48: a 雷灵苞 of the camp 19 m away was "surely its own" at another one"""
    near = RouteTarget(position=(20., 20.), kind='enemy_fixed', object_id=2, spawner=1, plane=100000, ref=5057,
                       reborn='6|600')
    monkeypatch.setattr(farm, 'select_targets', lambda plane, categories: [near])
    other = farm.target_camp(near)
    camp = _Camp(monkeypatch, {OVER: (other.species[0], other.cn, '')}, STAR)
    with camp.ui.particle_gate(CAMP):
        camp.looks(2)
        camp.ui.field_locked_look()
    assert camp.lines['ParticleLock'].endswith(f'surely of a camp here: True (5057 {other.cn})')


def _look_on(monkeypatch):
    ui, done = _ui(monkeypatch), []
    monkeypatch.setattr(farm, 'lock_star', lambda image: None)
    ui.is_field_locked_on, ui.loop = lambda: False, lambda timeout: ()
    monkeypatch.setattr(farm, 'time', SimpleNamespace(time=lambda: 100.))
    ui.particle_turn = lambda degree: done.append(('turn', round(degree)))
    ui.joystick_hold = lambda dx, dy, duration: done.append(('walk', round(dx), duration))
    return ui, done


@pytest.mark.parametrize('target, steps', [
    # (seconds ago, x, size)
    ((1, 640, 1.), [('walk', 0, 1.4)]),
    # The camera is behind her: the nearer it stands the farther she has to turn (test_view.py)
    ((1, 1100, 1.), [('turn', 57), ('walk', 0, 1.4)]),
    ((1, 900, 1.), [('turn', 37), ('walk', 0, 1.4)]),
    ((1, 180, 1.6), [('turn', -87), ('walk', 0, .8)]),
    ((1, 1192, 3.), [('turn', 136)]),
    # Right before her
    ((1, 660, 2.8), []),
    ((farm.SEEN_SECONDS + 1, 640, 1.), [('turn', 120)]),
])
def test_to_what_was_seen(monkeypatch, target, steps):
    ui, done = _look_on(monkeypatch)
    ago, x, size = target
    ui._particle_target = 100. - ago, x, size
    assert ui.field_look_on()
    assert done == steps
    # Not after a small turn to something she saw
    assert ui._field_turned is any(step == 'turn' and abs(degree) > 45 for step, degree, *_ in steps)


def test_no_more_turns_where_nothing_is(monkeypatch):
    ui, done = _look_on(monkeypatch)
    assert [ui.field_look_on() for _ in range(4)] == [True, True, False, False]
    assert done == [('turn', 120)] * 2
    # What shows up now with nothing but an HP bar is not hit
    assert ui._field_turned
    ui._field_own = True
    assert not ui._field_stays and ui.field_look_on() and len(done) == 2 and ui._field_stays


def test_turns_nobody_saw_end_too(monkeypatch):
    """12-27: each look set their number back, and she turned at an empty camp until its time was over"""
    ui, done = _look_on(monkeypatch)
    ui.particle_turn = lambda degree: done.append(round(degree)) or False
    ui._particle_gate, turned = SimpleNamespace(own=False, sure=False, locked=0), []
    for _ in range(8):
        # A turn that is not known to be taken is no attack at what was not read
        assert not ui.particle_own_look([], None) and not ui._particle_blind
        turned.append(ui.field_look_on())
        assert ui._particle_blind is False
    # Two that do not count, and the two each camp has
    assert turned == [True] * 4 + [False] * 4 and done == [120] * 4


@pytest.mark.parametrize('seen, star, x', [
    # Its own, then one that is not read, then what is locked on; not a kibo of another species
    ({BESIDE: OWN_ID, OVER: 0}, STAR, BESIDE[0]), ({BESIDE: 0, OVER: OTHER_ID}, STAR, BESIDE[0]),
    ({OVER: OTHER_ID}, STAR, None),
    # 12-25 03:12, 嘻哈蝠 at (607, -90): walked to and won
    ({}, (640, 295), 640),
    # 12-24 17:59 to 12-25 04:09, 菇噜噜 at (854, 1082) and (866, 1110): what is locked on stands below the slope
    ({}, (795, 474), None), ({}, (640, farm.STAR_LOW), None),
])
def test_what_is_walked_to(monkeypatch, seen, star, x):
    ui, _ = _start(monkeypatch, [(seen, star, 1.)])
    assert (ui._particle_target and ui._particle_target[1]) == x


@pytest.mark.parametrize('before, x', [
    # The lock-on turned the view since the plate was seen, or it is on the same one as before
    (None, None), ((640, 200), None), ((790, 470), BESIDE[0])])
def test_a_plate_of_before_the_view_turned_is_not_walked_to(monkeypatch, before, x):
    ui, _ = _start(monkeypatch, [({BESIDE: 0}, before, 1.), ({}, (795, 474), 1.)])
    assert (ui._particle_target and ui._particle_target[1]) == x


class _Button:
    """The lock-on button: a tap locks on if something is there, and lets go of what is locked"""

    def __init__(self, ui, on, there=True, gold=False):
        self.on, self.there, self.gold, self.taps = on, there, gold, 0
        ui.field_tap = self.tap
        ui.is_field_locked_on = lambda: self.on or self.gold
        ui.field_special_now = lambda: False
        ui.loop = lambda timeout: ()

    def tap(self, button):
        self.taps += 1
        self.on = not self.on and self.there


@pytest.mark.parametrize('on, star, there, taps, locked, idle', [
    (False, None, True, 1, True, False),
    # Still on from the camp before (12-24 00:26 and 00:32): not let go, or taken again
    (True, STAR, True, 0, True, False),
    (True, None, True, 2, True, False),
    # Nothing to lock on: no waiting
    (False, None, False, 1, False, True),
])
def test_a_tap_does_not_let_go(monkeypatch, on, star, there, taps, locked, idle):
    ui = _ui(monkeypatch)
    monkeypatch.setattr(field, 'lock_star', lambda image: star)
    button = _Button(ui, on, there)
    assert ui.field_start([], False)
    assert (button.taps, button.on, ui._field_idle) == (taps, locked, idle)
    assert ui._field_lock_new


def test_on_golden_ground_a_lock_is_not_let_go(monkeypatch):
    ui = _ui(monkeypatch)
    monkeypatch.setattr(field, 'lock_star', lambda image: None)
    button = _Button(ui, False, gold=True)
    assert ui.field_start([], False)
    assert button.taps == 1 and button.on and ui._field_gold


def test_near_a_kibo_that_is_not_read_nothing_is_waited_for(monkeypatch):
    ui = _ui(monkeypatch)
    _Button(ui, False)
    assert not ui.field_start([KiboPlate(NEAR, 1.)], False) and ui._field_idle


def test_a_lock_on_what_is_not_attacked_is_let_go(monkeypatch):
    ui, done = _look_on(monkeypatch)
    button = _Button(ui, True)
    assert ui.field_look_on() and button.taps == 1 and not button.on
    # The ground looks like the button
    ui._field_gold, button.on = True, True
    assert ui.field_look_on() and button.taps == 1


class _Camp:
    """Looks of field_fight() at a camp with the star of lock-on on it from the camp before"""

    def __init__(self, monkeypatch, seen, star, reading=None, unproven='usual', clear=False, closer=False):
        self.lines, self.done = {}, []
        self.ui = ui = _ui(monkeypatch, plates=[KiboPlate(icon, 1., level=True) for icon in seen], unproven=unproven,
                           clear=clear)
        monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: seen[plate.icon])
        for module in (farm, field):
            monkeypatch.setattr(module, 'lock_star', lambda image: star)
        monkeypatch.setattr(farm.logger, 'attr', lambda name, text: self.lines.update({name: str(text)}))
        monkeypatch.setattr(FieldCombat, 'field_attack', lambda ui, taps=3: self.done.append('attack'))
        ui.field_tap = lambda button: self.done.append('lock')
        ui.particle_turn = lambda degree: self.done.append(f'turn {degree:.0f}')
        ui.joystick_hold = lambda dx, dy, duration: self.done.append(f'walk {duration}')
        ui.is_field_locked_on, ui.field_special_now, ui.loop = lambda: True, lambda: False, lambda timeout: ()
        if not closer:
            ui.particle_closer = lambda: False

    def looks(self, count=4, locked=False):
        self.ui._field_starting = True
        for _ in range(count):
            self.ui.device.image = np.zeros((720, 1280, 3), np.uint8)
            locked = self.ui.field_start(self.ui.field_kibo_plates(), locked)


READ_OWN, READ_OTHER = (OWN_ID, '火花雀', ''), (OTHER_ID, '森浮浮', '')
STAR_BESIDE = (887, 420)


@pytest.mark.parametrize('seen, star, attacks, why', [
    ({OVER: READ_OWN, BESIDE: READ_OTHER}, STAR, 3, {'its own': 4}),
    # The star is on the bystander, the camp's own one stands next to the crosshair
    ({OVER: READ_OWN, BESIDE: READ_OTHER}, STAR_BESIDE, 0, {'another one locked on': 4}),
    # A species that is not known, a name like one of the camp
    ({OVER: READ_OWN, BESIDE: (0, '火花省', 'text')}, STAR, 0, None),
    ({OVER: (0, '火花省', 'text')}, STAR, 0, None),
    # Something may stand before the name
    ({OVER: (0, '火花雀', 'place')}, STAR, 0, None),
])
def test_what_is_attacked_with_the_lock_of_before(monkeypatch, seen, star, attacks, why):
    camp = _Camp(monkeypatch, seen, star)
    with camp.ui.particle_gate(CAMP):
        camp.looks()
    # The lock is not touched on the first look, and nothing is hit before the look after it
    assert camp.done.count('attack') == attacks == camp.ui._particle_attacks
    assert why is None or camp.ui._particle_why == why
    assert camp.ui._field_idle == (star == STAR_BESIDE or not all(kibo for kibo, _, _ in seen.values()) and
                                   camp.ui._field_idle)


@pytest.mark.parametrize('beside', [False, True])
def test_a_special_kibo_of_the_species_of_the_camp(monkeypatch, beside):
    seen = {BESIDE if beside else OVER: (0, '星彩火花雀', 'special'), **({OVER: READ_OWN} if beside else {})}
    camp = _Camp(monkeypatch, seen, STAR)
    with camp.ui.particle_gate(CAMP), pytest.raises(farm.ParticleSpecialStop):
        camp.looks()
    assert not camp.done and camp.ui._particle_why == {'a special name': 1}


@pytest.mark.parametrize('kept, attacks', [(True, 0), (False, 3)])
def test_the_star_of_before_is_gone_on_the_next_look(monkeypatch, kept, attacks):
    """The view did not turn to what was locked before: the camp's own kibo at the crosshair is not what is hit"""
    camp = _Camp(monkeypatch, {OVER: READ_OWN}, None)
    stars = iter([STAR] if kept else [])
    monkeypatch.setattr(field, 'lock_star', lambda image: next(stars, None))
    with camp.ui.particle_gate(CAMP):
        camp.looks()
    assert camp.done.count('attack') == attacks


def test_a_line_of_every_visit(monkeypatch):
    camp = _Camp(monkeypatch, {OVER: READ_OWN}, STAR)

    def fight(target, provoke):
        with camp.ui.particle_gate(target):
            camp.looks()
            assert camp.ui._particle_held_seconds > 0
            camp.ui._particle_held_seconds = 1.5
        return 'none'

    camp.ui.particle_team_ok, camp.ui.particle_camp_fight = lambda: True, fight
    camp.ui.particle_capture = camp.ui.particle_sheet_keep = lambda *args, **kwargs: None
    camp.ui.particle_stop(SimpleNamespace(target=CAMP))
    line = camp.lines['ParticleVisit']
    assert ', none, ' in line and line.endswith(
        "s, 3 attacks to start it, 0 turns, nothing special near: False (0 from the mount), "
        "0 attacks by a plate read a look before, 0 turns to a plate behind something, "
        "0 lock-ons before every plate was read, "
        "0 pauses in the fight, 0 of them by a second reading, 0 passed, "
        "last looks {'hit': 3} in 1.5s, "
        "looks {'its own': 4}")


def test_what_held_the_first_hit_back(monkeypatch):
    camp = _Camp(monkeypatch, {OVER: READ_OWN}, STAR)
    held = iter(('word', 'new plate', '', 'word'))
    monkeypatch.setattr(FieldCombat, 'field_start_held', lambda ui: next(held))
    with camp.ui.particle_gate(CAMP):
        camp.looks(5)
        assert camp.done.count('attack') == 1 and camp.ui._particle_held == {'word': 2, 'new plate': 1, 'hit': 1}


def test_a_star_without_a_plate_is_not_waited_for(monkeypatch):
    """12-24, 菇噜噜 at (866, 1110): 26 and 16 looks at a 重岩蹄 far off, 57 s each"""
    camp = _Camp(monkeypatch, {}, STAR)
    with camp.ui.particle_gate(CAMP):
        # The time of the picture counts, not that of the look: quick ones show the same moment
        for shown, idle in ((50., False), (50., False), (50.3, False), (50.9, False), (51., True)):
            camp.ui.device.frame_time = shown
            camp.looks(1)
            assert camp.ui._field_idle is idle, shown
        assert camp.ui._particle_why == {'locked on, no plate': 5}
    assert not camp.done


def test_a_plate_between_two_looks_without_one(monkeypatch):
    """12-24 08:58:28.7 to 31.2: not read for 1.7 s, then read from the same place"""
    looks = [({}, STAR, 1.), ({}, STAR, .6), ({OVER: OWN_ID}, STAR, .6), ({}, STAR, .6), ({}, STAR, .6)]
    for count in range(1, len(looks) + 1):
        ui, _ = _start(monkeypatch, looks[:count], corridor=False)
        assert not ui._field_idle, count


def test_a_star_without_a_plate_is_followed_twice(monkeypatch):
    ui, done = _look_on(monkeypatch)
    for _ in range(3):
        ui._particle_target = 99., 640, 0.
        assert ui.field_look_on()
    assert done == [('walk', 0, 1.4)] * 2 + [('turn', 120)]


@pytest.mark.parametrize('clear, seconds, looks, since, before, over', [
    # Nothing seen since the first look
    (True, 14, 9, 14, 1, False), (True, 15, 9, 15, 1, True), (False, 24, 9, 24, 1, False), (False, 25, 9, 25, 1, True),
    # A slow computer (12-25: up to 5 s a look): five looks, whatever the clock says
    (True, 24, 5, 24, 1, False), (True, 24, 6, 24, 1, True),
    # One of its kibo read, an attack or a walk to a star 5 s ago
    (True, 24, 13, 5, 11, False), (True, 25, 7, 5, 5, False), (True, 25, 8, 5, 6, True),
    (True, 74, 7, 5, 5, False), (True, 75, 7, 5, 5, True)])
def test_the_seconds_and_looks_of_a_camp_without_a_fight(monkeypatch, clear, seconds, looks, since, before, over):
    ui, done = _look_on(monkeypatch)
    ui._particle_clear, ui._field_own = clear, not over
    ui._particle_since, ui._particle_looks, ui._particle_step = 100. - seconds, looks, (100. - since, before)
    assert ui.particle_time_over() is over and ui.field_look_on() is not over


@pytest.mark.usefixtures('tried')
@pytest.mark.parametrize('seconds, read, looks, over', [
    # On 12-28 she was on her way to one of its kibo at 25 s in 11 of 17 visits without a fight
    (26, 10, 20, False), (26, 11, 20, True), (54, 1, 20, False), (55, 1, 20, True), (55, 1, 7, False), (75, 1, 7, True),
    # None was read
    (24, None, 20, False), (25, None, 20, True)])
def test_a_camp_goes_on_while_its_kibo_is_read(monkeypatch, seconds, read, looks, over):
    ui, _ = _look_on(monkeypatch)
    ui._particle_since, ui._particle_looks, ui._particle_step = 100. - seconds, looks, (100. - (read or 1), looks - 1)
    ui._particle_own_read = (0., 0) if read is None else (100. - read, looks - 1)
    assert ui.particle_time_over() is over


@pytest.mark.parametrize('seconds, hit, over', [(40, 14, False), (40, 15, True), (74, 1, False), (75, 1, True)])
def test_a_camp_goes_on_for_a_while_after_an_attack(monkeypatch, seconds, hit, over):
    ui, _ = _look_on(monkeypatch)
    ui._particle_since, ui._particle_looks, ui._particle_step = 100. - seconds, 20, (100. - hit, 19)
    ui._particle_hit_at = 100. - hit
    assert ui.particle_time_over() is over


def test_a_plate_that_flickers_does_not_let_go_of_the_lock(monkeypatch):
    """12-24 08:58, 菇噜噜: read, two looks 'place', read again from the same place"""
    seen = {OVER: READ_OWN}
    camp = _Camp(monkeypatch, seen, STAR)
    locked = False
    with camp.ui.particle_gate(CAMP):
        camp.ui._field_starting = True
        for reading in (READ_OWN, READ_OWN, (0, '火花雀', 'place'), (0, '火花雀', 'place'), READ_OWN):
            seen[OVER] = reading
            camp.ui.device.image = np.zeros((720, 1280, 3), np.uint8)
            before = len(camp.done)
            plates = camp.ui.field_kibo_plates()
            camp.ui._field_kibo_at = 0.
            locked = camp.ui.field_start([], locked)
            assert not camp.ui._field_idle and (reading == READ_OWN or len(camp.done) == before), plates
    assert camp.done.count('attack') == 2 and 'lock' not in camp.done


def test_its_own_kibo_is_turned_to_while_nothing_may_be_attacked(monkeypatch):
    ui, done = _look_on(monkeypatch)
    ui._field_own, ui._particle_target = True, (100., 1043, 1.5)
    assert ui.field_look_on() and done == [('turn', 78), ('walk', 0, .8)]
    monkeypatch.setattr(farm, 'lock_star', lambda image: STAR)
    ui._particle_target = 100., 1043, 1.5
    assert ui.field_look_on() and len(done) == 2


def test_a_kibo_of_the_camp_aside_is_faced_before_the_lock_on(monkeypatch):
    camp = _Camp(monkeypatch, {BESIDE: READ_OWN}, None)
    with camp.ui.particle_gate(CAMP):
        camp.looks(1)
        assert camp.done == ['turn 37', 'walk 1.4'] and not camp.ui._field_lock_new
        camp.looks(2)
    # Not for ever, and nothing is hit before the look after the lock-on
    assert camp.done.count('turn 37') == farm.LOCK_FACES and 'lock' in camp.done and 'attack' not in camp.done


def test_a_kibo_that_is_not_sure_is_not_faced_before_the_lock_on(monkeypatch):
    camp = _Camp(monkeypatch, {BESIDE: READ_OWN, OVER: (0, '火花雀', 'place')}, None)
    with camp.ui.particle_gate(CAMP):
        camp.looks(1)
    assert not any(step.startswith(('turn', 'attack')) for step in camp.done)


@pytest.mark.usefixtures('tried')
def test_closer_after_attacks_that_started_nothing(monkeypatch):
    """12-24 08:58, 菇噜噜: three bursts at it and no fight"""
    # After the first one only if it is still far off
    for size, first in ((1.5, []), (1., ['walk 0.8'])):
        camp = _Camp(monkeypatch, {OVER: READ_OWN}, STAR)
        monkeypatch.setattr(farm, 'plate_scale', lambda image, plate: size)
        with camp.ui.particle_gate(CAMP):
            camp.looks(4)
            assert camp.ui._particle_missed is not None
        assert [step for step in camp.done if step != 'lock'] == [
            'attack', *first, 'attack', 'walk 0.8', 'attack', 'walk 0.8']


@pytest.mark.usefixtures('tried')
@pytest.mark.parametrize('size, star, walks', [(.8, STAR, ['walk 1.4']), (2., STAR, ['walk 0.8']), (2.5, STAR, []),
                                               (.8, None, [])])
def test_closer_once_before_the_first_attack(monkeypatch, size, star, walks):
    camp = _Camp(monkeypatch, {OVER: READ_OWN}, star, closer=True)
    ui = camp.ui
    with ui.particle_gate(CAMP):
        ui._field_starting, ui._particle_target = True, (farm.time.time(), OVER[0], size)
        for _ in range(2):
            ui.field_attack()
    # Not one attack on the look she walked from
    closer = ['walk 0.8'] if star and (not walks or size < 1.35) else []
    assert camp.done == [*walks, *['attack'] * (1 if walks else 2), *closer]


def test_no_lock_is_kept_and_a_camp_whose_kibo_was_read_has_longer(monkeypatch):
    """Two slots of 12-28 showed no gain of the walks (farm.KEEP_WALKS). The longer time is back since 12-29"""
    ui, _ = _look_on(monkeypatch)
    ui._particle_looks, ui._particle_step, ui._particle_own_read = 20, (99., 19), (99., 19)
    ui._particle_kept = 99., STAR, OVER[0], 1.
    for read_at, seconds, over in ((99., 54, False), (99., 55, True), (89., 24, False), (89., 25, True)):
        ui._particle_own_read, ui._particle_since = (read_at, 19), 100. - seconds
        assert ui.particle_time_over() is over and not ui.is_particle_kept()


@pytest.mark.parametrize('size', [.8, 1.5])
def test_closer_after_the_second_burst_however_far(monkeypatch, size):
    camp = _Camp(monkeypatch, {OVER: READ_OWN}, STAR)
    monkeypatch.setattr(farm, 'plate_scale', lambda image, plate: size)
    with camp.ui.particle_gate(CAMP):
        camp.looks(4)
    assert [step for step in camp.done if step != 'lock'] == ['attack', 'attack', 'walk 0.8', 'attack', 'walk 0.8']


def test_no_kibo_of_the_camp_is_here(monkeypatch):
    """12-25 19:46, camps 4002 and 4001: 秋日守望者 and 跳跳稻草人, read on 6 looks"""
    camp = _Camp(monkeypatch, {OVER: READ_OTHER}, STAR)
    with camp.ui.particle_gate(CAMP):
        # Two pictures of one moment are one look
        for shown, elsewhere in ((50., False), (50.4, False), (51.2, True)):
            camp.ui.device.frame_time = shown
            camp.looks(1)
            assert camp.ui.is_particle_elsewhere() is elsewhere, shown
        # No walk to one of them, only a look behind her
        camp.done.clear()
        assert camp.ui.field_look_on() and any(step.startswith('turn') for step in camp.done)
        assert not any(step.startswith('walk') for step in camp.done)
    # One that is not read may be of the camp, and one of it was here
    for seen in ({OVER: (0, '火花省', 'text')}, {OVER: READ_OWN, BESIDE: READ_OTHER}):
        camp = _Camp(monkeypatch, seen, STAR)
        with camp.ui.particle_gate(CAMP):
            camp.looks(3)
            assert not camp.ui.is_particle_elsewhere()


# With nothing special here (is_special_seen_clear) one kibo of the camp that is read is enough
FAR_STAR = (547, 217)
NOT_READ, HIDDEN_WORD = (0, '一金隆', 'text'), (0, '火花雀', 'place')


@pytest.mark.parametrize('seen, star, first, why', [
    # 12-25 03:00, 小黑小白: 43 s beside one that was read on 7 looks of 7, locked on was another one behind a wall
    ({(496, 133): READ_OWN}, (804, 218), ['lock', 'turn -22', 'walk 1.4', 'attack'], 'its own, another one locked on'),
    # Others that are not read, or something may stand before the name: 14 of 38 visits
    ({OVER: READ_OWN, BESIDE: NOT_READ}, STAR, ['attack'], 'its own'),
    ({OVER: READ_OWN, BESIDE: HIDDEN_WORD}, STAR, ['attack'], 'its own'),
    # A bystander is locked on
    ({OVER: READ_OTHER, BESIDE: READ_OWN}, STAR, ['lock', 'turn 37', 'walk 1.4', 'attack'],
     'its own, another one locked on')])
def test_its_own_kibo_is_attacked_wherever_the_star_is(monkeypatch, seen, star, first, why):
    camp = _Camp(monkeypatch, seen, star, clear=True)
    with camp.ui.particle_gate(CAMP):
        camp.looks(2)
    assert camp.done[:len(first)] == first and camp.ui._particle_why == {why: 2}
    assert not camp.ui._field_kibo_at and not camp.ui._field_idle
    # Not one attack without the looks of the way, nor under the strict setting
    for unproven, clear in (('usual', False), ('strict', True)):
        camp = _Camp(monkeypatch, seen, star, unproven=unproven, clear=clear)
        with camp.ui.particle_gate(CAMP):
            camp.looks(4)
        assert 'attack' not in camp.done


def test_a_look_after_a_turn_to_another_side(monkeypatch):
    camp = _Camp(monkeypatch, {OVER: READ_OTHER, (1100, 300): READ_OWN}, STAR, clear=True)
    with camp.ui.particle_gate(CAMP):
        camp.looks(2)
        assert camp.done == ['lock', 'turn 57', 'walk 1.4'] and camp.ui._field_turned
        assert not camp.ui._particle_attacks


def test_a_special_kibo_comes_while_she_turns_to_its_own_one(monkeypatch):
    """The look right before the attack is one after the turn"""
    camp = _Camp(monkeypatch, {OVER: READ_OTHER, BESIDE: READ_OWN}, STAR, clear=True)
    camp.ui.field_special_now = lambda: any(step.startswith('turn') for step in camp.done)
    with camp.ui.particle_gate(CAMP):
        camp.looks(1)
        assert 'attack' not in camp.done
        camp.looks(4)
    assert 'attack' not in camp.done and camp.ui._field_special_at


@pytest.mark.parametrize('names', [[('', 'special')], [('火花雀', ''), ('', 'special')]])
def test_the_word_special_on_the_screen_proves_nothing(monkeypatch, names):
    ui = _ui(monkeypatch, clear=True)
    with ui.particle_gate(CAMP):
        assert not ui.particle_clear_look(names) and ui.particle_clear_look([('一金隆', 'text')])


def test_what_is_locked_on_without_a_plate(monkeypatch):
    """12-24, 菇噜噜 at (866, 1110): she lands in a fir tree, its leaves cover the plate of the kibo next to her"""
    monkeypatch.setattr(farm, 'ATTACK_UNREAD', True)
    camp = _Camp(monkeypatch, {}, STAR, clear=True)
    with camp.ui.particle_gate(CAMP):
        for shown, done in ((50., []), (50.6, []), (51., ['attack', 'walk 1.4']), (52., ['attack', 'walk 1.4'] * 2),
                            (53., ['attack', 'walk 1.4'] * 2)):
            camp.ui.device.frame_time = shown
            camp.looks(1, locked=True)
            assert camp.done == done, shown
        # Twice, then something else is looked for
        assert camp.ui._field_idle
        # An enemy that only a turn of the view shows may be anything (the owner's rule, 12-24)
        camp.ui._field_turned, camp.ui._particle_star_walks = True, 0
        camp.looks(3, locked=True)
    assert len(camp.done) == 4


@pytest.mark.usefixtures('tried')
def test_what_was_read_a_moment_ago_is_locked_on(monkeypatch):
    seen = {OVER: READ_OWN}
    camp = _Camp(monkeypatch, seen, STAR, clear=True)
    with camp.ui.particle_gate(CAMP):
        camp.looks(2)
        assert camp.done == ['attack', 'walk 0.8']
        # Its plate is above the picture from close by
        camp.ui.raw = []
        camp.looks(1, locked=True)
    assert camp.done[:3] == ['attack', 'walk 0.8', 'attack'] and 'walk 1.4' not in camp.done


def test_no_names_on_the_whole_screen_before_a_fight(monkeypatch):
    """1.7 s of each look with a plate that is not read (12-25)"""
    camp = _Camp(monkeypatch, {OVER: NOT_READ}, STAR)
    with camp.ui.particle_gate(CAMP):
        camp.looks(2)
    challenge_plates.read_labels.assert_not_called()


@pytest.mark.parametrize('seen', [{}, {OVER: READ_OWN}])
def test_what_is_locked_on_without_a_plate_is_written_down(monkeypatch, seen):
    """Switched off until the ride alone was seen to be proof enough: a line and a picture, no attack"""
    camp = _Camp(monkeypatch, {OVER: READ_OTHER} if not seen else seen, STAR, clear=True)
    camp.ui._special_looks = [(at, 100000, (0., 0.), 0.) for at in (10., 12., 15.)]
    monkeypatch.setattr(farm, 'save_sheet', lambda *args, **kwargs: '')
    saved = []
    monkeypatch.setattr(farm, 'save_frame', lambda image, folder, name: saved.append(name))
    with camp.ui.particle_gate(CAMP):
        camp.looks(2 if seen else 0)
        before = camp.done.count('attack')
        # Its plate is gone, and the star is on something far from the kibo that was read
        camp.ui.raw, camp.ui._field_lock_kept = [], False
        monkeypatch.setattr(farm, 'lock_star', lambda image: (1000, 600))
        for shown in (50., 51., 52.):
            camp.ui.device.frame_time = shown
            camp.looks(1, locked=True)
    assert camp.done.count('attack') == before and camp.ui._field_idle
    assert camp.lines['ParticleUnread'].endswith('not attacked, nothing special on 3 looks from the mount within 5s')
    camp.ui.particle_sheet_keep(CAMP)
    assert '100000_10_20_unread' in saved


HIDDEN, WORD, COLOUR = (0, '火花省', 'text'), (0, '火花雀', 'word'), (0, '', 'colour')


# Below a button of the menu, at the portraits of the squad, and where the first is after its turn
MENU, SQUAD, OPEN = (892, 70), (1160, 230), (580, 130)
UNREAD = (0, '', 'icon')


def _covered(monkeypatch, *looks, star=None):
    """
    Looks of field_fight() at a camp, each {place: reading} of plates of size 1.5

    Returns:
        tuple[ParticleFarm, list[str]]: What was done, a '|' after each look
    """
    seen = {}
    camp = _Camp(monkeypatch, seen, star)
    ui, now = camp.ui, [100.]
    monkeypatch.setattr(farm, 'time', SimpleNamespace(time=lambda: now[0], strftime=lambda form: ''))
    monkeypatch.setattr(field, 'time', farm.time)
    ui.is_field_locked_on = lambda: star is not None
    ui.particle_turn = lambda degree: (camp.done.append(f'turn {degree:.0f}'), ui.particle_moved())
    with ui.particle_gate(CAMP):
        locked = star is not None
        ui._field_starting = True
        for look in looks:
            now[0] += 1
            seen.clear()
            seen.update(look)
            ui.raw = [KiboPlate(icon, 1., 1.5, level=True) for icon in look]
            ui.device.image = np.zeros((720, 1280, 3), np.uint8)
            near = ui.field_kibo_plates()
            if near:
                ui._field_kibo_at = now[0]
            locked = ui.field_start(near, locked)
            camp.done.append('|')
    return ui, camp.done


def test_a_plate_behind_a_button_is_turned_to_at_once(monkeypatch):
    ui, done = _covered(monkeypatch, {MENU: UNREAD}, {OPEN: READ_OWN}, {OPEN: READ_OWN}, {OPEN: READ_OWN})
    assert done[:2] == ['turn 76', '|'] and ui._particle_cover_turns == 1
    # It is known where it is after that: read there twice it holds nothing back
    assert done[2:5] == ['|', 'lock', '|'] and not ui._particle_covers and not ui._particle_unsure
    # What it was is known now, so what fights there may be hit
    assert not ui._field_turned
    ui, _ = _covered(monkeypatch, {MENU: UNREAD}, {})
    assert ui._field_turned
    # The view stays on what is locked on
    assert _covered(monkeypatch, {MENU: UNREAD}, star=STAR)[1] == ['lock', 'turn 76', '|']


@pytest.mark.parametrize('looks, turns', [
    # Behind something again after its turn, or not read there: as before, looks from the same place
    ([{MENU: UNREAD}, {(620, 160): UNREAD}, {(620, 160): UNREAD}], 1),
    ([{SQUAD: UNREAD}, {OPEN: UNREAD}, {MENU: UNREAD}], 1),
    # Gone after its turn: the one that shows elsewhere may be it
    ([{MENU: UNREAD}, {SQUAD: UNREAD}, {SQUAD: UNREAD}], 1),
    # Another one, while it is there itself, or read
    ([{MENU: UNREAD}, {OPEN: UNREAD, SQUAD: UNREAD}], 2),
    ([{MENU: UNREAD}, {OPEN: READ_OWN, SQUAD: UNREAD}], 2),
    # Not without an end
    ([{MENU: UNREAD}, {OPEN: READ_OWN, SQUAD: UNREAD}, {(580, 238): READ_OWN, SQUAD: UNREAD}] * 2, farm.COVER_TURNS),
    # Nothing is in front of it
    ([{OVER: UNREAD}] * 3, 0), ([{MENU: READ_OWN}] * 2, 0),
])
def test_one_turn_for_each_plate_behind_something(monkeypatch, looks, turns):
    assert _covered(monkeypatch, *looks)[0]._particle_cover_turns == turns


def test_the_plate_beside_it_does_not_answer_for_it(monkeypatch):
    # Behind the one that is read after the turn, it is not gone. Here the camp's own kibo stand, no other plate counts
    ui, done = _covered(monkeypatch, {MENU: UNREAD, (1010, 300): READ_OWN}, *[{OPEN: READ_OWN}] * 3)
    assert [plate.crowd for plate in ui._particle_unsure] == [2] and 'attack' not in done and 'lock' not in done


def test_a_plate_of_unknown_size_is_not_found_again(monkeypatch):
    monkeypatch.setattr(farm, 'plate_scale', lambda image, plate: 0)
    ui, _ = _covered(monkeypatch, {SQUAD: UNREAD}, {OPEN: READ_OWN}, {OPEN: READ_OWN})
    # It holds the fight back for its time
    assert ui._particle_unsure and ui._particle_covers == ((None, None),)


def _stays(monkeypatch, looks, between=None, corridor=True):
    """
    Looks before a fight at one plate, (reading, seconds after the look before)

    Args:
        between (callable): What she does before the last of them

    Returns:
        tuple[ParticleFarm, list[bool]]: And if an attack would have hit surely one of the camp on each look
    """
    seen, now, own = {OVER: None}, [100.], []
    camp = _Camp(monkeypatch, seen, STAR)
    ui = camp.ui
    monkeypatch.setattr(ui, 'field_tap', lambda button: ParticleFarm.field_tap(ui, button), raising=False)
    monkeypatch.setattr(FieldCombat, 'field_tap', lambda self, button: None)
    monkeypatch.setattr(farm, 'time', SimpleNamespace(time=lambda: now[0], strftime=lambda form: ''))
    monkeypatch.setattr(field, 'time', farm.time)
    monkeypatch.setattr(farm, 'in_corridor', lambda ui, target, guard, plate: corridor)
    with ui.particle_gate(CAMP) as gate:
        ui._field_starting = True
        for number, (reading, seconds) in enumerate(looks):
            if between is not None and number == len(looks) - 1:
                between(ui)
            seen[OVER], now[0] = reading, now[0] + seconds
            ui.device.image = np.zeros((720, 1280, 3), np.uint8)
            ui._field_own = ui._particle_own = None
            unsure = ui.field_kibo_plates()
            own.append(bool(ui._field_own and not unsure))
            ui.proven = gate.is_proven(ui.device.image, ui.raw)
            ui.carried = (*getattr(ui, 'carried', ()), gate.carried)
    return ui, own


READ = [(READ_OWN, 0.), (READ_OWN, 1.6)]


@pytest.mark.parametrize('looks, own', [
    ([*READ, (HIDDEN, 1.)], [True, True, True]),
    ([*READ, (HIDDEN, 1.), (HIDDEN, 1.), (HIDDEN, 1.)], [True] * 5),
    # The word SPECIAL would show a moment after its plate: read on the first look alone it counts for that
    ([(READ_OWN, 0.), (HIDDEN, 1.)], [True, False]),
    # Too long ago to be the same one
    ([*READ, (HIDDEN, 3.)], [True, True, False]),
    # A tag may stand before the name
    ([*READ, ((0, '火花雀', 'place'), 1.), (HIDDEN, .5)], [True, True, False, True]),
    # What may be the word above it takes away what was read before: it has to be read again, as long as at first
    ([*READ, (WORD, 1.), (HIDDEN, .5)], [True, True, False, False]),
    ([*READ, (WORD, 1.), (READ_OWN, 1.), (HIDDEN, .5)], [True, True, False, True, False]),
    ([*READ, (WORD, 1.), (READ_OWN, 1.6), (HIDDEN, .5)], [True, True, False, True, True]),
    # The colour of its name is not that of an ordinary one: nothing stays with a plate here any more
    ([*READ, (COLOUR, 1.), (READ_OWN, 1.6), (READ_OWN, 1.6), (HIDDEN, 1.)], [True, True, False, True, True, False]),
    # Another name at the same place
    ([*READ, (READ_OTHER, 1.), (HIDDEN, 1.)], [True, True, False, False]),
])
def test_a_reading_stays_with_its_plate(monkeypatch, looks, own):
    """12-26: one plate in the picture that was not read held 14 of 23 visits back, read a look before"""
    ui, result = _stays(monkeypatch, looks)
    assert result == own


@pytest.mark.parametrize('before, looks', [
    # Read, but not for the reason of a leaf
    ([], [HIDDEN]), ([], [WORD]), ([], [WORD, HIDDEN]),
    # Something on another plate, or on that one, told that this is no camp to be quick at
    ([COLOUR], [HIDDEN]), ([READ_OWN, READ_OTHER], [HIDDEN])])
def test_one_look_is_not_enough_after_a_sign(monkeypatch, before, looks):
    """The word is the only sign of a 闪光 kibo, a leaf may hide half of it and then the name"""
    def read(count):
        ui, _ = _stays(monkeypatch, [(look, 1.) for look in (*before, *looks, *[READ_OWN] * count)], corridor=False)
        return not ui._particle_unsure
    quick = not before and looks == [HIDDEN]
    assert [read(count) for count in range(3)] == [False, quick, True]


def test_the_line_of_a_visit_tells_what_was_read_before(monkeypatch):
    ui, _ = _stays(monkeypatch, [*READ, (HIDDEN, 1.)])
    assert ui.carried == (0, 0, 1)
    assert _stays(monkeypatch, [*READ, (WORD, 1.)])[0].carried == (0, 0, 0)
    assert _stays(monkeypatch, [*READ, (COLOUR, 1.), *READ, (HIDDEN, 1.)])[0].carried == (0,) * 6


@pytest.mark.parametrize('between', [
    lambda ui: ui.field_tap(farm.FIGHT_LOCKON),
    lambda ui: ParticleFarm.particle_walk(ui, 0., 1.),
    lambda ui: ui.particle_moved(),
    lambda ui: ui.field_attack(),
], ids=['lock-on', 'walk', 'moved', 'attack'])
def test_no_reading_stays_after_a_move(monkeypatch, between):
    looks = [*READ, (HIDDEN, 1.)]
    assert _stays(monkeypatch, looks, between)[1] == [True, True, False]


@pytest.mark.parametrize('reading', [(0, '星彩火花雀', 'special'), (0, '', 'special')])
def test_a_special_one_ends_the_camp_whatever_was_read_before(monkeypatch, reading):
    with pytest.raises(farm.ParticleSpecialStop):
        _stays(monkeypatch, [*READ, (reading, 1.)])


def test_the_word_alone_ends_the_camp(monkeypatch):
    """Above a plate that is not found, or behind a tree"""
    ui = _ui(monkeypatch)
    monkeypatch.setattr(challenge_plates, 'special_plates', lambda image: ['SPECIAL'])
    ui._field_starting = True
    with ui.particle_gate(CAMP), pytest.raises(farm.ParticleSpecialStop):
        ui.field_kibo_plates()


@pytest.mark.parametrize('looks, waits', [
    (READ, 0), (READ[:1], 1), ([*READ, (HIDDEN, 1.)], 0), ([*READ, (WORD, 1.)], 1)])
def test_no_wait_for_a_word_that_had_its_time(monkeypatch, looks, waits):
    ui, _ = _stays(monkeypatch, looks)
    assert ui.proven == (not waits)
    monkeypatch.setattr(ui, 'is_field_start_seen', lambda plates: ui.proven)
    monkeypatch.setattr(ui, 'field_plates_shown', lambda starting=True: ui.raw)
    monkeypatch.setattr(field, 'plate_word', lambda image, plate: '')
    timers, shots = [], []
    ui.loop, ui.device.screenshot = lambda timeout: timers.append(timeout) or (), lambda: shots.append(1)
    # A new picture is looked at in any case
    assert not FieldCombat.field_start_held(ui) and len(timers) == waits and shots == [1]
    monkeypatch.setattr(field, 'plate_word', lambda image, plate: 'word')
    assert FieldCombat.field_start_held(ui) == 'word'
