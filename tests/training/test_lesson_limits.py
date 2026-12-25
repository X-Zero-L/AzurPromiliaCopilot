"""
How long a lesson is played, with the goal lines of the production log of 12-25 (readings.json: second of the fight,
first line, second line): 闪避反制 left after 532 s, 红宝石 after 1,016 s, 西芙莉雅 won after 461 s.
"""
import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from tasks.combat import objective as objective_module
from tasks.combat import state
from tasks.combat.objective import Objective, count_done, match_objective, split_count
from tasks.training import training
from tasks.training.training import (LESSON_END, LESSON_MAX, LESSON_STALL, TrainingFight, dump_fails, fail_waits,
                                     parse_fails)

READINGS = json.loads(Path(__file__).with_name('readings.json').read_text(encoding='utf-8'))


class Lesson:
    """
    A lesson with the readings of a log, one look a second. `hits`: the dummy takes damage all the time
    """
    def __init__(self, monkeypatch, looks, hits=True):
        self.now, self.lines, self.damage = 0., (), 100
        self.looks, self.steps = list(looks), []
        clock = SimpleNamespace(time=lambda: 1000. + self.now, perf_counter=lambda: self.now)
        for module in (objective_module, training, state):
            monkeypatch.setattr(module, 'time', clock)
        for i, ocr in enumerate((objective_module.OCR_OBJECTIVE, objective_module.OCR_OBJECTIVE_NEXT)):
            monkeypatch.setattr(ocr, 'ocr_single_line', lambda image, i=i: self.lines[i] if i < len(self.lines) else '')
        self.fight = fight = TrainingFight.__new__(TrainingFight)
        fight.device = SimpleNamespace(image=None)
        monkeypatch.setattr(fight, 'match_white', lambda asset: True, raising=False)
        monkeypatch.setattr(fight, 'is_combo', lambda: hits, raising=False)
        monkeypatch.setattr(fight, 'combat_damage', lambda: self.damage if hits else 0, raising=False)
        fight.combat_progress_reset()
        fight.objective_reset()

    def read(self, *lines):
        self.lines, self.fight._objective_read_at = lines, 0.
        found = self.fight.objective_update()
        if not self.steps or self.steps[-1][1:] != (found.keyword.key, found.done, found.total):
            self.steps.append((self.now, found.keyword.key, found.done, found.total))
        return found

    def play(self):
        """
        Returns:
            float | None: Second it is left at, None if it is played to the end
        """
        end = self.looks[-1][0]
        while self.now <= end:
            while self.looks and self.looks[0][0] <= self.now:
                self.read(*self.looks.pop(0)[1:])
            self.damage += 50
            if self.fight.combat_progress_update() > self.fight.combat_stall:
                return self.now
            self.now += 1
        return None


def lesson(monkeypatch, ident):
    return Lesson(monkeypatch, [(look[0], *(READINGS['lines'][i] for i in look[1:])) for look in READINGS[ident]])


def swing(monkeypatch, *lines, every=5, times=100, before=()):
    """A lesson that shows some lines in turn"""
    looks = [(every * i, line) for i, line in enumerate(before)]
    start = every * len(looks)
    return Lesson(monkeypatch, looks + [(start + every * i, lines[i % len(lines)]) for i in range(times)])


class TestLimits:
    def test_dodge_counter(self, monkeypatch):
        # 完美闪避 read as 0/1, 0, 01, 0/11 for 330 s: one step, first seen after 19 s
        play = lesson(monkeypatch, '204')
        assert play.play() == 19 + LESSON_STALL + 1
        assert play.steps == [(19, 'dungeon_show_149', 0, 1)]

    def test_ammunition(self, monkeypatch):
        # Its last step was done after 82 s, then 1/1, 1/, 11, 171 and hits on the dummy for 934 s
        play = lesson(monkeypatch, '314')
        assert play.play() == 82 + LESSON_STALL + 1
        assert play.steps == [
            (16, 'dungeon_show_62', 0, 1), (21, 'dungeon_show_62', 1, 1),
            (34, 'dungeon_show_138', 0, 0), (42, 'dungeon_show_138', 0, 1), (82, 'dungeon_show_138', 1, 1)]

    def test_a_lesson_that_gets_on_is_finished(self, monkeypatch):
        # 西芙莉雅, longer than LESSON_MAX and won
        play = lesson(monkeypatch, '307')
        assert play.play() is None and play.now > LESSON_MAX
        assert [step[1] for step in play.steps] == [
            f'dungeon_show_{i}' for i in (46, 48, 47, 47, 49, 19, 5, 176)]

    def test_no_lesson_for_ever(self, monkeypatch):
        # A new count a minute, and it does not end
        play = Lesson(monkeypatch, [(60 * i, f'击败敌人波次{i}/20') for i in range(20)])
        assert play.play() == LESSON_END + 1
        # one that gets slow is left before
        play = Lesson(monkeypatch, [(50 * i, f'击败敌人波次{i}/20') for i in range(6)] + [(1000, '击败敌人波次6/20')])
        assert play.play() == LESSON_MAX + 11

    def test_two_steps_in_turn(self, monkeypatch):
        # 忒拉拉, 12-18: a stamp got and used up again, 70 times
        lines = '施放星鸣技,获得火印记0/1', '获得火印记后,施放普攻第五段,消耗火印记,造成火超限伤害0/1'
        # Only the first return counts, it came after a step that was new
        assert swing(monkeypatch, *lines, every=12).play() == 24 + LESSON_STALL + 1
        # a way that comes again after a step that is new is one
        walk, fight = '使用传送阵,继续前进', '击败当前敌人'
        play = swing(monkeypatch, fight, every=100, times=2, before=(walk, fight, walk, '施放星鸣技,命中敌方0/1', walk))
        assert play.play() is None and play.now > 600

    def test_damage_counts_in_a_fight(self, monkeypatch):
        # A long fight goes on while it deals damage, up to LESSON_MAX, and is left as stalled without
        assert swing(monkeypatch, '击败当前敌人').play() == LESSON_MAX + 1
        play = Lesson(monkeypatch, [(0, '击败当前敌人'), (900, '击败当前敌人')], hits=False)
        assert play.play() == LESSON_STALL + 1


class TestCounter:
    @pytest.mark.parametrize('text, words, count', [
        ('施放重击后填充弹药0/1', '施放重击后填充弹药', '0/1'),
        ('施放重击后填充弹药01', '施放重击后填充弹药', '01'),
        ('施放重击后填充弹药、0/', '施放重击后填充弹药、', '0/'),
        ('施放重击后填充弹药1/1M', '施放重击后填充弹药M', '1/1'),
        ('使用传送阵,继续前进', '使用传送阵,继续前进', ''),
        ('0/1', '', '0/1'),
    ])
    def test_split(self, text, words, count):
        assert split_count(text) == (words, count)

    @pytest.mark.parametrize('count, total, done', [
        # as read on 12-25
        ('0/1', 1, 0), ('01', 1, 0), ('011', 1, 0), ('0/11', 1, 0), ('1/1', 1, 1), ('11', 1, 1), ('012', 2, 0),
        ('02', 2, 0),
        # no counter of that total
        ('0', 1, None), ('0/', 1, None), ('1/', 1, None), ('015', 1, None), ('171', 1, None), ('3/1', 1, None),
        ('', 1, None), ('20', 1, None),
        # an enemy's Lv.20 behind it
        ('0/120', 1, 0),
        # the total is not known: only a counter with its / tells something
        ('0/2', 0, 0), ('01', 0, None), ('5/2', 0, None),
    ])
    def test_done(self, count, total, done):
        assert count_done(count, total) == done

    def test_a_misread_counter_is_no_step(self, monkeypatch):
        play = Lesson(monkeypatch, [])
        for text in ('0/1', '01', '011', '0', '0/', '015', '0/11', '0/120', '0/1'):
            found = play.read(f'施放重击后填充弹药{text}')
            assert found.done == 0, text
        assert play.read('施放重击后填充弹药1/1').done == 1
        for text in ('11', '1/', '1', '171', ''):
            assert play.read(f'施放重击后填充弹药{text}').done == 1, text
        assert len(play.fight._objective_seen) == 1

    def test_a_count_that_rises_is_a_step(self, monkeypatch):
        play = swing(monkeypatch, *(f'击败敌人波次{i}/4' for i in range(5)), every=150, times=5)
        assert play.play() == 4 * 150 or play.now > LESSON_MAX

    def test_lines_that_are_cut(self):
        # the second line is lost, or an enemy's label stands behind the first
        for text in ('敌人攻击时,在恰当的时机进行闪避,触', '敌人攻击时,在恰当的时机进行闪避,触Lv.'):
            assert objective_module.match_objective_cut(text).key == 'dungeon_show_149', text
        assert objective_module.match_objective_cut('施放') is None
        # two rows begin like this
        assert match_objective('触发完美招架') is None and objective_module.match_objective_cut('触发完美') is None

    def test_same_step(self):
        one, other = Objective('新的步骤没有在表里'), Objective('新的步骤没有在表里、')
        assert one.same_step(other) and not one.same_step(None)
        assert not one.same_step(Objective('击败当前敌人', keyword=match_objective('击败当前敌人')))
        a, b = (Objective(x, keyword=match_objective(x + '0/1')) for x in ('触发完美闪避后,按攻击键进行极限反击',
                                                                          '触发完美招架后,按攻击键进行反击'))
        assert a.keyword is not None and not a.same_step(b)


class TestFails:
    def test_the_wait_grows(self):
        fails = parse_fails('204:2026-12-17:2;bad;205:;314:2026-12-18')
        assert fails == {204: ('2026-12-17', 2), 205: ('', 1), 314: ('2026-12-18', 1)}
        assert parse_fails(dump_fails(fails)) == fails
        first = date(2027, 1, 1)
        for tries, days in ((1, 7), (2, 14), (3, 30), (4, 60), (9, 60)):
            fail = str(first), tries
            assert fail_waits(fail, str(first + timedelta(days=days - 1))), tries
            assert not fail_waits(fail, str(first + timedelta(days=days))), tries
        assert not fail_waits(None, '2027-01-01') and not fail_waits(('', 3), '2027-01-01')
