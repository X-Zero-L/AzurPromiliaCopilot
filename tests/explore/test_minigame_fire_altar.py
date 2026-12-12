"""T09 祭火之坛. Replay missed prompts, neighbouring bowls and successful chest approaches."""
from types import SimpleNamespace

import pytest

from assets.explore.asset import MG_SUBMAP_CHALLENGE_CHECK
from tasks.explore.minigames.data import minigame_spec, minigame_specs, solve_t09_pillar_toggles
from tasks.explore.minigames.runner import OCR_MG_INTERACT, WorldMinigames
from tasks.map.world.world import DONE, FAILED


def _row(text):
    return SimpleNamespace(ocr_text=text, button=text)


def _altar(spec, monkeypatch):
    ui = WorldMinigames.__new__(WorldMinigames)
    ui.toggles = [spec.object_world_pos(o) for o in solve_t09_pillar_toggles(spec)]
    ui.chest = spec.object_world_pos(spec.objects_by_spawner(50030)[0])
    ui.moves = []
    ui.clicked = []
    ui.device = SimpleNamespace(image=None, click=ui.clicked.append)
    ui.is_in_main = lambda: True
    ui.loop = lambda **kw: range(4)
    ui._mg_settle = lambda *_a: None
    ui._mg_dismount = lambda: None
    ui.minimap = SimpleNamespace(position=spec.pos[:2])
    ui.minimap.update = lambda *a, **k: SimpleNamespace(position=ui.minimap.position, similarity=0.93, inlier=0.65)
    ui.appear = lambda b, **kw: b == MG_SUBMAP_CHALLENGE_CHECK and 0 < len(ui.clicked) < len(ui.toggles)
    ui.interact_until_gone = lambda *a, **k: True
    ui.harvest_nearby_chests = lambda **kw: pytest.fail('a field chest cannot be evidence of an altar clear')

    def move(plane, pos, **kw):
        assert plane == spec.plane and not kw['allow_fly']
        ui.moves.append(pos)
        ui.minimap.position = pos[:2]
        return True

    ui._mg_move_to = move
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', lambda _: [_row('宝箱'), _row('调查')])
    return ui


def test_t09_all_layouts_click_exact_plan_then_fixed_chest(monkeypatch):
    for spec in minigame_specs(types=[9]):
        ui = _altar(spec, monkeypatch)
        assert ui.solve_t09_spirit_steps(spec) == DONE
        assert ui.moves == [*ui.toggles, ui.chest]
        assert ui.clicked == ['调查'] * len(ui.toggles)
        assert ui.chest_count == 1


@pytest.mark.parametrize('pl, index, stop', [
    (20236, 1, (775.50, 221.52)), (20379, 1, (1322.64, 1341.18)), (20379, 3, (1317.78, 1338.66)),
])
def test_t09_timeout_with_valid_interaction_at_solid_centre(monkeypatch, pl, index, stop):
    spec = minigame_spec(pl)
    ui = _altar(spec, monkeypatch)
    move = ui._mg_move_to

    def timeout(*args, **kw):
        move(*args, **kw)
        if len(ui.moves) - 1 == index:
            ui.minimap.position = stop
            return False
        return True

    ui._mg_move_to = timeout
    assert ui.solve_t09_spirit_steps(spec) == DONE
    assert ui.moves == [*ui.toggles, ui.chest]


def test_t09_missing_first_prompt_reapproaches_same_fire(monkeypatch):
    spec = minigame_spec(20239)
    ui = _altar(spec, monkeypatch)
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', lambda _: [] if len(ui.moves) == 1 else [_row('调查')])
    assert ui.solve_t09_spirit_steps(spec) == DONE
    assert ui.moves[1] not in ui.toggles
    assert ui.moves[2:] == [*ui.toggles, ui.chest]
    assert ui.clicked == ['调查'] * 3


@pytest.mark.parametrize('labels', [[], ['开启宝箱'], ['调查', '调查'], ['调查并购买'], ['月麻']])
def test_t09_missing_or_ambiguous_prompt_never_clicks_or_scans(monkeypatch, labels):
    spec = minigame_spec(10162)
    ui = _altar(spec, monkeypatch)
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', lambda _: [_row(t) for t in labels])
    assert ui.solve_t09_spirit_steps(spec) == FAILED
    assert not ui.clicked and not ui.chest_count
    assert ui.toggles[1] not in ui.moves and ui.chest not in ui.moves


def test_t09_adjacent_fire_cannot_substitute(monkeypatch):
    spec = minigame_spec(20237)
    ui = _altar(spec, monkeypatch)
    move = ui._mg_move_to

    def blocked(*args, **kw):
        move(*args, **kw)
        if len(ui.moves) >= 3:
            ui.minimap.position = (282.99, 616.49)
            return False
        return True

    ui._mg_move_to = blocked
    assert ui.solve_t09_spirit_steps(spec) == FAILED
    assert ui.clicked == ['调查', '调查']
    assert ui.chest not in ui.moves


def test_t09_unstable_investigate_row_never_taps(monkeypatch):
    spec = minigame_spec(10162)
    ui = _altar(spec, monkeypatch)
    reads = iter([[_row('调查')], []] * 4)
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', lambda _: next(reads))
    assert ui.solve_t09_spirit_steps(spec) == FAILED
    assert not ui.clicked


def test_t09_walking_to_next_fire_after_reset_never_starts_mid_plan(monkeypatch):
    spec = minigame_spec(20239)
    ui = _altar(spec, monkeypatch)
    ui.appear = lambda *a, **k: len(ui.moves) == 1
    assert ui.solve_t09_spirit_steps(spec) == FAILED
    assert ui.clicked == ['调查']


def test_t09_cannot_claim_chest_from_a_different_position(monkeypatch):
    spec = minigame_spec(20379)
    ui = _altar(spec, monkeypatch)
    move = ui._mg_move_to
    ui._mg_move_to = lambda plane, pos, **kw: pos != ui.chest and move(plane, pos, **kw)
    ui.interact_until_gone = lambda *a, **kw: pytest.fail('field chest row at last fire')
    assert ui.solve_t09_spirit_steps(spec) == FAILED
    assert not ui.chest_count


@pytest.mark.parametrize('missing', ['active', 'finished', 'reward', 'position'])
def test_t09_requires_active_to_finished_transition_and_chest(monkeypatch, missing):
    spec = minigame_spec(10152)
    ui = _altar(spec, monkeypatch)
    if missing == 'active':
        ui.appear = lambda *a, **k: False
    elif missing == 'finished':
        ui.appear = lambda *a, **k: True
    elif missing == 'position':
        ui.minimap.update = lambda *a, **k: SimpleNamespace(position=None, similarity=0., inlier=0.)
    else:
        ui.interact_until_gone = lambda *a, **k: False
    assert ui.solve_t09_spirit_steps(spec) == FAILED
    assert not ui.chest_count
    if missing != 'reward':
        assert ui.chest not in ui.moves
