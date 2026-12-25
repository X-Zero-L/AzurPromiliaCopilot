"""
What is done for a step of 入门训练 try after try, and once its count is full (tasks/combat/objective.py)
"""
from types import SimpleNamespace

import pytest

from tasks.combat import objective as module
from tasks.combat.objective import (AFTER_VARY, CHAIN_FULL, CHAIN_SHOTS, FULL_WAIT, HOLD_KEEP, MOVE_EVERY,
                                    OBJECTIVE_READ_REACT, Objective, ObjectiveFight, match_objective,
                                    match_objective_cut)

AMMO = '施放星鸣技造成超限伤害后，可填充弹药'
SHOTS = '连按或长按攻击键，施放整套强化普攻连段'
HOLD_THIRD = '施放普攻第三段时，长按攻击键并保持，施放重击第二型'


class Lesson:
    """A step on screen, a look a second, and the touches of a fight as (second, name, number)"""
    def __init__(self, monkeypatch):
        self.now, self.sent = 0., []
        monkeypatch.setattr(module, 'time', SimpleNamespace(time=lambda: 1000. + self.now))
        self.fight = fight = ObjectiveFight()
        fight.objective_reset()
        for name, number in (('chain', 'taps'), ('heavy', 'after'), ('charge', 'after'), ('skill', ''),
                             ('ultimate', ''), ('switch', '')):
            monkeypatch.setattr(fight, f'tech_{name}', self.touch(name, number), raising=False)
        monkeypatch.setattr(fight, 'control_release', lambda: None, raising=False)
        monkeypatch.setattr(fight, 'is_ultimate_ready', lambda: True, raising=False)
        monkeypatch.setattr(fight, 'objective_update', lambda: fight.objective, raising=False)

    def touch(self, name, number):
        return lambda **kwargs: self.sent.append((self.now, name, kwargs.get(number, 0)))

    def show(self, text, done=0, total=1):
        """As objective_update() does it for a step or a count that is new"""
        self.fight.objective = Objective(text, done, total, match_objective(f'{text} {done}/{total}'))
        self.fight._objective_moves, self.fight._objective_tries = {}, 0
        self.fight._objective_full_at = None

    def play(self, seconds):
        start = len(self.sent)
        moves = []
        for _ in range(seconds):
            moves.append(self.fight.objective_step())
            self.now += 1
        return moves, [touch[1:] for touch in self.sent[start:]]


@pytest.fixture
def lesson(monkeypatch):
    return Lesson(monkeypatch)


class TestMoves:
    def test_ammunition(self, lesson):
        # The heavy attack gives the mark that the skill uses up
        lesson.show(AMMO)
        assert lesson.play(1)[1] == [('heavy', 0), ('skill', 0)]

    def test_shots(self, lesson):
        # Its rounds are there the first time, the tries after it fill them first
        lesson.show(SHOTS)
        chain, refill = ('chain', CHAIN_SHOTS), [('heavy', 0), ('skill', 0)]
        assert lesson.play(2 * int(MOVE_EVERY['chain']) + 1)[1] == [chain, *refill, chain, *refill, chain]

    def test_third_attack_held(self, lesson, monkeypatch):
        held = []
        monkeypatch.setattr(lesson.fight, 'tech_heavy', lambda after, hold_ms: held.append((after, hold_ms)))
        lesson.show(HOLD_THIRD)
        lesson.play(60)
        assert held[:len(AFTER_VARY)] == [(3 + vary, HOLD_KEEP) for vary in AFTER_VARY]
        assert held[0] == held[1] == held[2] == (3, HOLD_KEEP) and {after for after, _ in held} == {2, 3, 4}

    def test_a_count_starts_the_tries_again(self, lesson):
        lesson.show(HOLD_THIRD, 0, 2)
        lesson.play(9)
        lesson.show(HOLD_THIRD, 1, 2)
        assert lesson.play(1)[1] == [('heavy', 3)]

    def test_first_attack_stays_one(self, lesson):
        lesson.show('施放普攻第一段后，长按攻击键施放重击')
        assert {after for _, after in lesson.play(60)[1]} == {1, 2}


class TestFull:
    @pytest.mark.parametrize('text', [AMMO, SHOTS, HOLD_THIRD, '施放星决技1次，获得护盾', '切换角色，施放入场型星携技'])
    def test_waits_then_attacks(self, lesson, text):
        lesson.show(text, 1, 1)
        moves, touches = lesson.play(int(FULL_WAIT))
        assert set(moves) == {'wait'} and not touches
        # An attack chain now and then, never the move itself again
        moves, touches = lesson.play(60)
        assert set(touches) == {('chain', CHAIN_FULL)}
        assert len(touches) == 60 / MOVE_EVERY['full']

    @pytest.mark.parametrize('done, every', [(0, OBJECTIVE_READ_REACT), (1, 1)])
    def test_read_again(self, monkeypatch, done, every):
        # A dodge step is read seldom while it waits for a wind-up, a full one each second: 闪避反制's three full steps
        # were on screen for the 6 s between two reads (logs of 12-17 to 12-25)
        now, reads = [0.], []
        monkeypatch.setattr(module, 'time', SimpleNamespace(time=lambda: 1000. + now[0]))
        text = '敌人攻击时，在恰当的时机进行闪避，触发完美闪避'

        def read(image):
            reads.append(now[0])
            return Objective(text, done, 1, match_objective(f'{text} 0/1'), f'{done}/1')

        monkeypatch.setattr(module, 'read_objective', read)
        fight = ObjectiveFight()
        fight.device = SimpleNamespace(image=None)
        monkeypatch.setattr(fight, 'match_white', lambda asset: True, raising=False)
        monkeypatch.setattr(fight, 'objective_advanced', lambda: None)
        fight.objective_reset()
        while now[0] < 13:
            fight.objective_update()
            now[0] += 1
        assert reads == list(range(0, 13, int(every)))

    def test_not_full(self, lesson):
        lesson.show(AMMO, 1, 2)
        assert lesson.play(1)[1]
        # no counter was read
        lesson.show(AMMO, 0, 0)
        assert lesson.play(1)[1]

    def test_a_fight_goes_on(self, lesson):
        # The waves of a fight are no move, it is fought to its end
        lesson.show('击败敌人波次', 2, 2)
        assert lesson.play(3) == (['', '', ''], [])


class TestSteps:
    def test_a_row_the_table_does_not_have(self):
        # it differs from a row in its last words only
        assert match_objective_cut('施放普攻第三段时，长按攻击键并保持，施放重击第二型').key == 'dungeon_show_70'
        assert match_objective_cut('施放普攻第三段时，长按攻击键并保持，施放重击第三型') is None
        assert match_objective_cut('敌人攻击时，在恰当的时机进行闪避，触Lv.20').key == 'dungeon_show_149'

    @pytest.mark.parametrize('one, other, same', [
        # lines that are not in the table
        ('用新的武器击败第1波敌人', '用新的武器击败第2波敌人', False),
        ('用新的武器施放普攻第二段', '用新的武器施放普攻第三段', False),
        ('用新的武器击败第1波敌人', '用新的武器击败第1波故人', True),
        # an enemy's number read into the line (live 12-18)
        ('用新的武器击败所有的敌人', '用新的武器击败32所有的敌人', True),
        # 二 read as 工 (live 12-18)
        ('用新的武器施放重击第二型', '用新的武器施放重击第工型', True),
    ])
    def test_same_step(self, one, other, same):
        assert Objective(one).same_step(Objective(other)) is same
        assert Objective(other).same_step(Objective(one)) is same
