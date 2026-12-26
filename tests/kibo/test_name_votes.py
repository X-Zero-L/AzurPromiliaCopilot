"""The name of a special kibo out of all looks at its plate"""
import itertools
from collections import deque
from functools import lru_cache
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from tasks.kibo import catch, name_votes, special_catch
from tasks.kibo.box_record import BoxKibo
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.name_votes import NameVotes, known_names, line_fits, name_by_picture, read_name, species_near, split_tag
from tasks.kibo.release import ReleasePolicy, release_plan, specials_unseen
from tasks.kibo.shiny import SHINY_RECORD_LIMIT, ShinyRecord
from tasks.kibo.special_catch import SpecialKiboCatch
from tasks.kibo.special_plate import SpecialPlate, level_below, special_plate_read, special_plates

FIREFLY = 100000, (108.1, -295.6)
# Name lines of plates one below the other, 40 px each: (name, where, level, lines)
SHEET = [
    ('萤萤', FIREFLY, 12, 4),
    ('库库尔', (100000, (-184.9, 650.2)), 48, 6),
    ('异色兔耳鳐', (100000, (-118.7, -254.5)), 16, 2),
    ('星彩松野鹿', (100000, None), 0, 2),
    ('岩甲蜥', (100000, (331.2, -149.4)), 21, 2),
]
NAMES = [row[0] for row in SHEET]


def load(name):
    return cv2.cvtColor(cv2.imread(f'collection/kibo/{name}.webp'), cv2.COLOR_BGR2RGB)


@lru_cache
def looks(name):
    """
    Returns:
        tuple: Where it was, its level, and the lines of its plate
    """
    index = NAMES.index(name)
    _, place, level, count = SHEET[index]
    first = sum(row[3] for row in SHEET[:index])
    sheet = load('special_name_lines')
    lines = [sheet[i * 40:(i + 1) * 40] for i in range(first, first + count)]
    # Without the black around it
    return place, level, [line[line.any(axis=(1, 2))][:, line.any(axis=(0, 2))] for line in lines]


@pytest.fixture
def once(monkeypatch):
    """Each line is looked at once, whatever number of votes it is in"""
    known = {}
    monkeypatch.setattr(name_votes, 'line_fits', lambda line, lang, look=line_fits: known.setdefault(
        id(line), known[id(line)] if id(line) in known else look(line, lang)))


def plate(line=None, level=0, **kwargs):
    return SpecialPlate((640, 200), 44, line=line, level=level, **kwargs)


def votes(lines, level=0):
    result = NameVotes()
    result.lines = deque()
    for line in lines:
        result.add(plate(line, level))
    return result


def fits_of(**names):
    """
    Args:
        names: {name: how well it fits without a word before it, with 异色, with 星彩}

    Returns:
        np.ndarray: As line_fits()
    """
    known, _ = known_names('cn')
    fits = np.full((len(known), 3), -30.)
    for name, row in names.items():
        fits[known.index(name)] = row
    return fits


class TestVotes:
    @pytest.mark.parametrize('name', NAMES)
    def test_all_looks(self, once, name):
        place, level, lines = looks(name)
        assert votes(lines, level).name(*place) == name

    @pytest.mark.parametrize('name', NAMES)
    def test_any_few_looks_never_name_another_one(self, once, name):
        place, level, lines = looks(name)
        for number in (1, 2, 3):
            for some in itertools.combinations(lines, number):
                for where in (place, (0, None)):
                    species, tag = votes(some, level).told(*where)
                    assert species is None or species.cn == split_tag(name)[1]
                    assert species is None or tag in (split_tag(name)[0], None)

    @pytest.mark.parametrize('name', NAMES)
    def test_the_same_look_again_and_again(self, once, name):
        """A kibo that stands still behind a plant: a doubtful look is not surer for being repeated"""
        place, level, lines = looks(name)
        for line in lines:
            assert votes([line] * 8, level).told(0, None) == votes([line], level).told(0, None)

    def test_one_look_has_to_be_sure(self, monkeypatch):
        monkeypatch.setattr(name_votes, 'line_fits', lambda line, lang: line)
        doubtful, clear = fits_of(库库=(-1, -30, -30), 库库尔=(-6, -30, -30)), fits_of(库库尔=(-1, -30, -30))
        assert votes([doubtful] * 8).told() == (None, None)
        assert votes([clear, clear, doubtful]).name() == '库库尔'
        # A clear one against many: neither is told
        assert votes([clear] + [doubtful] * 4).told() == (None, None)
        # The same for the word before it
        deer = fits_of(棕木鹿=(-1, -4, -30))
        assert votes([deer] * 8).told()[1] is None and votes([deer, fits_of(棕木鹿=(-9, -1, -30))]).told()[1] == '异色'

    def test_one_look_at_letters_never_read_right(self, once):
        place, level, lines = looks('萤萤')
        assert [votes([line], level).name(*place) for line in lines] == ['萤萤'] * 4

    def test_frames(self):
        read = special_plate_read(image := load('special_name_calm'), special_plates(image)[0])
        assert votes([read.line]).name() == '辣鸡' and abs(read.aside) < .05

    def test_jp(self):
        read = special_plate_read(image := load('jp_lock_plate'), special_plates(image)[0])
        result = NameVotes('jp')
        result.add(read)
        assert result.name() == '星彩のキャバード'

    def test_where_it_lives(self, monkeypatch):
        monkeypatch.setattr(name_votes, 'line_fits', lambda line, lang: line)
        # One look is sure, the others are not: 库库尔 lives there
        lines = [fits_of(库库尔=(-1, -30, -30), 库库=(-10, -30, -30)),
                 fits_of(库库尔=(-4, -30, -30), 库库=(-1, -30, -30))]
        place, level, _ = looks('库库尔')
        assert votes(lines, level).name(*place) == '库库尔'
        assert votes(lines, level).name() == '' and votes(lines, 20).name(*place) == ''
        # Living there makes no look sure
        assert votes([fits_of(库库尔=(-1, -30, -30), 库库=(-6, -30, -30))] * 4, level).name(*place) == ''

    def test_the_word_before_it(self, monkeypatch):
        monkeypatch.setattr(name_votes, 'line_fits', lambda line, lang: line)
        deer = KiboSpecies.find('棕木鹿')
        assert votes([fits_of(棕木鹿=(-20, -19, -1))]).told() == (deer, '星彩')
        # It may be either
        either = votes([fits_of(棕木鹿=(-20, -4, -2))])
        assert either.told() == (deer, None) and either.name() == ''
        # Off the middle something is before it that does not show: a plain name proves no 闪光
        hidden = NameVotes()
        hidden.add(plate(fits_of(棕木鹿=(-1, -15, -15)), aside=.2))
        assert hidden.told() == (deer, None)
        # One that shows is told all the same
        hidden.add(plate(fits_of(棕木鹿=(-12, -15, -1)), aside=.2))
        assert hidden.name() == '星彩棕木鹿'

    def test_two_species_with_one_name(self, monkeypatch):
        monkeypatch.setattr(name_votes, 'line_fits', lambda line, lang: line)
        for species in (500023, 500297):
            monkeypatch.setattr(name_votes, 'species_near', lambda *args, near=species: {near})
            assert votes([fits_of(苗鸡=(-1, -20, -20))]).told()[0].id == species

    def test_nothing_read(self):
        assert votes([], 12).told(*FIREFLY) == (None, None)
        # Another text: none of the names fits
        assert votes([np.zeros((14, 60, 3), np.uint8)], 12).told(*FIREFLY) == (None, None)

    def test_near(self):
        assert KiboSpecies.find('萤萤').id in species_near(*FIREFLY, 12)
        assert not species_near(*FIREFLY, 30) and not species_near(100000, None)

    @pytest.mark.parametrize('name, parts', [
        ('异色蓝羽西格', ('异色', '蓝羽西格')), ('萤萤', ('', '萤萤')), ('星彩のルル', ('星彩の', 'ルル')),
        ('', ('', ''))])
    def test_split_tag(self, name, parts):
        assert split_tag(name) == parts


@pytest.mark.parametrize('text, level', [
    ('Lv.12', 12), ('Ly 12', 12), ('LV48', 48), ('Lv.5', 5), ('54.5%', 0),
    # The icon behind it
    ('Lv.119', 0)])
def test_level_below(text, level):
    assert level_below((640, 200), 44, [((640, 200), 44, 'SPECIAL', 11), ((640, 212), 30, text, 10)]) == level
    # Of the plate beside it, or its own name's row
    assert level_below((640, 200), 44, [((600, 212), 30, text, 10), ((640, 245), 30, text, 10)]) == 0


class TestCaught:
    @pytest.fixture
    def main(self, monkeypatch):
        main = SpecialKiboCatch.__new__(SpecialKiboCatch)
        main.device = SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8))
        main.__dict__['minimap'] = SimpleNamespace(plane=FIREFLY[0], position=FIREFLY[1])
        main._special_at, main.special_name, main.caught_name, main.caught_kibo = None, '', '', None
        main.added = []
        main._catch_record_add = lambda panel=True: main.added.append((main.caught_kibo.cn, panel))
        return main

    @staticmethod
    def hear(main):
        for line in looks('萤萤')[2]:
            main.special_heard([plate(line, 12, name='莹萤')])

    def test_no_notice_and_no_showcase(self, main):
        """12-25 14:16: caught, and neither its name nor its species were written down"""
        self.hear(main)
        main.special_caught_voted()
        assert main.added == [('萤萤', False)] and main.special_name == '萤萤'

    def test_nothing_told(self, main):
        main.special_caught_voted()
        assert main.added == [] and main.caught_kibo is None and main.special_name == ''

    def test_a_showcase_read_as_rubbish(self, main):
        self.hear(main)
        main.caught_name = '蓝萤壶'
        main.special_caught_voted()
        assert main.caught_name == '' and main.special_name == '萤萤'

    def test_two_special_ones_in_the_picture(self, main):
        line = looks('萤萤')[2][0]
        plates = [plate(line, 12), plate(line, 12)]
        assert main.special_heard(plates) == plates and not main.special_votes.lines
        main.special_heard(plates[:1])
        assert len(main.special_votes.lines) == 1

    @pytest.mark.parametrize('name, aside, told', [
        ('库库尔', .05, '库库尔'), ('异色库库尔', .05, '异色库库尔'), ('异色库库尔', .2, '异色库库尔'),
        # Something before it is hidden, that is no 闪光 for sure
        ('库库尔', .2, ''), ('库甲外', 0., '')])
    def test_told_by_one_look(self, name, aside, told):
        assert SpecialKiboCatch.special_told(plate(name=name, aside=aside)) == told

    def test_the_name_before_the_first_card(self, main, monkeypatch):
        main.special_sign = lambda: None
        main.loop = lambda **kwargs: range(1)
        monkeypatch.setattr(special_catch, 'special_plate_read', lambda image, plate: plate)
        monkeypatch.setattr(special_catch, 'special_plates', lambda image: [plate(name='莹萤')])
        assert main.special_name_here() == ''
        self.hear(main)
        assert main.special_name_here() == '萤萤'


# Names of showcases and notices drawn with the fonts of the game and blurred until the text is none, 40 px each: no
# frame of the 飞鳐 of 12-26 was kept. The text read of each, 飞NEW and 飞解 were the ones of the log
CAUGHT = [
    ('cn', '飞鳐', '飞NEW'), ('cn', '飞鳐', '飞NEW'), ('cn', '异色飞鳐', '异色飞NEW'), ('cn', '飞鳐', '飞解'),
    ('cn', '兔耳鳐', '免耳解'), ('cn', '夜猫鸮', '夜猫鸭'), ('jp', 'ドゥル', 'ドウルNEW'), ('jp', 'ドゥル', 'ドウル'),
    ('jp', 'ドゥル', 'ドウル'), ('jp', '異彩のチーコ', '翼彩のチーコ')]


def reader(text, area=(0, 0, 240, 28)):
    return SimpleNamespace(area=area, ocr_single_line=lambda image: text)


class TestLargeType:
    """The name of a kibo that was got, on its showcase and on the notice"""

    @pytest.fixture
    def lang(self, monkeypatch):
        return lambda lang: monkeypatch.setattr(name_votes, 'game_lang', lambda: lang)

    @pytest.fixture
    def ui(self, monkeypatch):
        ui = catch.KiboCatchUI.__new__(catch.KiboCatchUI)
        ui.device = SimpleNamespace(image=np.zeros((720, 1280, 3), np.uint8), click=lambda button: None)
        ui.caught_kibo, ui.caught_count, ui.is_get_pet = None, None, lambda: True
        ui.get_interval_timer = lambda button, interval: SimpleNamespace(reached=lambda: False)
        return ui

    @pytest.mark.parametrize('row, line', [(row, line) for row, line in enumerate(CAUGHT)])
    def test_a_name_with_a_rare_glyph(self, lang, row, line):
        spoken, name, text = line
        lang(spoken)
        image = load('caught_names')[row * 40:(row + 1) * 40]
        area = (0, 0, 355, 34) if 'NEW' in text else (0, 0, 240, 28)
        species, told, new = read_name(reader(text, area), image)
        assert (told, new) == (name, 'NEW' in text)
        assert getattr(species, spoken) == split_tag(name)[1]

    @pytest.mark.parametrize('row', range(len(CAUGHT)))
    def test_a_kibo_not_known_yet_gets_no_other_name(self, monkeypatch, row):
        spoken, name, text = CAUGHT[row]
        others = tuple(n for n in name_votes.every_name(spoken) if n != split_tag(name)[1])
        monkeypatch.setattr(name_votes, 'every_name', lambda lang: others)
        area = np.s_[row * 40:row * 40 + (34 if 'NEW' in text else 28), :355 if 'NEW' in text else 240]
        assert name_by_picture(load('caught_names')[area], text.removesuffix('NEW'), spoken) == ''

    @pytest.mark.parametrize('text', ['88', '一', 'e', 'O', '飞'])
    def test_no_name_is_none(self, lang, text):
        # What a notice reads while it glows. '飞' alone tells nothing, the picture does
        image = np.full((28, 240, 3), 232, np.uint8)
        cv2.putText(image, text if text.isascii() else '-', (10, 20), 0, .6, (70, 75, 80), 1)
        assert name_by_picture(image, text, 'cn') == ''
        assert read_name(reader(text), image)[0] is None

    def test_the_picture_is_asked_for_no_name_only(self, monkeypatch):
        asked = []
        monkeypatch.setattr(name_votes, 'name_by_picture', lambda line, text, lang: asked.append(text) or '')
        image = np.zeros((28, 240, 3), np.uint8)
        for text, name, new in (('星彩棕木鹿', '星彩棕木鹿', False), ('猎燃狂鲨NEV', '猎燃狂鲨', True),
                                ('咩呜狼 NEW', '咩呜狼', True), ('Lv.14 加杜', 'Lv.14 加杜', False), ('', '', False)):
            species, told, badge = read_name(reader(text), image)
            assert (told, badge) == (name, new) and (species.cn if species else '') == split_tag(name)[1]
        assert not asked
        # The picture does not tell: the closest name, as before
        assert read_name(reader('异色蓝羽西格'), image)[0].cn == '蓝羽西格尼' and asked == ['异色蓝羽西格']

    def test_showcase_with_a_letter_missing(self, ui, monkeypatch):
        monkeypatch.setattr(catch, 'OCR_GET_PET_NAME', reader('异色蓝羽西格'))
        assert ui.handle_get_pet() and ui.caught_kibo.cn == '蓝羽西格尼'

    @pytest.mark.parametrize('text, count', [('飞鳐NEW', 1), ('飞鳐', None), ('星彩小黑小白 NEW', 1), ('88NEW', None)])
    def test_the_badge_tells_the_first_catch(self, ui, monkeypatch, text, count):
        monkeypatch.setattr(catch, 'OCR_GET_PET_NAME', reader(text))
        assert ui.handle_get_pet() and ui.caught_count == count


class TestRelease:
    """Beside its mark in the box the record of the special ones tells that one of them is there"""

    def test_record(self):
        record = ShinyRecord(None, readonly=True)
        firefly = KiboSpecies.find('萤萤').id
        for row in (dict(status='hatched', name='异色火花雀'), dict(status='caught', name='特殊奇波', species=firefly),
                    dict(status='caught', name='特殊奇波'), dict(status='caught', name='异色奇波 异色蓝羽西格'),
                    dict(status='seen', name='闪光奇波 库库尔')):
            record.add(**row)
        assert record.got() == {KiboSpecies.find('火花雀').id: 1, firefly: 1, KiboSpecies.find('蓝羽西格尼').id: 1}

    def test_the_record_keeps_what_the_player_got(self):
        record = ShinyRecord(None, readonly=True)
        record.add('caught', '闪光奇波 库库尔')
        for _ in range(SHINY_RECORD_LIMIT + 5):
            record.add('seen', '特殊奇波')
        record.add('hatched', '异色火花雀')
        assert len(record.rows) == SHINY_RECORD_LIMIT + 2 and sum(record.got().values()) == 2

    def test_one_that_was_evolved(self):
        """It is there under another species of its line"""
        base = next(s for s in KiboSpecies.instances.values() if s.evo_next and s.catchable)
        kibo = [BoxKibo(house=1, row=0, col=0, species_id=base.evo_next, shiny=True)]
        assert not specials_unseen(kibo, {base.id: 1})
        assert specials_unseen(kibo, {base.id: 2}) >= {base.id, base.evo_next}
        # One of the stage before is no evolved one: that was overlooked
        kibo[0].species_id = base.id
        assert specials_unseen(kibo, {base.evo_next: 1}) >= {base.id, base.evo_next}

    @pytest.mark.parametrize('marked, got, go', [
        (0, {}, True), (0, {500365: 1}, False), (1, {500365: 1}, True), (1, {500365: 2}, False),
        (0, {500093: 1}, True)])
    def test_none_of_the_species_goes_while_one_is_not_found(self, marked, got, go):
        kibo = [BoxKibo(house=1, row=0, col=c, species_id=500365, level=1, verdict='ordinary', reads=2,
                        shiny=c < marked) for c in range(6)]
        assert (500365 in specials_unseen(kibo, got)) != go
        plan = release_plan(kibo, ReleasePolicy(mode='always', keep_count=3), specials=got)
        assert bool(plan.go) == go and not any(k.shiny for k in plan.go)
