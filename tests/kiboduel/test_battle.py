from types import SimpleNamespace

import numpy as np
import pytest
from alasio.base.image.imfile import image_load
from alasio.base.timer import Timer
from alasio.testing.screenshot import image

from assets.kiboduel.asset import (
    DUEL_CENTER_CHECK, DUEL_CHECK, DUEL_DEFEAT, DUEL_FIRST, DUEL_GOTO_MAP, DUEL_MAP_CHECK,
    DUEL_PAUSE, DUEL_RETRY, DUEL_VICTORY, DUEL_VICTORY_EXIT)
from module.base.lang import set_game_lang
from module.config.config import Config
from tasks.base.page import page_duel_center, page_duel_map, page_duel_victory, page_main
from tasks.base.popup import DUEL_MAP_BLANK
from tasks.kibo.box_record import BoxKibo, BoxRecord
from tasks.kiboduel.duel import OCR_FIRST_LARGE, OCR_FIRST_NAME, hand_card, levels_filled, parse_level
from tasks.kiboduel.keywords import DuelArea, DuelStage
from tasks.kiboduel.kiboduel import KiboDuel
from tasks.kiboduel.plan import choose_stage, stage_of
from tasks.kiboduel.record import DuelRecord
from tests.home.test_sale import collection
from tests.sim import SimDevice


class FakeFile:
    def __init__(self, data=None):
        self.data = data or {}

    def load(self):
        return dict(self.data)

    def save(self, data):
        self.data = data


class TestDuelBattleScreens:
    @image('kiboduel/first_pick.webp')
    def test_first_pick(self, main: KiboDuel):
        # 选择首发奇波: 6 trial kibo Lv.20, 蓬尾狐 Lv.70 and 菜鸡 Lv.56 added from the box
        assert main.appear(DUEL_FIRST)
        assert not main.appear(DUEL_PAUSE)
        assert main.duel_first_levels() == [20, 20, 20, 20, 20, 20, 70, 56]
        # The first card is chosen, in large above the row
        assert main.duel_first_chosen() == 0
        main.loop = lambda **kwargs: range(3)
        assert main.duel_first_look(0, {20, 50}, Timer(60).start()) == 20

    @image('kiboduel/jp_duel_first.webp')
    def test_first_pick_jp(self, main: KiboDuel):
        assert main.duel_first_chosen() == 0
        assert parse_level(OCR_FIRST_LARGE.ocr_single_line(main.device.image)) == 20

    @image('kiboduel/prep_ready.webp')
    def test_prep_levels(self, main: KiboDuel):
        assert main.duel_prep_levels() == [20, 20, 20, 20, 20, 20, 50, 50]

    @image('kiboduel/battle_hand7.webp')
    def test_reserve_start(self, main: KiboDuel):
        # The first kibo on the field (one portrait), the 7 other cards in hand
        assert main.appear(DUEL_PAUSE)
        assert main.duel_reserve() == (1, 7)
        assert main.duel_result() == ''

    @image('kiboduel/battle_field0.webp')
    def test_reserve_field_empty(self, main: KiboDuel):
        # 我方场上已无可战斗奇波: no portrait, 5 cards in hand, 3 dim diamonds of the defeated kibo
        assert main.duel_reserve() == (0, 5)

    @image('kiboduel/victory.webp')
    def test_victory(self, main: KiboDuel):
        assert main.duel_result() == 'victory'
        assert main.appear(DUEL_VICTORY_EXIT)
        assert main.ui_get_current_page() == page_duel_victory
        assert page_duel_victory.links[page_main] == DUEL_VICTORY_EXIT

    @image('kiboduel/defeat.webp')
    def test_defeat_retry(self, main: KiboDuel):
        assert main.duel_result() == 'defeat'
        assert main.appear(DUEL_DEFEAT)
        assert main.appear(DUEL_RETRY)
        assert not main.appear(DUEL_VICTORY)


class TestDuelMap:
    @image('kiboduel/center.webp')
    def test_center(self, main: KiboDuel):
        assert main.appear(DUEL_CENTER_CHECK)
        assert main.appear(DUEL_GOTO_MAP)
        assert main.ui_get_current_page() == page_duel_center

    @image('kiboduel/map_tier1.webp')
    def test_map(self, main: KiboDuel):
        # 新芽山谷 level I after 燎焰 was beaten, 阿缇娜 selected (推荐训练家)
        assert main.appear(DUEL_MAP_CHECK)
        assert main.ui_get_current_page() == page_duel_map
        tier, rows = main.duel_map_rows()
        assert tier == 1
        assert rows == [('燎焰', True), ('阿缇娜', False), ('拉拉卡', False), ('尼多', False), ('拉凯', False)]

    @image('kiboduel/prep_ready.webp')
    def test_prep_not_center(self, main: KiboDuel):
        # The prep page title 奇波对决 is the start of 奇波对决中心
        assert main.appear(DUEL_CHECK)
        assert not main.appear(DUEL_CENTER_CHECK)
        assert not main.appear(DUEL_MAP_CHECK)


def test_parse_level():
    assert parse_level('Lv20') == 20
    assert parse_level('Ly 56') == 56
    assert parse_level('') == 0
    # The prep page, with the ornaments beside it
    assert parse_level('-Lv.34 +') == 34 and parse_level('+ Lv.52 +') == 52 and parse_level('Lvy 52') == 52
    # 80, 57, 33 and 20 misread are not 0, 7, 3 and 200
    assert [parse_level(text) for text in ('LvBD', 'LvB7', 'Lyss', 'LV 200', 'Lv 2B', '4')] == [0] * 6


class FirstPick(KiboDuel):
    """选择首发奇波 of 12-23: what the small levels are read as, and the cards in large"""
    READS = [[80, 52, 34, 32, 34, 29, 32, 28], [0, 52, 34, 32, 34, 29, 52, 0]]
    PREP = [80, 52, 34, 52, 34, 29, 32, 28]
    LARGE = [80, 52, 34, 32, 34, 29, 32, 28]

    def __init__(self):
        self.duel_prep = self.PREP
        self.looked = []

    def duel_first_look(self, index, votes, limit):
        self.looked.append((index, votes))
        return self.LARGE[index]


class TestDeckLevels:
    def test_reads_that_differ_are_looked_at_in_large(self):
        main = FirstPick()
        assert main.duel_deck_read(main.READS) == main.LARGE
        assert main.looked == [(3, {32, 52}), (6, {32, 52})]

    def test_not_read_is_not_known(self):
        main = FirstPick()
        main.duel_prep = ()
        reads = [[0, *main.LARGE[1:]]] * 2
        main.LARGE = [None] * 8
        read = main.duel_deck_read(reads)
        assert read == [None, 52, 34, 32, 34, 29, 32, 28] and main.looked == [(0, set())]
        # In the middle of the others, not the last to go in
        assert levels_filled(read) == [32, 52, 34, 32, 34, 29, 32, 28]
        assert levels_filled([None] * 8) == [0] * 8

    def test_no_look_in_a_lesson(self):
        main = FirstPick()
        assert main.duel_deck_read(main.READS, look=False) == [80, 52, 34, 32, 34, 29, None, 28]
        assert main.looked == []


class LargeCard(KiboDuel):
    """Shows the card tapped two frames later: its level as OCR reads it"""

    def __init__(self, monkeypatch, texts, levels=()):
        self.texts, self.chosen, self.shown, self.wait = texts, 0, 0, 0
        self.config = None
        self.device = self
        self.taps = []
        self.now = 1000.
        monkeypatch.setattr('alasio.base.timer.time.perf_counter', lambda: self.now)
        monkeypatch.setattr(OCR_FIRST_LARGE, 'ocr_single_line', lambda image: self.texts[self.shown])
        monkeypatch.setattr(OCR_FIRST_NAME, 'ocr_single_line', lambda image: '乌尔')
        kibo = [BoxKibo(1, 0, i, species_id=500072, level=level) for i, level in enumerate(levels)]
        monkeypatch.setattr(BoxRecord, 'for_config', lambda config: SimpleNamespace(kibo=kibo))

    @property
    def image(self):
        return np.full((720, 1280, 3), 100 + 50 * self.shown, np.uint8)

    def loop(self, timeout=0):
        for _ in range(int(timeout / 0.3)):
            self.now += 0.3
            if self.wait:
                self.wait -= 1
            else:
                self.shown = self.chosen
            yield

    def appear(self, asset):
        return True

    def duel_first_chosen(self):
        return self.chosen

    def click(self, button):
        self.taps.append(str(button))
        self.chosen, self.wait = 1, 2


class TestLargeCard:
    LIMIT = 60

    def look(self, monkeypatch, texts, votes, levels=()):
        main = LargeCard(monkeypatch, texts, levels)
        level = main.duel_first_look(1, votes, Timer(self.LIMIT).start())
        assert main.taps == ['DUEL_FIRST_2']
        return level

    def test_level_of_the_card_tapped(self, monkeypatch):
        # The card before it is Lv.52 too: it is not taken for the new one
        assert self.look(monkeypatch, ['Lv 52', 'Lv 32'], {32, 52}) == 32
        assert self.look(monkeypatch, ['Lv 20', 'Lv 32'], set()) == 32

    def test_level_of_the_box(self, monkeypatch):
        # Not read in large either: the level the 奇波盘点 knows, if there is one only
        assert self.look(monkeypatch, ['Lv 80', 'LvBZ'], {32, 52}, levels=[52, 1]) == 52
        assert self.look(monkeypatch, ['Lv 80', 'LvBZ'], set(), levels=[52]) == 52
        assert self.look(monkeypatch, ['Lv 80', 'LvBZ'], set(), levels=[52, 1]) is None
        assert self.look(monkeypatch, ['Lv 80', 'Lv 62'], {32, 52}) is None


def test_hand_geometry():
    # 7 cards from x 329 to 947, centred; 5 cards closer to the middle
    assert [x for x, _ in (hand_card(i, 7) for i in range(7))] == [329, 432, 535, 638, 741, 844, 947]
    assert hand_card(0, 1) == (638, 630)


def test_stage_data():
    stage = DuelStage.find(1001)
    assert stage.cn == '燎焰' and stage.tier == 1 and stage.trial
    assert stage.plane == 100000 and stage.region_exp == 30 and stage.kibo_exp == 700
    assert stage_of('燎焰', 1) == stage
    assert stage_of('燎焰', 8) == DuelStage.find(1079)
    # Region level rewards: 9 levels with 100 秘虹晶 each in both regions
    assert sum(a.crystals for a in DuelArea.instances.values()) == 1800


def test_choose_stage():
    record = DuelRecord(FakeFile())
    rows = [('燎焰', True), ('阿缇娜', False), ('拉拉卡', False), ('尼多', False), ('拉凯', False)]
    # All Lv.20 with the same loot: the lowest id
    assert choose_stage(rows, 1, record, now=0) == DuelStage.find(1002)
    # 阿缇娜 lost twice with the same deck: parked, the next one
    record.lost(1002, 180, now=0)
    assert choose_stage(rows, 1, record, now=0) == DuelStage.find(1002)
    record.lost(1002, 180, now=0)
    assert record.parked(1002, now=0)
    assert choose_stage(rows, 1, record, now=0) == DuelStage.find(1003)
    # A stronger deck read later, or a week later: tried again
    record.deck(200)
    assert not record.parked(1002, now=0)
    record.deck(180)
    assert not record.parked(1002, now=8 * 86400)
    # Won: forgotten
    record.won(1002)
    assert 1002 not in record.losses
    # Everything beaten
    assert choose_stage([(name, True) for name, _ in rows], 1, record, now=0) is None


class RegionDevice(SimDevice):
    """
    The duel map with the panel 地区等级, drawn with real frames: 领取 brings the list of the reward `reward_after`
    seconds later, closing it brings the kibo after 2.6 s, the panel lies open under both. Times of the owner's log
    of 12-24, where the list came up while the back key was pressed.
    """

    def __init__(self, clock, claims=1, reward_after=0.35, back_key=True, state='map'):
        self.claims = claims
        self.reward_after = reward_after
        # JP 1.0.0 ignores the back key on this map
        self.back_key = back_key
        self.state = state
        # Pages still to come: (time, state)
        self.coming = []
        # Clicks and keys for the page below, while a reward is on its way or shown
        self.too_early = []
        closed = frame('kiboduel/map_village_closed.webp')
        claim = frame('kiboduel/region_claim.webp')
        self.frames = {
            'map': closed, 'map_dot': closed.copy(), 'panel_claim': claim, 'panel': claim.copy(),
            'reward': frame('base/popup_get_reward.webp'), 'pet': frame('kibo/get_pet.webp'),
            'center': frame('kiboduel/center.webp'), 'between': np.zeros_like(claim)}
        # No level to claim: no red dot on the emblem, no yellow button
        self.frames['map'][85:115, 1215:1245] = self.frames['map'][85:115, 1185:1215]
        self.frames['panel'][632:698, 835:1215] = self.frames['panel'][560:626, 835:1215]
        super().__init__(clock)

    def render(self):
        if self.coming and self.clock.now >= self.coming[0][0]:
            self.state = self.coming.pop(0)[1]
        if self.state in ('map', 'panel') and self.claims:
            return self.frames[{'map': 'map_dot', 'panel': 'panel_claim'}[self.state]]
        return self.frames[self.state]

    def on_click(self, button):
        if self.state in ('reward', 'pet') or self.coming:
            closes = {'reward': 'GET_REWARD', 'pet': 'GET_PET_CLOSE'}.get(self.state)
            if button.name != closes:
                self.too_early.append(button.name)
            elif self.state == 'reward':
                self.state = 'between'
                self.coming.append((self.clock.now + 2.6, 'pet'))
            else:
                self.state = 'panel'
        elif self.state == 'map' and button.name == 'DUEL_REGION_DOT':
            self.state = 'panel'
        elif self.state == 'map' and button.name == 'MENU_BACK':
            self.state = 'center'
        elif self.state == 'panel' and button.name == 'DUEL_REGION_CLAIM':
            self.claims -= 1
            self.coming.append((self.clock.now + self.reward_after, 'reward'))
        elif self.state == 'panel' and button.name == 'DUEL_MAP_BLANK':
            self.state = 'map'

    def on_key_back(self):
        if self.state in ('reward', 'pet') or self.coming:
            self.too_early.append('KEY_BACK')
        elif self.back_key:
            self.state = {'panel': 'map', 'map': 'center'}.get(self.state, self.state)


def frame(file):
    return image_load(collection(file))


class TestDuelRegion:
    @image('kiboduel/map_village_closed.webp')
    def test_map_closed(self, main: KiboDuel):
        # Level II in 夏露露村, no duelist selected: the return arrow and the emblem with its red dot show
        from assets.base.page.asset import MENU_BACK
        from assets.kiboduel.asset import DUEL_REGION_DOT
        assert main.appear(DUEL_MAP_CHECK)
        assert main.appear(MENU_BACK)
        assert main.appear(DUEL_REGION_DOT)
        tier, rows = main.duel_map_rows()
        # The left column scrolled, level II at its top: the level comes from the duelists
        assert tier == 2
        assert [name for name, _ in rows] == ['赤牙', '阿拿', '库库雅', '卡露缇', '帕其']

    @image('kiboduel/region_claim.webp')
    def test_claim(self, main: KiboDuel):
        from assets.kiboduel.asset import DUEL_REGION_CHECK, DUEL_REGION_CLAIM
        assert main.appear(DUEL_REGION_CHECK)
        assert main.appear(DUEL_REGION_CLAIM)

    def test_panel_jp(self):
        """エリアレベル with its grey 未達成: the pictures without text are those of CN"""
        from assets.kiboduel.asset import DUEL_REGION_CHECK, DUEL_REGION_CLAIM
        set_game_lang('jp')
        try:
            device = SimDevice()
            device.set_image(frame('kiboduel/jp_region_level.webp'))
            main = KiboDuel(Config('template'), device=device)
            assert main.appear(DUEL_MAP_CHECK) and main.appear(DUEL_REGION_CHECK)
            assert not main.appear(DUEL_REGION_CLAIM)
            assert not main.is_duel_map_free()
        finally:
            set_game_lang('cn')

    @pytest.mark.parametrize('back_key', [True, False])
    @pytest.mark.parametrize('claims, reward_after', [(0, 0), (1, 0.35), (1, 2), (1, 6), (2, 0.35)])
    def test_claim_waits(self, clock, claims, reward_after, back_key):
        # 12-24: the back key went out 0.35 s after 领取 and was lost on the reward, the panel stayed open under it
        device = RegionDevice(clock, claims, reward_after, back_key)
        main = KiboDuel(Config('template'), device=device)
        assert main.duel_region_claim() == claims
        assert device.too_early == []
        assert device.state == 'map' and not device.coming

    @pytest.mark.parametrize('state', ['pet', 'reward'])
    def test_reward_over_the_panel(self, clock, state):
        """Closed is not what is out of sight"""
        device = RegionDevice(clock, claims=0, state=state)
        assert KiboDuel(Config('template'), device=device).duel_map_panel_close()
        assert device.state == 'map' and device.too_early == []

    def test_map_left(self, clock):
        device = RegionDevice(clock, claims=0, state='center')
        now = clock.now
        assert not KiboDuel(Config('template'), device=device).duel_map_panel_close()
        assert clock.now - now < 2

    @pytest.mark.parametrize('back_key', [True, False])
    def test_way_out(self, clock, back_key):
        """The page graph gets out of a map with a panel open, whatever task left it so"""
        device = RegionDevice(clock, claims=0, back_key=back_key, state='panel')
        main = KiboDuel(Config('template'), device=device)
        main.ui_goto(page_duel_center)
        assert device.state == 'center'
        assert [str(b) for b in device.clicks].count('MENU_BACK') <= 3

    @pytest.mark.parametrize('file', ['region_claim', 'map_tier1', 'jp_duel_map'])
    def test_left_open(self, file):
        """地区等级 and the duelist selected"""
        set_game_lang('jp' if file.startswith('jp') else 'cn')
        try:
            device = SimDevice()
            device.set_image(frame(f'kiboduel/{file}.webp'))
            main = KiboDuel(Config('template'), device=device)
            assert main.handle_duel_panel()
            assert not main.handle_duel_panel(), 'one try per interval'
            main.interval_clear(DUEL_MAP_BLANK)
            assert main.handle_duel_panel()
        finally:
            set_game_lang('cn')
        assert device.keys == ['BACK'] and [str(b) for b in device.clicks] == ['DUEL_MAP_BLANK']

    @pytest.mark.parametrize('file', ['map_village_closed', 'map_floris', 'map_sprout_done', 'center'])
    def test_nothing_open(self, file):
        """map_sprout_done: the white arrow is not seen on the bright map under it, the emblem of the area is"""
        device = SimDevice()
        device.set_image(frame(f'kiboduel/{file}.webp'))
        main = KiboDuel(Config('template'), device=device)
        assert not main.handle_duel_panel()
        assert file == 'center' or main.is_duel_map_free()

    def test_blank_is_no_button_of_the_showcase(self):
        """The kibo of a reward may come up while the free map is tapped: 一键放生 stands at y 616-657"""
        assert DUEL_MAP_BLANK.area[1] > 660


def test_tier_of():
    from tasks.kiboduel.plan import tier_of
    assert tier_of(['燎焰', '阿缇娜', '拉拉卡', '尼多', '拉凯']) == 1
    assert tier_of(['赤牙', '阿拿', '库库雅', '卡露缇', '帕其']) == 2
    assert tier_of([]) == 0


class TestDuelistAway:
    ROWS = [('金尼', True), ('赫露娅', False)]

    def test_absent_is_not_lost(self):
        from tasks.kiboduel.plan import blocked_duelists
        record = DuelRecord(FakeFile())
        record.absent(1019, now=0)
        assert not record.parked(1019, now=0)
        assert choose_stage(self.ROWS, 3, record, now=3600) is None
        assert blocked_duelists(self.ROWS, 3, record, now=3600) == [('赫露娅', 'away')]
        # The next day
        assert choose_stage(self.ROWS, 3, record, now=86400) == DuelStage.find(1019)
        # Three runs in a row: once a week
        record.absent(1019, now=86400)
        record.absent(1019, now=2 * 86400)
        assert record.away(1019, now=4 * 86400)
        assert not record.away(1019, now=10 * 86400)
        record.reached(1019)
        assert not record.away(1019, now=2 * 86400)

    def test_better_walk_looks_again(self, monkeypatch):
        from tasks.kiboduel import record as module
        record = DuelRecord(FakeFile())
        for _ in range(3):
            record.absent(1019, now=0)
        monkeypatch.setattr(module, 'WALK_VERSION', module.WALK_VERSION + 1)
        assert not record.away(1019, now=1)

    def test_old_file(self):
        # Before: a duelist not found was a loss to a deck nobody has, parked for a week
        file = FakeFile()
        file.save({'losses': {'1019': [2, 10 ** 6, 100], '1015': [2, 225, 100]}, 'power': 225})
        record = DuelRecord(file)
        assert not record.parked(1019, now=101)
        assert record.parked(1015, now=101)

    def test_blocked_by_a_loss(self):
        from tasks.kiboduel.plan import blocked_duelists
        record = DuelRecord(FakeFile())
        record.lost(1019, 225, now=0)
        record.lost(1019, 225, now=0)
        record.power = 225
        assert blocked_duelists(self.ROWS, 3, record, now=1) == [('赫露娅', 'lost')]
        assert blocked_duelists([('金尼', True)], 3, record, now=1) == []
