"""Level and name tags beside a guarded chest, read twice against the roster."""
import math

import numpy as np
import pytest

import module.base.lang as lang
from tasks.explore.minigames import camp_labels as labels
from tasks.explore.minigames import camp_roster as roster
from tasks.explore.minigames.camp_labels import (
    CONFIRMED, DUPLICATE, EMPTY, PENDING, UNKNOWN, CampLabels, Label, name_of, roster_names, species_names,
    unlabelled_plates)
from tasks.explore.minigames.camp_defeat import LOOK_STEP
from tasks.map.resource.const import CAMERA_FOCAL
from tasks.kibo.plate import KiboPlate
from tasks.explore.minigames.data import minigame_spec, minigame_specs

# PL10311 as read on the saved screenshots: 炎灼角羊 Lv.23 and two 尾火羊 Lv.22.
RAM = ('Lv.23', 1030, 144, 1068, 162), ('炎灼角羊', 1026, 158, 1074, 174)
EWE = ('Lv.22', 348, 187, 387, 205), ('尾火羊', 354, 201, 392, 219)
SECOND = ('Lv.22', 784, 202, 813, 219), ('尾火羊', 789, 214, 815, 228)
TRACKER = ('炭矿场', 150, 248, 200, 273), ('的请求', 150, 329, 200, 353)


@pytest.fixture
def camp(monkeypatch):
    shown = {}
    monkeypatch.setattr(labels, '_boxes', lambda image, area=None: list(shown[image[0, 0, 0]]))
    count = iter(range(1, 250))

    def screenshot(*boxes):
        """A different picture each time, carrying its own boxes."""
        key = next(count)
        image = np.random.default_rng(key).integers(0, 255, (720, 1280, 3), dtype=np.uint8)
        image[0, 0, 0] = key
        shown[key] = [box for group in boxes for box in (group if isinstance(group[0], tuple) else (group,))]
        return image

    return CampLabels(roster.camp_roster(minigame_spec(10311))), screenshot


def _moved(pair, dx):
    return tuple((text, x1 + dx, y1, x2 + dx, y2) for text, x1, y1, x2, y2 in pair)


def test_blocks_are_named_constants_within_the_pixel_limit():
    for x1, y1, x2, y2 in (labels.FIELD_UPPER, labels.FIELD_LOWER, labels.FIELD_LEFT):
        assert 0 < (x2 - x1) * (y2 - y1) <= labels.MAX_OCR_PIXELS == 420000 and x2 - x1 <= 960
    assert labels.OCR_CAMP_LABELS_UPPER.area == labels.FIELD_UPPER
    assert labels.OCR_CAMP_LABELS_LOWER.area == labels.FIELD_LOWER
    assert labels.OCR_CAMP_LABELS_LEFT.area == labels.FIELD_LEFT
    # The left block stays under the quest tracker (y <= 350) and above the mount / walk buttons (y >= 530).
    assert labels.FIELD_LEFT[1] >= 355 and labels.FIELD_LEFT[3] <= 520
    # None covers the minimap. The lower one reaches a tag between the buttons, at (1086, 488)-(1141, 508) on JP
    # 12-26 18:22, and between two looks no more than a sixth of the ground beside her stays unseen.
    assert labels.FIELD_UPPER[0] >= 245 and labels.FIELD_LOWER[1] >= 205 and labels.FIELD_LOWER[2] >= 1141
    left, right = (math.degrees(math.atan((x - 640) / CAMERA_FOCAL)) for x in labels.FIELD_LOWER[::2])
    assert LOOK_STEP - (right - left) < LOOK_STEP / 6


def test_level_is_paired_with_the_name_right_under_it_and_the_tracker_is_no_label(camp):
    _, screenshot = camp
    found = labels.read_labels(screenshot(RAM, EWE, SECOND, TRACKER))
    assert sorted(found, key=lambda label: label.x) == [
        Label(22, '尾火羊', 348, 187, 18), Label(22, '尾火羊', 784, 202, 17), Label(23, '炎灼角羊', 1030, 144, 18)]
    assert labels.read_labels(screenshot(TRACKER)) == []
    # The card icon after the level reads as a stray mark. A level without a name stays a label.
    assert labels.read_labels(screenshot(('Lv.22@', 693, 202, 734, 221), ('尾火羊', 697, 216, 726, 230))) == [
        Label(22, '尾火羊', 693, 202, 19)]
    assert labels.read_labels(screenshot(('Lv.23', 520, 176, 554, 191))) == [Label(23, '', 520, 176, 15)]
    # PL20288, 12:21:52: a close 蓝羽西格尼 with a 35 px tag and its name 9 px left of it.
    assert labels.read_labels(screenshot(('Lv.68', 732, 198, 818, 233), ('蓝羽西格尼', 723, 231, 863, 268))) == [
        Label(68, '蓝羽西格尼', 732, 198, 35)]
    # The same offset under a small tag is another text.
    assert labels.read_labels(screenshot(('Lv.66', 310, 283, 340, 297), ('布鲁达', 290, 296, 343, 307))) == [
        Label(66, '', 310, 283, 14)]
    assert labels.read_labels(screenshot(RAM)[:540, :960]) == []


def test_two_different_screenshots_of_only_roster_tags_are_confirmed(camp):
    reader, screenshot = camp
    first = reader.observe(screenshot(RAM, EWE, SECOND, TRACKER))
    assert first.status == PENDING
    assert [guard[:2] for guard in first.guards] == [(500038, 22), (500038, 22), (500039, 23)]
    # PL10168: the guards wander, never twice at the same place. Where they stand is not compared.
    second = reader.observe(screenshot(_moved(RAM, 60), _moved(EWE, -70), TRACKER))
    assert second.status == CONFIRMED and len(second.guards) == 2


def test_same_picture_saved_twice_is_no_second_sighting(camp):
    reader, screenshot = camp
    image = screenshot(RAM, EWE)
    assert reader.observe(image).status == PENDING
    assert reader.observe(image.copy()).status == DUPLICATE
    assert reader.observe(image.copy()).status == DUPLICATE
    assert reader.observe(screenshot(RAM, EWE)).status == CONFIRMED


def test_an_empty_or_unknown_view_between_starts_over(camp):
    reader, screenshot = camp
    assert reader.observe(screenshot(RAM, EWE)).status == PENDING
    assert reader.observe(screenshot(TRACKER)).status == EMPTY
    assert reader.observe(screenshot(RAM)).status == PENDING
    hawk = (('Lv.22', 348, 187, 387, 205), ('柔风鹰', 354, 201, 392, 219))
    assert reader.observe(screenshot(RAM, hawk)).status == UNKNOWN
    assert reader.observe(screenshot(RAM)).status == PENDING


def test_tags_without_a_readable_name_neither_confirm_nor_block(camp):
    reader, screenshot = camp
    blank = (('Lv.22', 348, 187, 387, 205),)
    # PL20281 00:44: 啵啵丁 under a 14 px tag read as 暖暖丁; small garbles are no name of something else.
    far = (('Lv.51', 1015, 161, 1045, 175), ('暖暖丁', 1017, 173, 1048, 187))
    assert reader.observe(screenshot(blank)).status == UNKNOWN
    assert reader.observe(screenshot(far)).status == UNKNOWN
    first = reader.observe(screenshot(RAM, blank, far))
    assert first.status == PENDING and [g[:2] for g in first.guards] == [(500039, 23)]
    assert len(first.tags) == 3
    assert reader.observe(screenshot(RAM, far)).status == CONFIRMED
    # The same garble under a near tag is a name of something else.
    near = (('Lv.51', 931, 224, 976, 244), ('暖暖丁', 937, 241, 983, 263))
    assert reader.observe(screenshot(RAM, near)).status == UNKNOWN


@pytest.mark.parametrize('name', [
    # 02:57: 炎灼角羊 read with two wrong characters. The special names of pet.nameSp and petColorName, other
    # prefixes, a suffix, a missing character, another species, no name.
    '卖询角羊', '异色尾火羊', '星彩尾火羊', '珍迹尾火羊', '闪光尾火羊', '特殊尾火羊', '尾火羊王', '火羊', '柔风鹰',
])
def test_any_name_that_is_not_wholly_a_roster_species_is_unknown_and_starts_over(camp, name):
    reader, screenshot = camp
    assert reader.observe(screenshot(RAM, EWE)).status == PENDING
    odd = (('Lv.22', 348, 187, 387, 205), (name, 354, 201, 392, 219))
    assert reader.observe(screenshot(RAM, odd)).status == UNKNOWN
    # The good view that follows is a first sighting again.
    assert reader.observe(screenshot(RAM, EWE)).status == PENDING
    assert reader.observe(screenshot(RAM, EWE)).status == CONFIRMED


def test_one_misread_character_is_the_roster_name_only_when_no_other_species_is_as_close():
    names, every = roster_names(roster.camp_roster(minigame_spec(10311))), species_names()
    assert name_of('尾火羊', names, every) == 500038
    assert name_of('昆火羊', names, every) == 500038
    assert name_of('炎灼角牛', names, every) == 500039
    assert name_of('卖询角羊', names, every) is None
    # Two-character names are too short to correct, a name of another species is never a guard.
    assert all(name_of(name, names, every) is None for name in ('火羊', '柔风鹰', '风剪鹰'))
    # A one-character misread that is as close to another species stays unknown.
    assert all(len([n for n in every if len(n) == len(name) and sum(a != b for a, b in zip(n, name)) <= 1]) == 1
               for name in names)


def test_jp_names_are_kana_and_every_kibo_camp_knows_its_own(camp, monkeypatch):
    _, screenshot = camp
    bats = (('Lv.63', 348, 187, 387, 205), ('ニャバット', 354, 201, 402, 219)), (
        ('Lv.62', 784, 202, 813, 219), ('チェシャバット', 789, 214, 855, 228))
    # Kana are no letters of a name on CN, where only a misread gives them
    assert {label.name for label in labels.read_labels(screenshot(*bats))} == {''}
    monkeypatch.setattr(lang, 'GAME_LANG', 'jp')
    assert {label.name for label in labels.read_labels(screenshot(*bats))} == {'ニャバット', 'チェシャバット'}
    reader = CampLabels(roster.camp_roster(minigame_spec(20286)))
    assert reader.names == {'ニャバット': 500180, 'チェシャバット': 500181}
    assert [reader.observe(screenshot(*bats)).status for _ in range(2)] == [PENDING, CONFIRMED]
    odd = ('Lv.63', 348, 187, 387, 205), ('星彩のニャバット', 354, 201, 432, 219)
    assert reader.observe(screenshot(bats[1], odd)).status == UNKNOWN
    every = species_names()
    for spec in minigame_specs(types=[12]):
        for name, kibo in roster_names(roster.camp_roster(spec)).items():
            assert name in every and name_of(name, {name: kibo}, every) == kibo
    # サンディ is one letter from リンディ too: a misread that may be either is none
    assert name_of('ソンディ', {'リンディ': 500517}, every) is None


def test_every_plate_icon_needs_a_tag_left_of_it():
    # PL10311 00_arrival: Lv.22 at (869, 165), 21 px high, its card icon at (930, 176).
    ewe = labels.Reading(CONFIRMED, ((500038, 22, 869, 165, 21),))
    icon = KiboPlate((930, 176), .8)
    assert unlabelled_plates([icon], ewe) == []
    # PL20288 01_settle: Lv.68 at (732, 198), 35 px high, its icon at (845, 215).
    assert unlabelled_plates([KiboPlate((845, 215), .8)], labels.Reading(PENDING, (), ((732, 198, 35),))) == []
    # Another plate elsewhere, or right on the tag, has no tag of its own.
    stray, on_tag = KiboPlate((400, 300), .8), KiboPlate((875, 170), .8)
    assert unlabelled_plates([icon, stray, on_tag], ewe) == [stray, on_tag]


@pytest.mark.parametrize('level', ['Lv.', 'Lv.2x', 'Lv.0', 'Lv.123', 'LvII'])
def test_level_that_is_not_a_clean_number_is_unknown(camp, level):
    reader, screenshot = camp
    assert reader.observe(screenshot(RAM, ((level, 348, 187, 387, 205), EWE[1]))).status == UNKNOWN


def test_empty_view_small_frame_and_camps_without_wild_kibo(camp, monkeypatch):
    reader, screenshot = camp
    assert reader.observe(screenshot(TRACKER)).status == EMPTY
    assert reader.observe(screenshot(RAM)[:540, :960]).status == UNKNOWN
    # Monster camps and a missing roster know no names: every tag there is unknown.
    for other in (roster.camp_roster(minigame_spec(10234)), None):
        plain = CampLabels(other)
        assert plain.names == {} and plain.observe(screenshot(RAM, EWE)).status == UNKNOWN
    assert roster_names(roster.camp_roster(minigame_spec(10311))) == {'尾火羊': 500038, '炎灼角羊': 500039}


def test_field_text_never_reaches_the_log_and_nothing_can_act(monkeypatch):
    seen = []
    monkeypatch.setattr(labels.logger, 'attr', lambda name, text: seen.append((name, text)))
    labels.OCR_CAMP_LABELS_UPPER._log(['某个名字', 'Lv.22'], 0.)
    assert seen == [('OCR_CAMP_LABELS_UPPER', '2 boxes')]
    source_text = [line for line in open(labels.__file__, encoding='utf-8') if not line.lstrip().startswith(('#', '"'))]
    assert not any(word in line for line in source_text
                   for word in ('device', 'click', 'interact', 'field_fight', 'catch(', 'joystick', 'imwrite'))
