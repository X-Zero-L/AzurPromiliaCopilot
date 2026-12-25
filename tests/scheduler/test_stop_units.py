"""
A stop of the scheduler ends the ordinary tasks that take long after the unit they are at, module/turns.py BY_UNITS:
a duel, a fight, a lesson, a visit, a shop. Run by the scheduler with their own loops, only the unit is faked.
"""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from alasio.base.timer import getnow

from module.config.config import Config
from module.exception import GameStuckError
from module.turns import BY_UNITS, OPEN_ENDED, Turn
from tests.scheduler.test_graceful_stop import Work, project, schedule  # noqa: F401
from tests.sim import SimDevice

NOTHING = ('ui_ensure', 'ui_goto', 'ui_goto_main', 'combat_leftover', 'combat_call_quests')


def task(cls, name, nothing=()):
    """The task with the steps that only change pages left out"""
    main = cls(Config('template', task=name), device=SimDevice())
    main.device.screenshot = main.device.stuck_record_clear = lambda: None
    for step in (*NOTHING, *nothing):
        setattr(main, step, lambda *args, **kwargs: None)
    return main


def counters(main, *names):
    """Counters of the day, a template config has no server time for them"""
    for name in names:
        main.config.__dict__[name] = SimpleNamespace(Value=0, update=lambda: None, add=lambda *args: None)


def unit(work, result=None):
    def run(*args, **kwargs):
        work()
        return result
    return run


def duel(work, monkeypatch):
    from tasks.kiboduel.kiboduel import DuelRecord, KiboDuel
    main = task(KiboDuel, 'KiboDuel', ('track_end', 'duel_joined', 'duel_map_leave', 'duel_exit'))
    record = SimpleNamespace(lessons=True, reached=lambda stage: None, lost=lambda *args: None, won=lambda stage: None,
                             deck=lambda power: None, parked=lambda stage: False)
    monkeypatch.setattr(DuelRecord, 'for_config', classmethod(lambda cls, config: record))
    main.config.KiboDuel.Challenge = True
    stage = SimpleNamespace(id=1, area=1, tier=1, cn='', difficulty=1, recommend_level=1)
    main.duel_leftover = lambda: False
    main.duel_map_open = main.duel_map_panel_close = main.duel_start = main.duel_retry = lambda: True
    main.duel_reach = lambda *args: True
    main.duel_pick = lambda record, skip: (stage, None, [])
    main.duel_need = lambda: 3
    main.duel_deck = (1,)
    counters(main, 'DailyActivity')
    main.record = record
    return main


def duel_challenge(work, monkeypatch):
    main = duel(work, monkeypatch)
    main.duel_play = unit(work, 'victory')
    return main


def duel_again(work, monkeypatch):
    """Lost: the same duel again right away"""
    main = duel(work, monkeypatch)
    main.duel_play = unit(work, 'defeat')
    return main


def duel_forfeit(work, monkeypatch):
    main = duel(work, monkeypatch)
    main.config.KiboDuel.Challenge = False
    main.duel_once = unit(work, True)
    return main


def duel_lesson(work, monkeypatch):
    main = duel(work, monkeypatch)
    main.duel_challenges = main.duel_need = lambda: 0
    main.record.lessons = False
    main.record.lesson_next = lambda names: names[0]
    main.record.lesson_start = lambda name: None
    main.record.lesson_tries = {'lesson': 1}
    main.lesson_tab = lambda: True
    main.lesson_read = lambda: [SimpleNamespace(name='lesson')]
    main.appear = lambda *args, **kwargs: True
    main.duel_lesson_leave = lambda result: None
    main.duel_play = unit(work, 'victory')
    return main


def abyss(work, monkeypatch):
    from tasks.abyss.abyss import Abyss
    main = task(Abyss, 'Abyss', ('abyss_boxes_claim', 'abyss_stage_record', 'abyss_rewards_claim',
                                 'abyss_end_outdoors'))
    main.is_in_main = lambda: False
    main.abyss_tries_left = lambda: 3
    main.abyss_modes_to_run = lambda: Abyss.abyss_modes_to_run(main)[:2]
    main.abyss_mode_enter = lambda mode: True
    return main


def abyss_stage(work, monkeypatch):
    from tasks.abyss.abyss import AbyssCard
    main = abyss(work, monkeypatch)
    main.abyss_cards_all = lambda mode: {i: AbyssCard(index=i, label=(0, 0, 0, 0), locked=False, stars=0)
                                         for i in range(1, 8)}
    main.abyss_stars = lambda: 0
    main.abyss_stage_waits = lambda stage: False
    main.abyss_stage_run = unit(work, True)
    return main


def abyss_mode(work, monkeypatch):
    main = abyss(work, monkeypatch)
    main.abyss_mode_run = unit(work, {'entered': True, 'cleared_last': True})
    return main


def training(work, monkeypatch):
    from tasks.training.training import Training, lessons_of
    main = task(Training, 'Training', ('training_state_load', 'training_tab_set', 'training_chest', 'training_done'))
    lessons = lessons_of(1)
    main.training_open = lambda group: lessons if group == 1 else []
    main.training_battle_scan = lambda wanted: (dict.fromkeys(wanted, False), False)
    main.training_cards = lambda group: dict.fromkeys(lessons, SimpleNamespace(cleared=False))
    main.training_play = unit(work)
    return main


def dungeon(work, monkeypatch):
    from tasks.dungeon import dungeon as module
    from tasks.dungeon.keywords import DailyDungeon
    monkeypatch.setattr(module, 'grow_wanted', lambda *args: False)
    main = task(module.Dungeon, 'Dungeon', ('dungeon_weekly_sync', 'dungeon_claimed_add', 'dungeon_tier_result',
                                            'potion_run', 'dungeon_double_drop_run'))
    main.stage = DailyDungeon.all()[0]
    main.config.Dungeon.Stage = main.stage.name
    main.event_stage_run = lambda reserve: 0
    main.dungeon_is_auto = lambda: False
    main.dungeon_weekly_reserve = lambda: 0
    main.dungeon_weekly_plan = lambda dungeon: []
    main.dungeon_main_quest_need = lambda: 0
    main.__dict__['dungeon_tiers'] = SimpleNamespace(fights_left=lambda key: True)
    main.dungeon_prepare = lambda *args: (main.stage, 1, 30)
    main.dungeon_potion_left = lambda: True
    main.stamina_get = lambda: 200
    main.combat_claimed, main.combat_defeated = 1, False
    main.combat = unit(work, 1)
    counters(main, 'DungeonRunsToday', 'DungeonLossesToday')
    return main


def dungeon_weekly(work, monkeypatch):
    main = dungeon(work, monkeypatch)
    main.dungeon_weekly_plan = lambda dungeon: [(main.stage, 1), (main.stage, 1)]
    main.dungeon_weekly_run = unit(work, (1, True))
    main.combat = lambda **kwargs: pytest.fail('the configured stage after the stop')
    return main


def dungeon_event(work, monkeypatch):
    from tasks.dungeon.dungeon import Dungeon
    main = dungeon(work, monkeypatch)
    main.config.Dungeon.ActiveSlot = 0
    main.event_stage_run = lambda reserve: Dungeon.event_stage_run(main, reserve)
    main.event_stage_open = lambda every: SimpleNamespace(cn='', id=1)
    main.event_stage_enter = lambda event: True
    main.event_read_bonus = lambda: 1
    main.event_read_left = main.event_road_claim = main.event_shop_call = lambda *args: None
    main.event_stage_record = lambda event, bonus: None
    main.event_stage_pick = lambda event: (None, 0)
    main.event_stage_fight = unit(work)
    main.combat = lambda **kwargs: pytest.fail('the configured stage after the stop')
    return main


def tiers():
    return SimpleNamespace(cap=lambda key: None, climb_left=lambda *args: True, fights_left=lambda key: True,
                           mark=lambda *args: None, result=lambda *args: None)


def crisis(work, monkeypatch):
    from tasks.crisis import crisis as module
    monkeypatch.setattr(module, 'TierMemory', lambda config: tiers())
    monkeypatch.setattr(module.StageRoute, 'unproven', lambda *args: False)
    main = task(module.Crisis, 'Crisis')
    main.config.Crisis.Stage, main.config.Crisis.KeyUse, main.config.Crisis.DailyRuns = 'auto', 'fixed', 3
    main.config.Crisis.LowerFirstClears = False
    main.crisis_top = lambda: 3
    main.ticket_get = lambda currency: 0 if currency == 412 else 5
    main.crisis_tier_set = lambda tier: True
    stage = next(s for s in module.CrisisStage.all() if s.kind == 'regular')
    main.crisis_rows = lambda tier: {stage: True}
    main.crisis_fight = unit(work, True)
    counters(main, 'CrisisRunsToday')
    return main


def crisis_surprise(work, monkeypatch):
    main = crisis(work, monkeypatch)
    from tasks.crisis.crisis import CrisisStage
    stage = next(s for s in CrisisStage.all() if s.kind == 'surprise')
    main.crisis_rows = lambda tier: {stage: False}
    main.ticket_get = lambda currency: 2
    return main


def weekly(work, monkeypatch):
    """Lost: the same boss again a difficulty lower"""
    from tasks.weekly import weekly as module
    monkeypatch.setattr(module, 'TierMemory', lambda config: tiers())
    main = task(module.Weekly, 'Weekly')
    main.weekly_remain_get = lambda: 3
    main.weekly_boss_choose = lambda: SimpleNamespace(id=1, cn='')
    main.weekly_boss_set = lambda boss: True
    main.weekly_difficulty_set = lambda memory, key: 1
    main.weekly_get_cost = lambda boss, difficulty: 60
    main.weekly_climb = lambda *args: False
    main.combat_defeated = True
    main.combat = unit(work, 0)
    return main


def main_quest(work, monkeypatch):
    from tasks.dungeon import main_quest_clear as module
    stages = [SimpleNamespace(code=f'1-{i}', stars=(1, 2, 3)) for i in range(1, 5)]
    monkeypatch.setattr(module, 'plan_stages', lambda *args, **kwargs: stages)
    main = task(module.MainQuestClear, 'MainQuestClear', ('team_active_set',))
    main.main_quest_team_level = lambda: 60
    main.main_quest_waits = set
    main.main_quest_card = lambda stage: SimpleNamespace(locked=False, stars=0)
    main.main_quest_all_done = lambda: False
    main.main_quest_fight = unit(work, 3)
    return main


def trial(work, monkeypatch):
    from tasks.trial import trial as module
    monkeypatch.setattr(module, 'trial_quests', lambda: [SimpleNamespace(level=1, cn='')] * 4)
    main = task(module.WorldTrial, 'WorldTrial', ('map_level_restore',))
    main.config.WorldTrial.Done = 0
    main.player_level_get = lambda: 60
    main.track_hold = nullcontext
    main.trial_play = unit(work, 'won')
    return main


def skill(work, monkeypatch):
    from tasks.kibo_skill import skill as module
    progress = SimpleNamespace(species='a', read=True, casts=0, tier=3, cast=lambda count: None)
    record = SimpleNamespace(spent=lambda day: 0, spend=lambda *args: None, save=lambda: None,
                             get=lambda species: progress, set=lambda progress: None)
    monkeypatch.setattr(module.SkillRecord, 'for_config', lambda name: record)
    monkeypatch.setattr(module, 'choose', lambda *args: [progress])
    monkeypatch.setattr(module, 'goals', lambda targets: {'a': 5})
    main = task(module.KiboSkill, 'KiboSkill', ('skill_stage_leave', 'codex_claim', 'skill_team_restore'))
    for step in ('skill_team_open', 'skill_team_members', 'team_confirm', 'team_squad_activate', 'skill_kibo_set',
                 'combat_reopen', 'combat_ready_wait', 'combat_prepare', 'skill_on_field'):
        setattr(main, step, lambda *args: True)
    main.skill_kibo_scan = lambda: {'a': 1}
    main.is_combat_ready = lambda: False
    main.skill_cast = unit(work, True)
    return main


def grow(work, monkeypatch):
    from tasks.grow import grow as module
    main = task(module.Grow, 'Grow')
    main.recorded = []
    monkeypatch.setattr(module, 'grow_record', lambda config, short, **kwargs: main.recorded.append(short))
    for option in ('DailyQuest', 'TeamLevel', 'TeamGear', 'TeamSoul', 'TeamStar', 'TeamKibo', 'QueueKibo'):
        setattr(main.config.Grow, option, True)
    main.grow_quests_done = main.team_stats = dict
    main.player_level_get = lambda: 60
    main.grow_team = main.grow_team_gear = main.grow_team_soul = main.grow_team_star = unit(work, False)
    main.grow_team_kibo = main.grow_queue_kibo = unit(work, False)
    main.grow_daily_hero = main.grow_daily_soul = main.grow_daily_kibo = unit(work, False)
    return main


def affinity(work, monkeypatch):
    from tasks.affinity import affinity as module
    heroes = [hero.cn for hero in module.AffinityHero.instances.values()][:4]
    record = SimpleNamespace(full='', day='today', heroes={}, stock={}, given=0, full_due=lambda: True, states=dict,
                             day_left=lambda: 5, save=lambda: None)
    monkeypatch.setattr(module, 'AffinityRecord', lambda config: record)
    monkeypatch.setattr(module, 'plan_gifts', lambda *args: {})
    monkeypatch.setattr(module, 'find_roster_ys', lambda image: range(len(heroes)))
    monkeypatch.setattr(module, 'ROSTER_LIST', SimpleNamespace(drag_to_start=lambda main: None,
                                                               drag=lambda main: False))
    main = task(module.Affinity, 'Affinity', ('affinity_leave_combat', 'character_enter'))
    main.device.image = None
    main.config.Affinity.Buy = False
    main.roster_team_rows = lambda: [0]
    main.character_detail_at = lambda y: (60, None, heroes[y], None, None)
    main.affinity_visit = unit(work, {})
    main.record = record
    return main


def explore(work, monkeypatch):
    from tasks.explore.explore import Explore
    main = task(Explore, 'Explore', ('world_teleports_save',))
    main.config.Explore.Planes = ('新芽山谷', '弗利斯城邦')
    main.world_teleports_load = dict
    main.bigmap_plane_set = lambda plane: True
    main.teleport_locked, main.explore_unknown = set(), set()
    main.explore_plane = unit(work, {})
    return main


def shop(work, monkeypatch):
    from tasks.shop.shop import Shop
    main = task(Shop, 'Shop')
    for group in ('ShopCrisis', 'ShopDusk', 'ShopStarTrack', 'ShopShiny', 'ShopEvent'):
        getattr(main.config, group).Enable = True
    main.config.ShopStarTrack.ReturnGoods = ''
    counters(main, 'ShopTickets')
    main.mall_trade = main.shiny_trade = main.event_shop_trade = unit(work, [])
    return main


def home(work, monkeypatch):
    from tasks.home.home import Home
    main = task(Home, 'Home', ('loop_begin', 'loop_end', 'home_state', 'home_needs_save', 'expand'))
    for group in ('HomeCollect', 'HomeFeed', 'HomeLabour', 'HomeRanch', 'HomeFarm', 'HomeTech', 'HomeForge',
                  'HomeOrder'):
        getattr(main.config, group).Enable = False
    main.config.HomeBuild.Enable = main.config.HomeFruitTree.Enable = True
    main.config.HomeTotem.Buy = main.config.Home.SellBoosted = main.config.Home.SellSurplus = False
    main.config.HomeTotem.Day = ''
    main.construct = lambda: 0
    main.construct_make, main.construct_reserve = {}, {}
    main.loop_leads = lambda: False
    main.build = main.totem_scene = main.fruit_trees = unit(work, 0)
    return main


TASKS = [
    ('KiboDuel', duel_challenge), ('KiboDuel', duel_again), ('KiboDuel', duel_forfeit), ('KiboDuel', duel_lesson),
    ('Abyss', abyss_stage), ('Abyss', abyss_mode), ('Training', training),
    ('Dungeon', dungeon), ('Dungeon', dungeon_weekly), ('Dungeon', dungeon_event),
    ('Crisis', crisis), ('Crisis', crisis_surprise), ('Weekly', weekly), ('MainQuestClear', main_quest),
    ('WorldTrial', trial), ('KiboSkill', skill), ('Grow', grow), ('Affinity', affinity),
    ('Explore', explore), ('Shop', shop), ('Home', home)]


def test_every_task_is_here():
    assert {name for name, _ in TASKS} == set(BY_UNITS)
    assert not set(BY_UNITS) & set(OPEN_ENDED)


@pytest.mark.parametrize('name, build', TASKS, ids=[build.__name__ for _, build in TASKS])
class TestUnits:
    def test_stop(self, name, build, stopping, logs, monkeypatch):
        work = Work(stopping)
        main = build(work, monkeypatch)
        scheduler, next_run = schedule(name, main, monkeypatch)
        assert scheduler._run_task(name) is True
        assert work.pieces == 1, 'the unit it was at, no other one'
        assert next_run[name] <= getnow(), 'still due'
        assert [line for line in logs if line.startswith(f'{name} ends here: a stop was requested')], logs
        assert scheduler.config.turn is None
        # Nothing is noted as done that was left out
        assert not getattr(main, 'recorded', None)
        assert name != 'Affinity' or not main.record.full
        assert name != 'Home' or not main.config.HomeTotem.Day

    def test_no_stop(self, name, build, stopping, logs, monkeypatch):
        """The same run without a stop goes on: the fakes above do not end it"""
        class Second(Work):
            def __call__(self, *args, **kwargs):
                super().__call__(*args, **kwargs)
                if self.pieces == 2:
                    raise KeyboardInterrupt

        work = Second(stopping, stop_at=None)
        scheduler, _ = schedule(name, build(work, monkeypatch), monkeypatch)
        with pytest.raises(KeyboardInterrupt):
            scheduler._run_task(name)
        assert work.pieces == 2 and logs == []


@pytest.mark.parametrize('name', ['Dungeon', None])
def test_fight_is_not_repeated(stopping, name):
    """再次挑战 on the result page. In a task that is not told (None) the runs wanted are done"""
    from tasks.combat.combat import Combat
    main = task(Combat, 'Dungeon')
    main.config.turn = Turn(name) if name else None
    main.combat_cost, main.combat_limit, main.combat_done, main.combat_reserve = 30, 3, 1, 0
    main.combat_claim, main.combat_resource = True, 200
    assert main._combat_can_again()
    stopping.set()
    assert main._combat_can_again() == (name is None)


@pytest.mark.parametrize('queue', [False, True])
def test_kibo_of_grow(stopping, monkeypatch, tmp_path, queue):
    """Feeding one takes minutes. The level it got is kept"""
    from tasks.grow.grow import Grow
    main = task(Grow, 'Grow', ('character_enter', 'kibo_team_enter', 'kibo_leave'))
    main.config.turn = Turn('Grow')
    fed = []

    def feed(plan, what):
        stopping.set()
        fed.append(what)
        return 10, 40

    main.kibo_feed = feed
    main.roster_team_rows = lambda: [0, 1]
    main.member_kibo = lambda row: 10
    main.kibo_queue_enter = lambda row: True
    main.config.Grow.TargetLevel = 40
    if queue:
        from module.config.config_file import ConfigFile
        file = ConfigFile(main.config, 'team')
        file.save({'kibo_targets': [{'kibo': name, 'level': 10, 'current_level': 40} for name in 'ab']})
        assert main.grow_queue_kibo(60)
        assert [row['level'] for row in file.load()['kibo_targets']] == [40, 10]
    else:
        monkeypatch.setattr('tasks.grow.grow.content_level', lambda *args: 40, raising=False)
        monkeypatch.setattr('tasks.grow.grow.team_target', lambda *args, **kwargs: 40)
        assert main.grow_team_kibo(60)
    assert len(fed) == 1


@pytest.mark.parametrize('end, opened', [('done', False), ('stop', True), ('error', False)])
def test_event_wins_left_out(stopping, monkeypatch, end, opened):
    """
    The wins of the day after the bonus claims. The event is opened again today only after a stop: an error there
    would come back in every run before the commissions
    """
    from tasks.dungeon.dungeon import Dungeon
    from tasks.event import stage
    main = dungeon_event(Work(stopping, stop_at=None), monkeypatch)
    main.config.turn = Turn('Dungeon')
    noted = {}
    monkeypatch.setattr(stage, 'event_record_set', lambda config, event, **values: noted.update(values))
    monkeypatch.setattr(stage, 'event_records', lambda config: {'1': noted})
    monkeypatch.setattr(stage, 'event_window', lambda config, event: (None, None))
    main.event_stage_record = lambda event, bonus: Dungeon.event_stage_record(main, event, bonus)
    main.event_stage_events = lambda: [SimpleNamespace(cn='', id=1)]
    main.event_read_bonus = lambda: 0

    def wins(event):
        if end == 'stop':
            stopping.set()
        if end == 'error':
            raise GameStuckError('stuck')

    main.event_clears_run = wins
    with pytest.raises(GameStuckError) if end == 'error' else nullcontext():
        main.event_stage_run(0)
    assert noted['bonus'] == 0
    assert (Dungeon.event_stage_open(main) is not None) == opened
