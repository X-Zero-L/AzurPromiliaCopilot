"""Reproduce the false camera turn immediately before PL20389's northern approach."""
import math
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from tasks.explore.minigames import monument_gap as gap
from tasks.explore.minigames.cones import UNREAD
from tasks.map.control.waypoint import GotoController
from tasks.map.minimap.minimap import MinimapTracker
from tests.explore.test_monument_northeast import entry as entry


@pytest.mark.parametrize('bad', [
    None, 'old', 'global', 'weak', 'other_plane', 'no_arrow', 'other_arrow', 'missing', 'border', 'drift',
    'weak_fit', 'lost_inner', 'lost_outer', 'disagree', 'wrong_way',
])
def test_025700_disjoint_rings_at_the_bend_cannot_change_the_shared_tracker(bad):
    tracker = Mock(spec=MinimapTracker)
    tracker.plane = 100000 if bad == 'other_plane' else 101000
    fix = SimpleNamespace(position=gap._PAD_BEND, camera=21.6, local=bad != 'global',
                          similarity=.898, inlier=.78 if bad == 'weak' else .85)
    tracker.result = None if bad == 'old' else fix
    tracker.map = SimpleNamespace(screen_to_bearing=lambda v: v)
    tracker.get_minimap.return_value = np.zeros((128, 128, 3), np.uint8)
    tracker.update_rotation.return_value = {'no_arrow': None, 'other_arrow': 119.}.get(bad, 142.)
    tracker._locate.return_value = None if bad == 'missing' else SimpleNamespace(
        position=(987.9, 1373.38) if bad == 'drift' else fix.position, border=bad == 'border',
        similarity=.86 if bad == 'weak_fit' else .898, inlier=.85)
    tracker.CONE_RADIUS = (14, 56)
    tracker.update_camera.side_effect = [
        None if bad == 'lost_inner' else 53.1,
        {'lost_outer': None, 'disagree': 57., 'wrong_way': 21.}.get(bad, 56.3),
    ]
    assert gap._bend_yaw(tracker, object(), fix) == (None if bad else pytest.approx(54.7))
    assert tracker.CONE_RADIUS == (14, 56) and fix.camera == 21.6
    tracker.update.assert_not_called()


@pytest.mark.parametrize('bad', [
    None, 'normal', 'one', 'odd', 'late', 'frozen', 'lost', 'unsteady', 'held', 'changed', 'enemy', 'hp',
    'wild', 'alert', 'locked', 'gate', 'stale', 'blink', 'blind',
])
def test_025700_two_camera_checks_preserve_the_original_eastbound_segment(entry, monkeypatch, bad):
    ui, board, step = entry
    stops = [(987.74, 1378.51), (987.70, 1377.64), (986.95, 1376.58), (986.92, 1375.14),
             (986.92, 1374.16), (987.74, 1373.44)]
    ui.minimap.position = stops[0]
    ui.hp_ratio.return_value = 1.
    ui.is_world_dead.return_value = ui.is_fly_up_visible.return_value = ui.joystick.is_down = False
    ui.nav_gate_at.side_effect = lambda plane, p: bad == 'gate' and p == gap._PAD_ROUTE[-2]
    ui.is_field_locked_on.side_effect = lambda: bad == 'locked' and ui.tick == 11
    ui.field_kibo_plates.side_effect = lambda: [1] if bad == 'wild' and ui.tick == 11 else []
    monkeypatch.setattr(gap, 'enemy_bars', lambda _: [1] if bad == 'enemy' and ui.tick == 11 else [])
    monkeypatch.setattr(gap, '_alert_plate', lambda _: bad == 'alert' and ui.tick == 11)
    ui.clock = 0.
    monkeypatch.setattr(gap, 'time', SimpleNamespace(monotonic=lambda: ui.clock))

    def frames(**kw):
        for ui.tick in range({'one': 11, 'blink': 14, 'blind': 30}.get(bad, 12)):
            ui.clock += 2.3 if bad == 'late' and ui.tick == 11 else .6
            image = np.zeros((720, 1280, 3), np.uint8)
            image[120:240, 240:420] = 50 if bad == 'frozen' and ui.tick >= 10 else 60 * (ui.tick % 3)
            ui.device.image = image
            if ui.tick == 11:
                ui.minimap.position = gap._PAD_BEND
                ui.joystick.is_down = bad == 'held'
                if bad == 'hp':
                    ui.hp_ratio.return_value = .86
            yield

    def locate(*args, **kw):
        yaw = 52.1
        if ui.tick >= 10 and bad != 'normal':
            yaw = 20. if ui.tick == 10 else 28. if bad == 'odd' else 21.6
        return SimpleNamespace(position=ui.minimap.position, camera=yaw, plane=101000,
                               local=True, similarity=.898, inlier=.85)

    def read(*args):
        if bad == 'blind' or (bad == 'blink' and ui.tick == 11):
            return None
        if ui.tick == 11:
            if bad == 'changed':
                ui.device.image = ui.device.image.copy()
            if bad == 'stale':
                ui.clock += 1.3
            return {'unsteady': 57.6, 'lost': None}.get(bad, 54.7)
        return 54.85

    def pulse(device, direction, ms):
        ui.steps.append((ui.tick, direction, ms))
        if len(ui.steps) < len(stops):
            ui.minimap.position = stops[len(ui.steps)]

    ui.loop.side_effect = frames
    ui.minimap.update.side_effect = locate
    reader = Mock(side_effect=read)
    monkeypatch.setattr(gap, '_bend_yaw', reader)
    monkeypatch.setattr(gap, 'walk_pulse', pulse)
    assert not gap.start_from_east(board, step)
    assert len(ui.steps) == (6 if bad in (None, 'normal', 'blink') else 5)
    if bad == 'blink':
        assert ui.steps[-1][0] == 13 and reader.call_count == 4
    if bad == 'blind':
        assert reader.call_count == UNREAD + 1 and ui.tick == 10 + UNREAD
    if bad in (None, 'normal'):
        yaw = 52.1 if bad == 'normal' else 54.7
        expected = gap.bearing(gap._PAD_BEND, gap._PAD_ROUTE[-2]) - yaw - GotoController.CONE_OFFSET
        assert ui.steps[-1] == (11, pytest.approx(expected), 900)
        assert reader.call_count == (0 if bad == 'normal' else 2)
    ui.device.click.assert_not_called()


def test_025706_unexpected_landing_still_fails_even_inside_the_interaction_radius(entry):
    _, board, step = entry
    origin, here = (988.54, 1372.57), (989.31, 1372.52)
    assert math.dist(here, step['box_pos'][:2]) < 2.35
    assert not gap._west_arrived(board, origin, here, step['box_pos'])
