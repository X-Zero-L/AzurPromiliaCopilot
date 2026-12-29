"""The shiny hunt turns the view once to a plate that is behind a button or at the edge, before it is a card"""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tasks.combat.field import KIBO_QUIET
from tasks.kibo.plate_view import is_plate_covered, plate_size_after
from tasks.map.control.joystick import Turned
from tests.kibo.test_farm import BARE, GONE, PLAIN, Hunt

# Below the scan button, and where the turn to it puts it; one beside it before and after the turn
HIDDEN = replace(Hunt.PLATE, icon=(300, 90))
CLEAR = replace(HIDDEN, icon=(585, 120))
BESIDE = replace(Hunt.PLATE, icon=(640, 300))
BESIDE_AFTER = replace(BESIDE, icon=(889, 292))
# Behind the menu then
OTHER = replace(Hunt.PLATE, icon=(760, 80))
BOUT = [BARE] * 3 + [GONE] * 6


class Uncover(Hunt):
    """`before`: the plates until the turn. `after`: (plates, bars) of the looks after it, the last one stays"""

    def __init__(self, monkeypatch, before, after, words=(), turned=None, looks=None):
        super().__init__(monkeypatch, looks or [(before, [])])
        self.after, self.words, self.turned, self.sign, self.fights = list(after), words, turned, False, False
        self.lines, self.old = [], 900.
        kibo, self.kibo.kibo_unread_at = self.kibo, self.old
        kibo.__dict__['joystick'] = self.stick = SimpleNamespace(look=None, camera_turn_rest=self.turn)
        for module in ('shiny', 'kibo'):
            monkeypatch.setattr(f'tasks.kibo.{module}.plate_word', self.word)
        monkeypatch.setattr('tasks.kibo.kibo.plate_name', lambda image, plate: '小浮蝶')
        loop = kibo.loop
        monkeypatch.setattr(kibo, 'loop', lambda timeout=None: self.pictures(timeout) if timeout else loop())
        monkeypatch.setattr(kibo, 'special_look', lambda interval, fight: self.lines.append('look'))
        monkeypatch.setattr(kibo, 'field_marker_sign', lambda since: self.sign)
        monkeypatch.setattr(kibo, 'special_look_now', lambda: None)
        monkeypatch.setattr(kibo, 'is_special_hidden', lambda: self.fights)
        monkeypatch.setattr(kibo, 'is_special_waiting', lambda: self.sign)
        monkeypatch.setattr(kibo, 'is_special_here', lambda census: False)
        monkeypatch.setattr(kibo, 'farm_special_sight', lambda: 'special')
        monkeypatch.setattr(kibo, 'farm_kill_special', lambda plate, name: 'missed')

    def pictures(self, timeout):
        end = self.now + timeout.limit
        while self.now < end:
            yield self.look()

    def word(self, image, plate):
        if plate.icon in self.words and self.now >= self.words[plate.icon][1]:
            return self.words[plate.icon][0]
        return 'word' if is_plate_covered(plate.icon, plate.scale) else ''

    def turn(self, degree):
        self.done.append('turn')
        self.at = self.now + 2.
        self.stick.look()
        assert self.lines
        self.now, self.looks = self.at, list(self.after)
        return self.turned or Turned(degree, True)


def test_a_plate_that_is_clean_after_the_turn_is_struck(monkeypatch):
    hunt = Uncover(monkeypatch, [HIDDEN, BESIDE], [([CLEAR, BESIDE_AFTER], [])] * 9 + BOUT)
    # The bar is where the plate went
    hunt.after[9:] = [([], [replace_bar(CLEAR)])] * 3 + [GONE] * 6
    scan = []
    monkeypatch.setattr(hunt.kibo, 'special_clear_scan', lambda: scan.append(hunt.now - hunt.at) or True)
    assert hunt.kill() == 'killed' and hunt.done[:2] == ['turn', 'lock'] and hunt.done.count('turn') == 1
    # The word above a plate has its time to show, and what was unread before is not forgotten
    assert scan[0] >= 1.5 and hunt.kibo.kibo_unread_at == hunt.old and hunt.stick.look is None
    (seconds, plain), = hunt.kibo._farm_uncovers
    assert plain and seconds >= 3.5


def test_beside_her_it_is_smaller_after_the_turn(monkeypatch):
    before, clear = replace(HIDDEN, icon=(60, 300), scale=1.7), replace(CLEAR, icon=(585, 330), scale=1.15)
    hunt = Uncover(monkeypatch, [before], [([clear], [])] * 9 + [([], [replace_bar(clear)])] * 3 + [GONE] * 6)
    assert hunt.kill() == 'killed' and 1.1 < plate_size_after(60, 1.7, -80.) < 1.3


def replace_bar(plate):
    return SimpleNamespace(x=plate.icon[0], y=plate.icon[1])


@pytest.mark.parametrize('before, after, words', [
    # Two are covered: no turn. The word is one that is seen, on a place that is free
    ([HIDDEN, OTHER], [([CLEAR], [])], {}),
    ([BESIDE], [([CLEAR], [])], {BESIDE.icon: ('word', 0.)}),
    ([HIDDEN, BESIDE], [([CLEAR], [])], {BESIDE.icon: ('word', 0.)}),
    # Over the top of the picture
    ([replace(HIDDEN, icon=(640, 10))], [([CLEAR], [])], {})])
def test_no_turn(monkeypatch, before, after, words):
    hunt = Uncover(monkeypatch, before, after, words=words)
    assert hunt.kill() == 'unsure' and hunt.done == [] and hunt.kibo.kibo_unread_at > hunt.old


@pytest.mark.parametrize('before, after, words', [
    # Gone, covered again, something is written above it: at once, or on the last look only
    ([HIDDEN], [([], [])], {}),
    ([HIDDEN], [([HIDDEN], [])], {}),
    ([HIDDEN], [([CLEAR], [])], {CLEAR.icon: ('word', 0.)}),
    ([HIDDEN], [([CLEAR], [])], {CLEAR.icon: ('word', 1005.)}),
    # Too large to tell how a special one reads, a size that is another kibo's
    ([replace(HIDDEN, scale=2.)], [([replace(CLEAR, scale=2.)], [])], {}),
    ([HIDDEN], [([replace(CLEAR, scale=1.5)], [])], {}),
    # One beside her that is large enough to be read after the turn, but is as large as before
    ([replace(HIDDEN, icon=(60, 300), scale=1.7)], [([replace(CLEAR, icon=(585, 330), scale=1.7)], [])], {}),
    # Elsewhere, two where it should be, the one beside it alone, one that came just now
    ([HIDDEN], [([replace(CLEAR, icon=(800, 300))], [])], {}),
    ([HIDDEN], [([CLEAR, replace(CLEAR, icon=(520, 160))], [])], {}),
    ([HIDDEN, replace(HIDDEN, icon=(350, 160))], [([replace(CLEAR, icon=(625, 180))], [])], {}),
    ([HIDDEN], [([CLEAR], [])] + [([CLEAR, BESIDE_AFTER], [])], {})])
def test_any_doubt_after_the_turn_is_a_card(monkeypatch, before, after, words):
    hunt = Uncover(monkeypatch, before, after, words=words)
    assert hunt.kill() == 'unsure' and hunt.done == ['turn']
    # Nothing is struck for a while, on the next visit either
    assert hunt.now - hunt.kibo.kibo_unread_at < KIBO_QUIET and not hunt.kibo._farm_uncovers[0][1]


def test_a_turn_that_did_not_come(monkeypatch):
    hunt = Uncover(monkeypatch, [HIDDEN], [([CLEAR], [])], turned=Turned(-37., False))
    assert hunt.kill() == 'unsure' and hunt.done == ['turn']


@pytest.mark.parametrize('what, result', [('sign', 'special'), ('fights', 'unsure')])
@pytest.mark.parametrize('late', [False, True])
def test_a_marker_or_a_fight_meanwhile(monkeypatch, what, result, late):
    hunt = Uncover(monkeypatch, [HIDDEN], [([CLEAR], [])])
    if late:
        # While she waits for the word
        monkeypatch.setattr(hunt.kibo, 'special_look',
                            lambda interval, fight: hunt.done.count('turn') and hunt.now > hunt.at + 1.
                            and setattr(hunt, what, True))
        hunt.lines.append('look')
    else:
        turn = hunt.turn
        hunt.stick.camera_turn_rest = lambda degree: (turn(degree), setattr(hunt, what, True))[0]
    assert hunt.kill() == result and hunt.done == ['turn']


@pytest.mark.parametrize('what, result', [('sign', 'special'), ('fights', 'unsure')])
def test_only_the_last_picture_shows_it(monkeypatch, what, result):
    hunt = Uncover(monkeypatch, [PLAIN[0][0]], [([CLEAR], [])], looks=[PLAIN] * 2 + [([HIDDEN], [])])
    # At the second look nothing after the turn asks for it any more: one picture, those of the wait, the last one
    monkeypatch.setattr(hunt.kibo, 'special_look', lambda interval, fight: hunt.lines.append(hunt.now))
    pictures = hunt.pictures

    def waited(timeout):
        yield from pictures(timeout)
        setattr(hunt, what, True)
    hunt.pictures = waited
    assert hunt.kill() == result and hunt.done == ['scan', 'turn'] and hunt.lines[-1] == hunt.now


@pytest.mark.parametrize('when', [0., 1005.])
def test_a_special_one_behind_the_button(monkeypatch, when):
    hunt = Uncover(monkeypatch, [HIDDEN], [([CLEAR], [])], words={CLEAR.icon: ('special', when)})
    assert hunt.kill() == 'missed' and hunt.done == ['turn']


def test_a_plate_unread_on_the_look_round_keeps_its_time(monkeypatch):
    hunt = Uncover(monkeypatch, [HIDDEN], [([CLEAR], [])])
    hunt.kibo.kibo_unread_at = before = hunt.now - 5.
    assert hunt.kill() == 'unsure' and hunt.done == [] and hunt.kibo.kibo_unread_at == before


def test_covered_on_the_second_look(monkeypatch):
    # Once in a visit: it walks behind the button after the scan, both looks are at the new view then
    after = [([CLEAR], [])] * 9 + [([], [replace_bar(CLEAR)])] * 3 + [GONE] * 6
    hunt = Uncover(monkeypatch, [], after, looks=[PLAIN] * 2 + [([HIDDEN], [])])
    assert hunt.kill() == 'killed' and hunt.done[:3] == ['scan', 'turn', 'lock']
    # And covered once more
    hunt = Uncover(monkeypatch, [HIDDEN], [([CLEAR], [])] * 5 + [([HIDDEN], [])])
    assert hunt.kill() == 'unsure' and hunt.done.count('turn') == 1 and 'lock' not in hunt.done


def test_not_in_the_bout(monkeypatch):
    hunt = Uncover(monkeypatch, [], [], looks=[PLAIN] * 5 + [([HIDDEN], [])])
    assert hunt.kill() == 'unsure' and 'turn' not in hunt.done
