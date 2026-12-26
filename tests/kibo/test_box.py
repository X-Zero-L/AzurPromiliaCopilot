import json
import re
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.base.image.imfile import image_load
from alasio.testing.screenshot import image

from module.base.lang import set_game_lang
from module.config.config import Config
from module.config.config_file import ConfigFile
from tasks.base.page import page_kibo
from tasks.base.ui import UI
from tasks.kibo import box as box_module
from tasks.kibo import box_full, box_inspector
from tasks.kibo.box import INVENTORY_DAYS, KiboBox, species_named
from tasks.kibo.box_inspector import KIBO_BOX_NEXT, KIBO_BOX_PREV, KiboBoxInspector
from tasks.kibo.box_full import KiboBoxFull, kibo_box_free, kibo_box_room, kibo_room_unknown
from tasks.kibo.box_record import BoxRecord
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.release import needed_families
from tests.home.test_sale import collection
from tests.conftest import MemoryFile
from tests.kibo.test_box_inspector import BoxSim, SimBox, plain
from tests.sim import SimDevice

ROOT = Path(__file__).resolve().parents[2]
WOLF = KiboSpecies.find('迅狼').id


class HouseSim(BoxSim):
    """Several houses of kibo; `self.kibo` is the one on screen"""

    def __init__(self, clock, houses, monkeypatch, **kwargs):
        self.houses, self.house = None, 1
        super().__init__(clock, {}, monkeypatch=monkeypatch, **kwargs)
        self.houses = {n: {slot: list(p) for slot, p in rows.items()} for n, rows in houses.items()}
        self.scores = {}
        self.locks = []
        # The game forgets the selection when the house is turned
        self.forgets = False
        monkeypatch.setattr('tasks.kibo.box_inspector.box_occupied_slots', lambda img: sorted(self.kibo))
        for module in ('tasks.kibo.box_inspector.', 'tasks.kibo.box.'):
            monkeypatch.setattr(module + 'kibo_slot_is_locked', lambda img, r, c: (self.house, r, c) in self.locks)
            monkeypatch.setattr(module + 'kibo_slot_score', lambda img, r, c: self.score(r, c))
            monkeypatch.setattr(module + 'kibo_slot_has_crown', lambda img, r, c: False)
        monkeypatch.setattr('tasks.kibo.box_inspector.kibo_panel_score',
                            lambda img: self.score(*self.shown) if self.shown else 0)
        monkeypatch.setattr('tasks.kibo.box_inspector.release_page_scores',
                            lambda img: sorted(self.score_of(*key) for key in self.picked))

    @property
    def kibo(self):
        return self.houses[self.house] if self.houses else {}

    @kibo.setter
    def kibo(self, value):
        pass

    def key(self, slot):
        return self.house, *slot

    def let_go(self):
        for house, *slot in self.picked:
            self.houses[house].pop(tuple(slot))
        self.picked, self.release, self.dialog = [], False, 'reward'

    def score(self, row, col):
        return self.score_of(self.house, row, col)

    def score_of(self, house, row, col):
        return self.scores.get((house, row, col), 1000 + 10 * row + col)


class Box(SimBox, KiboBox):
    def box_index(self):
        return self.device.house

    def box_turn(self, button, index):
        self.device.house += 1 if button.name == 'KIBO_BOX_NEXT' else -1
        self.device.shown = self.device.selected = None
        if self.device.forgets:
            self.device.picked = []
        return self.device.house

    def box_fill_scan(self):
        return {n: len(rows) for n, rows in self.device.houses.items()}

    def box_lock_current(self):
        self.device.locks.append((self.device.house, *self.device.selected))
        return True

    def ui_ensure(self, page):
        pass

    def ui_goto_main(self):
        pass


@pytest.fixture
def make(clock, monkeypatch, tmp_path):
    def go(houses, families=(), **settings):
        device = HouseSim(clock, houses, monkeypatch)
        config = Config('template')
        monkeypatch.setattr(type(config), 'task_delay', lambda self, **kw: None, raising=False)
        monkeypatch.setattr(BoxRecord, 'for_config',
                            classmethod(lambda cls, c: cls(ConfigFile('apc', 'kibo_box', folder=str(tmp_path)))))
        monkeypatch.setattr(box_module, 'needed_families', lambda c: None if families is None else frozenset(families))
        for key, value in {'ReservePerSpecies': 1, **settings}.items():
            setattr(config.KiboBox, key, value)
        main = Box(config, device=device)
        main.device.screenshot()
        return main
    return go


def row(count, **changes):
    return {(0, c): [plain(**changes)] for c in range(count)}


def count(main):
    return sum(len(rows) for rows in main.device.houses.values())


class TestInventory:
    def test_houses_are_spread_over_the_runs(self, make):
        main = make({1: row(2), 2: row(1), 3: {}}, BoxPages=1)
        main.run()
        record = BoxRecord.for_config(main.config)
        assert set(record.times) == {1} and len(record.kibo) == 2
        main.run()
        main.run()
        record = BoxRecord.for_config(main.config)
        assert set(record.times) == {1, 2, 3} and len(record.kibo) == 3
        reads = len(main.device.reads)
        main.run()
        assert len(main.device.reads) == reads, 'no house is due'

    @pytest.mark.parametrize('wanted, is_open', [(True, True), (True, False), (False, True)])
    def test_training_comes_after_the_look(self, make, monkeypatch, wanted, is_open):
        """KiboGrow waited for the look of today, only while 潜能训练 is on and open"""
        main, called = make({1: row(2)}), []
        monkeypatch.setattr(box_module, 'training_open', lambda config: is_open)
        monkeypatch.setattr(main.config, 'cross_get', lambda task, group, arg, default=None: (
            wanted if arg == 'Training' else default))
        monkeypatch.setattr(main.config, 'task_call', lambda task, force_call: called.append((task, force_call)))
        main.run()
        assert called == [('KiboGrow', False)] * (wanted and is_open)

    def test_a_known_score_is_not_read_again(self, make):
        main = make({1: row(3)})
        main.run()
        record = BoxRecord.for_config(main.config)
        record.times[1] = 0
        record.save()
        main.device.reads.clear()
        main.device.scores[1, 0, 2] = 2222
        main.run()
        assert main.device.reads == [(0, 2)]

    def test_valuable_kibo_are_locked_and_plain_ones_are_not(self, make):
        shiny = plain(species_name='异色迅狼', is_shiny=True)
        main = make({1: {(0, 0): [plain()], (0, 1): [shiny], (0, 2): [plain()]}})
        main.run()
        assert main.device.locks == [(1, 0, 1)]
        assert main.config.KiboBoxValuable.Value == 1
        main = make({1: {(0, 0): [plain(is_shiny=True)]}}, AutoLockPrecious=False)
        main.run()
        assert main.device.locks == []


class TestStrategy:
    def test_off_never_opens_the_release_mode(self, make):
        main = make({1: row(5)})
        main.box_release_open = lambda: pytest.fail('放生 opened')
        main.run()
        assert count(main) == 5

    def test_preview_never_releases(self, make):
        main = make({1: row(5)}, ReleaseMode='preview')
        main.box_safe_release = lambda *a, **kw: pytest.fail('released')
        for _ in range(3):
            main.run()
        assert count(main) == 5 and main.device.confirm_taps == 0

    def test_a_full_house_has_room_after_a_release(self, make, monkeypatch, kibo_box_file):
        monkeypatch.setattr(box_module, 'PET_BOX_LIMIT', 5)
        main = make({1: row(5)}, ReleaseMode='always', ReleasePerRun=2)
        main.releases = True
        for left, full in ((5, True), (3, False)):
            main.run()
            assert (count(main), KiboBoxFull(kibo_box_file).full) == (left, full)

    def test_a_count_that_was_cut_short_is_no_full_house(self, make, monkeypatch, kibo_box_file):
        monkeypatch.setattr(box_module, 'PET_BOX_LIMIT', 5)
        for cut in (True, False):
            main = make({1: row(5)})
            main.box_fill_scan, main.box_cut = lambda: {1: 5}, cut
            main.run()
            assert KiboBoxFull(kibo_box_file).full != cut
            assert (main.config.KiboBoxFill.Value == 5) != cut
            assert bool(BoxRecord.for_config(main.config).fill) != cut

    def test_the_first_run_of_new_settings_only_lists(self, make):
        main = make({1: row(5)}, ReleaseMode='always', ReleasePerRun=2)
        main.releases = True
        main.run()
        assert count(main) == 5
        main.run()
        assert count(main) == 3
        main.config.KiboBox.ReleaseGrade = 'A'
        main.run()
        assert count(main) == 3
        # off and on again is a new start
        main.config.KiboBox.ReleaseMode = 'off'
        main.run()
        main.config.KiboBox.ReleaseMode = 'always'
        main.run()
        assert count(main) == 3
        main.run()
        main.run()
        assert count(main) == 1, 'one of the species stays'
        assert len(BoxRecord.for_config(main.config).gone) == 4

    def test_nothing_goes_until_it_is_proven(self, make):
        main = make({1: row(5), 2: row(5)}, ReleaseMode='always')
        for _ in range(3):
            main.run()
        # the page 放生确认 was seen and left by 取消
        assert main.device.confirm_taps and count(main) == 10
        assert not BoxRecord.for_config(main.config).gone and not main.device.stray

    def test_one_page_for_several_houses(self, make):
        main = make({1: row(3), 2: row(3), 3: row(3)}, ReleaseMode='always')
        main.releases = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2, 3) for c in range(3)}
        main.run()
        main.run()
        assert main.device.ok_taps == 1 and count(main) == 1 and not main.device.stray
        record = BoxRecord.for_config(main.config)
        assert len(record.gone) == 8 and len(record.kibo) == 1

    def test_a_selection_that_is_lost_cancels(self, make):
        main = make({1: row(2), 2: row(2)}, ReleaseMode='always')
        main.releases = main.device.forgets = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(2)}
        main.run()
        main.run()
        assert not main.device.confirm_taps and count(main) == 4 and not main.device.release

    def test_no_more_a_day_than_rewards(self, make, monkeypatch):
        monkeypatch.setattr('tasks.kibo.box_record.RELEASE_REWARDS', 3)
        main = make({1: row(6)}, ReleaseMode='always')
        main.releases = True
        for left in (6, 3, 3):
            main.run()
            assert count(main) == left
        assert main.device.ok_taps == 1 and main.device.confirm_taps == 1
        # The next day
        monkeypatch.setattr('tasks.kibo.box_record.server_day', lambda now=None: '2099-01-01' if now is None else '')
        main.run()
        assert count(main) == 1

    def test_a_page_with_less_rewards_ends_the_day(self, make):
        main = make({1: row(6)}, ReleaseMode='always')
        main.releases, main.device.rewards = True, 2
        for _ in range(3):
            main.run()
        # The first run lists, the second one sees the page, the third one does not open it any more
        assert count(main) == 6 and main.device.confirm_taps == 1 and not main.device.ok_taps
        assert BoxRecord.for_config(main.config).reward_day
        main.config.KiboBox.ReleaseRewardLimit = False
        for left in (6, 1):
            # Another setting: listed once more before it counts
            main.run()
            assert count(main) == left

    def test_the_day_it_is_opened_only_lists(self, make):
        main = make({1: row(4)}, ReleaseMode='always')
        for _ in range(2):
            main.run()
        assert main.device.confirm_taps == 1
        main.releases = True
        main.run()
        assert count(main) == 4 and main.device.confirm_taps == 1
        main.run()
        assert count(main) == 1

    def test_open_for_one_config_alone(self, make, monkeypatch, tmp_path):
        """By a file made by hand, for the config it names, and closed again without it"""
        monkeypatch.setattr(box_inspector, 'ConfigFile', lambda c, name: ConfigFile(c, name, folder=str(tmp_path)))
        main = make({1: row(4)}, ReleaseMode='always')
        file = tmp_path / f'{main.config.config_name}.release_open.json'
        good = json.dumps({'version': 1, 'config': main.config.config_name})
        for content in (None, '{}', '{"config": "other"}', '{"config": ', '[]', good.replace('1', '2')):
            if content is not None:
                file.write_text(content, encoding='utf-8')
            assert not box_inspector.release_open(main.config), content
            main.run()
        assert count(main) == 4 and not main.device.ok_taps
        file.write_text(good, encoding='utf-8')
        # The first run lists, as after any change
        for left in (4, 1):
            main.run()
            assert count(main) == left
        assert file.read_text(encoding='utf-8') == good
        file.unlink()
        assert not box_inspector.release_open(main.config)
        file.write_text(good, encoding='utf-8')
        monkeypatch.setattr(box_inspector, 'game_lang', lambda: 'jp')
        assert not box_inspector.release_open(main.config)

    def test_nobody_writes_the_file_that_opens_it(self):
        names = [path.name for folder in ('module', 'tasks', 'deploy') for path in (ROOT / folder).rglob('*.py')
                 if re.search(r"""['"./]release_open\b['".]""", path.read_text(encoding='utf-8'))]
        assert names == ['box_inspector.py']
        source = (ROOT / 'tasks/kibo/box_inspector.py').read_text(encoding='utf-8')
        assert source.count("'release_open'") == 1 and '.save(' not in source

    def test_nothing_more_after_another_kibo_was_gone(self, make):
        rows = {(r, c): [plain()] for r in range(3) for c in range(6)}
        main = make({1: rows}, ReleaseMode='always', ReleasePerRun=15)
        main.releases = True
        main.device.let_go, let_go = lambda: (main.device.houses[1].pop((2, 5)), let_go()), main.device.let_go
        main.run()
        main.run()
        assert main.device.ok_taps == 1 and count(main) == 7
        assert len(BoxRecord.for_config(main.config).gone) == 11

    def test_a_release_that_breaks_off(self, make):
        """An exception behind 确认: the next run looks through the house first, nothing gone is still counted"""
        main = make({1: row(3), 2: row(3)}, ReleaseMode='always')
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(3)}
        main.releases, main.device.breaks = True, RuntimeError('lost')
        main.run()
        with pytest.raises(RuntimeError):
            main.run()
        assert count(main) == 1
        record = BoxRecord.for_config(main.config)
        assert len(record.kibo) == 6 and sorted(record.due([1, 2], INVENTORY_DAYS)) == [1, 2]
        main.run()
        assert len(BoxRecord.for_config(main.config).kibo) == 1 and main.device.ok_taps == 1

    def test_a_house_not_reached_after_a_release(self, make):
        main = make({1: row(3), 2: row(3)}, ReleaseMode='always')
        main.releases = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(3)}
        goto = main.box_goto
        main.box_goto = lambda house: not (main.device.ok_taps and house == 1) and goto(house)
        main.run()
        main.run()
        record = BoxRecord.for_config(main.config)
        assert main.release_state == 'wrong' and count(main) == 1
        # House 1 was not seen, so its three are still recorded, and both houses are due
        assert [k.house for k in record.kibo] == [1, 1, 1, 2]
        assert set(record.due([1, 2], INVENTORY_DAYS)) == {1, 2}
        main.box_goto = goto
        main.run()
        assert len(BoxRecord.for_config(main.config).kibo) == 1 and main.device.ok_taps == 1

    def test_every_house_is_looked_through_before_a_release(self, make):
        """The best one was given away since the last look: what stays in its place does not go"""
        good = {(0, 0): [plain(stats={k: 'B' for k in ('hp', 'atk', 'def', 'mdef', 'crit', 'spd')})]}
        main = make({1: good, 2: row(1), 3: row(3)}, ReleaseMode='always', ReservePerSpecies=4)
        main.releases = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2, 3) for c in range(3)}
        main.run()
        assert main.config.KiboBox.ReleasePreviewed
        main.device.houses[1].clear()
        reads = len(main.device.reads)
        main.run()
        assert count(main) == 4 and not main.device.confirm_taps
        # Known by their scores, nothing was read again
        assert len(main.device.reads) == reads

    def test_a_house_that_was_not_counted(self, make):
        """The count ended early, or left one out in the middle"""
        for out in (3, 2):
            main = make({1: row(3), 2: row(3), 3: row(3)}, ReleaseMode='always', ReservePerSpecies=1)
            main.releases = True
            main.run()
            scan = main.box_fill_scan
            main.box_fill_scan = lambda: {n: c for n, c in scan().items() if n != out}
            for _ in range(2):
                main.run()
            assert count(main) == 9 and not main.device.confirm_taps
            # What is recorded of it is not lost either
            assert set(BoxRecord.for_config(main.config).houses) == {1, 2, 3}

    def test_the_count_is_kept(self, make):
        """The free places are asked for elsewhere: only a whole count, and what surely went taken off"""
        def filled():
            return BoxRecord.for_config(main.config).fill
        main = make({1: row(3), 2: row(3)}, ReleaseMode='always')
        main.releases = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(3)}
        before = int(time.time())
        main.run()
        first = filled()
        assert (first['occupied'], first['capacity']) == (6, 60) and before <= first['time'] <= time.time()
        scan = main.box_fill_scan
        main.box_fill_scan = lambda: {1: 3}
        main.run()
        assert filled() == first, 'house 2 was left out'
        main.box_fill_scan = scan
        main.run()
        assert count(main) == 1 and filled()['occupied'] == 1 and filled()['capacity'] == 60

    def test_only_counted(self, make):
        """For the places kept for special kibo: no kibo is looked at"""
        def filled():
            return BoxRecord.for_config(main.config).fill
        main = make({1: row(3), 2: row(3)})
        main.run()
        reads = len(main.device.reads)
        # The player let one go
        main.device.houses[1].popitem()
        assert main.box_count() == 55 and (filled()['occupied'], filled()['capacity']) == (5, 60)
        assert len(main.device.reads) == reads and len(BoxRecord.for_config(main.config).houses[1]) == 3
        first = filled()
        for scan in ({}, {1: 1}):
            main.box_fill_scan = lambda: scan
            assert main.box_count() is None and filled() == first

    def test_a_house_counted_short(self, make):
        """12-23: houses of 30 counted as 17, 18 and 25. That is no room"""
        def occupied():
            return BoxRecord.for_config(main.config).fill.get('occupied')
        # Known: fewer than recorded
        main = make({1: row(3), 2: row(4)})
        main.run()
        main.box_fill_scan = lambda: {1: 1, 2: 4}
        main.run()
        assert occupied() == 7
        # Really fewer
        main.device.houses[1].popitem()
        main.run()
        assert occupied() == 6
        # Not known: more of them on the look at the house
        main = make({1: row(3), 2: row(4), 3: row(5)})
        main.box_fill_scan = lambda: {1: 3, 2: 4, 3: 2}
        main.run()
        assert occupied() == 12

    def test_a_house_that_does_not_stand_still(self, make):
        main = make({1: row(3)}, BoxPages=1)
        main.box_unsteady, main.box_fill_scan = {1}, lambda: {1: 2}
        for still in (False, True):
            def slots():
                main.slots_steady = still
                return [(0, 0), (0, 1), (0, 2)]
            main.box_slots_still = slots
            main.run()
            # Not kept as long as nobody can tell
            assert BoxRecord.for_config(main.config).fill.get('occupied') == (3 if still else None)

    def test_the_count_after_a_release_nobody_understands(self, make):
        rows = {(r, c): [plain()] for r in range(2) for c in range(6)}
        main = make({1: rows}, ReleaseMode='always')
        main.releases = True
        main.device.let_go, let_go = lambda: (main.device.houses[1].pop((1, 5)), let_go()), main.device.let_go
        main.run()
        main.run()
        assert main.release_state == 'wrong' and count(main) == 1
        assert BoxRecord.for_config(main.config).fill['occupied'] == 12

    def test_pills_of_the_whole_house(self, make):
        main = make({1: row(4)}, ReleaseMode='always', ReleasePerRun=1)
        main.device.pills = {(0, 3): '编队中', (0, 2): '家园中'}
        main.run()
        record = BoxRecord.for_config(main.config)
        assert [(k.used, k.working) for k in record.kibo] == [
            (False, False), (False, False), (False, True), (True, False)]

    def test_the_marks_stay(self, make, monkeypatch):
        """
        12-25 22:20: the look right before the release forgot who works, one of them took the place of a kibo that
        could go
        """
        main = make({1: row(4), 2: row(4)}, ReleaseMode='always', ReleasePerRun=2)
        main.releases = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(4)}
        marks = {(1, 0, 0): '家园中', (2, 0, 1): '编队中'}
        TestMarks.by_house(main, monkeypatch, marks)
        main.run()
        main.run()
        gone = {slot for h in (1, 2) for slot in ((h, 0, c) for c in range(4)) if slot[1:] not in main.device.houses[h]}
        assert gone == {(1, 0, 1), (1, 0, 2)}
        # An ordinary look at a house does not see them and leaves them alone
        record = BoxRecord.for_config(main.config)
        record.times = {1: 0, 2: 0}
        record.save()
        main.config.KiboBox.ReleaseMode = 'off'
        main.run()
        assert {k.slot: (k.used, k.working) for k in BoxRecord.for_config(main.config).kibo if k.used or k.working} == {
            (1, 0, 0): (False, True), (2, 0, 1): (True, False)}

    def test_the_next_one_takes_the_place(self, make):
        """One of the plan reads differently the second time"""
        rows = {(0, c): [plain()] for c in range(5)}
        rows[0, 0] = [plain(), plain(level=3)]
        main = make({1: rows}, ReleaseMode='always', ReleasePerRun=2)
        main.run()
        assert BoxRecord.for_config(main.config).at(1, 0, 0).reads == 1
        assert [k.reads for k in BoxRecord.for_config(main.config).kibo] == [1, 2, 2, 1, 1]

    def test_a_page_with_somebody_else_ends_the_run(self, make):
        """Also the pages after it: the next run looks at everything again"""
        rows = {(r, c): [plain()] for r in range(3) for c in range(6)}
        main = make({1: rows}, ReleaseMode='always', ReleasePerRun=15)
        main.releases = True
        main.run()
        was = box_inspector.release_page_scores
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(box_inspector, 'release_page_scores', lambda image: [*was(image), 1025])
            main.run()
        assert count(main) == 18 and main.device.confirm_taps == 1 and not main.device.ok_taps
        assert main.release_state == 'differs' and main.config.KiboBox.ReleaseMode == 'always'
        main.run()
        assert count(main) == 3

    def test_the_player_hears_of_it_when_it_goes_on(self, make, monkeypatch):
        sent = []
        monkeypatch.setattr('module.notify.send', lambda config, *message: sent.append(message))
        main = make({1: row(5)}, ReleaseMode='always')
        main.releases = True
        main.run()
        scores = box_inspector.release_page_scores
        monkeypatch.setattr(box_inspector, 'release_page_scores', lambda image: [1])
        for told in (0, 0, 1, 1):
            main.run()
            assert len(sent) == told and count(main) == 5
        assert sent[0][:2] == ('need_you', '自动放生没有放生') and '连续 3 次' in sent[0][2][0]
        monkeypatch.setattr(box_inspector, 'release_page_scores', scores)
        main.run()
        assert count(main) == 1 and BoxRecord.for_config(main.config).differs == 0

    def test_a_question_instead_of_the_page(self, make):
        main = make({1: row(5)}, ReleaseMode='always')
        main.releases, main.device.asks_first = True, '其中包括高等级奇波'
        main.run()
        main.run()
        assert count(main) == 5 and main.config.KiboBox.ReleaseMode == 'preview'

    def test_a_question_ends_it_until_the_player_looks(self, make):
        main = make({1: row(5)}, ReleaseMode='always')
        main.releases = True
        main.run()
        main.device.asks = [(0, 1)]
        for _ in range(3):
            main.run()
        assert count(main) == 5 and not main.device.confirm_taps and main.config.KiboBox.ReleaseMode == 'preview'

    def test_nothing_goes_without_the_marks_of_every_house(self, make):
        """The partners of a low-level kibo that is carried are only known by its mark"""
        for lost in ('mode', 'house'):
            main = make({1: row(3), 2: row(3)}, ReleaseMode='always')
            main.releases = True
            main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(3)}
            main.run()
            is_open, goto = main.box_release_open, main.box_goto
            if lost == 'mode':
                main.box_release_open = lambda: False
            else:
                main.box_goto = lambda house: not (main.device.release and house == 2) and goto(house)
            main.run()
            assert count(main) == 6 and not main.device.confirm_taps, lost
            main.box_release_open, main.box_goto = is_open, goto
            main.run()
            assert count(main) == 1, lost

    def test_a_new_kibo_that_is_carried(self, make, monkeypatch):
        """Read by the ordinary look, its mark comes from the one before"""
        main = make({1: row(3), 2: row(3)}, ReleaseMode='always', ReservePerSpecies=5)
        main.releases = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(3)}
        main.run()
        main.device.scores[2, 0, 0], main.device.houses[2][0, 0] = 999, [plain(level=9)]
        main.device.scores[1, 0, 0], main.device.houses[1][0, 0] = 998, [plain(level=9)]
        TestMarks.by_house(main, monkeypatch, {(2, 0, 0): '出战中'})
        del main.device.houses[2][0, 1]
        record = BoxRecord.for_config(main.config)
        assert main.box_look_through(record, {1: 3, 2: 2})
        assert record.at(1, 0, 0).level == 9 and not record.at(1, 0, 0).used and record.at(2, 0, 0).used

    def test_a_gold_factor_under_another_name(self, make):
        """The name was misread the same way twice, the colour of the chip tells"""
        main = make({1: {**row(4), (1, 0): [plain(has_gold_factor=True)]}}, ReleaseMode='always')
        main.releases = True
        for _ in range(3):
            main.run()
        assert set(main.device.houses[1]) == {(1, 0)}
        # A record of before it was kept: the second look sees it
        main = make({1: {**row(4), (1, 0): [plain(), plain(has_gold_factor=True)]}}, ReleaseMode='always')
        main.releases = True
        for _ in range(3):
            main.run()
        assert (1, 0) in main.device.houses[1]

    def test_the_player_is_told(self, make, monkeypatch):
        sent = []
        monkeypatch.setattr('module.notify.send', lambda config, *message: sent.append(message))
        main = make({1: row(5)}, ReleaseMode='always')
        main.releases = True
        main.run()
        main.device.asks, main.device.question = [(0, 1)], '该奇波为闪光奇波，是否要选择放生？'
        main.run()
        assert [(event, title) for event, title, _ in sent] == [('need_you', '自动放生停下了')]
        assert '闪光奇波' in sent[0][2][0] and '只预览' in sent[0][2][1]

    def test_a_house_that_changed_is_looked_at_first(self, make):
        """A kibo caught since then stands in the first gap"""
        main = make({1: row(3), 2: row(2), 3: row(2)}, BoxPages=3)
        main.run()
        main.device.houses[2][0, 2] = [plain(level=5)]
        reads = len(main.device.reads)
        main.config.KiboBox.BoxPages = 1
        main.run()
        assert BoxRecord.for_config(main.config).at(2, 0, 2).level == 5 and len(main.device.reads) == reads + 1

    def test_a_new_kibo_before_a_release(self, make):
        """The count did not tell, the scores do: it is read, not taken for the one that stood there"""
        main = make({1: row(3), 2: row(3)}, ReleaseMode='always', ReservePerSpecies=5)
        main.releases = True
        main.device.scores = {(h, 0, c): 100 * h + c for h in (1, 2) for c in range(3)}
        main.run()
        good = {k: 'S' for k in ('hp', 'atk', 'def', 'mdef', 'crit', 'spd')}
        main.device.houses[2][0, 0] = [plain(stats=good)]
        main.device.scores[2, 0, 0] = 9999
        main.run()
        record = BoxRecord.for_config(main.config)
        assert record.at(2, 0, 0).score == 9999 and count(main) == 5 and (0, 0) in main.device.houses[2]

    def test_a_house_that_is_not_reached_before_a_release(self, make):
        main = make({1: row(2), 2: row(2)}, ReleaseMode='always')
        main.releases = True
        main.run()
        goto = main.box_goto
        main.box_goto = lambda house: house != 2 and goto(house)
        main.run()
        assert count(main) == 4 and not main.device.confirm_taps

    def test_another_limit_lists_again(self, make):
        main = make({1: row(3)}, ReleaseMode='always')
        main.releases = True
        main.run()
        main.config.KiboBox.ReleaseRewardLimit = False
        main.run()
        assert count(main) == 3
        main.run()
        assert count(main) == 1

    def test_the_texts_say_if_anything_goes(self):
        """Who opens RELEASE_LANGS changes the help too: a player must not read that nothing goes when something does"""
        texts = json.loads((ROOT / 'module/config/kibo/kibo_i18n.json').read_text(encoding='utf-8'))
        texts = texts['KiboBox']['ReleaseMode']
        closed = not box_inspector.RELEASE_LANGS
        said = {'zh-CN': '放生功能还没有开放', 'en-US': 'not available yet', 'ja-JP': 'まだ開放されていません'}
        for lang, words in said.items():
            assert (words in ''.join(texts[lang]['help'])) == closed, lang
        said = {'FEATURES.md': '「自动放生」还没有开放', 'FEATURES_en.md': '"Auto Release" is not available yet'}
        for name, words in said.items():
            assert (words in (ROOT / 'docs' / name).read_text(encoding='utf-8')) == closed, name

    def test_a_crown_of_any_colour_stays(self, make):
        main = make({1: {**row(4), (1, 0): [plain(any_crown=True)]}}, ReleaseMode='always')
        main.releases = True
        for _ in range(3):
            main.run()
        assert set(main.device.houses[1]) == {(1, 0)}

    def test_the_old_switch_becomes_a_preview(self, make):
        main = make({1: row(5)}, AutoRelease=True)
        for _ in range(3):
            main.run()
        assert count(main) == 5
        assert main.config.KiboBox.ReleaseMode == 'preview' and not main.config.KiboBox.AutoRelease

    def test_only_a_nearly_full_box(self, make):
        main = make({1: row(5)}, ReleaseMode='nearly_full')
        for _ in range(3):
            main.run()
        assert count(main) == 5

    def test_not_before_every_house_was_seen(self, make):
        main = make({1: row(3), 2: row(3)}, ReleaseMode='always', BoxPages=1)
        main.run()
        assert not main.config.KiboBox.ReleasePreviewed
        main.run()
        assert main.config.KiboBox.ReleasePreviewed and count(main) == 6

    @pytest.mark.parametrize('pill', ['出战中', '编队中', '骑乘中', '家园中', '特殊', '?'])
    def test_a_pill_keeps_the_kibo(self, make, pill):
        main = make({1: row(3)}, ReleaseMode='always')
        main.releases = True
        main.device.pills = {(0, 0): pill, (0, 1): pill}
        for _ in range(3):
            main.run()
        assert {(0, 0), (0, 1)} <= set(main.device.houses[1])

    def test_a_read_that_differs_keeps_the_kibo(self, make):
        first = [plain(), plain(level=3)]
        main = make({1: {(0, 0): first, (0, 1): [plain()], (0, 2): [plain()]}}, ReleaseMode='always')
        main.run()
        assert BoxRecord.for_config(main.config).at(1, 0, 0).reads == 1

    def test_needed_species_and_no_plan(self, make):
        for families in ([WOLF], None):
            main = make({1: row(4)}, families=families, ReleaseMode='always')
            main.releases = True
            for _ in range(3):
                main.run()
            assert count(main) == 4

    def test_a_name_that_is_no_kibo_stops_the_release(self, make):
        assert species_named('迅狼，没有这只\n') == (frozenset([WOLF]), ['没有这只'])
        main = make({1: row(4)}, ReleaseMode='always', ReleaseKeepSpecies='没有这只')
        for _ in range(3):
            main.run()
        assert count(main) == 4


class TestMarks:
    @staticmethod
    def by_house(main, monkeypatch, marks):
        """The pills of the house on screen, their slots show no score"""
        device = main.device
        base = 'tasks.kibo.box_inspector.'
        monkeypatch.setattr(base + 'kibo_slot_has_pill', lambda img, r, c: (device.house, r, c) in marks)
        monkeypatch.setattr(base + 'kibo_slot_release_status', lambda img, r, c: marks.get((device.house, r, c), ''))
        score = type(device).score
        monkeypatch.setattr(type(device), 'score', lambda self, r, c: 1 if self.release and (
            self.house, r, c) in marks else score(self, r, c))

    def looked(self, make, monkeypatch, marks):
        main = make({1: row(3), 2: row(2)})
        main.run()
        self.by_house(main, monkeypatch, marks)
        opened = []
        was = main.box_release_open
        main.box_release_open = lambda: opened.append(1) or was()
        return main, BoxRecord.for_config(main.config), opened

    def test_all_houses_in_one_opening(self, make, monkeypatch):
        main, record, opened = self.looked(make, monkeypatch, {(1, 0, 1): '骑乘中', (2, 0, 0): '?', (2, 0, 1): '特殊'})
        assert main.box_marks([1, 2], record) == (
            {1: {(0, 1): '骑乘中'}, 2: {(0, 0): '?', (0, 1): '特殊'}}, set())
        assert {k.slot: (k.used, k.working, k.rare) for k in record.kibo} == {
            (1, 0, 0): (False, False, False), (1, 0, 1): (True, False, False), (1, 0, 2): (False, False, False),
            (2, 0, 0): (False, True, False), (2, 0, 1): (False, True, True)}
        assert len(opened) == 1 and not main.device.release and not main.device.picked and not main.device.stray

    def test_a_mark_that_is_gone(self, make, monkeypatch):
        marks = {(1, 0, 1): '家园中'}
        main, record, _ = self.looked(make, monkeypatch, marks)
        main.box_marks([1], record)
        assert record.at(1, 0, 1).working
        marks.clear()
        main.box_marks([1], record)
        assert not record.at(1, 0, 1).working

    def test_another_kibo_in_the_house(self, make, monkeypatch):
        main, record, _ = self.looked(make, monkeypatch, {(1, 0, 0): '家园中'})
        main.device.scores[1, 0, 2] = 5555
        main.device.houses[2][1, 1] = [plain()]
        assert main.box_marks([1, 2], record) == ({1: {(0, 0): '家园中'}, 2: {}}, {1, 2})
        assert record.at(1, 0, 0).working and record.at(1, 0, 2).score != 5555, 'read by the look at the house'
        del main.device.houses[2][1, 1], main.device.houses[2][0, 0]
        assert main.box_marks([2], record) == ({2: {}}, {2})

    def test_a_house_not_reached_and_a_mode_that_does_not_open(self, make, monkeypatch):
        main, record, _ = self.looked(make, monkeypatch, {(1, 0, 0): '家园中'})
        goto = main.box_goto
        main.box_goto = lambda house: house != 1 and goto(house)
        assert main.box_marks([1, 2], record) == ({2: {}}, set()) and not record.at(1, 0, 0).working
        main.box_release_open = lambda: False
        assert main.box_marks([1, 2], record) == ({}, set())


def test_needed_families_of_the_plan(monkeypatch):
    goal = SimpleNamespace(species_id=WOLF, current_species_id=0)
    monkeypatch.setattr('tasks.kibo.release.kibo_plan_load', lambda c: SimpleNamespace(goals=[goal]))
    assert WOLF in needed_families('template')
    monkeypatch.setattr('tasks.kibo.release.kibo_plan_load', lambda c: SimpleNamespace(goals=[]))
    assert needed_families('template') is None


def test_the_number_of_a_box_that_fades_in_is_not_believed(clock, monkeypatch):
    # 12-22: 01 read as 2 twice while the page came up
    class Fading(SimDevice):
        frames = 0

        def render(self):
            self.frames += 1
            return np.full((720, 1280, 3), max(200 - 20 * self.frames, 100), np.uint8)

    main = object.__new__(KiboBoxInspector)
    main.device = Fading(clock)
    main.box_index = lambda: 2 if main.device.image[0, 0, 0] > 100 else 1
    assert main.box_index_still() == 1


def test_another_house_on_screen_is_not_recorded(clock, monkeypatch, tmp_path):
    main = Box(config=Config('template'), device=HouseSim(clock, {1: {(0, 0): [plain()]}, 2: {}}, monkeypatch))
    main.device.screenshot()
    record = BoxRecord(ConfigFile('apc', 'kibo_box', folder=str(tmp_path)))
    assert main.box_house_look(1, record, False) and len(record.houses[1]) == 1
    assert not main.box_house_look(2, record, False) and 2 not in record.houses


@pytest.mark.parametrize('wanted, is_open, training', [
    (False, True, False), (True, False, False), (True, True, True)])
def test_partners_stay_unlocked_only_for_a_training(clock, monkeypatch, tmp_path, wanted, is_open, training):
    """As long as 潜能训练 is not open its setting changes nothing: training partners get their lock"""
    asked = []
    monkeypatch.setattr('tasks.kibo.box.worth_locking', lambda kibo, context, on: asked.append(on) or ())
    monkeypatch.setattr('tasks.kibo.box.training_open', lambda config: is_open)
    main = Box(config=Config('template'), device=HouseSim(clock, {1: {(0, 0): [plain()]}}, monkeypatch))
    monkeypatch.setattr(main.config, 'cross_get', lambda task, group, arg, default: (
        wanted if arg == 'Training' else default))
    main.device.screenshot()
    record = BoxRecord(ConfigFile('apc', 'kibo_box', folder=str(tmp_path)))
    assert main.box_house_look(1, record, True) and asked == [training]


@pytest.mark.parametrize('boxes', [20, 80])
def test_the_number_of_boxes_is_seen_not_assumed(boxes, monkeypatch):
    main = object.__new__(KiboBoxInspector)
    state = {'box': 3}
    main.device = SimpleNamespace(image=None, screenshot=lambda: None)
    main.box_index_still = lambda: state['box']

    def turn(button, index):
        state['box'] = (state['box'] - 1 + (1 if button.name == 'KIBO_BOX_NEXT' else -1)) % boxes + 1
        return state['box']

    main.box_turn = turn
    main.box_slots_still = lambda: [(0, 0)]
    assert main.box_fill_scan() == {n: 1 for n in range(1, boxes + 1)}


class SlowHouses(SimDevice):
    """
    奇波小屋 on a slow device (JP, 12-23): every tap on an arrow turns the box, `lag` seconds after it or after the turn
    before. The kibo of a box are drawn one after another once its number is there.
    """

    def __init__(self, clock, monkeypatch, lag=0., boxes=20, box=1, draw=0.1, lost=(), round=True):
        self.lag, self.boxes, self.box, self.draw, self.round = lag, boxes, box, draw, round
        self.lost, self.taps = set(lost), 0
        self.queue, self.shown_at = [], clock.now - 100
        super().__init__(clock)
        monkeypatch.setattr('tasks.kibo.box_inspector.box_occupied_slots', lambda image: self.slots())

    def count(self, box):
        return 0 if box == self.boxes else 27 if box == self.boxes - 1 else 30

    def slots(self):
        drawn = min(int((self.clock.now - self.shown_at) / self.draw), self.count(self.box))
        return [(n // 6, n % 6) for n in range(drawn)]

    def render(self):
        while self.queue and self.queue[0][0] <= self.clock.now:
            at, step = self.queue.pop(0)
            box = self.box + step
            if self.round:
                box = (box - 1) % self.boxes + 1
            if 1 <= box <= self.boxes:
                self.box, self.shown_at = box, at
        return np.full((720, 1280, 3), self.box * 10, np.uint8)

    def on_click(self, button):
        self.taps += 1
        if self.taps in self.lost:
            return
        last = self.queue[-1][0] if self.queue else self.clock.now
        self.queue.append((last + self.lag, 1 if button.name == 'KIBO_BOX_NEXT' else -1))


class TestTurning:
    @staticmethod
    def make(clock, monkeypatch, task=KiboBoxInspector, **kwargs):
        device = SlowHouses(clock, monkeypatch, **kwargs)
        main = task(Config('template'), device=device)
        main.box_index = lambda: device.box
        device.screenshot()
        return main, device

    @pytest.mark.parametrize('lag', [0., 0.8, 2., 3.5, 5.])
    def test_one_tap_one_box(self, clock, monkeypatch, lag):
        main, device = self.make(clock, monkeypatch, lag=lag, box=16)
        assert main.box_turn(KIBO_BOX_NEXT, 16) == 17
        assert device.taps == 1 and not device.queue
        assert main.box_turn(KIBO_BOX_PREV, 17) == 16

    def test_over_the_end_if_that_is_shorter(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch, box=1)
        main.box_fill_scan()
        assert main.boxes == 20 and device.box == 1
        for start, end, taps in ((1, 19, 2), (19, 3, 4), (3, 12, 9), (12, 2, 10), (2, 11, 9)):
            device.taps = 0
            assert device.box == start and main.box_goto(end) and device.box == end and device.taps == taps

    def test_houses_that_do_not_go_round(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch, box=1, round=False)
        main.box_fill_scan()
        assert main.boxes == 0
        # Taken for a round by mistake: the arrow does not turn, then the long way
        main.boxes = 20
        assert main.box_goto(2) and main.box_goto(19) and device.box == 19 and main.boxes == 0

    def test_the_order_with_the_fewest_turns(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch, box=20)
        main.boxes = 20
        assert main.box_tour([15, 2, 9, 10]) == [2, 9, 10, 15]
        device.box = 14
        assert main.box_tour({2, 9, 10, 15}) == [15, 10, 9, 2]
        main.boxes, device.box = 0, 20
        assert main.box_tour([15, 2, 9, 10]) == [15, 10, 9, 2]
        assert main.box_tour([]) == [] and main.box_tour([7]) == [7]

    @pytest.mark.parametrize('lag', [0.5, 3., 5.])
    def test_goto_ends_on_the_box(self, clock, monkeypatch, lag):
        main, device = self.make(clock, monkeypatch, lag=lag, box=20)
        assert main.box_goto(17)
        clock.tick(30)
        device.screenshot()
        assert device.box == 17 and len(device.slots()) == 30

    def test_two_turns_at_once_are_seen(self, clock, monkeypatch):
        # So slow that the arrow is tapped again before the first turn: both come
        main, device = self.make(clock, monkeypatch, lag=7., box=5)
        turned = main.box_turn(KIBO_BOX_NEXT, 5)
        clock.tick(60)
        device.screenshot()
        assert turned == device.box == 7

    def test_a_lost_tap_is_repeated(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch, lag=1., box=5, lost={1})
        assert main.box_turn(KIBO_BOX_NEXT, 5) == 6 and device.taps == 2

    def test_the_last_box_does_not_turn(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch, box=20, round=False)
        assert main.box_turn(KIBO_BOX_NEXT, 20) is None and not main.box_goto(21)

    @pytest.mark.parametrize('lag, round', [(0.5, True), (3., True), (3., False)])
    def test_every_box_is_counted_whole(self, clock, monkeypatch, lag, round):
        main, device = self.make(clock, monkeypatch, lag=lag, box=3, round=round)
        assert main.box_fill_scan() == {n: device.count(n) for n in range(1, 21)} and not main.box_cut

    @pytest.mark.parametrize('known', [False, True])
    @pytest.mark.parametrize('unread', [None, 1, 2, 12, 19, 20])
    def test_a_number_that_is_not_to_be_read(self, clock, monkeypatch, kibo_box_file, unread, known):
        """Not the last box: the ones before it are full, and the house would count as full"""
        device = SlowHouses(clock, monkeypatch)
        file = MemoryFile()
        if known:
            file.save({'houses': {str(n): {'time': 1, 'kibo': []} for n in range(1, 21)}})
        monkeypatch.setattr(BoxRecord, 'for_config', classmethod(lambda cls, config: cls(file)))
        monkeypatch.setattr(box_full, 'ConfigFile', lambda config, name: file)
        monkeypatch.setattr(KiboBox, 'box_index', lambda self: None if device.box == unread else device.box)
        device.screenshot()
        config = Config('template')
        config.override(SpecialKibo_KeepRoom=5)
        ui = SimpleNamespace(config=config, device=device, ui_ensure=lambda page: None, ui_goto_main=lambda: None)
        assert kibo_room_unknown(config)
        # Unknown lets the tasks go on, only a sure number keeps places
        assert kibo_box_room(ui, kept=True) and not KiboBoxFull(kibo_box_file).full
        assert (kibo_room_unknown(config), kibo_box_free(config)) == ((False, 33) if unread is None else (True, None))

    @pytest.mark.parametrize('unread, full', [(None, False), (20, None)])
    def test_a_look_that_ends_at_such_a_number(self, clock, monkeypatch, unread, full):
        """From box 1 back over the end: that one may have room"""
        main, device = self.make(clock, monkeypatch)
        device.count = lambda box: 30
        main.box_index = lambda: None if device.box == unread else device.box
        assert main.box_free_look() is full

    @pytest.mark.parametrize('counts, enough, free, houses', [
        # The last two are empty; the first one is looked at on the way
        ({19: 0, 20: 0}, 50, 60, [1, 20, 19]), ({1: 28, 19: 12, 20: 0}, 50, 50, [1, 20, 19]),
        ({17: 14, 18: 3, 19: 0, 20: 0}, 90, 103, [1, 20, 19, 18, 17]),
        # Places here and there: counted
        ({19: 20, 20: 0}, 50, None, [1, 20, 19]), ({20: 16}, 50, None, [1, 20]), ({3: 0, 4: 0}, 50, None, [1, 20]),
        # The first house with room of its own
        ({1: 0, 20: 0}, 50, 60, [1, 20]), (dict.fromkeys(range(1, 21), 14), 400, None, [1, *range(20, 1, -1)])])
    def test_the_last_ones_tell_that_many_are_free(self, clock, monkeypatch, counts, enough, free, houses):
        main, device = self.make(clock, monkeypatch, KiboBox, lag=1.)
        device.count = lambda box: counts.get(box, 30)
        monkeypatch.setattr(BoxRecord, 'for_config', classmethod(lambda cls, config: cls(MemoryFile())))
        seen, slots = [], main.box_slots_still
        main.box_slots_still = lambda: seen.append(device.box) or slots()
        assert main.box_free_least(enough) == free and seen == houses
        # The count that follows starts there
        assert free or device.box == 1

    @pytest.mark.parametrize('case', ['unread', 'fewer than known', 'unsteady', 'no way round'])
    def test_an_early_end_needs_sure_houses(self, clock, monkeypatch, case):
        main, device = self.make(clock, monkeypatch, KiboBox, lag=1., round=case != 'no way round')
        device.count = lambda box: 0 if box > 15 else 30
        file = MemoryFile()
        if case == 'fewer than known':
            kibo = {'house': 20, 'row': 0, 'col': 0, 'species_id': 500001}
            file.save({'houses': {'20': {'time': 1, 'kibo': [kibo]}}})
        monkeypatch.setattr(BoxRecord, 'for_config', classmethod(lambda cls, config: cls(file)))
        if case == 'unread':
            main.box_index = lambda: None if device.box == 20 else device.box
        if case == 'unsteady':
            slots = main.box_slots_still

            def still():
                out = slots()
                main.slots_steady = device.box != 20
                return out
            main.box_slots_still = still
        assert main.box_free_least(50) is None

    def test_a_box_turned_over_is_counted_after_all(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch, lag=1.)
        real, skip = main.box_turn, [8]

        def turn(button, index):
            now = real(button, index)
            return real(button, now) if index in skip and not skip.remove(index) else now

        main.box_turn = turn
        assert main.box_fill_scan() == {n: device.count(n) for n in range(1, 21)}

    def test_a_box_that_does_not_stand_still_is_named(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch, lag=1.)
        slots, seen = box_inspector.box_occupied_slots, []

        def flicker(image):
            seen.append(1)
            return slots(image)[len(seen) % 2:] if device.box == 8 else slots(image)
        monkeypatch.setattr(box_inspector, 'box_occupied_slots', flicker)
        assert set(main.box_fill_scan()) == set(range(1, 21)) and main.box_unsteady == {8}

    def test_no_number_no_count(self, clock, monkeypatch):
        main, device = self.make(clock, monkeypatch)
        main.box_index = lambda: None
        assert main.box_fill_scan() == {} and not device.taps


def test_a_run_without_a_count_keeps_the_record(make):
    main = make({1: row(2)}, BoxPages=1)
    main.run()
    main.box_fill_scan = dict
    delays = []
    main.config.task_delay = lambda **kwargs: delays.append(kwargs)
    main.run()
    assert len(BoxRecord.for_config(main.config).houses[1]) == 2 and delays[0]['minute']


@pytest.fixture
def jp():
    set_game_lang('jp')
    yield
    set_game_lang('cn')


@image('kibo/jp_box.webp')
def test_a_number_of_another_screen_is_no_box(main: UI, jp):
    inspector = KiboBoxInspector(main.config, main.device)
    assert inspector.box_index() == 1
    for file in ('base/jp_loading_sky.webp', 'kibo/jp_loading_kibo.webp', 'base/menu.webp'):
        main.device.image = image_load(collection(file))
        assert inspector.box_index() is None, file


class SlowPage(SimDevice):
    """奇波小屋 behind a loading screen of `seconds`"""
    screenshot_cost = 1.5

    def __init__(self, clock, seconds):
        self.until = clock.now + seconds
        self.loading, self.page = (image_load(collection(f)) for f in ('base/jp_loading_sky.webp', 'kibo/jp_box.webp'))
        super().__init__(clock)

    def render(self):
        return self.loading if self.clock.now < self.until else self.page


def test_a_page_that_loads_for_long_is_waited_for(clock, jp):
    device = SlowPage(clock, 45)
    main = UI(Config('template'), device=device)
    device.screenshot()
    assert main.ui_get_current_page() is page_kibo
    device.until = clock.now + 45
    device.screenshot()
    main.ui_goto(page_kibo)
    assert not device.keys and not device.clicks


def test_an_empty_count_is_made_again(make):
    main = make({1: row(2)})
    counts = [{}, {1: 2}]
    main.box_fill_scan = lambda: counts.pop(0)
    main.run()
    assert len(BoxRecord.for_config(main.config).houses[1]) == 2 and not counts
