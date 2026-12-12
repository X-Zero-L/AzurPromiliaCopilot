from types import SimpleNamespace

import pytest

from tasks.explore.minigames.data import minigame_spec, minigame_specs, solve_t08_tile_walk
from tasks.explore.minigames.runner import WorldMinigames
from tasks.explore.minigames.tiles import TileWalk, tile_portals
from tasks.map.world.world import DONE, FAILED


@pytest.mark.parametrize('result, expected', [
    (['arrive'], True), (['arrive', 'arrive'], True), (['arrive', 'timeout'], False),
    (['stuck'], False), (['lost'], False), ([], False), (None, False),
])
def test_walk_and_sprint_stop_on_failed_navigation(result, expected):
    mg = WorldMinigames.__new__(WorldMinigames)
    mg.device = SimpleNamespace(image=None)
    mg.minimap = SimpleNamespace(position=(1, 0))
    mg._mg_target_above_ground = lambda *_: 0.
    mg.NAV_FLY = True
    mg.nav_flying = False
    visits = []

    def walk(wp):
        assert not mg.NAV_FLY
        visits.append(wp)
        return result

    mg._nudge_goto = mg.goto_no_chest_detour = walk
    for speed in ('walk', 'run'):
        assert mg._mg_move_to(100000, (5, 0, 0), speed=speed, allow_fly=False) is expected
    assert mg._mg_sprint_batch(100000, [((5, 0, 0), 1.), ((9, 0, 0), 1.)]) is expected
    assert all(wp.precise for wp in [*visits[:2], *visits[2]])
    assert mg.NAV_FLY


def test_wrong_floor_cannot_be_repaired_by_walking_to_same_horizontal_position():
    mg = WorldMinigames.__new__(WorldMinigames)
    mg.device = SimpleNamespace(image=None)
    mg.minimap = SimpleNamespace(position=(1., 0.))
    mg.nav_height = 20.
    mg._mg_target_above_ground = lambda *_: 45.
    mg.collectible_flight_enabled = lambda _: True
    mg._goto_fly = lambda wp, end: ['unreachable']
    mg.goto_no_chest_detour = lambda wp: pytest.fail('walk on wrong floor')
    assert not mg._mg_move_to(100000, (1., 0., 65.), threshold=0.6)


def _tile_walk(monkeypatch, fixes, pl=10172):
    samples = iter(fixes)
    ui = SimpleNamespace(
        device=SimpleNamespace(image=None),
        loop=lambda **kw: range(len(fixes)),
        minimap=SimpleNamespace(update=lambda *a, **k: next(samples)),
        is_in_main=lambda: True,
    )
    walk = TileWalk(ui, minigame_spec(pl))
    pulses = []
    walk._pulse = lambda heading, duration: pulses.append((heading, duration))
    monkeypatch.setattr('tasks.explore.minigames.tiles.Timer.reached', lambda self: True)
    return walk, pulses


def _fix(x, z, camera=93., similarity=0.95):
    return SimpleNamespace(position=(x, z), camera=camera, similarity=similarity, inlier=0.71)


def test_t08_remeasures_before_advancing_or_correcting(monkeypatch):
    fixes = [_fix(0, 0)] * 2 + [_fix(1.5, 0, similarity=0.3)] * 2 + [_fix(0.7, 0)] * 2 + [_fix(1.5, 0)] * 2
    walk, pulses = _tile_walk(monkeypatch, fixes)
    assert walk._step((1.5, 0, 0), (0, 0, 0))
    assert len(pulses) == 2
    assert pulses[0][0] == 0.
    assert 0.2 <= pulses[1][1] < pulses[0][1] <= 1.3


def test_t08_missing_camera_off_path_and_stalled_tiles(monkeypatch):
    for fix, count in ((_fix(0, 0, camera=None), 0), (_fix(3., 1.), 0), (_fix(0, 0), 3)):
        walk, pulses = _tile_walk(monkeypatch, [fix] * 10)
        assert not walk._step((1.5, 0., 0.), (0., 0., 0.))
        assert len(pulses) == count


def test_t08_waits_for_portal_exit_and_never_steers_across_grid(monkeypatch):
    spec = minigame_spec(20208)
    entry, exit_pos = next(iter(tile_portals(spec).items()))
    for confirmed in (True, False):
        fixes = [_fix(*entry[:2])] * 2
        if confirmed:
            fixes += [_fix(*exit_pos[:2])] * 2
        walk, pulses = _tile_walk(monkeypatch, fixes, spec.id)
        assert walk._step(entry, None) is confirmed
        assert pulses == []


def test_t08_all_catalogue_paths_step_between_adjacent_cells():
    import math

    for spec in minigame_specs(types=[8]):
        path = solve_t08_tile_walk(spec)
        assert path[0] == spec.object_world_pos(spec.objects_by_tag('entry')[0])
        portals = tile_portals(spec)
        for start, end in zip(path, path[1:]):
            assert math.dist(portals.get(start, start)[:2], end[:2]) < 1.8


def test_t04_uses_two_observed_fixes_at_other_gate_without_walking_to_it():
    spec = minigame_spec(20382)
    entry, other = sorted([spec.object_world_pos(o) for o in spec.objects_by_spawner(6021130)],
                           key=lambda p: abs(p[0] - spec.pos[0]))
    mg = WorldMinigames.__new__(WorldMinigames)
    mg.device = SimpleNamespace(image=None)
    mg._mg_dismount = lambda: None
    mg._aim_at_puzzle_target = lambda stop: None
    mg._try_puzzle_grid_slots = lambda *a, **k: False
    mg._mg_settle = lambda *_: None
    mg._mg_trigger_prompt = lambda *a, **k: None
    mg.is_in_main = lambda: True
    walked = []
    mg._mg_move_to = lambda plane, pos, **kw: walked.append(pos) or True
    mg._mg_claim_all_rewards = lambda *a, **k: DONE
    for observed, expected in (([entry, entry], FAILED), ([other, entry], FAILED), ([other, other], DONE)):
        samples = iter(observed)
        mg.loop = lambda **kw: range(2)
        mg.minimap = SimpleNamespace(position=spec.pos[:2], update=lambda *a, **kw: _fix(*next(samples)[:2]))
        assert mg.solve_t04_thunder_gate(spec) == expected
    assert set(walked) == {entry}


def test_mg_claim_does_not_count_harvested_chests_twice():
    mg = WorldMinigames.__new__(WorldMinigames)
    mg.is_in_main = lambda: True
    mg._mg_settle = lambda *_: None
    mg.chest_count = 3

    def harvest(**kwargs):
        mg.chest_count += 1
        return 1

    mg.harvest_nearby_chests = harvest
    assert mg._mg_claim_all_rewards(minigame_spec(20382)) == DONE
    assert mg.chest_count == 4


def test_t08_approaches_the_exposed_edge_before_crossing_the_start():
    import math

    from tasks.explore.minigames.tiles import entry_approach

    for spec in minigame_specs(types=[8]):
        path = solve_t08_tile_walk(spec)
        stage = entry_approach(path)
        if spec.id == 10193:
            assert stage is None
            continue
        assert 1.9 < math.dist(stage[:2], path[0][:2]) < 2.5
        assert all(math.dist(stage[:2], cell[:2]) > 1.4 for cell in path[1:])


def test_t08_counter_rejects_an_extra_tile_or_an_early_reset():
    path = solve_t08_tile_walk(minigame_spec(10172))
    walker = TileWalk(SimpleNamespace(loop=lambda **kw: range(2)), minigame_spec(10172))
    for index, observed, verified in [(1, 2, False), (1, 1, True), (2, 3, False), (4, None, False),
                                      (13, 13, True), (14, None, True)]:
        walker._count = lambda: (observed, 14) if observed is not None else None
        assert walker._progress(path[:index], path, index == len(path)) is verified


def test_t08_route_stops_outside_the_raised_starter_without_changing_record_identity():
    import math

    from tasks.explore.minigames.tiles import tile_route_target

    for spec in minigame_specs(types=[8]):
        original = spec.to_route_target()
        target = tile_route_target(original)
        assert target.key == original.key and target.ref == original.ref
        if spec.id == 10193:
            assert target == original
            continue
        assert all(math.dist(target.position, p[:2]) > 2.5 for p in solve_t08_tile_walk(spec))


def test_solid_cage_and_npc_use_interaction_range_at_the_route_endpoint():
    from tasks.map.route.planner import RouteStop

    mg = WorldMinigames.__new__(WorldMinigames)
    for pl, expected in [(12039, 2.6), (11006, 3.6), (10172, mg.STOP_THRESHOLD)]:
        target = minigame_spec(pl).to_route_target()
        assert mg.route_threshold(RouteStop(target.position, 'minigame', target=target)) == expected


@pytest.mark.parametrize('fixes, visible, result', [
    ([True, True], [False, False], True),
    ([True, False], [False], None),
    ([True, True, True], [False, None, False], None),
    ([True, True], [True, True], False),
])
def test_challenge_icon_needs_consecutive_fresh_absences(monkeypatch, fixes, visible, result):
    from tasks.map.route.planner import RouteStop

    spec = minigame_spec(62097)
    target = spec.to_route_target()
    stop = RouteStop(target.position, 'minigame', target=target)
    mg = WorldMinigames.__new__(WorldMinigames)
    mg.device = SimpleNamespace(stuck_record_add=lambda _: None, image=None)
    pos = (spec.pos[0] + 12., spec.pos[1])
    updates = iter(_fix(*pos) if good else SimpleNamespace(position=None) for good in fixes)
    mg.minimap = SimpleNamespace(position=pos, update=lambda _: next(updates))
    mg.is_in_main = lambda: True
    mg.goto_no_chest_detour = lambda wp: ['arrive']
    mg._has_nav_context = lambda: False
    mg.loop = lambda **kwargs: range(len(fixes))
    detections = iter(visible)
    monkeypatch.setattr('tasks.map.minimap.radar.minimap_check_target_icon', lambda *args: next(detections))
    assert mg._verify_minimap_icon_cleared(stop) is result


@pytest.mark.parametrize('count, allowed', [(None, True), ((1, 14), True), ((2, 14), False)])
def test_t08_raised_edge_recovery_only_before_the_first_tile(monkeypatch, count, allowed):
    walker, _ = _tile_walk(monkeypatch, [_fix(0., 0.)] * 6 + [_fix(1.2, 0.)] * 2)
    walker.ui.is_mounted = walker.ui.is_flying = lambda: False
    walker._count = lambda: count
    pulses = []
    walker._pulse = lambda heading, duration, hop=False: pulses.append(hop)
    assert walker._step((1.2, 0., 0.), None) is allowed
    assert pulses == ([False, False, True] if allowed else [False, False])


def test_nearby_interaction_rechecks_drift_after_dismount():
    import numpy as np

    mg = WorldMinigames.__new__(WorldMinigames)
    mg.device = SimpleNamespace(image=np.zeros((1, 1, 3)), screenshot=lambda: None)
    mg.minimap = SimpleNamespace(position=(1., 0.), update=lambda *a, **k: _fix(4.5, 0.))
    mg.is_in_main = lambda: True
    mg.nav_flying = False
    mg._mg_target_above_ground = lambda *_: 0.
    calls = []
    mg._nudge_goto = lambda wp: calls.append(wp.position) or ['timeout']
    assert not mg._mg_move_to(100000, (1., 0., 0.), speed='walk', allow_fly=False)
    assert calls == [(1., 0.)]
