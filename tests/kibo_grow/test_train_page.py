import json
import re
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from alasio.base.image.imfile import image_load
from alasio.testing.screenshot import image

from assets.base.popup.asset import POPUP_CONFIRM
from assets.grow.kibo.asset import FEED_CHECK
from assets.kibo.box.asset import RELEASE_PAGE_CHECK
from assets.kibo_grow.asset import ITEM_TIP, PARTNER_CHECK, TRAIN_HELP
from module.base.lang import set_game_lang
from module.config.config import Config
from module.config.config_file import ConfigFile
from tasks.kibo import box_record
from tasks.kibo.box_record import BoxKibo, BoxRecord
from tasks.kibo.keywords import KiboSpecies
from tasks.kibo.shiny import ShinyRecord
from tasks.kibo_grow import grow, train, train_page
from tasks.kibo_grow.grow import KiboGrow
from tasks.kibo_grow.plan import GrowLog
from tasks.kibo_grow.train import TRAIN_LANGS, training_open
from tasks.kibo_grow.train_page import SUPPLY_NAME
from tasks.kibo_planner import model
from tasks.kibo_planner.model import KiboGoal, KiboPlan, kibo_plan_save
from tests.sim import SimDevice

ROOT = Path(__file__).parents[2]
BUG = KiboSpecies.find('小浮蝶')
# The partner of the frames: 4864, without a crown
GRADES = {'hp': 'D', 'atk': 'B', 'def': 'B', 'mdef': 'B', 'crit': 'B', 'spd': 'C'}
GENES = ['锐不可当', '稳重·普通', '洒脱·普通', '倔强·普通']
# The kibo that is trained, after a training of its attack from C to B
TRAINED = {'hp': 'A', 'atk': 'B', 'def': 'D', 'mdef': 'D', 'crit': 'D', 'spd': 'SS'}


@pytest.fixture(autouse=True)
def jp():
    set_game_lang('jp')
    yield
    set_game_lang('cn')


def bug(score=4864, col=1, **kwargs):
    data = dict(name='小浮蝶', level=1, stats=dict(GRADES), genes=list(GENES), gold=1, reads=2, marked=int(time.time()))
    data.update(kwargs)
    return BoxKibo(house=3, row=0, col=col, score=score, species_id=BUG.id, **data)


def frame(name):
    return image_load(str(ROOT / f'collection/kibo_grow/{name}.webp')).copy()


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The side files of the config in a folder of the test"""
    for module in (box_record, grow, model, train, train_page):
        monkeypatch.setattr(module, 'ConfigFile', lambda config, name: ConfigFile(config, name, folder=str(tmp_path)))
    return tmp_path


def goal(name, kind='combat_build', **kwargs):
    species = KiboSpecies.find(name)
    return KiboGoal(goal_id=name, pillar=1, kind=kind, species_id=species.id, species_name=name, owner='', **kwargs)


def plan_save(config, *goals):
    """The growth plan of a player whose 小浮蝶 fights, and more goals"""
    kibo_plan_save(config, KiboPlan(goals=[goal('森彩灵蝶', current_species_id=BUG.id), *goals]))


class TestPages:
    @image('kibo_grow/jp_train_feed.webp')
    def test_feed(self, main: KiboGrow):
        assert main.train_marked() and main.appear(FEED_CHECK) and not main.appear(TRAIN_HELP)
        species, _, score = main.feed_kibo_parse()
        assert (species, score) == (BUG, 6012)

    @image('kibo_grow/feed_bat.webp')
    def test_no_mark(self, main: KiboGrow):
        assert not main.train_marked()

    @image('kibo_grow/jp_train_stats.webp')
    def test_stats(self, main: KiboGrow):
        assert main.appear(TRAIN_HELP) and not main.appear(PARTNER_CHECK) and not main.appear(FEED_CHECK)

    @image('kibo_grow/jp_train_list.webp')
    def test_list(self, main: KiboGrow):
        assert main.appear(PARTNER_CHECK) and main.appear(TRAIN_HELP)
        assert main.train_grades() == TRAINED
        assert main.train_stat() == 'atk' and not main.train_ready()
        assert [card[2] for card in main.train_cards()] == [6747, 5663]

    @image('kibo_grow/jp_train_moving.webp')
    def test_moving(self, main: KiboGrow):
        """The grades float in: none is read before they stand still"""
        assert main.appear(PARTNER_CHECK) and main.train_grades() == {}

    @image('kibo_grow/train_no_partner.webp')
    def test_cn(self, main: KiboGrow):
        set_game_lang('cn')
        assert main.appear(PARTNER_CHECK) and main.train_stat() == 'atk' and not main.train_ready()
        assert main.train_grades() == {'hp': 'B', 'atk': 'B', 'def': 'B', 'mdef': 'B', 'crit': 'S', 'spd': 'B'}
        assert main.train_cards() == []

    @image('kibo_grow/jp_train_partner.webp')
    def test_partner(self, main: KiboGrow):
        assert main.train_ready()
        assert sorted(card[2] for card in main.train_cards()) == [4864, 5663, 6459, 6535, 6747, 6759, 6874]
        blank = replace(bug(), stats={}, genes=[], gold=0)
        assert main.train_panel(blank) == bug(marked=blank.marked)
        assert main.train_panel(bug(score=4865)) is None

    @image('kibo_grow/jp_train_crown.webp')
    def test_crown(self, main: KiboGrow):
        """A crown moves the number: a partner with one never compares"""
        assert main.train_ready() and main.train_panel(bug(score=5663)) is None

    @image('kibo_grow/jp_train_tip.webp')
    def test_tip(self, main: KiboGrow):
        assert main.appear(ITEM_TIP) and main.tip_parse(SUPPLY_NAME) == 1740 and main.tip_parse('尤尼') == 0

    @image('kibo_grow/jp_train_confirm.webp')
    def test_confirm(self, main: KiboGrow):
        assert main.appear(RELEASE_PAGE_CHECK)
        assert main.train_page_right(bug()) and not main.train_page_right(bug(score=5663))
        # A second item, or more than one of the first: something was put into this kibo
        page = main.device.image = main.device.image.copy()
        page[310:425, 860:990] = page[310:425, 700:830]
        assert not main.train_page_right(bug())

    @image('kibo_grow/jp_train_confirm.webp')
    def test_refund(self, main: KiboGrow, monkeypatch):
        for count, right in ((0, False), (1, True), (2, False), (26, False)):
            monkeypatch.setattr(train_page, 'release_page_rewards', lambda image, count=count: count)
            assert main.train_page_right(bug()) == right

    @image('kibo_grow/jp_train_result.webp')
    def test_result(self, main: KiboGrow):
        assert not any(main.appear(asset) for asset in (PARTNER_CHECK, TRAIN_HELP, RELEASE_PAGE_CHECK, FEED_CHECK))


class TestOpen:
    def test_open(self, folder):
        """In no language yet, and by a file made by hand for the config it names"""
        assert TRAIN_LANGS == ()
        config = Config('template')
        file = folder / f'{config.config_name}.train_open.json'
        good = json.dumps({'version': 1, 'config': config.config_name})
        for content in (None, '{}', '{"config": "other"}', '{"config": ', '[]', good.replace('1', '2')):
            if content is not None:
                file.write_text(content, encoding='utf-8')
            assert not training_open(config), content
        file.write_text(good, encoding='utf-8')
        assert training_open(config)

    def test_nobody_writes_the_file(self):
        names = [path.name for part in ('module', 'tasks', 'deploy') for path in (ROOT / part).rglob('*.py')
                 if re.search(r"""['"./]train_open\b['".]""", path.read_text(encoding='utf-8'))]
        assert names == ['train.py']

    def test_run(self, clock, monkeypatch, folder):
        main = KiboGrow(Config('template'), device=SimDevice(clock))
        assert not main.training_on()
        main.config.KiboGrow.Training = True
        assert not main.training_on()
        monkeypatch.setattr(train, 'TRAIN_LANGS', ('jp',))
        assert main.training_on()


class TestRun:
    @pytest.fixture
    def main(self, clock, monkeypatch, folder):
        main = KiboGrow(Config('template'), device=SimDevice(clock))
        self.trained = []
        monkeypatch.setattr(main, 'kibo_queue_enter', lambda row: True)
        monkeypatch.setattr(main, 'feed_kibo_read', lambda: (BUG, 40, 6012))
        monkeypatch.setattr(main.config, 'task_delay', lambda **kwargs: None)
        self.queue = True
        monkeypatch.setattr(main.config, 'cross_get', lambda task, group, arg, default: (
            self.queue if arg == 'QueueKibo' else default))
        monkeypatch.setattr(main, 'train_kibo', lambda species, score, house, log: self.trained.append(
            (species.cn, score, house)) or True)
        record = BoxRecord.for_config(main.config)
        record.house_set(3, [bug()])
        record.save()
        plan_save(main.config)
        rows = [{'kibo': name, 'house': 5, 'row': 1, 'col': 2, 'member': '末音'} for name in ('星云伊欧', '小浮蝶')]
        train_page.ConfigFile(main.config, 'team').save({'kibo_targets': rows})
        return main

    def test_queue(self, main):
        """The leveling queue of TeamSet, only a kibo with a spare one of its species"""
        assert [log.kibo for log in main.train_queue()] == ['末音:小浮蝶'] and self.trained == [('小浮蝶', 6012, 5)]

    def test_stopped(self, main):
        main.train_stopped = True
        assert main.train_queue() == [] == self.trained

    def test_carry_only(self, main):
        main.config.KiboGrow.Members = 'carry'
        assert main.train_queue() == [] == self.trained

    def test_queue_not_raised(self, main):
        self.queue = False
        assert main.train_queue() == [] == self.trained

    @pytest.mark.parametrize('opened', [True, False])
    def test_closed(self, main, monkeypatch, opened):
        """The setting alone uses nothing up"""
        monkeypatch.setattr(grow, 'grow_targets', lambda plan, carry: [])
        main.config.KiboGrow.Training = True
        if opened:
            monkeypatch.setattr(train, 'TRAIN_LANGS', ('jp',))
        main.record.save({'trained': ['before']})
        main.run()
        assert len(self.trained) == opened and main.record.load()['trained'] == ['before']


    @pytest.mark.parametrize('wanted, opened, due, single, waits', [
        (True, True, True, False, True), (True, True, False, False, False), (True, True, True, True, False),
        (True, False, True, False, False), (False, True, True, False, False)])
    def test_after_the_box(self, main, monkeypatch, wanted, opened, due, single, waits):
        """With the training on the look of KiboBox comes first, without it nothing about the order changes"""
        delays = []
        monkeypatch.setattr(main.config, 'task_delay', lambda **kwargs: delays.append(kwargs))
        monkeypatch.setattr(main.config, 'single_task', single)
        monkeypatch.setattr(main.config, 'get_task_schedule', lambda: (
            [SimpleNamespace(TaskName=name) for name in ['KiboGrow'] + ['KiboBox'] * due], []))
        monkeypatch.setattr(grow, 'grow_targets', lambda plan, carry: [])
        monkeypatch.setattr(train, 'TRAIN_LANGS', ('jp',) * opened)
        main.config.KiboGrow.Training = wanted
        main.run()
        assert delays == [dict(minute=60, server_update=True) if waits else dict(server_update=True)]
        assert len(self.trained) == (wanted and opened and not waits)


class Training(SimDevice):
    """
    The pages of one training from the frames: the crit rate of a kibo from D, 4864 is the partner. What differs from
    the frames is painted: 训练 grey as long as no partner is picked, the white disc on the crit rate.
    """
    screenshot_cost = 0.3

    def __init__(self, clock, lose=''):
        self.page, self.times, self.lose, self.names = 'feed', 0, lose, []
        shown, plain = frame('jp_train_partner'), frame('jp_train_list')
        grey = (slice(640, 700), slice(840, 1220))
        after = shown.copy()
        after[(slice(120, 170), slice(980, 1060))] = plain[(slice(120, 170), slice(980, 1060))]
        for picture in (shown, after):
            # Of the six discs the crit rate has the white one
            picture[343:372, 768:773], picture[197:226, 1185:1190] = 250, 90
        self.frames = {
            'feed': frame('jp_train_feed'), 'stats': frame('jp_train_stats'), 'picked': shown,
            'confirm': frame('jp_train_confirm'), 'show': frame('jp_train_result'), 'tip': frame('jp_train_tip')}
        before = after.copy()
        before[grey] = plain[grey]
        self.frames['list'] = before
        done = before.copy()
        # D becomes B: the letter of the attack, which is one
        done[299:328, 829:860], done[180:480, 60:430] = before[208:237, 1098:1129], plain[180:480, 60:430]
        self.frames['done'] = done
        super().__init__(clock)

    def render(self):
        if self.page == 'left':
            # After 确认 the partners show for a moment
            self.times += 1
            if self.times > 6:
                self.page = 'show'
        return self.frames.get(self.page, self.frames['picked'])

    def on_click(self, button):
        name = str(button)
        self.names.append(name)
        after = {
            ('feed', 'TRAIN_ENTER'): 'stats', ('stats', 'TRAIN_STAT'): 'list', ('list', 'TRAIN_SUPPLY'): 'tip',
            ('tip', 'TIP_CLOSE'): 'list', ('list', 'MENU_BACK'): 'feed', ('list', 'TRAIN_PARTNER'): 'picked',
            ('picked', 'TRAIN_START'): 'confirm', ('confirm', 'RELEASE_PAGE_OK'): 'left',
            ('show', 'POPUP_BLANK'): 'done', ('confirm', 'RELEASE_PAGE_CANCEL'): 'picked',
            ('picked', 'MENU_BACK'): 'feed', ('done', 'MENU_BACK'): 'feed'}
        if (self.page, name) != self.lose:
            self.page = after.get((self.page, name), self.page)


class TestTraining:
    @pytest.fixture
    def main(self, clock, monkeypatch, folder):
        """Everything but the way through the box, with the crit rate as the only stat worth a training"""
        monkeypatch.setattr(train, 'train_stats', lambda species: ['crit'])
        monkeypatch.setattr(train, 'TRAIN_LANGS', ('jp',))
        main = KiboGrow(Config('template'), device=Training(clock))
        plan_save(main.config)
        monkeypatch.setattr(main, 'ui_ensure', lambda page: setattr(main.device, 'page', 'box'))
        monkeypatch.setattr(main, 'train_return', lambda *args: setattr(main.device, 'page', 'feed') or True)

        def read(self, house, rows, record):
            for kibo in rows:
                record.replace(replace(kibo, reads=kibo.reads + 1))
            return True

        monkeypatch.setattr(train_page.KiboBox, 'box_confirm_reads', read)
        return main

    @staticmethod
    def box(main, *kibo):
        record = BoxRecord.for_config(main.config)
        record.house_set(3, kibo)
        record.save()

    def run(self, main):
        main.device.screenshot()
        log = GrowLog(kibo='小浮蝶')
        assert main.train_kibo(BUG, 6012, 1, log)
        assert main.device.page == 'feed'
        return log.actions

    def test_all(self, main):
        """The frames of one training from 奇波喂食 to 奇波喂食"""
        self.box(main, bug(reads=1), bug(score=5555, col=2, locked=True))
        said = self.run(main)
        assert len(said) == 1 and '暴击率 D -> B' in said[0] and '评分4864' in said[0]
        names = main.device.names
        assert names.count('RELEASE_PAGE_OK') == names.count('TRAIN_PARTNER') == names.count('TRAIN_START') == 1
        record = BoxRecord.for_config(main.config)
        assert [k.score for k in record.kibo] == [5555] and len(record.gone) == 1 and record.times[3] > 0
        rows = main.record.load()['trained']
        assert [(row['stat'], row['from'], row['to']) for row in rows] == [('暴击率', 'D', 'B')]
        assert not main.train_stopped

    @pytest.mark.parametrize('change', [
        dict(level=20), dict(locked=True), dict(used=True), dict(working=True), dict(marked=0), dict(any_crown=True),
        dict(gold=2), dict(rare=True), dict(genes=['锐不可当', '开朗·优良'])])
    def test_no_partner(self, main, change):
        """By the record there is no partner: 潜能训练 is not even opened"""
        self.box(main, bug(**change))
        assert self.run(main) == [] and main.device.names == []

    @pytest.mark.parametrize('change', [
        dict(stats={**GRADES, 'hp': 'C'}), dict(genes=GENES[:3]), dict(genes=[*GENES[:3], '坚毅·普通']),
        dict(score=4964), dict(gold=0)])
    def test_other_panel(self, main, change):
        """The page shows another kibo than the record: nothing goes, and no other training is tried"""
        self.box(main, bug(**change))
        said = self.run(main)
        assert '与计划不符' in said[-1] and main.train_stopped
        assert 'TRAIN_START' not in main.device.names and 'RELEASE_PAGE_OK' not in main.device.names
        assert len(BoxRecord.for_config(main.config).kibo) == 1
        main.device.names.clear()
        assert self.run(main) == [] and main.device.names == []

    @pytest.mark.parametrize('page', [
        dict(release_page_scores=[4864, 5663]), dict(release_page_scores=[]), dict(release_page_rewards=2),
        dict(flat=False)])
    def test_other_confirm(self, main, monkeypatch, page):
        for name, value in page.items():
            monkeypatch.setattr(train_page, name, lambda *args, value=value: value)
        self.box(main, bug())
        assert '与计划不符' in self.run(main)[-1]
        names = main.device.names
        assert 'RELEASE_PAGE_OK' not in names and 'RELEASE_PAGE_CANCEL' in names

    @pytest.mark.parametrize('page', ['confirm', 'left'])
    def test_question(self, main, monkeypatch, page):
        """Any question of the game is answered with 取消, before 确认 and after it"""
        appear = main.appear
        asked = []
        monkeypatch.setattr(main, 'appear', lambda button, **kwargs: (
            main.device.page == page and not asked if button is POPUP_CONFIRM else appear(button, **kwargs)))
        monkeypatch.setattr(main, 'handle_popup_cancel', lambda: asked.append(1) or True)
        monkeypatch.setattr(main, 'dialog_text', lambda: '特殊')
        self.box(main, bug())
        assert '与计划不符' in self.run(main)[-1]
        assert asked and main.device.names.count('RELEASE_PAGE_OK') == (page == 'left')

    def test_tap_lost(self, main):
        """确认 is tapped once. Without a show nobody knows if the partner is gone: its house is read again"""
        main.device.lose = ('confirm', 'RELEASE_PAGE_OK')
        self.box(main, bug())
        said = self.run(main)
        assert '可能已经用掉' in said[0] and main.train_stopped
        assert main.device.names.count('RELEASE_PAGE_OK') == 1 and 'RELEASE_PAGE_CANCEL' in main.device.names
        record = BoxRecord.for_config(main.config)
        assert record.times[3] == 0 and not record.gone

    def test_not_open(self, main, monkeypatch):
        """However the page with 确认 was reached, it is not tapped where 潜能训练 is not open"""
        monkeypatch.setattr(train, 'TRAIN_LANGS', ())
        self.box(main, bug())
        self.run(main)
        names = main.device.names
        assert 'TRAIN_START' in names and 'RELEASE_PAGE_OK' not in names and 'RELEASE_PAGE_CANCEL' in names

    def test_kept(self, main):
        """The page tells kibo by their score: of two with the same one none is used. Nor one with a fifth factor"""
        self.box(main, bug(col=1), bug(col=2, stats={**GRADES, 'hp': 'C'}))
        assert self.run(main) == [] and main.device.names == []
        self.box(main, bug(genes=[*GENES, '坚毅·普通']))
        assert self.run(main) == [] and main.device.names == []

    def test_late_tap(self):
        """A second tap on 训练 cannot meet 确认 of the page behind it, which ends at y 659"""
        assert train_page.TRAIN_START.area[1] > 662

    @pytest.mark.parametrize('text, used', [
        ('', 1), ('火花雀', 1), ('火花雀\n小浮蝶', 0), ('浮蝶', 1), ('小浮蝶，没有这种', 0), ('没有这种', 0)])
    def test_species_kept(self, main, monkeypatch, text, used):
        """The species the player never releases. With a name in it that is no kibo nobody knows what he keeps"""
        monkeypatch.setattr(main.config, 'cross_get', lambda task, group, arg, default: (
            text if (task, arg) == ('KiboBox', 'ReleaseKeepSpecies') else default))
        self.box(main, bug())
        assert len(self.run(main)) == main.device.names.count('RELEASE_PAGE_OK') == used

    @pytest.mark.parametrize('goals, used', [
        ([goal('幻蝶', 'codex')], 0), ([goal('小浮蝶', 'labour_build')], 0), ([goal('小浮蝶', 'factor_farm')], 0),
        ([goal('浮蝶')], 0), ([goal('火花雀', 'codex')], 1)])
    def test_goals(self, main, goals, used):
        """What the growth plan still counts on, any stage of the line. The kibo that fights is the trained one"""
        plan_save(main.config, *goals)
        self.box(main, bug())
        assert len(self.run(main)) == main.device.names.count('RELEASE_PAGE_OK') == used

    def test_no_plan(self, main):
        kibo_plan_save(main.config, KiboPlan())
        self.box(main, bug())
        assert self.run(main) == [] and main.device.names == []

    @pytest.mark.parametrize('species, seen, used', [
        ('小浮蝶', False, 0), ('幻蝶', False, 0), ('小浮蝶', True, 1), ('火花雀', False, 1)])
    def test_special_not_seen(self, main, monkeypatch, species, seen, used):
        """By the record the player got a special one of the line, and no mark shows it in the box: it may be anyone"""
        monkeypatch.setattr(ShinyRecord, 'got', lambda self: {KiboSpecies.find(species).id: 1})
        self.box(main, bug(), *[bug(score=5555, col=2, shiny=True)] * seen)
        assert len(self.run(main)) == main.device.names.count('RELEASE_PAGE_OK') == used

    def test_looked_at_yesterday(self, main):
        self.box(main, bug(marked=int(time.time()) - 86400))
        assert self.run(main) == [] and main.device.names == []

    def test_place_given(self, main):
        """A task of APC put a kibo of the species somewhere after the look"""
        self.box(main, bug())
        box_record.marks_drop(main.config, '小浮蝶')
        assert self.run(main) == [] and main.device.names == []

    def test_waiting(self, main):
        """A kibo in the leveling queue of TeamSet is no partner"""
        self.box(main, bug(col=1))
        train_page.ConfigFile(main.config, 'team').save(
            {'kibo_targets': [{'kibo': '小浮蝶', 'house': 3, 'row': 0, 'col': 1}]})
        assert self.run(main) == [] and main.device.names == []
