"""Guarded chests of passive wild kibo: defeat them under the special-kibo and tag checks, never a card."""
import math
import time
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

import module.base.lang as lang_module
from tasks.explore.minigames import camp_catch, camp_defeat, camp_roster, camps, challenge_plates
from tasks.explore.minigames.camp_boundary import PursuitStopped
from tasks.explore.minigames.camp_catch import ChestState
from tasks.explore.minigames.camp_labels import CONFIRMED, EMPTY, UNKNOWN, Reading
from tasks.explore.minigames.data import minigame_spec, minigame_specs
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.plate import KiboPlate
from tasks.map.resource.const import CAMERA_FOCAL
from tasks.map.world.world import DONE, FAILED, SKIP

# PL20288 12-15 08:50: 布鲁达 Lv.66 and 蓝羽西格尼 Lv.68, the second a close 35 px tag at (732, 198)
GUARDS = Reading(CONFIRMED, ((500186, 66, 310, 283, 14), (500187, 68, 732, 198, 35)))
SEALED, OPEN = ChestState(0, 1, True), ChestState(1, 1, False)


@pytest.fixture(autouse=True, params=['cn', 'jp'])
def lang(monkeypatch, request):
    """The camps are the same on both servers"""
    monkeypatch.setattr(lang_module, 'GAME_LANG', request.param)
    return request.param


class _Joystick:
    def __init__(self):
        self.camera = None
        self.camera_turn = Mock()
        self.hold = Mock()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _camp(monkeypatch, pl=20288, readings=(), results=('win',), special=None, chest=None):
    spec = minigame_spec(pl)
    roster = camp_roster.camp_roster(spec)
    reward = spec.object_world_pos(spec.objects_by_spawner(50030)[0])
    guard = spec.object_world_pos(spec.objects_by_spawner(99010, 99016)[0])
    ui = SimpleNamespace(bouts=0, chest_count=0)
    ui.device = SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8), screenshot_interval_set=Mock(),
                                screenshot=Mock())
    ui.is_in_main = lambda: True
    ui.appear = lambda *a, **k: False
    ui.minimap = SimpleNamespace(update=lambda *a, **k: SimpleNamespace(
        position=reward[:2], camera=90., similarity=.95, inlier=.7, local=True, plane=spec.plane))
    ui.joystick = _Joystick()
    ui.camera_set = Mock()
    ui._mg_settle = Mock()
    ui._mg_move_to = Mock()
    ui.catch = Mock()
    ui.follower_state = Mock(return_value='out')
    ui._has_nav_context = lambda: False
    ui.follower_set = Mock(return_value=True)
    queue = list(results)

    def fight(**kwargs):
        assert ui._mg_provoked and ui._mg_plate_gate.confirmed
        ui.bouts += 1
        result = queue.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    ui.field_fight = Mock(side_effect=fight)
    state = chest or (lambda bouts: SEALED)
    ui.interact_rows = lambda keyword: [object()] * state(ui.bouts).rows
    ui.interact_until_gone = Mock(return_value=True)
    seen = list(readings)
    monkeypatch.setattr(camp_defeat, 'read_guards', lambda ui, reader, corridor=None, timeout=None: seen.pop(0) if seen
                        else Reading(EMPTY))
    specials = list(special) if special else []
    monkeypatch.setattr(camp_defeat, 'special_near', Mock(side_effect=lambda *a: specials.pop(0) if specials
                                                          else None))
    monkeypatch.setattr(camp_defeat, 'chest_state', lambda ui: state(ui.bouts))
    monkeypatch.setattr(camps, 'enemy_bars', lambda image: [])
    monkeypatch.setattr(camp_defeat, '_busy', lambda ui: False)
    return ui, spec, roster, reward, guard


def _run(ui, spec, roster, reward, guard):
    return camp_defeat.defeat_camp_guards(ui, spec, roster, reward, guard, time.monotonic() + 300.)


def test_confirmed_guards_and_a_clear_big_map_provoke_one_bout_then_the_open_chest_is_done(monkeypatch):
    ui, *rest = camp = _camp(monkeypatch, readings=[GUARDS] * 2, chest=lambda bouts: OPEN if bouts else SEALED)
    assert _run(*camp) == DONE
    ui.field_fight.assert_called_once()
    assert ui.field_fight.call_args.kwargs['provoke'] is True
    assert ui.field_fight.call_args.kwargs['shiny_action'] == 'abort'
    ui.catch.assert_not_called()
    camp_defeat.special_near.assert_called_once()
    # Faced the nearest guard, the largest tag (蓝羽西格尼, 35 px)
    assert ui.camera_set.call_args.args[0] == pytest.approx(camp_defeat.tag_bearing(90., (732, 198, 35)))
    assert ui.chest_count == 1
    # The gate is gone after the visit and nothing stays provoked.
    assert challenge_plates.active_gate() is None and not ui._mg_provoked


def test_four_bouts_at_most_and_a_chest_still_sealed_fails(monkeypatch):
    camp = _camp(monkeypatch, readings=[GUARDS] * 8, results=['win'] * camp_defeat.BOUTS)
    assert _run(*camp) == FAILED
    assert camp[0].field_fight.call_count == camp_defeat.BOUTS


@pytest.mark.parametrize('result,outcome', [
    ('avoid', SKIP), ('shiny', SKIP), ('retreat', FAILED), (PursuitStopped('special kibo near', 'avoid'), SKIP)])
def test_a_special_kibo_or_a_kibo_beside_the_fight_ends_the_bout(monkeypatch, result, outcome):
    camp = _camp(monkeypatch, readings=[GUARDS] * 2, results=[result])
    assert _run(*camp) == outcome
    camp[0].catch.assert_not_called()


def test_a_special_kibo_marker_ends_the_visit_before_any_input(monkeypatch):
    camp = _camp(monkeypatch, readings=[GUARDS] * 2, special=['special_kibo marker within 40 m'])
    assert _run(*camp) == SKIP
    camp[0].field_fight.assert_not_called()


def test_pl20307_deer_out_of_view_are_found_by_looking_around(monkeypatch):
    # 10:22:52: the deer stood beside the character, their tag outside the view.
    camp = _camp(monkeypatch, readings=[Reading(EMPTY), Reading(EMPTY), GUARDS],
                 chest=lambda bouts: OPEN if bouts else SEALED)
    ui = camp[0]
    assert _run(*camp) == DONE
    assert ui.joystick.camera_turn.call_count == 2
    assert ui.joystick.camera_turn.call_args.args[0] == camp_defeat.LOOK_STEP
    camp_defeat.special_near.assert_called_once()


def test_pl20288_the_remaining_guard_attacking_after_a_bout_is_answered(monkeypatch):
    # 10:20:31: bout 1 won, then the Lv.68 ELITE kept attacking; the reading is a fight, not an unknown tag.
    combat = Reading(camp_catch.COMBAT)
    camp = _camp(monkeypatch, readings=[GUARDS, combat], results=['win', 'win'],
                 chest=lambda bouts: OPEN if bouts >= 2 else SEALED)
    ui = camp[0]
    assert _run(*camp) == DONE
    assert [c.kwargs['provoke'] for c in ui.field_fight.call_args_list] == [True, False]
    ui._mg_move_to.assert_not_called()


def test_a_fight_before_any_bout_is_not_taken_for_the_guards(monkeypatch):
    camp = _camp(monkeypatch, readings=[Reading(camp_catch.COMBAT)])
    assert _run(*camp) == SKIP
    camp[0].field_fight.assert_not_called()


BATS = Reading(CONFIRMED, ((500180, 62, 700, 300, 26),))


def test_pl20286_the_big_map_then_the_guard_that_attacks_then_the_others(monkeypatch):
    # 12-26 03:01: the visit ended after 10 s, "no safe pursuit inside the guard area", with all three alive
    combat = Reading(camp_catch.COMBAT)
    camp = _camp(monkeypatch, pl=20286, readings=[combat, combat, BATS], results=['win', 'timeout', 'win'],
                 chest=lambda bouts: OPEN if bouts == 3 else SEALED)
    ui, spec, roster, reward, _ = camp
    steps = []
    camp_defeat.special_near.side_effect = lambda *a: steps.append('map')
    ui._mg_move_to.side_effect = lambda plane, to, **kw: steps.append('chest' if to == reward else to)
    fight = ui.field_fight.side_effect
    ui.field_fight.side_effect = lambda **kw: steps.append(kw['provoke']) or fight(**kw)
    assert roster.fights and _run(*camp) == DONE
    assert steps == ['map', 'chest', False, False, True]


@pytest.mark.parametrize('busy, special', [
    ((True, True), None), ((False,), 'special_kibo marker within 40 m'),
    # The main page was not seen on one picture
    ((True, False), 'special_kibo marker within 40 m')])
def test_pl20286_nothing_is_struck_before_the_big_map_was_asked(monkeypatch, busy, special):
    camp = _camp(monkeypatch, pl=20286, readings=[Reading(camp_catch.COMBAT)], special=[special])
    looks = iter(busy)
    monkeypatch.setattr(camp_defeat, '_busy', lambda ui: next(looks))
    assert _run(*camp) == SKIP
    assert camp_defeat.special_near.call_count == (special is not None) and not list(looks)
    camp[0].field_fight.assert_not_called()
    camp[0]._mg_move_to.assert_not_called()


class _Letters:
    """BossLetters of a picture that is (lives, name)"""

    def __init__(self, image):
        self.name = image[1]

    def __bool__(self):
        return len(self.name) > 1

    def same(self, image):
        return image[1] == self.name


@pytest.mark.parametrize('seconds, auto', [(0., False), (99., True)])
@pytest.mark.parametrize('bars, outcome', [
    # The bar of the ELITE guard was there first and read twice, then that of the 辣鸡 after it, or in its place
    ([(1, 'Lv.63 ELITE')] * 3 + [None, (1, '辣鸡')], SKIP), ([(1, 'Lv.63 ELITE')] * 3 + [(3, '辣鸡')], SKIP),
    ([(0, 'Lv.63 ELITE')] * 3 + [(0, '辣鸡')], SKIP),
    # Letters that are no name: an effect over the guard's level for one picture, or two in a row
    ([(1, 'Lv.63 ELITE'), (1, '出'), (1, 'Lv.63 ELITE'), (1, '出'), None, (1, '出'), (1, 'Lv.63 ELITE')], DONE),
    ([(1, 'Lv.63 ELITE'), (1, '辣鸟'), (1, '辣鸡')], SKIP), ([(1, '④出'), (1, '④出'), None], SKIP),
    # field_fight() ends it for a special one and tells the player
    ([(1, '异色幽灯'), None], DONE), ([(1, '星彩的own')], DONE),
    ([(1, 'Lv.63 ELITE'), None] * 3, DONE), ([(1, '')] * 3, DONE), ([(1, 'own')] * 3, DONE)])
def test_pl20286_a_stranger_that_joins_is_not_struck(monkeypatch, bars, outcome, seconds, auto):
    from tasks.combat import boss_catch, boss_name

    camp = _camp(monkeypatch, pl=20286, readings=[Reading(camp_catch.COMBAT)],
                 chest=lambda bouts: OPEN if bouts else SEALED)
    ui, own = camp[0], KiboSpecies.find(500180).cn
    ui.control_release, ui.joystick_hold = Mock(), Mock()
    ui.is_auto_fighting, ui._field_turned = (lambda: auto), False
    # Nothing is fought back either should the teleport fail
    ui.field_go_away = Mock(side_effect=lambda: struck.append(ui._field_turned and not ui._mg_provoked))
    monkeypatch.setattr(boss_name, 'BossLetters', _Letters)
    monkeypatch.setattr(boss_catch, 'boss_bar', lambda image: image and boss_catch.BossBar(.5, image[0]))
    monkeypatch.setattr(boss_catch, 'boss_name_ocr', lambda image: image[1].replace('own', own))
    # The next reading of a bar that stays is due, or other letters alone tell
    monkeypatch.setattr(camp_defeat, 'BAR_READ_SECONDS', seconds)
    struck = []

    def fight(**kwargs):
        ui.bouts += 1
        for bar in bars:
            ui._mg_stranger(bar)
            struck.append(bar)
        return 'win'

    ui.field_fight.side_effect = fight
    assert _run(*camp) == outcome
    left = outcome == SKIP
    end = next((n for n, b in enumerate(bars) if b and (b[1] == '辣鸡' or n and b[1] == '④出')), None)
    assert struck == (bars[:end] + [True] if left else bars)
    assert (ui.control_release.call_count, ui.joystick_hold.call_count) == (left, left and auto)
    assert ui.field_go_away.call_count == left
    assert ui._mg_stranger is None


def test_a_bout_asks_for_a_stranger_on_every_picture_before_a_hit(monkeypatch):
    from tasks.explore.collectibles import WorldCollectibles
    from tasks.explore.minigames.runner import WorldMinigames

    asked = []
    monkeypatch.setattr(WorldCollectibles, 'field_special_kibo', lambda self: asked.append('special'))
    ui = WorldMinigames.__new__(WorldMinigames)
    ui.device = SimpleNamespace(image='picture')
    assert ui.field_special_kibo() is None and asked == ['special']
    ui._mg_stranger = asked.append
    assert ui.field_special_kibo() is None and asked == ['special', 'picture', 'special']
    # What the end of such a bout asks of it, and that no fallback hits back meanwhile
    assert all(callable(getattr(ui, name)) for name in ('field_go_away', 'joystick_hold', 'is_auto_fighting'))
    assert ui.FIELD_CAN_LEAVE and ui._field_turned is False


def test_only_the_camp_with_an_attacking_kibo_is_landed_at_from_outside_its_alarm():
    moved = {}
    for spec in minigame_specs(types=[12]):
        target = spec.to_route_target()
        landing = camp_defeat.watch_target(target)
        if landing != target:
            moved[spec.id] = landing
            assert landing.key == target.key
    assert list(moved) == [20286]
    spec = minigame_spec(20286)
    guard = spec.object_world_pos(spec.objects_by_spawner(99010, 99016)[0])
    # 10 m alarm, 6 m patrol, 7 m of a bad landing. The 辣鸡 beside the camp was met at (727.5, 13.7)
    assert math.dist(moved[20286].position, guard[:2]) > 23.
    assert math.dist(moved[20286].position, (727.5, 13.7)) > 20.


def test_unknown_tags_take_two_walks_towards_the_spawn_then_leave(monkeypatch):
    # PL20313: 啵啵丁 garbled from 20 m; its spawn is 4.9 m from the chest.
    looks = 1 + camp_defeat.CLOSER + camp_defeat.UNKNOWN_LOOKS
    camp = _camp(monkeypatch, pl=20313, readings=[Reading(UNKNOWN)] * looks)
    assert _run(*camp) == SKIP
    assert camp[0]._mg_move_to.call_count == camp_defeat.CLOSER
    # Then two more looks from another angle (PL10168 09:35: a tag behind the chest's chains read as 0v.21)
    assert camp[0].joystick.camera_turn.call_count == camp_defeat.UNKNOWN_LOOKS
    camp[0].field_fight.assert_not_called()


def test_no_guard_in_view_leaves_the_ordinary_approach(monkeypatch):
    camp = _camp(monkeypatch)
    assert _run(*camp) is None
    camp[0].field_fight.assert_not_called()
    # A full turn at the chest and at each of the four patrol points around the spawn
    assert camp[0].joystick.camera_turn.call_count == camp_defeat.LOOK_STEPS * (1 + len(camp_defeat.SEARCH))
    guard = camp[4]
    walks = [c.args[1][:2] for c in camp[0]._mg_move_to.call_args_list]
    assert walks == [(guard[0] + dx, guard[1] + dz) for dx, dz in camp_defeat.SEARCH]


def test_patrol_points_off_the_camp_floor_are_not_searched(monkeypatch):
    # PL10311: 6 m east of the spawn the only floor is 146.3 m, 41 m above the 105.2 m camp.
    from tasks.map.route.walk import load_walk

    camp = _camp(monkeypatch, pl=10311)
    ui, spec, guard = camp[0], camp[1], camp[4]
    ui._has_nav_context = lambda: True
    ui.nav_walk = lambda plane=None: load_walk(spec.plane)
    assert camp_defeat._search_point(ui, spec, guard, 6., 0.) is None
    point = camp_defeat._search_point(ui, spec, guard, 0., 6.)
    assert point is not None and abs(point[2] - guard[2]) <= camp_defeat.FLOOR_M


def test_plates_without_a_tag_count_only_in_the_spawn_corridor(monkeypatch):
    spec = minigame_spec(20288)
    guard = spec.object_world_pos(spec.objects_by_spawner(99010)[0])
    here = (guard[0], guard[1] - 18.)
    ui = SimpleNamespace(device=SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8)))
    from tasks.map.resource.resource import bearing

    camera = bearing(here, guard)
    ui.minimap = SimpleNamespace(update=lambda *a, **k: SimpleNamespace(
        position=here, camera=camera, similarity=.95, inlier=.7, local=True, plane=spec.plane))
    # A plate straight ahead, towards the spawn 18 m away, and one 41° to the side, 12 m off the spawn.
    ahead, aside = KiboPlate((653, 300), .8), KiboPlate((1200 + 13, 300), .8)
    assert camp_defeat.in_corridor(ui, spec, guard, ahead)
    assert not camp_defeat.in_corridor(ui, spec, guard, aside)
    # The gate keeps a tagless plate outside the corridor in every check.
    gate = challenge_plates.PlateGate(spec)
    gate.confirmed = True
    gate.corridor = lambda plate: plate is ahead
    monkeypatch.setattr(challenge_plates, 'read_labels', lambda image, area=None: [])
    assert gate.filter(ui, [ahead, aside]) == [aside]


def test_pl20288_answering_bouts_last_while_the_elite_keeps_attacking(monkeypatch):
    # 11:46-11:47: three answering bouts said 'win' with the Lv.68 ELITE still at 75 %; four bouts ended the visit.
    combat = Reading(camp_catch.COMBAT)
    camp = _camp(monkeypatch, readings=[GUARDS] + [combat] * 6, results=['timeout'] + ['win'] * 6,
                 chest=lambda bouts: OPEN if bouts >= 7 else SEALED)
    ui = camp[0]
    assert _run(*camp) == DONE
    assert [c.kwargs['provoke'] for c in ui.field_fight.call_args_list] == [True] + [False] * 6
    # The follower was put away for the visit and brought back.
    assert [c.args for c in ui.follower_set.call_args_list] == [(False,), (True,)]


def test_pl20307_a_bout_that_carried_the_character_off_walks_back_to_the_camp(monkeypatch):
    camp = _camp(monkeypatch, pl=20307, readings=[GUARDS, GUARDS, GUARDS, GUARDS],
                 results=['win', 'win'], chest=lambda bouts: OPEN if bouts >= 2 else SEALED)
    ui, spec, roster, reward, guard = camp
    # 11:51:32: 29 m off after bout 1, then back at the chest
    where = {'p': reward[:2]}
    fight = ui.field_fight.side_effect

    def fought(**kwargs):
        where['p'] = (reward[0] - 29.4, reward[1] + 3.9)
        return fight(**kwargs)

    ui.field_fight.side_effect = fought
    ui._mg_move_to.side_effect = lambda *a, **k: where.update(p=reward[:2])
    ui.minimap = SimpleNamespace(update=lambda *a, **k: SimpleNamespace(
        position=where['p'], camera=90., similarity=.95, inlier=.7, local=True, plane=spec.plane))
    assert _run(*camp) == DONE
    ui._mg_move_to.assert_called_once()
    assert ui._mg_move_to.call_args.args == (spec.plane, reward)


def test_pl20288_far_guards_are_closed_in_on_before_the_provoke(monkeypatch):
    # 13:54-13:55: two provokes at 14-20 px tags hit nothing ('none') and the search walks carried her 15 m off.
    far = Reading(CONFIRMED, ((500186, 66, 640, 300, 14),))
    nearer = Reading(CONFIRMED, ((500186, 66, 640, 300, 19),))
    close = Reading(CONFIRMED, ((500186, 66, 600, 300, 30),))
    camp = _camp(monkeypatch, readings=[far, nearer, close], chest=lambda bouts: OPEN if bouts else SEALED)
    ui = camp[0]
    assert _run(*camp) == DONE
    assert ui.joystick.hold.call_count == 2
    heading, seconds = ui.joystick.hold.call_args.args
    assert seconds == camp_defeat.CLOSE_PULSE and ui.joystick.hold.call_args.kwargs == {'run': True}
    ui.field_fight.assert_called_once()
    assert ui.field_fight.call_args.kwargs['provoke'] is True


def test_guards_waking_during_the_approach_are_answered(monkeypatch):
    far = Reading(CONFIRMED, ((500186, 66, 640, 300, 14),))
    camp = _camp(monkeypatch, readings=[far, Reading(camp_catch.COMBAT)],
                 chest=lambda bouts: OPEN if bouts else SEALED)
    ui = camp[0]
    assert _run(*camp) == DONE
    assert ui.field_fight.call_args.kwargs['provoke'] is False


def test_the_special_kibo_scan_comes_before_the_first_look(monkeypatch):
    # 13:57: the deer were seen, then lost during the big-map look that followed.
    order = []
    camp = _camp(monkeypatch, readings=[GUARDS], chest=lambda bouts: OPEN if bouts else SEALED)
    camp_defeat.special_near.side_effect = lambda *a: order.append('scan')
    reads = camp_defeat.read_guards

    def read(*a, **k):
        order.append('read')
        return reads(*a, **k)

    monkeypatch.setattr(camp_defeat, 'read_guards', read)
    assert _run(*camp) == DONE
    assert order[:2] == ['scan', 'read'] and order.count('scan') == 1


def test_guards_found_on_the_patrol_search_are_fought(monkeypatch):
    # 16:34: no deer in six looks from the chest; the first patrol point shows them.
    looks = [Reading(EMPTY)] * (camp_defeat.LOOK_STEPS + 1) + [GUARDS]
    camp = _camp(monkeypatch, readings=looks, chest=lambda bouts: OPEN if bouts else SEALED)
    assert _run(*camp) == DONE
    assert camp[0]._mg_move_to.call_count == 1


def test_a_chest_row_at_hand_on_arrival_is_taken_first(monkeypatch):
    # PL20307 19:13:25: rows=1 and no ring on arrival, the visit went looking for guards instead.
    camp = _camp(monkeypatch, readings=[GUARDS], chest=lambda bouts: OPEN)
    ui = camp[0]
    assert _run(*camp) == DONE
    ui.field_fight.assert_not_called()
    camp_defeat.special_near.assert_called_once()
    assert ui.chest_count == 1


def test_answering_bouts_far_from_the_chest_go_back_to_it_first(monkeypatch):
    # 21:59-22:01: the bouts were fought 10-11 m off in the river while the guards hovered at the chest.
    combat = Reading(camp_catch.COMBAT)
    camp = _camp(monkeypatch, readings=[GUARDS, combat], results=['win', 'win'],
                 chest=lambda bouts: OPEN if bouts >= 2 else SEALED)
    ui, spec, roster, reward, guard = camp
    where = {'p': reward[:2]}
    fight = ui.field_fight.side_effect

    def fought(**kwargs):
        where['p'] = (reward[0] + 10.5, reward[1])
        return fight(**kwargs)

    ui.field_fight.side_effect = fought
    ui._mg_move_to.side_effect = lambda *a, **k: where.update(p=reward[:2])
    ui.minimap = SimpleNamespace(update=lambda *a, **k: SimpleNamespace(
        position=where['p'], camera=90., similarity=.95, inlier=.7, local=True, plane=spec.plane))
    assert _run(*camp) == DONE
    assert ui._mg_move_to.call_args_list[0].kwargs == {'threshold': 3., 'speed': 'run', 'allow_fly': False,
                                                       'timeout': 12.}


def test_a_chase_down_to_another_layer_flies_back_to_the_chest(monkeypatch):
    # PL20313 11:30:52: 20 m off on a lower layer, 'no way to its layer' on foot three times.
    camp = _camp(monkeypatch, pl=20313, readings=[GUARDS, GUARDS], results=['win', 'win'],
                 chest=lambda bouts: OPEN if bouts >= 2 else SEALED)
    ui, spec, roster, reward, guard = camp
    where = {'p': reward[:2]}
    fight = ui.field_fight.side_effect

    def fought(**kwargs):
        where['p'] = (reward[0] + 9.7, reward[1] - 14.)
        return fight(**kwargs)

    def move(plane, target, **kw):
        if kw.get('allow_fly'):
            where['p'] = reward[:2]

    ui.field_fight.side_effect = fought
    ui._mg_move_to.side_effect = move
    ui.minimap = SimpleNamespace(update=lambda *a, **k: SimpleNamespace(
        position=where['p'], camera=90., similarity=.95, inlier=.7, local=True, plane=spec.plane))
    assert _run(*camp) == DONE
    assert [c.kwargs['allow_fly'] for c in ui._mg_move_to.call_args_list[:2]] == [False, True]


@pytest.mark.parametrize('rows,dist', [(1, 1.91), (0, 1.91), (1, 7.)])
def test_pl20316_a_chest_row_at_this_chest_opens_it_whatever_the_fix_says(monkeypatch, rows, dist):
    # 12-16 18:33:07: '开启宝箱' showed with the settled fix 1.91 m off the chest, and the visit was left.
    # A row 7 m off may be a neighbour's: never taken.
    camp = _camp(monkeypatch, pl=20316, chest=lambda bouts: ChestState(rows, 4, False))
    ui, spec, roster, reward, guard = camp
    off = (reward[0] + dist, reward[1])
    ui.minimap = SimpleNamespace(update=lambda *a, **k: SimpleNamespace(
        position=off, camera=90., similarity=.95, inlier=.7, local=True, plane=spec.plane))
    result = camp_defeat._open_after(ui, spec, reward, 2, time.monotonic() + 60.)
    taken = rows and dist <= camp_defeat.ROW_FROM
    assert result == (DONE if taken else None)
    assert ui.interact_until_gone.called == bool(taken)


def test_pl10307_she_turns_to_the_guard_also_when_the_map_lost_her(monkeypatch):
    # JP 12-26 18:25: 13 s of reading, no fix on the picture after it, no turn, the lock-on took nothing, the guard at
    # the left edge
    guard = Reading(CONFIRMED, ((500084, 48, 137, 383, 24),))
    camp = _camp(monkeypatch, pl=10307, readings=[guard], chest=lambda bouts: OPEN if bouts else SEALED)
    ui = camp[0]
    fix, looks = ui.minimap.update(), []
    ui.joystick.camera = 200.

    def update(*args, **kwargs):
        looks.append(1)
        return SimpleNamespace(**{**vars(fix), 'camera': None})

    ui.minimap.update = update
    assert _run(*camp) == DONE and looks
    ui.camera_set.assert_not_called()
    turn = ui.joystick.camera_turn.call_args.args[0]
    assert turn == pytest.approx(math.degrees(math.atan((137 + 36 - 640) / CAMERA_FOCAL)))
    assert ui._mg_settle.call_args_list[-2].args == (camp_defeat.TURN_SECONDS,)
    ui.field_fight.assert_called_once()


def test_far_guards_are_closed_in_on_also_when_the_map_lost_her(monkeypatch):
    far = Reading(CONFIRMED, ((500186, 66, 900, 300, 19),))
    close = Reading(CONFIRMED, ((500186, 66, 600, 300, 30),))
    ui, spec, roster, reward, guard = _camp(monkeypatch, readings=[close])
    ui.minimap.update = lambda *args, **kwargs: SimpleNamespace(camera=None)
    ui.joystick.camera = 350.
    assert camp_defeat._close_in(ui, spec, None, None, far) is close
    assert ui.joystick.camera == 350.
    assert ui.joystick.hold.call_args.args[0] == pytest.approx(camp_defeat.tag_bearing(350., (900, 300, 19)))


def test_pl20297_a_small_tag_is_walked_to_and_reacquired_when_lost(monkeypatch):
    # 12-16 18:24: the 啵啵丁's 14-16 px tag was lost after each run past it, no bout started.
    small = Reading(CONFIRMED, ((500358, 48, 870, 265, 15),))
    near = Reading(CONFIRMED, ((500358, 48, 650, 330, 26),))
    camp = _camp(monkeypatch, pl=20297, readings=[small, Reading(EMPTY), small, near])
    ui, spec, roster, reward, guard = camp
    reading = camp_defeat._close_in(ui, spec, None, None, small)
    assert reading is near
    holds = ui.joystick.hold.call_args_list
    assert [c.args[1] for c in holds] == [camp_defeat.SMALL_PULSE] * 3
    assert all(c.kwargs['run'] is False for c in holds)
    ui.camera_set.assert_called_once()


def test_a_small_tag_lost_twice_starts_no_bout(monkeypatch):
    small = Reading(CONFIRMED, ((500358, 48, 870, 265, 15),))
    camp = _camp(monkeypatch, pl=20297, readings=[Reading(EMPTY), Reading(EMPTY)])
    ui, spec, roster, reward, guard = camp
    assert camp_defeat._close_in(ui, spec, None, None, small).status == EMPTY
    ui.field_fight.assert_not_called()
