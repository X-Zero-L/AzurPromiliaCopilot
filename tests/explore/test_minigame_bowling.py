from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from assets.base.popup.asset import POPUP_CANCEL, POPUP_CONFIRM
from assets.explore.asset import MG_BOWLING_LEAVE, MG_BOWLING_LEAVE_CHECK, MG_BOWLING_ROLL, MG_CHALLENGE_CHECK, MG_EXIT
from tasks.explore.minigames import bowling, bowling_plan
from tasks.explore.minigames.bowling_rolls import spec_rolls
from tasks.explore.minigames.data import minigame_spec
from tasks.map.world.world import FAILED


def test_pl12036_uses_ten_barrels_instead_of_eleven_rails():
    spec = minigame_spec(12036)
    assert len(spec.objects_by_tag('Rebound0')) == 11
    assert len(spec.objects_by_tag('blq')) == 10
    assert len(bowling._barrels(spec)) == 10


@pytest.mark.parametrize('text, rolls', [
    ('313', 3), ('373', 3), ('173', 1), ('2/3', 2), ('773', None), ('3/8', None), ('13', None), ('4/3', None)])
def test_bowling_validates_both_hud_counters(monkeypatch, text, rolls):
    monkeypatch.setattr(bowling.OCR_BARRELS, 'ocr_single_line', lambda _: (0, 10, 10))
    monkeypatch.setattr(bowling.OCR_ROLLS, 'ocr_single_line', lambda _: text)
    assert bowling.read_rolls(None, 10) == ((0, rolls) if rolls is not None else None)
    assert bowling.read_rolls(None, 6) is None


@pytest.mark.parametrize('text,valid', [
    ('3l3', True), ('3i3', True), ('3i3c', False), ('313c', False), ('2l3', False),
    ('3l2', False), ('l13', False), ('3i33', False), ('l3', False),
])
def test_t19_v_opening_three_needs_the_entire_remaining_turn_reading(monkeypatch, text, valid):
    monkeypatch.setattr(bowling.OCR_BARRELS, 'ocr_single_line', lambda _: (0, 6, 6))
    monkeypatch.setattr(bowling.OCR_ROLLS, 'ocr_single_line', lambda _: text)
    assert bowling.read_rolls(None, 6) == ((0, 3) if valid else None)
    assert bowling.read_rolls(None, 10) is None
    monkeypatch.setattr(bowling, 'game_lang', lambda: 'other')
    assert bowling.read_rolls(None, 6) is None


@pytest.mark.parametrize('text,expected', [
    ('016', (0, 6, 6)), ('316', (3, 3, 6)), ('0/10', (0, 10, 10)),
    ('10110', (10, 0, 10)), ('7/6', (0, 0, 0)), ('6', (0, 0, 0)),
    ('0166', (0, 0, 0)), ('16/10', (0, 0, 0)), ('0/6X', (0, 0, 0)),
])
def test_t19_only_repairs_the_separator_between_valid_barrel_counts(text, expected):
    assert bowling.OCR_BARRELS.format_result(text) == expected


def test_bowling_new_roll_requires_actual_attempt_consumption_and_active_hud(monkeypatch):
    ui = SimpleNamespace(loop=lambda **kw: range(4), device=SimpleNamespace(image=None))
    ui.appear = lambda asset: asset == MG_BOWLING_ROLL
    ui._mg_is_challenge_hud = lambda: True
    monkeypatch.setattr(bowling, 'read_rolls', lambda *args: (3, 2))
    assert bowling.wait_for_roll(ui, 10, 2, 1) == (3, 2)
    assert bowling.wait_for_roll(ui, 10, 1, 1) is None
    assert bowling.wait_for_roll(ui, 10, 2, 4) is None
    ui.appear = lambda asset: asset in (POPUP_CONFIRM, MG_BOWLING_ROLL)
    assert bowling.wait_for_roll(ui, 10, 2, 1) is None


def test_missing_transformation_never_sends_touch():
    ui = Mock()
    ui._mg_trigger_prompt.return_value = '奇波变身'
    ui.loop.return_value = range(4)
    ui.appear.return_value = False
    ui.is_in_main.return_value = True
    ui.is_field_combat.return_value = False
    assert bowling.play_bowling(ui, minigame_spec(12036)) == FAILED
    ui.device.touch.down.assert_not_called()
    ui._mg_claim_all_rewards.assert_not_called()


def _camera_frame(*, overhead=False):
    import numpy as np

    img = np.full((720, 1280, 3), (37, 73, 99), dtype=np.uint8)
    if overhead:
        img[552:590, 530:722] = (246, 93, 56)  # MISS
    else:
        img[600:638, 593:687] = (248, 154, 77)
    return img


def _lane_ui(frames):
    ui = Mock()
    ui.appear.side_effect = lambda button: button == MG_BOWLING_ROLL
    ui._mg_is_challenge_hud.return_value = True
    ui.is_in_main.return_value = False

    def loop(**kw):
        for frame in frames:
            ui.device.image = frame
            yield None

    ui.loop = loop
    return ui


@pytest.mark.parametrize('counts, rewarded', [([0, 0], False), ([6, 5], False), ([6, 6], True)])
def test_t19_no_reward_search_without_confirmed_threshold_or_gold(monkeypatch, counts, rewarded):
    ui = _lane_ui([None] * 3)
    ui._mg_is_challenge_hud.side_effect = [True, True, False]
    ui.is_in_main.return_value = True
    ui._mg_claim_all_rewards.return_value = 'done'
    readings = iter(counts)
    monkeypatch.setattr(bowling.OCR_BARRELS, 'ocr_single_line', lambda _: (next(readings), 0, 10))
    monkeypatch.setattr(bowling, '_gold_marker', lambda *args: False)
    ended = SimpleNamespace(reached=lambda: True)
    assert bowling.finish_bowling(ui, minigame_spec(12036), 10, 0, ended) == ('done' if rewarded else FAILED)
    assert ui._mg_claim_all_rewards.called == rewarded


def test_t19_marker_can_only_certify_the_specific_gold_chest(monkeypatch):
    from tasks.chest import indicator

    spec = minigame_spec(12036)
    ui = _lane_ui([None] * 3)
    ui.minimap.update.return_value = SimpleNamespace(position=spec.pos[:2], camera=42, inlier=.8,
                                                    similarity=.93, local=True)
    monkeypatch.setattr(indicator, 'chest_indicators', lambda _: [SimpleNamespace(side='')])
    for tag in ('chest_0', 'chest_1', 'chest_2'):
        point = spec.object_world_pos(spec.objects_by_tag(tag)[0])[:2]
        monkeypatch.setattr(indicator, 'indicator_position', lambda *a, p=point: p)
        assert bowling._gold_marker(ui, spec) == (tag == 'chest_2')


def test_t19_finish_waits_for_a_stable_marker_after_the_world_returns(monkeypatch):
    ui = _lane_ui([None] * 4)
    ui.is_in_main.return_value = True
    ui._mg_is_challenge_hud.return_value = False
    ui._mg_claim_all_rewards.return_value = 'done'
    monkeypatch.setattr(bowling, '_gold_marker', Mock(side_effect=[False, True, True]))
    assert bowling.finish_bowling(ui, minigame_spec(12036), 10, 0) == 'done'
    ui._mg_claim_all_rewards.assert_called_once()


_ACTIVE = (MG_BOWLING_ROLL, MG_EXIT)
_LEAVE = (MG_BOWLING_LEAVE_CHECK, MG_BOWLING_LEAVE, POPUP_CANCEL)
_DIALOG = ('重新挑战', '是否重新开始当前挑战', '取消', '放弃挑战', 'X')


def _exit_ui(monkeypatch, frames, texts=_DIALOG):
    from tasks.explore.minigames.runner import OCR_MG_DIALOG

    monkeypatch.setattr(OCR_MG_DIALOG, 'detect_and_ocr', lambda _: [SimpleNamespace(ocr_text=t) for t in texts])
    ui = _lane_ui(frames)
    ui.appear.side_effect = lambda button: button in ui.device.image
    ui.is_in_main.side_effect = lambda: ui.device.image == ('main',)
    ui.match_white.return_value = False
    monkeypatch.setattr(bowling, '_rear_view', lambda image: 'above' not in image)
    return ui


def test_t19_failure_exits_once_after_two_matching_hud_and_dialog_frames(monkeypatch):
    frames = [_ACTIVE, _ACTIVE, (), _LEAVE, (), _LEAVE, _LEAVE, _LEAVE, _LEAVE, ('main',)]
    ui = _exit_ui(monkeypatch, frames)
    assert bowling._leave_bowling(ui)
    assert [call.args[0] for call in ui.device.click.call_args_list] == [MG_EXIT, MG_BOWLING_LEAVE]
    ui.device.key_back.assert_not_called()
    ui._mg_claim_all_rewards.assert_not_called()


def test_t19_the_exit_in_the_shade_of_a_tree_is_found(monkeypatch):
    # 20009 12-24 07:28: neither the exit nor the heading passes in luma
    dark = (MG_BOWLING_ROLL,)
    ui = _exit_ui(monkeypatch, [dark, dark, _LEAVE, _LEAVE, ('main',)])
    ui.appear.side_effect = lambda button, similarity=None: (
        button in ui.device.image or button == MG_CHALLENGE_CHECK and similarity == .80 and ui.device.image == dark)
    ui._mg_is_challenge_hud.return_value = False
    ui.match_white.side_effect = lambda button, **kw: button == MG_EXIT and ui.device.image == dark
    assert bowling._leave_bowling(ui)
    assert [call.args[0] for call in ui.device.click.call_args_list] == [MG_EXIT, MG_BOWLING_LEAVE]
    # The replay from above has the same buttons
    ui = _exit_ui(monkeypatch, [_ACTIVE + ('above',)] * 3)
    assert not bowling._leave_bowling(ui)
    ui.device.click.assert_not_called()


@pytest.mark.parametrize('text', [
    (), _DIALOG + ('购买',), _DIALOG + ('未知内容',), _DIALOG + ('ログアウト',),
    ('重新挑战', '取消', '放弃挑战'), ('退出游戏', '是否确认返回登录界面', '取消', '确认'),
])
def test_t19_abandon_refuses_unknown_text_even_if_both_templates_match(monkeypatch, text):
    ui = _exit_ui(monkeypatch, [_ACTIVE, _ACTIVE, _LEAVE, _LEAVE], text)
    assert not bowling._leave_bowling(ui)
    ui.device.click.assert_called_once_with(MG_EXIT)


@pytest.mark.parametrize('frames,opened', [
    ([_LEAVE] * 3, False), ([_ACTIVE, (), _LEAVE, _LEAVE], False),
    ([_ACTIVE, _ACTIVE, _LEAVE], True), ([_ACTIVE, _ACTIVE, _LEAVE[:2], _LEAVE], True),
    ([_ACTIVE, _ACTIVE, _LEAVE[1:], _LEAVE], True),
    ([_ACTIVE, _ACTIVE, _LEAVE, _LEAVE + (POPUP_CONFIRM,)], True),
])
def test_t19_a_stale_or_partial_exit_dialog_never_authorizes_abandon(monkeypatch, frames, opened):
    ui = _exit_ui(monkeypatch, frames)
    assert not bowling._leave_bowling(ui)
    assert [call.args[0] for call in ui.device.click.call_args_list] == ([MG_EXIT] if opened else [])


def test_t19_unreadable_counters_do_not_leave_generic_recovery_in_an_active_challenge(monkeypatch):
    ui = _exit_ui(monkeypatch, [_ACTIVE, _ACTIVE, _LEAVE, _LEAVE, ('main',)])
    ui.device.image = _ACTIVE
    monkeypatch.setattr(bowling, '_enter', lambda *args: True)
    monkeypatch.setattr(bowling, 'wait_for_roll', lambda *args: None)
    assert bowling.play_bowling(ui, minigame_spec(20203)) == FAILED
    assert ui.is_in_main()
    ui.device.touch.down.assert_not_called()
    # Not left: the way out of other challenges would close the page that ends this one
    ui = _exit_ui(monkeypatch, [_ACTIVE, _ACTIVE, _ACTIVE])
    ui.device.image = _ACTIVE
    ui._mg_exit_unresolved = False
    assert bowling.play_bowling(ui, minigame_spec(20203)) == FAILED
    assert ui._mg_exit_unresolved is True
    ui._mg_claim_all_rewards.assert_not_called()


def test_t19_only_a_round_that_was_started_and_not_ended_stops_the_others(monkeypatch):
    # A question before the entry, or the reward page of a round that is done: the usual way out closes them
    ui = _exit_ui(monkeypatch, [_ACTIVE])
    ui._mg_exit_unresolved = False
    monkeypatch.setattr(bowling, '_enter', lambda *args: False)
    assert bowling.play_bowling(ui, minigame_spec(20203)) == FAILED
    monkeypatch.setattr(bowling, '_enter', lambda *args: True)
    monkeypatch.setattr(bowling, '_play_turns', lambda *args: bowling.DONE)
    assert bowling.play_bowling(ui, minigame_spec(20203)) == bowling.DONE
    assert ui._mg_exit_unresolved is False


def test_t19_20009_walks_around_the_sign_after_stalling_on_its_back():
    import math

    spec = minigame_spec(20009)
    sign = spec.object_world_pos(spec.objects_by_tag('npc')[0])
    animal = spec.object_world_pos(spec.objects_by_tag('qb')[0])
    ui = Mock()
    ui.is_in_main.return_value = True
    ui.is_field_combat.return_value = False
    ui.appear.return_value = False
    ui.minimap.update.return_value = SimpleNamespace(position=(97.28, 813.82), local=True, similarity=.98, inlier=.58)
    ui._mg_move_to.side_effect = [False, True, True, True]
    ui._mg_trigger_prompt.side_effect = [None, '奇波变身']
    assert bowling._enter(ui, spec, sign, 4.)
    positions = [call.args[1] for call in ui._mg_move_to.call_args_list]
    assert positions[0] == sign and positions[-1] == bowling._launch_side(spec, sign)
    assert positions[1][0] < sign[0] < positions[2][0]
    for pos in positions[1:3]:
        assert math.dist(pos[:2], sign[:2]) > 1.2 and math.dist(pos[:2], animal[:2]) > 1.2
    assert all(not call.kwargs['allow_fly'] for call in ui._mg_move_to.call_args_list)


def test_t19_20009_reapproaches_the_sign_on_foot_without_firing():
    spec = minigame_spec(20009)
    ui = Mock()
    ui.is_in_main.return_value = True
    ui.is_field_combat.return_value = False
    ui.appear.return_value = False
    ui._mg_trigger_prompt.side_effect = [None, '奇波变身']
    assert bowling._enter(ui, spec, spec.pos, 4.)
    assert [c.kwargs['threshold'] for c in ui._mg_move_to.call_args_list] == [0.62, 0.40]
    assert all(c.kwargs['speed'] == 'walk' and not c.kwargs['allow_fly'] for c in ui._mg_move_to.call_args_list)
    ui._mg_face_nearby.assert_called_once_with(spec.pos)
    ui.device.touch.down.assert_not_called()


def test_t19_never_repositions_after_an_unknown_overlay():
    spec = minigame_spec(20009)
    ui = Mock()
    ui.is_in_main.return_value = True
    ui.is_field_combat.return_value = False
    ui.appear.return_value = False
    ui._mg_trigger_prompt.return_value = 'overlay'
    assert not bowling._enter(ui, spec, spec.pos, 4.)
    ui._mg_move_to.assert_called_once()
    ui._mg_face_nearby.assert_not_called()


def test_t19_approach_is_towards_the_launch_area_and_clear_of_the_armadillo():
    import math

    from tasks.explore.minigames.data import minigame_specs

    for spec in minigame_specs(types=[19]):
        sign = spec.object_world_pos(spec.objects_by_tag('npc')[0])
        start = spec.object_world_pos(spec.objects_by_tag('start')[0])
        armadillo = spec.object_world_pos(spec.objects_by_tag('qb')[0])
        pose = bowling._launch_side(spec, sign)
        assert math.dist(pose[:2], sign[:2]) == pytest.approx(.85)
        assert math.dist(pose[:2], start[:2]) < math.dist(start[:2], sign[:2])
        assert math.dist(pose[:2], armadillo[:2]) >= 1.2
        if spec.id == 12036:
            assert math.dist(pose[:2], (-308.33, -138.86)) < .5
    assert bowling._launch_side(replace(spec, objects=()), sign) is None


@pytest.mark.parametrize('local, distance, trigger, expected', [
    (False, 1., '奇波变身', False), (True, 3., '奇波变身', False), (True, 1., '奇波变身', True),
    (True, 1., 'キボ変身', True), (True, 1., 'ごろごろグラゴ', True),
])
def test_t19_a_stopped_approach_only_rechecks_the_row_at_the_sign(local, distance, trigger, expected):
    spec = minigame_spec(20009)
    ui = Mock()
    ui.is_in_main.return_value = True
    ui.is_field_combat.return_value = False
    ui.appear.return_value = False
    ui._mg_move_to.return_value = False
    ui.minimap.update.return_value = SimpleNamespace(position=(spec.pos[0], spec.pos[1] + distance),
                                                      local=local, similarity=.93, inlier=.8)
    ui.camera_set.return_value = False
    ui._mg_trigger_prompt.return_value = trigger
    assert bowling._enter(ui, spec, spec.pos, 4.) == expected
    assert ui._mg_trigger_prompt.called == expected
    ui.device.touch.down.assert_not_called()


@pytest.mark.parametrize('combat, popup', [(True, False), (False, True)])
def test_t19_no_approach_during_combat_or_confirmation(combat, popup):
    spec = minigame_spec(20009)
    ui = Mock()
    ui.is_in_main.return_value = True
    ui.is_field_combat.return_value = combat
    ui.appear.return_value = popup
    assert not bowling._enter(ui, spec, spec.pos, 4.)
    ui._mg_move_to.assert_not_called()


@pytest.mark.parametrize('bad', [
    'none', 'missing', 'changed', 'ambiguous', 'drift', 'wrong_plane', 'global', 'weak', 'popup', 'combat', 'far',
])
def test_t19_pl12036_transform_stays_visible_until_the_second_frame_or_no_click(monkeypatch, bad):
    from tasks.explore.minigames.runner import OCR_MG_INTERACT

    spec = minigame_spec(12036)
    ui = Mock()
    ui.device.image = _camera_frame()
    ui.is_in_main.return_value = True
    ui.is_field_combat.return_value = False
    ui.appear.return_value = False
    fix = SimpleNamespace(plane=spec.plane, position=(-307.55, -138.72), local=True, similarity=.97, inlier=.75)
    ui.minimap.position = (-306.93, -138.8)
    ui.minimap.update.return_value = fix
    first = SimpleNamespace(center=(825, 364), ocr_text='奇波变身', button='first')
    second = SimpleNamespace(center=(825, 365), ocr_text='奇波变身', button='second')
    rows = [second]
    if bad == 'missing':
        rows.clear()
    if bad == 'changed':
        second.ocr_text = '奇波变身详情'
    if bad == 'ambiguous':
        rows.append(first)
    if bad == 'drift':
        second.center = (880, 364)
    if bad == 'wrong_plane':
        fix.plane = 101000
    if bad == 'global':
        fix.local = False
    if bad == 'weak':
        fix.inlier = .3
    if bad == 'far':
        fix.position = (-305., -139.)

    def frames(**kw):
        ui.appear.return_value = bad == 'popup'
        ui.is_field_combat.return_value = bad == 'combat'
        yield None

    ui.loop.side_effect = frames
    monkeypatch.setattr(OCR_MG_INTERACT, 'detect_and_ocr', Mock(side_effect=[[first], rows]))
    assert bowling._enter(ui, spec, spec.pos, 22.) is (bad == 'none')
    if bad == 'none':
        ui.device.click.assert_called_once_with('second')
    else:
        ui.device.click.assert_not_called()
    ui._mg_move_to.assert_not_called()
    ui.camera_set.assert_not_called()
    ui.device.touch.down.assert_not_called()


def test_t19_pl20095_remote_sign_proceeds_to_the_normal_approach_without_early_tap():
    spec = minigame_spec(20095)
    entrance = spec.object_world_pos(spec.objects_by_tag('npc')[0])
    ui = Mock()
    ui.device.image = _camera_frame()
    ui.minimap.position = (491.1, 908.3)
    assert bowling._transform_before_turn(ui, spec, entrance) is None
    ui.device.click.assert_not_called()
    ui.minimap.update.assert_not_called()
    ui.device.touch.down.assert_not_called()


@pytest.mark.parametrize('pl,total,gold', [
    (12035, 10, 6), (12036, 10, 6), (20009, 6, 4), (20095, 10, 6), (20202, 10, 6), (20203, 6, 4),
])
def test_t19_real_boards_count_only_the_scoring_barrels(pl, total, gold):
    spec = minigame_spec(pl)
    assert len(bowling._barrels(spec)) == total and spec.target_3star_score == gold
    assert all(o.spawner == 6021640 and o.tag == 'blq' for o in bowling._barrels(spec))
    assert len(spec.objects_by_tag('chest_2')) == 1
    if pl == 20202:
        assert spec.parsed_params() == {'waveCount': '3', 'waveTagList': 'blq:blq0:blq1'}
        assert not spec.objects_by_tag('blq0', 'blq1')
        assert not bowling._barrels(replace(spec, int_param='waveCount#2'))
    rail = spec.objects_by_tag('Rebound0')[0]
    with_extra = replace(spec, objects=(*spec.objects, replace(rail, tag='blq')))
    assert len(bowling._barrels(with_extra)) == total


@pytest.mark.parametrize('bad', ['none', 'same_roll', 'score_regressed', 'wrong_total', 'late_gold', 'one_gold'])
def test_t19_20202_three_declared_waves_cannot_create_extra_rolls_or_gold(monkeypatch, bad):
    from tasks.explore.minigames import rewards

    spec = minigame_spec(20202)
    attempts = []
    frames = []
    # Actual tag list, synthetic HUD timeline. No 20202 session has been recorded.
    for i, count in enumerate([0, 2, 4]):
        if i == 2 and bad == 'score_regressed':
            count = 1
        remaining = 3 if i and bad == 'same_roll' else 3 - i
        frames += [(count, remaining, 10 if bad != 'wrong_total' else 6)] * (4 if not i else 2)
    frames += [(6 if bad in ('late_gold', 'one_gold') else 5, 0, 10)] * (1 if bad == 'one_gold' else 2)
    frames += [None] * 4
    shots = iter(frames)
    image = _camera_frame()
    ui = _lane_ui([])
    ui._mg_is_challenge_hud.side_effect = lambda: ui.state is not None
    ui.is_in_main.side_effect = lambda: ui.state is None

    def loop(**kw):
        for ui.state in shots:
            ui.device.image = image
            yield None

    ui.loop = loop
    ui._bowling_yaw = 313.
    monkeypatch.setattr(bowling_plan, 'turn_to', lambda *args: None)
    monkeypatch.setattr(bowling_plan, 'charged_roll', lambda ui, **kw: attempts.append(ui.state) or True)
    monkeypatch.setattr(bowling.OCR_BARRELS, 'ocr_single_line',
                        lambda _: (ui.state[0], ui.state[2] - ui.state[0], ui.state[2]))
    monkeypatch.setattr(bowling.OCR_ROLLS, 'ocr_single_line', lambda _: f'{ui.state[1]}/3')
    monkeypatch.setattr(bowling, '_gold_marker', lambda *args: False)
    # A lower tier opens its own chests but can never report gold
    collect = Mock(side_effect=lambda ui, spec, gold: 'done' if gold else FAILED)
    monkeypatch.setattr(rewards, 'collect_result', collect)
    # The frames follow each other at once, a real round shows its end for 12 s and the launch on many looks
    monkeypatch.setattr(bowling, 'ROUND_ENDS', 0.)
    monkeypatch.setattr(bowling, '_launch_there', bowling._launch_shown)
    assert bowling._play_turns(ui, spec, spec_rolls(spec)) == ('done' if bad == 'late_gold' else FAILED)
    assert len(attempts) == {'same_roll': 1, 'score_regressed': 2, 'wrong_total': 0}.get(bad, 3)
    assert [remaining for _, remaining, _ in attempts] == [3, 2, 1][:len(attempts)]
    if bad == 'late_gold':
        collect.assert_called_once_with(ui, spec, gold=True)
    elif bad in ('none', 'one_gold'):
        # 5 of 10 knocked: the first two chests
        collect.assert_called_once_with(ui, spec, gold=False)
    else:
        # score_regressed: the world came back before the third roll, that round is lost
        collect.assert_not_called()
