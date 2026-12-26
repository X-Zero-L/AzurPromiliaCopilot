"""Reproduce the two bad readings at the west tablet and the following lateral slide."""
import math
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from tasks.explore.minigames import monument_corner as corner
from tasks.explore.minigames.cones import UNREAD
from tasks.explore.minigames.runner import OCR_MG_INTERACT
from tasks.map.minimap.minimap import MinimapTracker
from tests.explore.test_monument_corner import _session

LAST = (892.36, -12.12)
SLIDE = (893.24, -11.31)
BEND = (893.6, -12.9)


@pytest.mark.parametrize('bad', [
    None, 'solved', 'raised', 'gate_view', 'height', 'held', 'locked', 'hp', 'wrong_plane', 'global',
    'weak', 'old', 'no_arrow', 'other_direction', 'border', 'bad_match', 'drift', 'missing', 'disagree',
])
def test_051229_measure_the_two_inner_rings_without_changing_the_shared_tracker(monkeypatch, bad):
    board, target, _ = _session(monkeypatch, 20388)
    ui = board.ui
    ui.is_world_dead.return_value = False
    ui.appear.return_value = bad == 'gate_view'
    ui.is_fly_up_visible.return_value = bad == 'height'
    ui.joystick.is_down = bad == 'held'
    ui.is_field_locked_on.return_value = bad == 'locked'
    ui.is_hp_bar.return_value = True
    ui.hp_ratio.return_value = .92 if bad == 'hp' else 1.
    if bad == 'solved':
        board.solved = 1
    if bad == 'raised':
        board.raised.add(target)
    mm = ui.minimap = Mock(spec=MinimapTracker)
    mm.plane = 100000 if bad == 'wrong_plane' else 101000
    mm.map = SimpleNamespace(screen_to_bearing=lambda a: a)
    mm.result = SimpleNamespace(position=SLIDE if bad == 'old' else LAST, similarity=.94,
                                inlier=.56 if bad == 'weak' else .66, local=bad != 'global', camera=18.5)
    mm.get_minimap.return_value = np.zeros((128, 128, 3), np.uint8)
    mm.update_rotation.return_value = {'no_arrow': None, 'other_direction': 238.}.get(bad, 109.)
    mm._locate.return_value = SimpleNamespace(
        position=SLIDE if bad == 'drift' else LAST, border=bad == 'border',
        similarity=.90 if bad == 'bad_match' else .94, inlier=.66)
    mm.CONE_RADIUS = (14, 56)
    mm.update_camera.side_effect = [354., {'missing': None, 'disagree': 9.}.get(bad, 357.)]
    state = bad in ('solved', 'raised', 'gate_view', 'height', 'held', 'locked', 'hp')
    assert corner._west_quiet(board) is not state
    if not state:
        assert corner._west_yaw(board, LAST, 121.) == (None if bad else pytest.approx(355.5))
    assert mm.CONE_RADIUS == (14, 56) and mm.result.camera == 18.5
    mm.update.assert_not_called()
    ui.device.click.assert_not_called()


@pytest.mark.parametrize('here,expected', [
    (SLIDE, True), ((893.25, -11.34), True), ((893.24, -11.33), True), (LAST, False),
    ((891.58, -11.26), False), ((893.24, -10.91), False), ((894.56, -11.55), False),
])
def test_only_a_forward_component_with_clearance_on_both_sides_is_recoverable(monkeypatch, here, expected):
    board, target, _ = _session(monkeypatch, 20388)
    box, corners = corner._route(board, target)
    assert corner._side_step(board, box, corners[1:], LAST, here) is expected
    assert not corner._side_step(board, box, corners, LAST, here)
    assert not corner._side_step(board, box, corners[1:], BEND, here)
    board.ui.nav_flight_clear_of_gates.return_value = False
    assert not corner._side_step(board, box, corners[1:], LAST, here)


@pytest.mark.parametrize('bad', [
    None, 'bad_first', 'bad_second', 'different', 'stalled', 'one', 'frozen', 'lost', 'other', 'enemy',
    'progress', 'row', 'stale', 'gate', 'drift', 'unsafe', 'late', 'blocked', 'sideways', 'repeat', 'too_far',
    'noise', 'sweep', 'blink_first', 'blink_second', 'blink_review', 'blind_review', 'hurt_first', 'hurt_review',
])
def test_check_two_empty_views_then_one_short_step_to_the_original_bend(monkeypatch, bad):
    board, target, _ = _session(monkeypatch, 20388)
    ui = board.ui
    ui.minimap.position = (891.41, -10.53)
    ui.yaw = 350.1
    ui.now = 0.
    ui.review = False
    ui.n = 0
    ui.asked = []
    ui.joystick.is_down = ui.is_world_dead.return_value = ui.is_field_locked_on.return_value = False
    ui.is_fly_up_visible.return_value = False
    ui.is_hp_bar.return_value = True
    ui.hp_ratio.side_effect = lambda: .9 if bad == ('hurt_review' if ui.review else 'hurt_first') else 1.
    steady = corner.walk_pulse.side_effect
    monkeypatch.setattr(corner, 'time', SimpleNamespace(monotonic=lambda: ui.now))
    monkeypatch.setattr(corner.OCR_MONUMENT_PROGRESS, 'ocr_single_line',
                        lambda _: '1/2' if bad == 'progress' and ui.n == 1 else '0/2')

    def frames(skip_first, **kw):
        ui.review = skip_first
        for i in range({'one': 1, 'blink_review': 4, 'blind_review': 20}.get(bad, 2) if skip_first else 45):
            ui.review = skip_first
            ui.n = i
            ui.now += .45
            ui.device.image[120:180, 400:468] = 50 if skip_first and bad in ('frozen', 'noise') else 70*(i % 3)
            if skip_first and i == 1:
                if bad == 'noise':
                    ui.device.image[120:540:8, 240:1060:8] += 36
                if bad == 'sweep':
                    ui.device.image[120:340, 240:1060] = 80
                if bad == 'lost':
                    ui.nav_height_here.return_value = 233.96
                if bad == 'other':
                    ui.appear.return_value = True
                if bad == 'enemy':
                    monkeypatch.setattr(corner, 'enemy_bars', lambda _: [1])
                if bad == 'unsafe':
                    monkeypatch.setattr(corner, '_protected', lambda _: True)
                if bad == 'gate':
                    ui.nav_gate_at.side_effect = lambda plane, p: p == (895., -15.7)
                if bad == 'drift':
                    ui.minimap.position = (893.03, -11.33)
            yield

    def read(_):
        if ui.n == 1:
            if bad == 'late':
                ui.now += 2.
            if bad == 'stale':
                ui.device.image = ui.device.image.copy()
            if bad == 'row':
                return [object()]
        return []

    def yaw(board, p, heading):
        if ui.review:
            assert heading == pytest.approx(122.17, abs=.05)
            if bad == 'blind_review' or (bad == 'blink_review' and ui.n == 1):
                return None
            return 359. if bad == 'different' else 353.
        place = 'second' if p == LAST else 'first'
        ui.asked.append(place)
        if bad == 'bad_' + place or (bad == 'blink_' + place and ui.asked.count(place) == 1):
            return None
        return 355.4 if place == 'second' else 353.

    def pulse(device, direction, ms):
        n = corner.walk_pulse.call_count
        if n == 1:
            ui.minimap.position, ui.yaw = (890.84, -11.24), 13.4
        elif n == 2:
            assert direction == pytest.approx(corner.bearing(ui.minimap.position, BEND) - 350.)
            ui.minimap.position, ui.yaw = LAST, 18.5
        elif n == 3:
            assert direction == pytest.approx(corner.bearing(LAST, BEND) - 352.4)
            ui.minimap.position, ui.yaw = LAST if bad == 'stalled' else SLIDE, 351.
        elif n == 4:
            assert ms == 750 and direction == pytest.approx(corner.bearing(SLIDE, BEND) - 350.)
            if bad == 'blocked':
                return
            if bad in ('sideways', 'repeat', 'too_far'):
                ui.minimap.position = {'sideways': (894.24, -12.1), 'repeat': (894.1, -10.6),
                                       'too_far': (893.61, -13.1)}[bad]
                return
            steady(device, direction, ms)
        else:
            steady(device, direction, ms)

    ui.loop.side_effect = frames
    corner.walk_pulse.side_effect = pulse
    monkeypatch.setattr(corner, '_west_yaw', yaw)
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', read)
    fine = bad in (None, 'blink_first', 'blink_second', 'blink_review')
    assert corner.approach_corner(board, target) is fine
    if bad == 'hurt_first':
        assert not ui.asked
    if bad in ('bad_first', 'bad_second'):
        assert ui.asked.count(bad[4:]) == UNREAD + 1
    if fine:
        assert 4 < corner.walk_pulse.call_count <= 14 and math.dist(ui.minimap.position, target[:2]) <= 2.35
    else:
        count = 4 if bad in ('blocked', 'sideways', 'repeat', 'too_far') else 3
        assert corner.walk_pulse.call_count == {'bad_first': 1, 'hurt_first': 1, 'bad_second': 2}.get(bad, count)
    ui.device.click.assert_not_called()
    ui._mg_move_to.assert_not_called()
    ui.camera_set.assert_not_called()
    ui.field_fight.assert_not_called()
