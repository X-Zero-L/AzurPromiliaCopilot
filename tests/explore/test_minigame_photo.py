"""T21 viewfinder progression and reward evidence."""
from types import SimpleNamespace

import pytest

from tasks.explore.minigames import runner
from tasks.explore.minigames.data import minigame_spec
from tasks.map.world.world import FAILED


def _camera(monkeypatch, views):
    ui = runner.WorldMinigames.__new__(runner.WorldMinigames)
    clicks = []
    ui.device = SimpleNamespace(click=clicks.append, image=SimpleNamespace(ndim=3))
    ui.loop = lambda **kwargs: range(1)
    ui.is_in_main = lambda: False
    ui.appear = lambda asset: False
    ui._mg_settle = lambda *_a: None
    samples = iter(views)
    monkeypatch.setattr(runner.OCR_SCENIC_VIEW, 'ocr_single_line', lambda _: next(samples))
    monkeypatch.setattr(runner, 'is_scenic_camera_shutter', lambda _: True)
    return ui, clicks


def test_t21_rechecks_camera_after_swallowed_tap(monkeypatch):
    ui, clicks = _camera(monkeypatch, ['视角01', '视角01', '视角02', '视角03', '视角03'])
    assert ui._t21_select_view(3, 3)
    assert clicks == [runner.SCENIC_VIEW_NEXT] * 3


@pytest.mark.parametrize('bad_view', ['', '视角00', '视角04', '视角02/5', '当前视角01', '096170'])
def test_t21_invalid_index_never_advances(monkeypatch, bad_view):
    ui, clicks = _camera(monkeypatch, [bad_view])
    assert not ui._t21_select_view(2, 3)
    assert not clicks


def test_t21_view_must_stabilize_before_shooting(monkeypatch):
    ui, clicks = _camera(monkeypatch, ['视角02', '视角01'])
    assert not ui._t21_select_view(2, 2)
    assert not clicks


def test_t21_missing_shutter_never_advances(monkeypatch):
    ui, clicks = _camera(monkeypatch, ['视角01'])
    monkeypatch.setattr(runner, 'is_scenic_camera_shutter', lambda _: False)
    assert not ui._t21_select_view(2, 3)
    assert not clicks


def test_t21_disappearing_viewfinder_before_shot_is_not_completion(monkeypatch):
    ui, clicks = _camera(monkeypatch, ['视角02', '视角02'])
    ui._mg_move_to = lambda *a, **kw: True
    ui._mg_dismount = lambda: None
    ui._mg_trigger_prompt = lambda *a, **kw: '寻觅潜影'
    ui._mg_dismiss_intro = lambda **kw: None
    active = iter([True, False])
    ui._t21_is_viewfinder_open = lambda: next(active)
    ui._mg_safe_exit = lambda: True
    assert ui.solve_t21_scenic_challenge(minigame_spec(10147)) == FAILED
    assert not clicks


def test_t21_pl10147_short_turn_releases_before_first_post_input_frame():
    ui = runner.WorldMinigames.__new__(runner.WorldMinigames)
    spec = minigame_spec(10147)
    first = SimpleNamespace(position=(-397.46, -352.75), rotation=50, camera=239, similarity=.974, inlier=.85)
    after = SimpleNamespace(position=(-397.59, -352.89), rotation=225, camera=239, similarity=.973, inlier=.84)
    frames = iter([first, after, after])
    ui.minimap = SimpleNamespace(update=lambda _: next(frames))
    ui.is_in_main = lambda: True
    events = []
    ui.device = SimpleNamespace(
        stuck_record_add=lambda _: None, stuck_record_clear=lambda: None,
        touch_send=lambda builder: events.append(builder), image=None,
    )
    ui._mg_settle = lambda *_a: events.append('wait')
    ui._mg_face_nearby(spec.pos)
    assert len(events) == 3 and events[0] == events[-1] == 'wait'
    assert events[1].commands[-2:] == ['u 1\n', 'c\n']
    assert events[1].delay <= 150
    # Already in the beam's interaction cone: do not walk through it on retry.
    ui._mg_face_nearby(spec.pos)
    assert events[3:] == ['wait']


def test_t21_pl10147_visible_search_objective_moves_diagonally_without_shooting(monkeypatch):
    import numpy as np

    ui, clicks = _camera(monkeypatch, ['视角02', '视角02'])
    ui.device.image = np.full((720, 1280, 3), 225, dtype=np.uint8)
    ui.device.image[148:168, 625:675] = (201, 88, 85)
    ui.device.image[148:168, 675:688] = (110, 178, 201)
    pans = []
    ui.device.drag = lambda p1, p2, **kw: pans.append((p2[0] - p1[0], p2[1] - p1[1]))
    ui._mg_move_to = lambda *a, **kw: True
    ui._mg_dismount = lambda: None
    ui._mg_trigger_prompt = lambda *a, **kw: '寻觅潜影'
    ui._mg_dismiss_intro = lambda **kw: None
    ui._mg_safe_exit = lambda: True
    assert ui.solve_t21_scenic_challenge(minigame_spec(10147)) == FAILED
    assert not clicks
    assert pans[0] == (-100, 55)
    x = y = 0
    sweep = set()
    for dx, dy in pans:
        x += dx
        y += dy
        sweep.add((x, y))
    assert sweep == {(x, y) for x in (-100, 0, 100) for y in (-55, 0, 55) if (x, y) != (0, 0)}


@pytest.mark.parametrize('hits, accepted', [([True, True], True), ([True, False], False), ([False], False)])
def test_t21_two_found_frames_before_shutter(monkeypatch, hits, accepted):
    ui, _ = _camera(monkeypatch, [])
    found = iter(hits)
    ui.appear = lambda asset: asset is runner.MG_PHOTO_FOUND and next(found)
    assert ui._t21_target_framed() is accepted


def test_t21_verified_photo_does_not_depend_on_an_unreadable_minimap():
    from tasks.map.route.planner import RouteStop
    from tasks.map.world.world import DONE

    ui = runner.WorldMinigames.__new__(runner.WorldMinigames)
    spec = minigame_spec(10147)
    target = spec.to_route_target()
    stop = RouteStop(target.position, 'minigame', target=target)
    ui.mg_rest_enabled = False
    ui.device = SimpleNamespace(image=None)
    ui.is_in_main = lambda: True
    ui.solver_for_type = lambda _: lambda s: DONE
    ui._verify_minimap_icon_cleared = lambda _: pytest.fail('direct reward should not require a separate icon')
    results = []
    ui._mg_stats_record = lambda s, r: results.append(r)
    assert ui.collect_minigame(stop) == DONE
    assert results == [DONE]
