"""
What the homestead was when it was last read: the state record of 家园循环模式, config/<config>.home_state.json.

The readers of the chores fill it (tasks/home/loop/notes.py), the plan (tasks/home/loop/plan.py) only looks at it. A
number that does not fit the last one and what came in since is not used (None) until a second read says the same: a
lost digit must never sell, buy or refuse anything (12-21: the coins and a table of 29122/3070 were misread).
"""
import math
import time
from collections import deque
from dataclasses import dataclass, field
from functools import cache

from module.config.config_file import ConfigFile
from tasks.home.keywords import HomeOrder, HomeProduct

# A count may differ from the last one by this much, whatever came in (small stocks are used up at once)
SLACK = 50
# A count from here on shows as 1.5万: read as 15000, right to half a step
ROUNDED, ROUNDED_ERROR = 10000, 500
# Part of the last count that may be gone without a use of ours seen: the player, the forge, the sale
DROP = 0.5
# What came in may be this many times the pace known
RISE = 3
# Part of the last count that may come on top while no pace is known
RISE_UNKNOWN = 0.5
# The pace is of about the last days
FLOW_WINDOW = 2 * 86400
# A pace needs this long between its reads
FLOW_MIN = 6 * 3600
# A technology adds a tenth to a batch
EXTRA_MOST = 1.1
# The pace of the crafts is of the batches of the last day, once they were noted this long
CRAFTS_WINDOW, CRAFTS_MIN = 86400, 12 * 3600
# The pace of a station is measured so many seconds after an idle one was filled at most: later its kibo may have been
# without food for a while. A batch of a few seconds measures the taps
PACE_WITHIN, PACE_LEAST = 120, 60
# What panel_finish_times() gives for the row at work if its time is not read
ROW_UNREAD = 60
# Visits kept, for the gaps between them
VISITS = 60
# Two reads this close belong to one visit
VISIT_GAP = 20 * 60
# A longer gap is time away, and only this much of it is time a good waited: the game draws one 行情 a day
AWAY = 86400


@dataclass
class Count:
    """An amount of something, `doubt` is a newer read that did not fit"""
    value: int
    time: int
    doubt: 'int | None' = None


@dataclass
class Station:
    """A building with a queue. The rows run one after the other"""
    # Unix seconds when its queue is empty
    until: int = 0
    # Rows free when it was left, None if not read
    free: 'int | None' = None
    # When its panel was read, 0 if no chore opens it
    time: int = 0
    # When its ribbon in the building list said 空闲中
    seen: int = 0
    # Seconds a piece takes over the seconds of the game data, the work of its kibo
    speed: float = 1.
    # Started since it was idle last: (HomeProduct id, amount), the done ones too, and when the first of them began
    queue: list = field(default_factory=list)
    begin: int = 0


def count_error(value):
    """
    Returns:
        int: How far the amount may be off: 15000 was read of 1.5万, 14620 of a full number
    """
    return ROUNDED_ERROR if value >= ROUNDED and value % (2 * ROUNDED_ERROR) == 0 else 0


def fits(last, value, hours, flow=None, due=0):
    """
    Args:
        last (Count | None):
        value (int): The new read
        hours (float): Since the last read
        flow (float | None): Amount a day known to come in, None if not known
        due (int): Amount that queues may have finished since

    Returns:
        bool: If the read fits the last one
    """
    if value < 0:
        return False
    if last is None:
        return True
    low = last.value * (1 - DROP) - SLACK
    rise = last.value * RISE_UNKNOWN * max(hours / 24, 0.25) if flow is None else flow * hours / 24 * RISE
    error = count_error(value) + count_error(last.value)
    return low - error <= value <= last.value + rise + due + SLACK + error


class HomeState:
    def __init__(self, config, folder=None):
        self.file = ConfigFile(config, 'home_state', folder=folder)
        self.readonly = folder is None and bool(getattr(config, 'is_template_config', False))
        data = self.file.load() if not self.readonly and self.file.exists() else {}
        # key ('common_item:303007', 'seed:1', 'coin', 'satiety') -> Count
        self.counts = {k: Count(*v) for k, v in (data.get('counts') or {}).items()}
        # key -> (unix seconds, amount that came in since)
        self.flows = {k: tuple(v) for k, v in (data.get('flows') or {}).items()}
        # HomeBuilding id -> Station
        self.stations = {int(k): Station(**v) for k, v in (data.get('stations') or {}).items()}
        # key -> pieces started here since the last count of it
        self.pending = data.get('pending') or {}
        # [(HomeSeed id | 0, count)], free slots, when read
        self.seed_queue = [tuple(v) for v in data.get('seed_queue') or []]
        self.seed_free = data.get('seed_free')
        self.seed_time = int(data.get('seed_time') or 0)
        # [(HomeOrder id, have, need)] with a list of counters each, when read
        self.board = [tuple(v) for v in data.get('board') or []]
        self.board_time = int(data.get('board_time') or 0)
        # The plan of the game day (vars of economy.DayPlan and its 'day'), recipe key -> pieces behind its rate, when
        self.day_plan = data.get('day_plan') or {}
        self.credit = data.get('credit') or {}
        self.credit_time = int(data.get('credit_time') or 0)
        # Recipe key -> unix seconds the list of its station lacked it or showed it locked, 0 after the first look
        self.locked = data.get('locked') or {}
        # Task -> unix seconds the loop called it, see HomeLoopRun.loop_call()
        self.called = data.get('called') or {}
        # HomeCooking id -> unix seconds its card was opened to read the ingredients
        self.looks = data.get('looks') or {}
        # Game day -> crop id -> seeds put into the queue beside the ones of the guide, of the last day only
        self.sown = data.get('sown') or {}
        # Game day -> ids of the crops the warehouse had no seeds of, of the last day only
        self.seedless = data.get('seedless') or {}
        # Game day the seeds of the plan were bought
        self.seeds_day = data.get('seeds_day') or ''
        # Unix seconds the ranch was looked through for exchanges
        self.ranch_time = int(data.get('ranch_time') or 0)
        # Game day the stock list was read to its end for the goods only for sale
        self.surplus_day = data.get('surplus_day') or ''
        # Game day all goods of the plan were counted in the stock list
        self.sale_day = data.get('sale_day') or ''
        # key -> unix seconds since when a good that may be sold is there
        self.waits = data.get('waits') or {}
        # Most satiety the table was seen to hold
        self.table_max = int(data.get('table_max') or 0)
        # HomeBuilding id -> [unix seconds since, cause, key of what lacks], places without a queue that stand still:
        # the gathering buildings without a kibo, the hatcheries without an egg or a card
        self.empty = data.get('empty') or {}
        # Batches started in the last day: (unix seconds it begins, ends, satiety its pieces cost), noted since
        self.crafts = [tuple(v) for v in data.get('crafts') or []]
        self.crafts_since = int(data.get('crafts_since') or 0)
        # Unix seconds of the last visits, each at its last note
        self.visits = deque(data.get('visits') or [], maxlen=VISITS)
        # key -> (amount that came in by itself, hours since the read before), of the reads of this visit, not kept
        self.came = {}
        # reading -> (seconds it takes on average, times measured)
        self.costs = {k: tuple(v) for k, v in (data.get('costs') or {}).items()}

    def save(self):
        if self.readonly:
            return
        self.file.save({
            'counts': {k: [c.value, c.time, c.doubt] for k, c in sorted(self.counts.items())},
            'flows': {k: list(v) for k, v in sorted(self.flows.items())},
            'stations': {str(k): vars(s) for k, s in sorted(self.stations.items())},
            'pending': self.pending,
            'seed_queue': self.seed_queue, 'seed_free': self.seed_free, 'seed_time': self.seed_time,
            'board': self.board, 'board_time': self.board_time,
            'day_plan': self.day_plan, 'credit': self.credit, 'credit_time': self.credit_time,
            'locked': self.locked, 'called': self.called, 'looks': self.looks, 'sown': self.sown,
            'seedless': self.seedless,
            'seeds_day': self.seeds_day, 'table_max': self.table_max,
            'surplus_day': self.surplus_day, 'sale_day': self.sale_day, 'waits': self.waits,
            'ranch_time': self.ranch_time,
            'empty': self.empty, 'visits': list(self.visits),
            'crafts': [list(v) for v in self.crafts], 'crafts_since': self.crafts_since,
            'costs': {k: list(v) for k, v in sorted(self.costs.items())},
        })

    """
    Reads
    """

    def count(self, key):
        """
        Returns:
            int | None: The amount, None if never read or in doubt
        """
        count = self.counts.get(key)
        return None if count is None or count.doubt is not None else count.value

    def expected(self, key, now):
        """
        Returns:
            int | None: The amount there should be now: as read, less what was used and with what came in since: the
                batches that are done and the goods that come by themselves. None if never read or in doubt
        """
        value = self.count(key)
        if value is None:
            return None
        made = self.pending.get(key, 0) - sum(amount for building in self.stations for product, amount in
                                              self.rows_left(building, now) if output_key(product) == key)
        return int(value + max(made, 0) + (self.flow(key) or 0) * max(now - self.counts[key].time, 0) / 86400)

    def rows_left(self, building, now):
        """
        Returns:
            list[tuple[int, int]]: (HomeProduct id, amount) of the batches not done yet, the one at work first
        """
        station = self.stations[building]
        left = station.until - now
        out = []
        for product, amount in reversed(station.queue):
            recipe = HomeProduct.find_or_none(product)
            if left <= 0 or recipe is None:
                break
            out.append((product, amount))
            left -= recipe.time * amount * station.speed
        return out[::-1]

    def rows_free(self, building, rows, now):
        """
        Args:
            building (int):
            rows (int): Rows of the building
            now (float):

        Returns:
            int: Rows free by now once the finished goods are taken
        """
        station = self.stations[building]
        if station.until <= now:
            return rows
        # a queue that was not started here is known by its free rows only
        return max(rows - len(self.rows_left(building, now)), 0) if station.queue else station.free or 0

    def board_needs(self):
        """
        Returns:
            dict[str, int]: Key -> amount, of the orders on the board
        """
        out = {}
        for ident, _, _ in self.board:
            order = HomeOrder.find_or_none(ident)
            for ref in order.needs if order is not None else ():
                out[key_of(ref)] = out.get(key_of(ref), 0) + ref[2]
        return out

    def flow(self, key):
        """
        Returns:
            float | None: Amount a day that comes in by itself, None if not read long enough
        """
        since, came = self.flows.get(key, (0, 0))
        count = self.counts.get(key)
        if count is None or not since or count.time - since < FLOW_MIN:
            return None
        return came * 86400 / (count.time - since)

    def dried_up(self, keys, hours=24):
        """
        Args:
            keys (Iterable[str]): What the gathering places bring
            hours (float): Watched at least

        Returns:
            list[str]: The ones that did not rise at all: a mine without a worker, most likely
        """
        out = []
        for key in keys:
            since, came = self.flows.get(key, (0, 0))
            count = self.counts.get(key)
            if count is not None and since and not came and count.time - since >= hours * 3600:
                out.append(key)
        return out

    def gaps(self):
        """
        Returns:
            list[float]: Hours between the visits
        """
        visits = list(self.visits)
        return [(b - a) / 3600 for a, b in zip(visits, visits[1:])]

    def crafted(self, start, end):
        """
        A kibo pays the satiety of a craft piece by piece: a batch costs as much of it as was made.

        Args:
            start (float): Unix seconds
            end (float):

        Returns:
            float: Satiety of the pieces made between the two, of the batches noted here
        """
        return sum(cost * max(min(done, end) - max(begin, start), 0) / max(done - begin, 1)
                   for begin, done, cost in self.crafts)

    def crafts_pace(self, now):
        """
        Returns:
            float | None: Satiety an hour of the batches begun in the last day, None if not noted long enough
        """
        watched = now - self.crafts_since if self.crafts_since else 0
        if watched < CRAFTS_MIN:
            return None
        watched = min(watched, CRAFTS_WINDOW)
        return sum(cost for begin, _, cost in self.crafts if begin > now - watched) * 3600 / watched

    """
    Notes
    """

    def note_visit(self, now=None):
        now = _now(now)
        self.crafts_since = self.crafts_since or now
        if self.visits and now - self.visits[-1] < VISIT_GAP:
            self.visits[-1] = now
        else:
            self.visits.append(now)

    def note_count(self, key, value, now=None, due=0, comes=False):
        """
        Args:
            key (str):
            value (int): The amount read
            now (float):
            due (int): Amount that queues may have finished since the last read, beside the batches noted here
            comes (bool): What it grew beyond the batches noted here came in by itself (ores, crops, ranch goods)

        Returns:
            bool: If the read is trusted
        """
        now = _now(now)
        value = int(value)
        made = math.ceil(round(self.pending.get(key, 0) * EXTRA_MOST, 6))
        due += made
        last = self.counts.get(key)
        hours = max(now - last.time, 0) / 3600 if last else 0
        trusted = fits(last, value, hours, self.flow(key), due)
        if not trusted and last is not None and last.doubt is not None:
            # a second read of the same amount: the last one was wrong, or a use was not seen
            trusted = value >= 0 and abs(value - last.doubt) <= max(SLACK, last.doubt * 0.1)
            if trusted:
                self.flows.pop(key, None)
                last = None
        if not trusted:
            if last is not None:
                last.doubt = max(value, 0)
            return False
        # the steps of a rounded count are no pace
        if comes and last is not None and not count_error(value) and not count_error(last.value):
            since, came = self.flows.get(key, (last.time, 0))
            if now - since > 2 * FLOW_WINDOW:
                since, came = now - FLOW_WINDOW, came * FLOW_WINDOW // (now - since)
            gained = max(value - last.value - made, 0)
            self.flows[key] = (since, came + gained)
            before, span = self.came.get(key, (0, 0.))
            self.came[key] = (before + gained, span + hours)
        self.counts[key] = Count(value, now)
        self.pending.pop(key, None)
        # what the rows still make comes later
        queued = sum(amount for building in self.stations for product, amount in self.rows_left(building, now)
                     if output_key(product) == key)
        if queued:
            self.pending[key] = queued
        return True

    def note_used(self, key, amount):
        """
        An amount this run put to use: the next read is compared with what is left. More than was read came out of the
        batches done since
        """
        count = self.counts.get(key)
        if count is not None:
            left = count.value - int(amount)
            count.value = max(left, 0)
            if left < 0 and key in self.pending:
                self.pending[key] = max(self.pending[key] + left, 0)

    def note_back(self, now=None):
        """
        At the start of a visit: the days nobody came are none a good waited, its marked-up day may have come and gone
        on them. Counted, everything went at the base price on the first visit after four days away.
        """
        now = int(_now(now))
        away = now - self.visits[-1] - AWAY if self.visits else 0
        if away > 0:
            self.waits = {key: int(min(since + away, now)) for key, since in self.waits.items()}

    def note_waiting(self, goods, stock, now=None):
        """
        Args:
            goods (Container[str]): Keys of what may be sold now
            stock (Container[str]): Keys of what was counted: a good in doubt goes on waiting
            now (float):
        """
        now = int(_now(now))
        kept = {key: since for key, since in self.waits.items() if key in goods or key not in stock}
        self.waits = {**dict.fromkeys(goods, now), **kept}

    def note_started(self, building, product, amount, seconds, now=None):
        """
        A batch started in a building.

        Args:
            building (int): HomeBuilding id
            product (int): HomeProduct id
            amount (int):
            seconds (int): Of a piece in the game data
            now (float):
        """
        now = _now(now)
        station = self.stations.setdefault(building, Station())
        if station.until <= now:
            station.queue.clear()
            station.begin = now
        begin = max(station.until, now)
        station.until = begin + int(amount * seconds * station.speed)
        recipe = HomeProduct.find_or_none(product)
        self.crafts = [craft for craft in self.crafts if craft[1] > now - CRAFTS_WINDOW]
        if recipe is not None and recipe.satiety:
            self.crafts.append((begin, station.until, amount * recipe.satiety))
        station.queue.append((product, amount))
        station.time = now
        key = output_key(product)
        if key:
            self.pending[key] = self.pending.get(key, 0) + amount
        if station.free:
            station.free -= 1

    def note_rows(self, building, seconds, rows, now=None):
        """
        The queue of a building.

        Args:
            building (int):
            seconds (list[int]): Of the rows in use, 0 for a done one. Only the one at work shows its own time, a
                waiting row reads as a minute: the end of the queue is counted from the batches started here
            rows (int): Rows of the building
            now (float):
        """
        now = _now(now)
        station = self.stations.setdefault(building, Station())
        if not seconds:
            station.until = min(station.until, now) if station.until else now
            station.queue.clear()
        elif not (active := [left for left in seconds if left]):
            station.until = now
        elif active[0] == ROW_UNREAD:
            station.until = max(station.until, now + max(active))
        elif work := self.queue_work(station, len(active)):
            begun = now - station.begin
            if begun <= PACE_WITHIN and begun + active[0] >= PACE_LEAST:
                # the rows go one after the other: from the first start to the end of the one at work is what these
                # batches take, by the kibo of the station
                station.speed = round(min(max((begun + active[0]) / sum(work[:-len(active) + 1 or None]), 0.1), 2.), 3)
            station.until = int(now + active[0] + sum(work[len(work) - len(active) + 1:]) * station.speed)
        elif len(active) == 1:
            station.until = now + active[0]
        else:
            station.until = max(station.until, now + max(active))
        station.free = max(rows - len(seconds), 0)
        station.time = now

    @staticmethod
    def queue_work(station, active):
        """
        Args:
            station (Station):
            active (int): Rows not done yet

        Returns:
            list[int]: Seconds of each batch of the queue in the game data, [] if the rows are not all known
        """
        recipes = [HomeProduct.find_or_none(product) for product, _ in station.queue]
        if len(recipes) < active or None in recipes:
            return []
        return [recipe.time * amount for recipe, (_, amount) in zip(recipes, station.queue)]

    def note_ribbon(self, building, idle, rows, now=None):
        """
        The ribbon of a building in the list, read in passing. It says if the queue is empty, not for how long a
        working one lasts: of a station known to work its panel said more.

        Args:
            building (int):
            idle (bool): 空闲中, else 工作中
            rows (int): Rows of the building
            now (float):
        """
        now = _now(now)
        station = self.stations.get(building)
        if station is not None and station.until > now:
            return
        if idle:
            station = self.stations.setdefault(building, Station())
            station.until = station.until or now
            station.free, station.seen = rows, now
            station.queue.clear()
        elif station is not None:
            # something the player began
            station.until = now

    def note_empty(self, building, cause='', key='', now=None):
        """
        A place without a queue stands still, or works again (no cause). It counts from when it was first seen so.
        """
        ident = str(building)
        if not cause:
            self.empty.pop(ident, None)
            return
        since = self.empty.get(ident, (_now(now),))[0]
        self.empty[ident] = [int(since), cause, key]

    def note_seeds(self, queue, free, now=None):
        self.seed_queue = [(int(s), int(n)) for s, n in queue]
        self.seed_free = int(free)
        self.seed_time = _now(now)

    def note_board(self, board, now=None):
        self.board = [(int(o), list(h), list(n)) for o, h, n in board]
        self.board_time = _now(now)

    def note_locked(self, key, now=None):
        """
        A recipe the station does not show. One look may be wrong, and a good dish left out for days costs more than a
        second one: only two in a row count.
        """
        self.locked[key] = _now(now) if key in self.locked else 0

    def note_cost(self, reading, seconds):
        """How long a reading took on the device, for the time budget of a visit"""
        mean, n = self.costs.get(reading, (0., 0))
        n = min(n + 1, 20)
        self.costs[reading] = (round(mean + (seconds - mean) / n, 1), n)


def _now(now):
    return int(time.time() if now is None else now)


@cache
def output_key(product):
    """
    Returns:
        str: Key of what a HomeProduct makes, '' for an unknown id
    """
    recipe = HomeProduct.find_or_none(product)
    return key_of(recipe.output) if recipe is not None else ''


def key_of(ref):
    """('common_item', 303007) -> 'common_item:303007'"""
    return f'{ref[0]}:{ref[1]}'
