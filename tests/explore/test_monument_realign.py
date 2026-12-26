"""PL20385 after slide one, 10:39:41. Only the original switch inspection may permit a press."""
import math
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from tasks.explore.minigames import monument as board_module
from tasks.explore.minigames import monument_realign as recovery
from tasks.explore.minigames.runner import OCR_MG_INTERACT
from tasks.map.control.waypoint import GotoController
from tasks.map.minimap.minimap import MinimapTracker
from tests.explore.test_monument_corner import _session


class _Compass(MinimapTracker):
    def __init__(self, readings):
        self.plane = 101000
        self.map = SimpleNamespace(
            image=np.zeros((300, 300, 3), np.uint8), world_to_image=lambda *a: (150, 150), screen_to_bearing=float)
        self.result = SimpleNamespace(position=recovery.CORNER_STOP, local=True)
        self.readings = readings

    def get_minimap(self, image):
        return image[:100, :100]

    def update_camera(self, match):
        return self.readings[self.CONE_RADIUS]


@pytest.mark.parametrize('inner,middle,expected', [
    (31.45, 32.23, 31.84), (30.58, 30.67, 30.625), (32.17, 33.37, 32.77), (31.41, 31.77, 31.59),
    (None, 31., None), (31., None, None), (31., 72., None), (71., 72., None), (33., math.nan, None),
])
def test_independent_rings_must_agree_at_the_observed_view(inner, middle, expected):
    tracker = _Compass({(14, 25): inner, (26, 36): middle})
    result = recovery._camera(tracker, tracker.map.image, recovery.CORNER_STOP)
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected)
    assert tracker.CONE_RADIUS == (14, 56)


def _board(monkeypatch, bad=None, speed=1.3):
    board, _, steps = _session(monkeypatch, 20385)
    ui = board.ui
    ui.minimap.position = recovery.CORNER_STOP
    ui.is_hp_bar.return_value = True
    ui.hp_ratio.return_value = 1.
    ui.is_field_locked_on.return_value = False
    ui.frames = 0
    ui.clock = 0.
    ui.yaw = 32.
    monkeypatch.setattr(recovery, 'time', SimpleNamespace(monotonic=lambda: ui.clock))
    monkeypatch.setattr(recovery, 'game_lang', lambda: 'jp' if bad == 'jp' else 'cn')
    monkeypatch.setattr(board_module, 'game_lang', lambda: 'cn')
    monkeypatch.setattr(recovery, '_camera', lambda *a: (
        None if bad == 'blind' or (bad == 'blink' and ui.frames in (2, 5)) else 32.))
    monkeypatch.setattr(board_module.OCR_MONUMENT_PROGRESS, 'ocr_single_line',
                        lambda _: '1/2' if bad == 'changed' else '0/2')

    def row(_):
        if bad == 'hidden':
            return []
        return [SimpleNamespace(ocr_text='推动' if bad == 'push' else '按压',
                                center=(809, 340 if bad == 'offset' else 364),
                                score=.7 if bad == 'weak' else .99)] * (2 if bad == 'extra' else 1)

    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', row)

    def frames(skip_first, timeout):
        assert not skip_first
        for i in range(1 if bad == 'single' else 7):
            ui.clock += .65
            ui.frames += 1
            ui.device.image[120:180, 400:468] = 15 if bad == 'frozen' else 70 * (ui.frames % 3)
            ui.yaw = 72.4 if i % 2 == 0 else 33.8
            if bad == 'drift' and i:
                ui.minimap.position = (120., 1227.)
            if bad == 'expiry' and i:
                ui.clock = 13.
            if bad == 'active' and i:
                board._active.return_value = False
            if bad == 'late_plate' and i >= 2:
                monkeypatch.setattr('tasks.explore.minigames.monument_corner._protected', lambda _: True)
            yield None

    def pulse(device, direction, ms):
        assert ui.frames >= 2 and not ui.device.click.called and 400 <= ms <= 540
        assert 100. < direction < 110.
        if bad == 'stall':
            return
        heading = math.radians(direction + 32. + GotoController.CONE_OFFSET)
        if bad == 'side':
            heading += math.pi / 4.
        distance = ms * speed / 1000.
        p = ui.minimap.position
        ui.minimap.position = p[0] + distance * math.sin(heading), p[1] + distance * math.cos(heading)

    ui.loop.side_effect = frames
    monkeypatch.setattr(recovery, 'walk_pulse', Mock(side_effect=pulse))
    return board, steps[1]['pos']


@pytest.mark.parametrize('speed', [1.15, 1.3, 1.65, 2.])
def test_short_pulse_uses_the_inner_heading_and_never_taps_the_visible_row(monkeypatch, speed):
    board, point = _board(monkeypatch, speed=speed)
    assert recovery.finish_west_turn(board, point)
    assert math.dist(board.ui.minimap.position, board_module._PRESS_STANCE) <= .65
    assert 1.4 <= math.dist(board.ui.minimap.position, point[:2]) <= 2.4
    recovery.walk_pulse.assert_called_once()
    board.ui.device.click.assert_not_called()
    board.ui._mg_move_to.assert_not_called()
    board.ui._mg_claim_all_rewards.assert_not_called()


def test_a_frame_without_a_view_is_followed_by_the_next_one(monkeypatch):
    board, point = _board(monkeypatch, 'blink')
    assert recovery.finish_west_turn(board, point)
    recovery.walk_pulse.assert_called_once()
    assert board.ui.frames == 7


@pytest.mark.parametrize('bad', [
    'jp', 'before_push', 'already_lowered', 'solved', 'height', 'gate', 'wall', 'water', 'unknown',
    'plate', 'combat', 'lock', 'hp', 'blind', 'changed', 'hidden', 'push', 'offset', 'weak', 'extra',
    'frozen', 'single', 'drift', 'expiry', 'active', 'late_plate', 'side', 'stall',
])
def test_no_repeat_when_approach_or_fresh_landing_is_unverified(monkeypatch, bad):
    board, point = _board(monkeypatch, bad)
    ui = board.ui
    if bad == 'before_push':
        board.tablets.remove(recovery.MOVED)
    elif bad == 'already_lowered':
        board.raised.remove(point)
    elif bad == 'solved':
        board.solved = 1
    elif bad == 'height':
        ui.nav_height_here.return_value = 242.
    elif bad == 'gate':
        ui.nav_gate_at.return_value = True
    elif bad == 'wall':
        ui.nav_flight_clear_of_gates.return_value = False
    elif bad == 'water':
        monkeypatch.setattr(ui.nav_walk(101000), 'line', lambda *a: SimpleNamespace(water=.5))
    elif bad == 'unknown':
        ui._has_nav_context.return_value = False
    elif bad == 'plate':
        monkeypatch.setattr('tasks.explore.minigames.monument_corner._protected', lambda _: True)
    elif bad == 'combat':
        ui.is_combo.return_value = True
    elif bad == 'lock':
        ui.is_field_locked_on.return_value = True
    elif bad == 'hp':
        ui.hp_ratio.return_value = .7
    assert not recovery.finish_west_turn(board, point)
    assert recovery.walk_pulse.call_count == int(bad in ('late_plate', 'side', 'stall'))
    ui.device.click.assert_not_called()
    ui._mg_move_to.assert_not_called()


def test_switch_still_requires_the_original_colour_and_row_after_overshoot(monkeypatch):
    board, point = _board(monkeypatch)
    ui = board.ui
    ui.minimap.position = (118.75, 1221.56)
    crossed = []

    def move(goal, threshold):
        crossed.append(goal[:2])
        assert threshold == .65
        if len(crossed) == 3:
            ui.minimap.position = recovery.CORNER_STOP
            return False
        ui.minimap.position = goal[:2]
        return True

    board._walk = move
    board._inspect_object = Mock(return_value=False)
    board._row = Mock()
    assert not board._toggle(point)
    assert crossed == list(board_module._WEST_CORNERS)
    recovery.walk_pulse.assert_called_once()
    board._inspect_object.assert_called_once_with(point, board_module.PRESS, before=True)
    board._row.assert_not_called()
    assert point in board.raised
    ui.device.click.assert_not_called()
