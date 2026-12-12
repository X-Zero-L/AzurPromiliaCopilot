"""T13 遗碑方阵. Only the world HUD and its interaction rows are simulated."""

import math
from types import SimpleNamespace

import pytest

from tasks.explore.minigames import monument, runner
from tasks.explore.minigames.data import minigame_spec, minigame_specs, solve_t13_monument_square
from tasks.map.world.world import DONE, FAILED, SKIP


def test_monument_plans_leave_completed_tablets_and_clear_the_push_side():
    for spec in minigame_specs(types=[13]):
        if not spec.objects_by_tag('des'):
            continue
        goals = {spec.object_world_pos(o)[:2] for o in spec.objects_by_tag('des')}
        raised = {spec.object_world_pos(o) for o in spec.objects_by_spawner(6021500)}
        solved = set()
        for step in solve_t13_monument_square(spec):
            if step['action'] == 'toggle_za':
                raised.symmetric_difference_update({step['pos']})
                continue
            assert step['box_pos'][:2] not in solved
            assert all(math.dist(p[:2], step['stand_pos'][:2]) > 1.5 for p in raised)
            if step['to_pos'][:2] in goals:
                solved.add(step['to_pos'][:2])
        assert solved == goals


def test_monument_direction_from_measured_position():
    step = solve_t13_monument_square(minigame_spec(10182), initially_raised=False)[3]
    # The logged walk timed out, but the actor was on the right side and the push worked.
    assert monument.push_aligned((216.91, 340.41), step)
    assert not monument.push_aligned(None, step)
    assert not monument.push_aligned((216.93, 343.72), step)
    assert not monument.push_aligned((214.63, 342.32), step)
    assert monument.approach_flank((216.93, 343.72), step)
    assert monument.approach_flank((216.91, 340.41), step) is None


class Board:
    """One tablet, three pushes (pl=10166). Its start prompt is by the stone, never by root."""
    CHEST_TAPS = CHEST_ROW_WAIT = CHEST_RETAP = 1

    def __init__(self, monkeypatch, failure=None):
        self.spec = minigame_spec(10166)
        self.plan = [s for s in solve_t13_monument_square(self.spec) if s['action'] == 'push']
        self.pillar = self.spec.object_world_pos(self.spec.objects_by_tag('za')[-1])
        self.up = True
        monkeypatch.setattr(monument, 'pillar_up', lambda _: self.up)
        self.minimap = SimpleNamespace(position=self.spec.pos[:2], update=lambda *a, **k: self.minimap.result)
        self.device = SimpleNamespace(image=object(), click=self.click)
        self.turns = []
        self.joystick = SimpleNamespace(camera_turn=self.turns.append)
        self.active = False
        self.clicks = []
        self.tablet = self.plan[0]['box_pos']
        self.failure = failure
        self.chest_count = 0
        self.tried_reward = False
        monkeypatch.setattr(runner, 'find_safe_interact_row', self.row)
        monkeypatch.setattr(monument.OCR_MONUMENT_PROGRESS, 'ocr_single_line', lambda _: '0/1')
        monkeypatch.setattr(monument.MonumentSquare, '_step_closer', lambda *args: False)

    def _mg_dismount(self):
        pass

    def _mg_move_to(self, plane, point, **kw):
        assert not kw['allow_fly']
        if self.failure == 'stuck':
            return False
        self.minimap.position = point[:2]
        return True

    def _mg_settle(self, seconds):
        pass

    def loop(self, *, skip_first, timeout):
        assert not skip_first
        return range(4)

    def is_in_main(self):
        return True

    def appear(self, button, **kw):
        return self.active

    def camera_set(self, angle, threshold):
        self.minimap.result = SimpleNamespace(position=self.minimap.position, camera=angle)
        return True

    def row(self, image, keywords):
        if self.active and self.minimap.position == self.pillar[:2]:
            return '按压', '按压'
        if math.dist(self.minimap.position, self.tablet[:2]) > 2.2:
            return None
        if not self.active:
            return ('开启玩法', '开启玩法') if self.failure != 'unknown' else ('开启玩法购买', 'forbidden')
        return '推动', '推动'

    def click(self, action):
        self.clicks.append(action)
        if action == '开启玩法':
            self.active = self.failure != 'inactive'
        elif action == '按压':
            if self.failure != 'ignored_press':
                self.up = not self.up
        elif action == '推动':
            if self.failure == 'ignored':
                return
            self.tablet = self.plan[self.clicks.count('推动') - 1]['to_pos']
            if self.failure == 'sideways':
                self.tablet = self.spec.pos
            if self.clicks.count('推动') == 3 and self.failure != 'counter_still_zero':
                self.active = False

    def interact_until_gone(self, interactions, **kw):
        self.tried_reward = True
        assert self.minimap.position == self.spec.object_world_pos(self.spec.objects_by_tag('chest')[0])[:2]
        return self.failure != 'missing_chest'


def test_monument_activation_and_verified_reward(monkeypatch):
    ui = Board(monkeypatch)
    assert runner.WorldMinigames.solve_t13_monument_square(ui, ui.spec) == DONE
    assert ui.clicks == ['开启玩法', '按压', '推动', '推动', '推动']
    assert ui.tried_reward and ui.chest_count == 1
    assert runner.WorldMinigames.solve_t13_monument_square(ui, minigame_spec(10179)) == SKIP


@pytest.mark.parametrize('failure, clicks', [
    ('unknown', 0), ('stuck', 0), ('inactive', 1), ('ignored_press', 2), ('ignored', 3),
    ('sideways', 3), ('counter_still_zero', 5), ('missing_chest', 5),
])
def test_monument_aborts_on_unconfirmed_step(monkeypatch, failure, clicks):
    ui = Board(monkeypatch, failure)
    assert runner.WorldMinigames.solve_t13_monument_square(ui, ui.spec) == FAILED
    assert len(ui.clicks) == clicks
    assert ui.tried_reward == (failure == 'missing_chest')
    assert ui.chest_count == 0


def test_monument_pillar_keeps_same_action_but_changes_colour(monkeypatch):
    ui = Board(monkeypatch)
    ui.active = True
    board = monument.MonumentSquare(ui, ui.spec)
    assert ui.pillar in board.raised
    assert board._toggle(ui.pillar)
    assert ui.pillar not in board.raised
    assert board._toggle(ui.pillar)
    assert ui.pillar in board.raised and ui.clicks == ['按压', '按压']
    monkeypatch.setattr(monument, 'pillar_up', lambda _: None)
    assert not board._toggle(ui.pillar)
    assert ui.clicks == ['按压', '按压']


def test_monument_pillar_ignores_background_and_distinguishes_raised_from_lowered():
    import numpy as np

    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    frame[:250] = (242, 138, 67)
    assert monument.pillar_up(frame) is None
    frame[419:560, 473:593] = (242, 138, 67)
    assert monument.pillar_up(frame) is True
    frame[419:560, 473:593] = (71, 151, 246)
    assert monument.pillar_up(frame) is False
    frame[500:615, 868:980] = (242, 138, 67)
    assert monument.pillar_up(frame) is True


def test_monument_10166_uses_one_pillar_as_a_stop_and_lowers_the_other():
    spec = minigame_spec(10166)
    toggle, first, second, third = solve_t13_monument_square(spec)
    assert toggle == {'action': 'toggle_za', 'pos': (254.168, -113.41, 132.865)}
    assert first['to_pos'] == second['box_pos'] == (245.943, -115.511, 132.865)
    assert second['to_pos'] == third['box_pos'] == (249.008, -110.333, 132.865)
    assert third['to_pos'] == spec.object_world_pos(spec.objects_by_tag('des')[0])


@pytest.mark.parametrize('cameras, expected', [
    ((24, 78, 30, 31), True),  # pl=10166 second push. Correct after late camera drift.
    ((55, 55, 31, 31), True),  # One measured correction. Do not pan twice on delayed video.
    ((84, 84, 48, 48), True),  # PL10166, against the south wall after lowering the pillar.
    ((70, 70, 70, 70), False),
    ((24, 78, 78, 78), False),
    ((24, 37, 24, 37), False),  # close to target, but still swinging
    ((None, 31, None, 31), False),
])
def test_monument_camera_must_be_stable_on_both_prompt_frames(monkeypatch, cameras, expected):
    ui = Board(monkeypatch)
    board = monument.MonumentSquare(ui, ui.spec)
    ui.active = True
    step = solve_t13_monument_square(ui.spec, initially_raised=False)[1]
    fixes = iter(SimpleNamespace(position=(242.68, -115.72), camera=c, rotation=116) for c in cameras)
    ui.minimap.update = lambda *a, **kw: next(fixes)
    ui.device.click = ui.clicks.append
    assert board._row(monument.PUSH, click=True, push=step) is expected
    assert ui.clicks == (['推动'] if expected else [])
    if cameras[0] == 55:
        assert len(ui.turns) == 1 and -12 < ui.turns[0] < -10


def test_monument_damps_the_next_pan_at_a_wall(monkeypatch):
    ui = Board(monkeypatch)
    ui.active = True
    ui.loop = lambda **kwargs: range(6)
    board = monument.MonumentSquare(ui, ui.spec)
    cameras = iter((65, 65, 350, 350, 31, 31))
    ui.minimap.update = lambda *a, **k: SimpleNamespace(position=(242.68, -115.72), camera=next(cameras))
    ui.device.click = ui.clicks.append
    assert board._row(monument.PUSH, click=True, push=solve_t13_monument_square(ui.spec, initially_raised=False)[1])
    assert ui.clicks == ['推动']
    assert len(ui.turns) == 2 and -16 < ui.turns[0] < -14 and 8 < ui.turns[1] < 11


def test_monument_last_fraction_of_a_metre_releases_before_receiving_the_next_frame(monkeypatch):
    from unittest.mock import MagicMock

    spec = minigame_spec(10166)
    step = solve_t13_monument_square(spec, initially_raised=False)[2]
    fix = SimpleNamespace(position=(244.82, -108.19), camera=121)
    ui = SimpleNamespace(device=MagicMock(), minimap=SimpleNamespace(update=lambda *a, **k: fix),
                         _mg_settle=MagicMock())
    touch = MagicMock()
    for method in ('down', 'commit', 'move', 'wait', 'up'):
        getattr(touch, method).return_value = touch
    monkeypatch.setattr('tasks.map.control.joystick.TouchBuilder', lambda *a, **k: touch)
    assert monument.MonumentSquare(ui, spec)._step_closer(step)
    assert [call[0] for call in touch.method_calls[-4:]] == ['wait', 'up', 'commit', 'send']
    assert 180 <= touch.wait.call_args.args[0] <= 320
