"""
Whose HP bar is shown is known all through a fight. Until 0.4.47 nothing was read any more after two readings, a level
counted as one: a second boss that joined was never looked at, not even a 星彩 one.
"""
import pytest

import cv2
import numpy as np
from pathlib import Path

from tasks.combat.boss_name import (
    BOSS_HIDDEN_LOOKS, BOSS_HIDDEN_SECONDS, BOSS_NAME_OCR_INTERVAL, BOSS_NAME_SECONDS, BOSS_UNREAD_READINGS,
    BossLetters, BossNames)
from tasks.world.keywords import WorldBoss

COMBAT = Path(__file__).parents[2] / 'collection' / 'combat'
LOOK = .2


def frame(name):
    return cv2.cvtColor(cv2.imread(str(COMBAT / f'{name}.webp')), cv2.COLOR_BGR2RGB)


# 钻山蜥 and 菜鸡 on their bars, and a look without letters
ONE, TWO = frame('field_elite'), frame('hp_blue')
COVERED = np.full_like(ONE, 120)


class Fight:
    """Looks every 0.2 s at what is given, with the names an OCR would read there. In a quest, if not `strict`"""

    def __init__(self, strict=False, look=LOOK, **kwargs):
        self.now = 100.
        self.look = look
        self.text = ''
        self.read_at = []
        self.names = BossNames(self.read, strict=strict, **kwargs)

    def read(self, image):
        self.read_at.append(self.now)
        return self.text.pop(0) if isinstance(self.text, list) else self.text

    def looks(self, image, text, seconds, shown=True, ends=2):
        """
        Returns:
            tuple[str, float]: Special name, and the seconds in which nothing may be pressed
        """
        self.text, waited = text, 0.
        for _ in range(round(seconds / self.look)):
            special = self.names.look(image, shown, self.now, ends)
            if special:
                return special, waited
            if self.names.is_given_up(self.now):
                return 'given up', round(waited, 1)
            waited += self.look * self.names.wait(self.now)
            self.now += self.look
        return '', round(waited, 1)

    @property
    def number(self):
        return len(self.read_at)


def known(**kwargs):
    fight = Fight(**kwargs)
    assert fight.looks(ONE, '钻山蜥', 5) == ('', 0)
    assert fight.number == 2 and fight.names.names == ['钻山蜥']
    return fight


class TestLetters:
    def test_same_name(self):
        letters = BossLetters(ONE)
        assert letters and letters.same(ONE)
        # Whatever is behind it, and a hit that lights up the scene
        lit = np.where(ONE.min(axis=2, keepdims=True) >= 190, ONE, 255 - ONE // 3)
        assert letters.same(lit.astype(np.uint8))

    def test_other_name(self):
        assert BossLetters(ONE).share(TWO) < .6 and BossLetters(TWO).share(ONE) < .6

    def test_more_before_the_name(self):
        # The line is centred, 星彩 before the name moves it by one letter
        moved = ONE.copy()
        moved[14:44, 497:800] = ONE[14:44, 480:783]
        assert not BossLetters(ONE).same(moved)

    def test_no_letters(self):
        assert not BossLetters(COVERED) and not BossLetters(COVERED).same(COVERED)


class TestOneBoss:
    def test_two_readings_are_enough(self):
        fight = known()
        assert fight.looks(ONE, '', 60) == ('', 0) and fight.number == 2

    def test_a_flash_over_the_name(self):
        # One reading that says nothing, and the next look shows the letters again
        fight = known()
        assert fight.looks(COVERED, '', LOOK) == ('', LOOK)
        assert fight.looks(ONE, '', 30) == ('', 0) and fight.number == 3

    @pytest.mark.parametrize('seconds', (LOOK, 3))
    def test_the_bar_is_gone_for_a_moment(self, seconds):
        # The same letters are back: the same boss
        fight = known()
        assert fight.looks(ONE, '', seconds, shown=False) == ('', 0)
        assert fight.looks(ONE, '钻山蜥', 30) == ('', 0) and fight.number == 2

    def test_it_fades_out(self):
        # The letters go before the bar: no long wait next to the others that still fight
        fight = known()
        fight.looks(COVERED, '', LOOK)
        assert fight.looks(COVERED, '', 10, shown=False)[1] <= fight.names.confirm

    def test_letters_that_cannot_be_kept(self):
        # Read, but too pale to be told again: read now and then, not on every look
        fight = Fight()
        assert fight.looks(COVERED, '钻山蜥', 30) == ('', 0)
        assert fight.number <= 30 / BOSS_NAME_OCR_INTERVAL + 2


class TestAnotherBoss:
    def test_special_one_in_place_of_the_first(self):
        fight = known()
        assert fight.looks(TWO, '星彩菜鸡', 5) == ('星彩菜鸡', 0)
        assert fight.read_at[-1] == fight.now, 'on the first look'

    @pytest.mark.parametrize('gap', (0, LOOK, 5))
    def test_its_name_is_not_read_at_once(self, gap):
        fight = known()
        fight.looks(TWO, '', gap, shown=False)
        special, waited = fight.looks(TWO, ['', 'Lv.63 ELITE', '异色菜鸡'], 5)
        # Nothing is pressed in between
        assert special == '异色菜鸡' and waited == pytest.approx(fight.now - 105 - gap)

    def test_a_word_that_may_be_special(self):
        # One letter is left of the word: nothing is pressed until it is told
        fight = known()
        special, waited = fight.looks(TWO, ['彩蓝羽西格尼', '', '', '彩蓝羽西格尼'], 5)
        assert special == '彩蓝羽西格尼' and waited > 0

    def test_a_doubt_that_stays(self):
        # Not told as a special one, and nothing is pressed
        fight = known()
        assert fight.looks(TWO, ['彩蓝羽西格尼'] + [''] * 99, 2.8) == ('', 2.8)
        assert not fight.names.unsure(fight.now - LOOK)
        assert fight.looks(TWO, [''] * 99, .4) == ('', .4) and fight.names.unsure(fight.now) == '彩蓝羽西格尼'

    def test_the_word_misread(self):
        # Another one than expected, and its 星彩 was read as 是彩: told by the second reading, not hit before it
        for boss in (None, WorldBoss.find('WorldBoss_1001010')):
            fight = known(boss=boss)
            special, waited = fight.looks(TWO, '是彩环影猴', 5)
            assert special == '是彩环影猴' and waited == pytest.approx(LOOK)

    def test_a_letter_too_many(self):
        # 12-07: 落星猫人, 落星猫心, 落星猫 within 1.2 s. No fight is given up for that, it waits until the name is read
        fight = Fight()
        assert fight.looks(ONE, ['落星猫人', '落星猫心'] + ['落星猫'] * 9, 5) == ('', pytest.approx(3 * LOOK))
        assert fight.names.names == ['落星猫'] and fight.number == 4

    def test_a_letter_that_stays(self):
        fight = Fight()
        assert fight.looks(ONE, '也环影猴', 3.2) == ('', pytest.approx(3.2))
        assert fight.names.unsure(fight.now) == '也环影猴' and fight.names.names == []

    def test_plain_one(self):
        # Read twice as the first one was, without a wait
        fight = known()
        assert fight.looks(TWO, '菜鸡', 30) == ('', 0)
        assert fight.number == 4 and fight.names.names == ['钻山蜥', '菜鸡']
        # And back to the first one
        assert fight.looks(ONE, '钻山蜥', 30) == ('', 0) and fight.number == 5

    def test_name_that_is_never_read(self):
        # It is fought after a moment, and read now and then
        fight = known()
        assert fight.looks(TWO, '', 30) == ('', pytest.approx(BOSS_NAME_SECONDS, abs=LOOK))
        assert fight.number <= 2 + BOSS_NAME_SECONDS / fight.names.confirm + 30 / BOSS_NAME_OCR_INTERVAL


class TestLevel:
    def test_a_level_is_no_name(self):
        # Live 12-24: 「Lv.63 ELITE」 twice, then nothing was read any more
        fight = Fight()
        special, waited = fight.looks(ONE, 'Lv.63ELITE', 10)
        assert not special and waited == pytest.approx(BOSS_NAME_SECONDS, abs=LOOK) and fight.names.names == []
        assert fight.looks(ONE, '星彩钻山蜥', 5)[0] == '星彩钻山蜥'

    def test_it_costs_little(self):
        fight = Fight()
        fight.looks(ONE, 'Lv.63ELITE', 60)
        assert fight.number <= BOSS_NAME_SECONDS / fight.names.confirm + 60 / BOSS_NAME_OCR_INTERVAL


class TestNameNeeded:
    """The open world: nothing is pressed before the name was read twice, and without a name it is left alone"""

    def known(self, **kwargs):
        fight = Fight(strict=True, **kwargs)
        # No longer than the bar has to be there anyway before it counts
        assert fight.looks(ONE, '钻山蜥', 5) == ('', pytest.approx(fight.names.confirm, abs=.01))
        assert fight.number == 2 and fight.names.names == ['钻山蜥']
        return fight

    def test_an_ordinary_one(self):
        # Read at once, and no reading and no wait after that
        fight = self.known()
        assert fight.looks(ONE, '', 60) == ('', 0) and fight.number == 2

    def test_no_wait_beyond_that_of_the_bar(self):
        fight = Fight(strict=True)
        while not fight.names.is_shown(fight.now - LOOK):
            fight.looks(ONE, '钻山蜥', LOOK)
        assert not fight.names.wait(fight.now - LOOK)

    @pytest.mark.parametrize('look', (.1, .2, 1.5, 4.))
    @pytest.mark.parametrize('text', ('', 'Lv.63ELITE'))
    def test_never_read(self, look, text):
        # As many readings on a slow host, however long they take
        fight = Fight(strict=True, look=look)
        special, waited = fight.looks(ONE, text, 60)
        assert special == 'given up' and fight.number == BOSS_UNREAD_READINGS
        assert waited == pytest.approx(fight.now - 100., abs=.06), 'a hit was free before that'

    def test_the_fight_of_12_24(self):
        # 20:22:49.555 and 53.180 on a host under load: 3 s were over after two readings, and it was fought to the end
        fight = Fight(strict=True)
        # On a real bar here. It was the plate over a head that time, see TestPlate
        for now, text in ((49.555, 'Lv.63ELITE'), (53.180, 'LV.63EI.ITE'), (56.8, ''), (60.4, 'Lv.63ELITE')):
            fight.now = 100. + now
            assert fight.looks(ONE, text, LOOK) == ('', LOOK)
        fight.now = 164.
        assert fight.looks(ONE, '', LOOK) == ('given up', 0)

    def test_the_bar_is_hidden_on_every_second_look(self):
        fight, waited, looks = Fight(strict=True), 0, 0
        while 1:
            looks += 1
            special, seconds = fight.looks(ONE, '', LOOK, shown=bool(looks % 2))
            if special:
                break
            waited += seconds
        assert special == 'given up' and fight.number == BOSS_UNREAD_READINGS
        assert waited == pytest.approx(LOOK * (looks - 1))
        # And with a name: free after the second reading, not after the first
        fight = Fight(strict=True)
        for looks in range(20):
            free = not fight.looks(ONE, '钻山蜥', LOOK, shown=not looks % 2)[1]
            assert free == (fight.number >= 2)

    def test_the_bar_is_gone_for_seconds_and_back(self):
        # Four seconds without it are no name either
        fight = Fight(strict=True)
        for _ in range(BOSS_UNREAD_READINGS - 1):
            assert fight.looks(ONE, '', LOOK) == ('', LOOK)
            assert fight.looks(COVERED, '', 4, shown=False) == ('', 4)
        assert fight.looks(ONE, '', LOOK) == ('given up', 0)

    @pytest.mark.parametrize('text, looks, end', (('', 2, 'given up'), ('钻山蜥', 1, 'given up'), ('', 1, '')))
    def test_the_bar_does_not_come_back(self, text, looks, end):
        # Not read, or once only. On one look and without a name it was no bar (12-24 02:45): forgotten after the wait
        fight = Fight(strict=True)
        fight.looks(ONE, text, looks * LOOK)
        assert fight.looks(COVERED, '', 30, shown=False) == (
            end, pytest.approx(BOSS_HIDDEN_SECONDS - LOOK, abs=LOOK + .01))
        if not end:
            # And it starts anew if it comes back
            assert not fight.names.first and fight.looks(ONE, '', 30)[0] == 'given up'

    def test_the_bar_is_hidden_on_a_slow_host(self):
        # 5 s are three looks there, an effect hides the bar for as long now and then
        fight = Fight(strict=True, look=1.7)
        fight.looks(ONE, '', 3.4)
        assert fight.looks(COVERED, '', 1.7 * (BOSS_HIDDEN_LOOKS - 1), shown=False)[0] == ''
        assert fight.looks(ONE, '钻山蜥', 10)[0] == '' and fight.names.confirmed
        fight = Fight(strict=True, look=1.7)
        fight.looks(ONE, '', 3.4)
        assert fight.looks(COVERED, '', 1.7 * (BOSS_HIDDEN_LOOKS + 1), shown=False)[0] == 'given up'

    def test_two_names_in_turn_are_no_name(self):
        # Two plain readings of two names, of letters that change each time: no hit, and not forever
        fight = Fight(strict=True)
        for look in range(200):
            special, seconds = fight.looks((ONE, TWO)[look // 3 % 2], ('钻山蜥', '菜鸡')[look // 3 % 2], LOOK)
            if special:
                break
            assert seconds
        assert special == 'given up' and look < 30

    @pytest.mark.parametrize('look', (.2, 1.5))
    def test_a_plain_reading_and_then_a_special_one(self, look):
        fight = Fight(strict=True, look=look)
        special, waited = fight.looks(ONE, ['钻山蜥', '星彩钻山蜥'], 10)
        assert special == '星彩钻山蜥' and waited == pytest.approx(fight.now - 100., abs=.06)

    def test_known_and_gone(self):
        # An effect over the letters as it falls: no fight is given up for that
        fight = self.known()
        fight.looks(COVERED, '', LOOK)
        special, waited = fight.looks(COVERED, '', 30, shown=False)
        assert not special and waited <= fight.names.confirm

    def test_known_and_covered_for_long(self):
        # Its bar was there all the time: as before, no fight is given up for an effect
        fight = self.known()
        special, waited = fight.looks(COVERED, '', 30)
        assert not special and waited == pytest.approx(BOSS_NAME_SECONDS, abs=LOOK)

    def test_the_bar_of_a_known_one_comes_back(self):
        # A moment later it may be another one. The same letters say that it is not
        fight = self.known()
        fight.looks(COVERED, '', 10, shown=False)
        assert fight.looks(ONE, '', 30) == ('', 0) and fight.number == 2
        # Other letters are read twice, also with the name of before
        fight.looks(COVERED, '', 10, shown=False)
        assert fight.looks(TWO, '钻山蜥', 30) == ('', pytest.approx(fight.names.confirm, abs=LOOK + .01))
        assert fight.number == 4
        fight.looks(COVERED, '', 10, shown=False)
        fight.names.letters = BossLetters(ONE)
        assert fight.looks(TWO, '', 30)[0] == 'given up'
        # The other one shows for a look only
        fight = self.known()
        fight.looks(COVERED, '', 10, shown=False)
        assert fight.looks(TWO, '', LOOK) == ('', LOOK)
        # That was no bar: forgotten after the wait
        assert fight.looks(COVERED, '', 30, shown=False) == (
            '', pytest.approx(BOSS_HIDDEN_SECONDS - LOOK, abs=LOOK + .01))

    @pytest.mark.parametrize('gap', (0, LOOK, 5))
    def test_a_special_one_in_place_of_a_known_one(self, gap):
        fight = self.known()
        fight.looks(TWO, '', gap, shown=False)
        assert fight.looks(TWO, '星彩菜鸡', 5) == ('星彩菜鸡', 0)

    def test_another_one_in_place_of_a_known_one(self):
        fight = self.known()
        assert fight.looks(TWO, '菜鸡', 30) == ('', pytest.approx(fight.names.confirm, abs=.01))
        assert fight.number == 4

    def test_a_flash_over_the_name(self):
        fight = self.known()
        assert fight.looks(COVERED, '', LOOK) == ('', LOOK)
        assert fight.looks(ONE, '', 30) == ('', 0)
        # The name is still read below it: no wait at all
        assert fight.looks(COVERED, '钻山蜥', LOOK) == ('', 0) and fight.looks(ONE, '', 30) == ('', 0)

    def test_letters_that_cannot_be_kept(self):
        fight = Fight(strict=True)
        assert fight.looks(COVERED, '钻山蜥', 30) == ('', pytest.approx(fight.names.confirm, abs=.01))
        assert fight.number <= 30 / BOSS_NAME_OCR_INTERVAL + 2

    def test_a_doubt_that_stays(self):
        fight = Fight(strict=True)
        # Told to the player as one that may be special, see unsure()
        assert fight.looks(ONE, ['彩蓝羽西格尼'] + [''] * 99, 3) == ('', 3)
        assert fight.names.unsure(fight.now) == '彩蓝羽西格尼'


class TestPlate:
    """
    Close up the plate over the head of an elite, `Lv.63 ELITE`, stands where the boss bar is, and its outline looks
    like the middle of one (live 12-24 20:22, a camp). It never has a name
    """
    PLATE = np.roll(frame('enemy_golem'), 5, 0)

    @pytest.mark.parametrize('strict', (True, False))
    @pytest.mark.parametrize('text, ends', (('Lv.35ELITE', 0), ('LV.35EI.ITE', 0), ('', 0), ('Lv.35ELI', 1)))
    def test_no_bar(self, text, ends, strict):
        fight = Fight(strict=strict)
        assert fight.looks(self.PLATE, text, 60, shown=bool(ends), ends=ends) == ('', 0)
        assert fight.names.is_plate and not fight.names.first and not fight.names.is_shown(fight.now)
        assert fight.number <= 60 / fight.names.confirm + 1

    @pytest.mark.parametrize('ends', (0, 1))
    def test_a_name_makes_it_a_bar(self, ends):
        # An effect over the ends of a real one
        fight = Fight(strict=True)
        assert fight.looks(ONE, '星彩钻山蜥', 5, shown=bool(ends), ends=ends) == ('星彩钻山蜥', 0)
        fight = Fight(strict=True)
        special, waited = fight.looks(ONE, '钻山蜥', 5, shown=bool(ends), ends=ends)
        assert not special and waited == pytest.approx(fight.names.confirm, abs=.01) and not fight.names.is_plate

    def test_one_end_and_nothing_read(self):
        # That is no proof of a plate
        fight = Fight(strict=True)
        assert fight.looks(COVERED, '', 30, ends=1)[0] == 'given up'

    def test_the_ends_of_a_known_one_are_covered(self):
        fight = Fight(strict=True)
        fight.looks(ONE, '钻山蜥', 5)
        assert fight.looks(ONE, '', 30, shown=False, ends=0) == ('', 0)
        assert fight.number == 2 and not fight.names.is_plate

    def test_a_special_one_joins(self):
        fight = Fight(strict=True)
        fight.looks(self.PLATE, 'Lv.35ELITE', 5, shown=False, ends=0)
        assert fight.looks(TWO, '星彩菜鸡', 5) == ('星彩菜鸡', 0)

    def test_the_bar_of_an_unread_one_goes_behind_it(self):
        # What was a bar stays one: the plate is no reason to hit
        fight = Fight(strict=True)
        fight.looks(ONE, '', 2 * LOOK)
        special, waited = fight.looks(self.PLATE, 'Lv.35ELITE', 30, shown=False, ends=0)
        assert special == 'given up' and waited == pytest.approx(BOSS_HIDDEN_SECONDS, abs=2 * LOOK)
