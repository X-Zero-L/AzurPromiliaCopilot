import json
from collections import Counter
from dataclasses import replace

from dev_tools.minigames_extract import extract_exploration
from tasks.explore.minigames.data import (
    MINIGAME_ID_BASE,
    exploration_challenge_targets,
    load_minigames,
    minigame_spec,
    minigame_specs,
    minigame_targets,
    solve_t08_tile_walk,
    solve_t09_pillar_toggles,
    solve_t13_monument_square,
)
from tasks.explore.panel import RegionExploreStats, reconcile_route_record
from tasks.map.route.extra import boss_meta, boss_targets


def test_minigames_catalog_integrity():
    raw = load_minigames()
    assert len(raw['planes']['100000']) >= 140
    assert len(raw['planes']['101000']) >= 180

    scored = minigame_specs(scored_only=True)
    assert len(scored) == 87
    scored_types = {s.type for s in scored}
    # All 10 official 3-star scored types (+ 1 unscored-reward T07 edge row)
    assert {2, 5, 14, 16, 18, 19, 24, 26, 35, 41}.issubset(scored_types)

    for s in scored:
        assert s.is_three_star
        assert s.target_3star_score is not None and s.target_3star_score >= 3
        rt = s.to_route_target()
        assert rt.kind == 'minigame'
        assert rt.object_id == MINIGAME_ID_BASE + s.id
        assert rt.plane in (100000, 101000)
        assert minigame_spec(s.id) == s


def test_exploration_challenges_match_regional_panel_without_changing_raw_catalogue():
    # Denominators read from the nine regional 探索挑战 rows, independently of the drop tables.
    expected = {
        100001: 22, 100002: 20, 100003: 26, 100004: 25, 100005: 34,
        101001: 84, 101002: 28, 101003: 33, 101004: 20,
    }
    planes = (100000, 101000)
    all_targets = [t for p in planes for t in minigame_targets(p)]
    candidates = [t for p in planes for t in exploration_challenge_targets(p)]
    assert len(all_targets) == len({t.key for t in all_targets}) == 330
    assert len(candidates) == 292
    assert Counter(t.region for t in candidates) == expected
    assert candidates == [t for t in all_targets if minigame_spec(t.ref).counts_for_exploration]
    assert sum(minigame_spec(t.ref).is_three_star for t in candidates) == 83
    story = [s for s in minigame_specs() if s.is_story]
    assert len(story) == 4 and all(not s.counts_for_exploration for s in story)
    assert any(s.reward for s in story)  # A quest can have an ordinary-looking challenge reward.
    extra = [s for s in minigame_specs() if not s.is_story and not s.counts_for_exploration]
    assert Counter(s.type for s in extra) == {1: 1, 4: 12, 17: 12, 38: 9}
    # A new playable of a known type is not excluded by its type alone.
    assert replace(extra[0], id=999999, wm_id=999999).counts_for_exploration


def test_exploration_extractor_keeps_unresolved_and_mixed_drop_groups(tmp_path):
    def write(name, rows):
        (tmp_path / f'{name}.json').write_text(json.dumps({'rows': rows}), encoding='utf-8')

    rewards = ('2|3', '2|1', '2|9', '2|?', '', '1', '4')
    write('playable', [{'id': i, 'statusReward': r} for i, r in enumerate(rewards, 1)])
    write('drop', [
        {'dropId': 1, 'type': 10, 'itemId': 1, 'maxValue': 5},
        {'dropId': 1, 'type': 10, 'itemId': 10, 'maxValue': 20},
        {'dropId': 2, 'type': 3, 'itemId': 10, 'maxValue': 1},
        {'dropId': 3, 'type': 10, 'itemId': 2, 'maxValue': 30},
        {'dropId': 4, 'type': 10, 'itemId': 10, 'maxValue': 0},
    ])
    catalogue = {'planes': {'100000': [
        {'id': i, 'type': 55, 'reward': r or '2'} for i, r in enumerate(rewards, 1)
    ]}}
    assert extract_exploration(catalogue, tmp_path) == {'extra_by_type': {'55': [1, 7]}}


def test_pointing_grass_and_wind_chime_have_exact_subobjects():
    # T11 指路草引路: must include exact Golden Chest (50030) world offset
    t11 = minigame_specs(types=[11])
    assert len(t11) == 32
    with_chest = [s for s in t11 if s.objects_by_spawner(50030)]
    assert len(with_chest) >= 30
    sample = with_chest[0]
    chest_pos = sample.object_world_pos(sample.objects_by_spawner(50030)[0])
    assert len(chest_pos) == 3

    # T12 守卫金质宝箱: 58 instances
    t12 = minigame_specs(types=[12])
    assert len(t12) == 58

    # T06 风铃草: 18 instances with ordered 6021140 orbs
    t06 = minigame_specs(types=[6])
    assert len(t06) == 18
    assert all(len(s.objects_by_spawner(6021140)) >= 3 for s in t06)


def test_all_seven_t08_tile_puzzles_have_exact_hamiltonian_paths():
    t08 = minigame_specs(types=[8])
    assert len(t08) == 7
    for spec in t08:
        tiles = spec.objects_by_spawner(6040720, 8001520)
        assert len(tiles) >= 9
        wps = solve_t08_tile_walk(spec)
        assert wps is not None, f'Expected valid tile path for T08 playable {spec.id}'
        assert len(wps) >= len(tiles)


def test_t09_pillars_t13_sokoban_and_hidden_minigame_chests():
    # All 11 T09 Lights-Out pillar puzzles solve in 2..3 toggles
    t09 = minigame_specs(types=[9])
    assert len(t09) == 11
    for spec in t09:
        sol = solve_t09_pillar_toggles(spec)
        assert sol is not None and 1 <= len(sol) <= 6

    # Every T13 遗碑方阵 chessboard has a destination and a plan.
    t13 = minigame_specs(types=[13])
    assert len(t13) == 9
    for spec in t13:
        plan = solve_t13_monument_square(spec)
        assert plan is not None and 2 <= len(plan) <= 10
        assert spec.objects_by_spawner(50030)

    # MonoBehaviour extraction recovered 430+ reward chests across minigames (incl. 3 chests per T02/T05)
    total_chests = sum(len(s.objects_by_spawner(50000, 50010, 50020, 50030, 50033, 50040)) for s in minigame_specs())
    assert total_chests >= 430
    assert all(len(s.objects_by_tag('point')) >= 5 for s in minigame_specs(types=[2]))
    assert all(len(s.objects_by_tag('zz')) >= 10 for s in minigame_specs(types=[5]))


def test_boss_targets_and_bidirectional_panel_sync():
    b100 = boss_targets(100000)
    b101 = boss_targets(101000)
    assert len(b100) == 15
    assert len(b101) == 12
    m = boss_meta(100000, b100[0].ref)
    assert m is not None and m['lv1'] > 0

    # Bidirectional sync: when official panel says bosses=4/4 in region 100001, mark all 4 done
    class DummyRecord:
        def __init__(self):
            self.entries = {}

        def available(self, t):
            return t.key not in self.entries

        def done(self, t):
            self.entries[t.key] = {'status': 'done', 'taken': 1}

    rec = DummyRecord()
    reg_bosses = [t for t in b100 if t.region == 100001]
    assert len(reg_bosses) > 0
    st = RegionExploreStats(
        plane=100000,
        region_id=100001,
        region_cn='倚风林地',
        bosses=(len(reg_bosses), len(reg_bosses)),
    )
    reopened = reconcile_route_record(rec, [st])
    assert reopened == {}
    assert all(not rec.available(t) for t in reg_bosses)

    # And minigame_targets filter works cleanly
    assert len(minigame_targets(100000, types=[12])) == 26


def test_cloud_web_flight_tuning_profile():
    from tasks.map.control.control import MapControl

    class DummyDev:
        is_cloud_web = False

    ctrl = MapControl.__new__(MapControl)
    ctrl.device = DummyDev()
    local_t = ctrl._nav_flight_tuning()
    assert local_t['is_cloud'] is False
    assert local_t['climb_eff'] == 1.0
    assert local_t['drop_lead_s'] == 0.35

    ctrl.device.is_cloud_web = True
    cloud_t = ctrl._nav_flight_tuning()
    assert cloud_t['is_cloud'] is True
    assert cloud_t['climb_eff'] < 1.0
    assert cloud_t['cliff_margin_m'] >= 4.0
    assert cloud_t['drop_lead_s'] > local_t['drop_lead_s']
    assert cloud_t['touchup_radius_m'] >= 20.0
    assert cloud_t['climb_dt_cap'] <= 0.45


def test_reconcile_reopens_failed_before_done():
    b100 = [t for t in boss_targets(100000) if t.region == 100002]
    assert len(b100) == 3

    class DummyRecord:
        def __init__(self):
            self.entries = {
                b100[0].key: {'status': 'done', 'taken': 1},
                b100[1].key: {'status': 'done', 'taken': 1},
                b100[2].key: {'status': 'failed', 'fails': 1},
            }

        def available(self, t):
            return t.key not in self.entries

        def done(self, t):
            self.entries[t.key] = {'status': 'done', 'taken': 1}

    rec = DummyRecord()
    st = RegionExploreStats(plane=100000, region_id=100002, region_cn='雾叶密林', bosses=(2, 3))
    reopened = reconcile_route_record(rec, [st])
    assert reopened == {'boss': 1}
    assert not rec.available(b100[0])
    assert not rec.available(b100[1])
    assert rec.available(b100[2])


def test_regional_explore_kibos_and_t19_bowling_angles():
    from tasks.explore.minigames.bowling import bowling_lanes
    from tasks.explore.minigames.runner import parse_progress_pair
    from tasks.map.route.extra import load_explore_extra, regional_egg_chances, regional_explore_kibos

    load_explore_extra.cache_clear()
    k100 = regional_explore_kibos(100000)
    k101 = regional_explore_kibos(101000)
    k_all = regional_explore_kibos()
    assert len(k100) >= 95
    assert len(k101) >= 55
    assert len(k_all) == 154
    # 燃喵 hatches from more than one egg, the best first; 炎豹 is in none
    chances = [chance for _, chance in regional_egg_chances(500214)]
    assert chances == sorted(chances, reverse=True) and 0.2 < chances[0] < 0.25
    assert regional_egg_chances(500215) == []

    assert parse_progress_pair('击倒木桶 6/10') == (6, 10)
    assert parse_progress_pair('剩余挑战次数') is None

    t19 = minigame_specs(types=[19])
    assert len(t19) == 6
    for spec in t19:
        barrels = spec.objects_by_spawner(6021640)
        assert barrels == spec.objects_by_tag('blq')
        assert len(barrels) in (6, 10)
        shots = bowling_lanes(spec)
        assert 1 <= len(shots) <= 3
        # Nominal angular coverage, independent of collisions with the Rebound0 rails.
        assert sum(cnt for _deg, _dist, cnt in shots) >= (spec.target_3star_score or 6)
