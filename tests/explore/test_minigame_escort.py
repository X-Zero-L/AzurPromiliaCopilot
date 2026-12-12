"""Regression cases for T26/T28, including the failed PL11005 detour and the five-Dulu layout."""
import math
from types import SimpleNamespace

import pytest

from assets.explore.asset import MG_SUBMAP_CHALLENGE_CHECK
from assets.story.asset import STORY_HIDE, STORY_SKIP
from tasks.explore.minigames import escort
from tasks.explore.minigames.data import minigame_spec, minigame_specs
from tasks.explore.minigames.runner import WorldMinigames
from tasks.map.world.world import DONE, FAILED, SKIP


def _ui(spec):
    ui = WorldMinigames.__new__(WorldMinigames)
    ui.minimap = SimpleNamespace(position=spec.pos[:2])
    ui.minimap.update = lambda *a, **kw: SimpleNamespace(position=ui.minimap.position, similarity=.95, inlier=.8)
    ui.device = SimpleNamespace(image=None)
    ui.is_in_main = lambda: True
    ui.appear = lambda button: button == MG_SUBMAP_CHALLENGE_CHECK
    ui.loop = lambda **kwargs: range(4)
    ui._mg_dismount = lambda: None
    ui.field_special_kibo = lambda: None
    ui.camera_set = lambda *a, **kw: True
    ui.moves = []
    ui.fights = []
    ui.prompts = []
    ui.device.click = ui.prompts.append
    ui.is_auto_fighting = lambda: False
    ui.interact_rows = lambda keyword: [SimpleNamespace(ocr_text='打开', button='cage', center=(810, 364))]

    def move(plane, pos, **kw):
        assert plane == spec.plane and not kw['allow_fly'] and not ui.map_mount
        ui.minimap.position = pos[:2]
        ui.moves.append(pos)
        return True

    def fight(**kw):
        assert kw['shiny_action'] == 'abort'
        ui.fights.append(ui.minimap.position)
        return 'win'

    ui._mg_move_to = move
    ui.field_fight = fight
    ui._mg_trigger_prompt = lambda _s, **kw: ui.prompts.append(kw['keywords']) or '对话'
    ui.interact_until_gone = lambda *a, **kw: True
    return ui


def test_t28_two_valid_reads_required(monkeypatch):
    ui = _ui(minigame_spec(11006))
    samples = iter([(1, 0, 1), (0, 0, 0), (0, 1, 1), (0, 1, 1)])
    monkeypatch.setattr(escort.OCR_RESCUED, 'ocr_single_line', lambda _: next(samples))
    monkeypatch.setattr(escort.OCR_ESCORTED, 'ocr_single_line', lambda _: (0, 1, 1))
    assert escort._escort_progress(ui) == (0, 0)
    # Impossible combination: arrived without having been rescued.
    monkeypatch.setattr(escort.OCR_RESCUED, 'ocr_single_line', lambda _: (0, 1, 1))
    monkeypatch.setattr(escort.OCR_ESCORTED, 'ocr_single_line', lambda _: (1, 0, 1))
    assert escort._escort_progress(ui) is None


def test_t28_waits_for_rescue_after_cage_interaction(monkeypatch):
    ui = _ui(minigame_spec(11006))
    samples = iter([(0, 1, 1), (0, 1, 1), (1, 0, 1), (1, 0, 1)])
    monkeypatch.setattr(escort.OCR_RESCUED, 'ocr_single_line', lambda _: next(samples))
    monkeypatch.setattr(escort.OCR_ESCORTED, 'ocr_single_line', lambda _: (0, 1, 1))
    assert escort._escort_progress(ui, wait_rescue=True) == (1, 0)


def test_t28_rescue_required_before_escort(monkeypatch):
    spec = minigame_spec(11006)
    ui = _ui(spec)
    monkeypatch.setattr(escort, '_escort_progress', lambda *a, **kw: (0, 0))
    assert ui.solve_t28_chick_escort(spec) == FAILED
    assert ui.moves == [spec.object_world_pos(spec.objects_by_tag(t)[0]) for t in ('trigger02', 'outCagePoint')]
    assert len(ui.fights) == 1
    assert ui.prompts == ['cage']
    assert ui.map_mount and not ui.chest_count


def test_t28_only_open_cage_at_the_exit_with_two_identical_readings():
    spec = minigame_spec(11006)
    ui = _ui(spec)
    points = {o.tag: spec.object_world_pos(o) for o in spec.objects}
    ui.minimap.position = points['trigger03'][:2]
    assert not escort._open_cage(ui, points)
    ui.minimap.position = points['outCagePoint'][:2]
    replies = iter(['打开', '打开宝箱', '糖心包菜', '糖心包菜'])
    ui.interact_rows = lambda _: [SimpleNamespace(ocr_text=next(replies), center=(811, 364), button='cage')]
    assert not escort._open_cage(ui, points)
    ui.is_auto_fighting = lambda: True
    assert not escort._open_cage(ui, points)
    assert not ui.prompts


def test_t28_pl11006_reacquires_after_moving_through_the_cage_and_walks_back():
    spec = minigame_spec(11006)
    ui = _ui(spec)
    points = {o.tag: spec.object_world_pos(o) for o in spec.objects}
    fixes = iter([(482.4, -5.9), (482.4, -5.9), (491.5, -10.1), (495, -14.9), (495, -14.9),
                  (491.38, -10.17), (491.38, -10.17)])
    ui.minimap.update = lambda *a, **kw: SimpleNamespace(position=next(fixes), similarity=.95, inlier=.8)
    ui._mg_move_to = lambda _, pos, **kw: ui.moves.append((pos, kw.get('speed', 'run'))) or True
    angles = []
    ui.camera_set = lambda deg, **kw: angles.append(deg) or True
    assert escort._approach_cage(ui, spec, points)
    assert ui.moves == [(points['outCagePoint'], 'run'), (points['outCagePoint'], 'walk')]
    assert len(angles) == 1 and 15 < angles[0] < 25


def test_t28_exit_can_be_outside_interaction_range(monkeypatch):
    spec = minigame_spec(11006)
    ui = _ui(spec)
    points = {o.tag: spec.object_world_pos(o) for o in spec.objects}
    ui.minimap.position = (491.2, -10.62)
    assert math.dist(ui.minimap.position, points['cage'][:2]) > 2.
    monkeypatch.setattr(escort, '_escort_progress', lambda ui: (0, 0))
    with escort.on_foot(ui):
        assert escort._close_cage_gap(ui, spec, points)
        assert math.dist(ui.moves[0][:2], points['cage'][:2]) == pytest.approx(1.65)
        assert not escort._close_cage_gap(ui, spec, points)
    assert not ui.prompts


def test_t28_camera_reacquired_after_combat_and_one_missed_approach():
    spec = minigame_spec(11006)
    ui = _ui(spec)
    points = {o.tag: spec.object_world_pos(o) for o in spec.objects}
    fixes = iter([(488.6, -17.6)] * 2 + [(489.2, -19)] * 2 + [(491.38, -10.17)] * 2)
    ui.minimap.update = lambda *a, **k: SimpleNamespace(position=next(fixes), camera=179., similarity=.95, inlier=.8)
    ui.map_camera = 21.
    ui.is_field_combat = lambda: False
    ui._mg_move_to = lambda *a, **kw: ui.moves.append((ui.map_camera, kw.get('speed', 'run'))) or len(ui.moves) == 2
    assert escort._approach_cage(ui, spec, points)
    assert ui.moves == [(176., 'walk'), (176., 'run')]


def test_t28_missing_hud_or_failed_move_never_fights(monkeypatch):
    spec = minigame_spec(11006)
    ui = _ui(spec)
    monkeypatch.setattr(escort, '_escort_progress', lambda *a, **kw: None)
    assert ui.solve_t28_chick_escort(spec) == FAILED
    monkeypatch.setattr(escort, '_escort_progress', lambda *a, **kw: (0, 0))
    ui._mg_move_to = lambda *a, **kw: False
    assert ui.solve_t28_chick_escort(spec) == FAILED
    assert not ui.fights and not ui.prompts and ui.map_mount


def test_t28_special_kibo_after_approach_blocks_attack(monkeypatch):
    spec = minigame_spec(11006)
    ui = _ui(spec)
    ui.field_special_kibo = lambda: ('shiny',) if ui.moves else None
    monkeypatch.setattr(escort, '_escort_progress', lambda *a, **kw: (0, 0))
    assert ui.solve_t28_chick_escort(spec) == SKIP
    assert not ui.fights and not ui.chest_count


def test_t28_escort_order_all_layouts(monkeypatch):
    for spec in minigame_specs(types=[28]):
        ui = _ui(spec)
        samples = iter([(0, 0), (0, 0), (1, 0), (1, 0), (1, 1)])
        monkeypatch.setattr(escort, '_escort_progress', lambda *a, **kw: next(samples))
        assert ui.solve_t28_chick_escort(spec) == DONE
        ambush = 'group02' if spec.id == 11005 else 'trigger01'
        tags = ('trigger02', 'outCagePoint', ambush, 'trigger03', 'chest')
        assert ui.moves == [spec.object_world_pos(spec.objects_by_tag(t)[0]) for t in tags]
        assert ui.fights == [ui.moves[0][:2], ui.moves[2][:2]]
        assert ui.chest_count == 1 and ui.map_mount


@pytest.mark.parametrize('arrived', [None, (1, 1)])
def test_t28_needs_golden_chest_even_if_hud_drops(monkeypatch, arrived):
    spec = minigame_spec(11003)
    ui = _ui(spec)
    ui.interact_until_gone = lambda *a, **kw: False
    samples = iter([(1, 0), (1, 0), arrived])
    monkeypatch.setattr(escort, '_escort_progress', lambda *a, **kw: next(samples))
    assert ui.solve_t28_chick_escort(spec) == FAILED
    assert not ui.chest_count


@pytest.mark.parametrize('pos, opened', [((541.55, -9.29), True), ((538., -9.), False), (None, False)])
def test_t28_solid_chest_requires_fresh_fix_and_real_open(pos, opened):
    spec = minigame_spec(11006)
    ui = _ui(spec)
    ui._mg_move_to = lambda *a, **k: False
    ui.is_field_combat = lambda: False
    ui.minimap.update = lambda *a, **k: SimpleNamespace(position=pos, similarity=.97, inlier=.74)
    assert escort._open_reward(ui, spec, 'chest') is opened
    assert ui.chest_count == int(opened)
    ui.interact_until_gone = lambda *a, **k: False
    assert not escort._open_reward(ui, spec, 'chest')
    assert ui.chest_count == int(opened)


def test_t26_accept_exact_reply_then_read_delayed_objective(monkeypatch):
    spec = minigame_spec(12039)
    ui = _ui(spec)
    clicks = []
    ui.click_interval = lambda btn, **kw: clicks.append(btn)
    ui.loop = lambda **kwargs: range(10)
    ui.is_in_main = lambda: bool(clicks)
    ui.appear = lambda btn: btn in (STORY_HIDE, STORY_SKIP, MG_SUBMAP_CHALLENGE_CHECK)
    rows = [
        SimpleNamespace(ocr_text='我还有事。', button='leave'),
        SimpleNamespace(ocr_text='帮助呱呱。', button='help'),
    ]
    monkeypatch.setattr(escort.OCR_REPLIES, 'detect_and_ocr', lambda _: rows)
    goals = iter(((0, 5, 5), (0, 3, 3), (0, 3, 3)))
    monkeypatch.setattr(escort.OCR_HERD, 'ocr_single_line', lambda _: next(goals))
    assert escort._start_herd(ui, spec, 3)
    assert clicks == ['help']


def test_t26_no_confirmed_goal_never_walks_to_decorations(monkeypatch):
    spec = minigame_spec(12039)
    ui = _ui(spec)
    monkeypatch.setattr(escort.OCR_HERD, 'ocr_single_line', lambda _: (0, 0, 0))
    assert ui.solve_t26_dulu_herding(spec) == FAILED
    assert ui.moves == [spec.pos]
    assert not ui.chest_count and not ui.fights


def _mock_drive(ui, animal, pen):
    ui.moves.append(pen)
    ui.minimap.position = pen[:2]
    return True


def test_t26_pen_and_herd_are_tagged_not_props(monkeypatch):
    monkeypatch.setattr(escort, 'drive_dulu', _mock_drive)
    for spec in minigame_specs(types=[26]):
        ui = _ui(spec)
        pen = spec.object_world_pos(spec.objects_by_tag('trigger')[0])
        herd = [spec.object_world_pos(o) for o in spec.objects_by_tag('qibo')]
        total = len(herd)
        assert total == (5 if spec.id == 20004 else 3)
        samples = iter([x for i in range(total + 1) for x in (i, i)])
        monkeypatch.setattr(escort, '_herd_count', lambda *a: next(samples))
        assert ui.solve_t26_dulu_herding(spec) == DONE
        for i, animal in enumerate(sorted(herd, key=lambda a: math.dist(a[:2], pen[:2]))):
            side, rear, goal = ui.moves[1 + i * 3:4 + i * 3]
            assert goal == pen
            assert math.dist(side[:2], animal[:2]) > 5
            assert math.dist(rear[:2], goal[:2]) == pytest.approx(math.dist(animal[:2], goal[:2]) + 6)
        assert ui.chest_count == 3 and not ui.fights and ui.map_mount


def test_t26_stale_animal_plan_stops_and_never_credits_a_chest(monkeypatch):
    monkeypatch.setattr(escort, 'drive_dulu', _mock_drive)
    spec = minigame_spec(12039)
    ui = _ui(spec)
    monkeypatch.setattr(escort, '_herd_count', lambda *a: 0)
    assert ui.solve_t26_dulu_herding(spec) == FAILED
    assert len(ui.moves) == 4 and not ui.chest_count


def test_t26_lower_tier_chests_are_not_gold(monkeypatch):
    monkeypatch.setattr(escort, 'drive_dulu', _mock_drive)
    spec = minigame_spec(12054)
    ui = _ui(spec)
    samples = iter([0, 0, 1, 1, 2, 2, 3, 3])
    monkeypatch.setattr(escort, '_herd_count', lambda *a: next(samples))
    results = iter([False, True, True])
    ui.interact_until_gone = lambda *a, **kw: next(results)
    assert ui.solve_t26_dulu_herding(spec) == FAILED
    assert ui.chest_count == 2 and ui.map_mount


def test_t26_ambiguous_chest_row_never_counts_gold():
    spec = minigame_spec(20002)
    ui = _ui(spec)
    gold, silver = [spec.object_world_pos(spec.objects_by_tag(t)[0]) for t in ('chest_2', 'chest_1')]
    ui.minimap.position = ((gold[0] + silver[0]) / 2, (gold[1] + silver[1]) / 2)
    ui._mg_move_to = lambda *a, **kw: True
    assert not escort._open_reward(ui, spec, 'chest_2')
    assert not ui.chest_count


def test_t26_rear_view_rejects_side_arrows_and_projects_live_dulu(monkeypatch):
    import cv2
    import numpy as np
    from tasks.explore.minigames import dulu

    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    for x, y in ((661, 236), (225, 338)):
        cv2.circle(image, (x, y), 12, (30, 132, 190), -1)
        cv2.circle(image, (x, y), 10, (210, 235, 250), 2)
        cv2.ellipse(image, (x, y), (2, 4), 0, 0, 360, (240, 240, 255), -1)
    assert list(dulu.marker_centres(image)) == [(661, 236), (225, 338)]
    monkeypatch.setattr(dulu.Digit, 'ocr_single_line', lambda *_: 9)
    spec = minigame_spec(12039)
    spawn = spec.object_world_pos(spec.objects_by_tag('qibo')[0])
    pen = spec.object_world_pos(spec.objects_by_tag('trigger')[0])
    here = (432.65, 189.95)
    animal = dulu.locate_dulu(image, here, 21, spawn)
    assert animal == pytest.approx((435.63, 198.44), abs=0.01)
    assert math.dist(spawn[:2], animal) > 5
    rear = dulu._lineup(here, animal, pen)
    assert rear and dulu._lineup(rear, animal, pen) is None
    image[200:280, 600:720] = 0
    assert dulu.locate_dulu(image, here, 21, spawn) is None


@pytest.mark.parametrize('status', ['stuck', 'arrive'])
def test_t26_direct_drive_no_via_or_unchecked_stuck(monkeypatch, status):
    from contextlib import nullcontext
    from tasks.explore.minigames import dulu

    ui = _ui(minigame_spec(12039))
    ui.minimap.position = (0, 0)
    ui.joystick = nullcontext()
    ui.device.screenshot_interval_set = lambda *a: None
    ui._goto = lambda waypoint, end: ui.moves.append((waypoint.position, end)) or [status]
    monkeypatch.setattr(dulu, '_observe', lambda *a: (0, 8))
    assert dulu.drive_dulu(ui, (0, 6, 0), (0, 20, 0)) == (status == 'arrive')
    assert ui.moves[0] == ((0, 8), False)
    assert len(ui.moves) == (2 if status == 'arrive' else 1)
    assert not ui.chest_detour


def test_t28_reapproaches_the_reward_from_the_delivery_side():
    spec = minigame_spec(11006)
    ui = _ui(spec)
    ui.is_field_combat = lambda: False
    rows = iter([False, True])
    ui.interact_until_gone = lambda *a, **k: next(rows)
    with escort.on_foot(ui):
        assert escort._open_reward(ui, spec, 'chest')
    assert len(ui.moves) == 3 and ui.moves[0] == ui.moves[-1]
    assert math.dist(ui.moves[0][:2], ui.moves[1][:2]) == pytest.approx(2.4)
    assert ui.chest_count == 1
