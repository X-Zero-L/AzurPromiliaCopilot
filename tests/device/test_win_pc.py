"""Unit tests for Windows PC Native Background Device Driver (`module/device/win_pc.py`)."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from module.base.button import ClickButton
from module.device.config import DeviceConfig
from module.device.control import TouchBuilder
from module.device.device import create_device
from module.device.win_pc import (
    DEFAULT_PC_KEYBINDS,
    JOYSTICK_CENTER,
    MAPVK_VK_TO_VSC,
    MK_LBUTTON,
    PW_RENDERFULLCONTENT,
    VK_CODES,
    WM_CHAR,
    WM_CLOSE,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_MOUSEMOVE,
    CaptureStrategy,
    ClientRect,
    CtypesWin32Backend,
    PrintWindowStrategy,
    ResolutionMapper,
    WGCCaptureStrategy,
    Win32Backend,
    WinPCScreenshot,
    WindowInfo,
    WindowsPCDevice,
    bgra_bytes_to_rgb,
    create_win32_backend,
    find_game_window,
    load_keybinds_from_option_data,
    make_key_lparam,
    make_mouse_lparam,
    parse_pc_serial,
    quantize_joystick_wasd,
    unpack_mouse_lparam,
)
from module.exception import GameNotRunningError, RequestHumanTakeover
from tasks.combat.field import FIGHT_KIBO, FIGHT_SKILL, FIGHT_ULTIMATE
from tasks.map.control.joystick import (
    DASH_BUTTON,
    FLY_DOWN_BUTTON,
    FLY_UP_BUTTON,
    JUMP_BUTTON,
    Joystick,
)

# Realistic IBM PC Set-1 OEM scan codes for testing MapVirtualKeyW
_FAKE_SCAN_CODES: dict[int, int] = {
    VK_CODES['ESCAPE']: 0x01,
    VK_CODES['1']: 0x02,
    VK_CODES['2']: 0x03,
    VK_CODES['3']: 0x04,
    VK_CODES['TAB']: 0x0F,
    VK_CODES['Q']: 0x10,
    VK_CODES['W']: 0x11,
    VK_CODES['E']: 0x12,
    VK_CODES['R']: 0x13,
    VK_CODES['T']: 0x14,
    VK_CODES['ENTER']: 0x1C,
    VK_CODES['CTRL']: 0x1D,
    VK_CODES['A']: 0x1E,
    VK_CODES['S']: 0x1F,
    VK_CODES['D']: 0x20,
    VK_CODES['F']: 0x21,
    VK_CODES['G']: 0x22,
    VK_CODES['SHIFT']: 0x2A,
    VK_CODES['Z']: 0x2C,
    VK_CODES['B']: 0x30,
    VK_CODES['M']: 0x32,
    VK_CODES['SPACE']: 0x39,
    VK_CODES['F5']: 0x3F,
    VK_CODES['BACKSPACE']: 0x0E,
    VK_CODES['END']: 0x4F,
}


def _make_bgra_frame(width: int, height: int, rgb: tuple[int, int, int] = (40, 120, 200)) -> bytes:
    """Create a solid-color BGRA frame buffer `(height, width, 4)`."""
    r, g, b = rgb
    arr = np.empty((height, width, 4), dtype=np.uint8)
    arr[:, :, 0] = b
    arr[:, :, 1] = g
    arr[:, :, 2] = r
    arr[:, :, 3] = 255
    return arr.tobytes()


@dataclass
class FakeWindow:
    hwnd: int
    title: str
    class_name: str = 'UnityWndClass'
    pid: int = 4242
    process_name: str = 'AzurPromilia.exe'
    visible: bool = True
    minimized: bool = False
    alive: bool = True
    client_rect: ClientRect = field(default_factory=lambda: ClientRect(100, 50, 1280, 720))
    restored_rect: ClientRect | None = None
    bgra_bytes: bytes | None = None
    frame_rgb: tuple[int, int, int] = (60, 140, 210)


class FakeWin32Backend(Win32Backend):
    """Complete deterministic in-memory Win32 backend for Linux/macOS CI testing."""

    def __init__(self, windows: list[FakeWindow] | None = None):
        self.windows: dict[int, FakeWindow] = {w.hwnd: w for w in (windows or [])}
        self.messages: list[tuple[int, int, int, int]] = []
        self.print_calls: list[tuple[int, int, int, int]] = []
        self.restore_calls: list[int] = []
        self.map_vk_calls: list[tuple[int, int]] = []
        self.restore_unminimizes: bool = True

    def enum_windows(self) -> list[WindowInfo]:
        out = []
        for w in self.windows.values():
            if not w.alive:
                continue
            rect = ClientRect(0, 0, 0, 0) if w.minimized else w.client_rect
            out.append(WindowInfo(
                hwnd=w.hwnd,
                title=w.title,
                class_name=w.class_name,
                pid=w.pid,
                process_name=w.process_name,
                visible=w.visible,
                minimized=w.minimized,
                client_rect=rect,
            ))
        return out

    def is_window(self, hwnd: int) -> bool:
        w = self.windows.get(hwnd)
        return bool(w and w.alive)

    def is_iconic(self, hwnd: int) -> bool:
        w = self.windows.get(hwnd)
        return bool(w and w.minimized)

    def is_window_visible(self, hwnd: int) -> bool:
        w = self.windows.get(hwnd)
        return bool(w and w.visible)

    def get_window_title(self, hwnd: int) -> str:
        w = self.windows.get(hwnd)
        return w.title if w else ''

    def get_class_name(self, hwnd: int) -> str:
        w = self.windows.get(hwnd)
        return w.class_name if w else ''

    def get_window_pid(self, hwnd: int) -> int:
        w = self.windows.get(hwnd)
        return w.pid if w else 0

    def get_process_name(self, pid: int) -> str:
        for w in self.windows.values():
            if w.pid == pid:
                return w.process_name
        return ''

    def is_process_alive(self, pid: int) -> bool:
        return any(w.pid == pid and w.alive for w in self.windows.values())

    def get_client_rect(self, hwnd: int) -> ClientRect:
        w = self.windows.get(hwnd)
        if not w or not w.alive or w.minimized:
            return ClientRect(0, 0, 0, 0)
        return w.client_rect

    def show_window_no_activate(self, hwnd: int) -> bool:
        self.restore_calls.append(hwnd)
        w = self.windows.get(hwnd)
        if not w or not w.alive:
            return False
        if self.restore_unminimizes:
            w.minimized = False
            if w.restored_rect is not None:
                w.client_rect = w.restored_rect
        return True

    def print_window_bgra(
        self,
        hwnd: int,
        width: int,
        height: int,
        flags: int = PW_RENDERFULLCONTENT,
    ) -> bytes | None:
        self.print_calls.append((hwnd, width, height, flags))
        w = self.windows.get(hwnd)
        if not w or not w.alive or width <= 0 or height <= 0:
            return None
        if w.bgra_bytes is not None:
            return w.bgra_bytes
        return _make_bgra_frame(width, height, w.frame_rgb)

    def post_message(self, hwnd: int, msg: int, wparam: int, lparam: int) -> bool:
        self.messages.append((hwnd, msg, wparam, lparam))
        if msg == WM_CLOSE and hwnd in self.windows:
            self.windows[hwnd].alive = False
        return hwnd in self.windows

    def map_virtual_key(self, vk: int, map_type: int = MAPVK_VK_TO_VSC) -> int:
        self.map_vk_calls.append((vk, map_type))
        return _FAKE_SCAN_CODES.get(vk, 0x10)


def _make_device(
    client_size: tuple[int, int] = (1280, 720),
    serial: str = 'pc:auto',
    input_mode: str = 'auto',
    **kwargs,
) -> tuple[WindowsPCDevice, FakeWin32Backend, list[float]]:
    win = FakeWindow(
        hwnd=12345,
        title='蓝色星原：旅谣',
        client_rect=ClientRect(0, 0, client_size[0], client_size[1]),
    )
    backend = FakeWin32Backend([win])
    sleeps: list[float] = []
    cfg = DeviceConfig()
    object.__setattr__(cfg, 'Emulator_Serial', serial)
    dev = WindowsPCDevice(
        cfg,
        backend=backend,
        input_mode=input_mode,
        sleep_fn=sleeps.append,
        **kwargs,
    )
    return dev, backend, sleeps


# ---------------------------------------------------------------------------
# 1. Resolution scaling & frame normalization (1280x720, 1920x1080, 2560x1440, 2560x1600)
# ---------------------------------------------------------------------------

class TestResolutionScaling:
    @pytest.mark.parametrize(
        'client_w,client_h,expected_viewport,sample_in,expected_out',
        [
            (1280, 720, (0, 0, 1280, 720), (640, 360), (640, 360)),
            (1920, 1080, (0, 0, 1920, 1080), (640, 360), (960, 540)),
            (2560, 1440, (0, 0, 2560, 1440), (200, 533), (400, 1066)),
            # 16:10 letterbox: 2560x1440 centered vertically with 80px top/bottom bars
            (2560, 1600, (0, 80, 2560, 1440), (0, 0), (0, 80)),
            (2560, 1600, (0, 80, 2560, 1440), (640, 360), (1280, 800)),
            (2560, 1600, (0, 80, 2560, 1440), (200, 533), (400, 1146)),
            # 21:9 ultrawide pillarbox: 2560x1440 centered horizontally with 440px side bars
            (3440, 1440, (440, 0, 2560, 1440), (640, 360), (1720, 720)),
        ],
    )
    def test_scale_and_unscale_points(self, client_w, client_h, expected_viewport, sample_in, expected_out):
        mapper = ResolutionMapper(client_w, client_h)
        assert mapper.viewport == expected_viewport
        scaled = mapper.scale_point(*sample_in)
        assert scaled == expected_out
        assert mapper.unscale_point(*scaled) == sample_in

    @pytest.mark.parametrize('client_w,client_h', [(1280, 720), (1920, 1080), (2560, 1440), (2560, 1600)])
    def test_bgra_capture_resizes_to_720x1280_rgb(self, client_w, client_h):
        # Paint distinct RGB in the active 16:9 viewport and pure black in any letterbox bars
        mapper = ResolutionMapper(client_w, client_h)
        ox, oy, vw, vh = mapper.viewport
        bgra = np.zeros((client_h, client_w, 4), dtype=np.uint8)
        bgra[:, :, 3] = 255
        # Active viewport: BGR = (10, 180, 240) -> RGB = (240, 180, 10)
        bgra[oy:oy + vh, ox:ox + vw, 0] = 10
        bgra[oy:oy + vh, ox:ox + vw, 1] = 180
        bgra[oy:oy + vh, ox:ox + vw, 2] = 240

        rgb = bgra_bytes_to_rgb(bgra.tobytes(), client_w, client_h)
        out = mapper.normalize_frame(rgb)

        assert out.shape == (720, 1280, 3)
        assert out.dtype == np.uint8
        # Verify letterbox bars were stripped AND BGR -> RGB channel order is exact
        assert tuple(out[0, 0]) == (240, 180, 10)
        assert tuple(out[360, 640]) == (240, 180, 10)
        assert tuple(out[719, 1279]) == (240, 180, 10)

    def test_16_10_letterbox_preserves_corner_content(self):
        # Verify top-left / bottom-right markers inside 2560x1600 active 16:9 rect land cleanly at 1280x720 corners
        mapper = ResolutionMapper(2560, 1600)
        assert mapper.is_letterboxed
        assert not mapper.is_pillarboxed
        frame = np.zeros((1600, 2560, 3), dtype=np.uint8)
        frame[80:160, 0:80] = (255, 0, 0)       # top-left red block inside active viewport
        frame[1440:1520, 2480:2560] = (0, 255, 0)  # bottom-right green block inside active viewport
        norm = mapper.normalize_frame(frame)
        assert norm.shape == (720, 1280, 3)
        assert tuple(norm[5, 5]) == (255, 0, 0)
        assert tuple(norm[714, 1274]) == (0, 255, 0)


# ---------------------------------------------------------------------------
# 2. Window discovery & selector parsing
# ---------------------------------------------------------------------------

class TestWindowDiscovery:
    def test_parse_pc_serial_variants(self):
        assert parse_pc_serial('pc:auto').mode == 'auto'
        assert parse_pc_serial('win:auto').mode == 'auto'
        assert parse_pc_serial('pc:').mode == 'auto'
        sel_pc = parse_pc_serial('pc:12345')
        sel_win = parse_pc_serial('win:12345')
        assert (sel_pc.mode, sel_pc.value) == (sel_win.mode, sel_win.value) == ('hwnd', 12345)
        sel_hex = parse_pc_serial('pc:0x3039')
        assert sel_hex.mode == 'hwnd' and sel_hex.value == 0x3039
        sel_title = parse_pc_serial('pc:蓝色星原：旅谣')
        assert sel_title.mode == 'title' and sel_title.value == '蓝色星原：旅谣'

    def test_auto_detect_ignores_browser_and_picks_game_client(self):
        backend = FakeWin32Backend([
            FakeWindow(
                hwnd=100,
                title='Azur Promilia Wiki - Google Chrome',
                class_name='Chrome_WidgetWin_1',
                pid=1001,
                process_name='chrome.exe',
            ),
            FakeWindow(
                hwnd=200,
                title='蓝色星原：旅谣',
                class_name='UnityWndClass',
                pid=2002,
                process_name='AzurPromilia.exe',
                client_rect=ClientRect(0, 0, 1920, 1080),
            ),
        ])
        found = find_game_window(backend, 'pc:auto')
        assert found is not None
        assert found.hwnd == 200
        assert found.client_rect.width == 1920

    def test_explicit_hwnd_and_title_selectors(self):
        backend = FakeWin32Backend([
            FakeWindow(hwnd=5555, title='Azur Promilia Beta', process_name='custom.exe'),
        ])
        assert find_game_window(backend, 'win:5555').hwnd == 5555
        assert find_game_window(backend, 'pc:0x15B3').hwnd == 5555
        assert find_game_window(backend, 'pc:Azur Promilia').hwnd == 5555
        assert find_game_window(backend, 'win:99999') is None


# ---------------------------------------------------------------------------
# 3. Screenshot pipeline (PrintWindow, WGC fallback, minimized restore, black frame)
# ---------------------------------------------------------------------------

class TestWinPCScreenshot:
    def test_print_window_primary_zero_focus_steal(self):
        win = FakeWindow(
            hwnd=77,
            title='蓝色星原：旅谣',
            client_rect=ClientRect(10, 20, 1920, 1080),
            frame_rgb=(12, 99, 210),
        )
        backend = FakeWin32Backend([win])
        cap = WinPCScreenshot(backend, sleep_fn=lambda _: None)
        img = cap.capture(77)

        assert img.shape == (720, 1280, 3)
        assert img.dtype == np.uint8
        assert tuple(img[100, 100]) == (12, 99, 210)
        assert cap.last_strategy_name == 'PrintWindow'
        assert backend.print_calls == [(77, 1920, 1080, PW_RENDERFULLCONTENT)]
        assert backend.restore_calls == []

    def test_wgc_fallback_to_print_window_on_failure(self):
        class FailingWGC(CaptureStrategy):
            name = 'WGC'

            def is_available(self) -> bool:
                return True

            def capture(self, hwnd: int, rect: ClientRect):
                raise RuntimeError('WGC device lost')

        win = FakeWindow(hwnd=88, title='Azur Promilia', frame_rgb=(80, 150, 90))
        backend = FakeWin32Backend([win])
        cap = WinPCScreenshot(
            backend,
            strategies=[FailingWGC(), PrintWindowStrategy(backend)],
            sleep_fn=lambda _: None,
        )
        img = cap.capture(88)
        assert img.shape == (720, 1280, 3)
        assert cap.last_strategy_name == 'PrintWindow'
        assert len(backend.print_calls) == 1

    def test_wgc_unavailable_on_linux(self):
        if sys.platform != 'win32':
            assert WGCCaptureStrategy().is_available() is False

    def test_minimized_window_restores_without_focus_and_captures(self):
        win = FakeWindow(
            hwnd=99,
            title='蓝色星原：旅谣',
            minimized=True,
            client_rect=ClientRect(0, 0, 0, 0),
            restored_rect=ClientRect(0, 0, 2560, 1440),
            frame_rgb=(100, 110, 120),
        )
        backend = FakeWin32Backend([win])
        cap = WinPCScreenshot(backend, sleep_fn=lambda _: None)
        img = cap.capture(99)

        assert backend.restore_calls == [99]
        assert img.shape == (720, 1280, 3)
        assert cap.last_client_rect.width == 2560

    def test_minimized_window_unrestorable_raises(self):
        win = FakeWindow(hwnd=101, title='蓝色星原：旅谣', minimized=True)
        backend = FakeWin32Backend([win])
        backend.restore_unminimizes = False
        cap = WinPCScreenshot(backend, sleep_fn=lambda _: None)
        with pytest.raises(GameNotRunningError, match='minimized'):
            cap.capture(101)

    def test_black_frame_detection_tracks_count(self):
        win = FakeWindow(hwnd=102, title='蓝色星原：旅谣', frame_rgb=(0, 0, 0))
        backend = FakeWin32Backend([win])
        cap = WinPCScreenshot(backend, sleep_fn=lambda _: None)
        cap.capture(102)
        assert cap.consecutive_black_frames == 1
        win.frame_rgb = (50, 60, 70)
        cap.capture(102)
        assert cap.consecutive_black_frames == 0


# ---------------------------------------------------------------------------
# 4. Background PostMessageW click / drag lParam packing & message ordering
# ---------------------------------------------------------------------------

class TestBackgroundMouseInput:
    def test_lparam_roundtrip_and_signed_coords(self):
        lp = make_mouse_lparam(1920, 1080)
        assert lp == ((1080 << 16) | 1920)
        assert unpack_mouse_lparam(lp) == (1920, 1080)
        assert unpack_mouse_lparam(make_mouse_lparam(-5, 10)) == (-5, 10)

    def test_click_post_message_ordering_and_scaling_on_16_10(self):
        # 2560x1600 -> 16:10 letterbox (offset_y=80, scale=2.0)
        dev, backend, sleeps = _make_device(client_size=(2560, 1600), input_mode='ui')
        dev.control.click(640, 360, hold_ms=50)

        expected_lp = make_mouse_lparam(1280, 800)
        assert backend.messages == [
            (12345, WM_MOUSEMOVE, 0, expected_lp),
            (12345, WM_LBUTTONDOWN, MK_LBUTTON, expected_lp),
            (12345, WM_LBUTTONUP, 0, expected_lp),
        ]
        assert sleeps == [pytest.approx(0.05)]

    def test_long_click_holds_for_duration(self):
        dev, backend, sleeps = _make_device(client_size=(1920, 1080), input_mode='ui')
        dev.control.long_click(500, 400, duration=0.8)

        expected_lp = make_mouse_lparam(750, 600)
        assert [m[1] for m in backend.messages] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]
        assert all(m[3] == expected_lp for m in backend.messages)
        assert sleeps == [pytest.approx(0.8)]

    def test_swipe_interpolates_wm_mousemove_with_mk_lbutton_held(self):
        dev, backend, sleeps = _make_device(client_size=(1920, 1080), input_mode='ui')
        res = dev.control.swipe((200, 300), (600, 300), duration=0.2, steps=5)
        assert res == 'mouse'

        msgs = backend.messages
        # WM_MOUSEMOVE(0) -> WM_LBUTTONDOWN(MK_LBUTTON) -> 5x WM_MOUSEMOVE(MK_LBUTTON) -> WM_LBUTTONUP(0)
        assert msgs[0] == (12345, WM_MOUSEMOVE, 0, make_mouse_lparam(300, 450))
        assert msgs[1] == (12345, WM_LBUTTONDOWN, MK_LBUTTON, make_mouse_lparam(300, 450))
        moves = msgs[2:-1]
        assert len(moves) == 5
        assert all(m[1] == WM_MOUSEMOVE and m[2] == MK_LBUTTON for m in moves)
        xs = [unpack_mouse_lparam(m[3])[0] for m in moves]
        assert xs == sorted(xs)
        assert xs[-1] == 900
        assert msgs[-1] == (12345, WM_LBUTTONUP, 0, make_mouse_lparam(900, 450))
        assert len(sleeps) == 5

    def test_drag_holds_end_point_before_release(self):
        dev, backend, sleeps = _make_device(client_size=(1280, 720), input_mode='ui')
        dev.control.drag((300, 300), (500, 300), duration=0.2, hold_end_ms=140, steps=4)

        msgs = backend.messages
        assert msgs[0][1] == WM_MOUSEMOVE and msgs[0][2] == 0
        assert msgs[1][1] == WM_LBUTTONDOWN and msgs[1][2] == MK_LBUTTON
        # Final hold sends an extra WM_MOUSEMOVE(MK_LBUTTON) at end point after 140ms sleep
        assert msgs[-2] == (12345, WM_MOUSEMOVE, MK_LBUTTON, make_mouse_lparam(500, 300))
        assert msgs[-1] == (12345, WM_LBUTTONUP, 0, make_mouse_lparam(500, 300))
        assert sleeps[-1] == pytest.approx(0.14)


# ---------------------------------------------------------------------------
# 5. Virtual Joystick -> 8-direction WASD quantization & key release
# ---------------------------------------------------------------------------

class TestJoystickWASD:
    @pytest.mark.parametrize(
        'dx,dy,expected',
        [
            (0, 0, ()),
            (5, -5, ()),          # inside deadzone (< 12px)
            (0, -85, ('W',)),     # North
            (60, -60, ('W', 'D')),  # NE
            (85, 0, ('D',)),      # East
            (60, 60, ('S', 'D')),   # SE
            (0, 85, ('S',)),      # South
            (-60, 60, ('S', 'A')),  # SW
            (-85, 0, ('A',)),     # West
            (-60, -60, ('W', 'A')),  # NW
        ],
    )
    def test_8_direction_quantization(self, dx, dy, expected):
        assert quantize_joystick_wasd(dx, dy) == expected

    def test_apc_joystick_steer_change_and_release(self):
        dev, backend, _ = _make_device(input_mode='world')
        js = Joystick(dev)
        js.camera = 0.0

        # 1. Steer North -> presses W with scan code 0x11
        js.steer(0.0, run=True)
        assert dev.control.held_keys == frozenset({'W'})
        key_msgs = [m for m in backend.messages if m[1] in (WM_KEYDOWN, WM_KEYUP)]
        assert len(key_msgs) == 1
        assert key_msgs[0] == (12345, WM_KEYDOWN, VK_CODES['W'], make_key_lparam(0x11, key_up=False))

        # 2. Steer NE -> keeps W down, adds D only (no redundant W keydown)
        backend.messages.clear()
        js.steer(45.0, run=True)
        assert dev.control.held_keys == frozenset({'W', 'D'})
        assert backend.messages == [
            (12345, WM_KEYDOWN, VK_CODES['D'], make_key_lparam(0x20, key_up=False)),
        ]

        # 3. Direct reversal via joystick_move releases old keys BEFORE pressing new ones
        backend.messages.clear()
        dev.control.joystick_move(0, 85)
        assert dev.control.held_keys == frozenset({'S'})
        assert [m[1] for m in backend.messages] == [WM_KEYUP, WM_KEYUP, WM_KEYDOWN]
        released_vks = {backend.messages[0][2], backend.messages[1][2]}
        assert released_vks == {VK_CODES['W'], VK_CODES['D']}
        assert backend.messages[2][2] == VK_CODES['S']
        # Verify WM_KEYUP sets both previous-down (bit 30) and transition (bit 31) flags
        assert (backend.messages[0][3] & 0xC0000000) == 0xC0000000

        # 4. Rim arc via Joystick.steer(180 -> 315 NW) never holds opposing keys simultaneously
        backend.messages.clear()
        js.steer(180.0, run=True)
        js.steer(315.0, run=True)
        assert dev.control.held_keys == frozenset({'W', 'A'})
        down_state: set[int] = set()
        # Replay from S held before steer(315)
        down_state.add(VK_CODES['S'])
        for _, msg, vk, _ in backend.messages:
            if msg == WM_KEYDOWN:
                down_state.add(vk)
            elif msg == WM_KEYUP:
                down_state.discard(vk)
            assert not ({VK_CODES['W'], VK_CODES['S']} <= down_state)
            assert not ({VK_CODES['A'], VK_CODES['D']} <= down_state)

        # 5. Lift joystick -> releases all WASD keys cleanly
        backend.messages.clear()
        js.release()
        assert dev.control.held_keys == frozenset()
        assert [m[1] for m in backend.messages] == [WM_KEYUP, WM_KEYUP]
        assert {m[2] for m in backend.messages} == {VK_CODES['W'], VK_CODES['A']}

    def test_joystick_jump_dash_fly_and_camera_turn(self):
        dev, backend, _ = _make_device(input_mode='world')
        js = Joystick(dev)

        # Jump -> Space
        js.jump()
        assert [m[1] for m in backend.messages] == [WM_KEYDOWN, WM_KEYUP]
        assert backend.messages[0][2] == VK_CODES['SPACE']

        # Dash -> Shift
        backend.messages.clear()
        js.dash()
        assert [m[1] for m in backend.messages] == [WM_KEYDOWN, WM_KEYUP]
        assert backend.messages[0][2] == VK_CODES['SHIFT']

        # Hold FLY_UP (Space) & FLY_DOWN (Ctrl) on CONTACT_ACTION
        backend.messages.clear()
        js.fly_up_hold(True)
        assert dev.control.held_keys == frozenset({'Space'})
        js.fly_down_hold(True)
        assert dev.control.held_keys == frozenset({'Ctrl'})
        js.fly_vertical_release()
        assert dev.control.held_keys == frozenset()

        # Camera turn drags empty scene -> pure mouse drag (no keys pressed!)
        backend.messages.clear()
        js.camera_turn(30)
        assert backend.messages[0][1] == WM_MOUSEMOVE
        assert backend.messages[1][1] == WM_LBUTTONDOWN
        assert backend.messages[-1][1] == WM_LBUTTONUP
        assert not any(m[1] in (WM_KEYDOWN, WM_KEYUP) for m in backend.messages)

    def test_joystick_origin_swipe_translates_to_wasd_in_world_mode(self):
        dev, backend, sleeps = _make_device(input_mode='world')
        # Swipe north from JOYSTICK_CENTER in world mode -> W hold + release
        res = dev.control.swipe(JOYSTICK_CENTER, (JOYSTICK_CENTER[0], JOYSTICK_CENTER[1] - 85), duration=0.4)
        assert res == 'wasd:W'
        assert backend.messages == [
            (12345, WM_KEYDOWN, VK_CODES['W'], make_key_lparam(0x11, key_up=False)),
            (12345, WM_KEYUP, VK_CODES['W'], make_key_lparam(0x11, key_up=True)),
        ]
        assert dev.control.held_keys == frozenset()
        assert sleeps == [pytest.approx(0.4)]


# ---------------------------------------------------------------------------
# 6. PC keybinds from optionData.json & HUD hotspot vs UI popup translation
# ---------------------------------------------------------------------------

class TestPCKeybindsAndHotspots:
    def test_default_keybinds_match_official_option_data_defaults(self):
        assert DEFAULT_PC_KEYBINDS['move_forward'] == 'W'
        assert DEFAULT_PC_KEYBINDS['move_backward'] == 'S'
        assert DEFAULT_PC_KEYBINDS['move_left'] == 'A'
        assert DEFAULT_PC_KEYBINDS['move_right'] == 'D'
        assert DEFAULT_PC_KEYBINDS['jump'] == 'Space'
        assert DEFAULT_PC_KEYBINDS['fly_up'] == 'Space'
        assert DEFAULT_PC_KEYBINDS['fly_down'] == 'Ctrl'
        assert DEFAULT_PC_KEYBINDS['dash'] == 'Shift'
        assert DEFAULT_PC_KEYBINDS['interact'] == 'F'
        assert DEFAULT_PC_KEYBINDS['map'] == 'M'
        assert DEFAULT_PC_KEYBINDS['bag'] == 'B'
        assert DEFAULT_PC_KEYBINDS['menu'] == 'Escape'
        assert DEFAULT_PC_KEYBINDS['party_1'] == '1'
        assert DEFAULT_PC_KEYBINDS['party_2'] == '2'
        assert DEFAULT_PC_KEYBINDS['party_3'] == '3'
        assert DEFAULT_PC_KEYBINDS['skill'] == 'E'
        assert DEFAULT_PC_KEYBINDS['ultimate'] == 'R'
        assert DEFAULT_PC_KEYBINDS['kibo_skill'] == 'Q'
        assert DEFAULT_PC_KEYBINDS['mount'] == 'T'

    def test_load_keybinds_from_synthetic_and_real_option_data(self, tmp_path):
        synthetic = {
            'rows': [
                {'id': 5, 'optionType': 7, 'isActive': 1, 'defaultPara': 'I'},
                {'id': 22, 'optionType': 7, 'isActive': 1, 'defaultPara': 'E'},
                {'id': 23, 'optionType': 7, 'isActive': 1, 'defaultPara': 'Q'},
                {'id': 13, 'optionType': 7, 'isActive': 0, 'defaultPara': 'X'},  # inactive ignored
            ],
        }
        p = tmp_path / 'optionData.json'
        p.write_text(json.dumps(synthetic), encoding='utf-8')
        loaded = load_keybinds_from_option_data(p)
        assert loaded['move_forward'] == 'I'
        assert loaded['ultimate'] == 'Q'
        assert loaded['interact'] == 'F'  # inactive row did not overwrite default

        real_path = Path('/root/AzurPromiliaData/output/tables-3325092/tables/optionData.json')
        if real_path.is_file():
            real_binds = load_keybinds_from_option_data(real_path)
            assert real_binds['move_forward'] == 'W'
            assert real_binds['jump'] == 'Space'
            assert real_binds['dash'] == 'Shift'
            assert real_binds['interact'] == 'F'
            assert real_binds['map'] == 'M'
            assert real_binds['bag'] == 'B'
            assert real_binds['menu'] == 'Escape'
            assert real_binds['skill'] == 'E'
            assert real_binds['ultimate'] == 'R'
            assert real_binds['kibo_skill'] == 'Q'
            assert real_binds['party_1'] == '1'
            assert real_binds['party_2'] == '2'
            assert real_binds['party_3'] == '3'

    def test_hud_hotspots_translate_in_world_mode_and_popups_click_directly(self):
        dev, backend, _ = _make_device(input_mode='world')

        # World HUD hotspots translate to PC keys
        checks = [
            ((760, 364), 'key:F', VK_CODES['F']),       # interact
            ((125, 117), 'key:M', VK_CODES['M']),       # map
            ((1075, 50), 'key:B', VK_CODES['B']),       # bag
            ((64, 45), 'key:Escape', VK_CODES['ESCAPE']),  # menu
            ((1200, 140), 'key:1', VK_CODES['1']),      # party 1
            ((1200, 200), 'key:2', VK_CODES['2']),      # party 2
            ((1200, 270), 'key:3', VK_CODES['3']),      # party 3
            ((897, 468), 'key:E', VK_CODES['E']),       # skill
            ((970, 401), 'key:R', VK_CODES['R']),       # ultimate
            ((902, 583), 'key:Q', VK_CODES['Q']),       # kibo skill
            (DASH_BUTTON, 'key:Shift', VK_CODES['SHIFT']),
            (JUMP_BUTTON, 'key:Space', VK_CODES['SPACE']),
            (FLY_UP_BUTTON, 'key:Space', VK_CODES['SPACE']),
            (FLY_DOWN_BUTTON, 'key:Ctrl', VK_CODES['CTRL']),
            ((68, 566), 'key:T', VK_CODES['T']),        # mount
        ]
        for (x, y), expected_tag, expected_vk in checks:
            backend.messages.clear()
            tag = dev.control.click(x, y)
            assert tag == expected_tag
            assert [m[1] for m in backend.messages] == [WM_KEYDOWN, WM_KEYUP]
            assert backend.messages[0][2] == expected_vk

        # UI popup button overlapping FIGHT_SKILL MUST click via mouse, NEVER send 'E'!
        backend.messages.clear()
        tag = dev.control.click(897, 468, button_name='POPUP_CONFIRM')
        assert tag == 'mouse'
        assert [m[1] for m in backend.messages] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]

        # Generic UI popup coordinate in center clicks directly via mouse even in world mode
        backend.messages.clear()
        tag = dev.control.click(640, 460)
        assert tag == 'mouse'
        assert [m[1] for m in backend.messages] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]

        # Switching to 'ui' mode sends direct mouse clicks even on HUD coordinates
        dev.set_input_mode('ui')
        backend.messages.clear()
        assert dev.control.click(897, 468) == 'mouse'
        assert [m[1] for m in backend.messages] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]

    def test_custom_keybind_override(self):
        dev, backend, _ = _make_device(input_mode='world', keybinds={'ultimate': 'Q'})
        dev.click(FIGHT_ULTIMATE)
        assert backend.messages[0][1] == WM_KEYDOWN
        assert backend.messages[0][2] == VK_CODES['Q']


# ---------------------------------------------------------------------------
# 7. Serial routing & full WindowsPCDevice APC contract
# ---------------------------------------------------------------------------

class TestSerialRoutingAndDeviceLifecycle:
    @pytest.mark.parametrize('serial', ['pc:auto', 'win:12345', 'PC:蓝色星原：旅谣', 'WIN:0x1234'])
    def test_create_device_routes_pc_and_win_serials(self, serial):
        cfg = DeviceConfig()
        object.__setattr__(cfg, 'Game_Platform', 'android')
        object.__setattr__(cfg, 'Emulator_Serial', serial)
        with patch('module.device.win_pc.WindowsPCDevice', return_value='WIN_PC_DEV') as mock_pc:
            assert create_device(cfg) == 'WIN_PC_DEV'
            mock_pc.assert_called_once_with(cfg)

    def test_create_device_leaves_cloud_and_adb_serials_untouched(self):
        # 1. Game_Platform='cloud_web' still routes to CloudWebDevice
        cfg_cloud = DeviceConfig()
        object.__setattr__(cfg_cloud, 'Game_Platform', 'cloud_web')
        with patch('module.device.cloud_web.CloudWebDevice', return_value='CLOUD_DEV') as mock_cloud:
            assert create_device(cfg_cloud) == 'CLOUD_DEV'
            mock_cloud.assert_called_once_with(cfg_cloud)

        # 2. cloud: and ADB serials under default android platform still route to Device (NOT WindowsPCDevice)
        for serial in ('cloud:default', '127.0.0.1:16384', 'auto', 'emulator-5554'):
            cfg_adb = DeviceConfig()
            object.__setattr__(cfg_adb, 'Game_Platform', 'android')
            object.__setattr__(cfg_adb, 'Emulator_Serial', serial)
            with patch('module.device.device.Device', return_value='ADB_DEV') as mock_adb:
                assert create_device(cfg_adb) == 'ADB_DEV'
                mock_adb.assert_called_once_with(cfg_adb)

    def test_full_device_api_smoke(self):
        dev, backend, _ = _make_device(client_size=(1920, 1080), serial='win:12345', input_mode='auto')

        assert dev.is_win_pc is True
        assert dev.is_cloud_web is False
        assert dev.hwnd == 12345
        assert dev.resolution == (1920, 1080)
        assert dev.scale_point(640, 360) == (960, 540)
        assert dev.app_is_running() is True
        assert dev.app_process_alive() is True
        assert dev.app_current() == dev.package
        assert dev.is_ime_shown() is False
        assert dev.get_orientation() == 0

        # Screenshot + FrameGrabber screenshot_method setter compatibility
        img = dev.screenshot()
        assert img.shape == (720, 1280, 3)
        assert dev.has_cached_screenshot() is True
        orig_method = dev.screenshot_method
        dev.screenshot_method = lambda: np.full((720, 1280, 3), 42, dtype=np.uint8)
        assert int(dev.screenshot()[0, 0, 0]) == 42
        dev.screenshot_method = orig_method

        # APC ClickButton & named HUD buttons
        backend.messages.clear()
        dev.click(FIGHT_SKILL)
        assert backend.messages[0][2] == VK_CODES['E']
        backend.messages.clear()
        dev.click(FIGHT_KIBO)
        assert backend.messages[0][2] == VK_CODES['Q']

        # Popup ClickButton clicks directly via mouse
        popup_btn = ClickButton((885, 456, 909, 480), name='POPUP_CONFIRM')
        backend.messages.clear()
        dev.click(popup_btn)
        assert [m[1] for m in backend.messages] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]

        # multi_click, long_click, swipe, swipe_vector, drag
        backend.messages.clear()
        dev.multi_click(ClickButton((400, 300, 410, 310), name='TEST_MULTI'), 2, interval=0.05)
        assert sum(1 for m in backend.messages if m[1] == WM_LBUTTONDOWN) == 2

        backend.messages.clear()
        dev.long_click(ClickButton((400, 300, 410, 310), name='TEST_LONG'), duration=0.3)
        assert [m[1] for m in backend.messages] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]

        backend.messages.clear()
        dev.swipe_vector((120, 0), duration=0.15)
        assert backend.messages[1][1] == WM_LBUTTONDOWN
        assert backend.messages[-1][1] == WM_LBUTTONUP

        backend.messages.clear()
        dev.drag((300, 300), (500, 300), point_random=(0, 0, 0, 0))
        assert backend.messages[1][1] == WM_LBUTTONDOWN
        assert backend.messages[-1][1] == WM_LBUTTONUP

        # input_text & key_back
        backend.messages.clear()
        dev.input_text('42', clear=False)
        chars = [chr(m[2]) for m in backend.messages if m[1] == WM_CHAR]
        assert chars == ['4', '2']
        assert backend.messages[-1][1] == WM_KEYUP and backend.messages[-1][2] == VK_CODES['ENTER']

        backend.messages.clear()
        dev.key_back()
        assert backend.messages[0][2] == VK_CODES['ESCAPE']

        # TouchBuilder dispatches through touch_send / maatouch_send
        b = TouchBuilder(dev, contact=0)
        backend.messages.clear()
        b.down(500, 300).commit().wait(20).up().commit().send()
        assert [m[1] for m in backend.messages] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]

        # on_idle releases any held keys safely
        dev.control.key_down('W')
        assert 'W' in dev.control.held_keys
        dev.on_idle()
        assert dev.control.held_keys == frozenset()

        # app_stop posts WM_CLOSE and clears state
        dev.app_stop()
        assert dev.app_is_running() is False
        assert any(m[1] == WM_CLOSE for m in backend.messages)

    def test_app_start_restores_minimized_and_raises_when_missing(self):
        win = FakeWindow(
            hwnd=777,
            title='蓝色星原：旅谣',
            minimized=True,
            client_rect=ClientRect(0, 0, 0, 0),
            restored_rect=ClientRect(0, 0, 1280, 720),
        )
        backend = FakeWin32Backend([win])
        cfg = DeviceConfig()
        object.__setattr__(cfg, 'Emulator_Serial', 'pc:auto')
        dev = WindowsPCDevice(cfg, backend=backend, sleep_fn=lambda _: None)

        dev.app_start()
        assert backend.restore_calls == [777]
        assert dev.app_is_running() is True

        # After closing window, app_start without exe raises GameNotRunningError
        dev.app_stop()
        with pytest.raises(GameNotRunningError):
            dev.app_start()

    def test_non_windows_backend_guard(self):
        if sys.platform != 'win32':
            with pytest.raises(RuntimeError, match='Windows'):
                CtypesWin32Backend()
            with pytest.raises(RequestHumanTakeover, match='Windows'):
                create_win32_backend()
