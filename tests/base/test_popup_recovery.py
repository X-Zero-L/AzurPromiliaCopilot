from alasio.testing.screenshot import image

from assets.base.popup.asset import ADVENTURE_MAP_CHECK
from assets.explore.asset import EXPLORE_PANEL_CHECK
from tasks.base import popup as popup_mod
from tasks.base.ui import UI


class TestMainPageAndRecovery:
    @image('stroll/scan_glow_ride.webp')
    def test_is_in_main_recognizes_canopy_and_scan_glow(self, main: UI):
        # MAIN_GOTO_MENU luma drops to ~0.79 under active scan glow / purple canopies while MAIN_CHAT stays >0.91
        assert main.is_in_main() is True

    @image('combat/hud_auto_on.webp')
    def test_is_in_main_rejects_dungeon_combat_hud(self, main: UI):
        # Dungeon HUD also shows MAIN_CHAT (~0.999) but has no MAIN_GOTO_MENU (~0.27)
        assert main.is_in_main() is False

    @image('base/world_day.webp')
    def test_handle_click_blank_dismisses_mount_license_overlay(self, main: UI, monkeypatch):
        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn))
        monkeypatch.setattr(popup_mod.OCR_CLICK_BLANK, 'ocr_single_line', lambda img: '点击空白处继续')
        main.click_blank_timer.clear()
        assert main.handle_click_blank() is True
        assert len(clicks) == 1
        assert clicks[0].name == 'CLICK_BLANK_CONTINUE'

    @image('base/world_day.webp')
    def test_handle_adventure_map_exits_overlay_and_secret_modal(self, main: UI, monkeypatch):
        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn.name))
        monkeypatch.setattr(
            main,
            'appear',
            lambda btn, interval=0, similarity=None: btn in (ADVENTURE_MAP_CHECK, EXPLORE_PANEL_CHECK),
        )
        monkeypatch.setattr(popup_mod.OCR_EXPLORE_SECRET, 'ocr_single_line', lambda img: '山谷秘藏')
        main.adventure_map_timer.clear()
        assert main.handle_adventure_map() is True
        assert clicks == ['EXPLORE_SECRET_CLOSE']

        monkeypatch.setattr(popup_mod.OCR_EXPLORE_SECRET, 'ocr_single_line', lambda img: '雾叶密林')
        main.adventure_map_timer.clear()
        assert main.handle_adventure_map() is True
        assert clicks == ['EXPLORE_SECRET_CLOSE', 'ADVENTURE_MAP_EXIT']

    @image('base/world_day.webp')
    def test_handle_adventure_map_dismisses_kibo_puzzle_grid(self, main: UI, monkeypatch):
        import numpy as np
        clicks, backs = [], []
        main.device.image = np.full((720, 1280, 3), 50, dtype=np.uint8)
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn.name))
        monkeypatch.setattr(main.device, 'key_back', lambda: backs.append(1), raising=False)
        monkeypatch.setattr(popup_mod.OCR_PUZZLE_GRID, 'ocr_single_line', lambda img: '点击直接释放奇波解谜技能')
        main.adventure_map_timer.clear()
        assert main.handle_adventure_map() is True
        assert clicks == ['PUZZLE_GRID_CLOSE']
        assert backs == [1]

    @image('base/world_day.webp')
    def test_handle_click_blank_dismisses_wild_egg_obtained_splash(self, main: UI, monkeypatch):
        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn.name))
        monkeypatch.setattr(popup_mod.OCR_CLICK_BLANK, 'ocr_single_line', lambda img: '')
        monkeypatch.setattr(popup_mod.OCR_EGG_OBTAINED_TITLE, 'ocr_single_line', lambda img: '获得!')
        monkeypatch.setattr(popup_mod.OCR_EGG_OBTAINED_NAME, 'ocr_single_line', lambda img: '稀有的恩赞奇波蛋')
        main.click_blank_timer.clear()
        assert main.handle_click_blank() is True
        assert clicks == ['CLICK_BLANK_CONTINUE']

    @image('base/jp_egg_obtained.webp')
    def test_handle_click_blank_dismisses_the_jp_egg_splash(self, main: UI, monkeypatch):
        # JP: the splash says GET! on a light starburst (the title patch is calmer than the CN one)
        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn.name))
        main.click_blank_timer.clear()
        assert main.handle_click_blank() is True
        assert clicks == ['CLICK_BLANK_CONTINUE']

    @image('base/world_day.webp')
    def test_handle_click_blank_dismisses_minigame_intro_drawer(self, main: UI, monkeypatch):
        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn.name))
        monkeypatch.setattr(popup_mod.OCR_CLICK_BLANK, 'ocr_single_line', lambda img: '')
        monkeypatch.setattr(popup_mod.OCR_EGG_OBTAINED_TITLE, 'ocr_single_line', lambda img: '')
        monkeypatch.setattr(popup_mod.OCR_MINIGAME_REWARD, 'ocr_single_line', lambda img: '奖励条件')
        monkeypatch.setattr(popup_mod.OCR_MINIGAME_START, 'ocr_single_line', lambda img: '开始')
        main.click_blank_timer.clear()
        assert main.handle_click_blank() is True
        assert clicks == ['MINIGAME_INTRO_CLOSE']

    @image('base/world_day.webp')
    def test_handle_click_blank_dismisses_ocr_misread_mount_race_drawer_and_respects_active_enter(
        self, main: UI, monkeypatch
    ):
        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn.name))
        monkeypatch.setattr(popup_mod.OCR_CLICK_BLANK, 'ocr_single_line', lambda img: '')
        monkeypatch.setattr(popup_mod.OCR_EGG_OBTAINED_TITLE, 'ocr_single_line', lambda img: '')
        # Exact OCR output from external user log (2026-12-08 22:10:50 on T02 pl=10053 坐骑挑战)
        monkeypatch.setattr(popup_mod.OCR_MINIGAME_REWARD, 'ocr_single_line', lambda img: '奖动条30s内收')
        monkeypatch.setattr(popup_mod.OCR_MINIGAME_START, 'ocr_single_line', lambda img: '开始')

        # Suppressed while WorldMinigames._mg_dismiss_intro is actively clicking MINIGAME_START_BUTTON
        main._mg_entering_challenge = True
        main.click_blank_timer.clear()
        assert main.handle_click_blank() is False
        assert clicks == []

        # Normal travel / non-minigame callers safely close the drawer via top-right X
        main._mg_entering_challenge = False
        main.click_blank_timer.clear()
        assert main.handle_click_blank() is True
        assert clicks == ['MINIGAME_INTRO_CLOSE']

    @image('explore/kibo_exchange.webp')
    def test_ui_additional_closes_kibo_exchange_overlay_issue_12(self, main: UI, monkeypatch):
        from tasks.explore import collectibles as col_mod

        clicks = []
        monkeypatch.setattr(main.device, 'click', lambda btn: clicks.append(btn.name))

        # 1. Suppressed while ensure_puzzle_grid_ready is intentionally auto-equipping
        main._editing_puzzle_grid = True
        assert main.handle_kibo_exchange() is False
        assert clicks == []

        # 2. Normal gameplay / interact_until_gone / close_overlay_to_main closes EXCHANGE via top-right X
        main._editing_puzzle_grid = False
        assert main.ui_additional() is True
        assert clicks == ['KIBO_EXCHANGE_CLOSE']

        # 3. OVERLAY_BLANK_TAP never overlaps PUZZLE_GRID_EDIT_BUTTON or PUZZLE_GRID_AUTO_EQUIP_BUTTON
        bx1, by1, bx2, by2 = col_mod.OVERLAY_BLANK_TAP.area
        for btn in (col_mod.PUZZLE_GRID_EDIT_BUTTON, col_mod.PUZZLE_GRID_AUTO_EQUIP_BUTTON):
            ex1, ey1, ex2, ey2 = btn.area
            overlaps = not (bx2 <= ex1 or bx1 >= ex2 or by2 <= ey1 or by1 >= ey2)
            assert overlaps is False, f'OVERLAY_BLANK_TAP overlaps {btn.name}'

    @image('explore/kibo_exchange.webp')
    def test_puzzle_blind_cast_skipped_when_region_complete_and_interact_aborts_off_main(
        self, main: UI, monkeypatch, tmp_path
    ):
        from types import SimpleNamespace

        from module.config.config_file import ConfigFile
        from tasks.explore.collectibles import WorldCollectibles
        from tasks.explore.region_plan import ExplorePanelStore
        from tasks.map.keywords import WorldInteraction_2
        from tasks.map.route.planner import RouteStop
        from tasks.map.route.record import RouteRecord
        from tasks.map.route.target import RouteTarget

        wc = WorldCollectibles.__new__(WorldCollectibles)
        wc.config = SimpleNamespace(config_name='apc')
        wc.device = main.device

        t_puz = RouteTarget((220.7, -166.0), 'kibo_puzzle', 401001, 603001, 100000, region=100002)
        stop = RouteStop(position=t_puz.position, kind='kibo_puzzle', target=t_puz)

        # Sub-region 100002 (雾叶密林) already has puzzle=[11, 11] -> never blind-cast
        fake_store = SimpleNamespace(
            planes={'100000': {'regions': {'100002': {'puzzle': [11, 11]}}}}
        )
        monkeypatch.setattr(ExplorePanelStore, 'for_config', staticmethod(lambda _cfg: fake_store))
        wc._active_route_record = RouteRecord(ConfigFile('apc', 'route', folder=str(tmp_path)))
        assert wc._should_blind_cast_puzzle(stop) is False

        # Incomplete region [10, 12] allows blind-cast once, then blocks if already marked done
        fake_store.planes['100000']['regions']['100002']['puzzle'] = [10, 12]
        assert wc._should_blind_cast_puzzle(stop) is True
        wc._active_route_record.done(t_puz)
        assert wc._should_blind_cast_puzzle(stop) is False

        # interact_until_gone aborts cleanly when stuck off page_main before any row tap (no 60s silent hang)
        wc.is_in_main = lambda: False
        wc.ui_additional = lambda: False
        wc.loop = lambda: iter(range(5))
        assert wc.interact_until_gone(WorldInteraction_2, wait=0.0) is False
