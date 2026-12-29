"""
The finger goes up without a throw. Production 12-28 07:23:37: a kibo locked at 56.9 %, up on the red X 300 ms after the
move there without a look, 164 cards before and 163 for good. The pictures were slow in that minute.
"""
from types import SimpleNamespace

import numpy as np
import pytest

from module.exception import GameNotRunningError
from tasks.kibo import catch
from tasks.kibo.catch import AIM_CANCEL, AIM_CANCEL_X, AimStopped, KiboCatchUI
from tasks.kibo.keywords import KiboSpecies
from tests.kibo.test_aim_closed import Screen, frame, player

X, UP = ('m', *AIM_CANCEL_X), ('u',)
BLUE, RAY = 1000083, KiboSpecies.find('星鳐')


def aimed(image):
    image = image.copy()
    image[350:400, 1155:1205] //= 4
    return image


@pytest.fixture(scope='module')
def lock():
    return frame('starlink_never_caught')


@pytest.fixture(scope='module')
def far():
    """Another view of star-link mode with nothing locked, the small X dark as in an aim"""
    return aimed(frame('starlink_day'))


@pytest.fixture(scope='module')
def world():
    return frame('hit_after')


@pytest.fixture(autouse=True)
def kept(monkeypatch):
    names = []
    monkeypatch.setattr(catch, 'save_frame', lambda image, folder, name, **kwargs: names.append((folder, name)))
    return names


def hold_at(frames, late=0):
    """The finger is on the button, `frames` come from then on. The first `late` of them are behind"""
    main = player(KiboCatchUI, [frames[0]])
    hold = main.aim_hold()
    main.device = hold.device = Screen(frames)
    hold.builder.device = main.device
    left = [late]
    take = main.device.screenshot

    def screenshot():
        left[0] -= 1
        main.device.image_late = 7. if left[0] >= 0 else 0.
        return take()
    main.device.screenshot = screenshot
    return main, hold


class TestOnTheX:
    def test_up_after_one_look(self, lock, far, kept):
        main, hold = hold_at([lock, far])
        main.device.frames = [far]
        main.aim_x(hold)
        log = main.device.log
        assert log[-4:] == [X, 'frame', 'frame', UP] and log.count('frame') == 2
        assert main.aim_cancelled_x and main.aim_let_go == 'red X'
        assert len(kept) == 1 and kept[0][0] == 'aim_x' and kept[0][1].startswith('turned')

    def test_no_slower_than_without_the_look(self):
        # It was 300 ms, a picture takes about a tenth of a second
        assert catch.AIM_X_SETTLE <= 200

    def test_waits_while_the_game_is_behind(self, lock, far):
        # The lock stands on the pictures still: the lift would come where the kibo is
        main, hold = hold_at([lock])
        main.device.frames = [lock, lock, lock, far, far]
        main.aim_x(hold)
        assert main.device.log[-7:] == [X, *['frame'] * 5, UP] and main.aim_let_go == 'red X'

    def test_a_lock_that_fades_needs_two(self, lock, far):
        # Locked before the drag, and again after one picture without it
        main, hold = hold_at([lock])
        main.device.frames = [far, lock, far, far]
        main.aim_x(hold)
        assert main.device.log[-6:] == [X, *['frame'] * 4, UP] and main.aim_let_go == 'red X'

    def test_waits_for_a_view_that_turned(self, far, lock):
        # Nothing locked and the same view: the game did not get the drag yet
        main, hold = hold_at([far])
        other = lock.copy()
        # The kibo of that frame without its lock
        other[230:400, 540:940] = 0
        main.device.frames = [far, far, other]
        main.aim_x(hold)
        assert main.device.log[-5:] == [X, *['frame'] * 3, UP] and main.aim_let_go == 'red X'

    def test_a_late_picture_proves_nothing(self, lock, far):
        main, hold = hold_at([lock], late=2)
        main.device.frames = [far]
        main.aim_x(hold)
        assert main.device.log[-6:] == [X, *['frame'] * 4, UP]

    def test_not_down_for_ever(self, far, monkeypatch, kept):
        monkeypatch.setattr(catch, 'AIM_X_SECONDS', 0)
        main, hold = hold_at([far])
        main.aim_x(hold)
        assert main.device.log[-3:] == [X, 'frame', UP]
        assert main.aim_cancelled_x and main.aim_let_go == 'red X unproven' and kept[0][1].startswith('not_turned')

    def test_still_locked(self, lock, far, monkeypatch):
        # Not up there but where nothing is locked
        monkeypatch.setattr(catch, 'AIM_X_SECONDS', 0)
        main, hold = hold_at([lock])
        main.device.frames = [lock, lock, far]
        main.aim_x(hold)
        assert hold.offset == AIM_CANCEL[1] and main.device.log[-2:] == ['frame', UP]
        assert not main.aim_cancelled_x and main.aim_let_go == 'in place'

    def test_locked_everywhere(self, lock, monkeypatch):
        # One round and no more, up on the X at its end
        monkeypatch.setattr(catch, 'AIM_X_SECONDS', 0)
        main, hold = hold_at([lock])
        main.aim_x(hold)
        assert main.device.touches.count(UP) == 1 and main.device.log[-3:] == [X, 'frame', UP]
        assert main.device.touches.count(X) == 2 and main.aim_let_go == 'red X unproven'

    def test_out_of_the_mode(self, lock, world):
        # She attacks as long as it is down
        main, hold = hold_at([lock])
        main.device.frames = [world]
        main.aim_x(hold)
        assert main.device.log[-3:] == [X, 'frame', UP]
        assert main.aim_knocked and not main.aim_cancelled_x and not main.aim_let_go

    @pytest.mark.parametrize('error', [GameNotRunningError, RuntimeError])
    def test_up_after_an_error(self, lock, error):
        main, hold = hold_at([lock])

        def screenshot():
            raise error('gone')
        main.device.screenshot = screenshot
        with pytest.raises(error):
            main.aim_x(hold)
        assert main.device.touches[-2:] == [X, UP]

    def test_no_pictures_any_more(self, lock):
        main, hold = hold_at([lock])
        stopped = AimStopped('gone', hud='')
        stopped.__cause__ = GameNotRunningError('gone')
        with pytest.raises(GameNotRunningError):
            main.aim_stop(hold, stopped)
        assert main.device.log[-2:] == [X, UP] and 'frame' not in main.device.log

    def test_white_clouds_are_no_lock(self, far):
        # The view is up in the sky there
        main, _ = hold_at([far])
        x1, y1, x2, y2 = catch.RATE_AREA
        clouds = far.copy()
        clouds[y1:y2, x1:x2] = 100
        clouds[y1:y1 + 10, x1:x1 + 40] = 255
        main.device.image = clouds
        assert main.is_target_locked() and not main.is_lock_sure()

    def test_a_lock_is(self, lock):
        main, _ = hold_at([lock])
        assert main.is_lock_sure()


class TestInPlace:
    @pytest.mark.parametrize('locked, offset', [([False], (0, 0)), ([True, False], AIM_CANCEL[1])])
    def test_right_after_the_look(self, locked, offset, far):
        # It was 300 ms later at the first place: time for a kibo to walk in
        main, hold = hold_at([far])
        looks = iter(locked)
        main.is_target_locked = lambda: next(looks)
        main.aim_cancel(hold)
        assert main.device.log[-2:] == ['frame', UP] and hold.offset == offset
        assert main.aim_let_go == 'in place' and not main.aim_cancelled_x

    def test_locked_at_every_place(self, lock, far):
        main, hold = hold_at([lock])
        main.device.frames = [lock] * 4 + [far]
        main.aim_cancel(hold)
        assert main.device.log[-4:] == [X, 'frame', 'frame', UP] and main.aim_let_go == 'red X'


class TestCount:
    """Every cancel with the cards before and after it"""

    @pytest.fixture
    def ui(self, monkeypatch):
        ui = KiboCatchUI.__new__(KiboCatchUI)
        self.now, self.lines = 0., []
        monkeypatch.setattr(catch, 'time', SimpleNamespace(time=lambda: self.now))
        monkeypatch.setattr(catch.logger, 'attr', lambda name, text: self.lines.append((name, text)))
        ui.kibo_box_full_record = lambda: SimpleNamespace(came_in=lambda **kwargs: None)
        ui.kibo_card_slipped = lambda species, rate: None
        return ui

    def let_go(self, ui, how, count, card=BLUE):
        ui.aim_let_go = how
        ui.card_left(card, count, RAY)

    def look(self, ui, at, count, card=BLUE):
        ui._last_slot_cards, ui._card_slots = {2: card}, [SimpleNamespace(index=2, count=count)]
        ui.card_slip_check(at)
        lines, self.lines[:] = self.lines[:], []
        return lines

    @pytest.mark.parametrize('after', [164, 163])
    def test_one(self, ui, after):
        self.let_go(ui, 'red X', 164)
        assert not self.look(ui, 5., after)
        assert self.look(ui, 14., after) == [
            ('AimCancel', f'red X, card {BLUE}: 164 before, {after} after 14 s')]
        assert not self.look(ui, 30., after)

    def test_several_between_two_counts(self, ui):
        self.let_go(ui, 'in place', 164)
        self.let_go(ui, 'red X', 164)
        assert self.look(ui, 14., 163) == [
            ('AimCancel', f'in place + red X, card {BLUE}: 164 before, 163 after 14 s')]

    def test_too_late_to_tell(self, ui):
        self.let_go(ui, 'red X', 164)
        assert self.look(ui, 700., 163) == [
            ('AimCancel', f'red X, card {BLUE}: 164 before, not counted after 700 s')]

    def test_no_aim_no_line(self, ui):
        # Star-link mode closed before the finger was down
        self.let_go(ui, '', 164)
        assert not self.look(ui, 14., 164)


class TestAimOver:
    """JP 12-29 11:42 and 11:52: the finger down, a rate on the screen, and the game aimed no more"""

    def test_told_by_the_small_x(self, lock, far):
        main, _ = hold_at([lock])
        assert main._aim_shown
        for image, over in ((frame('starlink_night'), False), (frame('starlink_night'), True), (lock, False),
                            (frame('starlink_night'), False), (far, False)):
            main.device.image = image
            assert main.is_aim_over() is over

    def test_not_before_the_aim_began(self):
        # The small X takes half a second to fade
        main = player(KiboCatchUI, [frame('starlink_night')])
        for _ in range(5):
            assert not main.is_aim_over()

    def test_scenery_is_no_x(self, lock, far):
        # Orange leaves under the dark X
        main, _ = hold_at([lock])
        leaves = far.copy()
        leaves[300:450, 1100:1279] = np.random.default_rng(1).normal((200, 95, 40), 25, (150, 179, 3)).clip(0, 255)
        main.device.image = leaves
        for _ in range(4):
            assert not main.is_aim_over()

    def test_one_picture_counts_once(self, lock):
        main, _ = hold_at([lock])
        main.device.image = frame('starlink_night')
        main.device.frame_time = 7.
        for _ in range(3):
            assert not main.is_aim_over()
        main.device.frame_time = 8.
        assert main.is_aim_over()

    def test_ends_the_aim_on_the_x(self, lock):
        main, hold = hold_at([lock])
        main.device.frames = [frame('starlink_night')]
        with pytest.raises(AimStopped) as e:
            for _ in range(3):
                main.aim_screenshot()
        assert e.value.hud == 'over'
        main.device.frames = [frame('starlink_day')]
        main.aim_stop(hold, e.value)
        assert main.device.log[-3:] == [X, 'frame', UP] and main.aim_let_go == 'no aim'

    def test_waits_all_the_same(self, lock, far):
        # Wrong, the game still aims: the finger stays down until the view turned and nothing is locked
        main, hold = hold_at([lock])
        main._aim_off = catch.AIM_OFF_LOOKS
        main.device.image = red = lock.copy()
        red[350:400, 1155:1205] = frame('starlink_night')[350:400, 1155:1205]
        main.device.frames = [red, red, far, far]
        main.aim_stop(hold, AimStopped('over', hud='over'))
        assert main.device.log[-6:] == [X, *['frame'] * 4, UP] and main.aim_let_go == 'red X'

    def test_no_second_round_without_an_aim(self, lock, monkeypatch):
        # The rate is there wherever she looks
        monkeypatch.setattr(catch, 'AIM_X_SECONDS', 0)
        main, hold = hold_at([lock])
        main._aim_off = catch.AIM_OFF_LOOKS
        red = lock.copy()
        red[350:400, 1155:1205] = frame('starlink_night')[350:400, 1155:1205]
        main.device.image, main.device.frames = red, [red]
        main.aim_x(hold)
        assert main.device.touches.count(X) == 1 and main.device.log[-1] == UP and main.aim_let_go == 'no aim'

    def test_stop_keeps_its_last(self, lock, monkeypatch):
        main, hold = hold_at([lock])
        seen = []
        monkeypatch.setattr(main, 'aim_cancel', lambda hold, last=False: seen.append(last))
        for last in (True, False):
            main.aim_stop(hold, AimStopped('too long', hud='starlink'), last=last)
        assert seen == [True, False]
