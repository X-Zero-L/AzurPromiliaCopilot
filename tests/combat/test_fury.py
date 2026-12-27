"""The word 「FURY」 under the HP bar at the top (tasks/combat/fury.py)"""
import pytest

from tasks.combat import fury
from tasks.combat.fury import WORD_AREA, WORD_GONE, FuryLog, is_fury
from tests.combat.test_field import clock, field, frame  # noqa: F401

ORANGE = 236, 150, 60


def angry(image):
    """The word written on a picture"""
    x1, y1, x2, y2 = WORD_AREA
    image = image.copy()
    image[y1:y2, x1:x2][fury._word()[0]] = ORANGE
    return image


@pytest.fixture
def lines(monkeypatch):
    rows = []
    monkeypatch.setattr(fury.logger, 'attr', lambda name, text: rows.append((name, text)))
    return rows


def test_the_word():
    for name in ('combat/field_elite', 'combat/manual_wave'):
        assert not is_fury(frame(name)) and is_fury(angry(frame(name)))
    # Something orange behind the bar is not the word
    image = frame('combat/field_elite').copy()
    x1, y1, x2, y2 = WORD_AREA
    image[y1:y2, x1:x2] = ORANGE
    assert not is_fury(image)


def test_its_begin_and_its_end_are_written_down(lines):
    calm, log = frame('combat/field_elite'), FuryLog()
    log.look(calm, 100., hp=.9, slot=1)
    assert not lines
    log.look(angry(calm), 101., hp=.8, slot=1, name='环影猴', since=62.)
    # An effect over the word on one look ends nothing
    log.look(calm, 102., hp=.7, slot=1)
    log.look(angry(calm), 102.3, hp=.6, slot=1)
    log.look(calm, 126., hp=.5, slot=2)
    assert len(lines) == 1 and '环影猴, 62 s' in lines[0][1] and 'own HP 80% (slot 1)' in lines[0][1]
    log.look(calm, 126.1 + WORD_GONE, hp=.4, slot=2)
    assert len(lines) == 2
    text = lines[1][1]
    # What was read on the first look without it, no hit after that
    assert 'over after 1 s' in text and 'own HP 80% (slot 1)' in text and 'own HP 50% (slot 2)' in text
    assert text.count('its HP') == 2 and '1 bars left' in text
    log.look(calm, 130.)
    assert len(lines) == 2


def test_a_fight_that_ends_in_it(lines):
    log = FuryLog()
    log.look(angry(frame('combat/field_elite')), 101.)
    log.end()
    log.end()
    assert len(lines) == 2 and 'the end of the fight' in lines[1][1] and 'own HP unread' in lines[1][1]


def test_it_changes_nothing_in_a_fight(clock, lines):  # noqa: F811
    def fight(screen):
        main = field(clock, screen)
        main.is_combo = lambda: True
        main.field_fight(timeout=12, provoke=True)
        return main.inputs
    calm = frame('combat/field_elite')
    before = fight(calm)
    assert not any(name == 'Fury' for name, _ in lines)
    assert fight(angry(calm)) == before and before
    assert sum(name == 'Fury' for name, _ in lines) == 2
