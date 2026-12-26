"""Early pass. Recover the actual launch positions, never infer an encounter or a reward."""
import math
from types import SimpleNamespace

import pytest

from tasks.combat.enemy import EnemyBar
from tasks.explore.minigames import race_fris_cone, stronghold as sh, stronghold_bank as bank
from tasks.explore.minigames import stronghold_edge as edge, stronghold_facing as facing, stronghold_return as ret
from tasks.map.route.walk import load_walk
from tasks.map.world.world import FAILED, SKIP
from tests.explore.test_stronghold_bank import _session as _bank
from tests.explore import test_stronghold_edge_turn
from tests.explore.test_stronghold_facing import _frame, _session as _plateau
from tests.explore.test_stronghold_return import BANK, LIP, _setup

plateau_fixture = test_stronghold_edge_turn.plateau
EDGE = (120.93, -365.98)


def test_11020_the_rock_wall_is_not_the_verified_standing_position(monkeypatch):
    ui, _, _, _, _, point, _ = _setup(monkeypatch)
    walk = load_walk(100000)
    assert sh._dry_height(walk.mesh, EDGE) is None
    assert not ret._leg(ui, walk, EDGE, point[:2], False)
    assert not ret._shoulder_path(ui, walk, EDGE, (120.82, -358.28))
    assert not ret._shoulder_path(ui, walk, EDGE, (122.45, -365.98))
    assert ret._shoulder_path(ui, walk, EDGE, ret.REJOIN)
    assert ret._leg(ui, walk, ret.REJOIN, LIP, False)
    assert not ret._leg(ui, walk, LIP, BANK, False)


@pytest.mark.parametrize('bad', [
    None, 'point', 'shift', 'no_heading', 'cone', 'rotated', 'weak', 'height', 'unrelated_pin', 'no_pin',
    'cave', 'no_floor', 'gate', 'wall', 'plate', 'rare', 'close', 'enemy', 'hp', 'drift', 'frozen', 'lost',
    'unsafe', 'single', 'step', 'after', 'air', 'counter', 'no_jump', 'blocked', 'blink',
])
def test_11020_fresh_shelf_pair_then_single_slant_and_verified_jump(monkeypatch, bad):
    ui, spec, fix, row, target, point, obstacles = _setup(monkeypatch)
    ui.nav_height = 175.83
    ui.nav_height_at = (125.66, -359.11)
    ui.nav_height_here.side_effect = lambda _: ui.nav_height
    ui.nav_height_set.side_effect = lambda y, p: setattr(ui, 'nav_height', y)
    fix.position, fix.camera, fix.rotation = EDGE, 230.2, 211.
    if bad == 'point':
        point = target
    if bad == 'shift':
        fix.position = (120.78, -365.99)
    if bad == 'no_heading':
        fix.rotation = None
    if bad == 'rotated':
        fix.rotation = 40.
    if bad == 'weak':
        fix.inlier = .55
    if bad == 'height':
        ui.nav_height = 163.
    if bad == 'unrelated_pin':
        ui.nav_height_at = (164., -362.)
    if bad == 'no_pin':
        ui.nav_height_at = None
    if bad == 'cave':
        ui.nav_height = 155.2
    if bad == 'gate':
        ui.nav_gate_at.side_effect = lambda _, p: 121.26 <= p[0] <= 121.5
    if bad == 'wall':
        ui.nav_flight_clear_of_gates.return_value = False
    if bad == 'rare':
        ui.field_special_kibo.return_value = 'rare'
    if bad == 'plate':
        ui.field_kibo_plates.return_value = [1]
    if bad == 'close':
        monkeypatch.setattr(ret, '_close_plate', lambda _: True)
    if bad == 'enemy':
        monkeypatch.setattr(sh, 'enemy_bars', lambda _: [1])
    if bad == 'hp':
        ui.hp_ratio.return_value = .98
    if bad == 'lost':
        fix.local = False
    if bad == 'unsafe':
        ui.is_field_locked_on.return_value = True
    if bad == 'no_jump':
        monkeypatch.setattr(ret, '_linked_walk', lambda *a, **k: False)
    if bad == 'no_floor':
        monkeypatch.setattr(load_walk(100000).mesh, '_bucket_candidates', lambda *a, **kw: [])
    monkeypatch.setattr(ret, 'cones', lambda *a: (
        None if bad == 'cone' or (bad == 'blink' and ui.i == 0) else 235.98, None))
    ui.pulses = []

    def step(device, direction, ms):
        angle = math.radians(direction+fix.camera+ret.GotoController.CONE_OFFSET)
        x, z = fix.position
        stride = ms*.0013
        fix.position = x+stride*math.sin(angle), z+stride*math.cos(angle)
        if not ui.pulses:
            assert ms == 1320
            if bad == 'step':
                fix.position = (121.45, -365.98)
            elif bad == 'after':
                ui.field_kibo_plates.return_value = [1]
        else:
            assert ms <= 680
        ui.pulses.append(ms)

    def frames(**kw):
        for ui.i in range({'single': 1, 'blink': 3}.get(bad, 2)):
            ui.device.image[120:240, 240:420] = 60 if bad == 'frozen' else 80 * ui.i if bad == 'blink' else 180 * ui.i
            if bad == 'drift':
                fix.position = (121.3, -366.)
            yield

    def jump(kind, lip, bank):
        assert kind == lip.kind == 'jump' and lip == LIP and bank == BANK
        assert math.dist(fix.position, lip) <= .8 and ui.nav_height == pytest.approx(173.35, abs=.08)
        if bad == 'blocked':
            return 'failed'
        fix.position = BANK
        ui.nav_height = 174.68
        if bad == 'air':
            ui.nav_flying = True
        return 'over'

    monkeypatch.setattr(ret, 'walk_pulse', step)
    ui.nav_link.side_effect = jump
    ui.loop.side_effect = frames
    if bad == 'counter':
        monkeypatch.setattr(sh, '_objectives', lambda *a: (1, 1))
    result = ret.nest_jump_return(ui, spec, fix, target, point, obstacles, 1)
    if bad in (None, 'blink'):
        assert result == 'arrive' and ui.pulses.count(1320) == 1
        ui.nav_link.assert_called_once()
    else:
        assert result == (SKIP if bad in ('plate', 'rare', 'close', 'after') else FAILED)
        if bad not in ('step', 'after', 'air', 'blocked'):
            assert not ui.pulses
    ui._mg_move_to.assert_not_called()
    ui.device.click.assert_not_called()
    ui.field_fight.assert_not_called()


@pytest.mark.parametrize('bad', [None, 'not_enough', 'late', 'falling', 'locked', 'bar', 'flight', 'plate'])
def test_20093_discard_weak_or_displaced_pairs_before_stationary_pan(monkeypatch, bad):
    ui, spec = _plateau(monkeypatch, 20093)
    ui.current.similarity = .985
    ui.nav_height = spec.pos[2]
    ui.nav_height_at = (885.72, 1118.)
    ui.nav_height_here.side_effect = lambda _: ui.nav_height
    review = facing.FirstView.for_site(spec)
    monkeypatch.setattr(race_fris_cone, '_inner_cone', lambda *a: 83.5)
    views = [((885.67, 1118.01), .558, 1.), ((885.68, 1118.03), .518, 1.),
             ((884.98, 1117.33), .54, 1.), ((885.66, 1117.24), .621, .917),
             ((885.01, 1117.24), .601, .913), ((884.99, 1117.27), .615, .913)]
    for i, (p, quality, health) in enumerate(views):
        ui.joystick.camera_turn.assert_not_called()
        _frame(ui, 30 + 70 * (i % 3), 84.9)
        ui.current.position, ui.current.inlier = p, quality
        ui.hp_ratio.return_value = health
        if i == 5:
            if bad == 'not_enough':
                ui.current.inlier = .52
            if bad == 'late':
                ui.now += 6.
            if bad == 'falling':
                ui.hp_ratio.return_value = .89
            if bad == 'locked':
                ui.is_field_locked_on.return_value = True
            if bad == 'bar':
                monkeypatch.setattr(facing, 'enemy_bars', lambda _: [1])
            if bad == 'flight':
                ui.is_flying.return_value = True
            if bad == 'plate':
                ui.field_kibo_plates.return_value = [object()]
        review.observe(ui, (0, 0), 100.)
    assert review.stationary and ui.joystick.camera_turn.call_count == int(not bad)
    ui.joystick_hold.assert_not_called()
    ui.device.click.assert_not_called()


def test_20093_no_more_lock_on_at_the_north_drop(plateau_fixture):
    ui, guard, frame = plateau_fixture
    ui.current.position = (884.78, 1124.71)
    assert edge._upper(guard.walk.mesh, ui.current.position, 20093)
    # 02:59 she stood and fought at (884.96, 1126.32) on the plateau grass over a hole of the mesh: on the shelf,
    # but no lane crosses the hole, so the lock-on towards it still stops at the rim.
    assert edge._upper(guard.walk.mesh, (884.96, 1126.32), 20093)
    assert not edge._clear(ui, guard.walk, ui.current.position, (884.78, 1126.51), 20093)
    with pytest.raises(edge.PursuitStopped, match='north rim'):
        frame(.1, 80, [EnemyBar(330, 178, 106, 4)])
    ui.control_release.assert_called_once()


@pytest.mark.parametrize('bad', [
    None, 'two', 'one', 'missing', 'height', 'lost', 'no_view', 'other', 'stale', 'hp', 'special', 'enemy', 'wide',
])
def test_11024_small_bar_needs_all_three_views_before_returning_to_the_observer(monkeypatch, bad):
    ui, spec, fix = _bank(monkeypatch, 11024)
    fix.position = (390.89, -131.10)
    fix.camera = 41.3
    ui.is_field_locked_on.return_value = False
    ui.is_hp_bar.return_value = True
    ui.hp_ratio.return_value = 1.
    ui.now = .5
    monkeypatch.setattr(bank, 'time', SimpleNamespace(monotonic=lambda: ui.now))
    normal = [[EnemyBar(783, 46, 36, 3)], [], [EnemyBar(775, 91, 52, 3)]]
    enhanced = [[EnemyBar(778, 46, 41, 3)], [EnemyBar(869, 75, 21, 3)], [EnemyBar(774, 90, 53, 4)]]
    if bad == 'two':
        enhanced[1] *= 2
    if bad == 'missing':
        enhanced[1] = []
    if bad == 'other':
        enhanced[1] = [EnemyBar(552, 75, 21, 3)]
    if bad == 'enemy':
        normal[2].append(EnemyBar(410, 195, 91, 5))
    if bad == 'wide':
        enhanced[2] = [EnemyBar(774, 90, 101, 4)]
    monkeypatch.setattr(sh, 'enemy_bars', lambda im: (normal if im is ui.device.image else enhanced)[ui.tick])

    def frames(**kw):
        for i in range(2 if bad == 'one' else 3):
            ui.tick = i
            ui.now += .85
            ui.device.image[120:240, 240:420] = 100 if bad == 'no_view' else 75*i
            if i == 2:
                if bad == 'height':
                    ui.nav_height_here.return_value = 140.
                if bad == 'lost':
                    fix.local = False
                if bad == 'stale':
                    ui.now += 2.
                if bad == 'hp':
                    ui.hp_ratio.return_value = .94
                if bad == 'special':
                    ui.field_special_kibo.return_value = 'rare'
            yield

    ui.loop.side_effect = frames
    assert bank._view(ui, spec, load_walk(100000), (0, 0)) == (
        'watch' if bad is None else SKIP if bad == 'special' else FAILED)
    bank.walk_pulse.assert_not_called()
    ui.field_fight.assert_not_called()
    ui.device.click.assert_not_called()


@pytest.mark.parametrize('bad', [
    None, 'lost', 'gate', 'threat', 'near', 'hp', 'busy', 'cave', 'old', 'wrong_turn', 'drift', 'egg', 'no_move',
    'frozen', 'one', 'misread', 'new_goal', 'stuck', 'after', 'far', 'wild', 'other',
])
def test_11025_trunk_has_one_guarded_sidestep_before_full_bank_revalidation(monkeypatch, bad):
    ui, spec, fix = _bank(monkeypatch, 11025)
    fix.position, fix.camera = bank.TRUNK, 251.6
    ui.nav_height_here.return_value = spec.pos[2]
    ui.is_field_locked_on.return_value = ui.joystick.is_down = False
    ui.is_hp_bar.return_value = True
    ui.hp_ratio.return_value = 1.
    ui.step = 0
    if bad == 'old':
        fix.position = (-88.2, 558.38)
    if bad == 'wrong_turn':
        fix.camera = 359.
    if bad == 'near':
        monkeypatch.setattr(bank, 'select_targets', lambda *a, **k: [SimpleNamespace(position=bank.SOUTH)])
    if bad == 'other':
        spec = bank.minigame_spec(11024)

    def frames(**kw):
        for i in range(1 if bad == 'one' else 2):
            if not ui.step and i == 1:
                if bad == 'lost':
                    fix.local = False
                if bad == 'gate':
                    ui.nav_gate_at.side_effect = lambda plane, p: abs(p[1]-557.6) < .1
                if bad == 'threat':
                    monkeypatch.setattr(sh, 'enemy_bars', lambda _: [1])
                if bad == 'hp':
                    ui.hp_ratio.return_value = .95
                if bad == 'busy':
                    ui.joystick.is_down = True
                if bad == 'cave':
                    ui.nav_height_here.return_value = 101.
                if bad == 'drift':
                    fix.position = (-89.1, 558.74)
                if bad == 'egg':
                    ui.interact_rows.return_value = [1]
                if bad == 'misread':
                    fix.inlier = .41
                if bad == 'new_goal':
                    ui._mg_is_challenge_hud.return_value = True
                if bad == 'wild':
                    ui.field_kibo_plates.return_value = [1]
            if bad != 'frozen':
                ui.device.image[120:240, 240:420] = i * 120
            yield

    def step(device, angle, ms):
        ui.step += 1
        assert ms == 880 and device is ui.device
        assert abs(angle - (bank.bearing(bank.TRUNK, bank.SOUTH) - 248.6)) < 1.
        if bad not in ('stuck', 'no_move'):
            fix.position = (-89., 555.) if bad == 'far' else bank.SOUTH
        if bad == 'after':
            ui.field_special_kibo.return_value = 'special'

    ui.loop.side_effect = frames
    bank.walk_pulse.side_effect = step
    result = bank.clear_trunk(ui, spec, load_walk(100000), fix.position)
    assert result == (bank.SOUTH if bad is None else None)
    assert ui.step == int(bad in (None, 'far', 'no_move', 'stuck', 'after'))
    ui._goto.assert_not_called()
    ui.field_fight.assert_not_called()
    ui.device.click.assert_not_called()
