"""
The word SPECIAL above a plate. A 闪光 kibo says the plain name of its species, only that word tells it (12-25).
collection/kibo/special_word.webp: the plates of two 闪光 kibo, 库库尔 and 萤萤, with some others, cut out of pictures
of 12-22 to 12-26. 180 x 104 px each with the icon at (130, 64), ten in a row. special_word_2.webp: 木灵苞 and 岩甲蜥.
"""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.base.image.imfile import image_load

from tasks.combat import field
from tasks.combat.field import FieldCombat
from tasks.explore.minigames import challenge_plates
from tasks.explore.minigames.challenge_plates import CLEAR, PAUSE, PlateGate
from tasks.kibo.plate import KiboPlate, guard_plates
from tasks.kibo.shiny import RARE_SPECIES, WORD_COLOUR, WORD_SECONDS, plate_reading, plate_word, word_colours

WIDTH, HEIGHT, ICON, ROW = 180, 104, (130, 64), 10
KUKUER, YINGYING, FIRE_SHEEP, PINE_DEER, STARRY_IO, TREE_BUD, CLOUD = (
    500305, 500365, 500038, 500208, 500220, 500046, 500399)
# (x, y, scale) of the plates on their screenshots, in the order of the sheet
FLASH = [
    (818, 80, 1.12), (990, 318, 1.12), (433, 385, .98), (1138, 186, 1.12), (829, 103, 1.12), (538, 319, .98),
    (653, 266, 1.29), (808, 131, 1.12), (945, 72, 1.12), (583, 98, 1.12), (707, 106, 1.12), (818, 80, 1.12),
    (840, 23, 1.12), (772, 103, 1.12), (1103, 176, 1.12), (1103, 178, 1.12), (1105, 174, 1.12), (858, 161, .98),
    (767, 192, .98), (671, 117, .98), (793, 66, 1.12), (786, 65, .98), (584, 237, 1.12), (637, 284, 1.12),
    (607, 258, 1.12), (626, 241, 1.12), (705, 269, .98), (604, 280, 1.12), (830, 241, 1.12), (1029, 172, 1.29),
    (705, 289, .98), (710, 288, .98), (709, 286, .98), (708, 289, .98), (681, 259, .98), (614, 284, .98),
    (603, 278, .98), (603, 274, 1.12), (594, 279, .98), (972, 287, 1.12), (998, 297, 1.12), (614, 287, .98),
    (614, 291, .98), (626, 292, .98), (517, 262, .98), (455, 289, 1.12), (577, 331, .98), (587, 301, .98),
    (780, 354, .98), (262, 325, 1.12), (415, 390, .98), (433, 384, .98), (665, 238, 1.12), (661, 241, .98),
    (664, 227, 1.12), (1000, 53, 1.71),
]
# Those whose word is not read: a button of the menu over it (picture 00124), a leaf before it
WORD_UNREAD = {(945, 72), (708, 289)}
# (x, y, scale), species or why it is not sure, and what is above it. The names tell the 星彩 and 珍迹 ones
OTHERS = [
    # One 星彩 kibo twice, .5 and .7 s apart: the word comes after its plate. The first is under a button besides
    ((920, 37, 1.12), 'special', 'word'), ((920, 43, 1.12), 'special', 'special'),
    ((528, 366, .98), 'special', ''), ((552, 350, .98), 'special', 'special'),
    ((679, 210, 1.12), FIRE_SHEEP, ''), ((332, 267, 1.12), CLOUD, ''),
    # An ordinary 萤萤 comes closer, the last one is behind the portraits of the team
    ((801, 325, 1.12), YINGYING, ''), ((942, 260, 1.29), YINGYING, ''), ((1139, 177, 1.49), 'word', 'word'),
    # White flowers
    ((690, 241, .98), None, 'word'),
    ((657, 313, .98), 'special', ''), ((854, 260, 1.12), PINE_DEER, ''), ((297, 405, 1.29), PINE_DEER, ''),
]
# The second sheet. A 闪光 木灵苞 twice, the second time with an ordinary one beside it, and leaves before the word of a
# 岩甲蜥 on two pictures: too much of it is hidden to read it on the first
# Not covered: 乐乐蛙, caught as a 闪光 one on 12-22, no picture of it is left
MORE = [
    ((521, 269, 1.48), 'special', 'special'), ((663, 275, 1.12), 'special', 'special'), ((515, 258, .98), TREE_BUD, ''),
    ((468, 324, .98), None, 'word'), ((648, 309, .98), None, 'special'),
]
CALM, LATE_BEFORE, LATE, SHEEP, RARE, DEER = 0, 58, 59, 60, 66, 67
# By their place on the sheets, the first one has a cell left
PLATES = FLASH + [plate for plate, *_ in OTHERS] + [None] + [plate for plate, *_ in MORE]
NAMES = PlateGate(None, species=[], label='test').known


@pytest.fixture(scope='module')
def sheet():
    folder = Path(__file__).parents[2] / 'collection' / 'kibo'
    first, second = (image_load(str(folder / name)) for name in ('special_word.webp', 'special_word_2.webp'))
    return np.vstack([first, np.pad(second, ((0, 0), (0, first.shape[1] - second.shape[1]), (0, 0)))])


def screen(sheet, index, at=None):
    """
    Returns:
        tuple[np.ndarray, KiboPlate]: A plate of the sheet on an empty screenshot, where it was or at another place
    """
    x, y, scale = PLATES[index]
    x, y = at or (x, y)
    left, top = index % ROW * WIDTH, index // ROW * HEIGHT
    image = np.zeros((720 + 2 * HEIGHT, 1280 + 2 * WIDTH, 3), np.uint8)
    image[y - ICON[1] + HEIGHT:, x - ICON[0] + WIDTH:][:HEIGHT, :WIDTH] = sheet[top:top + HEIGHT, left:left + WIDTH]
    return image[HEIGHT:-HEIGHT, WIDTH:-WIDTH].copy(), KiboPlate((x, y), 1., scale, level=True)


def gate_of(species, **kwargs):
    gate = PlateGate(None, species=species, label='test')
    gate.confirmed = True
    for name, value in kwargs.items():
        setattr(gate, name, value)
    return gate


def ui_of(image, *plates):
    return SimpleNamespace(device=SimpleNamespace(image=image), field_kibo_plates=lambda: list(plates),
                           field_special_kibo=lambda: None)


@pytest.mark.parametrize('index', range(len(FLASH)))
def test_no_plate_of_a_flash_kibo_is_ordinary(sheet, index):
    image, plate = screen(sheet, index)
    species, _, why = plate_reading(image, plate, NAMES)
    assert not species and why
    assert plate_word(image, plate) == ('word' if plate.icon in WORD_UNREAD else 'special')


@pytest.mark.parametrize('known, read, word', OTHERS + MORE)
def test_other_plates(sheet, known, read, word):
    image, plate = screen(sheet, PLATES.index(known))
    species, _, why = plate_reading(image, plate, NAMES)
    assert plate_word(image, plate) == word
    if read is None:
        assert not species
    else:
        assert (species or why) == read


@pytest.mark.parametrize('light, glow, word', [
    # The word above a 星彩 one of JP, 12-28 14:35:26 and 14:33:41: strokes .0055 and .0064, glow .027 and .018. Both
    # were taken for nothing
    (3, 16, 'word'), (3, 11, 'word'), (0, 8, 'word'), (3, 0, ''), (0, 3, '')])
def test_a_faint_word_is_not_nothing(light, glow, word):
    """Drawn: some light px of the letters, and px of the violet end, above a plate of normal size on a light sky"""
    image = np.full((720, 1280, 3), (96, 158, 178), np.uint8)
    plate, middle = KiboPlate((640, 360), 1., 1.), 640 - 14
    for px in range(light):
        image[360 - 14, middle - 12 + 5 * px] = 235
    image[360 - 16:360 - 12, middle + 8:middle + 8 + glow // 4] = 150, 90, 215
    image[360 - 11, middle + 8:middle + 8 + glow % 4] = 150, 90, 215
    assert plate_word(image, plate) == word


@pytest.mark.parametrize('index', [CALM, SHEEP])
@pytest.mark.parametrize('at', [
    # The left end of the word is out of the picture, and its top is. The right side
    (25, 400), (640, 12), (1278, 330),
    # Behind the menu, the map, the button beside it, the team, a skill
    (900, 72), (1120, 60), (180, 120), (310, 65), (1160, 200), (1100, 600)])
def test_a_place_that_is_not_seen_is_not_an_empty_one(sheet, index, at):
    image, plate = screen(sheet, index, at)
    assert plate_word(image, plate) in (('special', 'word') if index == CALM else ('word',))
    assert not plate_reading(image, plate, NAMES)[0]


def test_the_name_of_a_rare_kibo_is_never_ordinary(sheet):
    image, plate = screen(sheet, RARE)
    assert STARRY_IO in RARE_SPECIES
    # Even in a fight with that species, and where every ordinary one may stand by
    for gate in (gate_of([STARRY_IO]), gate_of([YINGYING], bystanders=True)):
        assert not gate.species(image, plate) and gate.reading(image, plate)[2] == 'special'
        assert gate.filter(ui_of(image, plate), [plate]) == [plate] and not gate.sure and not gate.own


@pytest.mark.parametrize('index, species, ordinary', [
    (CALM, KUKUER, False), (FLASH.index((945, 72, 1.12)), KUKUER, False), (FLASH.index((708, 289, .98)), KUKUER, False),
    (DEER, PINE_DEER, True)])
@pytest.mark.parametrize('bystanders', [False, True])
def test_a_flash_kibo_of_the_species_that_is_fought(sheet, index, species, ordinary, bystanders):
    """In the challenges T03, T12 and T29 the tag of a plate was enough to let it through"""
    image, plate = screen(sheet, index)
    ui = ui_of(image, plate)
    gate = gate_of([species], bystanders=bystanders)
    assert gate.filter(ui, [plate]) == ([] if ordinary else [plate])
    assert gate.own == gate.sure == ordinary
    assert gate.only_group(ui) == ordinary


def test_a_close_plate_with_the_word_on_screen(sheet):
    gate = gate_of([KUKUER])
    assert gate.close(screen(sheet, CALM)[0]) and gate._read(screen(sheet, CALM)[0], [], True)[0] == PAUSE
    assert gate_of([FIRE_SHEEP])._read(screen(sheet, SHEEP)[0], [], True)[0] == CLEAR


def test_an_ordinary_one_beside_a_flash_kibo(sheet):
    """Two 木灵苞 in one picture: the plate of one is fine, but no fight is started with the word on the screen"""
    (image, flash), (other, ordinary) = (screen(sheet, PLATES.index(plate)) for plate, *_ in MORE[1:3])
    image = np.maximum(image, other)
    assert plate_reading(image, ordinary, NAMES)[0] == TREE_BUD and not plate_reading(image, flash, NAMES)[0]
    gate = gate_of([TREE_BUD], bystanders=True)
    assert flash in gate.filter(ui_of(image, ordinary, flash), [ordinary, flash]) and not gate.own and not gate.sure


def test_what_is_above_a_plate_is_read_once_a_picture(sheet, monkeypatch):
    image, plate = screen(sheet, DEER)
    asked = []
    monkeypatch.setattr(challenge_plates, 'plate_reading', lambda image, plate, names: (0, '', 'icon'))
    monkeypatch.setattr(challenge_plates, 'plate_word', lambda image, plate: asked.append(plate) or 'word')
    gate = gate_of([PINE_DEER])
    for _ in range(3):
        assert gate.filter(ui_of(image, plate), [plate]) == [plate]
    assert len(asked) == 1
    gate.filter(ui_of(image.copy(), plate), [plate])
    assert len(asked) == 2


def test_the_colours_of_the_word(sheet):
    """Both ends of the glow, also where the word is not read: a button or a leaf leaves one of them"""
    shares = [word_colours(*screen(sheet, index)) for index in range(len(FLASH))]
    weakest = min(max(share) for share in shares if share is not None)
    assert sum(share is not None for share in shares) >= 45 and weakest > 5 * WORD_COLOUR


def test_the_colours_are_not_known_behind_something(sheet):
    image, plate = screen(sheet, 6)
    assert min(word_colours(image, plate, [plate])) > .5
    x, y = plate.icon
    above = KiboPlate((x, y - int(20 * plate.scale)), 1., plate.scale, level=True)
    assert word_colours(image, plate, [plate, above]) is None
    beside = KiboPlate((x + int(90 * plate.scale), y), 1., plate.scale, level=True)
    assert word_colours(image, plate, [plate, beside]) is not None
    for at in ((653, 10), (5, 266), (820, 60), (1200, 260)):
        assert word_colours(*screen(sheet, 6, at)) is None


def held(monkeypatch, before, after, passed=0., special=False):
    """field_start_held() with two pictures, the first `passed` seconds old"""
    now, waited, steps = [100.], [], []
    monkeypatch.setattr(field, 'time', SimpleNamespace(time=lambda: now[0]))
    main = FieldCombat.__new__(FieldCombat)

    def screenshot():
        main.device.image = after
        steps.append('picture')

    def loop(timeout):
        waited.append(timeout.limit)
        now[0] += timeout.limit
        return ()

    main.device = SimpleNamespace(image=before, frame_time=100. - passed, screenshot=screenshot)
    main.loop, main.field_special_now = loop, lambda: steps.append('special kibo') or special
    main._field_kibo_at = main._field_special_at = 0.
    return main.field_start_held(), sum(waited), steps, main


@pytest.mark.parametrize('passed, wait', [(0., WORD_SECONDS), (.4, WORD_SECONDS - .4), (3., 0.)])
def test_the_word_comes_after_the_plate(sheet, monkeypatch, passed, wait):
    before, after = screen(sheet, LATE_BEFORE)[0], screen(sheet, LATE)[0]
    # No plate at 17:32:14.2, the first of these at 14.9, the second at 15.6
    assert WORD_SECONDS > 15.6 - 14.2
    assert guard_plates(before, area=(0, 20, 1280, 680)) and not plate_word(*screen(sheet, LATE_BEFORE))
    why, waited, *_ = held(monkeypatch, before, after, passed)
    assert why == 'word' and waited == pytest.approx(wait)
    # The names are read before. An ordinary one that is still there is hit, right after the last look
    calm = screen(sheet, SHEEP)[0]
    why, _, steps, _ = held(monkeypatch, calm, calm, passed)
    assert why == '' and steps == ['picture', 'special kibo']


def test_what_was_not_there_a_moment_ago(sheet, monkeypatch):
    calm = screen(sheet, SHEEP)[0]
    assert held(monkeypatch, calm * 0, calm)[0] == 'new plate'
    assert held(monkeypatch, screen(sheet, SHEEP, (400, 300))[0], calm)[0] == 'new plate'
    assert held(monkeypatch, screen(sheet, SHEEP, (600, 250))[0], calm)[0] == ''
    # Behind something now: nothing to be seen is no sign of anything
    assert held(monkeypatch, calm, calm * 0)[0] == ''


def test_a_special_kibo_of_the_last_look(sheet, monkeypatch):
    calm = screen(sheet, SHEEP)[0]
    why, _, _, main = held(monkeypatch, calm, calm, special=True)
    assert why == 'special' and main._field_kibo_at == main._field_special_at == pytest.approx(100. + WORD_SECONDS)
