"""
The species a plate surely names. collection/kibo/plate_names.webp: plates cut out of frames of 12-23, of a camp of
木兜兜 and of a 星彩松野鹿 with plain ones around it.
"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from tasks.explore.minigames.challenge_plates import PlateGate
from tasks.kibo.plate import KiboPlate, guard_plates
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.shiny import NAME_BEHIND, OcrPlateSpecies, plate_reading, plate_species

NAMES = PlateGate(None, species=[], label='test').known


@pytest.fixture(scope='module')
def image():
    path = Path(__file__).parents[2] / 'collection' / 'kibo' / 'plate_names.webp'
    return cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)


def plate(image, x, y):
    plates = guard_plates(image, area=(x - 130, y - 40, x + 70, y + 50))
    return plates[0] if plates else KiboPlate((x, y), 1., level=True)


@pytest.mark.parametrize('at, species', [
    # Without the icon of a species that was caught, 500518 with the blue box of an elite
    ((230, 120), 500516), ((450, 120), 500516), ((670, 120), 500518), ((890, 120), 500518),
    # Half behind a flower
    ((230, 260), 0),
    # With the icon
    ((450, 260), 500208), ((670, 260), 500208),
    # 星彩松野鹿
    ((890, 260), 0), ((1110, 260), 0), ((230, 400), 0),
])
def test_plates(image, at, species):
    assert plate_species(image, plate(image, *at), NAMES) == species


@pytest.mark.parametrize('dot', [0, 1.5, 2, 3, 4, 6])
@pytest.mark.parametrize('at', [(230, 120), (450, 120), (670, 120), (890, 120), (450, 260), (670, 260)])
def test_a_tag_that_does_not_show(image, at, dot):
    """
    The name shifted by the half of a tag of two glyphs, as if a leaf hid the tag, and a light on that leaf where the
    icon would be: the middle of a plate with an icon is farther right
    """
    found = plate(image, *at)
    x, y = at
    shifted = image.copy()
    if dot:
        cv2.circle(shifted, found.icon, int(round(dot * found.scale)), (240, 240, 240), -1)
    line = slice(y + int(5 * found.scale), y + int(20 * found.scale))
    move = int(round(7.5 * found.scale))
    shifted[line, x - 100 + move:x + 60] = image[line, x - 100:x + 60 - move]
    assert plate_species(shifted, found, NAMES) == 0


def flowers(image, found, *sides):
    """
    White strokes as of the flowers and tracker texts of 12-25 19:23 in the rows of the name, some px beside it

    Args:
        sides (tuple[int, int]): From and to, px from the icon on a plate of normal size
    """
    x, y = found.icon
    drawn = image.copy()
    for first, last in sides:
        for number, off in enumerate(range(first, last, 4)):
            at = [(int(round(x + (off + dx) * found.scale)), int(round(y + dy * found.scale)))
                  for dx, dy in ((0, 8 + number % 3), (3, 14 - number % 2))]
            cv2.line(drawn, *at, (225, 232, 240), max(int(round(found.scale)), 1), cv2.LINE_AA)
    return drawn


def moved(image, found, glyphs):
    """The name line of a plate `glyphs` farther to the right, half of the glyphs that are hidden before it"""
    x, y = found.icon
    line = slice(max(y + int(5 * found.scale), 0), y + int(20 * found.scale))
    move, left, right = int(round(7.5 * glyphs * found.scale)), max(x - 100, 0), min(x + 60, image.shape[1])
    shifted = image.copy()
    shifted[line, left + move:right] = image[line, left:right - move]
    return shifted


PLAIN = [(230, 120), (450, 120), (670, 120), (890, 120), (450, 260), (670, 260)]
LEFT, RIGHT = (-62, -30), (8, 26)


@pytest.mark.parametrize('sides', [(LEFT,), (RIGHT,), (LEFT, RIGHT)])
def test_flowers_beside_the_name(image, sides):
    """Its own glyphs tell where it stands, whatever makes the line wider. Most are read, not one with a hidden tag"""
    read = 0
    for at in PLAIN:
        found = plate(image, *at)
        species = plate_species(image, found, NAMES)
        read += plate_species(flowers(image, found, *sides), found, NAMES) == species
        for glyphs in (.5, 1., 1.5):
            shown = moved(image, found, glyphs)
            assert not plate_species(shown, found, NAMES), (at, glyphs)
            assert not plate_species(flowers(shown, found, *sides), found, NAMES), (at, glyphs)
    assert read >= 4


@pytest.mark.parametrize('hidden', [(-36, -17), (-36, -25)])
@pytest.mark.parametrize('at', [(890, 260), (1110, 260), (230, 400)])
def test_a_special_kibo_whose_tag_is_covered(image, at, hidden):
    """星彩松野鹿 behind a leaf, 星彩 or 星 alone, with flowers on it and without"""
    found = plate(image, *at)
    x, y = found.icon
    covered = image.copy()
    first, last = (int(round(x + off * found.scale)) for off in hidden)
    rows = slice(y + int(4 * found.scale), y + int(20 * found.scale))
    covered[rows, first:last] = (40, 78, 46)
    for shown in (covered, flowers(covered, found, LEFT), flowers(covered, found, LEFT, RIGHT)):
        assert not plate_species(shown, found, NAMES)


@pytest.mark.parametrize('cut', range(-30, 31, 6))
@pytest.mark.parametrize('right', [False, True])
def test_a_name_at_the_edge_of_the_screen(image, right, cut):
    """Whatever the edge leaves of a name that a hidden tag moved, it is not sure"""
    for at in ((230, 120), (450, 260)):
        found = plate(image, *at)
        x = found.icon[0]
        edge = x + cut if right else x - 66 + cut
        for shown in (moved(image, found, 1.), flowers(moved(image, found, 1.), found, LEFT, RIGHT)):
            part = shown[:, :edge] if right else shown[:, edge:]
            there = KiboPlate((x if right else x - edge, found.icon[1]), 1., scale=found.scale, level=True)
            assert not plate_species(np.ascontiguousarray(part), there, NAMES)


@pytest.fixture
def jp(monkeypatch):
    """Plates cut out of frames of the JP client, of 12-23: narrower glyphs, and a tag of three"""
    monkeypatch.setattr('tasks.kibo.shiny.game_lang', lambda: 'jp')
    path = Path(__file__).parents[2] / 'collection' / 'kibo' / 'jp_plate_names.webp'
    return cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)


@pytest.mark.parametrize('at, species', [
    ((230, 120), 500516), ((450, 120), 500517), ((670, 120), 500213), ((890, 120), 500298), ((1110, 120), 500369),
    # The last glyph 「ー」 is right below the icon
    ((450, 260), 500518),
    # Half behind grass, and 星彩のキャバード
    ((670, 260), 0), ((890, 260), 0), ((1110, 260), 0),
])
def test_jp_plates(jp, at, species):
    assert plate_species(jp, plate(jp, *at), NAMES) == species


@pytest.mark.parametrize('at', [(230, 120), (450, 120), (670, 120), (890, 120), (1110, 120), (450, 260)])
def test_a_jp_tag_that_does_not_show(jp, at):
    """「異彩の」 or 「星彩の」 hidden: the name moves by one glyph and a half"""
    found = plate(jp, *at)
    x, y = found.icon
    shifted = jp.copy()
    line = slice(y + int(9 * found.scale), y + int(20 * found.scale))
    move = int(round(9 * found.scale))
    shifted[line, x - 100 + move:x + 60] = jp[line, x - 100:x + 60 - move]
    assert plate_species(shifted, found, NAMES) == 0


@pytest.mark.parametrize('at', [(230, 120), (450, 120), (670, 120), (890, 120), (1110, 120), (450, 260)])
def test_a_jp_name_with_flowers_beside_it(jp, at):
    """Where its glyphs stand is not asked on JP: as before it is not sure, with a hidden tag or without one"""
    found = plate(jp, *at)
    for shown in (jp, moved(jp, found, 1.2), moved(jp, found, .6)):
        species = plate_species(flowers(shown, found, LEFT, RIGHT), found, NAMES)
        assert not species or shown is jp and species == plate_species(jp, found, NAMES)


def test_no_jp_plate_without_the_icon(image, monkeypatch):
    """None was seen yet, so where the name stands there is not known"""
    found = plate(image, 230, 120)
    assert plate_species(image, found, NAMES)
    monkeypatch.setattr('tasks.kibo.shiny.game_lang', lambda: 'jp')
    assert not plate_species(image, found, NAMES)


def test_a_name_of_another_colour(image):
    """As the level and the name on the big map: gold"""
    found = plate(image, 230, 120)
    gold = image.copy()
    gold[125:145, 150:250, 2] = gold[125:145, 150:250, 2] // 2
    assert plate_species(gold, found, NAMES) == 0


@pytest.mark.parametrize('text, name, behind, before, sure', [
    # 12-25 19:34 and 19:46. The best fit and well before any other, but behind what the model makes of 啵
    ('酸贼丁', '啵啵丁', 13.3, 13.9, True), ('小喜婴', '小暮鸮', 11., 9., True),
    ('版味丁', '啵啵丁', 17.4, 13.9, True), ('版丁', '啵啵丁', 23.9, 13.9, False),
    ('酸贼丁', '啵啵丁', 13.3, 1.4, False),
    # A name the model reads well is not that far behind
    ('森林浮', '森浮浮', 13.3, 13.9, False)])
def test_a_name_the_model_hardly_knows(image, monkeypatch, text, name, behind, before, sure):
    found = plate(image, 230, 120)
    monkeypatch.setattr(OcrPlateSpecies, 'ocr_among', lambda self, image, names: (text, name, -behind, behind, before))
    kibo, read, why = plate_reading(image, found, NAMES)
    assert (kibo, why) == ((KiboSpecies.find(name).id, '') if sure else (0, 'text')), read


def test_the_names_the_model_hardly_knows():
    assert all(name in NAMES and 5 <= behind <= 13 for name, behind in NAME_BEHIND.items())


def test_the_word_special_on_screen(image, monkeypatch):
    gate = PlateGate(None, species=[500516], label='test')
    found = plate(image, 230, 120)
    # The row of the 木兜兜 alone, and with the 星彩松野鹿 on the same screen
    camp = image.copy()
    camp[200:] = 0
    assert gate.is_own(camp, found) and not gate.is_own(image, found)
    monkeypatch.setattr('tasks.explore.minigames.challenge_plates.special_plates', lambda image: ['SPECIAL'])
    assert not gate.is_own(camp.copy(), found)


def test_jp_names():
    gate = PlateGate(None, species=[500516, 500024], label='test')
    assert gate.names == {'ウッダ': 500516, '木兜兜': 500516, 'キャバード': 500024, '菜鸡': 500024}
    assert gate.every['菜鸡'] == 500024 and gate.every['フォーリー'] == 500518
