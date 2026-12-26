"""
If the 奇波小屋 is full: then no star-link catches anything. The game tells it by a toast right after the release, the
card stays in her hand. Live 12-25: 30 throws for nothing in one run, and a 闪光 that could not be caught in the next.
"""
import time

from alasio.logger import logger

from module.config.config_file import ConfigFile

# Minutes a sign of a full house counts, by how many came in a row: then the next look or throw may tell anew. A look at
# all houses takes about half a minute, a throw no card
BOX_FULL_MINUTES = (30, 60, 120)
# Every how many signs a throw is let through although the houses look full: a number read wrong stays wrong at the next
# look, and nothing else would tell. A throw into a full house costs no card
BOX_FULL_TRY = 3
# Minutes until a task that wants to catch asks again
BOX_FULL_DELAY = 120
# Hours a count of all houses tells how many places are free, with what came in since: that of 奇波盘点, once a day,
# else that of the first run that asks (kibo_room_unknown). What the player or a gift of the game put in is not known
FILL_HOURS = 30
# Days an exact count lets the shorter one do, see KiboBox.box_free_least(): the dashboard shows the exact one
EXACT_DAYS = 7
# Places of SpecialKibo.KeepRoom that first catches and hatched eggs leave free as well. On 12-26 they had taken all of
# them, and a special kibo seen seven minutes later could not be caught
SPECIAL_ROOM = 1
LAST_ROOM_TEXT = ('奇波小屋最后一个空位只留给特殊奇波和珍迹 / '
                  'The last place of the kibo house is only for special and 珍迹 kibo')
# With this many places left nothing goes in any more that only makes a number: the catches of the daily and the weekly
# target, and eggs of species star-linked before. On 12-25 they took the places the first catches of the evening needed
NUMBER_ROOM = 20
# The player may have been in the game before APC was started
STARTED = time.time()


class KiboBoxFull:
    """
    config/<config>.kibo_box_full.json: {'full', 'told', 'signs', 'waiting', 'called', 'came', 'kept',
    'looked', 'least'}

    full: If it is full, as far as is known
    told: Unix time of the last sign
    signs: How many there were without a catch in between, a wrong look at the houses included
    waiting: The special kibo that could not be caught for it, for the message to the player, '' if none
    called: If 奇波盘点 had its call for it, see Scheduler._kibo_box_full()
    came: Unix times of the kibo that came in, caught or hatched, for as long as a count of the houses is used
    kept: If the player was told that the last places are kept, see kibo_room_kept()
    looked: Unix time the houses were last counted for that, see kibo_box_room(), also of a count that failed
    least: {'time', 'free'} of a count that ended once enough places were seen: at least so many were free. {} once
        the houses are counted again
    """

    def __init__(self, file, readonly=False):
        self.file = file
        self.readonly = readonly
        data = file.load() if not readonly and file.exists() else {}
        self.full = bool(data.get('full'))
        self.told = float(data.get('told') or 0)
        self.signs = int(data.get('signs') or 0)
        self.waiting = str(data.get('waiting') or '')
        self.called = bool(data.get('called'))
        self.came = [int(at) for at in data.get('came') or ()]
        self.kept = bool(data.get('kept'))
        self.looked = int(data.get('looked') or 0)
        self.least = dict(data.get('least') or {})

    @classmethod
    def for_config(cls, config):
        return cls(ConfigFile(config, 'kibo_box_full'), readonly=bool(getattr(config, 'is_template_config', False)))

    def is_recent(self, now=None):
        """
        Returns:
            bool: If the last sign still counts. A clock that was set back ends it too
        """
        now = time.time() if now is None else now
        minutes = BOX_FULL_MINUTES[min(max(self.signs, 1), len(BOX_FULL_MINUTES)) - 1]
        return self.told >= STARTED and 0 <= now - self.told < minutes * 60

    def add(self, now=None):
        """A sign that it is full"""
        self.full, self.told = True, time.time() if now is None else now
        self.signs += 1
        self.save()

    def room(self, caught=False):
        """
        Args:
            caught (bool): If a catch told it. A look at the houses can be wrong, the signs before it stay counted
        """
        if not self.full and not (caught and self.signs):
            return
        logger.info('奇波小屋有空位了，继续抓奇波 / There is room for kibo again')
        self.full, self.waiting, self.called = False, '', False
        if caught:
            self.signs = 0
        self.save()

    def came_in(self, count=1, now=None):
        """
        Args:
            count (int): Kibo that were caught or hatched just now
        """
        now = int(time.time() if now is None else now)
        self.came = [at for at in self.came if now - at < FILL_HOURS * 3600] + [now] * count
        self.save()

    def wait(self, label):
        """
        Args:
            label (str): A special kibo that is left where it is, e.g. 闪光奇波 库库尔
        """
        if self.full and label != self.waiting:
            self.waiting = label
            self.save()

    def save(self):
        if not self.readonly:
            self.file.save({name: getattr(self, name) for name in (
                'full', 'told', 'signs', 'waiting', 'called', 'came', 'kept', 'looked', 'least')})


def kibo_box_is_full(config, old=False, ordinary=False) -> bool:
    """
    No look at the game, for the middle of a run.

    Args:
        old (bool): If a sign counts too that is not recent, or that a throw is to prove, see kibo_box_room(). For a
            珍迹: it is hit before the first card, so there must be room for sure
        ordinary (bool): For a kibo that is not special: the last place is not for it, see kibo_room_special()

    Returns:
        bool: If the house is known to be full
    """
    record = KiboBoxFull.for_config(config)
    return record.full and (old or record.is_recent()) or ordinary and kibo_room_special(config)


def kibo_box_fill(config) -> dict:
    """
    Returns:
        dict[str, int]: The last count of all houses, BoxRecord.fill
    """
    file = ConfigFile(config, 'kibo_box')
    return file.exists() and file.load().get('fill') or {}


def kibo_box_free(config, now=None):
    """
    No look at the game.

    Returns:
        int | None: Places left in all houses: by the last count of them, less the kibo that came in since. After a
            count that ended early there may be more. None if there is no count of the last FILL_HOURS, if so many came
            in since that an early end tells little any more, or if the next throw is to tell, see kibo_box_room()
    """
    record = KiboBoxFull.for_config(config)
    if record.full and not record.told:
        return None
    if record.full and record.is_recent(now):
        return 0
    fill = kibo_box_fill(config)
    now = time.time() if now is None else now
    short = kibo_box_seen_part(config)
    counted = record.least if short else fill
    if not counted or not 0 <= now - counted['time'] < FILL_HOURS * 3600:
        return None
    free = counted['free'] if short else counted['capacity'] - counted['occupied']
    free -= sum(at >= counted['time'] for at in record.came)
    # At the places that are kept it counts as few: one long run may bring in more than a count that ended early saw
    if short and kibo_room_setting(config) < free <= kibo_room_wanted(config):
        return None
    return max(free, 0)


def kibo_box_seen_part(config) -> bool:
    """
    Returns:
        bool: If kibo_box_free() goes by a count that ended early: there may be more places
    """
    return KiboBoxFull.for_config(config).least.get('time', 0) > kibo_box_fill(config).get('time', 0)


def kibo_room_setting(config) -> int:
    """
    Returns:
        int: SpecialKibo.KeepRoom
    """
    return getattr(getattr(config, 'SpecialKibo', None), 'KeepRoom', 0)


def kibo_room_wanted(config) -> int:
    """
    Returns:
        int: With more free places than this nothing is kept, whatever the run
    """
    return max(kibo_room_setting(config), NUMBER_ROOM)


def kibo_room_kept(config, least=0) -> bool:
    """
    SpecialKibo.KeepRoom: the last places of the house are for special kibo, 珍迹 and the first catch of a species. On
    12-25 a full house cost two hours for a 闪光.

    Args:
        config (Config):
        least (int): Places kept from this one if the setting is lower, NUMBER_ROOM. With the setting at 0 none are

    Returns:
        bool: If no more than those are left. False if it is not known how many are
    """
    keep = kibo_room_setting(config)
    if not keep:
        return False
    free = kibo_box_free(config)
    return free is not None and free <= max(keep, least)


def kibo_room_special(config) -> bool:
    """
    Returns:
        bool: If no more than SPECIAL_ROOM of the kept places are left, for special kibo and 珍迹 alone. False if it is
            not known how many are left, or if the player keeps none
    """
    keep = kibo_room_setting(config)
    free = kibo_box_free(config) if keep else None
    return free is not None and free <= SPECIAL_ROOM


def kibo_room_unknown(config) -> bool:
    """
    Returns:
        bool: If places are kept and it is not known how many are left: kibo_box_room(kept=True) counts them then. Only
            奇波盘点 did before, and with that task off nothing was ever kept: on 12-25 20:38 the house was full, and a
            星彩 one was left standing three times
    """
    return bool(kibo_room_setting(config)) and kibo_box_free(config) is None \
        and not KiboBoxFull.for_config(config).full


def kibo_box_room(ui, kept=False, least=0) -> bool:
    """
    Before a run that wants to catch. Costs nothing unless the house is known to be full.

    Args:
        ui (UI):
        kept (bool): For a run that leaves the last places to special kibo, see kibo_room_kept(). While they are kept
            all houses are counted anew every BOX_FULL_DELAY minutes: the player may have made room. They are counted
            too if there is no count of the last FILL_HOURS. The count ends early if many places are free
        least (int): See kibo_room_kept()

    Returns:
        bool: False if the house is full. True also if the houses could not be looked at, and at every BOX_FULL_TRY-th
            sign: then the first throw tells, and that costs no card

    Pages:
        in: Any
        out: Any, page_main after a look
    """
    record = KiboBoxFull.for_config(ui.config)
    if record.full and record.is_recent():
        logger.warning('奇波小屋满了，不去抓奇波，等你腾出位置 / '
                       'The kibo house is full, nothing is caught until there is room')
        return False
    kept = kept and (kibo_room_kept(ui.config, least) or kibo_room_unknown(ui.config))
    exact = kibo_box_fill(ui.config).get('time', 0) if kept else 0
    if not record.full:
        # What came in used up the places of a count that ended early: how many are left has to be known at once
        used_up = kept and kibo_box_seen_part(ui.config)
        if not kept or not used_up and time.time() - max(exact, record.looked) < BOX_FULL_DELAY * 60:
            return True
    from tasks.base.page import page_kibo
    from tasks.kibo.box import KiboBox
    from tasks.kibo.box_inspector import PET_BOX_LIMIT
    box = KiboBox(ui.config, device=ui.device)
    start = int(time.time())
    if kept:
        # Before the way: a page that does not open is not tried again by the next run either, no catch needs it
        record.looked, record.least = start, {}
        record.save()
    ui.ui_ensure(page_kibo)
    free = None
    if kept and 0 <= start - exact < EXACT_DAYS * 86400:
        free = box.box_free_least(kibo_room_wanted(ui.config) + PET_BOX_LIMIT)
        if free is not None:
            record.least = {'time': start, 'free': free}
            record.save()
    if free is None:
        free = box.box_count() if kept else box.box_free_look()
    ui.ui_goto_main()
    if free is None:
        logger.warning('KiboBox: the houses could not be looked through, the next throw tells if there is room')
        return True
    if free:
        record.room()
        return True
    record.add()
    if record.signs % BOX_FULL_TRY:
        return False
    record.told = 0.
    record.save()
    logger.info('KiboBox: the houses look full again, a throw is to prove it')
    return True
