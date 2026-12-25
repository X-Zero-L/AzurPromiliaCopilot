from pathlib import Path

import cv2
import numpy as np
import pytest
from alasio.testing.screenshot import image

from tasks.combat.enemy import EnemyBar
from tasks.combat.field import FieldCombat
from tasks.kibo.catch import KiboCatchUI
from tasks.kibo import shiny
from tasks.kibo.plate import KiboPlate, _fill_length, guard_plates, has_bar, kibo_level_plates, kibo_plates, plate_level
from tasks.kibo.shiny import catch_plates, plate_name


def load(file):
    path = Path(__file__).parents[2] / 'collection' / 'combat' / f'{file}.webp'
    return cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)


def near(plate, x, y, tolerance=4):
    return abs(plate.icon[0] - x) <= tolerance and abs(plate.icon[1] - y) <= tolerance


class TestPlate:
    @image('kibo/plate_starlink_night.webp')
    def test_starlink_night(self, main: KiboCatchUI):
        # Star-link mode at night, a 嘟噜 Lv.9 just right of the plain ring, its body below the plate
        plates = kibo_plates(main.device.image)
        assert len(plates) == 1 and near(plates[0], 693, 339)
        x, y = plates[0].body
        assert 670 <= x <= 685 and 370 <= y <= 395

    @image('kibo/plate_world_night.webp')
    def test_world_night(self, main: KiboCatchUI):
        # World HUD: the plate shows there too, the same size
        plates = kibo_plates(main.device.image)
        assert len(plates) == 1 and near(plates[0], 517, 340)

    @image('kibo/plate_starlink_day.webp')
    def test_starlink_day(self, main: KiboCatchUI):
        # Day, the kibo walks into the ring, its plate above the ring
        plates = kibo_plates(main.device.image)
        assert len(plates) == 1 and near(plates[0], 662, 290)

    @image('kibo/plate_none.webp')
    def test_none(self, main: KiboCatchUI):
        # No kibo near, the dot of the crosshair is no plate
        assert kibo_plates(main.device.image) == []

    @image('kibo/plate_world_day.webp')
    def test_world_day(self, main: KiboCatchUI):
        # Daylight, the plate of a 嘟噜 over bright wheat (the fourth template)
        plates = kibo_plates(main.device.image)
        assert any(near(p, 422, 326) for p in plates)

    @image('kibo/plate_world_pink.webp')
    def test_world_pink(self, main: KiboCatchUI):
        # A 浮蝶 at a 雾叶密林 camp over a glowing pink canopy: the ring darker than the scene (the fifth template,
        # live 12-20, missed by the four others)
        plates = kibo_plates(main.device.image)
        assert any(near(p, 622, 198) for p in plates)

    @image('kibo/plate_world_bright.webp')
    def test_world_bright(self, main: KiboCatchUI):
        # A 小浮蝶 against pale sky and rock
        plates = kibo_plates(main.device.image)
        assert any(near(p, 847, 82) for p in plates)


def test_a_plate_needs_its_level_box_left_of_the_icon():
    """PL10222 17:02: a firefly over the night sky matched the icon at 0.71 with nothing left of it."""
    import numpy as np

    from tasks.kibo.plate import KiboPlate, has_label

    sky = np.full((720, 1280, 3), 24, np.uint8)
    plate = KiboPlate(icon=(892, 193), similarity=.71)
    assert not has_label(sky, plate)
    # 「Lv.14」: light strokes in a dark box
    sky[189:198, 852:880:3] = 230
    assert has_label(sky, plate)


class TestPlateFast:
    """kibo_plates_fast() finds what kibo_plates() finds, at a fraction of the time (walk frames)"""

    @image('kibo/plate_starlink_night.webp')
    def test_starlink_night(self, main: KiboCatchUI):
        self.same(main.device.image)

    @image('kibo/plate_world_night.webp')
    def test_world_night(self, main: KiboCatchUI):
        self.same(main.device.image)

    @image('kibo/plate_world_day.webp')
    def test_world_day(self, main: KiboCatchUI):
        self.same(main.device.image)

    @image('kibo/plate_none.webp')
    def test_none(self, main: KiboCatchUI):
        from tasks.kibo.plate import kibo_plates_fast
        assert kibo_plates_fast(main.device.image) == []

    @staticmethod
    def same(frame):
        from tasks.kibo.plate import kibo_plates_fast
        fast = kibo_plates_fast(frame)
        for plate in kibo_plates(frame):
            assert any(near(p, *plate.icon, tolerance=2) for p in fast)


def level(x, y, scale=1.12):
    return KiboPlate(icon=(x, y), similarity=.8, scale=scale, level=True)


class TestNeverCaught:
    """弗利斯城邦 12-23: 木兜兜 and 林蓬蓬, neither ever caught, have no icon on their plates"""

    @image('kibo/plate_never_caught.webp')
    def test_seen_by_the_level(self, main: KiboCatchUI):
        assert kibo_plates(main.device.image) == []
        plates = sorted(guard_plates(main.device.image), key=lambda p: p.icon[0])
        assert len(plates) == 2 and near(plates[0], 374, 328, 8) and near(plates[1], 976, 260, 8)
        assert all(plate.level for plate in plates)
        assert plate_name(main.device.image, plates[0]) == '木兜兜'

    @image('kibo/plate_never_caught.webp')
    def test_caught_by_name(self, main: KiboCatchUI):
        # A catch goes for them, by their name; the level is read next to where the icon would be
        plates = catch_plates(main.device.image)
        assert len(plates) == 2 and {plate.name for plate in plates} <= {'木兜兜', '林蓬蓬'}
        assert all(plate_level(main.device.image, plate) in range(50, 70) for plate in plates)

    @pytest.mark.parametrize('name, plates', [
        ('木兜兜', 1), ('异色木兜兜', 1), ('异色', 1), ('', 0), ('兜', 0), ('巡逻士兵', 0)])
    def test_what_has_no_kibo_name(self, monkeypatch, name, plates):
        # An enemy, a word of the scene, an unreadable name: not walked to
        monkeypatch.setattr(shiny, 'kibo_plates_fast', lambda image, area: [])
        monkeypatch.setattr(shiny, 'guard_levels', lambda image, area, known: [level(600, 300)])
        monkeypatch.setattr(shiny, 'plate_icon', lambda image, plate: False)
        monkeypatch.setattr(shiny, '_name_line', lambda image, plate: 'icon')
        monkeypatch.setattr(shiny, 'plate_name', lambda image, plate: name)
        assert [plate.name for plate in catch_plates(None)] == [name] * plates

    def test_icon_the_template_missed(self, monkeypatch):
        # Dim or large: caught before, so not one of those without the icon
        monkeypatch.setattr(shiny, 'kibo_plates_fast', lambda image, area: [])
        monkeypatch.setattr(shiny, 'guard_levels', lambda image, area, known: [level(600, 300)])
        monkeypatch.setattr(shiny, 'plate_icon', lambda image, plate: True)
        assert [plate.level for plate in catch_plates(None)] == [False]

    @image('kibo/plate_never_caught.webp')
    def test_no_fight_next_to_them(self, main: FieldCombat):
        assert len(main.field_kibo_plates()) == 2

    @image('kibo/plate_world_night.webp')
    def test_counted_once(self, main: KiboCatchUI):
        # With its icon and its level
        assert len(guard_plates(main.device.image)) == 1

    @image('kibo/plate_none.webp')
    def test_none(self, main: KiboCatchUI):
        assert guard_plates(main.device.image) == []

    # Enemies in a fight have a level too, over an HP bar: red, green, blue, nearly empty, tilted
    @pytest.mark.parametrize('file', [
        'field_elite', 'hud_moyin', 'hud_avatar', 'hp_blue', 'hp_blue_text_end', 'windup_far', 'lunge', 'manual_wave',
        'abyss_v_ready'])
    def test_enemies(self, file):
        screen = load(file)
        assert kibo_level_plates(screen, (150, 60, 1100, 600))
        assert not [p for p in guard_plates(screen, (150, 60, 1100, 600)) if p.level]


class TestBar:
    def test_line(self):
        # The bar on whatever ground, nearly empty as well; a name in its place is none
        screen = np.full((720, 1280, 3), 90, np.uint8)
        plate = level(600, 300)
        assert not has_bar(screen, plate)
        screen[316:320, 545:660] = 200
        screen[316:320, 545:552] = (220, 40, 40)
        assert has_bar(screen, plate)

    def test_covered_by_a_hit(self):
        # Half of the bar under an effect: a piece of red under the level tells
        screen = np.full((720, 1280, 3), 90, np.uint8)
        plate = level(600, 300)
        assert has_bar(screen, plate, [EnemyBar(550, 316, 40, 4)])
        # The bar of another enemy, not under it
        assert not has_bar(screen, plate, [EnemyBar(550, 360, 40, 4)])
        assert not has_bar(screen, plate, [EnemyBar(640, 316, 60, 4)])

    @staticmethod
    def broken(fill, x=551, y=312, wide=30, high=4, track=60):
        """A bar whose track is seen for `track` px only: an effect is over the rest of it"""
        screen = np.full((720, 1280, 3), 90, np.uint8)
        screen[y:y + high, x:x + track] = 160
        screen[y:y + high, x:x + wide] = fill
        return screen

    @pytest.mark.parametrize('fill', [(231, 62, 60), (66, 219, 160)])
    def test_the_fill_tells_where_an_effect_breaks_the_line(self, fill):
        # 12-25, the cage of 20398: such levels were taken for calm kibo, and she stood still beside her enemies
        plate = level(600, 300)
        for x in 551, 535, 519:
            # Under one emblem, two, three
            assert has_bar(self.broken(fill, x=x, track=40), plate) is True
        # Nearly empty: with most of the track, else it may be anything
        assert has_bar(self.broken(fill, wide=5, track=62), plate) is True
        assert has_bar(self.broken(fill, wide=5, track=45), plate) is False

    @pytest.mark.parametrize('kwargs', [
        # Begins where no bar of this level does, stands too high or where the name is, is a blob or a hair
        {'x': 541}, {'x': 575}, {'y': 304}, {'y': 319}, {'high': 9}, {'high': 1, 'y': 313},
    ])
    def test_red_that_is_no_fill(self, kwargs):
        assert has_bar(self.broken((231, 62, 60), track=40, **kwargs), level(600, 300)) is False

    @pytest.mark.parametrize('scale', [1., 1.5, 2.4])
    def test_a_line_cut_by_the_edge_of_the_screen_begins_nowhere(self, scale):
        # A red line of the scene that runs off the screen at the left, below any 「Lv.」 it could belong to
        for x in range(0, 200, 2):
            screen = np.full((720, 1280, 3), 90, np.uint8)
            screen[300 + round(9.5 * scale):300 + round(12.5 * scale), 0:600] = 231, 62, 60
            assert _fill_length(screen, x, 300, scale) == 0, x
            # The bar that begins on the screen is one
            if x >= 22 * scale:
                screen[:, :round(x - 20 * scale)] = 90
                assert _fill_length(screen, x, 300, scale) >= 20, x

    def test_her_own_hp_bar_is_not_theirs(self):
        # 12-25: 星彩浮云 low on the screen, the bar of the HUD ran right under its level
        screen = np.full((720, 1280, 3), 90, np.uint8)
        screen[651:657, 501:778] = 255
        assert not has_bar(screen, level(638, 631, 2.43))
        assert has_bar(np.roll(screen, -200, axis=0), level(638, 431, 2.43))

    @image('kibo/plate_never_caught.webp')
    def test_the_name_of_a_kibo_is_no_bar(self, main: KiboCatchUI):
        # Red and green light over a calm plate, everywhere but where a bar begins
        screen = main.device.image
        for plate in guard_plates(screen):
            x, y = plate.icon
            for light in (231, 62, 60), (66, 219, 160):
                lit = screen.copy()
                lit[y + 4:y + 40, x - 30:x + 40] = light
                assert not has_bar(lit, plate)
