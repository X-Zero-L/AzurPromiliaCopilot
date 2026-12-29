"""The look round for a name plate, on a view that turns as the game's does"""
import math
import statistics
from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tasks.kibo import kibo
from tasks.kibo.plate import PLATE_AREA, KiboPlate
from tasks.map.resource.resource import angle_diff
from tests.map.camera_view import View, Walker, known


class Look(Walker):
    kibo_look = kibo.KiboCatch.kibo_look
    kibo_lock_off = kibo.KiboCatch.kibo_lock_off
    kibo_plates_new = kibo.KiboCatch.kibo_plates_new
    kibo_is_new = kibo.KiboCatch.kibo_is_new
    kibo_is_special = kibo.KiboCatch.kibo_is_special
    _kibo_bearing = staticmethod(kibo.KiboCatch._kibo_bearing)
    kibo_place = kibo.KiboCatch.kibo_place
    _kibo_look_unread = kibo.KiboCatch._kibo_look_unread
    _kibo_look_frames = kibo.KiboCatch._kibo_look_frames
    _kibo_plates_wanted = kibo.KiboCatch._kibo_plates_wanted
    _kibo_sight_set = kibo.KiboCatch._kibo_sight_set
    bars = {}
    # In the middle of the camp, see test_stand.py
    kibo_stand = None
    kibo_stand_here = staticmethod(lambda: None)
    # Frames of the minimap without a bearing
    blind = 0

    def _kibo_spot_bars(self):
        # View -> screen x of the HP bars there
        return [SimpleNamespace(x=x - 20, w=40) for x in self.bars.get(len(self.device.shots), ())]

    def is_field_locked_on(self, image=None):
        return False

    def kibo_codex_missing(self):
        return {500261}

    def update(self, image, now=None):
        if self.blind:
            self.blind -= 1
            return SimpleNamespace(camera=None)
        self.camera = image
        self._camera_seen(image, self.device.now if now is None else now)
        return SimpleNamespace(camera=image)


@pytest.fixture(autouse=True)
def far_plates(monkeypatch):
    monkeypatch.setattr(kibo, 'plate_scale', lambda image, plate: .98)
    # No picture to read
    monkeypatch.setattr(kibo, 'plate_name', lambda image, plate: '')
    monkeypatch.setattr(kibo, 'plate_word', lambda image, plate: '')


@pytest.fixture
def look(monkeypatch):
    def run(at, seed=0, bearing=30., held=False, per_px=.35, bars=None, blind=0, lost=0, **kwargs):
        view = View(monkeypatch, bearing=bearing, seed=seed, noise=1., held=held, per_px=per_px, lost=lost)
        view.joystick.camera_drag = known()
        view.shots = []

        def screenshot():
            view.image = view.cone()
            # What the frame shows, the view turns on while it is searched
            view.frame = view.view()
            return view.image

        def plates(image, **kwargs):
            # The search takes its time
            view.shots.append(view.frame)
            view.now += .55
            diff = angle_diff(at, view.shots[-1]) if at is not None else 180.
            x = kibo.CROSSHAIR[0] + math.tan(math.radians(diff)) * kibo.FOCAL_PX
            if abs(diff) < 60 and PLATE_AREA[0] <= x <= PLATE_AREA[2]:
                return [KiboPlate(icon=(round(x) - (KiboPlate(icon=(0, 0), similarity=1.).body[0]), 200),
                                  similarity=.9)]
            return []

        view.screenshot = screenshot
        monkeypatch.setattr(kibo, 'catch_plates', plates)
        start = view.now
        ui = Look(view)
        ui.bars, ui.blind = bars or {}, blind
        found = ui.kibo_look(**kwargs)
        view.bar = ui.kibo_bar_bearing
        return (found, view.now - start, view.shots) if bars is None else (found, view.bar, view.shots)
    return run


def test_no_gap(look):
    """Wherever a kibo stands, a look round finds it"""
    for at in range(0, 360, 5):
        found, _, _ = look(at, seed=at)
        assert found is not None and abs(angle_diff(found, at)) < 6, at


class TestUnread:
    """Live 12-27 21:31: the only plate at the camp of a 蓝晶刺 was read as 'DaS', and she turned on and left"""

    @pytest.mark.parametrize('named', [True, False])
    def test_once_more(self, monkeypatch, named):
        view = View(monkeypatch, bearing=30., noise=1.)
        view.joystick.camera_drag = known()
        view.shots, turns = [], []
        ui = Look(view)
        plate = KiboPlate(icon=(640, 300), similarity=.76, level=True)

        def screenshot():
            view.image, view.frame = view.cone(), view.view()
            return view.image

        def plates(image, unread=None):
            view.shots.append(view.frame)
            view.now += .55
            if turns and named:
                return [plate]
            if turns or abs(angle_diff(200., view.frame)) < 45:
                unread.append(plate)
            return []
        monkeypatch.setattr(kibo, 'catch_plates', plates)
        view.screenshot = screenshot
        ui.camera_set = lambda bearing, threshold: turns.append(bearing)
        found = ui.kibo_look()
        assert all(abs(angle_diff(bearing, 200)) < 55 for bearing in turns)
        if named:
            assert found is not None and len(turns) == 1 and ui.kibo_sighted_plate is plate
        else:
            assert found is None and 1 <= len(turns) <= kibo.UNREAD_LOOKS

    def test_not_after_a_catch(self, look):
        # Nor without such a plate
        found, _, _ = look(None, pack=True)
        assert found is None


def test_no_gap_after_a_turn_that_was_lost(look):
    """Right after a landing, 12-26 and 12-27 in 37 of 156 looks: the next turn was 90 degrees, wider than the view"""
    for seed in range(20):
        _, _, shots = look(None, seed=seed, lost=1)
        assert len(shots) <= 6 and abs(angle_diff(shots[1], shots[0])) < 5
        assert angle_diff(shots[2], shots[1]) < kibo.KIBO_VIEW
        assert abs(angle_diff(shots[-1], shots[0])) <= kibo.KIBO_VIEW


def test_the_views_are_those_of_this_look(monkeypatch):
    # A look from a stand that ends before the look round: nothing of the camp before
    stand = SimpleNamespace(rise=5, camp=(0., 0.))
    ui = SimpleNamespace(kibo_look_views=[1], kibo_lock_off=lambda: None, kibo_stand_here=lambda: stand,
                         _kibo_look_stand=lambda stand, wanted: None, kibo_bar_bearing=None, kibo_unsure=lambda: False)
    assert kibo.KiboCatch.kibo_look(ui) is None and ui.kibo_look_views == []


def test_factor_of_the_drag_wrong(look):
    """A view that turns 10 % further than known, before that is learnt: the next step makes up for it"""
    for per_px in (.3, .385):
        missed = [at for at in range(0, 720, 3) if look(at % 360, seed=at, per_px=per_px)[0] is None]
        assert not missed, per_px


def test_seconds(look):
    seconds, views = zip(*[(s, len(shots)) for _, s, shots in (look(None, seed=k) for k in range(40))])
    assert statistics.median(views) == 5 and max(views) <= 6
    # 21 to 28 s live on 12-23 before that
    assert statistics.median(seconds) < 10


def test_after_a_catch_ahead_and_one_view_to_each_side(look):
    for seed in range(20):
        found, seconds, shots = look(None, seed=seed, pack=True)
        assert found is None and seconds < 7
        for shot, view in zip(shots, (30, 102, -42), strict=True):
            assert abs(angle_diff(shot, view)) < 25
    for at in (0, 30, 60, 102, 318):
        found, _, _ = look(at, pack=True)
        assert abs(angle_diff(found, at)) < 6


def test_the_first_view_after_star_link_mode(look, monkeypatch):
    """Live 12-26 01:06: 焰灵偶 read right ahead of her before the minimap had her place, and the view turned away"""
    for blind in (1, 3):
        for pack in (False, True):
            found, _, shots = look(30, blind=blind, pack=pack)
            assert abs(angle_diff(found, 30)) < 6 and len(shots) == 1
        # The bar of another one of the camp ends the look there and then
        found, bar, shots = look(None, blind=blind, pack=True, bars={1: [640]})
        assert found is None and len(shots) == 1 and abs(angle_diff(bar, 30)) < 6
    # No bearing at all, as on a map without its picture: the look goes round as before
    assert len(look(None, blind=99)[2]) >= 5
    # Each frame searches the whole map for her: no second one with a kibo beside her
    monkeypatch.setattr(kibo, 'KIBO_BEARING_SECONDS', 0)
    assert len(look(30, blind=1)[2]) > 1


def test_the_look_after_a_catch_ends_at_an_hp_bar(look):
    # Live 12-25 07:34: another 普隆 fights her, its bar in the second view. The look went on for 11 s
    found, bar, shots = look(None, pack=True, bars={2: [640], 3: [640]})
    assert found is None and len(shots) == 2 and abs(angle_diff(bar, 102)) < 12
    # A plate comes first, and on the way to a camp a bar says nothing about the kibo there
    found, bar, shots = look(30, pack=True, bars={1: [640]})
    assert abs(angle_diff(found, 30)) < 6 and bar is None
    found, bar, shots = look(250, bars={1: [640], 2: [640]})
    assert abs(angle_diff(found, 250)) < 6 and bar is None


def test_a_bar_of_the_first_look_is_kept(look):
    # Live 12-25: the bats attacked at the landing, their bars in one of the first views only
    found, bar, shots = look(None, bars={2: [640], 4: [640]})
    assert found is None and len(shots) >= 5 and abs(angle_diff(bar, 102)) < 12
    assert look(None, bars={})[:2] == (None, None)


@pytest.mark.parametrize('her, camera, x, scale, at', [
    # 蓝角刺, a rock at its placement (765.1, 1017), live 12-25 10:47
    ((764.7, 1015.2), 118., 299, 2.12, (765.1, 1017.)),
    # 木兜兜 between her and the camera, its camp at (-133.7, 115.8), 10:41
    ((-131.7, 117.2), 7., 703, 3.22, (-133.7, 115.8))])
def test_a_large_plate_is_near(monkeypatch, her, camera, x, scale, at):
    main = kibo.KiboCatch
    ui = SimpleNamespace(device=SimpleNamespace(image=None), _kibo_bearing=main._kibo_bearing)
    monkeypatch.setattr(kibo, 'plate_scale', lambda image, plate: scale)
    plate = KiboPlate(icon=(round(x + 13 * scale), 200), similarity=.9, scale=scale)
    bearing, metres = main.kibo_place(ui, camera, plate)
    there = her[0] + metres * math.sin(math.radians(bearing)), her[1] + metres * math.cos(math.radians(bearing))
    assert math.dist(there, at) < 2.5 and metres < 3
    # What the screen has is far off that
    seen = main._kibo_bearing(camera, plate.body[0])
    assert abs(angle_diff(bearing, seen)) > 60
    assert main._kibo_sight(camera, bearing, metres) == pytest.approx(seen, abs=.1)
    # Turned to, it is in the middle
    assert main._kibo_sight(bearing, bearing, metres) == pytest.approx(bearing)
    monkeypatch.setattr(kibo, 'plate_scale', lambda image, plate: .98)
    assert main.kibo_place(ui, camera, plate) == (seen, None) and main._kibo_sight(camera, seen, None) == seen


def test_no_runs_past_one_that_is_near(monkeypatch):
    # Its plate high on the screen, as that of a far one
    caps = []

    class Near(MagicMock):
        _kibo_approach_cap = staticmethod(lambda y: caps.append(y) or 0)
        kibo_stand_here = staticmethod(lambda: None)

    monkeypatch.setattr(kibo, 'Timer', lambda seconds, count: MagicMock(
        **{'start.return_value.reached.side_effect': [False] * count + [True]}))
    # Plates on the first picture after the turn, then on the next ones
    for metres, plates, turns, up in (
            (None, [0], [11.], None), (2.4, [1], [11.], None), (2.4, [0, 1], [11.], None), (2.4, [0], [11., 89], None),
            # Above her, seen on a lifted view
            (None, [0], [11.], 60)):
        shown = iter(plates)
        monkeypatch.setattr(kibo, 'guard_plates', lambda image, shown=shown, **kwargs: next(shown, 0))
        ui = Near(kibo_sighted={'plate_y': 133, 'metres': metres, 'screen': 89} | ({'up': up} if up else {}))
        ui._kibo_spot_has_aggro_bar.return_value = False
        ui._kibo_in_view = partial(kibo.KiboCatch._kibo_in_view, ui)
        kibo.KiboCatch.kibo_approach(ui, 11., far=True, plate_y=133)
        # Not in the view there: once where the screen had it
        assert [call.args[0] for call in ui.camera_set.call_args_list] == turns
    assert caps == [133]


def test_view_that_does_not_turn(look):
    found, _, shots = look(None, held=True)
    assert found is None and len(shots) == kibo.KIBO_LOOKS


def test_missing_species_first(monkeypatch):
    """
    One the codex lacks before one in the middle of the view; a known one whose icon is dim is no reason to turn. A
    special one before both, also a 珍迹 one, which only its name tells
    """
    view = View(monkeypatch, bearing=30., seed=1, noise=1., held=False, per_px=.35)
    view.joystick.camera_drag = known()
    view.screenshot = lambda: view.cone()
    ui = Look(view)
    read, rare = [], KiboPlate(icon=(1000, 210), similarity=.9)
    # With the icon a name is read here first
    monkeypatch.setattr(kibo, 'plate_name', lambda image, plate: read.append(plate) or plate.name or (
        '星云伊欧' if plate is rare else '蒜鸟'))
    middle = KiboPlate(icon=(640, 200), similarity=.9)
    new = KiboPlate(icon=(900, 210), similarity=.8, level=True, name='河狸仔')
    known_one = KiboPlate(icon=(960, 210), similarity=.8, level=True, name='松野鹿')
    special = KiboPlate(icon=(1000, 210), similarity=.8, level=True, name='异色松野鹿')
    for plates, first in (([middle, new], new), ([middle, known_one], middle), ([known_one, new], new),
                          ([middle, new, special], special), ([middle, new, rare], rare), ([middle], middle)):
        read.clear()
        monkeypatch.setattr(kibo, 'catch_plates', lambda image, plates=plates, **kwargs: plates)
        assert ui.kibo_look() is not None and ui.kibo_sighted_plate is first and not ui.kibo_sighted_word
    monkeypatch.setattr(kibo, 'catch_plates', lambda image, **kwargs: [known_one, new])
    ui.kibo_look(wanted=lambda plate: plate is not new)
    assert ui.kibo_sighted_plate is known_one


@pytest.mark.parametrize('unread', [False, True])
def test_the_word_above_a_plain_name_comes_before_every_wish(monkeypatch, unread):
    # A 闪光 one has the name of an ordinary kibo, here of one that has all of its catches. Or that is not read
    view = View(monkeypatch, bearing=30., seed=1, noise=1., held=False, per_px=.35)
    view.joystick.camera_drag = known()
    view.screenshot = lambda: view.cone()
    ui, plain, flash = Look(view), KiboPlate((640, 200), .9), KiboPlate((900, 210), .9)
    monkeypatch.setattr(kibo, 'plate_name', lambda image, plate: '蒜鸟')
    monkeypatch.setattr(kibo, 'plate_word', lambda image, plate: 'special' if plate is flash else '')
    hidden = unread

    def plates(image, unread=None, **kwargs):
        if hidden:
            unread.append(flash)
        return [plain] if hidden else [plain, flash]

    monkeypatch.setattr(kibo, 'catch_plates', plates)
    assert ui.kibo_look(wanted=lambda plate: 2 if plate is plain else 0) is not None
    assert ui.kibo_sighted_plate is flash and ui.kibo_sighted_word


class Locked:
    kibo_lock_off = kibo.KiboCatch.kibo_lock_off

    def __init__(self, taps):
        self.left, self.tapped = taps, 0
        self.device = SimpleNamespace(screenshot=lambda: None)

    def is_field_locked_on(self, image=None):
        return self.tapped < self.left

    def field_tap(self, button):
        self.tapped += 1


def test_lock_off_before_the_look(monkeypatch):
    monkeypatch.setattr(kibo, 'LOCK_OFF_SECONDS', .01)
    for taps, free in ((0, True), (1, True), (9, False)):
        task = Locked(taps)
        assert task.kibo_lock_off() is free
        assert task.tapped == min(taps, kibo.LOCK_OFF_TAPS)
