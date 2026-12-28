import os
import time
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.base.image.imfile import image_load

from module.config.config import Config
from tasks.combat.boss_catch import (
    BOSS_CARDS,
    BOSS_HP_BAR,
    BOSS_HP_WIDTH,
    BossCatchMixin,
    boss_card_choice,
    boss_card_families,
    boss_catch_hp_ratio,
    boss_hp_ratio,
    boss_name_is_special,
    boss_name_is_unclear,
    boss_name_says_special,
    boss_name_fits,
    boss_name_ocr,
    is_boss_catchable,
    mask_and_save_boss_screenshot,
)
from tasks.combat.controller import THROTTLE_TAP_PAUSE
from tasks.combat.enemy import EnemyBar
from tasks.combat.field import FieldCombat
from tasks.combat.world_fight import WorldFight, WorldFightOver
from tasks.kibo.keywords import KiboSpecies, StarlinkCardKind
from tasks.kibo.lost_cards import LostCards
from tasks.kibo.stock import CardStockRecord
from tasks.map.route.planner import RouteStop
from tasks.map.route.target import RouteTarget
from tasks.world.keywords import WorldBoss
from tests.combat.test_field import field, frame
from tests.conftest import lost_row


def collection_image(rel):
    return image_load(os.path.join(os.path.dirname(__file__), '..', '..', 'collection', rel))


def make_boss_hp_frame(ratio):
    """Clone `combat/field_elite.webp` and truncate its top boss red fill to `ratio`."""
    img = frame('combat/field_elite').copy()
    hp_blue = frame('combat/hp_blue')
    x1, y1, x2, y2 = BOSS_HP_BAR
    # Real unfilled dark track column from hp_blue.webp (where HP is 37%)
    dark_col = hp_blue[y1:y2 + 1, 700:701].copy()
    # Columns 440..540 are clean red fill pixels in field_elite.webp
    red_col = img[y1:y2 + 1, 460:461].copy()
    fill_cols = int(round(ratio * BOSS_HP_WIDTH))
    for i in range(BOSS_HP_WIDTH):
        col = red_col if i < fill_cols else dark_col
        img[y1:y2 + 1, x1 + i:x1 + i + 1] = col
    return img


class TestBossHpBar:
    def test_golden_real_boss_bars(self):
        assert boss_hp_ratio(collection_image('combat/field_elite.webp')) == pytest.approx(1.0, abs=0.01)
        assert boss_hp_ratio(collection_image('combat/hp_blue.webp')) == pytest.approx(0.3714, abs=0.02)

    @pytest.mark.parametrize('rel', [
        'combat/team_s1_start.webp',
        'combat/hud_xiaoyu.webp',
        'combat/enemy_golem.webp',
        'combat/manual_weapon_elite.webp',
        'home/hatch_showcase.webp',
        'kiboduel/battle.webp',
    ])
    def test_non_boss_screens_return_none(self, rel):
        assert boss_hp_ratio(collection_image(rel)) is None

    def test_synthetic_ratios(self):
        from tasks.combat.boss_catch import boss_active_layer_ratio

        assert boss_hp_ratio(make_boss_hp_frame(0.0)) == 0.0
        assert boss_hp_ratio(make_boss_hp_frame(0.14)) == pytest.approx(0.14, abs=0.01)
        assert boss_hp_ratio(make_boss_hp_frame(0.15)) == pytest.approx(0.15, abs=0.01)
        assert boss_hp_ratio(make_boss_hp_frame(0.30)) == pytest.approx(0.30, abs=0.01)
        assert boss_hp_ratio(make_boss_hp_frame(0.50)) == pytest.approx(0.50, abs=0.01)

        # Multi-layer World Boss bar (e.g. Orange upper bar draining over Red lower bar on hpIndex="3|7" / "4|7"):
        for rel in ('combat/team_s1_start.webp', 'combat/hud_xiaoyu.webp', 'kiboduel/battle.webp'):
            assert boss_active_layer_ratio(collection_image(rel)) is None

    def test_golden_boss_name_ocr(self):
        assert boss_name_ocr(collection_image('combat/field_elite.webp')) == '钻山蜥'
        assert boss_name_ocr(collection_image('combat/hp_blue.webp')) == '菜鸡'


class TestShinyNameGuard:
    def test_normal_and_special_names(self):
        butterfly = WorldBoss.find('WorldBoss_1001004')  # 森彩灵蝶
        lizard = WorldBoss.find('WorldBoss_1001017')     # 钻山蜥
        chick = WorldBoss.find('WorldBoss_1001010')      # 菜鸡
        phantom = WorldBoss.find('WorldBoss_1011002')    # 幻域兽·柯瑞夏

        assert not boss_name_is_special('钻山蜥', boss=lizard)
        assert not boss_name_is_special('菜鸡', boss=chick)
        assert not boss_name_is_special('森彩灵蝶', boss=butterfly)
        assert not boss_name_is_special('柯瑞夏', boss=phantom)
        assert not boss_name_is_special('幻域兽·柯瑞夏', boss=phantom)

        for name in ('异色森彩灵蝶', '星彩角斗蜥', '珍迹菜鸡', '闪光森彩灵蝶', '特殊森彩灵蝶', '异也森彩灵蝶'):
            assert boss_name_is_special(name, boss=butterfly)
        assert boss_name_is_special('异色柯瑞夏', boss=phantom)
        assert boss_name_is_special('星彩幻域兽·柯瑞夏', boss=phantom)

    def test_every_boss_both_languages(self):
        # 12-22: the JP client writes 異彩の<name>, read as a normal boss: it would have been attacked
        for boss in WorldBoss.instances.values():
            pet = boss.pet_keyword
            for name in {boss.cn, boss.jp, *((pet.cn, pet.jp) if pet is not None else ())} - {''}:
                assert not boss_name_is_special(name, boss=boss), name
            for name, prefix in ((boss.cn, '异色'), (boss.cn, '星彩'), (boss.jp, '異彩の'), (boss.jp, '星彩の')):
                assert boss_name_is_special(prefix + name, boss=boss), prefix + name
                assert boss_name_says_special(prefix + name)
            # the prefix misread, the name still tells
            if len(boss.jp) >= 2:
                assert boss_name_is_special('興彩の' + boss.jp, boss=boss)

    def test_one_letter_of_the_word_is_left(self):
        # Without the boss too: a fight on the way to something else does not know which one it met
        signa = WorldBoss.find('WorldBoss_1011005')
        for boss in (None, signa):
            for name in ('彩蓝羽西格尼', '色蓝羽西格尼', '彩のブルーシィグナ'):
                assert boss_name_is_special(name, boss=boss), name
            for name in ('蓝羽西格尼', '蓝羽西格', '西格尼', '彩', '星彩'[:1]):
                assert not boss_name_is_special(name, boss=boss), name
        for boss in WorldBoss.instances.values():
            assert not any(boss_name_is_special(name) for name in (boss.cn, boss.jp) if name)

    def test_the_word_misread(self):
        # 12-26: 是彩 was read for 星彩. Whichever boss is expected: a second one may join, or there is none
        every = list(WorldBoss.instances.values())
        for boss, other in zip(every, every[1:] + every[:1]):
            for name, words in ((boss.cn, ('是彩', '异也', '早彩', '昇包', '门光')),
                                (boss.jp, ('是彩の', '興影の', '異影の'))):
                for word in words:
                    for expected in (None, boss, other):
                        assert boss_name_is_special(word + name, boss=expected), (word + name, expected)
                        assert boss_name_is_unclear(word + name, boss=expected)

    @pytest.mark.parametrize('name', [
        # An elite that is no WorldBoss, and a letter of the name itself misread or left out
        '是彩落星猫', '彩落星猫', '是彩炎票霸主', '异也炎霸主', '是彩のダルクナイト', '是彩利虎', 'STAR是彩环影猴'])
    def test_the_word_misread_elsewhere(self, name):
        assert boss_name_is_special(name)

    @pytest.mark.parametrize('name', ['也环影猴', '乡雷雷云', '落星猫人', '出 ⊕落星猫', '④落星猫一', '是夜蝠'])
    def test_a_letter_too_many(self, name):
        # Read again: 7 of the 3,877 plain readings until 12-26 had one, the next or the one after it had none
        assert boss_name_is_unclear(name) and not boss_name_is_special(name)

    def test_plain_names(self):
        from tasks.kibo.keywords import KiboSpecies
        names = {name for kibo in KiboSpecies.instances.values() for name in (kibo.cn, kibo.jp)}
        # All others of enemy.json that hold the name of a kibo, and enemies with a name of their own
        names |= {'凶化三角蜥', '凶化幻蝶', '凶化火烈鹰', '凶化烈豹', '凶化碧羽灵龙', '凶化秋日守望者', '凶化雷冠牦',
                  '充满怨气的爆爆鲨', '充满怨气的球飞鼠', '充满怨气的蝎甲斗士', '充满怨气的蝎螯暴徒', '小玉的绮华灵狐',
                  '幽蓝火烈鹰', '断牙铁鬃霸主', '西格莉德龙形态', '罡焰战熊', '赤蝎团成员', '暗焰兽'}
        names |= {'狂化アズドラーン', '狂化オータミット', '狂化スカーレック', '狂化トリマンダ', '狂化ハルシヨン',
                  '狂化ライカウモ', '狂化レオバーンド', '怨念に満ちたボマーク', '怨念に満ちたボールモウ',
                  '小玉の綺華の霊狐', '幽藍のスカーレック', '断牙キングラーガ', 'シークリッド竜形態',
                  'シャドウブレイズ'}
        # As a quest or a speaker of the story has it
        names |= {'苏亚化的雷冠牦', '侵蝕を受けたライカウモ', '苏亚化黯灵狼', 'スーニヤに侵蝕されたディーガルム',
                  '拉鲁的霜刃狼', 'ラルのフィンヴォルフ', '体型巨大的菜鸡', '体の大きなキャバード',
                  '狼王乌尔', '狼王ウル'}
        # Misread, cut or with other signs, as in the logs
        names |= {'炎霸主', '炎票霸主', '炎察霸主', '猎燃狂', '措燃狂鲨', '面悍狼', '星解', '噜噜', '蓝羽西格', '星',
                  'STARLiNK猎燃狂鲨', '51落星猫', '利牙虎120', 'n落星猫5', 'Lv.63ELITE', '',
                  'メ一ウルフ'}
        assert [name for name in names if boss_name_is_special(name) or boss_name_is_unclear(name)] == []

    def test_mask_and_save_boss_screenshot(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        # the log file opens at its first line, before the root is moved
        bc.logger.info('Boss screenshot')
        monkeypatch.setattr(bc.env, 'PROJECT_ROOT', tmp_path)
        img = np.full((720, 1280, 3), 200, dtype=np.uint8)
        saved = mask_and_save_boss_screenshot(img, prefix='test_shiny')
        assert saved and os.path.exists(saved)
        loaded = image_load(saved)
        # UID bar at bottom-left must be blacked out
        assert int(loaded[695:715, 90:270].max()) <= 5


class TestBossNameFits:
    @pytest.mark.parametrize('text, boss, fits', [
        ('怯影之翼', '怯影之翼', True),
        ('STARLiN怯影之翼', '怯影之翼', True),
        ('炎繁霸主', '炎鬃霸主', True),
        ('噜噜', '菇噜噜', True),
        ('星解', '星鳐', True),
        ('面悍狼', '羊面悍狼', True),
        ('阿玛尔蒂亚', '幻域兽·阿玛尔蒂亚', True),
        ('ナイトフォール', '怯影之翼', True),
        ('ナイトフオール', '怯影之翼', True),
        ('钻山蜥', '怯影之翼', False),
        ('キングラーガ', '怯影之翼', False),
        ('菜鸡', '怯影之翼', False),
        # Nothing to tell from
        ('', '怯影之翼', None),
        ('STAR', '怯影之翼', None),
        ('蜥', '怯影之翼', None),
    ])
    def test_names_read_live(self, text, boss, fits):
        assert boss_name_fits(text, WorldBoss.find(boss)) is fits


class TestBossRulesAndCards:
    def test_catchable_and_catch_hp(self):
        bird = WorldBoss.find('WorldBoss_1001001')      # 巨刺凶鸟: pet=0, catch_hp=0
        butterfly = WorldBoss.find('WorldBoss_1001004') # 森彩灵蝶: pet=500185, catch_hp=1500
        lizard = WorldBoss.find('WorldBoss_1001017')    # 钻山蜥: catch_hp=3000

        assert not is_boss_catchable(bird)
        assert boss_catch_hp_ratio(bird) == 0.0
        assert is_boss_catchable(butterfly)
        assert boss_catch_hp_ratio(butterfly) == 0.30
        assert is_boss_catchable(lizard)
        assert boss_catch_hp_ratio(lizard) == 0.30
        assert boss_catch_hp_ratio(None) == 0.0

        # Game table invariant: 26/27 WorldBoss entries catchable, 1001001 is the only exception
        catchable = [b for b in WorldBoss.instances.values() if is_boss_catchable(b)]
        assert len(catchable) == 26
        assert all(b.id != 1001001 for b in catchable)

    @pytest.mark.parametrize('name, whole, bars, ratio', [
        ('铁鬃霸主', 0.21, (4, 7), 0.33),
        ('角斗蜥', 0.15, (2, 3), 0.25),
        ('森彩灵蝶', 0.15, (1, 1), 0.30),
        ('怯影之翼', 0.15, (2, 3), 0.25),
        ('幻域兽·柯瑞夏', 0.15, (2, 3), 0.25),
        ('幻域兽·阿玛尔蒂亚', 0.18, (3, 7), 0.2571),
        ('炎鬃霸主', 0.21, (4, 7), 0.33),
    ])
    def test_catch_hp_of_two_bars(self, name, whole, bars, ratio):
        # catch_hp is a share of the whole HP, the bar on screen is the last of two
        boss = WorldBoss.find(name)
        assert (boss.catch_hp / 10000, boss.hp_bars) == (whole, bars)
        assert boss_catch_hp_ratio(boss) == ratio
        assert ratio * bars[-1] / sum(bars) == pytest.approx(whole, abs=0.0001)

    def test_catch_hp_of_one_bar(self):
        bosses = [b for b in WorldBoss.instances.values() if is_boss_catchable(b)]
        assert sum(bool(b.hp_bars) for b in bosses) == 7
        assert all(boss_catch_hp_ratio(b) == b.catch_hp / 10000 for b in bosses if not b.hp_bars)

    def test_boss_cards_never_chromatic_1000091(self):
        chromatic = StarlinkCardKind.find(10)  # item=1000091 幻彩的星结卡
        assert chromatic.item == 1000091
        assert chromatic.fixed
        assert all(c.item != 1000091 and c.id != 10 for c in BOSS_CARDS)
        assert [c.id for c in BOSS_CARDS] == [4, 6, 5, 9]
        assert [c.item for c in BOSS_CARDS] == [1000004, 1000006, 1000005, 1000009]

    def test_boss_card_choice_prefers_purple_then_gold(self, tmp_path):
        from module.config.config_file import ConfigFile
        record = CardStockRecord(ConfigFile('apc', 'cards', folder=str(tmp_path)))
        record.set_card(1000091, 99)   # 幻彩: MUST NEVER BE CHOSEN
        record.set_card(1000004, 8)    # 闪耀紫
        record.set_card(1000006, 6)    # 卓然紫
        record.set_card(1000005, 7)    # 鎏光金
        record.set_card(1000009, 5)    # 无瑕金

        fam, kind = boss_card_choice(stock_record=record, reserve=5, card='boss')
        assert fam == 'purple' and kind.item == 1000004

        record.set_card(1000004, 5)
        fam, kind = boss_card_choice(stock_record=record, reserve=5, card='boss')
        assert fam == 'purple' and kind.item == 1000006

        record.set_card(1000006, 5)
        fam, kind = boss_card_choice(stock_record=record, reserve=5, card='boss')
        assert fam == 'gold' and kind.item == 1000005

        record.set_card(1000005, 4)
        record.set_card(1000009, 5)
        fam, kind = boss_card_choice(stock_record=record, reserve=5, card='boss')
        assert fam == '' and kind is None
        assert boss_card_families('boss', stock_record=record, reserve=5) == []

    def test_boss_card_choice_ignores_cheaper_only_partial_stock(self, tmp_path):
        from module.config.config_file import ConfigFile
        record = CardStockRecord(ConfigFile('partial', 'cards', folder=str(tmp_path)))
        # Truncated 5-slot viewport only recorded cheaper cards (no bag scan, no purple/gold keys)
        record.update_counts({1000001: 10, 1000002: 50, 1000003: 7}, full=False, now=100)
        assert record.known
        fam, kind = boss_card_choice(stock_record=record, reserve=5, card='boss')
        assert fam == 'purple' and kind is None
        assert boss_card_families('boss', stock_record=record, reserve=5) == ['purple', 'gold']
        assert boss_card_families(('purple', 'gold'), stock_record=record, reserve=5) == ['purple', 'gold']


class StubController(FieldCombat):
    def __init__(self, image_arr):
        from alasio.testing.screenshot_device import ScreenshotDevice
        super().__init__(
            config=Config('template', task='WorldFight'),
            device=ScreenshotDevice(image_arr),
        )
        self.device.stuck_record_clear = lambda: None
        self.inputs = []
        self._manual_locked = True
        self._control_held = False
        self._control_throttle_next = 0.0
        self.control_kits = False
        self.bars = [EnemyBar(500, 48, 300, 8)]

    def is_in_main(self):
        return True

    def is_hp_bar(self):
        return True

    def hp_ratio(self):
        return 0.9

    def is_combo(self):
        return False

    def is_skill_ready(self):
        return True

    def is_ultimate_ready(self):
        return True

    def is_kibo_ready(self):
        return True

    def team_side_hp(self):
        return [0.9, 0.9]

    def appear(self, button, interval=0):
        return False

    def combat_enemy_elements(self):
        return ()

    def control_tap(self, button, wait_ms=0):
        self.inputs.append(('tap', str(button)))

    def control_hold(self):
        self._control_held = True
        self.inputs.append(('hold',))

    def control_release(self):
        if self._control_held:
            self._control_held = False
            self.inputs.append(('release',))

    def _control_grab(self):
        pass

    def _control_ungrab(self):
        pass

    def _control_open_log(self):
        pass

    def field_switch(self, hp):
        return False


class TestThrottleController:
    def test_throttle_blocks_bursts_and_paces_taps(self, monkeypatch):
        from tasks.combat import controller as cc
        from tasks.combat.field import FIGHT_ATTACK
        now = [100.0]
        monkeypatch.setattr(cc.time, 'time', lambda: now[0])

        ctrl = StubController(collection_image('combat/field_elite.webp'))
        ctrl.control_reset(record_ocr=False)

        # Stage 2 throttle: first acquires lockon if unlocked, then spaced basic taps only (no ultimate/skill/kibo/swap)
        assert ctrl.control_step(ctrl.bars, throttle=True) == 'lockon'
        assert ctrl.control_step(ctrl.bars, throttle=True) == 'attack'
        atk = str(FIGHT_ATTACK)
        assert [('tap', 'FIGHT_LOCKON'), ('tap', atk)] == [i for i in ctrl.inputs if i[0] != 'release']
        assert not ctrl._control_held

        # Second step within THROTTLE_TAP_PAUSE does NOT attack again
        now[0] += THROTTLE_TAP_PAUSE * 0.5
        assert ctrl.control_step(ctrl.bars, throttle=True) == 'wait'
        assert sum(1 for i in ctrl.inputs if i == ('tap', atk)) == 1

        # After pause elapses, another gentle tap fires
        now[0] += THROTTLE_TAP_PAUSE
        assert ctrl.control_step(ctrl.bars, throttle=True) == 'attack'
        assert sum(1 for i in ctrl.inputs if i == ('tap', atk)) == 2

        # Emergency low HP swap STILL triggers under throttle
        ctrl.hp_ratio = lambda: 0.25
        ctrl.field_switch = lambda hp: ctrl.control_tap('TEAM_SIDE_TOP') or True
        assert ctrl.control_step(ctrl.bars, throttle=True) == 'switch'
        assert ctrl.inputs[-1] == ('tap', 'TEAM_SIDE_TOP')


class TestFieldCatchHpAndShinyGuard:
    def test_two_stage_weaken_stops_at_catch_hp(self, clock, monkeypatch):
        from tasks.combat import field as cf
        butterfly = WorldBoss.find('WorldBoss_1001004')
        catch_hp = boss_catch_hp_ratio(butterfly)
        hp_70 = make_boss_hp_frame(0.70)
        hp_50 = make_boss_hp_frame(0.50)   # Inside Stage 2: (0.30, 0.60]
        hp_27 = make_boss_hp_frame(0.27)   # <= catch_hp 0.30
        # Its name is read twice, 0.6 s apart, before the first strike. A look takes 0.2 s here: by the real clock, that
        # the fixture of this file leaves as it is, the second reading came on look 56
        monkeypatch.setattr(time, 'time', lambda: 1_800_000_000. + clock.now * 0.2)
        seq = [hp_70] * 8 + [hp_50] * 2 + [hp_27] * 3
        idx = [0]
        throttles = []

        def next_frame():
            im = seq[min(idx[0], len(seq) - 1)]
            idx[0] += 1
            return im

        monkeypatch.setattr(cf, 'boss_name_ocr', lambda im: '森彩灵蝶')
        main = field(clock, next_frame)
        orig_step = main.control_step

        def spy_step(bars, approach=False, throttle=False, no_burst=False):
            throttles.append(throttle)
            main.inputs.append(('step', throttle))
            return orig_step(bars, approach=approach, throttle=throttle, no_burst=no_burst)

        main.control_step = spy_step
        res = main.field_fight(timeout=30, provoke=True, catch_hp=catch_hp, boss=butterfly)
        assert res == 'catch_ready'
        assert False in throttles and True in throttles
        assert not main._control_held

    def test_no_hit_on_a_weakened_boss_before_its_bar_is_read(self, clock, monkeypatch):
        # The next fight after star-link mode did not open: its bar is hidden on the first looks and the combo still
        # counts. Below the mark one hit may kill it
        from tasks.combat import field as cf
        monkeypatch.setattr(time, 'time', lambda: 1_800_000_000. + clock.now * 0.2)
        monkeypatch.setattr(cf, 'boss_name_ocr', lambda im: '森彩灵蝶')
        hidden, looks = make_boss_hp_frame(0.27), [0]
        x1, y1, x2, y2 = BOSS_HP_BAR
        hidden[y1 - 30:y2 + 31, x1 - 40:x2 + 41] = 90
        assert cf.boss_bar(hidden) is None

        def next_frame():
            looks[0] += 1
            return hidden if looks[0] <= 25 else make_boss_hp_frame(0.27)

        main = field(clock, next_frame)
        main.is_combo = lambda: looks[0] <= 25
        res = main.field_fight(timeout=30, provoke=True, catch_hp=0.3, boss=WorldBoss.find('WorldBoss_1001004'))
        assert res == 'catch_ready' and looks[0] > 25
        assert not main.inputs

    @pytest.mark.parametrize('name', ['异色森彩灵蝶', '星彩森彩灵蝶', '珍迹森彩灵蝶'])
    def test_shiny_boss_aborts_with_zero_attacks(self, clock, tmp_path, monkeypatch, name):
        from tasks.combat import boss_catch as bc
        from tasks.combat import field as cf
        # Only where the frame goes: the templates of the fight are read from the real folder
        monkeypatch.setattr(bc, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(cf, 'boss_name_ocr', lambda im: name)

        main = field(clock, frame('combat/field_elite'))
        main.control_attack = 'hold'
        main.control_hold()
        butterfly = WorldBoss.find('WorldBoss_1001004')
        seen_cb = []
        warnings = []
        orig_warn = cf.logger.warning

        def spy_warn(msg, *args, **kwargs):
            warnings.append(str(msg))
            orig_warn(msg, *args, **kwargs)

        monkeypatch.setattr(cf.logger, 'warning', spy_warn)
        res = main.field_fight(
            timeout=30,
            provoke=True,
            catch_hp=0.15,
            boss=butterfly,
            shiny_action='abort',
            on_shiny=lambda n, p: seen_cb.append((n, p)),
        )

        assert res == 'shiny'
        assert any(f'发现异色/特殊头目 {name}' in w for w in warnings)
        assert not main._control_held
        # Zero offensive attacks/taps/skills made; only release + retreat
        assert ('release-attack',) in main.inputs
        assert all(it[0] in ('release-attack', 'hold') for it in main.inputs[main.inputs.index(('release-attack',)):])
        assert all(it[0] != 'attack' for it in main.inputs)
        assert len(seen_cb) == 1 and seen_cb[0][0] == name and os.path.exists(seen_cb[0][1])

    def test_shiny_boss_starlink_only_mode(self, clock, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        from tasks.combat import field as cf
        # Only where the frame goes: the templates of the fight are read from the real folder
        monkeypatch.setattr(bc, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(cf, 'boss_name_ocr', lambda im: '异色森彩灵蝶')

        main = field(clock, frame('combat/field_elite'))
        butterfly = WorldBoss.find('WorldBoss_1001004')
        res = main.field_fight(
            timeout=30,
            provoke=True,
            catch_hp=0.15,
            boss=butterfly,
            shiny_action='starlink_only',
        )
        assert res == 'shiny_starlink'
        assert all(it[0] != 'attack' for it in main.inputs)

    def test_shiny_boss_catch_mode_fights_with_catch_hp(self, clock, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        from tasks.combat import field as cf
        monkeypatch.setattr(bc, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(cf, 'boss_name_ocr', lambda im: '异色森彩灵蝶')

        main = field(clock, frame('combat/field_elite'))
        butterfly = WorldBoss.find('WorldBoss_1001004')
        seen_cb = []
        res = main.field_fight(
            timeout=8,
            provoke=True,
            catch_hp=0.15,
            boss=butterfly,
            shiny_action='catch',
            on_shiny=lambda name, path: seen_cb.append((name, path)),
        )
        assert res in ('timeout', 'catch_ready')
        assert any(kind == 'attack' for kind, *_ in main.inputs)
        assert len(seen_cb) == 1 and seen_cb[0][0] == '异色森彩灵蝶' and os.path.exists(seen_cb[0][1])

    def test_shiny_boss_catch_mode_without_catch_hp_still_aborts(self, clock, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        from tasks.combat import field as cf
        monkeypatch.setattr(bc, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(cf, 'boss_name_ocr', lambda im: '异色森彩灵蝶')

        main = field(clock, frame('combat/field_elite'))
        butterfly = WorldBoss.find('WorldBoss_1001004')
        res = main.field_fight(timeout=30, provoke=True, boss=butterfly, shiny_action='catch')
        assert res == 'shiny'
        assert all(it[0] != 'attack' for it in main.inputs)

    @pytest.mark.parametrize('name, action, result', [
        ('异色森彩灵蝶', 'special', 'shiny_special'), ('星彩森彩灵蝶', 'special', 'shiny_special'),
        # Another special kibo than the one the task went to, a kind that is left alone, the word misread
        ('星彩蓝羽西格尼', 'special', 'shiny'), ('珍迹森彩灵蝶', 'special', 'shiny'),
        ('是彩森彩灵蝶', 'special', 'shiny'),
        ('星彩蓝羽西格尼', 'catch', 'shiny'), ('珍迹森彩灵蝶', 'catch', 'shiny')])
    def test_only_the_boss_itself_is_caught_on_purpose(self, clock, tmp_path, monkeypatch, name, action, result):
        from tasks.combat import boss_catch as bc
        from tasks.combat import field as cf
        monkeypatch.setattr(bc, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(cf, 'boss_name_ocr', lambda im: name)
        main, told = field(clock, frame('combat/field_elite')), []
        res = main.field_fight(timeout=30, provoke=True, catch_hp=0.3, boss=WorldBoss.find('WorldBoss_1001004'),
                               shiny_action=action, on_shiny=lambda *args: told.append(args))
        assert res == result and all(it[0] != 'attack' for it in main.inputs)
        # The special run tells the player itself
        assert bool(told) == (result == 'shiny')
        if result == 'shiny_special':
            assert main._field_boss_names[-1] == name

    def test_another_special_one_joins_the_fight(self, clock, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        from tasks.combat.boss_name import BossNames
        monkeypatch.setattr(bc, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        main, looks = field(clock, frame('combat/field_elite')), []

        def look(names, *args):
            looks.append(len(main.inputs))
            return '异色森彩灵蝶' if len(looks) < 30 else '星彩蓝羽西格尼'

        monkeypatch.setattr(BossNames, 'look', look)
        res = main.field_fight(timeout=60, provoke=True, catch_hp=0.15, boss=WorldBoss.find('WorldBoss_1001004'),
                               shiny_action='catch')
        assert res == 'shiny' and len(looks) == 30
        assert any(it[0] == 'attack' for it in main.inputs)
        assert all(it[0] != 'attack' for it in main.inputs[looks[-1]:])


class StubBossCatch(BossCatchMixin):
    def __init__(self, tmp_path, fight_results, catch_runs):
        self.config = Config('template', task='WorldFight')
        self.stock = CardStockRecord(ConfigFile_at(tmp_path))
        self.stock.set_card(1000004, 12)  # 闪耀紫
        self.fight_results = list(fight_results)
        self.catch_runs = list(catch_runs)
        self.device = type('D', (), {'image': make_boss_hp_frame(0.14)})()
        self.fight_calls = 0
        self.catch_calls = 0
        self.combat_enemies = ()
        self.throws_log = []
        self.caught_kibo = None
        self.released = 0
        self.retreated = 0
        # If the bar of the boss was shown, by fight
        self.met = []
        self.unread = []
        self.fight_hps = []
        self.shiny_actions = []
        self.aim_zero_why = 'hp'

    def field_boss_met(self, boss):
        return self.met.pop(0) if self.met else True

    def kibo_card_stock(self):
        return self.stock

    def _notify_shiny_boss(self, *args, **kwargs):
        pass

    def kibo_follower_away(self):
        pass

    def field_must_leave(self, groups=(), boss=None):
        return False

    def field_fight(self, **kwargs):
        self.fight_calls += 1
        self.fight_catch_hp = kwargs['catch_hp']
        self.fight_hps.append(kwargs['catch_hp'])
        self.shiny_actions.append(kwargs.get('shiny_action'))
        return self.fight_results.pop(0)

    def catch(self, card='boss', reserve=5, throws=5, boss=True, stop_on_escape=True, keep_room=True, unread=1,
              shut_step=True):
        self.catch_calls += 1
        self.keep_room = keep_room
        self.unread.append(unread)
        res, log, kibo, post_img = self.catch_runs.pop(0)
        self.throws_log = list(log)
        self.caught_kibo = kibo
        # Several: what star-link showed, frame by frame
        for image in post_img if isinstance(post_img, list) else [post_img]:
            if image is not None:
                self.device.image = image
                self.starlink_look()
        return res

    def control_release(self):
        self.released += 1

    def field_retreat(self):
        self.retreated += 1


def ConfigFile_at(tmp_path):
    from module.config.config_file import ConfigFile
    return ConfigFile('apc', 'cards', folder=str(tmp_path))


class TestBossWeakenAndCatch:
    def test_escape_while_hp_above_reweakens_then_catches(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')

        butterfly = WorldBoss.find('WorldBoss_1001004')
        hp_high = make_boss_hp_frame(0.42)  # > 0.30, its catch HP
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready', 'catch_ready'],
            catch_runs=[
                ('escaped', [{'result': 'hit_failed'}], None, hp_high),
                ('caught', [{'result': 'caught'}], KiboSpecies.find(500185), None),
            ],
        )
        out = stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out.status == 'caught'
        assert out.throws == 2 and out.cards_spent == 2
        assert out.caught_kibo == KiboSpecies.find(500185)
        assert stub.fight_calls == 2 and stub.catch_calls == 2
        assert stub.fight_catch_hp == 0.30

    @pytest.mark.parametrize('first, cost', [
        (0.27, '森彩灵蝶: 2 cards, first at HP 26.9% (mark 30.0%)'),
        (None, '森彩灵蝶: 2 cards, first at HP unread (mark 30.0%)'),
    ])
    def test_cards_of_a_catch_are_logged(self, tmp_path, monkeypatch, first, cost):
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')
        attrs = {}
        monkeypatch.setattr(bc.logger, 'attr', lambda name, text: attrs.update({name: text}))
        # The card that missed came back, it is not the first one spent; the HP is lower at the second one
        first = np.zeros((720, 1280, 3), np.uint8) if first is None else make_boss_hp_frame(first)
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'] * 3,
            catch_runs=[
                ('escaped', [{'result': 'miss_refunded'}], None, make_boss_hp_frame(0.29)),
                ('escaped', [{'result': 'hit_failed'}], None, make_boss_hp_frame(0.20)),
                ('caught', [{'result': 'caught'}], KiboSpecies.find(500185), None),
            ],
        )
        looks = iter([make_boss_hp_frame(0.29), first, make_boss_hp_frame(0.20)])
        stub.boss_lock_camera = lambda: setattr(stub.device, 'image', next(looks))
        out = stub.boss_weaken_and_catch(WorldBoss.find('森彩灵蝶'), card='boss', reserve=5, max_throws=5)
        assert out.status == 'caught' and out.cards_spent == 2
        assert attrs['BossCatchCost'] == cost

    @pytest.mark.parametrize('result, row, notice, name, count', [
        # Written by catch() itself
        ('caught', {'result': 'caught', 'panel': 2, 'rate': 60}, False, 500185, None),
        # Caught, but no name was read
        ('caught', {'result': 'caught', 'panel': 4, 'rate': 60}, False, None, 2),
        # The notice came after catch() was over: with its name the number of the lock panel counts
        ('missed', {'result': 'unknown', 'panel': 4, 'rate': 60}, '森彩灵蝶', None, 5),
        # Without, it may be the number of the kibo beside the boss: one more
        ('missed', {'result': 'unknown', 'panel': 4, 'rate': 60}, True, None, 2),
        # Gone after a card that cannot fail
        ('escaped', {'result': 'hit_failed', 'panel': 4, 'rate': 99.5}, False, None, 2),
    ])
    def test_every_catch_is_in_the_record_once(self, tmp_path, monkeypatch, result, row, notice, name, count):
        from module.config.config_file import ConfigFile
        from tasks.combat import boss_catch as bc
        from tasks.kibo.catch import KiboCatchUI
        from tasks.kibo.catch_record import KiboCatchRecord
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')
        monkeypatch.setattr(bc, 'HP_BAR_WAIT', 0)
        writes = []

        class Recorded(StubBossCatch):
            caught_times, caught_count = 1, None
            _throws_with, _is_one_species = KiboCatchUI._throws_with, KiboCatchUI._is_one_species
            _catches_close, _hit_close = KiboCatchUI._catches_close, staticmethod(KiboCatchUI._hit_close)

            def _catch_record_add(self, panel=True):
                writes.append(self.caught_kibo.id)
                KiboCatchUI._catch_record_add(self, panel=panel)

            def kibo_catch_record(self):
                return record

            def kibo_codex_add(self, species):
                pass

            def handle_catch_notice(self):
                if isinstance(notice, str):
                    self.caught_kibo = KiboSpecies.find(notice)
                return bool(notice)

        record = KiboCatchRecord(ConfigFile('apc', 'kibo_catch', folder=str(tmp_path)))
        record.set(500185, 1)
        gone = np.zeros((720, 1280, 3), np.uint8)
        stub = Recorded(tmp_path, ['catch_ready'], [
            (result, [row], KiboSpecies.find(name) if name else None, gone)])
        stub.device.screenshot = lambda: gone
        out = stub.boss_weaken_and_catch(WorldBoss.find('森彩灵蝶'))
        assert out.status == 'caught' and out.caught_kibo == KiboSpecies.find(500185)
        assert writes == ([] if count is None else [500185])
        assert record.count(500185) == (count or 1)

    def test_no_card_no_cost(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        attrs = {}
        monkeypatch.setattr(bc.logger, 'attr', lambda name, text: attrs.update({name: text}))
        stub = StubBossCatch(tmp_path, fight_results=['win'], catch_runs=[])
        assert stub.boss_weaken_and_catch(WorldBoss.find('森彩灵蝶')).status == 'died'
        assert 'BossCatchCost' not in attrs

    def test_win_over_something_else(self, tmp_path):
        # Live 12-21: 怯影之翼 was not there, a small kibo of the camp was beaten and counted as it
        boss = WorldBoss.find('怯影之翼')
        stub = StubBossCatch(tmp_path, fight_results=['win'], catch_runs=[])
        stub.met = [False]
        assert stub.boss_weaken_and_catch(boss).status == 'none'
        # Its bar was shown in the first fight, star-link lost sight of it, then it died
        stub = StubBossCatch(tmp_path, fight_results=['catch_ready', 'win'], catch_runs=[('none', [], None, None)])
        stub.met = [True, False]
        assert stub.boss_weaken_and_catch(boss).status == 'died'

    @pytest.mark.parametrize('ratios, status', [
        # Live 12-21 10:12, 12-20 06:31: burnt down while the cards were out, then there was nothing to fight
        ((0.061, 0.022, 0.027, 0.), 'died'),
        ((0.041, 0.027, 0.017), 'died'),
        # Gone with HP left: it went back to its spot, or flew out of sight
        ((0.124, 0.124), 'missed'),
        ((0.041, 0.039), 'missed'),
        # Full again
        ((0.02, 1.), 'missed'),
        # Its bar was never seen in star-link, the fight before ended at 14 %
        ((), 'missed'),
    ])
    def test_died_in_star_link(self, tmp_path, ratios, status):
        gone = np.zeros((720, 1280, 3), np.uint8)
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready', 'none'],
            catch_runs=[('none', [], None, [make_boss_hp_frame(ratio) for ratio in ratios] + [gone] * 3)],
        )
        out = stub.boss_weaken_and_catch(WorldBoss.find('森彩灵蝶'))
        assert out.status == status and out.cards_spent == 0
        assert stub.fight_calls == 2 and not stub._boss_watched

    def test_died_before_star_link_opened(self, tmp_path):
        # Live 12-20 06:39: the fight ended at 7.3 %, the bar went out within two seconds
        gone = np.zeros((720, 1280, 3), np.uint8)
        stub = StubBossCatch(tmp_path, ['catch_ready', 'none'], [('none', [], None, gone)])
        stub.device.image = make_boss_hp_frame(0.02)
        assert stub.boss_weaken_and_catch(WorldBoss.find('森彩灵蝶')).status == 'died'

    @pytest.mark.parametrize('ratio, status', [(0.124, 'missed'), (0.06, 'missed'), (0.01, 'died')])
    def test_gone_after_a_miss(self, tmp_path, ratio, status):
        # Live 12-21 06:23 and 08:01 it lived, its bar was out of sight for a moment
        stub = StubBossCatch(tmp_path, ['catch_ready'], [
            ('missed', [{'result': 'unknown'}], None, [make_boss_hp_frame(ratio), np.zeros((720, 1280, 3), np.uint8)])])
        assert stub.boss_weaken_and_catch(WorldBoss.find('森彩灵蝶')).status == status

    def shut(self, tmp_path, monkeypatch, runs, hp=.9, met=True, seconds=20, **kwargs):
        """A boss at 27 % where star-link mode does not open, each try takes `seconds`"""
        now = [1000.]
        monkeypatch.setattr('time.perf_counter', lambda: now[0])
        stub = StubBossCatch(tmp_path, ['catch_ready'] * 9, runs)
        stub.steps, catch, stub.met = [], stub.catch, [met] * 9

        def tried(shut_step=True, **kw):
            stub.steps.append(shut_step)
            now[0] += seconds
            return catch(**kw)
        stub.catch, stub.is_hp_bar, stub.hp_ratio = tried, lambda: hp is not None, lambda: hp
        return stub, stub.boss_weaken_and_catch(WorldBoss.find('羊面悍狼'), **kwargs)

    REFUSED = ('refused', [], None, None)

    def test_star_link_shut_is_no_end(self, tmp_path, monkeypatch):
        # Live 12-28 09:53: refused once at 27 %, and the boss was left with 153 cards in hand
        caught = ('caught', [{'result': 'caught'}], KiboSpecies.find('羊面悍狼'), None)
        stub, out = self.shut(tmp_path, monkeypatch, [self.REFUSED] * 3 + [caught])
        assert out.status == 'caught' and stub.fight_calls == 4 and stub.steps == [True] * 4
        # The same mark each time: the fight ends at once while its HP is below, and hits again if it healed
        assert len(set(stub.fight_hps)) == 1

    @pytest.mark.parametrize('hp, met, tries', [(.9, True, 4), (None, True, 4), (.25, True, 1), (.9, False, 1)])
    def test_not_for_ever(self, tmp_path, monkeypatch, hp, met, tries):
        # 60 s from the first refusal, not with low HP, and only at a boss that was there
        stub, out = self.shut(tmp_path, monkeypatch, [self.REFUSED] * 9, hp=hp, met=met, seconds=20.1)
        assert out.status == 'refused' and stub.catch_calls == tries and out.cards_spent == 0

    def test_a_special_one_keeps_its_rules(self, tmp_path, monkeypatch):
        def special(stub):
            fight = stub.field_fight

            def field_fight(**kwargs):
                kwargs['on_shiny']('异色羊面悍狼', 'shot')
                return fight(**kwargs) and 'shiny_starlink'
            stub.field_fight = field_fight
        init = StubBossCatch.__init__
        monkeypatch.setattr(StubBossCatch, '__init__', lambda stub, *args: init(stub, *args) or special(stub))
        stub, out = self.shut(tmp_path, monkeypatch, [self.REFUSED] * 9, shiny_action='starlink_only')
        assert out.status == 'refused' and stub.catch_calls == 1 and stub.steps == [False]

    def test_a_beaten_team_is_no_win(self, tmp_path):
        # Live 12-12 13:51: the team fell in star-link, she stood up elsewhere and saw nothing to fight, the boss lived
        class Team:
            def handle_world_revive(self, interval=3):
                return True

        class Beaten(StubBossCatch, Team):
            def catch(self, **kwargs):
                result = super().catch(**kwargs)
                assert self._boss_last_hp < 0.03
                assert self.handle_world_revive()
                # The bar shows for one more frame
                self.starlink_look()
                return result

        stub = Beaten(tmp_path, ['catch_ready', 'none'], [('none', [], None, make_boss_hp_frame(0.02))])
        assert stub.boss_weaken_and_catch(WorldBoss.find('森彩灵蝶')).status == 'missed'

    def test_escape_while_hp_below_catch_hp_skips_reweaken(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')

        butterfly = WorldBoss.find('WorldBoss_1001004')
        hp_low = make_boss_hp_frame(0.27)  # <= 0.30, its catch HP
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'],
            catch_runs=[
                ('escaped', [{'result': 'hit_failed'}], None, hp_low),
                ('caught', [{'result': 'caught'}], KiboSpecies.find(500185), None),
            ],
        )
        out = stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out.status == 'caught'
        assert stub.fight_calls == 1 and stub.catch_calls == 2

    def test_escapes_without_counted_throws_are_bounded(self, tmp_path, monkeypatch):
        # JP live 12-20: star-link opened and left again at a boss under its catch HP until GameTooManyClickError
        from tasks.combat import boss_catch as bc
        from tasks.combat.boss_catch import MAX_BOSS_REALIGNS
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')
        butterfly = WorldBoss.find('WorldBoss_1001004')
        hp_low = make_boss_hp_frame(0.12)
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'],
            catch_runs=[('escaped', [{'result': 'miss_refunded'}], None, hp_low)] * 30,
        )
        out = stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out.status == 'escaped'
        assert stub.catch_calls <= 5 + MAX_BOSS_REALIGNS + 2

    def test_a_special_boss_can_be_weakened_and_caught(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'env', SimpleNamespace(PROJECT_ROOT=tmp_path))
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '异色森彩灵蝶')
        butterfly = WorldBoss.find('WorldBoss_1001004')
        hp_high = make_boss_hp_frame(0.42)
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready', 'catch_ready'],
            catch_runs=[
                ('escaped', [{'result': 'hit_failed'}], None, hp_high),
                ('caught', [{'result': 'caught'}], butterfly.pet_keyword, None),
            ],
        )
        out = stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5, shiny_action='catch')
        assert out.status == 'caught' and out.shiny_name == '异色森彩灵蝶'
        assert stub.shiny_actions == ['catch', 'catch']
        assert stub.fight_calls == 2 and stub.catch_calls == 2 and stub.retreated == 0

    def test_a_rate_of_nothing_is_weakened_on(self, tmp_path):
        # 「0% 血量过高」 at a boss: no card, hit on to a lower HP than its mark, and that ends
        from tasks.combat.boss_catch import MAX_BOSS_REALIGNS, ZERO_WEAKEN, boss_catch_hp_ratio
        butterfly = WorldBoss.find('WorldBoss_1001004')
        mark = boss_catch_hp_ratio(butterfly)
        zero = 'zero_rate', [], None, None
        stub = StubBossCatch(tmp_path, ['catch_ready'] * 2, [
            zero, ('caught', [{'result': 'caught', 'rate': 40.}], butterfly.pet_keyword, None)])
        out = stub.boss_weaken_and_catch(butterfly)
        assert out.status == 'caught' and out.cards_spent == 1
        assert stub.fight_hps == pytest.approx([mark, mark * ZERO_WEAKEN], abs=1e-3)
        stub = StubBossCatch(tmp_path, ['catch_ready'] * 9, [zero] * 9)
        assert stub.boss_weaken_and_catch(butterfly).status == 'missed'
        assert stub.catch_calls == stub.fight_calls == MAX_BOSS_REALIGNS + 1
        # Its level is too high: no HP changes that
        stub = StubBossCatch(tmp_path, ['catch_ready'] * 9, [zero] * 9)
        stub.aim_zero_why = 'level'
        assert stub.boss_weaken_and_catch(butterfly).status == 'missed' and stub.fight_calls == 1

    def test_a_special_boss_at_a_rate_of_nothing(self, tmp_path, monkeypatch):
        from module import notify
        told = []
        notify.reset_shiny_notify_cache()
        stub, gone = StubBossCatch(tmp_path, ['shiny_starlink'], [('zero_rate', [], None, None)]), []
        monkeypatch.setattr(notify, 'send', lambda config, event, title, lines: (
            gone.append(stub.retreated), told.append((title, *lines))))
        stub.minimap = SimpleNamespace(plane=100000, position=(10., 20.))
        stub.aim_zero_why = 'hp'
        out = stub.boss_weaken_and_catch(WorldBoss.find('WorldBoss_1001004'), shiny_action='starlink_only')
        # Left where it is: not hit, no card
        assert out.status == 'shiny' and not out.throws and stub.fight_calls == stub.retreated == 1
        # Away from it before the message, that can take seconds
        assert gone == [1]
        assert len(told) == 1 and '血量过高' in ''.join(told[0]) and '没有扔卡' in ''.join(told[0])

    @pytest.mark.parametrize('result, ended, status', [
        ('caught', 'caught', 'caught'), ('gone', 'gone', 'none'), ('left', 'no_card', 'no_boss_cards'),
        ('left', 'box_full', 'box_full'), ('left', 'hard', 'shiny'),
        ('left', 'unsure', 'shiny'), ('left', '', 'shiny')])
    def test_a_special_boss_goes_to_the_special_run(self, tmp_path, result, ended, status):
        boss, runs = WorldBoss.find('蓝羽西格尼'), []
        stub = StubBossCatch(tmp_path, ['shiny_special'], [])
        stub.minimap, stub.map_camera = SimpleNamespace(plane=boss.plane_id, position=(1., 2.)), None
        stub._field_boss_names = ['星彩蓝羽西格尼']

        def react(run):
            assert stub.retreated == 1
            stub._special_ended = ended
            return run(SimpleNamespace(special_boss=lambda sight, name: runs.append((sight.position, name)) or result))

        stub._special_react = react
        out = stub.boss_weaken_and_catch(boss, shiny_action='catch')
        assert (out.status, out.told, out.shiny_name) == (status, True, '星彩蓝羽西格尼')
        assert runs == [(tuple(boss.position), '星彩蓝羽西格尼')] and stub.shiny_actions == ['special']
        assert not stub.catch_calls and stub.fight_calls == 1

    @pytest.mark.parametrize('name, action, passed', [
        ('蓝羽西格尼', 'abort', 'abort'), ('蓝羽西格尼', 'starlink_only', 'starlink_only'),
        # The mark is on the last of its bars
        ('怯影之翼', 'catch', 'catch')])
    def test_other_choices_stay(self, tmp_path, name, action, passed):
        stub = StubBossCatch(tmp_path, ['shiny'], [])
        assert stub.boss_weaken_and_catch(WorldBoss.find(name), shiny_action=action).status == 'shiny'
        assert stub.shiny_actions == [passed]

    def test_one_card_at_an_unread_rate(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')
        low = make_boss_hp_frame(0.12)
        stub = StubBossCatch(tmp_path, ['catch_ready'], [
            ('escaped', [{'result': 'hit_failed', 'rate': 0.}], None, low),
            ('escaped', [{'result': 'hit_failed', 'rate': 30.}], None, low),
            ('no_card', [], None, None)])
        assert stub.boss_weaken_and_catch(WorldBoss.find('WorldBoss_1001004')).status == 'no_boss_cards'
        assert stub.unread == [1, 0, 0]

    def test_too_many_cards_lost_today(self, tmp_path, lost_cards_file):
        LostCards(lost_cards_file).add(lost_row())
        stub = StubBossCatch(tmp_path, [], [])
        assert stub.boss_weaken_and_catch(WorldBoss.find('WorldBoss_1001004')).status == 'no_boss_cards'
        assert not stub.fight_calls

    def test_missed_does_not_loop_forever(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')
        butterfly = WorldBoss.find('WorldBoss_1001004')
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'],
            catch_runs=[('missed', [{'result': 'miss_refunded'}], None, None)] * 5,
        )
        out = stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=3)
        assert out.status == 'missed'
        # 1 initial throw + MAX_BOSS_REALIGNS (3) retries, then stops cleanly
        assert stub.catch_calls == 4

    def test_missed_knockback_rechecks_hp_and_reweakens_or_recatches(self, tmp_path, monkeypatch):
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')
        butterfly = WorldBoss.find('WorldBoss_1001004')

        # Knocked out of Star-link while boss healed above catch_hp -> re-weaken then catch
        hp_high = make_boss_hp_frame(0.44)
        stub1 = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready', 'catch_ready'],
            catch_runs=[
                ('missed', [{'result': 'unknown'}], None, hp_high),
                ('caught', [{'result': 'caught'}], KiboSpecies.find(500185), None),
            ],
        )
        out1 = stub1.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out1.status == 'caught'
        assert stub1.fight_calls == 2 and stub1.catch_calls == 2

        # Knocked out of Star-link while boss still <= catch_hp -> re-enter Star-link without re-weakening
        hp_low = make_boss_hp_frame(0.11)
        stub2 = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'],
            catch_runs=[
                ('missed', [{'result': 'unknown'}], None, hp_low),
                ('caught', [{'result': 'caught'}], KiboSpecies.find(500185), None),
            ],
        )
        out2 = stub2.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out2.status == 'caught'
        assert stub2.fight_calls == 1 and stub2.catch_calls == 2

        # Knocked out and boss HP bar gone -> returns 'missed' (not false 'died')
        stub3 = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'],
            catch_runs=[('missed', [{'result': 'unknown'}], None, np.zeros((720, 1280, 3), dtype=np.uint8))],
        )
        out3 = stub3.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out3.status == 'missed'
        assert stub3.catch_calls == 1

    def test_unreadable_bar_is_not_hit_again(self, tmp_path, monkeypatch):
        # Back from star-link the bar is there, a flash hides how long it is: cards again, no fight, and it is not dead
        from tasks.combat import boss_catch as bc
        monkeypatch.setattr(bc, 'boss_name_ocr', lambda im: '森彩灵蝶')
        monkeypatch.setattr(bc, 'boss_bar', lambda im: bc.BossBar(None, 1))
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'],
            catch_runs=[
                ('escaped', [{'result': 'hit_failed'}], None, None),
                ('caught', [{'result': 'caught'}], KiboSpecies.find(500185), None),
            ],
        )
        out = stub.boss_weaken_and_catch(WorldBoss.find('WorldBoss_1001004'), card='boss', reserve=5, max_throws=5)
        assert out.status == 'caught'
        assert stub.fight_calls == 1 and stub.catch_calls == 2

    def test_flying_boss_allows_three_realigns_on_none(self, tmp_path):
        butterfly = WorldBoss.find('WorldBoss_1001004')
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'] * 4,
            catch_runs=[
                ('none', [], None, None),
                ('none', [], None, None),
                ('none', [], None, None),
                ('caught', [{'result': 'caught'}], KiboSpecies.find(500185), None),
            ],
        )
        out = stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out.status == 'caught'
        assert stub.fight_calls == 4 and stub.catch_calls == 4

        # 4th 'none' exceeds MAX_BOSS_REALIGNS=3. It was there (live 12-25 15:46 环影猴 at 27.2 %, noted as not seen)
        stub_fail = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'] * 5,
            catch_runs=[('none', [], None, None)] * 5,
        )
        out_fail = stub_fail.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out_fail.status == 'missed' and out_fail.cards_spent == 0
        assert stub_fail.fight_calls == 4 and stub_fail.catch_calls == 4

        # Its bar was never seen, neither in the fights nor in star-link: something else was fought
        stub_fail = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'] * 5,
            catch_runs=[('none', [], None, None)] * 5,
        )
        stub_fail.met = [False] * 5
        assert stub_fail.boss_weaken_and_catch(butterfly, card='boss', max_throws=5).status == 'none'

    def test_box_full_aborts_boss_catch_cleanly(self, tmp_path):
        butterfly = WorldBoss.find('WorldBoss_1001004')
        stub = StubBossCatch(
            tmp_path,
            fight_results=['catch_ready'],
            catch_runs=[('box_full', [], None, None)],
        )
        out = stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert out.status == 'box_full'
        assert stub.fight_calls == 1 and stub.catch_calls == 1 and stub.retreated == 0

    @pytest.mark.parametrize('fight, keep_room', [('catch_ready', True), ('shiny_starlink', False)])
    def test_the_kept_places_are_for_a_special_boss(self, tmp_path, fight, keep_room):
        butterfly = WorldBoss.find('WorldBoss_1001004')
        stub = StubBossCatch(tmp_path, fight_results=[fight], catch_runs=[('box_full', [], None, None)])
        stub.boss_weaken_and_catch(butterfly, card='boss', reserve=5, max_throws=5)
        assert stub.keep_room is keep_room

    def test_uncatchable_and_no_cards(self, tmp_path):
        bird = WorldBoss.find('WorldBoss_1001001')
        butterfly = WorldBoss.find('WorldBoss_1001004')
        stub = StubBossCatch(tmp_path, [], [])
        assert stub.boss_weaken_and_catch(bird).status == 'uncatchable'

        stub.stock.set_card(1000004, 5)  # right at reserve=5
        assert stub.boss_weaken_and_catch(butterfly, reserve=5).status == 'no_boss_cards'

    def test_world_fight_no_cards_calls_home_produce(self, monkeypatch):
        wf = WorldFight(config=Config('template', task='WorldFight'),
                        device=type('D', (), {'image': np.zeros((720, 1280, 3), dtype=np.uint8)})())
        wf.config.WorldFight.CatchBoss = True
        calls = []
        monkeypatch.setattr(wf.config, 'task_call', lambda name, force_call=False: calls.append(name))
        monkeypatch.setattr(wf.config, 'cross_get', lambda *a, **kw: True)
        monkeypatch.setattr(wf, 'world_fight_team_ok', lambda: True)
        monkeypatch.setattr(wf, '_world_fight_follower_away', lambda: None)
        monkeypatch.setattr(wf, 'boss_weaken_and_catch', lambda *a, **kw: type('O', (), {'status': 'no_boss_cards'})())

        butterfly = WorldBoss.find('WorldBoss_1001004')
        stop = RouteStop(
            position=butterfly.position,
            kind='boss',
            target=RouteTarget(
                position=butterfly.position,
                kind='boss',
                object_id=0,
                spawner=0,
                plane=butterfly.plane_id,
                ref=butterfly.enemy_group,
            ),
        )
        with pytest.raises(WorldFightOver, match='no_boss_cards'):
            wf.world_fight_stop(stop)
        assert wf.world_fight_no_cards
        assert calls == ['HomeProduce']


    def test_world_fight_after_too_many_lost_cards(self, monkeypatch, lost_cards_file):
        # The elite is beaten all the same, and no card is missing
        LostCards(lost_cards_file).add(lost_row())
        wf = WorldFight(config=Config('template', task='WorldFight'),
                        device=type('D', (), {'image': np.zeros((720, 1280, 3), dtype=np.uint8)})())
        wf.config.WorldFight.CatchBoss = True
        fights = []
        monkeypatch.setattr(wf.config, 'task_call', lambda *args, **kwargs: pytest.fail('no card is missing'))
        monkeypatch.setattr(wf, 'world_fight_team_ok', lambda: True)
        monkeypatch.setattr(wf, 'boss_weaken_and_catch', lambda *args, **kwargs: pytest.fail('no card today'))
        monkeypatch.setattr(wf, 'field_fight', lambda **kwargs: fights.append(1) or 'none')
        monkeypatch.setattr(wf, 'field_boss_result', lambda result, boss: 'timeout')
        butterfly = WorldBoss.find('WorldBoss_1001004')
        target = RouteTarget(position=butterfly.position, kind='boss', object_id=0, spawner=0, plane=butterfly.plane_id,
                             ref=butterfly.enemy_group)
        wf.world_fight_stop(RouteStop(position=butterfly.position, kind='boss', target=target))
        assert fights == [1]


class TestBarInStarlink:
    """The bar of a boss is looked at on every frame of the real star-link loops"""

    @pytest.mark.parametrize('watched', [True, False])
    def test_catch(self, watched):
        from tasks.kibo.kibo import KiboCatch
        from tests.kibo.test_knocked_out import Hud, Screen

        bars = [make_boss_hp_frame(0.07), make_boss_hp_frame(0.05), make_boss_hp_frame(0.02)]

        class Burning(Screen):
            def screenshot(self):
                super().screenshot()
                if self.left:
                    self.image = bars.pop(0) if bars else np.zeros((720, 1280, 3), np.uint8)
                return self.image

        class Player(Hud, KiboCatch):
            def __init__(self):
                self.hud_init(8)
                self.device = Burning(8)
                self.config = None

        main = Player()
        main._boss_watched = watched
        assert main.catch(card='blue', boss=True) == 'none'
        assert main._boss_last_hp == (pytest.approx(0.02, abs=0.005) if watched else None)

    @pytest.mark.parametrize('name', ['WorldFight', 'WorldCollectibles', 'KiboCatch'])
    def test_every_task_that_catches_bosses(self, name):
        from tasks.explore.collectibles import WorldCollectibles
        from tasks.kibo.kibo import KiboCatch
        cls = {'WorldFight': WorldFight, 'WorldCollectibles': WorldCollectibles, 'KiboCatch': KiboCatch}[name]
        assert cls.starlink_look is BossCatchMixin.starlink_look
        assert cls.handle_world_revive is BossCatchMixin.handle_world_revive
