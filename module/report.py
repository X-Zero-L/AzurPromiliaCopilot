"""
The daily report in words, 今日收获: what a game day brought and what stayed undone, with the reason. From the rows of
module/history.py and the records the tasks keep, it looks at nothing on the screen.
"""
from datetime import datetime, timedelta

from alasio.base.timer import getnow

from module.base.server_day import server_day
from module.config.config_file import ConfigFile
from module.config.texts import task_name
from module.explain import explain
from module.history import DayHistory, day_start
from module.notify import text
from module.pause import RESTART_TASKS, PauseRecord

# Hours after the reset in which the report is still about the day before
MORNING = 8
# Activity points of a day and of a week
POINTS = 100
# Counter of module.history.COUNTERS -> how the report says it
GAIN_TEXT = {
    'dungeon': ('日常委托 {} 次', '{} commissions'),
    'crisis': ('危机讨伐 {} 次', '{} crisis fights'),
    'boss': ('野外头目 {} 只', '{} field elites'),
    'order': ('家园订单 {} 笔', '{} home orders'),
    'forge': ('打造装备 {} 件', '{} pieces forged'),
    'kibo': ('收服奇波 {} 只', '{} kibo caught'),
    'duel': ('奇波对决 {} 场', '{} kibo duels'),
    'particle': ('元素微粒 {}', '{} particles'),
    'ticket': ('抽卡券 {} 张', '{} gacha tickets'),
    'egg': ('奇波蛋 {} 个', '{} kibo eggs'),
    'shiny_seen': ('遇到异色 {} 只', '{} shinies met'),
    'shiny_caught': ('收服异色 {} 只', '{} shinies caught'),
    'potion': ('用掉体力药 {} 瓶', '{} stamina potions used'),
}
AMOUNT_TEXT = {'uni': ('尤尼', 'Uni'), 'coin': ('闪亮的硬币', 'Shiny coins'), 'crystal': ('秘虹晶', 'Crystals')}
# Why a side quest that opens a region level of the duels is not played by APC (DuelRecord.left)
DUEL_LEFT = {
    'unstarted': ('任务页里还没有它', 'not in the quest log yet'),
    'other': ('要先由你做完支线「奇波对决地区等级」：找忒拉拉了解奇波对决并领取奖励，之后 APC 会去打',
              'finish the side quest 奇波对决地区等级 yourself first: talk to 忒拉拉 about duels and collect '
              'her reward, then APC plays it'),
    'choice': ('对话里有需要你选的回答', 'its dialogue has an answer for you to choose'),
    'unknown': ('中途出现不认识的页面，请手动完成', 'a page came up that APC does not know, play it by hand'),
}
# Why a step of a side quest waits for the player (SideQuestSkipStore), any other reason is tried again the next day
QUEST_WAITS = {
    'items': ('背包里缺要交的物品', 'items to hand in are missing'),
    'choose_item': ('要选交哪件物品', 'you choose what to hand in'),
    'gather_or_craft_item': ('要先采集或制作物品', 'items to gather or craft first'),
    'craft': ('要先制作物品', 'items to craft first'),
    'photo_minigame': ('要拍照', 'a photo'), 'minigame': ('小游戏', 'a minigame'),
    'kibo_duel': ('奇波对决', 'a kibo duel'), 'kibo_skill': ('要用奇波的能力', 'the ability of a kibo'),
    'story_dungeon': ('剧情副本', 'a story dungeon'), 'indoor_multifloor': ('要在室内走动', 'a way indoors'),
    'homestead_condition': ('要在家园完成', 'something at the homestead'),
    'level': ('星识等级不够', 'the player level is too low'),
    'level_gate': ('星识等级不够', 'the player level is too low'),
    'fight': ('战斗打不过', 'the fight was lost'), 'gated': ('地区还没有开放', 'the area is not open yet'),
    'choice': ('有需要你做的选择', 'a choice for you'),
}
QUESTS = 5
# Why a station of the homestead stood still, config/<config>.home_loop.json
STATION_TEXT = {
    'food': ('缺饲料', 'no food'), 'seed': ('缺种子', 'no seeds'), 'worker': ('缺人手', 'no worker'),
    'material': ('缺材料', 'no material'), 'row': ('没有空位', 'no free row'), 'order': ('没有订单', 'no order'),
    'egg': ('缺奇波蛋', 'no eggs'), 'card': ('缺奇波卡', 'no kibo cards'),
    'not_visited': ('没来得及去收', 'not visited in time'),
    'not_started': ('去过但没有开工', 'visited, nothing was started'),
}
STATIONS = 3


def _level(row, name):
    """
    Returns:
        str: '100/100', '' if the day never read it
    """
    value = row['level'].get(name)
    if not value:
        return ''
    return f'{value[0]}/{POINTS}' if name in ('daily', 'weekly') else '/'.join(str(v) for v in value)


def _side_file(config, name, folder=None):
    file = ConfigFile(config, name, folder=folder)
    return file.load() if file.exists() else {}


def _clock(when):
    return when.astimezone().strftime('%m-%d %H:%M')


def undone(config, row, lang, current=True, folder=None, now=None):
    """
    What the day did not finish, each with its reason.

    Args:
        config (Config):
        row (dict): A day of DayHistory
        lang (str):
        current (bool): If the day is still running, tasks may wait for their turn then
        folder (str): Where the configs are

    Returns:
        list[str]:
    """
    now = now or getnow()
    out = []
    # The points, and the quests behind them
    sunday = day_start(row['day']).weekday() == 6
    for tab, zh, en in (('daily', '日常活跃', 'Daily activity'), ('weekly', '周常活跃', 'Weekly activity')):
        points = row['level'].get(tab)
        if tab == 'weekly' and not sunday:
            continue
        if points is None:
            if tab == 'daily':
                out.append(text(lang, '日常活跃：还没有读到（「每日活跃」没有跑完）',
                                'Daily activity: not read yet (the task Daily Activity did not finish)'))
            continue
        if points[0] < POINTS:
            quests = '、'.join(f'{title} {cur}/{total}' for title, cur, total in row['quests'].get(tab, [])[:6])
            left = text(lang, f'，还差：{quests}', f', left: {quests}') if quests else ''
            out.append(text(lang, f'{zh} {points[0]}/{POINTS}{left}', f'{en} {points[0]}/{POINTS}{left}'))
    remnant = row['level'].get('remnant')
    if sunday and remnant and remnant[0] > 0:
        out.append(text(lang, f'往厄残影这周还有 {remnant[0]} 次没打',
                        f'{remnant[0]} weekly boss rewards of this week left'))

    # Tasks that failed, and rest or wait for the next try
    paused = {e.task: e for e in PauseRecord(config, folder=folder).active(now)}
    for task, entry in paused.items():
        reason = explain(entry.reason).title(lang)
        out.append(text(lang, f'{task_name(task)}：{reason}，{_clock(entry.until)} 再试',
                        f'{task_name(task, lang)}: {reason}, tried again at {_clock(entry.until)}'))
    for task, entry in row['tasks'].items():
        if entry['error'] and task not in paused and task not in RESTART_TASKS:
            reason = explain(entry['error']).title(lang)
            out.append(f'{task_name(task, lang)}{text(lang, "：", ": ")}{reason}')
    if current:
        waiting = [task_name(task, lang) for task in config.get_all_tasks()
                   if task not in paused and task not in RESTART_TASKS and task not in row['tasks']
                   and _due(config, task, now)]
        if waiting:
            names = text(lang, '、', ', ').join(waiting)
            out.append(text(lang, f'今天还没轮到：{names}', f'Not run yet today: {names}'))

    # What waits for the player
    box = row['level'].get('box')
    if box and len(box) == 2 and box[0] >= box[1]:
        full = explain('kibo_box_full')
        out.append(f'{full.title(lang)}{text(lang, "：", ": ")}{full.step(lang)}')
    blocked = [str(name) for name in _side_file(config, 'duel', folder).get('blocked') or []]
    if blocked:
        names = text(lang, '、', ', ').join(blocked)
        out.append(text(lang, f'奇波对决打不过：{names}，手动打赢后才能继续提升',
                        f'Kibo duel lost against {names}, beat them by hand to go on'))
    duel = _side_file(config, 'duel', folder)
    quests = [str(name) for name in duel.get('quests') or []]
    if quests:
        names = text(lang, '、', ', ').join(quests)
        # Why APC does not play it, of the last one left
        left = max((v for v in (duel.get('left') or {}).values() if v[1] in DUEL_LEFT), default=None)
        why = DUEL_LEFT.get(left[1]) if left else None
        out.append(text(lang, f'奇波对决：完成支线任务「{names}」后开放下一地区等级{f"（{why[0]}）" if why else ""}',
                        f'Kibo duel: the next region level opens with the side quest {names}'
                        f'{f" ({why[1]})" if why else ""}'))
    out += _loose_gear(config, _side_file(config, 'grow', folder), row['day'], lang)
    out += _ready_kibo(_side_file(config, 'grow', folder), _side_file(config, 'team', folder), row['day'], lang)
    out += _side_quests(_side_file(config, 'side_story', folder), row['day'], lang)
    out += _events(config, _side_file(config, 'events', folder).get('events') or {}, row['day'], lang, now)
    unproven = (_side_file(config, 'tiers', folder).get('unproven') or {}).get('crisis') or {}
    if unproven.get('day') == row['day'] and unproven.get('stages'):
        names = '、'.join(f'「{name}」' for name in unproven['stages'])
        out.append(text(lang, f'危机讨伐：自动选关跳过了{names}，几处敌人之间的路还没有实战走通过，想打请手动指定关卡',
                        f'Crisis: auto left out {names}, no fight has walked the way between the waves yet. '
                        f'Choose the stage by hand to try it'))
    out += _stations(_side_file(config, 'home_loop', folder), row['day'], lang)
    return out


def _ready_kibo(data, team, day, lang):
    """
    Kibo of TeamSet's leveling queue that have reached the level of the kibo a team member carries: only a run of
    TeamSet, a tool the player starts, swaps them

    Args:
        data (dict): config/<config>.grow.json, of the last Grow run. `kibo` is of Grow.kibo_ready()
        team (dict): config/<config>.team.json, `kibo_targets` is the queue now, without those swapped since
        day (str): Of the report

    Returns:
        list[str]:
    """
    if server_day(int(data.get('time') or 0)) < day:
        return []
    queue = {(row.get('member'), row.get('kibo')) for row in team.get('kibo_targets') or []}
    return [text(lang, f'给{row["member"]}准备的{row["kibo"]}已经升到 Lv{row["level"]}，可以换下{row["current"]}了：'
                       f'在工具「编队配置」里选「只换奇波」运行一次',
                 f'{row["kibo"]} for {row["member"]} is Lv{row["level"]} now and can replace {row["current"]}: '
                 f'run Team Setup once with "Kibo only"')
            for row in data.get('kibo') or [] if (row['member'], row['kibo']) in queue]


def _loose_gear(config, data, day, lang):
    """
    Pieces the gear plans of the team name and the bag has, but nobody wears, and what they would do

    Args:
        config (Config):
        data (dict): config/<config>.grow.json, of the last Grow run. `loose` is of GrowWear.gear_left()
        day (str): Of the report

    Returns:
        list[str]:
    """
    loose = data.get('loose') or {}
    if not loose.get('pieces') or server_day(int(data.get('time') or 0)) < day:
        return []

    def listed(names):
        return text(lang, '、', ', ').join(names)

    def does(note):
        """全队伤害约 ×1.02，源千代生命 ×0.61"""
        out = text(lang, f'全队伤害约 ×{note["damage"]:.2f}', f'squad damage about x{note["damage"]:.2f}')
        if note['hp'] < 0.99:
            out += text(lang, f'，{note["who"]}生命 ×{note["hp"]:.2f}', f', HP of {note["who"]} x{note["hp"]:.2f}')
        return out

    wear = config.cross_get('Grow', 'Grow', 'GearEquip', '') == 'plan'
    names = text(lang, '；', '; ').join(f'{name}{text(lang, "：", ": ")}{listed(pieces)}'
                                       for name, pieces in loose['pieces'].items())
    out = text(lang, f'背包里有规划的装备没穿（{names}）。', f'Planned gear lies in the bag ({names}). ')
    better, whole, after = loose.get('better'), loose.get('whole'), loose.get('next')
    if better:
        out += text(lang, f'按计算换上{listed(better["pieces"])}后{does(better)}，',
                    f'By calculation, with {listed(better["pieces"])} on: {does(better)}. ')
        out += text(lang, '这次没换上，下次养成再试', 'It was not put on this time, the next Growth run tries again') \
            if wear else text(lang, '可以手动换上，或把养成的「一键装备」改为「按规划穿戴」',
                              'Put it on by hand, or set 一键装备 of Growth to "Wear the plan"')
        return [out]
    if whole:
        out += text(lang, f'按计算现在换上还不划算（{does(whole)}），先不换。',
                    f'By calculation it does not pay yet ({does(whole)}), so it stays off. ')
    if after:
        out += text(lang, f'下一步是{listed(after["pieces"])}：{does(after)}',
                    f'Next would be {listed(after["pieces"])}: {does(after)}')
        missing = listed([f'{name} {amount}' for name, amount in after['missing'].items()]
                         + [text(lang, f'{name}（库存还没读到）', f'{name} (stock not read yet)')
                            for name in after['unread']])
        if missing:
            out += text(lang, f'，还缺{missing}。手动熔炼不用的装备会全额返还它的强化材料',
                        f'; still missing: {missing}. Smelting gear you no longer use, by hand, gives back all of its '
                        f'enhancement materials')
    return [out.rstrip('。 ')]


def _side_quests(data, day, lang):
    """
    Side quests that wait for the player, and those APC tries again

    Args:
        data (dict): config/<config>.side_story.json
        day (str): Of the report. The file only keeps the last day, what waited then still waits

    Returns:
        list[str]:
    """
    if (data.get('day') or '') < day:
        return []
    waits, again = [], []
    for entry in (data.get('skipped') or {}).values():
        why = QUEST_WAITS.get(entry.get('reason'))
        if why:
            waits.append(f'{entry.get("name")}{text(lang, "（", " (")}{text(lang, *why)}{text(lang, "）", ")")}')
        else:
            again.append(str(entry.get('name')))
    out = []
    for names, zh, en in ((waits, '支线等你来做：{}', 'Side quests that wait for you: {}'),
                          (again, '支线这天没有推进，第二天再试：{}',
                           'Side quests without progress, tried again the next day: {}')):
        if names:
            listed = text(lang, '、', ', ').join(names[:QUESTS])
            if len(names) > QUESTS:
                listed += text(lang, f' 等 {len(names)} 条', f' and {len(names) - QUESTS} more')
            out.append(text(lang, zh, en).format(listed))
    return out


def _events(config, records, day, lang, now):
    """
    Limited-time events that wait for the player, from the records of tasks/event

    Args:
        config (Config):
        records (dict): Event id to its record
        day (str): Of the report
        lang (str):
        now (datetime):

    Returns:
        list[str]:
    """
    from tasks.event.keywords import GameEvent
    from tasks.shop.keywords import ShopGoods
    out = []
    for ident, record in records.items():
        if record.get('end') and record['end'] <= now.timestamp():
            continue
        sim = record.get('sim') or {}
        if (sim.get('left') or '') >= day:
            name = GameEvent.find(int(ident)).cn
            if sim.get('left_at'):
                out.append(text(lang, f'{name}：反复卡住，这天没有继续打，第二天接着打',
                                f'{name}: got stuck again and again, goes on the next day'))
            else:
                out.append(text(lang, f'{name}：打开的页面不是这个活动，这天没有打，第二天再试',
                                f'{name}: the page that opened was not the one of this event, tried again the '
                                f'next day'))
        elif (sim.get('early') or '') >= day:
            name = GameEvent.find(int(ident)).cn
            if config.cross_get('EventSim', 'EventSim', 'EarlyUnlock'):
                out.append(text(lang, f'{name}：要先完成前面的剧情，APC 没有替你提前解锁，原因在日志里',
                                f'{name}: opens with the story, APC did not unlock it early, the log says why'))
            else:
                out.append(text(lang, f'{name}：要先完成前面的剧情；也可以在「养成活动」里打开「提前解锁活动」',
                                f'{name}: opens with the story, or with "Unlock Events Early" in Event Training Sims'))
        if record.get('shop_locked') and config.cross_get('Shop', 'ShopEvent', 'Enable'):
            goods = text(lang, '、', ', ').join(
                f'{g.cn}{text(lang, "（", " (")}{g.unlock_text}{text(lang, "）", ")")}'
                for g in (ShopGoods.find(i) for i in record['shop_locked']))
            out.append(text(lang, f'活动商店在为还没解锁的商品留着货币：{goods}',
                            f'The event shop keeps its currency for locked goods: {goods}'))
    return out


def _due(config, task, now):
    if task == 'DailyReport' or config.cross_get(task, 'Scheduler', 'Enable') is not True:
        return False
    next_run = config.cross_get(task, 'Scheduler', 'NextRun')
    return next_run is not None and next_run <= now


def _item(key, lang):
    """
    Args:
        key (str): 'common_item:303007'
    """
    from tasks.item.keywords import Item
    ident = key.partition(':')[2]
    item = Item.find_or_none(int(ident)) if ident.isdecimal() else None
    if item is None:
        return key
    return text(lang, item.cn, item.en or item.cn)


def _home_income(day, lang):
    """
    What the homestead earned, beside what the plan of 家园循环模式 would have earned in the same hours. The plan is an
    average day: goods sold from stock can bring more on one day and less on the next.

    Args:
        day (dict): Of config/<config>.home_loop.json

    Returns:
        list[str]:
    """
    income, planned, hours = day.get('income') or 0, day.get('planned') or 0, day.get('hours') or 0
    if planned <= 0 or hours < 1:
        return [text(lang, f'家园收入：{income:,} 硬币', f'Homestead income: {income:,} coins')] if income else []
    part = f'{income / planned:.0%}'
    return [text(lang, f'家园收入：{income:,} 硬币，循环模式试算 {planned:,}（{part}，统计 {hours:.0f} 小时）',
                 f'Homestead income: {income:,} coins, the loop mode plans {planned:,} ({part} in {hours:.0f} h)')]


def _stations(data, day, lang):
    """
    The stations of the homestead that stood still longest that day
    """
    stations = ((data.get('days') or {}).get(day) or {}).get('stations') or {}
    rows = []
    for station in stations.values():
        hours = station.get('stopped_h') or 0
        if hours < 1:
            continue
        name = station.get('name') or ''
        if isinstance(name, dict):
            name = name.get(lang) or name.get('zh-CN') or ''
        causes = station.get('causes') or {}
        cause = max(causes, key=causes.get) if causes else ''
        if cause == 'not_used':
            # no task opens it on any day: nothing to tell every day
            continue
        why = text(lang, *STATION_TEXT.get(cause, (cause, cause)))
        lacks = station.get('lacks') or {}
        if cause == 'material' and lacks:
            why += text(lang, '（', ' (') + _item(max(lacks, key=lacks.get), lang) + text(lang, '）', ')')
        rows.append((hours, name, why))
    rows.sort(reverse=True)
    return [text(lang, f'{name}停工 {hours:.1f} 小时：{cause}', f'{name} stood still for {hours:.1f} h: {cause}')
            for hours, name, cause in rows[:STATIONS] if name]


def report(config, row, lang='zh-CN', current=True, folder=None, now=None):
    """
    Args:
        config (Config):
        row (dict): A day of DayHistory
        lang (str): 'zh-CN' or 'en-US'
        current (bool): If the day is still running

    Returns:
        tuple[str, list[str]]: Title and lines
    """
    date = datetime.strptime(row['day'], '%Y-%m-%d').strftime('%m-%d')
    daily, weekly = _level(row, 'daily'), _level(row, 'weekly')
    title = text(lang, f'APC 日报 {date}', f'APC report {date}')
    if daily:
        title = text(lang, f'{title}：日常 {daily}', f'{title}: daily {daily}')

    lines = []
    parts = []
    if daily:
        parts.append(text(lang, f'日常活跃 {daily}', f'Daily activity {daily}'))
    if weekly:
        parts.append(text(lang, f'周常活跃 {weekly}', f'Weekly activity {weekly}'))
    if _level(row, 'battle_pass'):
        level = row['level']['battle_pass'][0]
        parts.append(text(lang, f'游记 {level} 级', f'Battle pass level {level}'))
    if current and row['level'].get('stamina'):
        stamina = row['level']['stamina'][0]
        parts.append(text(lang, f'体力剩 {stamina}', f'{stamina} stamina left'))
    if parts:
        lines.append(' · '.join(parts))

    done = [text(lang, *GAIN_TEXT[name]).format(f'{row["gain"][name]:,}')
            for name in GAIN_TEXT if row['gain'].get(name)]
    if done:
        lines.append(text(lang, '完成：', 'Done: ') + text(lang, '、', ', ').join(done))
    owned = []
    for name, names in AMOUNT_TEXT.items():
        first, last = row['amount'].get(name, (0, 0))
        if last:
            owned.append(f'{text(lang, *names)} {last - first:+,}{text(lang, "（现有 ", " (now ")}{last:,}'
                         f'{text(lang, "）", ")")}')
    if owned:
        lines.append(text(lang, '收支：', 'Balance: ') + text(lang, '、', ', ').join(owned))
    lines += _home_income((_side_file(config, 'home_loop', folder).get('days') or {}).get(row['day']) or {}, lang)

    left = undone(config, row, lang, current=current, folder=folder, now=now)
    if left:
        lines.append(text(lang, '没做完：', 'Not done:'))
        lines += [f'- {line}' for line in left]
    else:
        lines.append(text(lang, '没有落下的。', 'Nothing was left undone.'))

    runs = sum(entry['runs'] for entry in row['tasks'].values())
    minutes = sum(entry['seconds'] for entry in row['tasks'].values()) // 60
    lines.append(text(lang, f'共运行 {runs} 次任务，{minutes // 60} 小时 {minutes % 60} 分钟',
                      f'{runs} task runs, {minutes // 60} h {minutes % 60} min'))
    return title, lines


def report_of(config, when=None, lang='zh-CN', folder=None, now=None):
    """
    Args:
        config (Config):
        when (datetime): The time the report was due, default now: a report APC was not running for is about the day
            it was due in. The first MORNING hours of a game day belong to the day before
        lang (str): 'zh-CN' or 'en-US'

    Returns:
        tuple[str, list[str]]: Title and lines
    """
    now = now or getnow()
    when = when or now
    day = server_day(when)
    if when - day_start(day) < timedelta(hours=MORNING):
        day = server_day(day_start(day) - timedelta(hours=1))
    history = DayHistory(config, folder=folder)
    # Closes a row of an earlier day
    today = history.today(now)
    if day != today['day']:
        for row in history.days():
            if row['day'] == day:
                return report(config, row, lang, current=False, folder=folder, now=now)
    return report(config, today, lang, folder=folder, now=now)
