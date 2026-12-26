"""Reproduce the two independent confirmation loops at the PL20093 landing."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from tasks.explore.minigames import race_fris_cone, stronghold, stronghold_edge, stronghold_facing as facing
from tasks.explore.minigames.cones import UNREAD
from tasks.map.world.world import FAILED, SKIP
from tests.explore.test_stronghold_facing import _frame, _session


def test_034538_two_encodings_of_one_view_cannot_confirm_the_opening(monkeypatch):
    ui, spec = _session(monkeypatch, 20093)
    review = facing.FirstView.for_site(spec)
    monkeypatch.setattr(facing, '_ground', lambda *a: True)
    monkeypatch.setattr(race_fris_cone, '_inner_cone', lambda *a: 82.3)
    # The last JPEG and WebP agreed at every sampled pixel within the
    # existing tolerance, although their minimap inlier counts differed.
    for p, quality, colour in (
        ((884.97, 1117.89), .538, 100),
        ((884.94, 1117.92), .555, 103),
        ((884.94, 1117.92), .555, 100),
    ):
        ui.current.position, ui.current.similarity, ui.current.inlier = p, .987, quality
        _frame(ui, colour, 83.)
        review.observe(ui, (0, 0), 100.)
        ui.joystick.camera_turn.assert_not_called()
    assert review.stationary and not review.finished and review.sent is None


@pytest.mark.parametrize('case', [
    'settled', 'repeated', 'one', 'weak', 'frozen', 'drifting', 'timeout', 'global', 'height', 'cone', 'hp',
    'locked', 'wild', 'special', 'enemy', 'popup', 'different_state', 'blink', 'blind',
])
def test_plateau_relocalisation_discards_the_outer_objective_pair(monkeypatch, case):
    ui, spec = _session(monkeypatch, 20093)
    ui.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
    ui.current.similarity = .985
    ui.nav_height_here.side_effect = lambda _: 214.7
    monkeypatch.setattr(stronghold, 'time', SimpleNamespace(monotonic=lambda: ui.now))
    monkeypatch.setattr(stronghold, 'game_lang', lambda: 'cn')
    monkeypatch.setattr(stronghold, 'enemy_bars', lambda _: [])
    monkeypatch.setattr(stronghold, '_objectives', lambda *a: (
        (1, 0) if case == 'different_state' and ui.index == 2 else (0, 0)))
    monkeypatch.setattr(stronghold_edge, 'upper_arrival', lambda *a: True)
    approach = Mock(return_value=True)
    monkeypatch.setattr(stronghold_edge, 'upper_approach', approach)
    monkeypatch.setattr(facing, '_ground', lambda *a: case != 'height' or ui.index != 2)
    monkeypatch.setattr(facing, 'select_targets', lambda *a, **kw: [SimpleNamespace(position=(905., 1118.))])
    reader = Mock(side_effect=lambda *a: (
        None if case == 'blind' or (case in ('cone', 'blink') and ui.index == 2) else 82.3))
    monkeypatch.setattr(race_fris_cone, '_inner_cone', reader)
    first, second = (884.98, 1117.33), (884.97, 1117.89)
    positions = [first, second, second]
    if case == 'one':
        positions.pop()
    if case == 'repeated':
        positions = [first, second, first, second, second]
    if case == 'drifting':
        positions = [first, second] * 6
    if case == 'blink':
        positions = [first] + [second] * 4
    if case == 'blind':
        positions = [second] * 20

    def frames(**kw):
        for ui.index, p in enumerate(positions):
            ui.joystick.camera_turn.assert_not_called()
            level = 100 if case == 'frozen' and ui.index == 2 else 30 + 70 * (ui.index % 3)
            _frame(ui, level, 83.)
            ui.current.position, ui.current.inlier = p, .555
            if ui.index == 2:
                if case == 'weak':
                    ui.current.inlier = .538
                if case == 'timeout':
                    ui.now += 5.
                if case == 'global':
                    ui.current.local = False
                if case == 'hp':
                    ui.hp_ratio.return_value = .95
                if case == 'locked':
                    ui.is_field_locked_on.return_value = True
                if case == 'wild':
                    ui.field_kibo_plates.return_value = [object()]
                if case == 'special':
                    ui.field_special_kibo.return_value = 'rare'
                if case == 'enemy':
                    monkeypatch.setattr(facing, 'enemy_bars', lambda _: [object()])
                if case == 'popup':
                    ui.appear.return_value = True
            yield

    ui.loop.side_effect = frames
    assert stronghold.clear_stronghold(ui, spec) == (SKIP if case in ('wild', 'special') else FAILED)
    if case == 'blind':
        # The first view gives up, and the round ends without a turn
        assert reader.call_count == UNREAD + 1
    else:
        assert ui.index == (9 if case == 'drifting' else len(positions) - 1)
    assert ui.joystick.camera_turn.call_count == int(case in ('settled', 'repeated', 'blink'))
    approach.assert_not_called()
    ui._mg_move_to.assert_not_called()
    ui.field_fight.assert_not_called()
    ui.joystick_hold.assert_not_called()
    ui.device.click.assert_not_called()
