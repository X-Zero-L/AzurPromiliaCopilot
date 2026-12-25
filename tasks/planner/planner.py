import time

from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import getnow
from alasio.logger import logger

from tasks.combat.keywords import CharacterKit
from tasks.combat.tiers import TierMemory
from tasks.grow.keywords import Gear
from tasks.planner.farm import daily_sources, farm_days, source_of, stage_opened
from tasks.planner.model import (
    AVATAR, PLANNER_SLOTS, UNI, GearState, Plan, Targets, auto_order, character_bill, item_text, level_text, plan_load,
    plan_needs, plan_save, stock_text)
from tasks.planner.particle import particle_amounts
from tasks.planner.report import dashboard_values, held_lines, locked_lines, plan_lines, unfarmable
from tasks.planner.scan import ROSTER_LIST, PlannerScan
from tasks.planner.stock import PlannerStock, kibo_scan_items, stock_needs_boxes, stock_scan_items
from tasks.weekly.boss import boss_planned

# Characters of a squad: a custom plan of more is no squad, each of them is then planned alone
SQUAD_SIZE = 3
# Days a Grow run tells which gear its members wait to put on
WAITS_DAYS = 3
# Minutes until a bag that was not read to its end is read again, once: the next time is the next day
PARTIAL_RETRY = 30


def stock_partial(stock, old):
    """
    Args:
        stock (dict[tuple, int]): Read from a part of the bag only
        old (Plan | None): The plan before

    Returns:
        dict[tuple, int]: The stock of the last full read without what Grow used up since, with the 尤尼 of now;
            `stock` if there is none
    """
    if old is None or not old.stock:
        logger.warning('Only a part of the bag was read, and there is no earlier one: items may be missing')
        return stock
    logger.warning('Only a part of the bag was read, the plan goes on with the items of the last full read')
    left = {item: max(amount - old.spent.get(item, 0), 0) for item, amount in old.stock.items()}
    return left | {UNI: stock.get(UNI, 0)}


def plan_sources(config, player_level):
    """
    The stages the stamina goes to: the daily commissions at the difficulty of Dungeon.Difficulty, and what is claimed
    every week anyway (the weekly boss, the weekly runs of the battle pass).

    Returns:
        tuple[list[Source], list[tuple[Source, int]], int]: Daily sources, weekly ones with their claims a week, the
            stamina a day left for the daily ones
    """
    from tasks.dungeon.keywords import DailyDungeon
    from tasks.planner.farm import STAMINA_DAY, fight_difficulty
    difficulty = config.cross_get('Dungeon', 'Dungeon', 'Difficulty', 'highest')
    tiers = TierMemory(config)
    daily = daily_sources(player_level, difficulty, top=lambda stage: stage_opened(tiers, stage, player_level),
                          way=lambda stage: tiers.clear_opens(f'dungeon:{stage.id}'))
    weekly = []
    if config.cross_get('Weekly', 'Scheduler', 'Enable', False):
        boss = boss_planned(config)
        if boss is not None:
            level = fight_difficulty(boss, player_level, config.cross_get('Weekly', 'Weekly', 'Difficulty', 'highest'))
            if level is not None:
                weekly.append((source_of(boss, level), 3))
    if config.cross_get('Dungeon', 'Scheduler', 'Enable', False):
        runs = config.cross_get('Dungeon', 'Dungeon', 'WeeklyRuns', 0)
        for key in ('WeeklyWeapon', 'WeeklyMaterial'):
            stage = DailyDungeon.find_or_none(config.cross_get('Dungeon', 'Dungeon', key, 'none'))
            level = fight_difficulty(stage, player_level) if stage is not None else None
            if level is not None and runs:
                weekly.append((source_of(stage, level), runs))
    week = sum(source.cost * times for source, times in weekly)
    return daily, weekly, max(STAMINA_DAY - week // 7, 0)


class Planner(PlannerStock, PlannerScan):
    def planner_characters(self):
        """
        Returns:
            tuple[list[CharacterState], list[Targets]]: The planned characters and their targets, in the order they
                are served

        Pages:
            out: page_character
        """
        conf = self.config.Planner
        if conf.Mode == 'auto':
            states = auto_order(self.planner_team())
            squad = tuple(state.name for state in states)
            targets = [Targets(next_cap=conf.NextCap, squad=squad) for _ in states]
            self.planner_abyss_focus(states, targets)
            return states, targets
        team = None
        names = {}
        seen = set()
        scrolled = False
        states, targets = [], []
        for group in PLANNER_SLOTS:
            slot = getattr(self.config, group)
            option = slot.Character
            if option == 'none':
                continue
            if option.startswith('team'):
                if scrolled:
                    self.character_enter()
                    ROSTER_LIST.drag_to_start(self)
                    scrolled = False
                if team is None:
                    self.character_enter()
                    team = self.roster_team_rows()
                index = int(option[4:]) - 1
                if index >= len(team):
                    logger.warning(f'{group}: the team has no slot {index + 1}')
                    continue
                row = team[index]
                if row in names and names[row] in seen:
                    continue
                state = self.planner_team_member(row)
            else:
                name = AVATAR if option == 'avatar' else CharacterKit.find(option).cn
                if name in seen:
                    continue
                state, scrolled = self.planner_find_character(name, names, reset_scroll=scrolled)
            if state is None or state.name in seen:
                continue
            seen.add(state.name)
            if state.row >= 0:
                names[state.row] = state.name
            states.append(state)
            targets.append(Targets(level=slot.Level, soul=slot.Soul, gear=slot.Gear, star=slot.Star,
                                   kibo=slot.Kibo, next_cap=conf.NextCap and not slot.Level))
        planned = tuple(state.name for state in states)
        if len(planned) <= SQUAD_SIZE:
            for target in targets:
                target.squad = planned
        self.planner_abyss_focus(states, targets)
        if conf.LaterSquad:
            self.planner_later_squad(states, targets)
        return states, targets

    def planner_add(self, names, states, targets, reason):
        """
        Plan more characters after the ones planned, in place.

        Pages:
            in: page_character
            out: page_character
        """
        seen = {state.name for state in states}
        for name in names:
            if name in seen:
                continue
            state, _ = self.planner_find_character(name, {}, reset_scroll=True)
            if state is None or state.name in seen:
                continue
            logger.info(f'{reason}: {name} planned')
            seen.add(state.name)
            states.append(state)
            targets.append(Targets(next_cap=self.config.Planner.NextCap, squad=tuple(names)))

    def planner_later_squad(self, states, targets):
        """
        Planner.LaterSquad: the characters 编队配置 named as worth raising for a better squad.

        Pages:
            in: page_character
            out: page_character
        """
        from tasks.tool.team import later_members
        self.planner_add(later_members(self.config.config_name), states, targets, 'Better squad for later')

    def planner_abyss_focus(self, states, targets):
        """
        While 汐变圜影 is open to the account (a rotation running, 恒溯圜影 VII cleared), the second team of its two
        (tasks/tool/team.py abyss_second_team) is raised after the characters planned: its stars come back every
        rotation, and its weaker team decides them. Added in place, after what the plan already serves.

        Pages:
            in: page_character
            out: page_character
        """
        from tasks.tool.team import abyss_second_team
        self.planner_add(abyss_second_team(self.config.config_name), states, targets, '汐变圜影 open, its second team')

    def planner_gear_waits(self, states):
        """
        Setting Grow.GearEquip `plan`: the pieces in the bag that Grow puts on once they can be raised, with what that
        takes. Without them nothing would be farmed for the next step of the gear plan, and its materials not be read.
        """
        from tasks.grow.feed import grow_file
        if self.config.cross_get('Grow', 'Grow', 'GearEquip', '') != 'plan' \
                or not self.config.cross_get('Grow', 'Grow', 'TeamGear', False):
            return
        record = grow_file(self.config).load() or {}
        if time.time() - int(record.get('time') or 0) > WAITS_DAYS * 86400:
            return
        waits = ((record.get('loose') or {}).get('next') or {}).get('waits') or {}
        for state in states:
            worn = {piece.gear for piece in state.gear}
            state.waits = tuple((GearState(**piece), level) for piece, level in waits.get(state.name, ())
                                if piece['gear'] not in worn and Gear.find_or_none(piece['gear']) is not None)
            if state.waits:
                logger.attr('GearWaits', f'{state.name}: '
                                         f'{[f"{Gear.find(piece.gear).cn} +{level}" for piece, level in state.waits]}')

    def planner_dashboard(self, values):
        """
        Args:
            values (dict[str, dict]): report.dashboard_values()
        """
        now = getnow()
        with self.config.batch_set():
            for group, fields in values.items():
                for key, value in {**fields, 'Time': now}.items():
                    # BagBox is another task, there the groups are not its own
                    self.config.cross_set('Planner', group, key, value)

    def planner_farm(self, plan):
        """
        What the plan takes to farm, with the dashboard by it.

        Args:
            plan (Plan):

        Returns:
            tuple[list[Source], list[float]]: The stages, and farm.farm_days() of plan.needs
        """
        daily, weekly, stamina = plan_sources(self.config, plan.player_level)
        days = farm_days(daily, plan.needs, stamina_day=stamina, weekly=weekly)
        sources = daily + [source for source, _ in weekly]
        self.planner_dashboard(dashboard_values(plan, sources, days))
        return sources, days

    @alasio_task('Planner')
    def run(self):
        player_level = self.player_level_get()
        states, targets = self.planner_characters()
        self.planner_gear_waits(states)
        bills = [character_bill(state, target, player_level) for state, target in zip(states, targets)]
        stock, full = self.planner_stock(stock_scan_items(bills) + kibo_scan_items(self.config),
                                         boxes=stock_needs_boxes(bills))
        old = plan_load(self.config)
        if not full:
            stock = stock_partial(stock, old)
        elif old is not None:
            # Eggs BagBox took from a select box: the scan does not see eggs, without them the next box gives the same
            stock.update({item: n for item, n in old.stock.items() if item[0] == 'pet_egg'})
        for currency, amount in (particle_amounts(self.config) or {}).items():
            stock['currency', currency] = amount
        needs = plan_needs(states, targets, player_level, self.config.Planner.Mode, stock,
                           order=self.config.cross_get('Grow', 'Grow', 'GearOrder', 'guide'))
        plan = Plan(time=int(time.time()), player_level=player_level, mode=self.config.Planner.Mode,
                    characters=states, targets=targets, needs=needs, stock=stock,
                    partial=not full or bool(self.unread), stock_full=full,
                    unread={**self.unsure, **self.unread}, absent=self.absent,
                    missed=old.missed if old is not None else {})
        plan_save(self.config, plan)

        sources, days = self.planner_farm(plan)
        logger.hr('Growth plan', level=2)
        for state, target in zip(states, targets):
            logger.info(level_text(state, target, player_level))
        logger.attr('PlanStock', stock_text(stock))
        for line in plan_lines(plan, days):
            logger.info(line)
        missing = unfarmable(plan, sources)
        if missing:
            logger.info(f'No stage of the stamina gives: {missing}')
        for line in locked_lines(plan, sources):
            logger.info(line)
        # Else it says itself what it left in the bag, and why
        if not self.config.cross_get('BagBox', 'Scheduler', 'Enable', False):
            for line in held_lines(plan, lambda item, ways: 'BagBox leaves them, the task is off'):
                logger.info(line)
        logger.attr('PlanShort', {item_text(item): n for item, n in plan.shortfall().items()})

        self.ui_goto_main()
        if plan.partial and not (old is not None and old.partial):
            logger.info(f'{"The bag" if not full else sorted(self.unread)} is read again in {PARTIAL_RETRY} minutes')
            self.config.task_delay(minute=PARTIAL_RETRY, server_update=True)
            return
        self.config.task_delay(server_update=True)
