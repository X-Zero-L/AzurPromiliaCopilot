"""What may be the word SPECIAL above a plate at a camp, with none of its colours there (gate.EMPTY_LOOKS)"""
import numpy as np
import pytest

from tasks.combat import field
from tasks.kibo.plate import KiboPlate
from tasks.kibo.shiny import WORD_COLOUR
from tasks.particle import farm, gate
from tests.particle.test_gate import CAMP
from tests.particle.test_lock import BESIDE, COLOUR, OVER, OWN, UNREAD, WORD, Camp

NONE, HIGH, LOW, FULL = None, (WORD_COLOUR, 0.), (WORD_COLOUR - .01, WORD_COLOUR - .01), (.9, .8)


def colours(monkeypatch, shares):
    """word_colours() is shares[-1] from now on"""
    monkeypatch.setattr(gate, 'word_colours', lambda image, plate, plates=(): shares[-1])


def looks(monkeypatch, *rows, seconds=.8, still=False):
    """
    Args:
        rows (tuple): (reading, word_colours()) of each look at one plate

    Returns:
        tuple[CampGate, list[tuple[bool, bool]]]: If it counts as read on each, and if it is proven
    """
    camp, shares, found = Camp(monkeypatch), [NONE], []
    colours(monkeypatch, shares)
    with camp.ui.particle_gate(CAMP) as own:
        for number, (reading, share) in enumerate(rows):
            camp.seen = {OVER: reading}
            shares.append(share)
            image = np.full((720, 1280, 3), 0 if still else number, np.uint8)
            plates = [KiboPlate(OVER, 1., 1.5, level=True)]
            own.look(image, 100. + number * seconds, plates)
            found.append((bool(own.species(image, plates[0])), own.is_proven(image, plates)))
            assert own.is_empty_early(image, plates) == (own._tracked[1][OVER].empty_at > 0 and not found[-1][1])
    return own, found


@pytest.mark.parametrize('rows, read, proven', [
    ([(WORD, LOW)] * 4, [True] * 4, [False, False, True, True]),
    # It was read before, and is again: the looks that find nothing count from the first doubtful one on
    ([(OWN, NONE)] * 3 + [(WORD, LOW)] * 3, [True] * 6, [False, False, True, False, False, True]),
    ([(WORD, LOW), (OWN, LOW), (OWN, NONE)], [True] * 3, [False, False, True]),
    # One look with colours: it stays the word for this plate
    ([(WORD, HIGH), *[(WORD, LOW)] * 4], [False] * 5, [False] * 5),
    ([(WORD, LOW), (WORD, FULL), *[(WORD, LOW)] * 3], [True, *[False] * 4], [False] * 5),
    # Also where the name is not read, or nothing is taken for the word
    ([(WORD, LOW), (UNREAD, HIGH), *[(WORD, LOW)] * 3], [True, *[False] * 4], [False] * 5),
    ([(WORD, LOW), (OWN, HIGH), (WORD, LOW)], [True, True, False], [False] * 3),
    # Not in the open
    ([(WORD, NONE)] * 4, [False] * 4, [False] * 4),
    ([(WORD, LOW), (WORD, LOW), (WORD, NONE), (WORD, LOW)], [True, True, False, True], [False] * 4),
    # Something else told that this is no camp to be quick at
    ([(COLOUR, LOW), *[(WORD, LOW)] * 3], [False] * 4, [False] * 4),
])
def test_a_word_without_its_colours(monkeypatch, rows, read, proven):
    _, found = looks(monkeypatch, *rows)
    assert ([one for one, _ in found], [one for _, one in found]) == (read, proven)


def test_enough_looks_and_time(monkeypatch):
    rows = [(WORD, LOW)] * 8
    assert [proven for _, proven in looks(monkeypatch, *rows, seconds=.3)[1]] == [False] * 5 + [True] * 3
    # Seconds went by, on two looks only
    assert [proven for _, proven in looks(monkeypatch, *rows[:3], seconds=1.7)[1]] == [False, False, True]
    # The stream stands still
    assert not any(proven for _, proven in looks(monkeypatch, *rows, still=True)[1])


def test_not_on_jp(monkeypatch):
    """Two kibo with the word are on its recordings, too few"""
    monkeypatch.setattr(gate, 'game_lang', lambda: 'jp')
    assert not any(read for read, _ in looks(monkeypatch, *[(WORD, LOW)] * 4)[1])


@pytest.mark.parametrize('share, at, empty', [
    (LOW, OVER, True), (HIGH, OVER, False), (NONE, OVER, False), (LOW, BESIDE, False)])
def test_the_picture_right_before_a_hit(monkeypatch, share, at, empty):
    """It is no look: the plate has to be the one of the looks, and nothing there on this one either"""
    own, _ = looks(monkeypatch, *[(WORD, LOW)] * 3)
    colours(monkeypatch, [share])
    image = np.zeros((720, 1280, 3), np.uint8)
    assert own.is_word_empty(image, KiboPlate(at, 1., 1.5, level=True), []) == empty
    if empty:
        own.particle_doubt('test')
        assert not own.is_word_empty(image, KiboPlate(at, 1., 1.5, level=True), [])


def test_not_after_too_few_looks(monkeypatch):
    own, _ = looks(monkeypatch, *[(WORD, LOW)] * 2)
    assert not own.is_word_empty(np.zeros((720, 1280, 3), np.uint8), KiboPlate(OVER, 1., 1.5, level=True), [])


def test_no_hit_on_too_few_looks_and_no_wait(monkeypatch):
    """She looks on for a moment instead of KIBO_QUIET s"""
    camp = Camp(monkeypatch, cameras=[90.] * 200)
    ui, held = camp.ui, []
    colours(monkeypatch, [LOW])
    monkeypatch.setattr(farm.ParticleFarm, 'field_missed_look', lambda ui, known: '')
    monkeypatch.setattr(farm.ParticleFarm, 'field_plates_shown', lambda ui: [])
    with ui.particle_gate(CAMP):
        ui._field_starting, camp.on = True, True
        ui._field_missed_special = None
        for number in range(4):
            camp.seen = {OVER: WORD}
            camp.picture()[:] = number
            camp.now += .5
            assert not ui.field_kibo_plates()
            held.append(ui.field_start_held())
    assert held == ['the word not surely away'] * 2 + [''] * 2
    assert ui._field_kibo_at == 0. and not ui._particle_unsure


@pytest.mark.parametrize('first, held', [(HIGH, True), (NONE, False)])
@pytest.mark.parametrize('last_look', [False, True])
def test_a_wait_that_a_coloured_look_began(monkeypatch, first, held, last_look):
    """
    Her turn to the plate loses its track, not its place. Reads with the word taken back do not end that wait, a read
    with nothing like the word there does
    """
    camp, shares = Camp(monkeypatch), [first]
    ui = camp.ui
    colours(monkeypatch, shares)

    def look(reading, share):
        camp.seen, _ = {OVER: reading}, shares.append(share)
        camp.picture()[:] = len(shares)
        camp.now += .5
        if ui.field_kibo_plates():
            ui._field_kibo_at = camp.now
        return ui._field_kibo_at

    with ui.particle_gate(CAMP):
        ui._field_starting, ui._field_kibo_at = True, 0.
        if last_look:
            look(OWN, NONE)
            camp.seen, _ = {OVER: WORD}, shares.append(first)
            camp.picture()[:] = 99
            assert ui.particle_last_look() == 'a plate not read'
            began = ui._field_kibo_at
        else:
            began = look(WORD, first)
        ui.particle_tracks_lost()
        after = [look(WORD, LOW) for _ in range(4)]
        assert began and after[-1] == (began if held else 0.)
        assert bool(ui._particle_unsure) == held
        assert [look(OWN, LOW) for _ in range(2)][-1] == 0. and not ui._particle_unsure


@pytest.mark.parametrize('word, share, held', [
    ('word', LOW, ''), ('word', FULL, 'word'), ('word', NONE, 'word'), ('special', LOW, 'special')])
def test_the_word_on_the_last_picture(monkeypatch, word, share, held):
    """With every plate of that picture: another one may have moved over the word"""
    camp, asked = Camp(monkeypatch), []
    ui, others = camp.ui, [KiboPlate(BESIDE, 1., 1.5, level=True)]
    monkeypatch.setattr(field, 'plate_word', lambda image, plate: word)
    monkeypatch.setattr(ui, 'field_plates_shown', lambda: others)
    colours(monkeypatch, [LOW])
    with ui.particle_gate(CAMP) as own:
        camp.seen = {OVER: WORD}
        plate, = camp.plates()
        for number in range(3):
            own.look(np.full((720, 1280, 3), number, np.uint8), camp.now + number, [plate])
        monkeypatch.setattr(gate, 'word_colours', lambda image, plate, plates: asked.append(plates) or share)
        camp.picture()
        assert ui.field_word(plate) == held
    assert asked == ([others] if word == 'word' else [])
