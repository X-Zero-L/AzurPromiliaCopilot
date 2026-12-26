"""
Rows of clicks that are made on purpose, against the click record of a real device.

click_record_check() looks at the last 15 clicks: 12 of one button, or 6 of each of two, are a stuck screen and the
game is restarted, so are 30 clicks on two buttons in whatever turn. Each loop here clicks the same buttons again and
again because each click did what it was for, so it has to take them out of the record at that moment. The other half
of a test is the screen that does not answer: the record still has to notice that one, or the loop has to give up by
itself.
"""
import collections
import itertools
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.base.timer import Timer

from module.base.button import ClickButton, get_button
from module.config.config import Config
from module.exception import GameTooManyClickError
from module.ocr.ocr import BoxedResult
from tests.sim import GuardDevice, SimList, shows

# More than any guard allows
MANY = 20


def make(cls, clock, task, device=None):
    """
    Returns:
        ModuleBase: On a GuardDevice, its `screen` holds the names of the buttons on the screen
    """
    main = cls(Config('template', task=task), device=device or GuardDevice(clock))
    main.screen = set()
    shows(main, main.screen)
    return main


def names(main):
    return [str(get_button(button)) for button in main.device.clicks]


def one(name):
    return ClickButton((600, 300, 640, 340), name=name)


class TestDevice:
    """The rule itself, as the tests below use it"""

    def test_one_button(self, clock):
        device = GuardDevice(clock)
        for _ in range(11):
            device.click(one('A'))
        with pytest.raises(GameTooManyClickError):
            device.click(one('A'))

    def test_two_buttons(self, clock):
        device = GuardDevice(clock)
        for _ in range(5):
            device.click(one('A'))
            device.click(one('B'))
        device.click(one('A'))
        with pytest.raises(GameTooManyClickError):
            device.click(one('B'))

    def test_two_buttons_at_different_paces(self, clock):
        # 10 and 5 of the last 15, for ever
        device = GuardDevice(clock)
        with pytest.raises(GameTooManyClickError):
            for _ in range(MANY):
                for name in 'AAB':
                    device.click(one(name))
        assert len(device.clicks) == 29

    def test_two_buttons_and_now_and_then_another(self, clock):
        device = GuardDevice(clock)
        for _ in range(MANY):
            for name in 'AABAABAABC':
                device.click(one(name))

    def test_burst_is_one(self, clock):
        device = GuardDevice(clock)
        for _ in range(11):
            device.multi_click(one('A'), 10)
        assert len(device.clicks) == 110 and list(device.click_record) == ['A'] * 11


class TestClaims:
    """Rewards claimed one after the other: the claim and the page 获得, in turn"""

    @pytest.fixture
    def journey(self, clock, monkeypatch):
        from tasks.freebies.journey import JourneyReward
        main = make(JourneyReward, clock, 'Freebies')
        main.screen.add('JOURNEY_CHECK')
        main.left = MANY
        monkeypatch.setattr(main, 'handle_appearance', lambda interval=2: False)
        monkeypatch.setattr(main, 'journey_claimable_chest', lambda: None)
        monkeypatch.setattr(main, 'journey_claimable_row', lambda: one('JOURNEY_CLAIM') if main.left else None)
        return main

    def test_row(self, journey):
        def click(button):
            if button.name == 'JOURNEY_CLAIM':
                journey.screen.add('GET_REWARD')
            else:
                journey.screen.discard('GET_REWARD')
                journey.left -= 1

        journey.device.on_click = click
        assert journey.journey_claim_page() == MANY
        assert names(journey) == ['JOURNEY_CLAIM', 'GET_REWARD'] * MANY

    def test_claim_brings_nothing(self, journey):
        with pytest.raises(GameTooManyClickError, match='JOURNEY_CLAIM'):
            journey.journey_claim_page()

    def test_row_claimed_that_stays(self, journey):
        # Its page comes and goes each time, the loop has no timeout: given up, the record is empty by then
        from tasks.base.popup import CLAIMS_MAX
        journey.device.on_click = lambda button: (
            journey.screen.add if button.name == 'JOURNEY_CLAIM' else journey.screen.discard)('GET_REWARD')
        assert journey.journey_claim_page() == CLAIMS_MAX

    def test_page_stays(self, journey):
        journey.screen.add('GET_REWARD')
        with pytest.raises(GameTooManyClickError, match='GET_REWARD'):
            journey.journey_claim_page()

    def test_page_over_the_next_claim(self, clock):
        # The page is still there when the next one is asked for: nothing is proven yet
        from tasks.base.ui import UI
        main = make(UI, clock, 'Freebies')
        main.device.click(one('CLAIM'))
        main.device.click(one('GET_REWARD'))
        main.screen.add('GET_REWARD')
        main.claims_forget(one('CLAIM'))
        assert list(main.device.click_record) == ['CLAIM', 'GET_REWARD']
        main.screen.clear()
        main.device.click(one('OTHER'))
        main.claims_forget(one('CLAIM'))
        assert list(main.device.click_record) == ['OTHER']

    def test_page_before_the_claim(self, clock):
        # The reward of something else says nothing about this claim
        from tasks.base.ui import UI
        main = make(UI, clock, 'Freebies')
        for name in ('GET_REWARD', 'CLAIM', 'CLAIM'):
            main.device.click(one(name))
        main.claims_forget(one('CLAIM'))
        assert len(main.device.click_record) == 3

    @pytest.mark.parametrize('stays', [False, True])
    def test_event(self, clock, monkeypatch, stays):
        from tasks.base.popup import CLAIMS_MAX
        from tasks.freebies.event import EventReward
        main = make(EventReward, clock, 'Freebies')
        main.screen.add('EVENT_CHECK')
        left = [MANY]
        monkeypatch.setattr(main, 'handle_appearance', lambda interval=2: False)
        monkeypatch.setattr(main, 'event_claim_buttons', lambda: [one('EVENT_CLAIM')] if left[0] else [])

        def click(button):
            if button.name == 'EVENT_CLAIM':
                main.screen.add('GET_REWARD')
            else:
                main.screen.discard('GET_REWARD')
                left[0] -= not stays

        main.device.on_click = click
        assert main.event_claim_visible() == (CLAIMS_MAX if stays else MANY)

    def test_training_sim(self, clock, monkeypatch):
        from tasks.event.sim.sim import EventSim
        main = make(EventSim, clock, 'EventSim')
        left = [10]
        row = SimpleNamespace(ocr_text='领取', center=(620, 320))
        done = SimpleNamespace(ocr_text='已领取', center=(620, 320))
        ocr = SimpleNamespace(detect_and_ocr=lambda image: [row] if left[0] else [done])
        monkeypatch.setattr(main, 'handle_sim_reward', lambda: main.appear_then_click(one('GET_REWARD'), interval=2))

        def click(button):
            if button.name == 'SIM_CLAIM':
                main.screen.add('GET_REWARD')
            else:
                main.screen.discard('GET_REWARD')
                left[0] -= 1

        main.device.on_click = click
        assert main.sim_claim_rows(ocr) == [done]
        assert names(main).count('SIM_CLAIM') == 10

    @staticmethod
    def rewards(main, monkeypatch, left, claim):
        """`claim` opens the page 获得, closing that leaves one reward less"""
        def click(button):
            if button.name == claim:
                main.screen.add('GET_REWARD')
            elif button.name == 'GET_REWARD':
                main.screen.discard('GET_REWARD')
                left[0] -= 1

        main.device.on_click = click
        monkeypatch.setattr(main, 'handle_appearance', lambda interval=2: False)

    def test_training_chest(self, clock, monkeypatch):
        from tasks.training.training import Training
        main = make(Training, clock, 'Training')
        left = [8]
        self.rewards(main, monkeypatch, left, 'TRAINING_CHEST')
        monkeypatch.setattr(main, 'training_chest_ready', lambda: left[0] > 0)
        assert main.training_chest() == 8

    def test_abyss_milestones(self, clock, monkeypatch):
        # 塑流圜影 and 恒溯圜影 have seven each
        from tasks.abyss import abyss as module
        main = make(module.Abyss, clock, 'Abyss')
        left = [14]
        main.screen.add('ABYSS_REWARDS_CHECK')
        self.rewards(main, monkeypatch, left, 'ABYSS_REWARD')
        monkeypatch.setattr(main, 'abyss_rewards_ready', lambda: True)
        monkeypatch.setattr(main, 'ui_ensure', lambda page: None)
        row = SimpleNamespace(ocr_text='领取', button=one('ABYSS_REWARD'))
        monkeypatch.setattr(module, 'Ocr', lambda *_, **__: SimpleNamespace(
            detect_and_ocr=lambda image: [row] if left[0] else []))
        assert main.abyss_rewards_claim() == 14

    def test_achievement_milestones(self, clock, monkeypatch):
        from tasks.freebies import achievement as module
        main = make(module.AchievementReward, clock, 'Freebies')
        left = [7]
        main.screen.add('ACHIEVEMENT_REWARD_CHECK')
        self.rewards(main, monkeypatch, left, 'ACHIEVEMENT_CLAIM')
        row = SimpleNamespace(ocr_text=module.ACHIEVEMENT_CLAIM_TEXTS[0], button=one('ACHIEVEMENT_CLAIM'))
        monkeypatch.setattr(module, 'OCR_ACHIEVEMENT_REWARD', SimpleNamespace(
            matched_ocr=lambda image, texts: [row] if left[0] else []))
        # The list is left open here, the loop runs out of time
        assert main.achievement_claim_milestone() and left == [0]

    @pytest.mark.parametrize('close', ['GET_REWARD', 'GET_PET_CLOSE'])
    def test_duel_region(self, clock, monkeypatch, close):
        # A level brings its cards, or a kibo with a page of its own
        from tasks.kiboduel.kiboduel import KiboDuel
        main = make(KiboDuel, clock, 'KiboDuel')
        left = [12]
        pages = {'GET_REWARD', 'GET_PET_CHECK', 'GET_PET_CLOSE'} if close == 'GET_PET_CLOSE' else {'GET_REWARD'}
        main.screen |= {'DUEL_REGION_CHECK', 'DUEL_REGION_CLAIM', 'DUEL_MAP_CHECK'}
        monkeypatch.setattr(main, 'handle_appearance', lambda interval=2: False)

        def click(button):
            if button.name == 'DUEL_REGION_CLAIM':
                main.screen.update(pages)
                main.screen.discard('DUEL_REGION_CLAIM')
            elif button.name == close:
                main.screen.difference_update(pages)
                left[0] -= 1
                if left[0]:
                    main.screen.add('DUEL_REGION_CLAIM')

        main.device.on_click = click

        def back():
            # The return arrow of the map shows again once the panel is closed
            main.screen.discard('DUEL_REGION_CHECK')
            main.screen.add('MENU_BACK')

        main.device.on_key_back = back
        assert main.duel_region_claim() == 12


class TestCombat:
    def test_runs_in_a_row(self, clock, monkeypatch):
        """领取 of the chest and 再次挑战, six runs of one stage: nothing else is clicked between them"""
        from tasks.combat.combat import Combat
        main = make(Combat, clock, 'Dungeon')
        screen = main.screen
        monkeypatch.setattr(main, '_combat_chest_decide', lambda: True)
        monkeypatch.setattr(main, '_combat_can_again', lambda: True)
        monkeypatch.setattr(main, 'is_combat_ready', lambda: False)
        monkeypatch.setattr(main, 'is_combat_cutscene', lambda: False)
        monkeypatch.setattr(main, 'is_combat_executing', lambda: 'FIGHT' in screen)
        for name in ('handle_combat_popup', 'handle_combat_result', 'handle_item_detail'):
            monkeypatch.setattr(main, name, lambda: False)
        after = {'CHEST_CLAIM': {'RESULT_AGAIN'}, 'RESULT_AGAIN': {'FIGHT'}}

        def click(button):
            screen.clear()
            screen.update(after[button.name])

        main.device.on_click = click
        for _ in range(MANY):
            screen.clear()
            screen.update({'CHEST_CHECK', 'CHEST_CLAIM'})
            assert main.combat_finish() is False
            assert main.combat_prepare()
        assert names(main) == ['CHEST_CLAIM', 'RESULT_AGAIN'] * MANY


class TestTalks:
    @pytest.fixture
    def ui(self, clock):
        from tasks.base.ui import UI
        return make(UI, clock, 'Mission')

    def test_skip_with_its_question(self, ui, clock):
        ask = {'STORY_SKIP': {'STORY_SKIP_QUESTION', 'POPUP_CONFIRM'}, 'POPUP_CONFIRM': set()}

        def click(button):
            ui.screen.clear()
            ui.screen.update(ask[button.name])

        ui.device.on_click = click
        for _ in range(10):
            ui.screen.clear()
            ui.screen.update({'STORY_SKIP', 'STORY_AUTO'})
            while ui.screen:
                ui.handle_story_skip()
                clock.tick(0.5)
        assert names(ui) == ['STORY_SKIP', 'POPUP_CONFIRM'] * 10

    def test_question_stays(self, ui, clock):
        ui.screen.update({'STORY_SKIP_QUESTION', 'POPUP_CONFIRM'})
        with pytest.raises(GameTooManyClickError, match='POPUP_CONFIRM'):
            for _ in range(200):
                ui.handle_story_skip()
                clock.tick(0.5)

    def test_synopsis_of_each_chapter(self, ui, clock, monkeypatch):
        self.card(monkeypatch)
        follows = {'STORY_SKIP': {'STORY_SUMMARY_CHECK'}, 'STORY_SUMMARY_SKIP': {'STORY_SKIP', 'STORY_AUTO'}}

        def click(button):
            ui.screen.clear()
            ui.screen.update(follows[button.name])

        ui.device.on_click = click
        ui.screen.update({'STORY_SKIP', 'STORY_AUTO'})
        while len(ui.device.clicks) < 2 * MANY:
            ui.handle_story_skip()
            clock.tick(0.5)
        assert names(ui) == ['STORY_SKIP', 'STORY_SUMMARY_SKIP'] * MANY

    @pytest.mark.parametrize('behind', [False, True])
    def test_synopsis_that_stays(self, ui, clock, monkeypatch, behind):
        # ui_goto() has no end of its own: 251 taps in 5 minutes without the record. SKIP `behind` the card is seen
        # now and then, it is no proof that the card went
        from tasks.base.page import page_main
        self.card(monkeypatch)
        ui.screen.add('STORY_SUMMARY_CHECK')
        ui.device.screenshot_cost = 1.
        start = clock.now
        screenshot = ui.device.screenshot

        def look():
            assert clock.now - start < 300, 'no end'
            if behind:
                (ui.screen.difference_update if int(clock.now) % 3 else ui.screen.update)({'STORY_SKIP', 'STORY_AUTO'})
            return screenshot()

        monkeypatch.setattr(ui.device, 'screenshot', look)
        with pytest.raises(GameTooManyClickError, match='STORY_SUMMARY_SKIP'):
            ui.ui_goto(page_main)

    @staticmethod
    def card(monkeypatch):
        # Its label is not read alike each time
        import tasks.base.popup as module
        reads = itertools.cycle(['跳过剧情', '》跳过剧情', '跳过剧情>'])
        monkeypatch.setattr(module, 'OCR_STORY_SUMMARY', SimpleNamespace(
            matched_ocr=lambda image, word: [BoxedResult((742, 551, 1101, 598), next(reads), 0.9)]))

    def test_guide_cards(self, ui, clock):
        # Five pages each
        for _ in range(4):
            ui.screen.clear()
            ui.screen.add('GUIDE_CARD_CHECK')
            for page in range(5):
                if page == 4:
                    ui.screen.add('GUIDE_CARD_CLOSE')
                clock.tick(2)
                assert ui.handle_guide_card()
        assert names(ui) == (['GUIDE_CARD_NEXT'] * 4 + ['GUIDE_CARD_CLOSE']) * 4


class TestHouses:
    """奇波小屋 is turned a house at a time, up to 80 of them"""

    @pytest.fixture
    def grow(self, clock, monkeypatch):
        """On house 1. `lag`: seconds a turn takes to show, the arrow is dead at `last`"""
        from tasks.grow.grow import Grow
        from tasks.kibo.box_inspector import KiboBoxInspector
        main = make(Grow, clock, 'Grow')
        main.house, main.lag, main.last, turns = 1, 0., 80, []

        def click(button):
            if button.name in ('KIBO_BOX_NEXT', 'KIBO_BOX_PREV'):
                turns.append((clock.now + main.lag, 1 if button.name == 'KIBO_BOX_NEXT' else -1))

        def index(_):
            while turns and turns[0][0] <= clock.now:
                main.house = min(main.house + turns.pop(0)[1], main.last)
            return main.house

        main.device.on_click = click
        monkeypatch.setattr(KiboBoxInspector, 'box_index', index)
        monkeypatch.setattr(KiboBoxInspector, 'box_slots_still', lambda self: [])
        monkeypatch.setattr(main, 'ui_ensure', lambda page: None)
        return main

    @pytest.mark.parametrize('lag', [0., 2.5, 4.])
    @pytest.mark.parametrize('start, to', [(1, 20), (20, 1)])
    def test_growth(self, grow, clock, start, to, lag):
        from tasks.kibo.box_inspector import KiboBoxInspector
        grow.house, grow.lag = start, lag
        assert grow.kibo_house_goto(to) and len(grow.device.clicks) == 19
        # No turn is on its way any more
        clock.tick(60)
        assert KiboBoxInspector.box_index(grow) == to

    def test_growth_arrow_dead(self, grow):
        grow.last = 3
        assert not grow.kibo_house_goto(20)
        assert len(grow.device.clicks) == 4

    @pytest.mark.parametrize('lag', [0., 2.5])
    def test_queue(self, grow, monkeypatch, lag):
        from tasks.kibo_grow import feed as module
        grow.lag = lag
        monkeypatch.setattr(module.OCR_BOX_NAME, 'ocr_single_line', lambda image: '')
        assert not grow.kibo_queue_enter({'kibo': '乐乐蛙', 'house': 18, 'row': 0, 'col': 0})
        assert grow.house == 18 and names(grow)[17:] == ['BOX_QUEUE_乐乐蛙'] * len(names(grow)[17:])

    def test_lock(self, clock, monkeypatch):
        from tasks.kibo import box_inspector as module
        from tasks.kibo.box import KiboBox
        main = make(KiboBox, clock, 'KiboBox')
        locked = [False]
        monkeypatch.setattr(module, 'kibo_inspector_is_locked', lambda image: locked[0])
        main.device.on_click = lambda button: locked.__setitem__(0, True)
        for _ in range(MANY):
            locked[0] = False
            assert main.box_lock_current()
        assert len(main.device.clicks) == MANY

    def test_release_mode(self, clock, monkeypatch):
        # Opened and closed again for the marks, once a list and once a release
        from assets.kibo.box.asset import RELEASE_MODE_CHECK
        from tasks.kibo.box import KiboBox
        from tasks.kibo.box_inspector import KIBO_RELEASE_BUTTON
        main = make(KiboBox, clock, 'KiboBox')
        monkeypatch.setattr(main, 'box_release_open', lambda: main.device.click(KIBO_RELEASE_BUTTON) or True)
        monkeypatch.setattr(main, 'box_release_close', lambda: main.device.click(RELEASE_MODE_CHECK))
        for _ in range(MANY):
            assert main.box_marks([], SimpleNamespace(houses={})) == ({}, set())


class TestGrowth:
    def test_vein(self, clock, monkeypatch):
        """A whole 源脉: 注能 fifteen times, 源脉蜕变 five times"""
        from tasks.kibo_grow import grow as module
        from tasks.kibo_grow.plan import species_by_name
        from tasks.kibo_planner import catalog
        main = make(module.KiboGrow, clock, 'KiboGrow')
        kibo = species_by_name('星云伊欧')
        nodes = catalog.starsoul_nodes(kibo)
        pressed = [0]

        def state(stage=0):
            i = pressed[0]
            return (nodes[i].group, {1: 'infuse', 2: 'break'}[nodes[i].type], i) if i < len(nodes) else (5, '', i)

        main.device.on_click = lambda button: pressed.__setitem__(0, pressed[0] + 1)
        main.plan = SimpleNamespace(stock={('currency', 2): 10 ** 9})
        monkeypatch.setattr(module, 'panel_changed', lambda before, after: before != after)
        monkeypatch.setattr(main, 'vein_panel', lambda: pressed[0])
        monkeypatch.setattr(main, 'vein_stable', state)
        monkeypatch.setattr(main, 'tab_set', lambda vein: None)
        monkeypatch.setattr(main, 'uni_read', lambda: 10 ** 9)
        monkeypatch.setattr(main, 'screen_settle', lambda *_: None)
        log = SimpleNamespace(add=lambda text: None)
        monkeypatch.setattr(main, 'vein_replaced', lambda owner, species: '')
        target = SimpleNamespace(starsoul=21, goal=SimpleNamespace(owner=''), final=kibo)
        assert main.vein_grow(target, kibo, log) == 20

    def test_mutation(self, clock, monkeypatch):
        from tasks.kibo_grow import grow as module
        main = make(module.KiboGrow, clock, 'KiboGrow')
        main.screen.add('MUTATION_BUTTON')
        rolls = [0]

        def roll(target):
            main.device.click(module.MUTATION_BUTTON)
            main.device.click(module.POPUP_BLANK)
            rolls[0] += 1
            return None, None

        class Stop:
            used, budget, reason = 0, 30, 'done'

            def __init__(self, budget, used):
                pass

            def next_roll(self, charges, owned, target):
                return self.used < 15

        monkeypatch.setattr(module, 'MutationStop', Stop)
        monkeypatch.setattr(module.OCR_MUTATION_CHARGES, 'ocr_single_line', lambda image: 15)
        monkeypatch.setattr(main, 'mutation_roll', roll)
        monkeypatch.setattr(module.KiboGrow, 'record', SimpleNamespace(load=dict, save=lambda data: None))
        target = SimpleNamespace(target_dna=[], goal=SimpleNamespace(owner=''), final=SimpleNamespace(cn=''))
        main.mutate(target, None, (), SimpleNamespace(add=lambda text: None))
        assert rolls == [15]

    @staticmethod
    def panels(module, moves=True):
        """A panel whose level goes up with every look, unless `moves` is False"""
        level = [1]

        def read():
            level[0] += moves
            return module.Panel(level=level[0], exp=0, total=1000, cells=[], uni=0, capped=False)
        return read

    @pytest.mark.parametrize('moves', [True, False])
    def test_feed(self, clock, monkeypatch, moves):
        """奇波喂食 of many kibo in a row: its fruits are opened and confirmed for each"""
        from tasks.grow import character
        from tasks.grow import kibo as module
        from tasks.grow.grow import Grow
        main = make(Grow, clock, 'Grow')
        read = self.panels(character, moves)
        monkeypatch.setattr(main, 'kibo_read', lambda: (read(), None))
        monkeypatch.setattr(main, 'fruit_open', lambda: main.device.click(module.FEED_BUTTON))
        monkeypatch.setattr(main, 'fruit_confirm', lambda: main.device.click(module.FEED_CONFIRM))
        monkeypatch.setattr(main, 'fruit_cells', lambda: [])
        monkeypatch.setattr(main, 'items_give', lambda plan, cells, minus: {self.item(): 1})
        monkeypatch.setattr(main, 'wants_more', lambda *_: False)

        def feed():
            for _ in range(MANY):
                main.kibo_feed(lambda panel: {self.item(): 1})
        if moves:
            feed()
        else:
            # Confirmed, and nothing eaten
            with pytest.raises(GameTooManyClickError):
                feed()

    @staticmethod
    def item():
        from tasks.grow.keywords import ExpItem
        return next(iter(ExpItem.instances.values()))

    def test_level_up(self, clock, monkeypatch):
        from tasks.grow import character as module
        from tasks.grow.grow import Grow
        main = make(Grow, clock, 'Grow')
        monkeypatch.setattr(main, 'level_panel_enter', lambda: None)
        monkeypatch.setattr(main, 'level_panel_close', lambda: None)
        monkeypatch.setattr(main, 'level_panel_read', self.panels(module))
        monkeypatch.setattr(main, 'items_give', lambda plan, cells, minus: {self.item(): 1})

        def confirm():
            main.device.click(module.LEVEL_CONFIRM)
            main.device.click(module.POPUP_BLANK)

        monkeypatch.setattr(main, 'level_confirm', confirm)
        # Four members with four rounds each
        for _ in range(4):
            main.character_level_up(lambda panel: {self.item(): 1})
        assert names(main).count('LEVEL_CONFIRM') == 16


class TestMapLevel:
    @pytest.mark.parametrize('takes', [1, 3, 0])
    def test_enable(self, clock, monkeypatch, takes):
        """12-22 06:16: 13 taps on 启用 in 40 s, none of them taken"""
        from tasks.trial import level as module
        main = make(module.MapLevel, clock, 'Explore')
        level = [1]
        main.screen.add('LEVEL_ENABLE')

        def click(button):
            if len(main.device.clicks) == takes:
                level[0] = 2
                main.screen.clear()
                main.screen.add('BIGMAP_GOTO_WORLD')

        main.device.on_click = click
        monkeypatch.setattr(main, 'map_level_get', lambda plane, skip_first_screenshot=True: level[0])
        monkeypatch.setattr(main, 'map_level_button', lambda: level[0])
        monkeypatch.setattr(main, 'map_level_selected', lambda: 2)
        monkeypatch.setattr(main, 'handle_level_guide', lambda: False)
        monkeypatch.setattr(main, 'is_level_page', lambda: 'LEVEL_ENABLE' in main.screen)
        assert main.map_level_set(100000, 2) is bool(takes)
        assert names(main) == ['LEVEL_ENABLE'] * (takes or module.LEVEL_TAPS)


class TestBigMap:
    @pytest.fixture
    def bigmap(self, clock, monkeypatch):
        from tasks.map.bigmap import bigmap as module
        main = make(module.BigMap, clock, 'Explore')
        main.teleport_locked, main.teleports_activated, main.teleport_missing = set(), set(), {}
        monkeypatch.setattr(main, 'ui_goto', lambda page: None)
        monkeypatch.setattr(main, 'ui_goto_main', lambda: main.device.click(module.MENU_CLOSE))
        monkeypatch.setattr(main, 'bigmap_zoom_changed', lambda: False)
        monkeypatch.setattr(main, 'bigmap_detail_close', lambda: main.device.click(module.BIGMAP_PANEL_CLOSE))
        return main

    @pytest.mark.parametrize('unlocked', [False, True])
    def test_nodes_checked_in_a_row(self, bigmap, monkeypatch, unlocked):
        from tasks.map.keywords import Teleport

        def select(teleport, prior=None):
            bigmap.device.click(one('BIGMAP_TELEPORT_NODE'))
            return True

        monkeypatch.setattr(bigmap, 'bigmap_plane_set', lambda plane: True)
        monkeypatch.setattr(bigmap, '_teleport_select', select)
        monkeypatch.setattr(bigmap, 'teleport_unlocked', lambda: unlocked)
        for _ in range(MANY):
            assert bigmap.teleport_activated(Teleport.find(1000001)) is unlocked

    def test_locked_nodes_in_a_row(self, bigmap, monkeypatch):
        # teleport() asks for them, the big map stays open
        from tasks.map.keywords import Teleport

        def select(teleport, prior=None):
            bigmap.device.click(one('BIGMAP_TELEPORT_NODE'))
            return True

        monkeypatch.setattr(bigmap, 'bigmap_plane_set', lambda plane: True)
        monkeypatch.setattr(bigmap, '_teleport_select', select)
        monkeypatch.setattr(bigmap, 'teleport_unlocked', lambda: False)
        for _ in range(MANY):
            assert bigmap.teleport(Teleport.find(1000001)) is False

    def test_node_that_does_not_open(self, bigmap, monkeypatch):
        # Three trials for each, nothing opens: given up node by node
        from tasks.map.keywords import Teleport
        node = Teleport.find(1000001)
        bigmap.screen.add('BIGMAP_GOTO_WORLD')
        monkeypatch.setattr(bigmap, 'bigmap_goto', lambda *_, **__: (640, 360))
        monkeypatch.setattr(bigmap, '_teleport_icon', lambda teleport, point: point)
        monkeypatch.setattr(bigmap, '_teleport_overlap', lambda teleport: False)
        for _ in range(8):
            assert bigmap._teleport_select(node) is False
        assert names(bigmap) == ['BIGMAP_TELEPORT_NODE'] * 24

    def test_map_not_on_the_world_map(self, bigmap, monkeypatch):
        # Asked for each node of a map that is not open yet
        from tasks.map.bigmap import bigmap as module
        from tasks.map.keywords import MapPlane
        bigmap.screen.update({'BIGMAP_GOTO_WORLD', 'WORLDMAP_CHECK'})
        there = {module.page_worldmap: module.BIGMAP_GOTO_WORLD, module.page_bigmap: module.WORLDMAP_BACK}
        monkeypatch.setattr(bigmap, 'ui_goto', lambda page: bigmap.device.click(there[page]))
        monkeypatch.setattr(bigmap, 'bigmap_open', lambda: None)
        monkeypatch.setattr(bigmap, 'bigmap_plane', lambda: None)
        monkeypatch.setattr(bigmap, '_worldmap_entry', lambda plane: None)
        for _ in range(MANY):
            assert bigmap.bigmap_plane_set(MapPlane.find(101000)) is False


class TestExplore:
    def test_reward_tiers(self, clock, monkeypatch):
        """山谷秘藏: the next tier moves to the card just claimed"""
        from tasks.base.ui import UI
        from tasks.explore import panel as module
        main = make(UI, clock, 'Explore')
        state = {'left': 8, 'popup': False}

        def click(button):
            if button.name == 'EXPLORE_CARD':
                state.update(left=state['left'] - 1, popup=True)
            elif button.name == str(module.EXPLORE_REWARD_BLANK_TAP):
                state.update(popup=False)

        main.device.on_click = click
        monkeypatch.setattr(module, '_open_explore_panel_from_bigmap', lambda wc, pid: True)
        monkeypatch.setattr(module, 'match_region_by_name', lambda pid, title: None)
        monkeypatch.setattr(module.OCR_EXPLORE_REGION_TITLE, 'ocr_single_line', lambda image: '')
        monkeypatch.setattr(module.OCR_CLICK_BLANK, 'ocr_single_line',
                            lambda image: '点击空白处关闭' if state['popup'] else '')
        monkeypatch.setattr(module, 'find_claimable_explore_reward_card',
                            lambda image: one('EXPLORE_CARD') if state['left'] else None)
        monkeypatch.setattr(main, 'ui_goto_main', lambda: None)
        assert module.claim_explore_rewards(main, 100000) == 8

    def test_rotary(self, clock, monkeypatch):
        """The rotary pillar with four places a ring takes up to 63 turns, one ring three times out of four"""
        from tasks.base.ui import UI
        from tasks.explore.minigames import altar, runner
        main = make(UI, clock, 'Explore')
        monkeypatch.setattr(main, 'is_in_main', lambda: True, raising=False)
        monkeypatch.setattr(main, 'minimap', SimpleNamespace(position=None), raising=False)
        for name in ('_walk', '_open_rings', '_active'):
            monkeypatch.setattr(altar, name, lambda *_, **__: True)
        monkeypatch.setattr(altar, '_press', lambda ui, pos, labels, layer: ui.device.click(one(str(layer))) or True)
        monkeypatch.setattr(runner.OCR_MG_INTERACT, 'detect_and_ocr',
                            lambda image: [SimpleNamespace(ocr_text=ring) for ring in altar.RINGS])
        path = altar.T14_PILLAR_HAMILTONIAN_4
        assert altar._rotary(main, SimpleNamespace(id=10203), (0., 0., 0.), path) == 'exhausted'
        assert names(main) == [str(layer) for layer in path] and len(path) == 63

    def test_puzzle_grid(self, clock, monkeypatch):
        # 奇波解谜网格 that closes at the seventh round
        from tasks.explore import collectibles as module
        main = make(module.WorldCollectibles, clock, 'Explore')
        monkeypatch.setattr(module.OCR_PUZZLE_GRID_EDITOR, 'ocr_single_line', lambda image: '')
        monkeypatch.setattr(main, 'is_in_main', lambda: len(main.device.keys) >= 7)
        assert main._close_puzzle_grid()
        assert len(main.device.keys) == 7


class TestHome:
    @pytest.fixture
    def home(self, clock):
        from tasks.home.home import Home
        return make(Home, clock, 'Home')

    def test_ranch_boxes_without_a_scrollbar(self, home, monkeypatch):
        """A box too short to scroll keeps the drags that did not move it, at its top and at its end"""
        from tasks.home import ranch as module
        box = [0]
        monkeypatch.setattr(home, 'ranch_box', lambda: f'奇波小屋{box[0]}号')
        monkeypatch.setattr(home, 'wait_until_stable', lambda *_, **__: None)

        def click(button):
            if button.name == 'RANCH_BOX_NEXT':
                box[0] += 1

        home.device.on_click = click
        for _ in range(MANY):
            module.RANCH_GRID_DRAG.drag(home, forward=True)
            module.RANCH_GRID_DRAG.drag(home, forward=False)
            home.ranch_box_next()
        assert box == [MANY]

    def test_ranch_filled(self, home, monkeypatch):
        from tasks.home import ranch as module
        used = [0]
        monkeypatch.setattr(home, 'ranch_pool', lambda: (used[0], 30))
        monkeypatch.setattr(home, 'wait_until_stable', lambda *_, **__: None)
        home.device.on_click = lambda button: used.__setitem__(0, used[0] + 1)
        kibo = SimpleNamespace(tile=(300, 200), name='苗鸡')
        for _ in range(MANY):
            module.RANCH_GRID_DRAG.drag(home, forward=False)
            assert home.ranch_tap(kibo, 1)

    def test_strip(self, clock):
        """Forty stacks: seven drags to the end of the strip and back, more than once"""
        from tasks.home.home import Home

        class Strip(GuardDevice, SimList):
            def __init__(self, clock):
                self.click_record = collections.deque(maxlen=30)
                SimList.__init__(self, clock, view=(150, 560, 1130, 660), rows=60, pitch=88, vertical=False)

            def drag(self, p1, p2, point_random=(-10, -10, 10, 10), name='DRAG', slow=False):
                self.guard(name)
                SimList.drag(self, p1, p2, name=name)

        main = make(Home, clock, 'Home', device=Strip(clock))
        view = main.device.view
        assert main.device.max_offset > 6 * 680
        for _ in range(7):
            assert main.strip_drag(view)
        for _ in range(7):
            main.strip_drag(view, forward=False)
        for _ in range(7):
            assert main.strip_drag(view)

    def test_nodes_learnt(self, home, monkeypatch):
        """An account with many 心得点 learns a dozen nodes in a row"""
        points = [30]
        home.screen.add('TECH_LEARN')

        def learn(button):
            if button.name == 'TECH_LEARN':
                points[0] -= 1
                home.screen.discard('TECH_LEARN')

        home.device.on_click = learn
        monkeypatch.setattr(home, 'tech_points', lambda: points[0])
        monkeypatch.setattr(home, 'handle_reward', lambda: False)
        monkeypatch.setattr(home, 'tech_panel_close', lambda: None)
        for _ in range(MANY):
            home.screen.add('TECH_LEARN')
            assert home.tech_learn_node(SimpleNamespace(cn='采矿减耗I'))

    def test_nodes_that_do_not_open(self, home, monkeypatch):
        """A red dot on what is no node, looked at twice a walk"""
        from tasks.home import tech as module
        dot = ClickButton((612, 367, 622, 377), name='TECH_NODE_612_367')

        def tech_open(button):
            home.device.click(button)
            home.device.click(button)
            home.device.click(module.TECH_PANEL_CLOSE)
            home.device.click(module.TECH_PANEL_CLOSE)

        monkeypatch.setattr(home, 'tech_place', lambda tab, offset: True)
        monkeypatch.setattr(home, 'tech_tab_selected', lambda tab: tab == 2)
        monkeypatch.setattr(home, 'tech_tab_dot', lambda tab: tab == 2)
        monkeypatch.setattr(home, 'tech_dots', lambda: [dot])
        monkeypatch.setattr(home, 'tech_open', tech_open)
        monkeypatch.setattr(module.TECH_DRAG, 'offset', None)
        monkeypatch.setattr(module.TECH_DRAG, 'drag', lambda main: False)
        for _ in range(8):
            assert home.tech_walk() == ({}, 0)

    def test_eggs(self, clock, monkeypatch):
        """Hatcheries with four eggs each, the panel selects the next one: 完成孵化 and the page of the kibo, in turn"""
        from tasks.home import hatch as module
        from tasks.home.home import HomeHatchTask
        home = make(HomeHatchTask, clock, 'HomeHatch')
        eggs = [0]

        def click(button):
            home.screen.clear()
            if button.name == 'HATCH_COLLECT':
                home.screen.add('SHOWCASE_CLOSE')
            else:
                home.screen.add('HATCH_COLLECT')
                eggs[0] -= 1

        home.device.on_click = click
        monkeypatch.setattr(home, 'hatch_ready_rows', lambda: eggs[0])
        monkeypatch.setattr(home, 'hatch_showcase_note', lambda: None)
        monkeypatch.setattr(home, 'on_page', lambda page: 'SHOWCASE_CLOSE' not in home.screen)
        monkeypatch.setattr(module.OCR_HATCH_TOAST, 'ocr_single_line', lambda image: '')
        for _ in range(4):
            eggs[0] = 4
            home.screen.add('HATCH_COLLECT')
            assert home.hatch_collect() == 4
        assert names(home) == ['HATCH_COLLECT', 'SHOWCASE_CLOSE'] * 16

    @pytest.mark.parametrize('new, last', [(None, False), (2, False), (2, True)])
    def test_eggs_while_the_last_places_are_kept(self, clock, monkeypatch, new, last):
        """Each hatched egg is looked at once, only the one of a new species is taken, the last place stays free"""
        from tasks.home import hatch as module
        from tasks.home.home import HomeHatchTask
        home = make(HomeHatchTask, clock, 'HomeHatch')
        rows, card, looks = [0, 1, 2, 3], [0], []

        def click(button):
            home.screen.clear()
            if button.name == 'HATCH_COLLECT':
                rows.remove(card[0])
                home.screen.add('SHOWCASE_CLOSE')
            else:
                card[0] = rows[0] if button.name == 'SHOWCASE_CLOSE' else int(button.area[1] / 65)
                home.screen.add('HATCH_COLLECT')

        def room():
            looks.append(card[0])
            return card[0] == new

        home.device.on_click = click
        home.screen.add('HATCH_COLLECT')
        monkeypatch.setattr(home, 'match_multi', lambda *args, **kwargs: [
            ClickButton((150, row * 65, 345, row * 65 + 60), name='HATCH_READY') for row in rows])
        monkeypatch.setattr(home, 'hatch_room_for_egg', room)
        monkeypatch.setattr(home, 'hatch_showcase_note', lambda: None)
        monkeypatch.setattr(home, 'on_page', lambda page: 'SHOWCASE_CLOSE' not in home.screen)
        monkeypatch.setattr(module.OCR_HATCH_TOAST, 'ocr_single_line', lambda image: '')
        monkeypatch.setattr(module, 'kibo_room_special', lambda config: last and new not in rows)
        for _ in range(4 if new is None else 1):
            looks.clear()
            card[0] = 0
            assert home.hatch_collect() == (new is not None)
        # With the last place left the others are not looked at
        assert looks == ([0, 0, 1, 2, 3] if new is None else [0, 0, 1, 2, 0] + [0, 1, 3] * (not last))
        assert names(home).count('HATCH_COLLECT') == (new is not None)

    @pytest.mark.parametrize('fades', [True, False])
    def test_finished_goods(self, home, monkeypatch, fades):
        """The basket of a row that does not go: left alone after twice the rows of the queue, no restart"""
        rows = [4]

        def click(button):
            rows[0] -= fades

        home.device.on_click = click
        monkeypatch.setattr(home, 'panel_finished_rows', lambda: [one('COOK_FINISHED')] * rows[0])
        monkeypatch.setattr(home, 'ui_additional', lambda: False)
        assert home.panel_collect() == (4 if fades else 8)

    def test_recipes_not_in_a_short_list(self, home, monkeypatch):
        monkeypatch.setattr(home, 'panel_selected', lambda name: False)
        monkeypatch.setattr(home, 'panel_tab', lambda tab, tabs: None)
        monkeypatch.setattr(home, '_panel_known_cell', lambda name, grid: None)
        monkeypatch.setattr(home, 'panel_recipe_cell', lambda name, grid: None)
        for i in range(MANY):
            assert not home.panel_select(f'recipe {i}')

    def test_buildings_not_in_a_short_list(self, home, monkeypatch):
        from tasks.home import building as module
        monkeypatch.setattr(home, 'building_goto', lambda building: None)
        monkeypatch.setattr(home, 'building_layout', lambda: SimpleNamespace(save=lambda: None))
        monkeypatch.setattr(home, 'building_view_scan', lambda **_: ([], []))
        monkeypatch.setattr(module.BUILDING_LIST_DRAG, 'offset', None)
        # Nothing covers the list
        home.screen.add('BUILDING_CHECK')
        for _ in range(MANY):
            assert home.building_find(SimpleNamespace(cn='烹饪锅')) is None


class TestTeam:
    def test_member_that_does_not_stay(self, clock, monkeypatch):
        """快捷编队: the slot and the card of the member are tapped in turn, the slot never shows her"""
        from tasks.tool import team as module
        main = make(module.TeamSet, clock, 'TeamSet')
        card = SimpleNamespace(name='岚岚', button=one('TEAM_CARD'), slot=0, row=0, col=0)
        monkeypatch.setattr(main, 'team_cards_read', lambda names: [card])
        monkeypatch.setattr(main, 'team_badge_read', lambda card: 0)
        monkeypatch.setattr(main, 'team_settle', lambda second: None)
        assert not main.team_fill(['岚岚'])
        assert names(main) == ['TEAM_SLOT_1', 'TEAM_CARD'] * module.TEAM_SLOT_TRIES

    def test_kibo_skill_without_a_cast(self, clock, monkeypatch):
        # Its ring is full and stays full, for all members that are looked at
        from tasks.kibo_skill import skill as module
        main = make(module.KiboSkill, clock, 'KiboSkill')
        monkeypatch.setattr(module, 'ring_fill', lambda image, center, radius: 1.)
        for _ in range(6):
            assert main.skill_cast() is False


class TestKiboDuel:
    def test_duelist_that_stays_selected(self, clock, monkeypatch):
        """The panel does not go with the back key: the timeout leaves the map to ui_goto_main(), no restart"""
        from tasks.kiboduel.kiboduel import KiboDuel
        main = make(KiboDuel, clock, 'KiboDuel')
        main.screen.add('DUEL_MAP_CHECK')
        left = []
        monkeypatch.setattr(main, 'duel_map_guide_deselect', lambda: False)
        monkeypatch.setattr(main, 'ui_goto_main', lambda: left.append(1))
        main.duel_map_leave()
        assert left == [1] and len(main.device.keys) >= 6

    @pytest.mark.parametrize('way, flicker', [
        ('ui_goto', 0), ('leave', 0), ('claim', 0), ('ui_goto', 7), ('ui_goto', 10), ('ui_goto', 14)])
    def test_panel_that_nothing_closes(self, clock, monkeypatch, way, flicker):
        """
        The page graph taps at the covered return arrow, handle_duel_panel() presses the back key and taps the free map:
        three buttons in turn, which the record would never take for a stuck screen. `flicker`: every so many seconds
        the title is missing for one look, which starts the tries anew
        """
        from tasks.base.page import page_duel_center
        from tasks.kiboduel.kiboduel import KiboDuel
        main = make(KiboDuel, clock, 'KiboDuel')
        main.screen |= {'DUEL_MAP_CHECK', 'DUEL_REGION_CHECK'}
        # Minutes go by until the guard steps in
        main.device.screenshot_cost = 1.
        now = clock.now

        def screenshot():
            assert clock.now - now < 300, f'no end: {collections.Counter(names(main) + main.device.keys)}'
            missing = flicker and int(clock.now - now) % flicker == flicker - 1
            (main.screen.discard if missing else main.screen.add)('DUEL_MAP_CHECK')
            return GuardDevice.screenshot(main.device)

        monkeypatch.setattr(main.device, 'screenshot', screenshot)
        with pytest.raises(GameTooManyClickError):
            if way == 'ui_goto':
                main.ui_goto(page_duel_center)
            elif way == 'leave':
                main.duel_map_leave()
            else:
                main.duel_region_claim()


    @pytest.mark.parametrize('cost', [1.3, 2.])
    def test_showcase_that_stays(self, clock, monkeypatch, cost):
        """
        Its X, seen or tapped where it should be, and the covered return arrow every 4 s: neither six of each nor
        twelve of one in fifteen
        """
        from tasks.base.page import page_duel_center
        from tasks.kiboduel.kiboduel import KiboDuel
        main = make(KiboDuel, clock, 'KiboDuel')
        main.screen |= {'DUEL_MAP_CHECK', 'MENU_BACK', 'KIBO_EXCHANGE_CHECK', 'KIBO_EXCHANGE_CLOSE'}
        main.device.screenshot_cost = cost
        start = clock.now
        screenshot = main.device.screenshot

        def look():
            assert clock.now - start < 300, f'no end: {collections.Counter(names(main))}'
            return screenshot()

        monkeypatch.setattr(main.device, 'screenshot', look)
        with pytest.raises(GameTooManyClickError):
            main.ui_goto(page_duel_center)


class TestSimHunts:
    def test_vouchers_that_are_shut(self, clock, monkeypatch):
        """Six tries for each voucher of the guild, seven vouchers"""
        from tasks.event.sim import shop as module
        from tasks.event.sim.sim import EventSim
        main = make(EventSim, clock, 'EventSim')
        goods = {i: {'kind': module.KIND_VOUCHER, 'order': i} for i in range(1, 8)}
        monkeypatch.setattr(main, 'sim', SimpleNamespace(goods=goods), raising=False)
        monkeypatch.setattr(main, 'sim_hunts_over', lambda: set())
        monkeypatch.setattr(main, 'image_color_count', lambda *_, **__: False)
        monkeypatch.setattr(main, 'image_crop', lambda area: np.array([0, 200]))
        monkeypatch.setattr(main, 'sim_hunt_shown', lambda: None)
        monkeypatch.setattr(main, 'sim_hunt_choice',
                            lambda: next((i for i in goods if i not in main.sim_hunts_shut), None))
        main.sim_hunts_shut, main.sim_hunts_done, main.sim_hunt_tries = set(), set(), 0
        main.sim_hunted = main.sim_hunting = False
        main.sim_guild_close = 0
        main.sim_guild_timer = Timer(0)
        while len(main.sim_hunts_shut) < 7:
            main.sim_on_guild()
            clock.tick(0.5)
        assert names(main) == ['SIM_HUNT'] * 42


class TestLogin:
    @pytest.fixture
    def login(self, clock, monkeypatch):
        from tasks.login.login import Login
        from tasks.tool import game_settings
        main = make(Login, clock, 'Freebies')
        monkeypatch.setattr(main, 'is_in_main', lambda: 'MAIN' in main.screen)
        monkeypatch.setattr(main, 'dialog_text', lambda: '')
        for name in ('handle_dorm', 'handle_channel_sdk_login', 'ui_additional', 'handle_login_dialog'):
            monkeypatch.setattr(main, name, lambda *_: False)
        for name, value in (('app_is_running', True), ('stuck_record_clear', None)):
            monkeypatch.setattr(main.device, name, lambda value=value: value, raising=False)
        monkeypatch.setattr(game_settings, 'ensure_game_settings_calibrated_once', lambda *_: None)
        main.screen.update({'LOGIN_DOWNLOAD_FAILED', 'LOGIN_DOWNLOAD_RETRY'})
        return main

    def test_download_on_a_bad_line(self, login, clock, monkeypatch):
        """It breaks off every minute, a retry each time, and gets on in between"""
        failed = {'LOGIN_DOWNLOAD_FAILED', 'LOGIN_DOWNLOAD_RETRY'}
        since = [clock.now]

        def click(button):
            login.screen.clear()
            since[0] = clock.now

        def progress():
            if len(login.device.clicks) >= 15:
                login.screen.add('MAIN')
            elif clock.now - since[0] > 50:
                login.screen.update(failed)
            return f'{clock.now - 1000:.0f} MB'

        login.device.on_click = click
        monkeypatch.setattr(login, 'update_progress', progress)
        assert login.handle_app_login()
        assert names(login) == ['LOGIN_DOWNLOAD_RETRY'] * 15

    def test_download_that_never_starts(self, login, monkeypatch):
        monkeypatch.setattr(login, 'update_progress', lambda: '')
        with pytest.raises(GameTooManyClickError, match='LOGIN_DOWNLOAD_RETRY'):
            login.handle_app_login()
