"""
What each kind of open-world challenge has come to: so a pass starts with the kinds that work, and a kind that
fails over and over rests until the next server day instead of eating the pass (every try is a walk, a fight and
a minute or two).

One small JSON file next to the route record (config/<config name>.minigame_stats.json):
    {"12": {"done": 3, "failed": 9, "day": "2026-12-12", "failed_today": 6, "done_today": 0}, ...}

Nothing is written into the solvers: they return DONE / FAILED / SKIP as before, collect_minigame() tells the
stats, sweep_easy_to_hard() asks for the order.
"""
from typing import Iterable, List, Optional

from module.config.config_file import ConfigFile
from tasks.map.route.record import server_day

# A kind that failed this many times today without one clear rests until the next server day
REST_AFTER_FAILS = 6


def stats_file(config_name: str) -> ConfigFile:
    return ConfigFile(config_name, 'minigame_stats')


class MinigameStats:
    def __init__(self, file: Optional[ConfigFile] = None):
        # Without a file the stats live for this run only
        self.file = file
        data = file.load() if file is not None else {}
        self.types = {int(k): v for k, v in data.get('types', {}).items()}

    @classmethod
    def for_config(cls, config_name: str) -> 'MinigameStats':
        return cls(stats_file(config_name))

    def _entry(self, ptype: int, now: float) -> dict:
        day = str(server_day(now))
        entry = self.types.setdefault(int(ptype), {'done': 0, 'failed': 0})
        if entry.get('day') != day:
            entry.update(day=day, failed_today=0, done_today=0)
        return entry

    def record(self, ptype: int, done: bool, now: float):
        entry = self._entry(ptype, now)
        if done:
            entry['done'] += 1
            entry['done_today'] += 1
        else:
            entry['failed'] += 1
            entry['failed_today'] += 1

    def score(self, ptype: int) -> float:
        """Share of the tries that cleared, a kind not tried yet counts as a coin toss"""
        entry = self.types.get(int(ptype), {})
        done, failed = entry.get('done', 0), entry.get('failed', 0)
        return (done + 1) / (done + failed + 2)

    def resting(self, ptype: int, now: float) -> bool:
        entry = self._entry(ptype, now)
        return entry['failed_today'] >= REST_AFTER_FAILS and entry['done_today'] == 0

    def order(self, tiers: Iterable[Iterable[int]], now: float) -> List[int]:
        """
        The kinds of every tier, those that work first, the easy tiers first among equals, resting kinds left out.
        """
        ranked = []
        for tier, kinds in enumerate(tiers):
            for ptype in kinds:
                if not self.resting(ptype, now):
                    ranked.append((-self.score(ptype), tier, ptype))
        return [ptype for _, _, ptype in sorted(ranked)]

    def save(self):
        if self.file is None:
            return
        self.file.save({'version': 1, 'types': {str(k): v for k, v in sorted(self.types.items())}})
