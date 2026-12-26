import os

import pytest
from alasio.base.image.imfile import image_load
from alasio.testing.screenshot import image

from assets.base.page.asset import MAIN_CHAT, MAIN_GOTO_ACTIVITY, MAIN_GOTO_MENU, MENU_BACK, MENU_CLOSE
from module.base.button import get_button
from module.config.config import Config
from tasks.base.page import page_main, page_menu, page_quest
from tasks.base.ui import CLOSE_AGAIN, UI
from tasks.login.login import Login
from tests.sim import GuardDevice, SimDevice


class TestPage:
    @image('base/world_night.webp')
    def test_world_night(self, main: UI):
        assert main.is_in_main()
        assert main.ui_get_current_page() == page_main

    @image('base/world_day.webp')
    def test_world_day(self, main: UI):
        assert main.is_in_main()
        assert main.ui_get_current_page() == page_main

    @image('base/world_white_rock.webp')
    def test_world_white_rock(self, main: UI):
        # Half of the menu icon lies on a white rock, 0.746: she stood there until the task ended as stuck
        assert not main.appear(MAIN_GOTO_MENU, similarity=0.76)
        assert main.is_in_main()

    @image('base/world_white_rock.webp')
    def test_world_white_rock_under_a_popup(self, main: UI):
        main.device.image = (main.device.image * 0.5).astype('uint8')
        assert not main.is_in_main()

    @image('base/guide_open_map.webp')
    def test_guide_over_the_world(self, main: UI):
        # The HUD is dimmed, the bright ring of the guide runs through the menu icon: taps go nowhere here
        assert main.appear(MAIN_GOTO_MENU, similarity=0.6)
        assert main.appear(MAIN_CHAT) and main.appear(MAIN_GOTO_ACTIVITY)
        assert not main.is_in_main()

    @image('home/dorm_hud.webp')
    def test_dorm_has_the_other_two_icons(self, main: UI):
        assert main.appear(MAIN_CHAT) and main.appear(MAIN_GOTO_ACTIVITY)
        assert not main.is_in_main()

    @image('base/menu.webp')
    def test_menu(self, main: UI):
        assert not main.is_in_main()
        assert main.ui_get_current_page() == page_menu

    @image('combat/result_weekly.webp')
    def test_result_is_not_a_page(self, main: UI):
        assert not main.is_in_main()
        assert not main.ui_page_appear(page_menu)


class TestUnknownPage:
    @image('base/menu_more.webp')
    def test_return_arrow(self, main: UI):
        assert not main.appear(MENU_CLOSE)
        assert main.appear(MENU_BACK)
        # The arrow of this page is at the lower left of the usual spot, the click area follows the match
        x1, y1, x2, y2 = get_button(MENU_BACK).button
        assert 1190 <= x1 and x2 <= 1245 and 25 <= y1 and y2 <= 75

    @image('crisis/catalog_tier3.webp')
    def test_return_arrow_over_scene(self, main: UI):
        # The daytime sky behind the arrow, no template with a baked background matches it
        assert not main.appear(MENU_BACK)
        assert main.match_white(MENU_BACK)
        assert main.handle_ui_back()

    @image('weekly/catalog.webp')
    def test_return_arrow_on_light_page(self, main: UI):
        assert main.handle_ui_back()

    @image('base/world_day.webp')
    def test_no_return_arrow_on_world(self, main: UI):
        assert not main.handle_ui_back()
        assert not main.handle_ui_close()

    @image('freebies/journey_nothing.webp')
    def test_close_x_over_bright_scene(self, main: UI):
        # Bright starry/3D background behind the white top-right X (like 投食点 / 星之旅录 where baked luma < 0.85)
        assert not main.appear(MENU_CLOSE)
        assert main.match_white(MENU_CLOSE)
        assert main.handle_ui_close()

    @image('base/popup_confirm.webp')
    def test_confirm_dialog(self, main: UI):
        assert not main.appear(MENU_CLOSE)
        assert not main.appear(MENU_BACK)
        assert not main.ui_additional(), 'a confirm dialog is only answered where a task expects it'
        assert main.handle_popup_cancel()


class TestPopup:
    @image('base/popup_get_reward.webp')
    def test_get_reward(self, main: UI):
        assert main.handle_reward()
        assert main.ui_additional() is False, 'the interval blocks a second click on the same screenshot'

    @image('base/world_night.webp')
    def test_no_popup_on_world(self, main: UI):
        assert not main.ui_additional()


class TestLogin:
    @image('login/title.webp')
    def test_title(self, main: Login):
        from assets.login.asset import LOGIN_AGE_RATING, LOGIN_START
        assert main.appear(LOGIN_AGE_RATING)
        assert main.appear(LOGIN_START)
        assert not main.is_in_main()

    @image('login/title_2.webp')
    def test_title_without_start_label(self, main: Login):
        from assets.login.asset import LOGIN_AGE_RATING
        assert main.appear(LOGIN_AGE_RATING)


class TestTraining:
    @image('base/training.webp')
    def test_training(self, main: UI):
        # 委托 > 入门训练: its return arrow is not MENU_BACK, the page has its own link back to the commissions
        from assets.training.asset import TRAINING_BACK
        from tasks.base.page import page_commission, page_training
        assert not main.appear(MENU_BACK)
        assert not main.appear(MENU_CLOSE)
        assert main.ui_get_current_page() == page_training
        assert main.appear(TRAINING_BACK)
        assert page_training.links[page_commission] == TRAINING_BACK


class TestClickRecordCheck:
    def test_checks_most_recent_15_clicks_not_oldest(self):
        import collections
        import pytest
        from module.device.device import StuckAndClickMixin
        from module.exception import GameTooManyClickError

        device = StuckAndClickMixin()
        device.click_record = collections.deque(maxlen=30)
        # 15 normal clicks followed by 12 stuck clicks must fail on the 12th stuck click
        for i in range(15):
            device.click_record_add(f'OK_{i}')
            device.click_record_check()
        for _ in range(11):
            device.click_record_add('STUCK_BTN')
            device.click_record_check()
        with pytest.raises(GameTooManyClickError):
            device.click_record_add('STUCK_BTN')
            device.click_record_check()

    def test_old_alternating_clicks_do_not_trigger_delayed_crash(self):
        import collections
        from module.device.device import StuckAndClickMixin

        device = StuckAndClickMixin()
        device.click_record = collections.deque(maxlen=30)
        # Historical 6-pair alternating block followed by 4+ unrelated clicks sits in
        # the oldest 15 slots ([0..14]), not in the most recent 15 slots: subsequent
        # clicks on another page must not fire a delayed GameTooManyClickError.
        for _ in range(6):
            device.click_record.append('EVENT_TAB')
            device.click_record.append('EVENT_CONTENT_DRAG')
        device.click_record.extend(['MENU_CLOSE', 'MENU_GOTO_CODEX', 'MENU_CLOSE', 'MENU_GOTO_SHOP'])
        for i in range(18):
            device.click_record_add(f'SHOP_{i}')
            device.click_record_check()


class Closing(SimDevice):
    """The menu over the world: its X takes `seconds`, 角色 opens where the X was. The first `lost` taps do nothing"""

    def __init__(self, clock, seconds, lost=0):
        root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        self.menu, self.world = (image_load(os.path.join(root, 'collection', 'base', name))
                                 for name in ('menu.webp', 'world_day.webp'))
        self.seconds, self.lost, self.tapped = seconds, lost, 0.
        super().__init__(clock)

    def render(self):
        return self.world if self.tapped and self.clock.now - self.tapped >= self.seconds else self.menu

    def on_click(self, button):
        self.lost -= 1
        if self.lost < 0:
            self.tapped = self.tapped or self.clock.now


class TestClose:
    @pytest.mark.parametrize('seconds, lost, taps', [(.9, 0, 1), (5.6, 0, 1), (.9, 1, 2)])
    def test_no_second_tap_on_a_late_picture(self, clock, seconds, lost, taps):
        """Live 12-24: the world came 5.6 s after the tap, the second one after 4.8 s opened 角色"""
        device = Closing(clock, seconds, lost)
        start = clock.now
        main = UI(Config('template'), device=device)
        main.ui_goto(page_main)
        assert [button.name for button in device.clicks] == ['MENU_CLOSE'] * taps
        # An upper limit, no wait: on as soon as the world shows
        assert clock.now - start < seconds + 2 + lost * (CLOSE_AGAIN + 1)


class DeafCloud(GuardDevice):
    """A cloud game that shows the world and takes no tap until its input is connected anew"""

    def __init__(self, clock, is_cloud_web=True):
        root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        self.world, self.quests = (image_load(os.path.join(root, 'collection', name))
                                   for name in ('base/world_day.webp', 'story/journal_side.webp'))
        self.is_cloud_web, self.recovered, self.opened = is_cloud_web, 0, False
        super().__init__(clock)

    def render(self):
        return self.quests if self.opened else self.world

    def on_click(self, button):
        # Another client hears the fourth tap
        self.opened = self.recovered > 0 or not self.is_cloud_web and len(self.clicks) >= 4

    def recover_input_stream(self):
        self.recovered += 1
        return 'reconnected'


class TestDeafCloud:
    @pytest.mark.parametrize('cloud, recovered, taps', [(True, 1, 4), (False, 0, 4)])
    def test_input_is_recovered_once(self, clock, cloud, recovered, taps):
        device = DeafCloud(clock, is_cloud_web=cloud)
        UI(Config('template'), device=device).ui_goto(page_quest)
        assert device.recovered == recovered
        assert [button.name for button in device.clicks] == ['MAIN_GOTO_QUEST'] * taps

    def test_a_failed_recovery_is_tried_once_more(self, clock):
        device = DeafCloud(clock)
        results = ['error', 'reconnected']

        def recover():
            result = results.pop(0)
            device.recovered += result == 'reconnected'
            return result
        device.recover_input_stream = recover
        UI(Config('template'), device=device).ui_goto(page_quest)
        assert not results and len(device.clicks) == 7
