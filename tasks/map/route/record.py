"""
Bookkeeping of route targets: when each was taken or failed, so a rerun skips what has not respawned.

The record is a small JSON file under config/, one per Alasio config (config/<config name>.route.json), next
to the config database.

It also learns which targets cannot be reached: one that fails on UNREACHABLE_DAYS different days (server days,
04:00 to 04:00) without being taken in between is unreachable for UNREACHABLE_SECONDS, or until the game data of
its plane changes (a node in a rock niche, a chest behind a wall); plans leave it out. Wild kibo are placed anew
every day, a spot reached without one is empty today: for them only the walks that did not get there count. A
target taken before counts more (weight()), so a time-limited run starts with the nodes known to work.

    record = RouteRecord.for_config(self.config.config_name)
    targets = record.filter(select_targets(100000, items=[copper]))
    ...
    record.done(target)        # or record.failed(target)
    record.save()

Respawn rules are the spawnerReborn of the game (tasks/map/route/target.py RouteTarget.reborn):
'2' daily at 04:00 server time (UTC+8), '5|1|4' at the daily reset after it was taken, '1|<s>' <s> seconds after
it was taken, '6|<s>' monsters <s> seconds after the fight. Without a rule an object does not come back (chests,
puzzles, 星律), except wild kibo, which the game refreshes at 04:00 (pet.petDailyRefreshProb).
"""
import time
from datetime import datetime, timedelta, timezone

from alasio.logger import logger

from module.config.config_file import ConfigFile

SERVER_TZ = timezone(timedelta(hours=8))
DAILY_RESET_HOUR = 4
# A failed target is tried again after this many seconds; after MAX_FAILS failures in a row it waits until it
# would have respawned
FAILED_RETRY = 1800
# After MAX_FAILS in a row, for a target that does not respawn: the next day brings another look
FAILED_RETRY_LONG = 86400
# A skipped target (e.g. map puzzle needing a different element Kibo) rests this long before retry so
# marathon runs do not loop on it endlessly, without counting toward unreachable days
SKIPPED_RETRY = 3600
MAX_FAILS = 3
# Failed on this many server days without being taken in between: unreachable for UNREACHABLE_SECONDS
UNREACHABLE_DAYS = 2
UNREACHABLE_SECONDS = 14 * 86400
NEVER = float('inf')
# Categories that come back at the daily reset although their spawner has no rule, placed anew at random (wild kibo,
# pet.petDailyRefreshProb): one reached and not there is gone for today, that day does not make it unreachable
DAILY_WITHOUT_RULE = ('kibo',)


def next_daily_reset(after):
    """
    Args:
        after (float): Unix time

    Returns:
        float: Unix time of the first daily reset (04:00 UTC+8) after `after`
    """
    moment = datetime.fromtimestamp(after, SERVER_TZ)
    reset = moment.replace(hour=DAILY_RESET_HOUR, minute=0, second=0, microsecond=0)
    if reset <= moment:
        reset += timedelta(days=1)
    return reset.timestamp()


def server_day(moment):
    """
    Returns:
        int: Day number of the server, from one daily reset (04:00 UTC+8) to the next
    """
    return int((moment + (8 - DAILY_RESET_HOUR) * 3600) // 86400)


def plane_data(plane):
    """Data version of the objects of a plane, '' if unknown"""
    from tasks.map.route.objects import load_objects
    try:
        return load_objects(plane).data
    except FileNotFoundError:
        return ''


def respawn_time(rule, taken, kind=''):
    """
    Args:
        rule (str): spawnerReborn, e.g. '2', '1|86400', '6|600', ''
        taken (float): Unix time the target was taken
        kind (str): Category of the target

    Returns:
        float: Unix time the target is back, NEVER if it does not come back
    """
    parts = [p for p in str(rule or '').split('|') if p]
    if not parts:
        return next_daily_reset(taken) if kind in DAILY_WITHOUT_RULE else NEVER
    if parts[0] in ('2', '5'):
        return next_daily_reset(taken)
    if parts[0] in ('1', '6') and len(parts) > 1 and parts[1].isdigit():
        return taken + int(parts[1])
    # Unknown rule: assume the daily reset rather than never visiting the target again
    return next_daily_reset(taken)


class RouteRecord:
    def __init__(self, file):
        """
        Args:
            file (ConfigFile): config/<config name>.route.json
        """
        self.file = file
        # target key -> {'status': 'done' | 'failed' | 'unreachable', 'time': unix time, 'until': unix time or None,
        # 'fails': failures in a row, 'taken': times taken, 'days': server days it failed on since it was last taken,
        # 'data': objects.json data version an unreachable one was marked with}
        self.entries = file.load().get('targets', {})

    @classmethod
    def for_config(cls, config):
        """
        Args:
            config (Config | str): The config or its name
        """
        return cls(ConfigFile(config, 'route'))

    def __len__(self):
        return len(self.entries)

    def done(self, target, now=None):
        """The target was taken: gathered, opened, defeated"""
        now = time.time() if now is None else now
        until = respawn_time(target.reborn, now, target.kind)
        taken = self.entries.get(target.key, {}).get('taken', 0) + 1
        self.entries[target.key] = {'status': 'done', 'time': int(now), 'until': None if until == NEVER else int(until),
                                    'fails': 0, 'taken': taken}

    def failed(self, target, now=None, reached=False):
        """
        The target could not be reached, or was not there or could not be used on arrival (reached=True)
        """
        now = time.time() if now is None else now
        entry = self.entries.get(target.key, {})
        fails = entry.get('fails', 0) + 1
        days = set(entry.get('days', []))
        if reached and target.kind == 'minigame':
            # Reaching the board disproves a blocked approach. A failed puzzle still gets the
            # ordinary retry delay below, but cannot make the location unreachable for 14 days.
            days.clear()
        elif not (reached and target.kind in DAILY_WITHOUT_RULE):
            days.add(server_day(now))
        days = sorted(days)
        out = {'status': 'failed', 'time': int(now), 'fails': fails}
        if days:
            out['days'] = days
        if entry.get('taken'):
            out['taken'] = entry['taken']
        if len(days) >= UNREACHABLE_DAYS:
            # Failed on separate days, nothing taken in between: it cannot be reached
            out.update(status='unreachable', until=int(now + UNREACHABLE_SECONDS), data=plane_data(target.plane))
            logger.warning(f'Route target {target.key} ({target.kind}) failed on {len(days)} days, '
                           f'unreachable for {UNREACHABLE_SECONDS // 86400} days or until the game data changes')
        elif fails >= MAX_FAILS:
            until = respawn_time(target.reborn, now, target.kind)
            out['until'] = int(now + FAILED_RETRY_LONG if until == NEVER else until)
        else:
            # 30 min, then an hour: a stop that keeps failing costs minutes of every pass
            out['until'] = int(now + FAILED_RETRY * 2 ** (fails - 1))
        self.entries[target.key] = out

    def skipped(self, target, now=None, cooldown=None):
        """
        The target was reached and intentionally skipped (e.g. a map puzzle requiring a different Kibo element,
        or a periodic wild Kibo egg nest that is empty today).
        Rests for `cooldown` seconds (default `SKIPPED_RETRY`, or until `04:00` server reset for empty respawning
        wild egg nests) without incrementing failure days or marking permanently unreachable.
        """
        now = time.time() if now is None else now
        if cooldown is None:
            if getattr(target, 'kind', '') == 'kibo_egg' and getattr(target, 'reborn', ''):
                until = max(int(now + SKIPPED_RETRY), int(next_daily_reset(now)))
            else:
                until = int(now + SKIPPED_RETRY)
        else:
            until = int(now + cooldown)
        entry = self.entries.get(target.key, {})
        out = {'status': 'skipped', 'time': int(now), 'until': until}
        if entry.get('days'):
            out['days'] = list(entry['days'])
        if entry.get('taken'):
            out['taken'] = entry['taken']
        self.entries[target.key] = out

    def available(self, target, now=None):
        """
        Returns:
            bool: True if the target is not in the record or has respawned; an unreachable one again once the game
                data of its plane changed
        """
        entry = self.entries.get(target.key)
        if entry is None:
            return True
        if entry.get('status') == 'unreachable' and entry.get('data', '') != plane_data(target.plane):
            return True
        until = entry.get('until')
        if until is None:
            return False
        return (time.time() if now is None else now) >= until

    def filter(self, targets, now=None):
        """Targets that are available now"""
        now = time.time() if now is None else now
        return [t for t in targets if self.available(t, now)]

    def weight(self, target):
        """
        How much a target is worth planning for: 1.5 taken before, 1 unknown, 0.6 failed on a day since it was last
        taken (and not unreachable yet)
        """
        entry = self.entries.get(target.key, {})
        if entry.get('days'):
            return 0.6
        if entry.get('taken'):
            return 1.5
        return 1.

    def summary(self, targets, now=None):
        """
        Returns:
            dict: Counts of the targets: available, waiting (taken or failed, not back yet), unreachable, known
                (taken at least once before)
        """
        now = time.time() if now is None else now
        out = {'available': 0, 'waiting': 0, 'unreachable': 0, 'known': 0}
        for target in targets:
            entry = self.entries.get(target.key, {})
            if self.available(target, now):
                out['available'] += 1
            elif entry.get('status') == 'unreachable':
                out['unreachable'] += 1
            else:
                out['waiting'] += 1
            if entry.get('taken'):
                out['known'] += 1
        return out

    def prune(self, now=None):
        """
        Drop the entries of an older record that only said a target was taken; a target taken by this version keeps
        its entry when it is back (available again), its count makes weight()
        """
        now = time.time() if now is None else now
        for key in list(self.entries):
            entry = self.entries[key]
            if entry['status'] == 'done' and entry.get('until') is not None and now >= entry['until'] \
                    and not entry.get('taken'):
                del self.entries[key]

    def save(self, now=None):
        self.prune(now)
        self.file.save({'targets': dict(sorted(self.entries.items()))})
