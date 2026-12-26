"""
What the fights of WorldFight with each elite (头目) of the open world came to: how long the won ones took, for the
order of the next ones, and which one beat the team, that one is left alone for some days.
"""
import statistics
from datetime import date, timedelta

from module.base.server_day import server_day
from module.config.config_file import ConfigFile

# Fights the seconds are the median of
KEPT = 3
# Days an elite that beat the team is left alone, and after each further loss in a row
LOST_DAYS, LOST_AGAIN_DAYS = 3, 7


class EliteFights:
    """
    config/<config>.elite_fights.json: {WorldBoss id: {'seconds', 'level', 'losses', 'until'}}

    seconds: Of the last won fights, from her stop at its place to the end
    level: Highest one it was beaten at, 0 if its level was not known
    losses: In a row
    until: Game day from which it is fought again after one
    """

    def __init__(self, file, readonly=False):
        self.file = file
        self.readonly = readonly
        data = file.load() if not readonly and file.exists() else {}
        self.rows = {int(key): row for key, row in data.items() if key.isdigit()}

    @classmethod
    def for_config(cls, config):
        return cls(ConfigFile(config, 'elite_fights'), readonly=bool(getattr(config, 'is_template_config', False)))

    def won(self, boss_id, seconds, level=0):
        row = self.rows.setdefault(int(boss_id), {})
        row['seconds'] = [*row.get('seconds', ()), round(seconds, 1)][-KEPT:]
        row['level'] = max(row.get('level', 0), level)
        row.pop('losses', None)
        row.pop('until', None)
        self.save()

    def lost(self, boss_id, now=None):
        """
        Returns:
            str: Game day from which it is fought again
        """
        row = self.rows.setdefault(int(boss_id), {})
        row['losses'] = row.get('losses', 0) + 1
        days = LOST_DAYS if row['losses'] == 1 else LOST_AGAIN_DAYS
        row['until'] = (date.fromisoformat(server_day(now)) + timedelta(days=days)).isoformat()
        self.save()
        return row['until']

    def left_until(self, boss_id, now=None):
        """
        Returns:
            str: Game day until which it is left alone, '' if it is not
        """
        until = self.rows.get(int(boss_id), {}).get('until', '')
        return until if until > server_day(now) else ''

    def level(self, boss_id):
        return self.rows.get(int(boss_id), {}).get('level', 0)

    def seconds(self, boss_id, default):
        """
        Returns:
            float: What a fight with it takes
        """
        rows = self.rows.get(int(boss_id), {}).get('seconds')
        return statistics.median(rows) if rows else default

    def save(self):
        if not self.readonly:
            self.file.save({str(key): row for key, row in sorted(self.rows.items())})
