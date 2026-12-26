from alasio.base.timer import Timer
from alasio.logger import logger

from assets.base.page.asset import MAIN_CHAT, MAIN_GOTO_ACTIVITY, MAIN_GOTO_MENU, MENU_BACK, MENU_CLOSE
from assets.grow.soul.asset import SOUL_CLOSE, SOUL_TITLE
from assets.home.sale.asset import SALE_REPORT_CLOSE
from assets.home.scene.asset import DORM_CHECK
from assets.map.control.asset import MOUNT_ROULETTE_CHECK
from module.base.button import get_button
from module.exception import FieldCombatBlockedError, GameNotRunningError, GameStuckError
from module.ocr.ocr import Ocr
from tasks.base.page import Page, page_commission, page_home, page_main, page_menu, page_quest, page_team
from tasks.base.rescue import RescueHandler

# Seconds before the X or the return arrow of a page over the world is tapped again, if that page still shows: the loop
# goes on as soon as the world does, 0.9 s after the tap and 5.6 s at most (1,167 of December, 13 needed a second tap).
# A tap when it is there already hits the icon 角色 under it: live 12-24 the first one took 5.6 s, the second one after
# 4.8 s opened that page
CLOSE_AGAIN = 8


class UI(RescueHandler):
    ui_current: Page

    def ui_page_appear(self, page, interval=0):
        """
        Args:
            page (Page):
            interval:
        """
        if page == page_main:
            return self.is_in_main(interval=interval)
        if isinstance(page.check_button, (list, tuple)):
            return any(self.appear(button, interval=interval) for button in page.check_button)
        return self.appear(page.check_button, interval=interval)

    def is_in_main(self, interval=0):
        """
        Returns:
            bool: If on the world HUD, where the character can move
        """
        if not self.appear(MAIN_GOTO_MENU, interval=interval):
            # Under bright purple canopies or active scan rings MAIN_GOTO_MENU luma drops to ~0.79-0.84 while
            # MAIN_CHAT at the bottom-left stays >0.91 (non-world screens score <=0.32 on MAIN_GOTO_MENU)
            # A white rock behind half of the icon: 0.746, and she stands still, so nothing changes until the task ends
            # as stuck (live 12-27). With the gift icon at the top right as well 0.6 is enough (of 61,000 frames no page
            # with all three has more than 0.52), if both are bright: a guide dims the HUD and its bright ring round the
            # minimap runs through the menu icon, 0.607.
            if not (self.appear(MAIN_CHAT) and (
                    self.appear(MAIN_GOTO_MENU, similarity=0.76, interval=interval)
                    or (self.appear(MAIN_GOTO_ACTIVITY)
                        and all(self.image_color_count(icon, color=(255, 255, 255), threshold=180, count=300)
                                for icon in (MAIN_CHAT, MAIN_GOTO_ACTIVITY))
                        and self.appear(MAIN_GOTO_MENU, similarity=0.6, interval=interval)))):
                return False
        # A template matches whatever the brightness is, the HUD dimmed under a
        # popup is not the main page: the glyph has to be bright
        if not self.image_color_count(MAIN_GOTO_MENU, color=(255, 255, 255), threshold=180, count=150):
            return False
        # Mount roulette is a translucent overlay on top of the main HUD where movement is blocked
        if self.appear(MOUNT_ROULETTE_CHECK):
            return False
        return True

    def is_known_screen(self):
        return any(self.ui_page_appear(page) for page in Page.iter_pages() if page.check_button is not None)

    def ui_rescue_main(self, timeout=15):
        """
        After a task got stuck: leave whatever it was stuck on, which saves the restart of the game.

        Returns:
            bool: If one of the clicks here led to page_main. A game that shows page_main from the start does not
                count: it may be frozen, only a click that is answered shows that it is not.
        """
        from tasks.combat.enemy import enemy_bars
        logger.hr('UI rescue', level=2)
        self.rescue_reset(wait=0, back_wait=8)
        clicked = False
        for _ in self.loop(skip_first=False, timeout=timeout):
            if self.is_in_main():
                if clicked and enemy_bars(self.device.image):
                    logger.info('Enemies around, the restart ends the fight')
                    return False
                if clicked:
                    logger.info('Back on page_main, no restart needed')
                return clicked
            if self.is_catching():
                break
            if self.ui_additional() or self.ui_rescue(known=True):
                clicked = True
        logger.info('No way out found')
        return False

    def handle_dorm(self):
        """
        A dorm (宿舍) HUD has no menu button and is no page_main: leave it into the open world.

        Returns:
            bool: If left
        """
        if not self.appear(DORM_CHECK):
            return False
        from tasks.home.scene import HomeScene
        logger.info('In a dorm, leave it')
        scene = self if isinstance(self, HomeScene) else HomeScene(config=self.config, device=self.device)
        scene.dorm_leave()
        return True

    def ui_get_current_page(self, skip_first_screenshot=True):
        """
        Args:
            skip_first_screenshot:

        Returns:
            Page:

        Raises:
            GameNotRunningError:
            GameStuckError: If the page stays unknown
        """
        logger.info('UI get current page')
        app_checked = False
        timeout = Timer(15, count=30).start()
        self.rescue_reset(back_wait=10)
        for _ in self.loop(skip_first=skip_first_screenshot and self.device.has_cached_screenshot()):
            # End
            if timeout.reached():
                break

            # Known pages
            for page in Page.iter_pages():
                if page.check_button is None:
                    continue
                if self.ui_page_appear(page=page):
                    logger.attr('UI', page.name)
                    self.ui_current = page
                    return page

            # A page on its way, the seconds of an unknown one do not run. One that never comes ends in the stuck check
            if self.is_loading():
                timeout.reset()
                self.rescue_reset(back_wait=10)
                continue

            # Unknown page but able to handle
            logger.info('Unknown ui page')
            if self.ui_additional():
                timeout.reset()
                continue
            # A confirm dialog nobody asked for, e.g. 是否要进入家园 after a misclick
            if self.handle_popup_cancel():
                timeout.reset()
                continue
            # Most full screen pages have the same X at the top right, sub pages have a return arrow there,
            # closing them one by one ends on a known page
            if self.handle_ui_close():
                timeout.reset()
                continue
            if self.handle_ui_back():
                timeout.reset()
                continue
            # The 财报 over 货品出售 has a round X of its own (12-21: Home left it open, HomeCook knew no page)
            if self.appear_then_click(SALE_REPORT_CLOSE, interval=2):
                timeout.reset()
                continue
            # 冒险地图 (exploration detail view opened from bigmap) has no top-right X: BACK exits to bigmap
            if self.handle_adventure_map():
                timeout.reset()
                continue
            if self.handle_dorm():
                timeout.reset()
                continue
            if self.ui_rescue():
                timeout.reset()
                continue

            if not app_checked:
                app_checked = True
                if not self.device.app_is_running():
                    raise GameNotRunningError('Game not running')

        # Unknown page. The scheduler restarts the game and reruns the task,
        # a page that survives restarts ends in a request for human takeover.
        logger.warning('Unknown ui page')
        logger.attr('EMULATOR__SCREENSHOT_METHOD', self.config.Emulator.ScreenshotMethod)
        logger.attr('EMULATOR__CONTROL_METHOD', self.config.Emulator.ControlMethod)
        logger.warning(f'Supported page: {[str(page) for page in Page.iter_pages()]}')
        logger.warning('Supported page: Any page with an X or a return arrow at the upper-right')
        raise GameStuckError('Unknown ui page')

    @staticmethod
    def _switch_interval(page):
        """
        Returns:
            int: Seconds before the button of a page to its parent is tapped again
        """
        if page.parent is page_main and page.links.get(page.parent) in (MENU_CLOSE, MENU_BACK):
            return CLOSE_AGAIN
        return 4

    def ui_goto(self, destination, skip_first_screenshot=True):
        """
        Args:
            destination (Page):
            skip_first_screenshot:
        """
        # Create connection
        Page.init_connection(destination)
        self.interval_clear(list(Page.iter_check_buttons()))

        logger.hr(f'UI goto {destination}')
        opening_menu = False
        menu_attempts = 0
        cloud_quest_attempts = 0
        cloud_quest_recovered = False
        self.rescue_reset()
        for _ in self.loop(skip_first=skip_first_screenshot):
            # Destination page
            if self.ui_page_appear(destination):
                logger.info(f'Page arrive: {destination}')
                break

            # Other pages
            clicked = False
            for page in Page.iter_pages():
                if page.parent is None or page.check_button is None:
                    continue
                if self.ui_page_appear(page, interval=self._switch_interval(page)):
                    if page is page_menu and page.parent in (page_home, page_commission, page_team):
                        menu_attempts += 1
                        # Field combat can block these entries while the menu itself still opens.
                        # After two unanswered taps, check the world before retrying; once more if the entry stays
                        # shut after a fight that looked over (12-22 00:01: the enemies came back off screen)
                        if menu_attempts > 8:
                            Page.clear_connection()
                            raise FieldCombatBlockedError(f'Menu entry still blocked on the way to {destination}')
                        if menu_attempts in (3, 6):
                            logger.warning(f'Menu entry {page.parent} did not open, checking field combat')
                            self.ui_goto(page_main)
                            if not self.ui_leave_combat():
                                Page.clear_connection()
                                raise FieldCombatBlockedError(f'Field combat blocked navigation to {destination}')
                            # Nested navigation (including a revive) resets the shared page graph.
                            Page.init_connection(destination)
                            self.interval_clear(list(Page.iter_check_buttons()))
                            clicked = True
                            break
                    logger.info(f'Page switch: {page} -> {page.parent}')
                    opening_menu = page is page_main and page.parent is page_menu
                    button = page.links[page.parent]
                    cloud_quest_entry = (
                        not cloud_quest_recovered
                        and destination is page_quest
                        and page is page_main
                        and str(button) == 'MAIN_GOTO_QUEST'
                        and getattr(self.device, 'is_cloud_web', False)
                        and callable(getattr(self.device, 'recover_input_stream', None)))
                    if cloud_quest_entry:
                        cloud_quest_attempts += 1
                    self.device.click(button)
                    self.interval_reset(button)
                    if cloud_quest_entry and cloud_quest_attempts in (3, 6):
                        logger.warning(
                            'CloudWeb quest entry did not open after repeated taps, recovering input stream')
                        self.device.click_record_clear()
                        recovery = self.device.recover_input_stream()
                        cloud_quest_recovered = recovery == 'reconnected'
                        logger.info(f'CloudWeb quest entry input recovery: {recovery}')
                    # A screen can be two pages, e.g. the cooking pot is a production panel too. The other
                    # one would be closed again while the panel fades out, closing what is under it;
                    # conversely, while `page.parent` slides in from `page`, hold off sibling panels whose
                    # parent is `page` (e.g. `page_home_produce` matching `PRODUCE_CHECK` 0.2s before `COOK_CHECK`).
                    for p in Page.iter_pages():
                        if p.check_button is not None and (
                                self.ui_page_appear(p) or (p is not page.parent and p.parent is page)):
                            self.interval_reset(p.check_button, interval=self._switch_interval(p))
                    clicked = True
                    break
            if clicked:
                self.rescue_reset()
                continue

            # A late tap on the menu icon can open the player card instead. Its X is dark on white.
            if opening_menu and get_button(MENU_CLOSE).match_template(255 - self.device.image):
                if self.click_interval(MENU_CLOSE, interval=2):
                    logger.info('Close player card while opening the menu')
                    opening_menu = False
                continue

            # Additional
            if self.ui_additional():
                self.rescue_reset()
                continue
            # No page and no popup anybody knows
            if self.ui_rescue():
                continue

        # Reset connection
        Page.clear_connection()

    def ui_leave_combat(self):
        """
        The game refused a page because of a fight (战斗中不可调整编队, 交战状态下无法进行该操作). That is the proof of
        it, the screen may show nothing. A task that fights in the open world fights back what is in front of her, else
        teleports away; any other task hits nothing and teleports away at once.

        Returns:
            bool: If the page is worth another try

        Pages:
            in: page_main
            out: page_main
        """
        from tasks.combat.field import FieldWorldGuard

        combat = self
        if not isinstance(self, FieldWorldGuard):
            from tasks.combat.leave import FieldLeave
            combat = FieldLeave(self.config, self.device)
            # The same tracker and stick: this task knows where she stands after the teleport
            for name in ('minimap', 'joystick'):
                if name in vars(self):
                    vars(combat)[name] = vars(self)[name]
        left = combat.field_leave_combat(check_challenge=True, fight=True)
        if combat is not self and 'minimap' in vars(self):
            self.map_camera = None
        return left

    def ui_ensure(self, destination, skip_first_screenshot=True):
        """
        Args:
            destination (Page):
            skip_first_screenshot:

        Returns:
            bool: If UI switched.
        """
        logger.hr('UI ensure')
        self.ui_get_current_page(skip_first_screenshot=skip_first_screenshot)
        if self.ui_current == destination:
            logger.info('Already at %s' % destination)
            return False
        else:
            logger.info('Goto %s' % destination)
            self.ui_goto(destination, skip_first_screenshot=True)
            return True

    def ui_goto_main(self):
        return self.ui_ensure(destination=page_main)

    def ui_ensure_index(self, index, letter, next_button, prev_button, skip_first_screenshot=False, fast=True,
                        interval=(0.2, 0.3)):
        """
        Click next / prev of a counter until it shows `index` (SRC tasks/base/ui.py:209-256,
        ALAS module/ui/ui.py:316). The counter is read again after each series of clicks: a click the game
        missed or a counter that jumped is corrected.

        Args:
            index (int):
            letter (Ocr | callable): Reads the counter, an Ocr of it or a function(image) -> int
            next_button (Asset | ClickButton): Raises the counter
            prev_button (Asset | ClickButton): Lowers it
            skip_first_screenshot (bool):
            fast (bool): True to click as many times as the difference at once,
                False to click once a round (a counter whose values are not continuous)
            interval (tuple, int, float): Seconds between two clicks of a series

        Returns:
            bool: True if the counter shows `index`. False if it stopped short of it: a counter stops at its own
                limit (what is owned, what is allowed) and shows the nearest value it can; or it stayed unreadable

        Pages:
            in: the page of the counter
            out: the page of the counter
        """
        logger.hr('UI ensure index', level=3)
        retry = Timer(1, count=2)
        # SRC waits on an empty read for ever, the counter fades in with its dialog
        empty = Timer(3, count=6).start()
        last = None
        stall = 0
        for _ in self.loop(skip_first=skip_first_screenshot):
            if isinstance(letter, Ocr):
                current = letter.ocr_single_line(self.device.image)
            else:
                current = letter(self.device.image)
            logger.attr('Index', current)
            diff = index - current
            if diff == 0:
                return True
            if not current:
                if empty.reached():
                    logger.warning(f'Index unreadable, {index} not set')
                    return False
                continue
            empty.reset()

            if retry.reached():
                if current == last:
                    # The clicks of the round before did not move it
                    stall += 1
                    if stall >= 2:
                        logger.warning(f'Index stays at {current}, {index} is beyond its limit')
                        return False
                else:
                    stall = 0
                button = next_button if diff > 0 else prev_button
                if fast:
                    self.device.multi_click(button, n=abs(diff), interval=interval)
                else:
                    self.device.click(button)
                last = current
                retry.reset()

    def ui_input_number(self, number, button, letter, skip_first_screenshot=True):
        """
        Type a number into a number field, for a quantity too large for + / - (SRC has none; ALAS
        module/device/input.py:11 input_text). A tap on the field opens the input box of Android over the game
        with the number selected, the digits replace it, ENTER closes it and the field shows the number.

        Args:
            number (int):
            button (Asset | ClickButton): The number field
            letter (Ocr | callable): Reads the number the field shows, an Ocr of it or a function(image) -> int
            skip_first_screenshot (bool):

        Returns:
            bool: If the field shows `number`. False if the game took another one (it clamps what is typed to
                what is allowed) after two tries, or no input box opened

        Pages:
            in: the page of the field
            out: the page of the field
        """
        logger.hr('UI input number', level=3)
        clicks = typed = 0
        sent = False
        timer = Timer(3, count=6)
        # ENTER closes the box; one that stays up after it is closed with BACK, never left open
        stay = Timer(3, count=6)
        for _ in self.loop(skip_first=skip_first_screenshot):
            if self.device.is_ime_shown():
                if not sent:
                    # the box opens with the number of the field selected, the digits replace it
                    self.device.input_text(str(number), clear=False)
                    sent = True
                    typed += 1
                    # The field shows the number once the box is closed
                    timer.reset()
                    stay.reset()
                elif stay.reached():
                    logger.warning('The input box stays open after ENTER, close it with BACK')
                    self.device.key_back()
                    stay.reset()
                continue
            sent = False

            if isinstance(letter, Ocr):
                current = letter.ocr_single_line(self.device.image)
            else:
                current = letter(self.device.image)
            logger.attr('Number', current)
            if current == number:
                return True
            if timer.reached():
                if typed >= 2 or clicks >= 3:
                    logger.warning(f'Number field shows {current}, {number} not taken')
                    return False
                self.device.click(button)
                clicks += 1
                timer.reset()

    def handle_ui_close(self, interval=2):
        """
        The close X at the top right of full-screen or 3D-scene panels (e.g. 投食点, 星之旅录)

        Returns:
            bool: If clicked
        """
        if self.appear_then_click(MENU_CLOSE, interval=interval):
            return True
        # Over the 3D scene the background behind the white X changes with the place and the time of day
        if self.match_white(MENU_CLOSE, interval=interval):
            self.device.click(MENU_CLOSE)
            return True
        return False

    def handle_ui_back(self, interval=2):
        """
        The return arrow at the top right of a sub page

        Returns:
            bool: If clicked
        """
        if self.appear_then_click(MENU_BACK, interval=interval):
            return True
        # Over the 3D scene the background behind the arrow changes with the place and the time of day
        if self.match_white(MENU_BACK, interval=interval):
            self.device.click(MENU_BACK)
            return True
        return False

    def handle_world_revive(self, interval=3):
        """
        Open-world team-wipe screen (CHALLENGE FAILED with a single centered 复苏 button).

        Returns:
            bool: If clicked
        """
        from assets.combat.finish.asset import DEFEAT_CHECK, DEFEAT_REVIVE
        if self.appear(DEFEAT_CHECK) and self.appear_then_click(DEFEAT_REVIVE, interval=interval):
            logger.warning('Open-world team wiped, reviving')
            return True
        return False

    def handle_soul_capped(self):
        """
        Level-up page of a 灵子 at its cap, "星识等级需达到60级" in place of the materials page_soul is known by. Its
        title icon is on 角色 too and its X on 奇波图鉴, only here both (12-22 07:01: stuck until a restart)

        Returns:
            bool: If clicked
        """
        return self.appear(SOUL_TITLE) and self.appear_then_click(SOUL_CLOSE, interval=2)

    def ui_additional(self):
        """
        Handle the popups that may show up on any page.

        Returns:
            bool: If handled any popup.
        """
        # never stay on a page that sells for premium currency
        if self.handle_premium_shop():
            return True
        # an input box of Android left open covers every page
        if self.handle_ime():
            return True
        # before the cancel of an unknown page's question would keep 编队 open
        if self.handle_team_leave():
            return True
        if self.handle_trade_error():
            return True
        if self.handle_reward():
            return True
        if self.handle_duel_level_up():
            return True
        # Opens by itself on the first login after the daily reset
        if self.handle_signin():
            return True
        if self.handle_story_skip():
            return True
        if self.handle_guide_card():
            return True
        if self.handle_guide():
            return True
        # The next step of a guide needs the page the last one opened, e.g. the roulette of the mount
        if self.guide_running():
            return False
        if self.handle_duel_leftover():
            return True
        if self.handle_duel_panel():
            return True
        if self.handle_world_revive():
            return True
        if self.handle_kibo_exchange():
            return True
        if self.handle_soul_capped():
            return True
        if self.handle_mount_snack_overlay():
            return True
        if (
            not self.is_in_main()
            and not self.appear(MENU_CLOSE)
            and not self.appear(MENU_BACK)
            and self.handle_click_blank()
        ):
            return True

        return False
