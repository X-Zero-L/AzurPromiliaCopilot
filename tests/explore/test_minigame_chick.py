"""T05. Reconcile transformation and seed pickup with the actual challenge HUD."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tasks.explore.minigames import chick
from tasks.explore.minigames.data import minigame_spec, minigame_specs
from tasks.map.world.world import DONE, FAILED, SKIP


@pytest.fixture(autouse=True)
def _no_search(monkeypatch):
    """The way through the seeds has its own tests."""
    monkeypatch.setattr(chick, 'planner', lambda spec: MagicMock())


def _ui():
    ui = MagicMock()
    ui.loop.side_effect = lambda **kwargs: range(5)
    ui.is_in_main.return_value = True
    ui.appear.side_effect = lambda button: button == chick.MG_SUBMAP_CHALLENGE_CHECK
    ui.interact_rows.return_value = [SimpleNamespace(center=(825, 365), button='奇波变身')]
    ui.handle_guide_card.return_value = False
    ui._mg_move_to.return_value = True
    ui._mg_claim_all_rewards.return_value = DONE
    ui._mg_is_challenge_hud.return_value = False
    ui.minimap.position = None
    ui.minimap.update.return_value = SimpleNamespace(position=(0, 0), similarity=.9, inlier=.8)
    ui.nav_height_here.return_value = None
    ui.is_field_combat.return_value = False
    return ui


def test_t05_all_layouts_use_seed_tags_and_tiers(monkeypatch):
    layouts = minigame_specs(types=[5])
    assert len(layouts) == 7
    seen = []
    monkeypatch.setattr(chick, '_start', lambda ui, total: True)
    monkeypatch.setattr(chick, '_collect', lambda ui, spec, seeds: seen.append(seeds) or FAILED)
    for spec in layouts:
        ui = _ui()
        assert chick.chick_seeds(ui, spec) == FAILED
        expected = [spec.object_world_pos(o) for o in spec.objects_by_spawner(6021410)]
        assert seen[-1] == expected
        assert len(expected) == int(spec.parsed_params()['tier3'])
        assert ui._mg_move_to.call_args.args[1] == spec.object_world_pos(spec.objects_by_tag('npc')[0])
        ui.device.click.assert_called_once_with('奇波变身')
        ui._mg_claim_all_rewards.assert_not_called()


def test_t05_incomplete_layout_never_acts():
    spec = minigame_spec(10101)
    ui = _ui()
    assert chick.chick_seeds(ui, replace(spec, int_param='maxGoals#18|tier3#3')) == SKIP
    assert chick.chick_seeds(ui, replace(spec, objects=spec.objects[1:])) == SKIP
    ui._mg_move_to.assert_not_called()


@pytest.mark.parametrize('bad', ['empty', 'two_rows', 'moving', 'stuck'])
def test_t05_only_one_confirmed_transform_row_is_tapped(bad):
    spec = minigame_spec(10101)
    ui = _ui()
    if bad == 'moving':
        ui.interact_rows.side_effect = [[SimpleNamespace(center=(805, y))] for y in range(285, 386, 20)]
    elif bad == 'stuck':
        ui._mg_move_to.return_value = False
    else:
        ui.interact_rows.return_value *= 0 if bad == 'empty' else 2
    assert chick.chick_seeds(ui, spec) == FAILED
    ui.device.click.assert_not_called()
    ui._mg_claim_all_rewards.assert_not_called()


def test_t05_unknown_dialog_never_confirms_or_chases_rewards():
    ui = _ui()
    ui.appear.side_effect = lambda btn: btn == chick.POPUP_CONFIRM
    assert chick.chick_seeds(ui, minigame_spec(10101)) == FAILED
    ui._mg_try_start_intro_drawer.assert_not_called()
    ui._mg_claim_all_rewards.assert_not_called()
    assert ui._mg_move_to.call_count == 1


def test_t05_pl10101_realign_outside_the_pair_before_two_identical_reads():
    spec = minigame_spec(10101)
    ui = _ui()
    ui.minimap.position = (-364.73, -351.90)
    ui.minimap.update.return_value.position = ui.minimap.position
    ui.nav_height_here.return_value = 105.3
    row = SimpleNamespace(center=(825, 365), button='奇波变身')
    ui.interact_rows.side_effect = [[], [], [], [], [], [row], [row]]
    assert chick._engage(ui, spec, spec.pos)
    assert ui._mg_move_to.call_count == 2
    alternate = ui._mg_move_to.call_args.args[1]
    assert alternate[0] > spec.pos[0] and alternate[1] > spec.pos[1]
    assert ui._mg_move_to.call_args.kwargs['speed'] == 'walk'
    assert ui._mg_move_to.call_args.kwargs['timeout'] <= 5
    ui._mg_face_nearby.assert_called_once()
    assert ui.interact_rows.call_count == 7
    ui.device.click.assert_called_once_with('奇波变身')


def test_t05_no_extra_movement_on_wrong_layer_or_missing_fix():
    spec = minigame_spec(10101)
    ui = _ui()
    ui.minimap.position = spec.pos[:2]
    ui.nav_height_here.return_value = spec.pos[2] + 8
    assert not chick._engage(ui, spec, spec.pos)
    ui._mg_move_to.assert_not_called()
    ui.nav_height_here.return_value = spec.pos[2]
    ui.minimap.update.return_value.position = None
    ui.interact_rows.return_value = []
    assert not chick._engage(ui, spec, spec.pos)
    assert ui._mg_move_to.call_count == 1
    ui._mg_face_nearby.assert_not_called()
    ui.device.click.assert_not_called()


def test_t05_reposition_alone_never_confirms_missing_prompt():
    spec = minigame_spec(10101)
    ui = _ui()
    ui.minimap.update.return_value.position = (-364.73, -351.90)
    ui.interact_rows.return_value = []
    assert not chick._engage(ui, spec, spec.pos)
    assert ui._mg_move_to.call_count == 2
    assert ui.interact_rows.call_count == 10
    ui.device.click.assert_not_called()


@pytest.mark.parametrize('bad', [
    'jp', 'other', 'missing', 'wrong_layer', 'water', 'slope', 'wall', 'gate', 'moving', 'turning', 'facing',
    'unreadable', 'frozen', 'weak', 'wrong_plane', 'global', 'already_in_range', 'early_row', 'battle', 'wild',
    'special', 'popup', 'mounted', 'flying', 'active', 'no_move', 'one_after', 'frozen_after', 'bad_label',
    'ambiguous', 'off_centre', 'shifted', 'late_plate', 'late_special', 'late_bars', 'late_popup', 'coast', None,
])
def test_10101_one_short_return_after_coasting_past_the_pair(monkeypatch, bad):
    import numpy as np

    from tasks.explore.minigames import cage_route, camps, runner
    from tasks.map.route.walk import load_walk

    spec = minigame_spec(10101)
    if bad == 'other':
        spec = replace(spec, id=10105)
    ui = _ui()
    ui.minimap.position = (-364.67, -351.47)
    ui.device.image = np.zeros((720, 1280, 3), np.uint8)
    ui.interact_rows.return_value = []
    ui.nav_walk.side_effect = load_walk
    ui.nav_gate_at.return_value = bad == 'gate'
    ui.nav_flight_clear_of_gates.return_value = bad != 'wall'
    ui.is_mounted.return_value = bad == 'mounted'
    ui.is_flying.return_value = bad == 'flying'
    ui.is_auto_fighting.return_value = False
    ui.is_combo.return_value = bad == 'battle'
    ui._mg_is_challenge_hud.return_value = bad == 'active'
    ui.field_kibo_plates.return_value = [object()] if bad == 'wild' else []
    pulse = MagicMock()
    # This is the fallback after turning to the chick in place (tests/explore/test_chick_entry.py).
    monkeypatch.setattr('tasks.explore.minigames.chick_entry.face_chick', lambda *a: False)
    monkeypatch.setattr(chick, 'game_lang', lambda: 'jp' if bad == 'jp' else 'cn')
    monkeypatch.setattr(chick, 'walk_pulse', pulse)
    if bad == 'missing':
        ui.nav_walk.side_effect = lambda _: None
    if bad == 'water':
        ui.nav_walk.side_effect = lambda pid: SimpleNamespace(mesh=load_walk(pid).mesh,
                                                              line=lambda *a: SimpleNamespace(is_blocked=False,
                                                                                              water=True))
    if bad == 'slope':
        original = cage_route._floor
        monkeypatch.setattr(cage_route, '_floor', lambda m, p: original(m, p) if p[0] > -363. else 106.)
    frame = 0

    def frames(skip_first, timeout):
        nonlocal frame
        if ui._mg_face_nearby.call_count == 0 or ui.interact_rows.call_count < 4:
            yield from range(2)
            return
        for frame in range(1, 4 if bad == 'one_after' else 5):
            if bad != 'frozen' and (not pulse.called or bad != 'frozen_after'):
                ui.device.image[120, 240] = frame
            yield None

    def update(*a, **k):
        pos = (-362.73, -350.66) if not pulse.called or bad == 'no_move' else (-363.32, -351.2)
        if bad == 'coast' and pulse.called:
            pos = (-363.27, -351.99)
        if bad == 'already_in_range' and frame:
            pos = (-363.32, -351.2)
        if bad == 'moving' and frame % 2:
            pos = (-362.93, -350.53)
        camera = 234. if bad == 'turning' and frame % 2 else 254.
        rotation = None if bad == 'unreadable' else (217. if bad == 'facing' else 77.)
        return SimpleNamespace(position=pos, local=bad != 'global', plane=0 if bad == 'wrong_plane' else spec.plane,
                               camera=camera, rotation=rotation, similarity=.95,
                               inlier=.31 if bad == 'weak' and frame else .75)

    def rows(_):
        if not pulse.called:
            return [object()] if bad == 'early_row' else []
        centre = (824, 364)
        if bad == 'off_centre':
            centre = (880, 364)
        if bad == 'shifted' and frame == 4:
            centre = (832, 364)
        label = '奇波变身中' if bad == 'bad_label' else '奇波变身'
        row = SimpleNamespace(ocr_text=label, center=centre, button='start')
        return [SimpleNamespace(center=(759, 226))] + [row] * (2 if bad == 'ambiguous' else 1)

    ui.minimap.update.side_effect = update
    ui.loop.side_effect = frames
    ui.nav_height_here.side_effect = lambda _: 114. if bad == 'wrong_layer' and frame else 105.3
    ui.appear.side_effect = lambda _: (bad == 'popup' and frame > 0) or (bad == 'late_popup' and frame == 4)
    ui.field_special_kibo.side_effect = lambda: (
        'rare' if bad == 'special' or (bad == 'late_special' and frame == 4) else None)
    monkeypatch.setattr(camps, '_close_plate', lambda _: bad == 'late_plate' and frame == 4)
    monkeypatch.setattr('tasks.combat.enemy.enemy_bars', lambda _: [1] if bad == 'late_bars' and frame == 4 else [])
    monkeypatch.setattr(runner.OCR_MG_INTERACT, 'detect_and_ocr', rows)
    assert chick._engage(ui, spec, spec.pos) is (bad in (None, 'coast'))
    assert ui._mg_move_to.call_count == 2 and ui.interact_rows.call_count == 4
    if bad in ('no_move', 'one_after', 'frozen_after', 'bad_label', 'ambiguous', 'off_centre', 'shifted',
               'late_plate', 'late_special', 'late_bars', 'late_popup', 'coast', None):
        pulse.assert_called_once_with(ui.device, pytest.approx(-23.5, abs=.5), 420)
    else:
        pulse.assert_not_called()
    if bad in (None, 'coast'):
        ui.device.click.assert_called_once_with('start')
    else:
        ui.device.click.assert_not_called()
    ui._mg_claim_all_rewards.assert_not_called()


def test_t05_waits_for_matching_total_and_two_zeroes(monkeypatch):
    ui = _ui()
    ui.is_in_main.return_value = False
    ui.appear.side_effect = lambda btn: btn in (chick.MG_EXIT, chick.MG_CHALLENGE_CHECK)
    ui._mg_try_start_intro_drawer.return_value = True
    samples = iter([(0, 10, 10), (0, 18, 18), (0, 18, 18)])
    monkeypatch.setattr(chick.OCR_SEEDS, 'ocr_single_line', lambda _: next(samples))
    assert chick._start(ui, 18)
    ui._mg_try_start_intro_drawer.assert_called_once()
    ui._mg_move_to.assert_not_called()


@pytest.mark.parametrize('reply, times', [
    ('我就不能辜负菜鸡的期待了。', 1), ('帮助呱呱', 0), ('购买', 0),
])
def test_t05_only_takes_the_seed_challenge_reply_twice_seen(monkeypatch, reply, times):
    ui = _ui()
    ui.is_in_main.return_value = False
    ui.appear.side_effect = lambda btn: btn in (chick.STORY_HIDE, chick.STORY_SKIP)
    ui.loop.side_effect = lambda **kwargs: range(2)
    rows = [SimpleNamespace(ocr_text='抱歉，我还有点事...', button='leave'),
            SimpleNamespace(ocr_text=reply, button='accept')]
    monkeypatch.setattr(chick.OCR_REPLIES, 'detect_and_ocr', lambda image: rows)
    assert not chick._start(ui, 18)
    assert ui.click_interval.call_count == times
    if times:
        ui.click_interval.assert_called_once_with('accept', interval=2)


@pytest.mark.parametrize('order', [(0, 1, 2), (0, 2, 1)])
@pytest.mark.parametrize('total', [18, 19, 25, 26])
@pytest.mark.parametrize('bad', [None, 'third', 'offset', 'missing', 'single'])
def test_the_decline_bubble_never_counts_as_an_extra_choice_or_a_tap(monkeypatch, bad, total, order):
    """11027 with its 18 seeds, 12-26 10:16: read as 电 in both orders for 38 s, and the course never began"""
    from module.ocr.ocr import BoxedResult

    ui = _ui()
    ui.is_in_main.return_value = False
    ui.appear.side_effect = lambda btn: btn in (chick.STORY_HIDE, chick.STORY_SKIP)
    ui.loop.side_effect = lambda **kwargs: range(1 if bad == 'single' else 4)
    ui.click_interval.return_value = True
    rows = [BoxedResult((883, 352, 1080, 373), chick.ACCEPT_REPLY, .98),
            BoxedResult((880, 397, 1033, 424), '未知' if bad == 'missing' else chick.DECLINE_REPLY, .98),
            BoxedResult((906, 443, 926, 461) if bad == 'offset' else (841, 400, 862, 417),
                        '买' if bad == 'third' else '电', .70)]
    monkeypatch.setattr(chick.OCR_REPLIES, 'detect_and_ocr', lambda image: [rows[n] for n in order])
    told = []
    monkeypatch.setattr(chick.logger, 'info', told.append)
    assert not chick._start(ui, total)
    # What is in the way is in the log once, with its place
    assert [str(rows[2].box) in t for t in told] == ([True] if bad in ('third', 'offset') else [])
    if bad is None:
        assert ui.click_interval.call_count == 1
        assert ui.click_interval.call_args.args[0].area == rows[0].box
    else:
        ui.click_interval.assert_not_called()


def _transformed():
    ui = _ui()
    ui.is_in_main.return_value = False
    ui.appear.side_effect = lambda button: button in (
        chick.MG_SUBMAP_CHALLENGE_CHECK, chick.MG_SUBMAP_RESTART, chick.CHICK_SEED_LABEL, chick.CHICK_FLIGHT,
    )
    ui.minimap.update.return_value = SimpleNamespace(plane=100000, position=(-362.7, -352.), local=True,
                                                    inlier=.75, similarity=.95, camera=257.)
    return ui


@pytest.mark.parametrize('digits, expected', [
    ('0118', 0), ('0718', 0), ('0/18', 0), ('10／18', 10), ('18118', 18),
    ('19118', None), ('0119', None), ('118', None), ('0/1', None), ('1O/18', None),
])
def test_t05_validates_the_total_before_repairing_the_slash(digits, expected):
    assert chick._parse_seeds(digits, 18) == expected


@pytest.mark.parametrize('text, right, goal, expected', [
    ('', '00', '18', 0), ('?', '01', '18', 1), ('', '18', '18', 18),
    ('0/19', '01', '18', None), ('0119', '00', '18', None), ('', '01', '19', None),
    ('', '品I', '18', None), ('', '19', '18', None), ('', '1', '18', None),
])
def test_t05_scoreboard_recovery_requires_exact_gold_total(monkeypatch, text, right, goal, expected):
    ui = _transformed()
    monkeypatch.setattr(chick.OCR_WORLD_SEEDS, 'ocr_single_line', lambda _: text)
    monkeypatch.setattr(chick.OCR_SEED_SCORE, 'ocr_single_line', lambda _: right)
    monkeypatch.setattr(chick.OCR_SEED_GOAL, 'ocr_single_line', lambda _: goal)
    assert chick._score(ui, 18) == expected


def test_t05_transformation_starts_directly_after_story_without_a_drawer(monkeypatch):
    ui = _transformed()
    values = iter(['0119', '0118', '0/18'])
    monkeypatch.setattr(chick.OCR_WORLD_SEEDS, 'ocr_single_line', lambda _: next(values))
    assert chick._start(ui, 18)
    ui._mg_try_start_intro_drawer.assert_not_called()
    ui.device.click.assert_not_called()


def test_t05_never_returns_to_login_during_a_live_seed_countdown(monkeypatch, clock):
    ui = _transformed()

    def advance(**kwargs):
        for _ in range(3):
            clock.tick(3.2)
            yield None

    ui.loop.side_effect = advance
    times = iter(('01:02', '00:59', '00:56'))
    monkeypatch.setattr(chick.OCR_CHICK_TIME, 'ocr_single_line', lambda _: next(times))
    chick._wait_for_end(ui)
    ui.device.click.assert_not_called()
    ui.device.key_back.assert_not_called()
    assert ui.device.stuck_record_clear.call_count == 2


def test_t05_jp_replies_wrap_to_two_lines_and_are_told_by_their_first_characters(monkeypatch):
    from module.base.lang import set_game_lang
    set_game_lang('jp')
    try:
        ui = _ui()
        ui.is_in_main.return_value = False
        ui.appear.side_effect = lambda btn: btn in (chick.STORY_HIDE, chick.STORY_SKIP)
        ui.loop.side_effect = lambda **kwargs: range(2)
        rows = [SimpleNamespace(ocr_text='キャバードの期待を裏切るわけに', button='accept'),
                SimpleNamespace(ocr_text='はいかないね。', button='tail'),
                SimpleNamespace(ocr_text='ごめん、いまはちょっと用事があ', button='leave'),
                SimpleNamespace(ocr_text='って……', button='tail2')]
        monkeypatch.setattr(chick.OCR_REPLIES, 'detect_and_ocr', lambda image: rows)
        assert not chick._start(ui, 18)
        ui.click_interval.assert_called_once_with('accept', interval=2)
        # another reply never is the accept
        rows[0] = SimpleNamespace(ocr_text='購入する', button='buy')
        ui.click_interval.reset_mock()
        assert not chick._start(ui, 18)
        ui.click_interval.assert_not_called()
    finally:
        set_game_lang('cn')
