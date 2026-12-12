"""The order of the challenge kinds follows what has cleared, and a kind failing over and over rests for the day."""
from module.config.config_file import ConfigFile
from tasks.explore.minigames.stats import REST_AFTER_FAILS, MinigameStats

DAY = 1797000000
NEXT_DAY = DAY + 86400
TIERS = ((1, 6, 11), (3, 4), (2,))


def stats(tmp_path):
    return MinigameStats(ConfigFile('apc', 'minigame_stats', folder=str(tmp_path)))


def test_kinds_that_clear_come_first_and_untried_ones_are_a_coin_toss(tmp_path):
    s = stats(tmp_path)
    assert s.order(TIERS, DAY) == [1, 6, 11, 3, 4, 2]
    for _ in range(5):
        s.record(4, True, DAY)
    s.record(11, False, DAY)
    s.record(11, False, DAY)
    order = s.order(TIERS, DAY)
    assert order[0] == 4 and order[-1] == 11
    assert s.score(4) > s.score(1) > s.score(11)


def test_a_kind_failing_over_and_over_rests_until_the_next_server_day(tmp_path):
    s = stats(tmp_path)
    for _ in range(REST_AFTER_FAILS):
        s.record(12, False, DAY)
    assert s.resting(12, DAY)
    assert 12 not in s.order(((12, 3),), DAY)
    # a clear today lifts it, and the next server day starts over
    s.record(12, True, DAY)
    assert not s.resting(12, DAY)
    for _ in range(REST_AFTER_FAILS):
        s.record(5, False, DAY)
    assert s.resting(5, DAY) and not s.resting(5, NEXT_DAY)


def test_stats_are_kept_between_runs(tmp_path):
    s = stats(tmp_path)
    s.record(13, True, DAY)
    s.record(13, False, DAY)
    s.save()
    again = stats(tmp_path)
    assert again.types[13]['done'] == 1 and again.types[13]['failed'] == 1


def test_rest_stops_an_active_route_before_the_next_leg_or_plane(monkeypatch, tmp_path):
    import time

    from tasks.explore import region_plan
    from tasks.explore.minigames.runner import WorldMinigames
    from tasks.map.route.record import RouteRecord

    mg = WorldMinigames.__new__(WorldMinigames)
    mg._mg_stats = stats(tmp_path)
    for _ in range(REST_AFTER_FAILS - 1):
        mg._mg_stats.record(11, False, time.time())
    mg._region_options = lambda: (None, None, False)
    mg.nav_gates_closed = lambda _: []
    opened = []
    mg.bigmap_plane_set = lambda pid: opened.append(pid) or True
    mg.world_teleports = lambda _: []
    mg.nav_fly_plane_allowed = lambda plane: False
    mg.nav_walk = lambda _: None
    mg._collect_aerial_pass = False
    monkeypatch.setattr(region_plan, 'build_region_plan', lambda *_a, **_kw: [])
    monkeypatch.setattr(region_plan, 'group_targets_by_decisions', lambda *_: [])
    monkeypatch.setattr(region_plan, 'log_region_plan', lambda *_a, **_kw: None)

    def route_run(_plan, _handler, *, enough, **_kw):
        assert mg.chest_detour
        assert not enough()
        mg._mg_stats.record(11, False, time.time())
        assert enough()
        mg.mg_rest_enabled = False
        assert not enough()
        mg.mg_rest_enabled = True

    mg.route_run = route_run
    rec = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
    mg.sweep_minigame_types([11], record=rec)
    assert not mg.chest_detour
    assert opened == [100000]
    assert not rec.entries
