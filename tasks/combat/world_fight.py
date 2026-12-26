"""
Elites (头目) of the open world, for the quests that count defeated elites and bosses: the daily
击败或星结1只头目或特异体奇波 and the weekly 击败或星结3只头目或特异体奇波 of the activity page, and the battle pass
挑战或星结3只特异体奇波. All three are condition 15014 DefeatEnemyInEliteOrBossType, each elite counts for each.

What counts is found out on the activity page, the quests are often done already: the boss of a 危机讨伐 counts
as well. The elites stand where the game data puts them (select_targets bosses), come back 60 s after their fight
(spawnerReborn 6|60), start their fight within 3 m (enterBattleRange) and can be left by running 20 m away.

Both maps that have elites are gone to, 新芽山谷 (10) and 弗利斯城邦 (8), in one order: the most elites for the time of
the way and the fight, a leg on the other map has its loading on top. WorldFight.Map puts one of them first. Each elite
has its own 5 fights a day (BOSS_RESPAWN_LIMIT), the maps share no limit, and no table has a weekly one.
Left out are those too far above the team (WorldFight.LevelAbove, unless it was beaten at that level before) and those
that beat it, for some days (tasks/combat/elite_fights.py).

Not targets: the 未知气息 markers of the big map. A 未知气息·头目 is a tribe camp challenge (挑战目标 清理部落内的奇波
0/3, 寻找奇波宝物 0/1) with an elite among its groups; a 未知气息·影 showed a red aura and nothing to fight (live
12-02 / 12-03). The fixed elites are many and always there.
"""
import math
import time

from alasio.base.scheduler.task_entry import alasio_task
from alasio.logger import logger

from tasks.combat.boss_catch import BossCatchMixin, is_boss_catchable
from tasks.combat.boss_count import BossCountMixin, BossUsedUp
from tasks.combat.elite_fights import EliteFights
from tasks.combat.elite_needs import elite_lacks, elite_needed
from tasks.combat.field import FIELD_RETREAT_HP, FIELD_SWITCH_HP, FieldCombat, FieldWorldGuard
from tasks.combat.squad_record import team_level
from tasks.daily.activity import ActivityUI
from tasks.daily.calls import quests_call
from tasks.kibo.box_full import kibo_box_is_full
from tasks.kibo.catch import KiboCatchUI
from tasks.kibo.lost_cards import is_catch_over
from tasks.map.keywords import MapPlane
from tasks.map.route.planner import RoutePlan, plan_route
from tasks.map.route.record import RouteRecord
from tasks.map.route.target import select_targets
from tasks.map.world.world import DONE, FAILED, RouteRun, World
from tasks.planner.model import item_text
from tasks.trial.level import MapLevel
from tasks.world.keywords import WorldBoss

# Maps whose elites are fought: 新芽山谷, 弗利斯城邦. No other one has any
WORLD_FIGHT_PLANES = (100000, 101000)
# WorldFight.Map -> the map whose elites go first, 'auto' has none
FIRST_PLANE = {'100000_first': 100000, '101000_first': 101000}
# Quests of the activity page that count defeated elites and bosses, by tab
WORLD_FIGHT_QUESTS = {'daily': 'ActivityQuest_11', 'weekly': 'ActivityQuest_1009'}
# Results of a fight the elite was too strong for
FIGHT_LOST = ('retreat', 'timeout')
# Seconds of a leg: running at about 6 m/s, a teleport and what one to the other map takes more (medians of 574 and 121
# of them, production 12-21 to 12-26: 13.3 and 34.8 s), a fight never seen
TELEPORT_SECONDS = 13.
PLANE_SECONDS = 22.
FIGHT_SECONDS = 60.
# How much more an elite is worth for each kind of its drops the growth plan lacks: two kinds make up for twice the time
NEED_WORTH = 0.5
# An elite guards 20 m around its spawner (domainRange): a fight this close on the way may be the elite's
ELITE_DOMAIN = 20.


class WorldFightOver(Exception):
    pass


def elite_options():
    """
    Returns:
        list[WorldBoss]: Elites (头目) of the open world, by map
    """
    return sorted([b for b in WorldBoss.all() if b.kind == 'elite'], key=lambda b: (b.plane_id, b.id))


def elite_boss(target):
    """
    Returns:
        WorldBoss | None: WorldBoss / elite keyword of `target`, None if unknown
    """
    if target is None or not target.ref:
        return None
    return next((b for b in WorldBoss.all() if b.enemy_group == target.ref), None)


def elite_elements(target):
    """
    Returns:
        tuple[int, ...]: Element ids of the WorldBoss / elite of `target`, () if unknown
    """
    boss = elite_boss(target)
    return boss.element if boss is not None else ()


class WorldFight(BossCatchMixin, BossCountMixin, FieldWorldGuard, FieldCombat, MapLevel, World, ActivityUI,
                 KiboCatchUI):
    # Elites start their fight within 3 m, a walk blocked closer than 12 m fights from there
    STOP_THRESHOLD = 3.
    STOP_BLOCKED = 12.

    world_fight_need = 0
    world_fight_wins = 0
    world_fight_no_cards = False
    # If there was no elite to go to at all
    world_fight_none = False
    world_fight_record: RouteRecord = None
    # If the follower kibo was out before boss catching put it away
    world_fight_follower_was_out = None
    # The stop the route walks to, and the elite a fight on the way near it may have beaten
    world_fight_walking = None
    world_fight_beaten_on_way = None
    # MapPlane id -> level of the map in this run, 0 if it was not read
    world_fight_levels = {}
    # elite_lacks() in this run
    world_fight_lacks = {}

    def world_fight_quests_left(self):
        """
        Elite defeats the quests of the activity page still ask for. Reading them claims what is claimable, as
        DailyQuest does.

        Returns:
            int: The most any of the quests asks for, 1 if one was not found on the page

        Pages:
            in: Any
            out: page_activity
        """
        left = 0
        for tab, name in WORLD_FIGHT_QUESTS.items():
            self.activity_tab_set(tab)
            rows = self.activity_sweep(tab)
            row = next((r for r in rows if r.quest is not None and r.quest.name == name), None)
            if row is None:
                logger.warning(f'Quest {name} not found on the {tab} tab, fight one elite')
                left = max(left, 1)
                continue
            logger.info(f'Quest {tab}: {row}')
            if row.state in ('claimable', 'claimed'):
                continue
            left = max(left, row.total - row.current)
        logger.attr('WorldFightQuestsLeft', left)
        return left

    def world_fight_team_ok(self):
        """
        Look at the HP of the team before a fight: the member on the field on the big bar, the two others on the
        bars beside their portraits. A low member on the field gives way to the healthiest one; the fight is
        skipped when everyone is low, downed members included (no revive item is used).

        Returns:
            bool: If the team can fight

        Pages:
            in: page_main
        """
        self.device.screenshot()
        active = self.hp_ratio() if self.is_hp_bar() else None
        sides = self.team_side_slots()
        side_hp = self.team_side_hp()
        logger.attr('TeamHP', f'field={active} sides={list(zip(sides, side_hp))}')
        known = [hp for hp in [active] + side_hp if hp is not None]
        if known and max(known) < FIELD_RETREAT_HP + 0.1:
            logger.warning('The whole team is low, no fight now')
            return False
        if active is not None and active < FIELD_SWITCH_HP:
            best = max(((hp, slot) for slot, hp in zip(sides, side_hp) if slot is not None and hp is not None),
                       default=None)
            if best is not None and best[0] > active:
                logger.info(f'Member on the field is low, slot {best[1]} comes in')
                self.team_active_set(best[1])
        return True

    def world_fight_clears(self):
        """
        Returns:
            BossDailyRecord: Clears of each elite today
        """
        from tasks.kibo.farm import BossDailyRecord
        return BossDailyRecord.for_config(self.config)

    def world_fight_fights(self):
        """
        Returns:
            EliteFights: What the fights with each elite came to
        """
        return EliteFights.for_config(self.config)

    def world_fight_levels_read(self):
        """
        Returns:
            dict[int, int]: Maps this account has -> their level, 0 if it was not read (from IV on)

        Pages:
            in: Any
            out: page_bigmap
        """
        levels = {}
        for plane in WORLD_FIGHT_PLANES:
            if self.bigmap_plane_set(plane) is False:
                logger.info(f'{MapPlane.find(plane).cn} 还没有解锁，那里的头目不去 / '
                            f'This map is not open yet, none of its elites')
                continue
            levels[plane] = self.map_level_get(plane)
        return levels

    def is_world_fight_elite(self, boss, team, fights):
        """
        Args:
            boss (WorldBoss):
            team (int | None): Level of the weakest character of the team
            fights (EliteFights):

        Returns:
            bool: If it is fought by what the last fights came to and by its level. One whose level or team is not known
                is tried, a loss takes it out
        """
        if until := fights.left_until(boss.id):
            logger.info(f'{boss.cn}：上次没打过，{until} 前不去 / Lost to it the last time, left alone until then')
            return False
        level, above = self.world_fight_level(boss), self.config.WorldFight.LevelAbove
        if not level or not team or level <= max(team + above, fights.level(boss.id)):
            return True
        logger.info(f'{boss.cn} Lv.{level} 比队伍 Lv.{team} 高 {level - team} 级，超过设置的 {above} 级，不去 / '
                    f'Too far above the team, more than the {above} levels of the setting')
        return False

    def world_fight_legs(self, record):
        """
        Args:
            record (RouteRecord): Elites it has as done are left out until they are back

        Returns:
            list[tuple[int, RouteLeg]]: The legs of every map, with the MapPlane id
        """
        legs = []
        clears, fights, team = self.world_fight_clears(), self.world_fight_fights(), team_level(self.config)
        logger.attr('WorldFightTeam', f'Lv.{team}, maps {self.world_fight_levels}')
        for plane in self.world_fight_levels:
            elites = [b.name for b in elite_options()
                      if b.plane_id == plane and clears.remaining(b.id) and not self.field_must_leave(boss=b)
                      and self.is_world_fight_elite(b, team, fights)]
            targets = record.filter(select_targets(plane, bosses=elites))
            teleports = self.world_teleports(plane)
            if targets and teleports:
                legs += [(plane, leg) for leg in plan_route(targets, teleports, plane=plane).legs]
        return legs

    def world_fight_next(self, legs, plane):
        """
        Args:
            legs (list[tuple[int, RouteLeg]]): Those that are left
            plane (int): Map she is on

        Returns:
            tuple[int, RouteLeg]: The one with the most elites for its time, those that drop what the growth plan
                lacks count more. Of the map the player wants first as long as that has any
        """
        fights = self.world_fight_fights()
        first = FIRST_PLANE.get(self.config.WorldFight.Map)

        def value(row):
            to, leg = row
            seconds = leg.length / 6 + TELEPORT_SECONDS + PLANE_SECONDS * (to != plane) \
                + sum(fights.seconds(elite_boss(t).id, FIGHT_SECONDS) for t in leg.targets)
            worth = sum(1 + NEED_WORTH * sum(elite_needed(t, elite_boss(t), self.world_fight_lacks).values())
                        for t in leg.targets)
            return to == first, worth / seconds

        return max(legs, key=value)

    def world_fight_leg(self, plane, leg, record):
        """
        Run a leg. In the opening of the big map for its teleport the game is asked how often its elites can still be
        fought today: with one that has no fight left, the leg is planned again without it.

        Args:
            plane (int):
            leg (RouteLeg):
            record (RouteRecord):

        Returns:
            RouteRun: Empty if none of its elites has a fight left
        """
        try:
            with self.boss_count_on_way([elite_boss(t) for t in leg.targets], self.world_fight_clears):
                return self.route_run(RoutePlan(plane=plane, legs=[leg], unreachable=[]), self.world_fight_stop,
                                      record=record)
        except BossUsedUp:
            clears = self.world_fight_clears()
            left = [t for t in leg.targets if clears.remaining(elite_boss(t).id)]
            if not left:
                return RouteRun()
            return self.route_run(plan_route(left, self.world_teleports(plane), plane=plane), self.world_fight_stop,
                                  record=record)

    def route_walk(self, via, stop, threshold=None, height=None):
        self.world_fight_walking = stop
        try:
            return super().route_walk(via, stop, threshold=threshold, height=height)
        finally:
            self.world_fight_walking = None

    def handle_walk_combat(self):
        """
        A fight on the way, close to the elite the route goes to: the elite may have come to meet the character
        """
        if self.field_must_leave():
            return super().handle_walk_combat()
        stop = self.world_fight_walking
        here = self.minimap.position
        near_elite = (stop is not None and stop.target is not None and here is not None
                      and math.dist(here, stop.target.position) <= ELITE_DOMAIN)
        self.combat_enemies = elite_elements(stop.target) if near_elite else ()
        try:
            result = self.field_fight()
        finally:
            self.combat_enemies = ()
        here = self.minimap.position
        if result == 'win' and stop is not None and stop.target is not None and here is not None:
            if math.dist(here, stop.target.position) <= ELITE_DOMAIN and self.field_boss_met(elite_boss(stop.target)):
                self.world_fight_beaten_on_way = stop.target
        # Away from a kibo next to the fight, the walk goes on
        return result in ('win', 'none', 'avoid', 'shiny')

    def _world_fight_follower_away(self):
        if hasattr(self.device, 'screenshot'):
            self.device.screenshot()
        state = self.follower_state() if hasattr(self, 'follower_state') else 'none'
        if self.world_fight_follower_was_out is None:
            self.world_fight_follower_was_out = self.follower_due_take() or state == 'out'
        if state == 'out':
            self.follower_set(False)

    def world_fight_won(self, boss, seconds=0.):
        """
        An elite was beaten or caught: for the quests, and for its clears of the day (shared with the farms)

        Args:
            boss (WorldBoss):
            seconds (float): What the fight took, 0 if not known
        """
        if seconds:
            self.world_fight_fights().won(boss.id, seconds, level=self.world_fight_level(boss))
        self.world_fight_wins += 1
        self.config.WorldFightToday.add()
        record = self.world_fight_clears()
        record.add(boss.id)
        record.save()

    def world_fight_level(self, boss):
        """
        Returns:
            int: Level it has on its map now, 0 if not known
        """
        return boss.level(self.world_fight_levels.get(boss.plane_id, 0))

    def world_fight_lost(self, boss):
        """
        It beat the team, or the fight went on until its time was over: not again for some days
        """
        until = self.world_fight_fights().lost(boss.id)
        logger.warning(f'{boss.cn}：没打过，{until} 前不再去 / Lost to it, left alone until then')

    def world_fight_stop(self, stop):
        """
        Route handler at an elite: weaken & catch it if `CatchBoss` is enabled, otherwise fight it.

        Returns:
            str: 'done' if beaten or caught, 'failed' if not (not there, respawning, lost, shiny)

        Raises:
            WorldFightOver: When enough elites are beaten/caught, no boss cards remain, or the team cannot go on

        Pages:
            in: page_main, next to the elite
            out: page_main
        """
        elite = stop.target
        logger.hr(f'World fight at {stop}', level=2)
        if not self.world_fight_team_ok():
            raise WorldFightOver('team low')
        boss = elite_boss(elite)
        if self.config.WorldFight.CatchBoss and is_boss_catchable(boss) \
                and not kibo_box_is_full(self.config, ordinary=True) and not is_catch_over(self.config):
            self._world_fight_follower_away()
            start = time.time()
            outcome = self.boss_weaken_and_catch(
                boss,
                card=self.config.WorldFight.CatchCard,
                reserve=self.config.WorldFight.CardReserve,
                max_throws=self.config.WorldFight.MaxThrows,
                shiny_action=self.config.WorldFight.ShinyBossAction,
            )
            self.world_fight_beaten_on_way = None
            if outcome.status in FIGHT_LOST:
                self.world_fight_lost(boss)
            logger.attr('WorldFightCatch', outcome.status)
            if outcome.status in ('caught', 'died'):
                self.world_fight_won(boss, seconds=time.time() - start)
                if self.world_fight_wins >= self.world_fight_need:
                    self.world_fight_record.done(elite)
                    raise WorldFightOver(f'{outcome.status} {self.world_fight_wins}')
                return DONE
            if outcome.status == 'no_boss_cards':
                self.world_fight_no_cards = True
                if self.config.cross_get('HomeProduce', 'HomeProduce', 'CraftCards', default=True):
                    self.config.task_call('HomeProduce', force_call=False)
                raise WorldFightOver('no_boss_cards')
            if outcome.status == 'card_unreadable':
                raise WorldFightOver('card_unreadable')
            if outcome.status == 'retreat':
                self.world_fight_record.failed(elite, reached=True)
                raise WorldFightOver('retreat')
            if outcome.status != 'box_full' or outcome.shiny_name:
                return FAILED
            logger.warning(f'奇波小屋没有空位可用，{boss.cn} 只打败不抓（不会自动放生）')

        # The elite stands at its spot: provoked if it does not come, never with a kibo plate in sight
        self.combat_enemies = elite_elements(elite)
        self._field_fight_boss = boss
        self._field_fight_shiny_action = self.config.WorldFight.ShinyBossAction
        try:
            start = time.time()
            result = self.field_fight(provoke=True)
            seconds = time.time() - start
        finally:
            self.combat_enemies = ()
            self._field_fight_boss = None
            self._field_fight_shiny_action = 'abort'
        result = self.field_boss_result(result, boss)
        if result == 'none' and self.world_fight_beaten_on_way is elite:
            logger.info('Nothing here, the fight on the way was the elite')
            result, seconds = 'win', 0.
        self.world_fight_beaten_on_way = None
        logger.attr('WorldFightResult', result)
        if result in FIGHT_LOST:
            self.world_fight_lost(boss)
        if result == 'win':
            self.world_fight_won(boss, seconds=seconds)
            if self.world_fight_wins >= self.world_fight_need:
                # The route stops here, the stop is not counted by route_run
                self.world_fight_record.done(elite)
                raise WorldFightOver(f'Beaten {self.world_fight_wins}')
            return DONE
        if result == 'retreat':
            self.world_fight_record.failed(elite, reached=True)
            raise WorldFightOver('retreat')
        return FAILED

    def world_fight_hunt(self, need, record=None):
        """
        Args:
            need (int): Elites to beat
            record (RouteRecord): The route record of the config if None

        Returns:
            int: Elites beaten

        Pages:
            in: Any
            out: page_main
        """
        if record is None:
            record = RouteRecord.for_config(self.config.config_name)
        self.world_fight_need = need
        self.world_fight_wins = 0
        self.world_fight_no_cards = False
        self.world_fight_follower_was_out = None
        self.world_fight_record = record
        misses = 0
        self.world_fight_levels = self.world_fight_levels_read()
        legs, plane = self.world_fight_legs(record), self.minimap.plane
        self.world_fight_none = not legs
        self.world_fight_lacks = elite_lacks(self.config)
        try:
            while legs:
                row = plane, leg = self.world_fight_next(legs, plane)
                legs.remove(row)
                needed = {item_text(item) for t in leg.targets
                          for item in elite_needed(t, elite_boss(t), self.world_fight_lacks)}
                logger.info(f'World fight next: {MapPlane.find(plane).cn} {leg}, {len(legs)} more, '
                            f'for the growth plan: {sorted(needed)}')
                run = self.world_fight_leg(plane, leg, record)
                # A teleport in the fog of an unexplored area leaves the big map lost there, the next teleport
                # would not find its way either: the big map opens on the player again (live 12-03)
                self.ui_goto_main()
                # Legs skipped for their teleport (not activated, in the fog) are no misses
                if run.done:
                    misses = 0
                elif run.failed:
                    misses += 1
                if misses >= self.FAILURES_IN_ROW:
                    raise WorldFightOver('too many elites missed in a row')
        except WorldFightOver as e:
            logger.info(f'World fight over: {e}')
        if self.world_fight_follower_was_out:
            self.ui_goto_main()
            self.follower_set(True)
        record.save()
        return self.world_fight_wins

    @alasio_task('WorldFight')
    def run(self):
        self.config.WorldFightToday.update()
        extra = max(self.config.WorldFight.Count - self.config.WorldFightToday.Value, 0)
        quests = self.world_fight_quests_left()
        need = max(quests, extra)
        if need <= 0:
            logger.info('No elite to beat today')
            self.config.task_delay(server_update=True)
            return

        if not any(not self.field_must_leave(boss=elite) for elite in elite_options()):
            self.field_unproven_log('野外头目今天全部跳过', 'Field bosses, all skipped today')
            self.config.task_delay(server_update=True)
            return

        self.ui_goto_main()
        beaten = self.world_fight_hunt(need)
        logger.attr('WorldFightBeaten', f'{beaten}/{need}')
        done = beaten >= need
        if beaten and quests:
            # A field fight ends when nothing is left on screen, the quests tell if an elite was beaten
            left = self.world_fight_quests_left()
            if left:
                logger.warning(f'The quests still ask for {left} elites after {beaten} fights')
                done = False
        self.ui_goto_main()
        if beaten:
            quests_call(self.config)
        if self.world_fight_none:
            logger.warning('今天没有能打的野外头目了：太强、上次没打过，或者当天的次数用完了 / '
                           'No elite left for today: too strong, lost to the last time, or no fight left today')
        if done or self.world_fight_no_cards or self.world_fight_none:
            self.config.task_delay(server_update=True)
        else:
            # Elites missed, not confirmed, or the team low: again in an hour
            self.config.task_delay(minute=60, server_update=True)
