"""
The signs of a special kibo close by (live 12-22, 岩甲蜥): the word SPECIAL on its plate, the marker above the
crosshair under the rate of a lock, and that a card flies only at one of them.
"""
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from module.config.config import Config
from tasks.base.ui import UI
from tasks.combat.enemy import enemy_bars
from tasks.kibo import catch, shiny, special_catch
from tasks.kibo.catch import AIM_CANCEL_X, AIM_UP_MOST, THROW_POINT, AimStopped, KiboCatchUI
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.marker import SpecialMarker, marker_over_crosshair, special_markers
from tasks.kibo.plate import KiboPlate
from tasks.kibo.special import special_kind
from tasks.kibo.special_catch import AIM_ABOVE, AIM_ABOVES, AIM_ASIDE, AIM_LOOK, SpecialKiboCatch
from tasks.kibo.special_plate import (
    STAR_AREA, SpecialPlate, glow_candidates, is_special_word, name_row, read_special,
    special_fight_plates, special_plate_read, special_plates, track_special)
from tasks.map.control.joystick import Turned
from tests.kibo.test_catch import _StubCatchUI, _StubTimer


def load(name):
    return cv2.cvtColor(cv2.imread(f'collection/{name}.webp'), cv2.COLOR_BGR2RGB)


PLAIN = ['base/world_day', 'base/world_night', 'kibo/plate_world_day', 'kibo/plate_world_pink']


@pytest.mark.parametrize('text, expected', [
    ('SPECIAL', True), ('$PECIAL', True), ('ECHAL', True), ('SPE', False), ('Lv.21', False), ('PLACE', False),
    ('CENTRAL', False), ('SPECIALIST', False)])
def test_word(text, expected):
    assert is_special_word(text) is expected


class TestPlate:
    @pytest.mark.parametrize('name, point', [('special_plate_fight', (558, 291)), ('special_plate_far', (820, 293))])
    def test_fighting(self, name, point):
        image = load(f'kibo/{name}')
        # No marker shows then
        assert special_markers(image) == []
        plates = special_plates(image)
        assert len(plates) == 1
        assert plates[0].point == pytest.approx(point, abs=6)

    def test_above_the_bar(self):
        image = load('kibo/special_plate_fight')
        bars = enemy_bars(image)
        assert len(bars) == 1 and len(special_fight_plates(image, bars)) == 1

    @pytest.mark.parametrize('name', PLAIN)
    def test_plain(self, name):
        assert special_plates(load(name)) == []

    @staticmethod
    def glow(image, x, y):
        """The glow of a word 67 px wide, without letters"""
        image[y - 8:y + 8, x - 32:x - 8] = 30, 200, 170
        image[y - 8:y + 8, x + 8:x + 32] = 200, 70, 230

    def test_beside_the_skill_buttons(self):
        """12-23: their glow took every place of the search"""
        image = np.zeros((720, 1280, 3), np.uint8)
        for x, y in ((790, 520), (790, 545), (790, 570), (840, 595), (920, 400), (960, 560)):
            self.glow(image, x, y)
        assert glow_candidates(image) == []

    @pytest.mark.parametrize('point', [(360, 290), (720, 560), (500, 49), (957, 82), (210, 204)])
    def test_everywhere_else(self, point):
        image = np.zeros((720, 1280, 3), np.uint8)
        self.glow(image, *point)
        assert glow_candidates(image)[0] == pytest.approx(point, abs=8)

    @pytest.mark.parametrize('point', [(149, 101), (1149, 202), (1220, 60), (900, 400), (1040, 556)])
    def test_in_star_link_mode(self, point):
        """12-25: the word of one at arm's length at 149 and 1149 px across, neither was looked at"""
        image = np.zeros((720, 1280, 3), np.uint8)
        self.glow(image, *point)
        assert glow_candidates(image, STAR_AREA, star=True)[0] == pytest.approx(point, abs=8)
        followed = track_special(image, SpecialPlate((point[0] - 20, point[1] + 15), 67))
        assert followed is not None and followed.point == pytest.approx(point, abs=8)

    def test_an_aim_looks_there(self, monkeypatch):
        areas, plate = [], SpecialPlate((149, 101), 57)
        monkeypatch.setattr(special_catch, 'special_plates', lambda image, **kwargs: areas.append(kwargs) or [plate])
        main = Aimer([(None, False)])
        assert SpecialKiboCatch.special_target(main) == (plate.body, 'plate')
        assert areas == [{'star': True}]

    def test_distance(self):
        assert SpecialPlate((640, 300), 36).distance == 10
        assert SpecialPlate((640, 300), 90).body == (640, 457)


class TestMarkerOverCrosshair:
    @pytest.mark.parametrize('name, found', [
        ('kibo/special_lock_marker', True),
        # The ring of the lock covers its lower part
        ('kibo/special_lock_covered', True),
        # Leaves in front of the plate, and no marker in that moment
        ('kibo/special_lock_hidden', False), *((name, False) for name in PLAIN)])
    def test_frames(self, name, found):
        assert (marker_over_crosshair(load(name)) is not None) is found


class Hold:
    def __init__(self):
        self.offset, self.log = (0, 0), []
        self.point = THROW_POINT

    def move(self, offset, wait=0):
        self.offset = offset
        self.log.append(offset)

    def release(self):
        self.log.append('release')

    def release_moving(self, steps=0):
        self.log.append('throw')


class Aimer(SpecialKiboCatch):
    """Looks as (sign or None, locked), the last one for ever"""

    def __init__(self, looks):
        super().__init__(Config('template'), device=SimpleNamespace(
            image=np.zeros((720, 1280, 3), np.uint8), screenshot=lambda: None,
            stuck_record_add=lambda button: None))
        self.looks, self.hold = list(looks), Hold()
        self._special_only = True

    def loop(self, **kwargs):
        for _ in range(40):
            yield
            if len(self.looks) > 1:
                self.looks.pop(0)

    def aim_hold(self):
        return self.hold

    def is_starlink_open(self):
        return True

    def special_target(self, near=None):
        return (self.looks[0][0], 'marker') if self.looks[0][0] is not None else None

    def is_target_locked(self):
        return self.looks[0][1]

    def aim_nudge(self, hold, moves=()):
        return False

    def aim_cancel(self, hold):
        hold.log.append('cancel')

    def aim_x(self, hold, **kwargs):
        self.aim_cancelled_x = True
        hold.log.append('x')
        hold.point = AIM_CANCEL_X
        hold.offset = AIM_CANCEL_X[0] - THROW_POINT[0], AIM_CANCEL_X[1] - THROW_POINT[1]

    def aim_rate_read(self, looks=4):
        return 100.

    def starlink_progress(self):
        return None

    def special_frame(self, what, image=None):
        return ''


HERE, ASIDE, LEFT = (645, 366), (800, 366), (300, 366)


class TestAim:
    def test_throw_at_its_sign(self):
        main = Aimer([(ASIDE, False), (HERE, True)])
        assert main.starlink_aim(sweep=None, offset=(0, 28))
        assert main.hold.log[-1] == 'throw' and main.hold.log[0][0] > 0
        assert main.aim_how == 'special marker' and main.aim_rate == 100.

    @pytest.mark.parametrize('rare', [False, True])
    def test_no_card_at_the_plate_of_a_rare_one(self, rare):
        """12-27 22:57: locked with the crosshair on its name, 80 px above its body, and the card came back"""
        plate, body = (623, 440), (640, 380)
        main = Aimer([(plate, True), (plate, True), (body, True)])
        main._rare = rare
        main.special_target = lambda near=None: (main.looks[0][0], 'plate')
        assert main.special_aim() and main.hold.log[-1] == 'throw'
        assert len(main.looks) == (1 if rare else 3)

    def test_a_rare_one_that_went_elsewhere(self):
        """Two thirds of the circle are looked at, not 15 degrees to each side, and the last look is kept"""
        main = Aimer([(None, False)])
        main._rare, kept = True, []
        main.special_frame = lambda what, image=None: kept.append(what)
        assert not main.special_aim() and kept == ['lost']
        across = [move[0] for move in main.hold.log if move != 'x']
        assert min(across) <= -190 and max(across) >= 190

    @pytest.mark.parametrize('rate, last', [(0., 'x'), (30., 'cancel')])
    def test_a_rare_one_is_let_go_on_the_x(self, rate, last):
        """
        12-28 20:48: let go where the finger went down a card hit a neighbour without a lock, and each aim that ran
        into the lowest view ended higher than it began. For a hit at it she keeps the view
        """
        main = Aimer([(HERE, True)] if rate else [(None, False)])
        main._rare, main.aim_rate_read = True, lambda: rate
        if rate:
            main.special_target = lambda near=None: (HERE, 'plate')
        assert not main.special_aim(min_rate=60.) and main.hold.log[-1] == last
        assert main.aim_cancelled_x is (last == 'x')

    @pytest.mark.parametrize('looks', [
        # A lock at 100 % and no sign: any kibo
        [(None, True)],
        # The sign is somewhere else than the lock
        [(ASIDE, True)],
        [(None, False)],
        # Ahead, but out of reach
        [(HERE, False)]])
    def test_no_throw_without_it(self, looks):
        main = Aimer(looks)
        assert not main.starlink_aim(sweep=None)
        assert main.hold.log[-1] == 'cancel' and 'throw' not in main.hold.log

    @pytest.mark.parametrize('elite', [True, False])
    @pytest.mark.parametrize('read, zero, thrown', [(4.5, False, True), (0., True, False), (None, False, False)])
    def test_no_card_at_nothing_and_at_what_nobody_knows(self, elite, read, zero, thrown):
        main = Aimer([(HERE, True)])
        main._special_elite = object() if elite else None
        main.aim_rate_read = lambda: read
        assert main.starlink_aim(sweep=None, min_rate=main.rare_min_rate()) is thrown
        assert main.aim_zero_rate is zero and not main.aim_low_rate and main.aim_rate == (read or 0.)
        assert main._special_whole is (read is not None)
        assert main.hold.log[-1] == ('throw' if thrown else 'cancel')

    @pytest.mark.parametrize('name, rate', [('starlink_hp_high', 0.), ('starlink_hp_high_far', 0.),
                                            ('starlink_locked_day', None)])
    def test_too_much_hp(self, monkeypatch, name, rate):
        """
        Live 12-26: 「0% 血量过高」 at the 星彩蓝羽西格尼. Its lone 0 % was no lock on 2 of 3 pictures, so the finger
        was lifted there, and the player would have been told that nothing locks it
        """
        main, frames = Aimer([(HERE, True)]), []
        # A picture takes seconds: the finger is off the button by then
        main.special_frame = lambda what, image=None: frames.append((what, main.hold.log[-1:]))
        main.device.image = load(f'kibo/{name}')
        monkeypatch.delattr(Aimer, 'is_target_locked')
        monkeypatch.delattr(Aimer, 'aim_rate_read')
        high = rate == 0
        assert main.is_target_locked() and main.is_lock_refused() is high
        assert main.starlink_aim(sweep=None, min_rate=main.rare_min_rate()) is not high
        assert main.aim_zero_rate is high and main.hold.log == ['cancel' if high else 'throw']
        assert main._special_zero_why == ('hp' if high else '') and frames == (
            [('hp_high', ['cancel'])] if high else [('throw', ['throw'])])
        # Once more: no second picture
        assert main.starlink_aim(sweep=None, min_rate=main.rare_min_rate()) is not high
        assert [what for what, _ in frames].count('hp_high') == high

    def test_lost_on_the_way(self):
        # Live 12-23: at the left of the picture, gone on the next looks, and the finger went back to where it began
        main = Aimer([(LEFT, True)] + [(None, True)] * 4 + [(HERE, True)])
        assert main.starlink_aim(sweep=None)
        moves = [entry for entry in main.hold.log if isinstance(entry, tuple)]
        assert moves[0][0] < -50 and all(x <= moves[0][0] for x, _ in moves)

    def test_its_marker_at_the_edge(self):
        main = Aimer([(None, True)] * 2 + [(HERE, True)])
        main.sign_markers = lambda: [SpecialMarker((250, 420), 11, 'left')]
        assert main.starlink_aim(sweep=None)
        assert main.hold.log[0][0] < -100

    def test_its_marker_above_the_picture(self):
        # Live JP 12-23: she looked at the ground before her feet, its marker 13 m off at the top
        frames = [load('kibo/jp_lock_low'), load('kibo/jp_lock_plate')]
        main = Aimer([(None, False)])
        main.__dict__['minimap'] = SimpleNamespace(position=None)
        main.map_camera = 90.
        main.special_target = lambda near=None: SpecialKiboCatch.special_target(main, near)

        def loop(**kwargs):
            for _ in range(10):
                main.device.image = frames[main.hold.offset[1] < 0]
                yield

        main.loop = loop
        assert special_markers(frames[0])[0].side == 'up'
        main.starlink_aim()
        # Up first, then to its plate, left of the crosshair
        (first, up), (then, _) = main.hold.log[:2]
        assert up == special_catch.AIM_RISE and then < first - 10

    def test_the_camera_after_an_aim_without_a_throw(self):
        # It is remembered where she looks: the next walk went the wrong way
        main = Aimer([(None, True)] * 2 + [(None, False)])
        main.map_camera = 90.
        main.sign_markers = lambda: [SpecialMarker((1030, 420), 11, 'right')]
        assert not main.starlink_aim()
        turned = main.hold.offset[0] / special_catch.AIM_DEGREE
        assert turned > 100 and main.map_camera == pytest.approx((90 + turned) % 360)

    def test_no_drag_down_after_a_throw(self, monkeypatch):
        drags = []
        monkeypatch.setattr(KiboCatchUI, '_level_camera_pitch', lambda ui: drags.append(1))
        main = Aimer([(HERE, True)])
        main.is_in_starlink = lambda: False
        main.is_in_main = lambda: True
        main._level_camera_pitch()
        assert not drags
        # A bright sky hides the HUD
        main.is_in_main = lambda: False
        main._level_camera_pitch()
        assert len(drags) == 1
        main._special_only = False
        main._level_camera_pitch()
        assert len(drags) == 2

    def level(self, main, monkeypatch, hud='world', down=1):
        """
        catch() levels the view: its own code down to the touch. The world HUD can be read, and drag number `down`
        turns the view

        Returns:
            list[list]: The points of each drag
        """
        drags = []

        class Builder:
            def __init__(self, device, contact):
                drags.append([])

            def down(self, x, y):
                drags[-1].append((x, y))
                return self

            move = down

            def commit(self):
                return self

            def wait(self, ms):
                return self

            up = send = commit
        monkeypatch.setattr(catch, 'TouchBuilder', Builder)
        main.device.touch = None
        main.is_in_main, main.is_in_starlink = (lambda: hud == 'world'), lambda: hud == 'starlink'
        main.is_drag_lost = lambda before: len(drags) < down
        main.aim_view_level()
        return drags

    # A 异色, 闪光 or 星彩 one is no 珍迹, its aim ends on the red X where no place without a lock is found
    @pytest.mark.parametrize('rare', [True, False])
    @pytest.mark.parametrize('way', ['empty', 'cancel', 'late', 'over'])
    def test_the_view_comes_down_after_the_x(self, monkeypatch, rare, way):
        # From 12-28 on she looked into the sky after the first aim without a throw, as long as the HUD could be read
        main = Aimer([(None, False)])
        main._rare, main.special_word_ahead = rare, lambda: False
        main.aim_cancel = main.aim_x
        if way in ('late', 'over'):
            main.aim_check = Mock(side_effect=AimStopped('', hud='' if way == 'late' else 'over'))
        elif way == 'cancel':
            main.looks = [(HERE, True)]
            main.special_target = lambda near=None: (HERE, 'plate')
            main.aim_rate_read = lambda: 0.
        assert not main.starlink_aim() and main.hold.log[-1] == 'x' and 'throw' not in main.hold.log
        assert main.aim_zero_rate is (way == 'cancel') and main._rare_swung is rare
        up = main.aim_up
        assert 60 < up <= AIM_UP_MOST
        (drag,) = self.level(main, monkeypatch)
        # Down as far as it went up, from the middle of the picture where no button is, over none
        assert drag[-1][1] - drag[0][1] == round(up * catch.PITCH_PX)
        assert all(540 <= x <= 740 and 200 <= y <= 520 for x, y in drag)
        assert main.aim_up == 0. and not main.kibo_view_lost
        # Once: the next aim begins level
        main.aim_cancelled_x = False
        assert self.level(main, monkeypatch, down=0) == []

    def test_a_lost_drag_comes_once_more(self, monkeypatch):
        main = Aimer([(None, False)])
        main._rare = True
        assert not main.starlink_aim()
        first, second = self.level(main, monkeypatch, down=2)
        assert first == second and main.aim_up == 0. and not main.kibo_view_lost

    def test_no_drag_in_starlink_mode(self, monkeypatch):
        # With the finger on a card or a kibo locked she is in there
        main = Aimer([(None, False)])
        main._rare = True
        assert not main.starlink_aim()
        up = main.aim_up
        assert self.level(main, monkeypatch, hud='starlink') == [] and main.aim_up == up

    @pytest.mark.parametrize('rare', [True, False])
    @pytest.mark.parametrize('thrown', [True, False])
    def test_no_drag_after_an_aim_that_ended_elsewhere(self, monkeypatch, rare, thrown):
        main = Aimer([(ASIDE, False), (HERE, True)])
        main._rare, main.special_word_ahead = rare, lambda: True
        main.special_target = lambda near=None: (main.looks[0][0], 'plate')
        main.hold.offset = 0, -110
        if not thrown:
            main.aim_rate_read = lambda: 0.
        assert main.starlink_aim() is thrown and main.hold.log[-1] == ('throw' if thrown else 'cancel')
        assert main.hold.offset[1] < -90 and main.aim_up == 0. and not main._rare_swung
        assert self.level(main, monkeypatch, down=0) == []

    @pytest.mark.parametrize('rare', [True, False])
    def test_catch_leaves_a_level_view(self, monkeypatch, rare):
        class Whole(_StubCatchUI, SpecialKiboCatch):
            def loop(self, **kwargs):
                return _StubCatchUI.loop(self)

            def starlink_aim(self, **kwargs):
                return SpecialKiboCatch.starlink_aim(self, **kwargs)

            def special_aim(self, min_rate=0.):
                aimer = Aimer([(None, False)])
                aimer._rare, aimer.aim_cancel = rare, aimer.aim_x
                aimer.aim_up = self.aim_up
                thrown = aimer.special_aim(min_rate)
                self.aim_up, self.aim_cancelled_x = aimer.aim_up, aimer.aim_cancelled_x
                return thrown
        monkeypatch.setattr(catch, 'Timer', _StubTimer)
        main = Whole()
        main._special_only, main._rare = True, rare
        drags, main.device.touch = [], None
        main.camera_pitch, main.is_drag_lost = drags.append, lambda before: False
        assert main.catch(card='blue', reserve=5, use_plates=False) == 'none'
        assert len(drags) == 1 and -AIM_UP_MOST <= drags[0] < -60 and main.aim_up == 0.

    def test_waits_on_the_lock(self):
        # Leaves hide the sign in turns: the finger stays where it is
        main = Aimer([(HERE, False)] + [(None, True)] * 5 + [(HERE, True)])
        assert main.starlink_aim()
        assert main.hold.log == ['throw']

    def test_looks_around_without_a_throw(self):
        main = Aimer([(None, False)])
        assert not main.starlink_aim()
        assert main.hold.log == [*AIM_LOOK, *((x, 0) for x in AIM_ASIDE), 'cancel']

    def test_locked_and_its_word_above_the_picture(self):
        # 12-25 21:13: the rate of the 星彩浮云 at arm's length in every look, its plate above the picture
        main = Aimer([(None, True), (None, True), (None, False), ((640, 380), False), (HERE, True)])
        assert main.starlink_aim()
        assert main.hold.log[:3] == [(0, AIM_ABOVE), (0, AIM_ABOVE * 2), (0, AIM_ABOVE * 3)]
        assert main.hold.log[-1] == 'throw'
        # Up only so often, then around, and no throw without the word
        main = Aimer([(None, True)])
        assert not main.starlink_aim()
        assert main.hold.log[AIM_ABOVES - 1:AIM_ABOVES + 1] == [(0, AIM_ABOVE * AIM_ABOVES), AIM_LOOK[0]]
        assert main.hold.log[-1] == 'cancel'

    def test_starts_where_its_sign_was(self):
        # 12-25 21:14:35: its plate 24 degrees to the left on the world HUD, looked for 15 to each side
        main = Aimer([(None, False)])
        main._special_aside = -24., time.time()
        assert not main.starlink_aim()
        first = round(-24 * special_catch.AIM_DEGREE)
        assert main.hold.log[:2] == [(first, 0), (first, 0)]
        assert [x - first for x, _ in main.hold.log[1 + len(AIM_LOOK):-1]] == [-x for x in AIM_ASIDE]
        # Not from a look that is old
        main = Aimer([(None, False)])
        main._special_aside = -24., time.time() - 60
        assert not main.starlink_aim() and main.hold.log[0] == AIM_LOOK[0]

    def test_where_its_sign_was_after_a_turn(self):
        main = Walker([PLATE])
        main._special_aside = 30., 1000.
        main.special_look_aside(55)
        assert main._special_aside == (-25., 1000.)
        # Turned to it by its bearing: ahead
        main._special_at = 100., 130.
        main.special_turn()
        assert main._special_aside == (0., 0.)

    def test_frame(self, monkeypatch):
        main = Aimer([(None, True)])
        main.__dict__['minimap'] = SimpleNamespace(position=None)
        for name in ('special_lock_marker', 'special_lock_covered', 'special_plate_calm'):
            main.device.image = load(f'kibo/{name}')
            (x, y), _ = SpecialKiboCatch.special_target(main)
            assert abs(x - 640) <= special_catch.AIM_NEAR[0] and abs(y - 360) <= special_catch.AIM_NEAR[1]
        main.device.image = load('kibo/special_lock_hidden')
        assert SpecialKiboCatch.special_target(main) is None


class Walker(SpecialKiboCatch):
    """Signs one after the other, the last one for ever; the walks written down"""

    def __init__(self, signs, position=(100., 100.), camera=0.):
        super().__init__(Config('template'), device=SimpleNamespace(
            image=np.zeros((720, 1280, 3), np.uint8), screenshot=lambda: None))
        self.signs, self.walks, self.turns = list(signs), [], []
        minimap = SimpleNamespace(plane=100000, position=position)
        minimap.update = lambda image: SimpleNamespace(position=minimap.position, camera=camera)
        self.__dict__['minimap'] = minimap
        self.__dict__['joystick'] = SimpleNamespace(camera_turn_rest=lambda d: self.turns.append(d) or Turned(d, True))

    def is_in_main(self):
        return True

    def special_sign(self, seconds=1.2):
        self.shown = self.signs.pop(0) if len(self.signs) > 1 else self.signs[0]
        return self.shown

    def special_marker(self, seconds=1.2):
        return self.shown if isinstance(self.shown, SpecialMarker) else None

    def special_search(self):
        return None

    def nav_walk(self):
        return None

    def special_frame(self, what):
        return ''

    def special_follower_away(self):
        pass

    def ensure_on_foot(self):
        return True

    def camera_set(self, target, threshold=15, trials=5):
        self.turns.append(round(target))
        return True

    def goto(self, *waypoints):
        self.walks.append('goto')
        return ['arrive']

    def world_goto(self, plane, position, threshold=None, height=None, allow_teleport=True):
        assert not allow_teleport
        self.walks.append(position)
        self.minimap.position = position
        return True


PLATE = SpecialPlate((640, 300), 36)


class TestApproach:
    def test_plate_takes_over(self):
        # 20 m, then so close that the marker is gone and only the plate shows
        main = Walker([SpecialMarker((640, 300), 20), PLATE])
        assert main.special_approach() is PLATE
        assert main.walks == ['goto'] and main._special_at == pytest.approx((100., 110.))

    def test_a_rock_between(self):
        # Nothing shows from here, 12 m from where it was seen: from the next side it does
        main = Walker([None, None, None, PLATE])
        assert main.special_approach(position=(100., 112.)) is PLATE
        assert len(main.walks) == 2
        for spot in main.walks:
            assert np.hypot(spot[0] - 100, spot[1] - 112) == pytest.approx(special_catch.AROUND_METRES)

    def test_not_here(self):
        main = Walker([None])
        assert main.special_approach(position=(100., 112.)) is None
        # Each side once, over the whole catch
        assert len(main.walks) == len(special_catch.AROUND_TURNS)
        main.special_approach()
        assert len(main.walks) == len(special_catch.AROUND_TURNS)

    def test_off_after_an_empty_aim(self):
        # 12-25: eight aims at the 星彩浮云 from 2 to 10 m without a throw, then one from 17 m
        main = Walker([SpecialMarker((640, 300), 18)])
        gone = []
        main._special_at, main.sign_markers = (100., 108.), lambda: []
        main.special_walk_off = gone.append
        assert main.special_stand_off() and gone == [pytest.approx(11.)] and main.turns
        # And she does not go back to it
        assert main.special_approach().distance == 18 and not main.walks
        # Its marker shows already, or it is not that close
        main.sign_markers = lambda: [SpecialMarker((640, 300), 11)]
        assert not main.special_stand_off()
        main.sign_markers, main._special_at = (lambda: []), None
        assert not main.special_stand_off() and len(gone) == 1

    def test_the_other_sides_from_as_far(self):
        # It stands behind something, seen from none of the sides: she does not come near it again
        main = Walker([None])
        main._special_off = True
        assert main.special_approach(position=(100., 118.)) is None
        assert len(main.walks) == len(special_catch.AROUND_TURNS)
        for spot in main.walks:
            assert np.hypot(spot[0] - 100, spot[1] - 118) == pytest.approx(special_catch.STAND_METRES)
        # Close to it again after that, and not off a second time
        assert main._special_off is None
        main.sign_markers, main._special_at = (lambda: []), (100., 108.)
        assert not main.special_stand_off() and main._special_off is None


class TestName:
    """12-24: a 辣鸡 caught, told as 摩空球, whose larger plate stood in front of its own"""

    @staticmethod
    def namer(frame):
        main = Aimer([(None, False)])
        main.device.image = load(f'kibo/{frame}')
        main.special_sign = lambda seconds=1.2: None
        main.special_read_name = lambda marker=None: pytest.fail('the plate of another kibo is read')
        return main

    def test_below_the_word(self):
        assert self.namer('special_name_calm').special_name_here() == '辣鸡'

    def test_another_plate_in_front(self):
        assert self.namer('special_name_hidden').special_name_here() == ''

    def test_read_on_the_way(self):
        main = self.namer('special_name_hidden')
        main.special_sign = lambda seconds=1.2: pytest.fail('read already')
        assert main.special_name_here(SpecialPlate((640, 200), 43, name='辣鸡')) == '辣鸡'

    def test_close_by(self):
        # Larger than what is read around the word
        plates = special_plates(image := load('kibo/jp_lock_plate'))
        assert plates[0].name == '' and special_plate_read(image, plates[0]).name.startswith('星彩')

    @pytest.mark.parametrize('rows, name', [
        ([((640, 212), 30, 'Lv.58'), ((641, 223), 30, '辣鸡')], '辣鸡'),
        # Of the plate beside it or far below
        ([((610, 223), 40, '摩空球')], ''), ([((642, 270), 40, '摩空球')], ''), ([((640, 180), 40, '摩空球')], ''),
        ([((640, 223), 30, '54.5%')], '')])
    def test_place(self, rows, name):
        row = name_row((640, 200), 44, [(*row, 11) for row in rows])
        assert (row[2] if row else '') == name


class TestFollowed:
    """12-24: 11 s from the first lock to the throw, every look read the word for half a second"""

    def test_without_reading(self, monkeypatch):
        image = load('kibo/special_name_calm')
        plate = special_plates(image)[0]
        main = Aimer([(None, True)])
        main.device.image = image
        monkeypatch.setattr(special_catch, 'read_special', lambda *args, **kwargs: pytest.fail('read'))
        monkeypatch.setattr(special_catch, 'special_markers', lambda *args: pytest.fail('looked for a marker'))
        (x, _), sign = SpecialKiboCatch.special_target(main, replace(plate, point=(plate.point[0] + 80, 200)))
        assert sign == 'plate' and x == pytest.approx(plate.point[0], abs=15) and main._special_tracked

    @staticmethod
    def aimer(frames):
        """Its word was read ahead on the look before, the frames are the ones that show the lock"""
        plate = SpecialPlate((640, 280), 44)
        main = Aimer([(None, True)])

        def target(near=None):
            main._special_word, main._special_tracked = plate, True
            return plate.body, 'plate'

        def screenshot():
            main.device.image = frames.pop(0) if len(frames) > 1 else frames[0]

        main.special_target, main.aim_screenshot = target, screenshot
        return main

    def test_read_again_before_the_throw(self):
        # The word on the frame is 125 px higher than the crosshair needs it
        image = load('kibo/special_name_calm')
        ahead = np.roll(image, 125, axis=0)
        main = self.aimer([np.zeros_like(image), image, ahead])
        assert main.special_aim() and main.hold.log == ['throw']
        assert main._special_word.point[1] == pytest.approx(280, abs=8)

    def test_a_glow_is_no_proof(self):
        main = self.aimer([np.zeros((720, 1280, 3), np.uint8)])
        assert not main.special_aim() and main.hold.log == ['cancel']


@pytest.mark.parametrize('read', ['辣鸡NEW', '辣鸡 NEW', '辣鸡'])
def test_the_badge_is_no_part_of_the_name(monkeypatch, read):
    ui = Aimer([(None, False)])
    ui.caught_kibo = None
    ui.is_get_pet = lambda: True
    ui.device.click = lambda button: None
    monkeypatch.setattr(catch, 'OCR_GET_PET_NAME', SimpleNamespace(ocr_single_line=lambda image: read))
    assert ui.handle_get_pet() and ui.caught_name == '辣鸡' and ui.caught_kibo.cn == '辣鸡'


class TestCovered:
    """The word hidden, or another kibo at the crosshair too: no throw, and no waiting for ever"""

    @staticmethod
    def other(monkeypatch, plates, frame='special_name_calm'):
        main = Aimer([(None, True)])
        main.device.image = load(f'kibo/{frame}')
        if plates is not None:
            monkeypatch.setattr(special_catch, 'guard_plates', lambda image, area=None: plates)
            monkeypatch.setattr(special_catch, 'has_label', lambda image, plate: True)
            monkeypatch.setattr(special_catch, 'plate_scale', lambda image, plate: 0.)
        main._special_word = SpecialPlate((640, 285), 40)
        return main.special_other_ahead()

    @pytest.mark.parametrize('plate, ahead', [
        # Its own level
        (((655, 294), 1.), False),
        # One before it, one beside it, one whose body is far above the crosshair
        (((700, 170), 3.4), True), (((900, 294), 1.), False), (((655, 100), 1.), False),
        # Its plate at the same height as the word
        (((640, 285), 2.), True)])
    def test_another_plate(self, monkeypatch, plate, ahead):
        assert self.other(monkeypatch, [KiboPlate(plate[0], 0.9, plate[1])]) is ahead

    def test_its_own_plate_on_a_frame(self, monkeypatch):
        assert not self.other(monkeypatch, None)

    @staticmethod
    def ahead(image, plate):
        """special_other_ahead() with the body of the word moved to the crosshair"""
        main = Aimer([(None, True)])
        main.device.image = np.roll(image, (360 - plate.body[1], 640 - plate.body[0]), axis=(0, 1))
        main._special_word = replace(plate, point=(640, plate.point[1] + 360 - plate.body[1]))
        return main.special_other_ahead()

    def test_letters_hidden(self):
        # 「SPECI」 is a shorter word, its own level is farther from it then
        image = load('kibo/special_name_calm')
        x, y = special_plates(image)[0].point
        image[y - 7:y + 6, x + 10:x + 24] = 60
        plate = read_special(image, (x, y))
        assert plate.width < 38 and not self.ahead(image, plate)

    def test_another_one_in_front(self):
        image = load('kibo/special_name_hidden')
        assert self.ahead(image, special_plates(image)[0])

    @pytest.mark.parametrize('word, other', [(None, False), (True, True)])
    def test_given_up_after_a_while(self, monkeypatch, word, other):
        clock = [100.]
        monkeypatch.setattr('alasio.base.timer.time.perf_counter', lambda: clock[0])
        main = TestFollowed.aimer([np.zeros((720, 1280, 3), np.uint8)])

        def ahead():
            clock[0] += 1.
            main._special_word = SpecialPlate((640, 280), 44) if word else None
            return bool(word)

        def loop(**kwargs):
            for _ in range(200):
                yield

        main.special_word_ahead, main.special_other_ahead, main.loop = ahead, lambda marker=False: other, loop
        assert not main.special_aim() and main.hold.log == ['cancel'] and main._special_covered
        assert special_catch.AIM_HIDDEN_SECONDS <= clock[0] - 100 <= special_catch.AIM_HIDDEN_SECONDS + 2
        assert main._special_other is other


class TestNeighbour:
    """
    12-26 06:03: the marker of a 闪光小浮蝶 17 m off, an ordinary 浮蝶 nearer to her on the same line. The card went to
    that one, at 100 %.
    The rule rests on this one bad throw. Of 49 pictures of throws 17 went by the marker: 3 caught the marked one, this
    one caught the other, and the rest caught nothing, so they do not tell what the lock was on. It refuses this one
    alone.
    """

    @pytest.mark.parametrize('point, scale, ahead', [
        # The bad throw, then the plates on the pictures of two that caught the marked one. The first of those is 1 px
        # outside of the limit
        ((664, 309), 0.98, True), ((698, 271), 0.98, False), ((761, 110), 1.71, False)])
    def test_its_plate(self, monkeypatch, point, scale, ahead):
        main = Aimer([(HERE, True)])
        monkeypatch.setattr(special_catch, 'guard_plates', lambda image, area=None: [KiboPlate(point, 0.9, scale)])
        monkeypatch.setattr(special_catch, 'has_label', lambda image, plate: True)
        monkeypatch.setattr(special_catch, 'plate_scale', lambda image, plate: scale)
        assert main.special_other_ahead(marker=True) is ahead

    def test_the_marker_and_its_own_plate(self):
        # Both may show where the marker goes out. No word was read then
        image = load('kibo/special_name_calm')
        plate = special_plates(image)[0]
        main = Aimer([(HERE, True)])
        main.device.image = np.roll(image, (360 - plate.body[1], 640 - plate.body[0]), axis=(0, 1))
        assert main._special_word is None and not main.special_other_ahead(marker=True)
        main.device.image = load('kibo/special_name_hidden')
        plate = special_plates(main.device.image)[0]
        main.device.image = np.roll(main.device.image, (360 - plate.body[1], 640 - plate.body[0]), axis=(0, 1))
        assert main.special_other_ahead(marker=True)

    @staticmethod
    def aimer(monkeypatch, looks, ahead, free=None, side=0):
        clock = [100.]
        monkeypatch.setattr('alasio.base.timer.time.perf_counter', lambda: clock[0])
        monkeypatch.setattr(special_catch, 'kibo_box_free', lambda config: free)
        main = Aimer(looks)
        main._special_side = side

        def screenshot():
            clock[0] += 1.

        main.aim_screenshot, main.special_other_ahead = screenshot, lambda marker=False: marker and ahead(main)
        return main

    def test_onto_its_body(self, monkeypatch):
        # As at 06:03, its body 52 px above the crosshair. In the middle of the picture the lock is its own
        main = self.aimer(monkeypatch, [((618, 308), True), ((641, 358), True)], lambda main: len(main.looks) > 1)
        assert main.special_aim() and not main._special_covered and main.aim_how == 'special marker'
        moves = main.hold.log
        assert len(moves) == 2 and moves[-1] == 'throw' and moves[0] != (0, 0), moves

    @pytest.mark.parametrize('free, side, thrown', [
        # From another side first, as long as there is one, whatever the house has
        (None, 0, False), (50, 4, False),
        # Then the card may go to the one before it, if both have room
        (None, 5, True), (2, 5, True), (1, 5, False), (0, 5, False)])
    def test_before_it_wherever_she_looks(self, monkeypatch, free, side, thrown):
        main = self.aimer(monkeypatch, [((641, 358), True)], lambda main: True, free=free, side=side)
        assert main.special_aim() is thrown
        assert main._special_other is main._special_covered is not thrown

    def test_a_rare_one_has_a_plate_of_its_own(self, monkeypatch):
        """12-28 20:49: its marker 25 m off, the lock and the gold card were on a 木兜兜 before it"""
        main = self.aimer(monkeypatch, [((641, 358), True)], lambda main: False)
        main._rare = True
        assert not main.special_aim() and main._special_covered and not main._special_other
        assert main.hold.log[-1] == 'x'

    def test_a_rare_one_whose_plate_takes_turns_with_its_marker(self, monkeypatch):
        main = self.aimer(monkeypatch, [((641, 358), True), ((641, 358), True), (None, True)], lambda main: False)
        main._rare = True
        marker = type(main).special_target
        main.special_target = lambda near=None: marker(main) or ((641, 358), 'plate')
        assert main.special_aim() and main.aim_how == 'special plate'


class TestUnreadName:
    @pytest.fixture
    def record(self, monkeypatch):
        record = shiny.ShinyRecord(None, readonly=True)
        monkeypatch.setattr(shiny.ShinyRecord, 'for_config', classmethod(lambda cls, config: record))
        return record

    @pytest.fixture
    def told(self, monkeypatch):
        told = []
        monkeypatch.setattr('module.notify.notify_shiny', lambda config, **kwargs: told.append(kwargs))
        return told

    @pytest.mark.parametrize('caught, kept', [('辣鸡', '辣鸡'), ('', '')])
    def test_caught_and_completed(self, record, told, caught, kept):
        main = Aimer([(None, False)])
        main.__dict__['minimap'] = SimpleNamespace(plane=101000, position=(243.9, 184.4))
        main.special_steps_clear('test')
        for name in ('special_follower_away', 'special_end'):
            setattr(main, name, lambda: True)
        sign = SpecialPlate((640, 285), 40)
        main.special_approach = lambda *args, **kwargs: sign
        main.special_name_here = lambda sign=None: ''
        thrown = []

        def catch_it(marker, kind):
            thrown.append(kind)
            main.caught_name = caught
            return 'caught'

        main.special_catch = catch_it
        main.field_attack = lambda *args, **kwargs: pytest.fail('attacked')
        assert main.special_run() == 'caught' and thrown == ['']
        assert '名字看不清' in told[0]['action'][0] and '绝不攻击' in told[0]['action'][0]
        seen, last = record.rows
        assert (seen['status'], last['status']) == ('seen', 'caught')
        assert kept in seen['name'] and seen['name'] == last['name']
        assert bool(seen.get('unread')) == (not caught)
        assert ('名字看不清' in told[1]['action'][0]) == (not caught)

    @pytest.mark.parametrize('plate, kind, caught, notice, label', [
        # Live 12-25: the plate at the throw said 星彩黑白无安, the notice of the catch only 黑白无安
        ('星彩黑白无安', '', '黑白无安', True, '星彩奇波 星彩黑白无安'),
        ('', '', '黑白无安', True, '特殊奇波 黑白无安'), ('', '', '辣鸡', False, '闪光奇波 辣鸡'),
        ('辣鸡', 'Flash', '辣鸡', True, '闪光奇波 辣鸡'), ('', 'Flash', '星彩棕木鹿', False, '星彩奇波 星彩棕木鹿')])
    def test_what_tells_the_kind_of_a_catch(self, record, told, plate, kind, caught, notice, label):
        main = Aimer([(None, False)])
        main.__dict__['minimap'] = SimpleNamespace(plane=101000, position=(243.9, 184.4))
        main.special_steps_clear('test')
        main.special_name, main.caught_name, main.caught_notice = plate, caught, notice
        main.caught_kibo = shiny_species(caught)
        assert main.special_result('caught', kind or special_kind(plate)) == 'caught'
        assert record.rows[-1]['name'] == label

    @pytest.mark.parametrize('known, name', [('', '辣鸡'), ('星彩椒鸡', '星彩椒鸡')])
    def test_the_name_at_the_throw(self, known, name):
        """It has none in a fight, live 12-25 it was written on the picture of the first throw"""
        image = load('kibo/special_name_calm')
        plate = special_plates(image)[0]
        main = Aimer([((640, 366), True)])
        main.device.image, main._special_word, main.special_name = image, plate, known
        main.special_name_thrown()
        assert main.special_name == known
        main.special_target = lambda near=None: setattr(main, '_special_word', plate) or ((640, 366), 'marker')
        assert main.special_aim()
        main.special_name_thrown()
        assert main.special_name == name and main._special_thrown is None


def shiny_species(name):
    return next(species for species in KiboSpecies.instances.values() if species.cn in name)


@pytest.mark.parametrize('star, closed', [(False, True), (True, False)])
def test_star_link_mode_that_opens_late(monkeypatch, star, closed):
    """Live 12-25: after catch() had given up on it, two minutes among four enemies, then stuck"""
    main = Aimer([(None, False)])
    tapped = []
    main._catching = star
    main.is_in_starlink, main.is_in_main = lambda interval=0: True, lambda: False
    main.appear = lambda *args, **kwargs: False
    main.device.click = lambda button: tapped.append(button)
    monkeypatch.setattr(UI, 'ui_additional', lambda self: False)
    assert main.ui_additional() is closed and len(tapped) == closed
    # The way of one tap is waited for
    assert not main.ui_additional() and len(tapped) == closed


@pytest.mark.parametrize('x', [660, 688, 693, 697, 720])
def test_after_the_word_where_the_glow_is_ahead_already(x):
    """The middle of the glow is up to 16 px off that of the word: the finger stood still at the edge of what is near"""
    image = load('kibo/special_name_hidden')
    plate = special_plates(image)[0]
    main = Aimer([(None, True)])
    main.special_target = lambda near=None: SpecialKiboCatch.special_target(main, near)
    # The large plate beside it is not what this is about
    main.special_other_ahead = lambda: False
    start = [0]

    def screenshot():
        # Read once in the middle, out of reach of a lock, then it steps aside to x and stands there
        turned = main.hold.offset[0] - start[0]
        shift = (x if main.looked > 1 else 760) - plate.point[0] - round(turned * special_catch.AIM_GAIN)
        main.device.image = np.roll(image, (360 - plate.body[1], shift), axis=(0, 1))

    def loop(**kwargs):
        for main.looked in range(1, 13):
            if main.looked == 2:
                start[0] = main.hold.offset[0]
            screenshot()
            yield

    main.loop, main.aim_screenshot = loop, screenshot
    assert main.special_aim() and main.hold.log[-1] == 'throw' and main.looked <= 5


def test_never_locked_and_only_a_glow(monkeypatch):
    """Another glow was followed: looked for once more instead of ending with a kibo that is not locked from here"""
    main = TestFollowed.aimer([np.zeros((720, 1280, 3), np.uint8)])
    main.is_target_locked = lambda: False
    main.device.image = np.zeros((720, 1280, 3), np.uint8)
    seen = []

    def ahead():
        seen.append(1)
        main._special_word = None
        return False

    main.special_word_ahead = ahead
    target, timer = main.special_target, special_catch.Timer
    main.special_target = lambda near=None: target(near) if not seen else None
    monkeypatch.setattr(special_catch, 'Timer', lambda limit, count=0: timer(0, count=count))
    assert not main.special_aim()
    # Once around from here, then the end
    assert seen == [1] and len(main.hold.log) == len(AIM_LOOK) + len(AIM_ASIDE) + 1
