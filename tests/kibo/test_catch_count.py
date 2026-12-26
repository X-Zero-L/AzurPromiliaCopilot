"""Every kibo that was caught counts, also the first one of a pack whose neighbour is thrown at right after."""
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.testing.screenshot import image

from tasks.kibo import catch
from tasks.kibo.catch import KiboCatchUI
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.kibo import KiboCatch
from tasks.kibo.special_catch import SpecialKiboCatch
from tests.kibo.test_catch import _StubCatchUI, _StubTimer

PULONG = KiboSpecies.find('普隆')


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(catch, 'Timer', _StubTimer)


class PackStub(_StubCatchUI):
    """`locks`: what the lock panel shows at each aim, (catches of the species, rate). `refunded`: aims that miss"""

    def __init__(self, locks, notice=PULONG, refunded=()):
        super().__init__(notice_species=notice)
        self.locks = list(locks)
        self.refunded = refunded
        self.count = 25
        self.quick = []

    def loop(self, skip_first=True):
        yield from range(100)

    def starlink_card_set(self, **kwargs):
        slot = super().starlink_card_set(**kwargs)
        slot.count = self.count
        return slot

    def starlink_card_count(self):
        return self.count

    def starlink_aim(self, quick=False, goal=None, **kwargs):
        self.quick.append(quick)
        self.aim_last, self.aim_low_rate, self.aim_full = None, False, False
        lock = self.locks.pop(0) if self.locks else None
        if lock is None:
            self.aim_progress, self.aim_rate = None, 0.
            return False
        self.aim_progress, self.aim_rate = lock
        self.aim_full = goal is not None and (self.aim_progress or 0) >= goal
        if self.aim_full:
            return False
        self.aim_how = 'ahead'
        if len(self.quick) - 1 not in self.refunded:
            self.count -= 1
        return True

    def run(self, **kwargs):
        result = self.catch(card='blue', reserve=5, throws=kwargs.pop('throws', 5), **kwargs)
        return result, self.caught_times, [row['result'] for row in self.throws_log]


@pytest.mark.parametrize('locks, times, results, count', [
    # Live 12-25, the third camp: 3/5 and then 4/5 on the panel, the first was booked as failed
    # The last one is told by nothing but its rate: counted for the day, the panel shows its number at the next lock
    ([(3, 61.5), (4, 61.5)], 2, ['caught', 'likely'], 4),
    # Live 12-20 12:58: the next of the pack locks at a better rate
    ([(3, 78.2), (4, 85.5)], 2, ['caught', 'likely'], 4),
    ([(3, 57.), (4, 40.)], 1, ['caught', 'hit_failed'], 4),
    ([(2, 57.), (3, 57.), (4, 40.)], 2, ['caught', 'caught', 'hit_failed'], 4),
    # The same number: it broke free and is thrown at again
    ([(3, 57.), (3, 63.9), (3, 68.)], 1, ['hit_failed', 'hit_failed', 'caught'], 4),
    # All five were done before: by the rate, which rises for one that broke free
    ([(5, 85.5), (5, 85.5)], 2, ['caught', 'likely'], 5),
    ([(5, 76.), (5, 91.2)], 1, ['hit_failed', 'caught'], 5),
    # No number on the panel: the first catch of a species gives it one, so the same picture again is no catch
    ([(None, 40.), (None, 40.)], 1, ['hit_failed', 'caught'], 1),
    ([(None, 30.), (None, 30.), (1, 20.)], 1, ['hit_failed', 'hit_failed', 'caught'], 1),
    ([(None, 40.), (None, 43.)], 1, ['hit_failed', 'caught'], 1),
    # A low rate that stays: no proof (code-b 12-25: 4 catches booked for five throws at 20 %)
    ([(5, 20.), (5, 20.), (5, 20.)], 1, ['hit_failed', 'hit_failed', 'caught'], 5),
    ([(None, 3.3), (None, 3.3)], 1, ['hit_failed', 'caught'], 1),
    # The number tells at any rate
    ([(1, 20.), (2, 20.)], 1, ['caught', 'hit_failed'], 2),
    # Another species under the crosshair (live 12-20 12:51), the rate of the throw decides
    # The name may be that of either: no number of a lock is written down for it
    ([(1, 95.9), (3, 30.)], 1, ['caught', 'hit_failed'], 1),
    ([(1, 30.), (3, 95.9)], 1, ['hit_failed', 'caught'], 1),
    ([(1, 95.9), (3, 95.9)], 2, ['caught', 'likely'], 1),
    # Live 12-25 07:38 to 07:41: 普隆 with 5/5, then 磐甲兽, never caught and without a number. It was written as 5 of 5
    ([(5, 0.), (5, 73.8), (None, 53.8), (None, 62.4), (None, 72.4)], 2,
     ['hit_failed', 'caught', 'hit_failed', 'hit_failed', 'likely'], 1),
    ([(None, 72.4), (5, 40.)], 1, ['caught', 'hit_failed'], 1),
    ([(5, 40.), (None, 40.)], 1, ['hit_failed', 'caught'], 1),
    # The name may be that of the first or of the second: one more of it, whatever it had
    ([(1, 95.9), (3, 40.), (4, 40.)], 2, ['likely', 'caught', 'hit_failed'], 1),
])
def test_the_next_lock_tells_what_became_of_a_hit(locks, times, results, count):
    ui = PackStub(locks)
    assert ui.run() == ('caught', times, results)
    assert ui.caught_kibo == PULONG and ui._record.count(PULONG) == count


@image('kibo/starlink_full_beside.webp')
def test_a_species_with_all_five(main: KiboCatchUI):
    assert main.starlink_progress() == 5


@image('kibo/starlink_never_caught.webp')
def test_a_species_never_caught_has_no_number(main: KiboCatchUI):
    assert main.is_target_locked() and main.starlink_progress() is None


@pytest.mark.parametrize('panel, before, after', [
    # A number that was not read makes no species complete, nobody would go there again
    (None, None, 1), (None, 3, 4), (None, 4, 4), (4, 4, 5), (4, None, 5),
])
def test_only_a_number_that_was_read_completes_a_species(panel, before, after):
    ui = PackStub([(panel, 61.5)])
    if before is not None:
        ui._record.counts[PULONG.id] = before
    assert ui.run()[0] == 'caught' and ui._record.count(PULONG) == after


@pytest.mark.parametrize('locks, noted, results, count', [
    # The number of the notice is the one after the first catch, whatever the lock before it said
    ([(None, 61.5)], 5, ['caught'], 5), ([(5, 61.5)], 2, ['caught'], 2),
    # A new species, by the badge of the showcase
    ([(None, 61.5)], 1, ['caught'], 1),
    # Another one with one catch before it, and two of the new species
    ([(1, 57.), (2, 57.), (None, 57.), (1, 40.)], 1, ['caught', 'likely', 'likely', 'hit_failed'], 1),
    ([(None, 57.), (1, 57.), (2, 40.)], 1, ['likely', 'caught', 'hit_failed'], 2),
    ([(3, 61.5), (4, 61.5)], 4, ['caught', 'likely'], 4),
    # The next one of the pack is proven by the lock after it, the notice was that of the one before
    ([(3, 57.), (4, 57.), (5, 40.)], 4, ['caught', 'caught', 'hit_failed'], 5),
])
def test_the_number_on_the_notice_comes_first(locks, noted, results, count):
    ui = PackStub(locks)
    ui._record.counts[PULONG.id] = 4
    notice = ui.handle_catch_notice

    def read():
        if notice():
            ui.caught_count = noted
            return True
        return False

    ui.handle_catch_notice = read
    result, _, seen = ui.run()
    assert (result, seen) == ('caught', results) and ui._record.count(PULONG) == count
    # A 5 is read once more on its codex page
    assert not ui._record.sure and ui._record.unsure() == ({PULONG.id} if count == 5 else set())


def test_a_notice_without_the_progress_names_the_kibo():
    ui = PackStub([(5, 61.5)])
    banner = [True]
    ui.handle_catch_notice = lambda: not ui.in_starlink and bool(banner) and banner.pop()

    def name():
        ui.caught_kibo = PULONG
        return True

    ui.catch_notice_name = name
    assert ui.run()[0] == 'caught' and ui._record.count(PULONG) == 5


def test_nothing_caught_stays_nothing():
    ui = PackStub([(3, 57.), (3, 63.9)], notice=None)
    assert ui.run() == ('missed', 1, ['hit_failed', 'hit_failed'])
    assert ui._record.counts == {}


@pytest.mark.parametrize('rate, thrown', [(44.6, 8), (30., 8), (29.9, 5), (0.7, 5)])
def test_a_good_rate_is_worth_more_throws(rate, thrown):
    # Live 12-25 10:46: 落星猫 left after five throws, two of them came back, at 44.6 % and rising
    ui = PackStub([(None, rate)] * 12, notice=None, refunded=(0, 1))
    ui.loop = lambda skip_first=True: range(400)
    assert ui.run(throws_more=3)[0] == 'missed' and len(ui.throws_log) == thrown
    ui = PackStub([(None, rate)] * 12, notice=None)
    ui.loop = lambda skip_first=True: range(400)
    assert ui.run()[0] == 'missed' and len(ui.throws_log) == 5


def test_a_kibo_that_stands_alone_is_never_judged_by_the_next_lock():
    # A 珍迹 kibo at the same rate again: it broke free
    ui = PackStub([(0, 97.), (0, 97.), (0, 97.)], notice=None)
    ui.CATCH_PACK = False
    assert ui.run(throws=3) == ('missed', 1, ['hit_failed'] * 3)
    assert ui.quick == [False] * 3
    assert not SpecialKiboCatch.CATCH_PACK


def test_likely_without_a_notice_is_no_catch():
    ui = PackStub([(1, 95.9), (3, 30.)], notice=None)
    assert ui.run() == ('missed', 1, ['likely', 'hit_failed'])


@pytest.mark.parametrize('named', [4, None])
def test_a_name_is_looked_for_while_the_notice_is_up(named):
    # Live 12-25 10:55: read as 'e' twice while it glowed, 水岩灵 with 3 of 5 was not written down. One that never
    # becomes the name of a kibo ends with the time for it
    ui = PackStub([(3, 61.5)])
    looks = []

    def notice():
        if ui.in_starlink:
            return False
        looks.append(1)
        if len(looks) == named:
            ui.caught_kibo, ui.caught_count = PULONG, 4
        return True

    ui.handle_catch_notice = notice
    assert ui.run()[0] == 'caught'
    if named:
        assert len(looks) == named and ui._record.counts == {PULONG.id: 4}
    else:
        assert 4 < len(looks) < 60 and ui._record.counts == {}


@pytest.mark.parametrize('end', [{'goal': 4}, {'throws': 2}])
def test_what_ends_it_does_not_hide_a_catch(end):
    ui = PackStub([(3, 61.5), (4, 61.5), (4, 61.5)], refunded=(1,))
    result, times, results = ui.run(**end)
    assert (result, times, results[0]) == ('caught', 1, 'caught')
    assert ui._record.count(PULONG) == 4


def test_the_card_of_a_late_notice_is_taken_off_once():
    ui = PackStub([(3, 61.5)])
    assert ui.run() == ('caught', 1, ['caught'])
    assert ui._stock.counts[1000083] == ui.count == 24


def test_a_throw_that_came_back_is_no_hit():
    ui = PackStub([(3, 61.5), (4, 61.5)], refunded=(0,))
    assert ui.run() == ('caught', 1, ['miss_refunded', 'caught'])
    # A full sweep after a miss, the kibo is still there
    assert ui.quick == [False, False, True]


def test_the_name_is_drawn_after_the_notice():
    ui = PackStub([(3, 61.5)])
    looks = []

    def notice():
        if ui.in_starlink:
            return False
        looks.append(1)
        if len(looks) >= 4:
            ui.caught_kibo = PULONG
        return True

    ui.handle_catch_notice = notice
    assert ui.run()[0] == 'caught' and ui._record.count(PULONG) == 4


def test_what_is_no_name_is_read_again(monkeypatch):
    names = ['', 'e', 'e', '普隆']
    ui = SimpleNamespace(appear=lambda button: True, caught_kibo=None, caught_name='', caught_notice=False,
                         device=SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8)))
    monkeypatch.setattr(catch.Ocr, 'ocr_single_line', lambda self, image: names.pop(0))
    monkeypatch.setattr(catch.DigitCounter, 'ocr_single_line', lambda self, image: (0, 0, 0))
    for _ in range(3):
        assert KiboCatchUI.handle_catch_notice(ui) and ui.caught_kibo is None and not ui.caught_notice
        assert ui.caught_name == ''
    assert KiboCatchUI.handle_catch_notice(ui) and ui.caught_kibo == PULONG and ui.caught_notice
    assert ui.caught_count is None
    assert KiboCatchUI.handle_catch_notice(ui) and not names


@pytest.mark.parametrize('quick, bars, swept', [(False, [], True), (True, [], False), (True, ['bar'], True)])
def test_no_sweep_over_nothing_after_a_hit(monkeypatch, quick, bars, swept):
    done = []
    hold = SimpleNamespace(offset=(0, 0))
    monkeypatch.setattr(catch, 'enemy_bars', lambda image: bars)
    ui = SimpleNamespace(aim_hold=lambda: hold, aim_lock_still=lambda h: False, aim_nudge=lambda h: False,
                         aim_plate=lambda h, offset: False, aim_cancel=lambda h: done.append('cancel'),
                         aim_find=lambda h, sweep: done.append('sweep'), aim_frame=lambda what: None,
                         device=SimpleNamespace(image=None))
    assert not KiboCatchUI.starlink_aim(ui, quick=quick)
    assert done == ['sweep', 'cancel'][not swept:]


def test_the_counters_take_all_of_them():
    added = []
    counter = SimpleNamespace(add=added.append)
    logged = []
    ui = SimpleNamespace(kibo_caught=1, config=SimpleNamespace(
        KiboCaughtToday=counter, KiboCaughtWeek=counter, batch_set=lambda: catch_nothing()),
        kibo_log=SimpleNamespace(add=logged.append, save=lambda: None))
    KiboCatch.kibo_caught_add(ui, 'spot', 2)
    assert ui.kibo_caught == 3 and added == [2, 2] and logged == ['spot']


class catch_nothing:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
