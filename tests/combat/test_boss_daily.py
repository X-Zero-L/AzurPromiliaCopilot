"""Unit tests for BossDaily standalone daily WorldBoss sweep."""
from datetime import datetime, timezone
import time
from types import SimpleNamespace

import pytest

from module.base.server_day import server_day
from module.config.config_file import ConfigFile
from tasks.combat import boss_daily
from tasks.combat.boss_catch import BossCatchOutcome
from tasks.combat.boss_daily import (
    BossDaily,
    BossDailyState,
    resolve_world_boss_spots,
    world_boss_options,
)
from tasks.combat.field import FieldWorldGuard
from tasks.kibo.catch_record import KiboCatchRecord
from tasks.kibo.farm import BOSS_DAILY_LIMIT, BossDailyRecord, FarmState
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.lost_cards import LostCards
from tasks.kibo.special import LEFT_SECONDS
from tasks.map.keywords import Teleport
from tasks.world.keywords import WorldBoss
from tests.conftest import lost_row


class _DummyCounter:
    def __init__(self):
        self.Value = 0

    def update(self):
        pass

    def add(self, delta=1):
        self.Value += delta


class _DummyConfig:
    def __init__(self, name='ut_boss_daily', strict=False, kibo_farm_species=None):
        self.config_name = name
        self.is_template_config = False
        self.BossDailyToday = _DummyCounter()
        self.KiboCaughtToday = _DummyCounter()
        self.KiboCaughtWeek = _DummyCounter()
        self.KiboShinySeen = _DummyCounter()
        self.KiboShinyCaught = _DummyCounter()
        self.SpecialKibo = SimpleNamespace(Unproven='strict' if strict else 'usual')
        self.delays = []
        self.calls = []
        self._cross = {}
        if kibo_farm_species is not None:
            self._cross[('KiboCatch', 'Scheduler', 'Enable')] = True
            self._cross[('KiboCatch', 'KiboCatch', 'Mode')] = 'farm'
            self._cross[('KiboCatch', 'KiboCatch', 'FarmSpecies')] = kibo_farm_species
            self._cross[('KiboCatch', 'KiboCatch', 'FarmFamily')] = True

    def cross_get(self, task, group, arg, default=None):
        return self._cross.get((task, group, arg), default)

    def task_delay(self, **kwargs):
        self.delays.append(kwargs)

    def task_call(self, task, force_call=True):
        self.calls.append((task, force_call))


class _DummyDevice:
    image = None

    def screenshot(self):
        return self.image

    def click(self, button):
        pass

    def stuck_record_clear(self):
        pass


def _ts(year, month, day, hour=12):
    # UTC+8 noon = UTC 04:00
    return datetime(year, month, day, hour - 8, 0, tzinfo=timezone.utc).timestamp()


def _make_runner(tmp_path, monkeypatch, outcomes_by_boss, clock, strict=False, kibo_farm_species=None):
    cfg = _DummyConfig(strict=strict, kibo_farm_species=kibo_farm_species)
    runner = BossDaily.__new__(BossDaily)
    runner.config = cfg
    runner.device = _DummyDevice()
    runner._farm_synced_at = 0.0
    runner.kibo_follower_was_out = None

    state = FarmState(file=None)
    daily = BossDailyRecord(ConfigFile(cfg, 'boss_daily', folder=str(tmp_path)), now=clock[0])
    bstate = BossDailyState(ConfigFile(cfg, 'boss_daily_state', folder=str(tmp_path)), now=clock[0])
    catch_rec = KiboCatchRecord(ConfigFile(cfg, 'kibo_catch', folder=str(tmp_path)))

    monkeypatch.setattr(runner, 'boss_daily_locked_teleports', lambda: set())
    monkeypatch.setattr(runner, 'boss_daily_team_ok', lambda plane=0: True)
    monkeypatch.setattr(runner, 'kibo_farm_state', lambda: state)
    monkeypatch.setattr(BossDailyRecord, 'for_config', classmethod(lambda cls, c, folder=None, now=None: daily))
    monkeypatch.setattr(BossDailyState, 'for_config', classmethod(lambda cls, c, folder=None, now=None: bstate))
    monkeypatch.setattr(KiboCatchRecord, 'for_config', classmethod(lambda cls, c: catch_rec))
    monkeypatch.setattr(runner, 'farm_reload_spot', lambda spot: True)
    monkeypatch.setattr(runner, 'farm_goto_spot', lambda spot: True)
    monkeypatch.setattr(runner, 'special_look_now', lambda: None)
    monkeypatch.setattr(runner, 'special_after_fight', lambda: None)
    monkeypatch.setattr(runner, 'farm_marker', lambda sight: True)
    monkeypatch.setattr(runner, 'farm_shiny_found', lambda status, name, screenshot='': None)
    monkeypatch.setattr(runner, 'field_retreat', lambda: None)

    visits = []

    def fake_fight(spot, action, catch_goal, catch_record, card, reserve, max_throws):
        visits.append((spot.boss.id, action))
        clock[0] += 35.0
        queue = outcomes_by_boss.get(spot.boss.id)
        if callable(queue):
            return queue(spot, action, catch_goal, catch_record)
        return queue.pop(0) if queue else BossCatchOutcome(status='died')

    monkeypatch.setattr(runner, 'boss_daily_fight_spot', fake_fight)
    return runner, state, daily, bstate, catch_rec, visits


def test_world_boss_options_and_mro():
    bosses = world_boss_options()
    ids = [b.id for b in bosses]
    assert len(bosses) == 7
    assert 1001001 in ids  # uncatchable 巨刺凶鸟
    assert 1011002 not in ids  # phantom 幻域兽 excluded
    assert 1011003 not in ids
    # Every boss carries its JP name for JP client support
    assert all(b.jp for b in bosses)

    spots = resolve_world_boss_spots([b.name for b in bosses])
    assert {s.boss.id for s in spots} == set(ids)
    # FieldWorldGuard must precede FieldCombat so world shiny guards override FieldCombat stubs
    assert BossDaily.field_special_now is FieldWorldGuard.field_special_now
    assert hasattr(BossDaily, 'kibo_follower_away')


def test_boss_daily_shares_boss_daily_record_and_interleaves_respawns(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    outcomes = {
        1001001: [BossCatchOutcome(status='died'), BossCatchOutcome(status='died')],
        1001002: [BossCatchOutcome(status='died')],
    }
    runner, _, daily, _, _, visits = _make_runner(tmp_path, monkeypatch, outcomes, clock)
    # Pre-seed 1 clear already recorded by KiboCatch for 1001002
    daily.add(1001002, delta=1, now=clock[0])

    cleared = runner.boss_daily_sweep(
        boss_names=('WorldBoss_1001001', 'WorldBoss_1001002'),
        clears_per_boss=2,
        action='kill',
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
    )
    assert cleared == 3
    assert runner.boss_daily_all_done is True
    assert daily.count(1001001, now=clock[0]) == 2
    assert daily.count(1001002, now=clock[0]) == 2
    assert runner.config.BossDailyToday.Value == 3
    assert visits[0][0] != visits[1][0]


def test_round_one_only_hands_off_after_first_clear_of_each_boss(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    outcomes = {
        1001001: [BossCatchOutcome(status='died')],
        1001002: [BossCatchOutcome(status='died')],
    }
    runner, _, daily, _, _, visits = _make_runner(tmp_path, monkeypatch, outcomes, clock)
    cleared = runner.boss_daily_sweep(
        boss_names=('WorldBoss_1001001', 'WorldBoss_1001002'),
        clears_per_boss=BOSS_DAILY_LIMIT,
        action='kill',
        round_one_only=True,
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
    )
    assert cleared == 2
    assert runner.boss_daily_all_done is False
    assert daily.count(1001001, now=clock[0]) == 1
    assert daily.count(1001002, now=clock[0]) == 1
    assert len(visits) == 2


def test_consecutive_two_day_loss_limit_pauses_boss_for_a_week(tmp_path):
    cfg = _DummyConfig()
    day1 = _ts(2026, 12, 24)
    day2 = _ts(2026, 12, 25)
    day3 = _ts(2026, 12, 26)
    day9 = _ts(2027, 1, 1)

    st = BossDailyState(ConfigFile(cfg, 'boss_daily_state', folder=str(tmp_path)), now=day1)
    assert st.record_loss(1011004, max_losses=2, now=day1) == (1, False, '')
    assert st.skip_reason(1011004, max_losses=2, now=day1) == ''
    assert st.record_loss(1011004, max_losses=2, now=day1) == (2, True, '')
    assert 'losses 2/2' in st.skip_reason(1011004, max_losses=2, now=day1)
    st.save()

    # Next day: daily losses reset, hitting MaxLosses again triggers 7-day pause
    st2 = BossDailyState(ConfigFile(cfg, 'boss_daily_state', folder=str(tmp_path)), now=day2)
    assert st2.skip_reason(1011004, max_losses=2, now=day2) == ''
    assert st2.record_loss(1011004, max_losses=2, now=day2) == (1, False, '')
    assert st2.record_loss(1011004, max_losses=2, now=day2) == (2, True, '2027-01-01')
    assert 'paused until 2027-01-01' in st2.skip_reason(1011004, max_losses=2, now=day2)
    st2.save()

    # Still paused on day 3, automatically resumes on day 9 (2027-01-01)
    st3 = BossDailyState(ConfigFile(cfg, 'boss_daily_state', folder=str(tmp_path)), now=day3)
    assert 'paused until 2027-01-01' in st3.skip_reason(1011004, max_losses=2, now=day3)
    assert st3.skip_reason(1011004, max_losses=2, now=day9) == ''


def test_strict_unproven_only_fights_uncatchable_spiketail(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    outcomes = {1001001: [BossCatchOutcome(status='died')]}
    runner, _, daily, _, _, visits = _make_runner(tmp_path, monkeypatch, outcomes, clock, strict=True)
    cleared = runner.boss_daily_sweep(
        boss_names=('WorldBoss_1001001', 'WorldBoss_1001002', 'WorldBoss_1001004'),
        clears_per_boss=1,
        action='kill',
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
    )
    assert cleared == 1
    assert [v[0] for v in visits] == [1001001]
    assert daily.count(1001001, now=clock[0]) == 1


def test_leaves_boss_farmed_by_kibocatch_alone(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    outcomes = {1001002: [BossCatchOutcome(status='died')]}
    runner, _, _, _, _, visits = _make_runner(
        tmp_path, monkeypatch, outcomes, clock, kibo_farm_species='KiboSpecies_500185')
    cleared = runner.boss_daily_sweep(
        boss_names=('WorldBoss_1001002', 'WorldBoss_1001004'),
        clears_per_boss=1,
        action='kill',
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
    )
    assert cleared == 1
    assert [v[0] for v in visits] == [1001002]


def test_catch_then_kill_switches_to_kill_at_catch_goal_and_always_kills_spiketail(
        tmp_path, monkeypatch, lost_cards_file):
    runner = BossDaily.__new__(BossDaily)
    runner.config = _DummyConfig()
    runner.device = _DummyDevice()
    rec = KiboCatchRecord(ConfigFile(runner.config, 'kibo_catch', folder=str(tmp_path)))

    calls = []

    def farm_boss_spot(spot, *a, **kw):
        # catch() is what writes the record
        calls.append(('catch', spot.boss.id))
        rec.caught(spot.boss.pet)
        return BossCatchOutcome(status='caught')

    monkeypatch.setattr(runner, 'kibo_follower_away', lambda: calls.append('away'))
    monkeypatch.setattr(runner, 'farm_boss_spot', farm_boss_spot)
    monkeypatch.setattr(
        runner, 'field_fight',
        lambda **kw: calls.append(('kill', kw['boss'].id)) or 'win',
    )
    monkeypatch.setattr(runner, 'field_boss_result', lambda res, boss: res)

    butterfly = SimpleNamespace(boss=WorldBoss.instances[1001004], detail='WorldBoss 森彩灵蝶 (1001004)')
    spiketail = SimpleNamespace(boss=WorldBoss.instances[1001001], detail='WorldBoss 巨刺凶鸟 (1001001)')

    # Before CatchGoal (goal=2): weakens & catches butterfly
    assert runner.boss_daily_fight_spot(butterfly, 'catch_then_kill', 2, rec, 'boss', 5, 5).status == 'caught'
    assert rec.count(500185) == 1
    assert runner.boss_daily_fight_spot(butterfly, 'catch_then_kill', 2, rec, 'boss', 5, 5).status == 'caught'
    assert rec.count(500185) == 2
    # Once at CatchGoal (2/2): switches to direct kill
    assert runner.boss_daily_fight_spot(butterfly, 'catch_then_kill', 2, rec, 'boss', 5, 5).status == 'died'
    # Uncatchable 巨刺凶鸟 always kills directly even in catch_then_kill
    assert runner.boss_daily_fight_spot(spiketail, 'catch_then_kill', 2, rec, 'boss', 5, 5).status == 'died'
    # The own kibo is put away before every one of them, it fights on its own
    assert calls == ['away', ('catch', 1001004), 'away', ('catch', 1001004), 'away', ('kill', 1001004),
                     'away', ('kill', 1001001)]
    # Too many cards lost today: beaten all the same
    LostCards(lost_cards_file).add(lost_row())
    assert runner.boss_daily_fight_spot(butterfly, 'catch_then_kill', 9, rec, 'boss', 5, 5).status == 'died'
    assert calls[-1] == ('kill', 1001004)


def test_kill_mode_rejects_nearby_mob_win_without_boss_hp_bar(monkeypatch):
    runner = BossDaily.__new__(BossDaily)
    runner.config = _DummyConfig()
    runner.device = _DummyDevice()
    monkeypatch.setattr(runner, 'kibo_follower_away', lambda: None)
    monkeypatch.setattr(runner, 'field_fight', lambda **kw: 'win')
    # Simulate field_boss_result rejecting a win where the boss HP bar never appeared
    monkeypatch.setattr(runner, 'field_boss_result', lambda res, boss: 'none')

    spot = SimpleNamespace(boss=WorldBoss.instances[1001002], detail='WorldBoss 铁鬃霸主 (1001002)')
    outcome = runner.boss_daily_fight_spot(spot, 'kill', 5, None, 'boss', 5, 5)
    assert outcome.status == 'none'


def test_look_only_skips_spiketail_and_never_attacks_shiny(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    outcomes = {
        1001002: [BossCatchOutcome(status='looked')],
        1001003: [BossCatchOutcome(status='shiny', shiny_name='异色角斗蜥')],
    }
    runner, _, daily, bstate, _, visits = _make_runner(tmp_path, monkeypatch, outcomes, clock)
    cleared = runner.boss_daily_sweep(
        boss_names=('WorldBoss_1001001', 'WorldBoss_1001002', 'WorldBoss_1001003'),
        clears_per_boss=1,
        action='look_only',
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
    )
    assert cleared == 0
    assert runner.boss_daily_all_done is True
    assert set(v[0] for v in visits) == {1001002, 1001003}
    assert bstate.skip_reason(1001002, action='look_only', now=clock[0]) == 'looked'
    # Switching from look_only to kill on the same day must not keep plain bosses skipped
    assert bstate.skip_reason(1001002, action='kill', now=clock[0]) == ''
    assert bstate.skip_reason(1001003, action='kill', now=clock[0]) == 'shiny'
    assert daily.count(1001002, now=clock[0]) == 0


def test_day_rollover_mid_sweep_and_persistent_unreachable(tmp_path, monkeypatch):
    # Start 10 seconds before 04:00 UTC+8 rollover (2026-12-24 19:59:50 UTC)
    before_reset = datetime(2026, 12, 24, 19, 59, 50, tzinfo=timezone.utc).timestamp()
    clock = [before_reset]
    outcomes = {1001001: [BossCatchOutcome(status='died')]}
    runner, _, _, bstate, _, _ = _make_runner(tmp_path, monkeypatch, outcomes, clock)
    # Fight advances clock by +35s across 04:00 reset -> must not mark the fresh day all done
    cleared = runner.boss_daily_sweep(
        boss_names=('WorldBoss_1001001',),
        clears_per_boss=1,
        action='kill',
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
    )
    assert cleared == 1
    assert runner.boss_daily_all_done is False

    # Unreachable counts persist across sweeps in BossDailyState
    day = _ts(2026, 12, 25)
    assert bstate.record_unreachable(1001005, now=day) == 1
    bstate.save()
    reloaded = BossDailyState(bstate.file, now=day)
    assert reloaded.record_unreachable(1001005, now=day) == 2


def test_unresolved_world_gate_skips_immediately_and_continues_round_two(tmp_path, monkeypatch):
    day = _ts(2026, 12, 25)
    clock = [day]
    runner, _, daily, bstate, _, visits = _make_runner(tmp_path, monkeypatch, {}, clock)
    daily.add(1001002, delta=1, now=day)
    monkeypatch.setattr(runner, 'farm_goto_spot', lambda spot: spot.boss.id != 1001001)
    monkeypatch.setattr(
        runner, 'nav_gate_at',
        lambda plane, pos: SimpleNamespace(id=1800017) if abs(pos[0] - 207.2) < 5 else None,
    )
    cleared = runner.boss_daily_sweep(
        boss_names=('WorldBoss_1001001', 'WorldBoss_1001002'),
        clears_per_boss=2,
        action='kill',
        round_one_only=True,
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
    )
    assert cleared == 1
    assert bstate.skip_reason(1001001, now=clock[0]) == 'world_gate:1800017'
    assert [v[0] for v in visits] == [1001002]


def _sweep(runner, clock, bosses, **kwargs):
    kwargs = {'clears_per_boss': 1, 'action': 'kill', **kwargs}
    return runner.boss_daily_sweep(
        boss_names=bosses,
        now_fn=lambda: clock[0],
        sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec),
        **kwargs)


def test_star_links_that_catch_nothing_end_for_the_day_without_a_week_of_pause(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    outcomes = {1001004: [BossCatchOutcome(status='missed') for _ in range(9)]}
    runner, state, _, bstate, _, visits = _make_runner(tmp_path, monkeypatch, outcomes, clock)
    # The day before ended the same way
    bstate.last_max_loss_day[1001004] = '2026-12-24'
    for _ in range(6):
        _sweep(runner, clock, ('WorldBoss_1001004',), action='catch_then_kill', max_losses=2)
        clock[0] += 400
    assert len(visits) == 2
    assert runner.boss_daily_all_done is True
    assert bstate.skip_reason(1001004, max_losses=2, now=clock[0]) == 'losses 2/2 today'
    assert not bstate.paused_until


def test_a_special_one_at_the_place_of_a_boss_costs_nothing(tmp_path, monkeypatch):
    """No way leads there (SpecialWatch.goto): two such ways closed the boss for the day, with its clears"""
    clock = [_ts(2026, 12, 25)]
    runner, state, daily, bstate, _, visits = _make_runner(tmp_path, monkeypatch, {}, clock)
    special, walks = [False], []

    def walk(spot):
        # Seen on the first way
        special[0] = True
        return walks.append(spot.boss.id)

    monkeypatch.setattr(runner, 'special_elite_at', lambda plane, position: special[0])
    monkeypatch.setattr(runner, 'farm_goto_spot', walk)
    for _ in range(4):
        _sweep(runner, clock, ('WorldBoss_1001002',))
        clock[0] += LEFT_SECONDS
    assert walks == [1001002] and not bstate.unreachable and not bstate.skip_reason(1001002, now=clock[0])
    # Caught by special_go_back() or the player
    special[0] = False
    monkeypatch.setattr(runner, 'farm_goto_spot', lambda spot: True)
    _sweep(runner, clock, ('WorldBoss_1001002',))
    assert [boss for boss, _ in visits] == [1001002] and daily.count(1001002, now=clock[0]) == 1


def test_a_way_that_fails_is_counted_over_the_runs_of_the_day(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    runner, state, _, _, _, visits = _make_runner(tmp_path, monkeypatch, {}, clock)
    walks = []
    monkeypatch.setattr(runner, 'farm_goto_spot', lambda spot: walks.append(spot.boss.id) and False)
    monkeypatch.setattr(runner, 'nav_gate_at', lambda plane, position: None)
    for _ in range(6):
        # One boss left: the run ends before the second try, which is due only after WALK_RETRY
        _sweep(runner, clock, ('WorldBoss_1001002',))
        clock[0] += 400
    assert walks == [1001002, 1001002]
    assert runner.boss_daily_all_done is True
    assert visits == []


def _look_runner(monkeypatch, names):
    from tasks.combat import boss_daily
    runner = BossDaily.__new__(BossDaily)
    runner.config = _DummyConfig()
    runner.device = _DummyDevice()
    done = []
    reads = iter(names)
    monkeypatch.setattr(boss_daily, 'boss_bar', lambda image: 1.)
    monkeypatch.setattr(boss_daily, 'boss_name_ocr', lambda image: next(reads, names[-1]))
    monkeypatch.setattr(boss_daily, 'LOOK_NAME_SECONDS', 0.)
    monkeypatch.setattr(boss_daily, 'mask_and_save_boss_screenshot', lambda image: '')
    monkeypatch.setattr(runner, 'kibo_follower_away', lambda: done.append('away'))
    monkeypatch.setattr(runner, 'control_release', lambda: None)
    monkeypatch.setattr(runner, 'field_retreat', lambda: done.append('retreat'))
    monkeypatch.setattr(runner, 'farm_shiny_found', lambda status, name, screenshot='': done.append(name))
    spot = SimpleNamespace(boss=WorldBoss.instances[1001004], detail='WorldBoss 森彩灵蝶 (1001004)')
    return runner.boss_daily_fight_spot(spot, 'look_only', 5, None, 'boss', 5, 5).status, done


def test_look_only_is_done_for_the_day_only_with_the_name_read(monkeypatch):
    assert _look_runner(monkeypatch, ['', '森彩灵蝶', '森彩灵蝶']) == ('looked', ['away', 'retreat'])
    # Not read, or read once: a special one may stand there
    assert _look_runner(monkeypatch, ['']) == ('none', ['away', 'retreat'])
    assert _look_runner(monkeypatch, ['森彩灵蝶', '']) == ('none', ['away', 'retreat'])
    # Special on the second look
    assert _look_runner(monkeypatch, ['', '异色森彩灵蝶']) == ('shiny', ['away', '异色森彩灵蝶', 'retreat'])


def test_not_healed_as_long_as_the_hp_bar_is_away(monkeypatch):
    runner = BossDaily.__new__(BossDaily)
    runner.device = _DummyDevice()
    node = SimpleNamespace(kind='star_node', position=(0., 0.), landing=(0., 0.), cn='星脉节点', arrival_plane=100000)
    monkeypatch.setattr(runner, 'world_teleports', lambda plane: [node])
    monkeypatch.setattr(runner, 'teleport', lambda node: True)
    monkeypatch.setattr(runner, 'map_init', lambda plane, position: None)
    monkeypatch.setattr(runner, 'goto', lambda waypoint: None)
    monkeypatch.setattr(runner, 'ensure_on_foot', lambda: None)
    monkeypatch.setattr(runner, 'loop', lambda timeout: iter(range(5)))
    looks, now = [], [None]

    def is_hp_bar():
        now[0] = looks.pop(0)
        return now[0] is not None

    monkeypatch.setattr(runner, 'is_hp_bar', is_hp_bar)
    monkeypatch.setattr(runner, 'hp_ratio', lambda: now[0])
    looks[:] = [None, None, .3, .5, .9]
    assert runner.boss_daily_heal_at_star_node(100000) is True
    assert now[0] == .9
    looks[:] = [None] * 5
    assert runner.boss_daily_heal_at_star_node(100000) is False


def _panel_reads(runner, monkeypatch, reads):
    """The way to a boss opens the big map, the panels there show these numbers, by boss"""
    monkeypatch.setattr(runner, 'boss_count_look', lambda boss, prior=None: reads[boss.id].pop(0))
    monkeypatch.setattr(runner, 'bigmap_reopen', lambda plane: True)
    for name in ('ui_goto_main', 'bigmap_detail_close', '_map_clicks_forget', 'bigmap_view_at'):
        monkeypatch.setattr(runner, name, lambda *args: None)
    monkeypatch.setattr(runner, 'farm_goto_spot', lambda spot: runner.bigmap_on_teleport(spot.teleport) is not False)


@pytest.mark.parametrize('round_one_only', [False, True])
@pytest.mark.parametrize('read, clears, fights', [
    (5, 1, 1), (None, 1, 1),
    # Beaten by hand before: those clears are among the ones the player wants
    (4, 1, 0), (4, 2, 1), (2, 5, 2), (0, 5, 0),
])
def test_clears_by_hand_count_by_the_panel(tmp_path, monkeypatch, read, clears, fights, round_one_only):
    clock = [_ts(2026, 12, 25)]
    runner, _, daily, _, _, visits = _make_runner(tmp_path, monkeypatch, {}, clock)
    reads = {1001001: [read]}
    _panel_reads(runner, monkeypatch, reads)
    assert _sweep(runner, clock, ('WorldBoss_1001001',), clears_per_boss=clears,
                  round_one_only=round_one_only) == fights
    assert len(visits) == fights and not reads[1001001]
    assert runner.boss_daily_all_done is True
    assert daily.count(1001001, now=clock[0]) == max(clears, BOSS_DAILY_LIMIT - (5 if read is None else read))


def test_round_one_is_over_for_a_boss_beaten_by_hand(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    runner, _, daily, _, _, visits = _make_runner(tmp_path, monkeypatch, {}, clock)
    _panel_reads(runner, monkeypatch, {1001001: [4], 1001002: [5]})
    bosses = ('WorldBoss_1001001', 'WorldBoss_1001002')
    assert _sweep(runner, clock, bosses, clears_per_boss=3, round_one_only=True) == 1
    assert [v[0] for v in visits] == [1001002] and runner.boss_daily_all_done is False
    assert daily.count(1001001, now=clock[0]) == daily.count(1001002, now=clock[0]) == 1


def test_the_game_is_asked_again_after_nobody_was_there(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    runner, _, _, _, _, visits = _make_runner(
        tmp_path, monkeypatch, {1001001: [BossCatchOutcome(status='none')]}, clock)
    reads = {1001001: [5, 0]}
    _panel_reads(runner, monkeypatch, reads)
    assert _sweep(runner, clock, ('WorldBoss_1001001',)) == 0
    assert len(visits) == 1 and not reads[1001001]
    assert runner.boss_daily_all_done is True


def test_an_absent_boss_does_not_hold_up_round_two(tmp_path, monkeypatch):
    clock = [_ts(2026, 12, 25)]
    absent = [BossCatchOutcome(status='none') for _ in range(9)]
    runner, state, daily, _, _, visits = _make_runner(tmp_path, monkeypatch, {1001001: absent}, clock)
    bosses = ('WorldBoss_1001001', 'WorldBoss_1001002')
    # Round 1: looked for twice, then the turn goes on to the other tasks, not to sleep until its next look
    assert _sweep(runner, clock, bosses, clears_per_boss=2, round_one_only=True) == 1
    assert [v[0] for v in visits].count(1001001) == 2
    assert runner.boss_daily_next is None and runner.boss_daily_all_done is False
    # The next turn: still no clear of it, and the other one gets its second
    assert _sweep(runner, clock, bosses, clears_per_boss=2, round_one_only=True) == 1
    assert daily.count(1001002, now=clock[0]) == 2
    # Now it is the only one left, and waited for
    assert runner.boss_daily_next == pytest.approx(state.ready['boss:1001001'], abs=1)
    assert [v[0] for v in visits].count(1001001) == 2


@pytest.mark.parametrize('second, paused', [(True, '2027-01-01'), (False, '')])
def test_only_lost_fights_pause_for_a_week(tmp_path, second, paused):
    cfg = _DummyConfig()
    file = ConfigFile(cfg, 'boss_daily_state', folder=str(tmp_path))
    for now, expected in ((_ts(2026, 12, 24), ''), (_ts(2026, 12, 25), paused)):
        assert BossDailyState(file, now=now).record_loss(1001004, now=now) == (1, False, '')
        state = BossDailyState(file, now=now)
        state.record_loss(1001004, now=now)
        # The count is kept between two runs of a day
        state.save()
        state = BossDailyState(file, now=now)
        # A retreat and a missed star-link end the day as two retreats do
        assert state.record_loss(1001004, now=now, beaten=second) == (2, True, expected)
        assert state.skip_reason(1001004, now=now)
        state.save()


@pytest.mark.parametrize('kind, in_main, looks', [
    ('boss', True, ['away', 'walk']), ('fight', True, ['walk']),
    # The big map is still open after a teleport that failed: nothing there is the button of the kibo
    ('boss', False, ['walk']),
])
def test_the_own_kibo_is_put_away_before_the_walk_to_a_boss(monkeypatch, kind, in_main, looks):
    runner = BossDaily.__new__(BossDaily)
    calls = []
    monkeypatch.setattr(runner, 'farm_is_at_spot', lambda spot: False)
    monkeypatch.setattr(runner, 'is_in_main', lambda: in_main)
    monkeypatch.setattr(runner, 'kibo_follower_away', lambda: calls.append('away'))
    monkeypatch.setattr(runner, 'kibo_goto', lambda *args, **kwargs: calls.append('walk') or True)
    boss = WorldBoss.instances[1001004]
    spot = SimpleNamespace(kind=kind, boss=boss, plane=boss.plane_id, position=boss.position[:2], detail='',
                           target=None)
    assert runner.farm_goto_spot(spot) is True
    assert calls == looks
    # The kibo farm walks the same way
    assert BossDaily.farm_goto_spot is KiboCatch.farm_goto_spot


def _away_from_the_reset():
    """The present, but not just before 04:00: the clock of a test runs on, a new game day has all bosses again"""
    now = time.time()
    return now if server_day(now) == server_day(now + 4 * 3600) else now - 4 * 3600


def _run_task(runner, monkeypatch, clock, bosses, **settings):
    """run() of the task on the clock of the test"""
    runner.config.BossDaily = SimpleNamespace(**{
        'Bosses': bosses, 'ClearsPerBoss': 1, 'Action': 'kill', 'CatchGoal': 5, 'CatchCard': 'boss', 'CardReserve': 5,
        'MaxThrows': 5, 'MaxLosses': 2, 'TimeLimit': 30, **settings})
    if 'boss_daily_sweep' not in vars(runner):
        sweep = runner.boss_daily_sweep
        monkeypatch.setattr(runner, 'ui_goto_main', lambda: None)
        monkeypatch.setattr(boss_daily, 'quests_call', lambda config: None)
        monkeypatch.setattr(runner, 'boss_daily_sweep', lambda **kwargs: sweep(
            now_fn=lambda: clock[0], sleep_fn=lambda sec: clock.__setitem__(0, clock[0] + sec), **kwargs))
    runner.config.delays.clear()
    runner.run()
    # {'target': now}: due again at once, {'server_update': True}: done for today
    return runner.config.delays[-1]


@pytest.mark.parametrize('settings, status, before, runs', [
    # The first clear, then the turn goes to the other tasks, then the four others
    ({'ClearsPerBoss': 5}, 'died', 0, [1, 4]),
    ({'ClearsPerBoss': 5}, 'died', 1, [4]),
    ({'ClearsPerBoss': 5, 'Action': 'look_only'}, 'looked', 0, [1]),
    ({'ClearsPerBoss': 5, 'Action': 'look_only'}, 'looked', 1, [1]),
    ({'Action': 'look_only'}, 'looked', 1, [1]),
])
def test_a_locked_boss_does_not_end_the_others(tmp_path, monkeypatch, settings, status, before, runs):
    # 森彩灵蝶 behind a region that is not open: run() counts it, without a clear for ever, the sweep has no way to it
    clock = [_away_from_the_reset()]
    runner, _, daily, _, _, visits = _make_runner(
        tmp_path, monkeypatch, {1001002: [BossCatchOutcome(status=status) for _ in range(9)]}, clock)
    region = WorldBoss.instances[1001004].region_id
    locked = {t.id for t in Teleport.instances.values() if t.region_id == region}
    monkeypatch.setattr(runner, 'boss_daily_locked_teleports', lambda: locked)
    daily.add(1001002, delta=before, now=clock[0])
    for i, count in enumerate(runs):
        visits.clear()
        delay = _run_task(runner, monkeypatch, clock, ('WorldBoss_1001004', 'WorldBoss_1001002'), **settings)
        assert [v[0] for v in visits] == [1001002] * count
        assert list(delay) == (['target'] if i < len(runs) - 1 else ['server_update'])


def test_a_run_that_went_nowhere_is_not_due_at_once(tmp_path, monkeypatch):
    clock = [_away_from_the_reset()]
    runner, _, _, _, _, visits = _make_runner(tmp_path, monkeypatch, {}, clock)
    monkeypatch.setattr(runner, '_farm_select', lambda *args: (None, 0.))
    assert _run_task(runner, monkeypatch, clock, ('WorldBoss_1001002',)) == {'minute': 30, 'server_update': True}
    assert not visits


@pytest.mark.parametrize('action, status, by_hand, visited', [
    ('kill', 'died', 1, 0),
    # Only looked at: how often it is to be beaten says nothing, but after the fifth it does not come back
    ('look_only', 'looked', 1, 1), ('look_only', 'looked', BOSS_DAILY_LIMIT, 0),
])
def test_look_only_goes_to_a_boss_beaten_by_hand(tmp_path, monkeypatch, action, status, by_hand, visited):
    clock = [_away_from_the_reset()]
    runner, _, daily, _, _, visits = _make_runner(
        tmp_path, monkeypatch, {1001002: [BossCatchOutcome(status=status)]}, clock)
    daily.add(1001002, delta=by_hand, now=clock[0])
    delay = _run_task(runner, monkeypatch, clock, ('WorldBoss_1001002',), Action=action)
    assert len(visits) == visited
    assert delay == {'server_update': True}
