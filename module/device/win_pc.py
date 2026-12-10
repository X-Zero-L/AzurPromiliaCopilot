"""
Windows PC Native Background Device Driver (`WindowsPCDevice`) for AzurPromiliaCopilot (APC).

Drives the native Windows PC client of 《蓝色星原：旅谣》 (Azur Promilia) completely in the background
without stealing foreground focus or hijacking the user's physical mouse cursor:
- Zero-foreground-steal capture via Win32 `PrintWindow(hwnd, hdc, PW_RENDERFULLCONTENT)` with an
  injectable/pluggable optional WGC (`windows-capture` / `dxcam`) strategy and automatic fallback.
- Arbitrary window resolution scaling (`1280x720`, `1920x1080`, `2560x1440`, plus `16:10` letterbox
  such as `2560x1600` and ultrawide pillarbox) into APC's canonical `1280x720` RGB coordinate space.
- Background Win32 message input via `PostMessageW` (`WM_MOUSEMOVE` / `WM_LBUTTONDOWN` / `WM_LBUTTONUP`
  and `WM_KEYDOWN` / `WM_KEYUP` with OEM scan codes from `MapVirtualKeyW`).
- Virtual joystick -> 8-direction `WASD` key-hold translation and configurable mobile HUD hotspot ->
  PC keybind translation (grounded in `optionData.json` official defaults) in world/combat mode,
  while passing UI popup and menu clicks directly via `WM_LBUTTONDOWN` / `WM_LBUTTONUP`.
- 100% cross-platform safe: all `ctypes.windll` access is guarded behind `sys.platform == 'win32'`
  and an injectable `Win32Backend` interface so the entire driver is unit-testable on Linux/macOS CI.
"""
from __future__ import annotations

import collections
import ctypes
import importlib.util
import json
import math
import os
import subprocess
import sys
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from alasio.base.op.rng import random_rectangle_point
from alasio.base.timer import Timer
from alasio.device.base import DeviceBase
from alasio.ext.cache import cached_property
from alasio.logger import logger

from module.base.button import get_button
from module.device.control import TouchBuilder, ensure_int, ensure_time, insert_swipe, point2str
from module.device.device import StuckAndClickMixin
from module.device.screenshot import SCREEN_SIZE, limit_in
from module.exception import GameNotRunningError, RequestHumanTakeover

# ---------------------------------------------------------------------------
# Win32 constants
# ---------------------------------------------------------------------------

WM_CLOSE = 0x0010
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205

MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002

PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002

SW_SHOWNOACTIVATE = 4

MAPVK_VK_TO_VSC = 0
DIB_RGB_COLORS = 0
BI_RGB = 0

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259

# ---------------------------------------------------------------------------
# Window discovery defaults
# ---------------------------------------------------------------------------

DEFAULT_WINDOW_TITLES: tuple[str, ...] = (
    '蓝色星原：旅谣',
    '蓝色星原:旅谣',
    '蓝色星原',
    'Azur Promilia',
    'AzurPromilia',
)

DEFAULT_PROCESS_NAMES: tuple[str, ...] = (
    'azurpromilia.exe',
    'azurpromilia_cn.exe',
    'promilia.exe',
    'starpro.exe',
)

DEFAULT_WINDOW_CLASSES: tuple[str, ...] = (
    'UnityWndClass',
)

# Processes excluded from loose title substring matching (browser tabs, editors, Explorer)
IGNORED_PROCESS_NAMES: frozenset[str] = frozenset({
    'chrome.exe',
    'msedge.exe',
    'firefox.exe',
    'opera.exe',
    'brave.exe',
    'vivaldi.exe',
    'code.exe',
    'explorer.exe',
    'notepad.exe',
    'windowsterminal.exe',
    'cmd.exe',
    'powershell.exe',
    'pwsh.exe',
})

# ---------------------------------------------------------------------------
# APC canonical 1280x720 mobile joystick geometry
# Verified against tasks/map/control/joystick.py & tasks/combat/state.py
# ---------------------------------------------------------------------------

JOYSTICK_CENTER: tuple[int, int] = (200, 533)
JOYSTICK_RADIUS_WALK: int = 40
JOYSTICK_RADIUS_RUN: int = 85
# Radius around JOYSTICK_CENTER recognized as a joystick origin; stays clear of
# MOUNT_BUTTON (68, 566, dist=136px) and MAIN_CHAT (69, 644, dist=172px).
JOYSTICK_ORIGIN_RADIUS: int = 100
JOYSTICK_DEADZONE: float = 12.0

CONTACT_CLICK: int = 0
CONTACT_JOYSTICK: int = 1
CONTACT_CAMERA: int = 2
CONTACT_ACTION: int = 3

# ---------------------------------------------------------------------------
# Win32 Virtual-Key codes & official optionData.json PC default bindings
# ---------------------------------------------------------------------------

VK_CODES: dict[str, int] = {
    # Letters A-Z
    **{chr(c): c for c in range(ord('A'), ord('Z') + 1)},
    # Digits 0-9
    **{chr(c): c for c in range(ord('0'), ord('9') + 1)},
    # Function keys F1-F12
    **{f'F{i}': 0x6F + i for i in range(1, 13)},
    # Control / navigation / modifiers
    'BACKSPACE': 0x08,
    'TAB': 0x09,
    'ENTER': 0x0D,
    'RETURN': 0x0D,
    'SHIFT': 0x10,
    'LSHIFT': 0xA0,
    'RSHIFT': 0xA1,
    'CTRL': 0x11,
    'CONTROL': 0x11,
    'LCTRL': 0xA2,
    'RCTRL': 0xA3,
    'ALT': 0x12,
    'MENU': 0x12,
    'LALT': 0xA4,
    'RALT': 0xA5,
    'ESCAPE': 0x1B,
    'ESC': 0x1B,
    'SPACE': 0x20,
    'PAGEUP': 0x21,
    'PAGEDOWN': 0x22,
    'END': 0x23,
    'HOME': 0x24,
    'LEFT': 0x25,
    'UP': 0x26,
    'RIGHT': 0x27,
    'DOWN': 0x28,
    'INSERT': 0x2D,
    'DELETE': 0x2E,
    'DEL': 0x2E,
    'OEM_3': 0xC0,
    '`': 0xC0,
}

EXTENDED_VK_CODES: frozenset[int] = frozenset({
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0xA3, 0xA5,
})

# Mapping from optionData.json `id` (optionType == 7, clientType == "1") to APC semantic action names.
# Verified against AzurPromiliaData/output/tables-3325092/tables/optionData.json.
OPTION_DATA_ID_TO_ACTION: dict[int, str] = {
    5: 'move_forward',      # W      向前移动
    6: 'move_backward',     # S      向后移动
    7: 'move_left',         # A      向左移动
    8: 'move_right',        # D      向右移动
    9: 'counter',           # RMB    反制技
    10: 'dash',             # Shift  冲刺/闪避
    11: 'jump',             # Space  跳跃
    12: 'toggle_walk_run',  # Ctrl   切换走/跑
    13: 'interact',         # F      交互
    14: 'party_1',          # 1      切换角色1
    15: 'party_2',          # 2      切换角色2
    16: 'party_3',          # 3      切换角色3
    18: 'quest_track',      # V      任务追踪
    19: 'chat',             # Enter  聊天
    20: 'show_cursor',      # Alt    呼出鼠标
    21: 'attack',           # LMB    普攻
    22: 'skill',            # E      星鸣技
    23: 'ultimate',         # R      星决技
    24: 'kibo_skill',       # Q      奇波技能
    25: 'bag',              # B      背包
    26: 'team',             # L      编队
    27: 'map',              # M      地图
    28: 'character',        # C      角色
    29: 'menu',             # Escape 菜单/退出
    30: 'home',             # H      进入/离开家园
    32: 'quest',            # J      任务
    33: 'kibo_house',       # P      奇波小屋
    57: 'activity',         # F5     活跃
    68: 'codex',            # K      心得
    74: 'starlink',         # G      星结奇波
    75: 'journey',          # Y      星之旅录
    76: 'mount',            # T      召唤坐骑
    77: 'follower',         # Z      召唤/收起奇波
    78: 'focus',            # TAB    集中
    94: 'emote',            # U      动作表情
    107: 'craft',           # O      便携手工
    109: 'help',            # N      帮助目录
    119: 'event',           # F1     活动
    126: 'battle_pass',     # F2     普罗米利亚游记
    138: 'gacha',           # F3     观测
    146: 'commission',      # F4     委托
    161: 'shop',            # F6     商城
    165: 'fly_up',          # Space  飞行模式提升高度
    166: 'fly_down',        # Ctrl   飞行模式降低高度
}

# Official PC default keybinds from optionData.json (client 3325092).
# Note: in Azur Promilia PC defaults, `E` is 星鸣技 (skill), `R` is 星决技 (ultimate),
# and `Q` is 奇波技能 (kibo_skill). All bindings can be overridden via `keybinds`.
DEFAULT_PC_KEYBINDS: dict[str, str] = {
    'move_forward': 'W',
    'move_backward': 'S',
    'move_left': 'A',
    'move_right': 'D',
    'counter': 'RMB',
    'dash': 'Shift',
    'jump': 'Space',
    'toggle_walk_run': 'Ctrl',
    'interact': 'F',
    'party_1': '1',
    'party_2': '2',
    'party_3': '3',
    'quest_track': 'V',
    'chat': 'Enter',
    'show_cursor': 'Alt',
    'attack': 'LMB',
    'skill': 'E',
    'ultimate': 'R',
    'kibo_skill': 'Q',
    'bag': 'B',
    'team': 'L',
    'map': 'M',
    'character': 'C',
    'menu': 'Escape',
    'home': 'H',
    'quest': 'J',
    'kibo_house': 'P',
    'activity': 'F5',
    'codex': 'K',
    'starlink': 'G',
    'journey': 'Y',
    'mount': 'T',
    'follower': 'Z',
    'focus': 'TAB',
    'emote': 'U',
    'craft': 'O',
    'help': 'N',
    'event': 'F1',
    'battle_pass': 'F2',
    'gacha': 'F3',
    'commission': 'F4',
    'shop': 'F6',
    'fly_up': 'Space',
    'fly_down': 'Ctrl',
}


def load_keybinds_from_option_data(path: str | os.PathLike) -> dict[str, str]:
    """
    Load PC default keybinds from a decoded `optionData.json` table file and merge over
    `DEFAULT_PC_KEYBINDS`.

    Args:
        path: Path to `optionData.json`.

    Returns:
        dict[str, str]: Action name -> key string (e.g. `'move_forward': 'W'`).
    """
    result = dict(DEFAULT_PC_KEYBINDS)
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    for row in raw.get('rows', ()):
        if row.get('optionType') != 7 or not row.get('isActive', 1):
            continue
        action = OPTION_DATA_ID_TO_ACTION.get(row.get('id'))
        key = str(row.get('defaultPara') or '').strip()
        if action and key:
            result[action] = key
    return result


# ---------------------------------------------------------------------------
# Mobile HUD hotspot -> PC action table (canonical 1280x720)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HudHotspot:
    """A canonical 1280x720 mobile HUD hotspot mapped to a semantic PC keybind action."""
    action: str
    area: tuple[int, int, int, int]
    allow_hold: bool = False

    def contains(self, x: float, y: float) -> bool:
        x1, y1, x2, y2 = self.area
        return x1 <= x <= x2 and y1 <= y <= y2


# Coordinates cross-checked against assets/base/page, assets/map/control, tasks/map/control,
# tasks/combat/field.py, tasks/combat/team.py, and assets/gather.
# All boxes are pairwise disjoint and leave CAMERA_DRAG_START (900, 300) unobstructed.
DEFAULT_HUD_HOTSPOTS: tuple[HudHotspot, ...] = (
    HudHotspot('menu', (40, 22, 88, 68)),               # MAIN_GOTO_MENU (45, 27, 83, 64)
    HudHotspot('map', (96, 88, 154, 146)),              # MAIN_GOTO_BIGMAP (108, 100, 142, 134)
    HudHotspot('activity', (1008, 32, 1049, 74)),       # MAIN_GOTO_ACTIVITY (1013, 37, 1044, 69)
    HudHotspot('bag', (1055, 32, 1096, 74)),            # World HUD top-right bag slot
    HudHotspot('interact', (735, 340, 820, 395)),       # World interact / gather row center (y~364)
    HudHotspot('party_1', (1155, 112, 1250, 162)),      # Party slot 1 portrait
    HudHotspot('party_2', (1155, 178, 1250, 228)),      # Party slot 2 / SIDE_PORTRAITS[0]
    HudHotspot('party_3', (1155, 248, 1250, 298)),      # Party slot 3 / SIDE_PORTRAITS[1]
    HudHotspot('skill', (875, 446, 919, 490)),          # FIGHT_SKILL (885, 456, 909, 480)
    HudHotspot('ultimate', (948, 379, 992, 423)),       # FIGHT_ULTIMATE (958, 389, 982, 413)
    HudHotspot('kibo_skill', (880, 561, 924, 605)),     # FIGHT_KIBO (890, 571, 914, 595)
    HudHotspot('focus', (809, 509, 853, 553)),          # FIGHT_LOCKON (819, 519, 843, 543)
    HudHotspot('attack', (993, 500, 1053, 560), allow_hold=True),   # FIGHT_ATTACK (1023, 530)
    HudHotspot('jump', (1048, 382, 1102, 434), allow_hold=True),    # JUMP (1075, 402) / FLY_UP (1070, 410)
    HudHotspot('fly_down', (1116, 460, 1182, 508), allow_hold=True),  # FLY_DOWN (1148, 483)
    HudHotspot('dash', (995, 632, 1065, 692)),          # DASH (1030, 662) / MOUNT_DASH
    HudHotspot('mount', (38, 536, 98, 596)),            # MOUNT_BUTTON (68, 566)
    HudHotspot('follower', (1180, 615, 1232, 672)),     # FOLLOWER_BUTTON (1204, 643)
    HudHotspot('chat', (50, 626, 90, 664)),             # MAIN_CHAT (54, 630, 85, 659)
)

# Explicit APC button names that translate to PC keybinds even in 'auto' mode.
HUD_BUTTON_NAME_TO_ACTION: dict[str, str] = {
    'MAIN_GOTO_MENU': 'menu',
    'MAIN_GOTO_BIGMAP': 'map',
    'MAIN_GOTO_ACTIVITY': 'activity',
    'MAIN_GOTO_BAG': 'bag',
    'MAIN_CHAT': 'chat',
    'FIGHT_SKILL': 'skill',
    'FIGHT_ULTIMATE': 'ultimate',
    'FIGHT_KIBO': 'kibo_skill',
    'FIGHT_ATTACK': 'attack',
    'FIGHT_LOCKON': 'focus',
    'JUMP_BUTTON': 'jump',
    'DASH_BUTTON': 'dash',
    'MOUNT_DASH': 'dash',
    'FLY_UP': 'fly_up',
    'FLY_UP_BUTTON': 'fly_up',
    'FLY_DOWN': 'fly_down',
    'FLY_DOWN_BUTTON': 'fly_down',
    'MOUNT_BUTTON': 'mount',
    'FOLLOWER_BUTTON': 'follower',
    'GATHER_PICK': 'interact',
    'GATHER_HIT': 'interact',
    'GATHER_CHOP': 'interact',
    'PARTY_1': 'party_1',
    'PARTY_2': 'party_2',
    'PARTY_3': 'party_3',
}

# UI popup / dialog button prefixes that ALWAYS receive direct WM_LBUTTONDOWN/UP mouse clicks
# even if their bounding box overlaps a world HUD hotspot (e.g. POPUP_CONFIRM overlaps FIGHT_SKILL).
UI_DIRECT_CLICK_PREFIXES: tuple[str, ...] = (
    'POPUP_',
    'MENU_CLOSE',
    'MENU_BACK',
    'AUTO_COLLECT_',
    'GUIDE_CARD_',
    'GET_REWARD',
    'GET_PET_',
    'CHEST_',
    'RESULT_',
    'MAIN_RESULT_',
    'CUTSCENE_',
    'BIGMAP_',
    'WORLDMAP_',
    'COMBAT_AUTO_',
    'COMBAT_EXIT',
    'LOGIN_',
)


def is_ui_direct_click_button(button_name: str | None) -> bool:
    if not button_name:
        return False
    upper = str(button_name).upper()
    return any(upper.startswith(prefix) for prefix in UI_DIRECT_CLICK_PREFIXES)


# ---------------------------------------------------------------------------
# Pure geometry, encoding, serial parsing & WASD quantization helpers
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ClientRect:
    """Screen origin and pixel size of a window's client area."""
    left: int
    top: int
    width: int
    height: int

    @property
    def is_valid(self) -> bool:
        return self.width > 0 and self.height > 0


@dataclass(frozen=True)
class WindowInfo:
    """Metadata for a discovered Win32 top-level window."""
    hwnd: int
    title: str
    class_name: str = ''
    pid: int = 0
    process_name: str = ''
    visible: bool = True
    minimized: bool = False
    client_rect: ClientRect = ClientRect(0, 0, 0, 0)


@dataclass(frozen=True)
class WindowSelector:
    """Parsed `pc:` / `win:` serial target."""
    mode: str  # 'auto', 'hwnd', 'title'
    value: str | int = ''
    raw: str = 'pc:auto'


def is_win_pc_serial(serial: object) -> bool:
    """Return True if a configured serial explicitly targets the Windows PC driver (`pc:` or `win:`)."""
    s = str(serial or '').strip().lower()
    return s.startswith('pc:') or s.startswith('win:')


def parse_pc_serial(serial: str) -> WindowSelector:
    """
    Parse a Windows PC serial selector:
    - `pc:auto` / `win:auto` / `pc:` / `auto` -> auto-detect game window
    - `pc:12345` / `win:12345` / `pc:0x3039` -> explicit HWND
    - `pc:<title>` / `win:<title>` -> title / process substring match
    """
    raw = str(serial or '').strip()
    if not raw:
        return WindowSelector(mode='auto', value='', raw='pc:auto')

    lower = raw.lower()
    if lower.startswith('pc:'):
        body = raw[3:].strip()
    elif lower.startswith('win:'):
        body = raw[4:].strip()
    else:
        body = raw

    if not body or body.lower() == 'auto':
        return WindowSelector(mode='auto', value='', raw=raw)

    body_lower = body.lower()
    if body_lower.startswith('hwnd:'):
        body = body[5:].strip()
        body_lower = body.lower()

    if body.isdigit():
        return WindowSelector(mode='hwnd', value=int(body, 10), raw=raw)
    if body_lower.startswith('0x'):
        try:
            return WindowSelector(mode='hwnd', value=int(body, 16), raw=raw)
        except ValueError:
            pass

    return WindowSelector(mode='title', value=body, raw=raw)


class ResolutionMapper:
    """
    Maps coordinates and frames between APC's canonical 1280x720 (16:9) space and an arbitrary
    Windows client area `(client_width, client_height)`.

    Handles:
    - Exact 16:9 resolutions (`1280x720`, `1920x1080`, `2560x1440`, `3840x2160`)
    - Taller aspects such as 16:10 (`2560x1600`, `1920x1200`) with top/bottom letterbox bars
    - Wider aspects such as 21:9 (`3440x1440`) with left/right pillarbox bars
    """

    def __init__(
        self,
        client_width: int,
        client_height: int,
        target_size: tuple[int, int] = SCREEN_SIZE,
        letterbox: bool = True,
    ):
        if client_width <= 0 or client_height <= 0:
            raise ValueError(f'Invalid client dimensions: {client_width}x{client_height}')
        self.client_width = int(client_width)
        self.client_height = int(client_height)
        self.target_width = int(target_size[0])
        self.target_height = int(target_size[1])
        self.letterbox = bool(letterbox)

        target_aspect = self.target_width / float(self.target_height)
        client_aspect = self.client_width / float(self.client_height)

        if self.letterbox and abs(client_aspect - target_aspect) > 1e-3:
            if client_aspect < target_aspect:
                # Taller than 16:9 (e.g. 16:10 2560x1600) -> top & bottom letterbox bars
                view_w = self.client_width
                view_h = max(1, int(round(self.client_width / target_aspect)))
                offset_x = 0
                offset_y = max(0, (self.client_height - view_h) // 2)
            else:
                # Wider than 16:9 (e.g. 21:9 3440x1440) -> left & right pillarbox bars
                view_h = self.client_height
                view_w = max(1, int(round(self.client_height * target_aspect)))
                offset_x = max(0, (self.client_width - view_w) // 2)
                offset_y = 0
        else:
            offset_x = 0
            offset_y = 0
            view_w = self.client_width
            view_h = self.client_height

        self.offset_x = offset_x
        self.offset_y = offset_y
        self.view_width = view_w
        self.view_height = view_h
        self.scale_x = view_w / float(self.target_width)
        self.scale_y = view_h / float(self.target_height)

    @property
    def client_size(self) -> tuple[int, int]:
        return self.client_width, self.client_height

    @property
    def target_size(self) -> tuple[int, int]:
        return self.target_width, self.target_height

    @property
    def viewport(self) -> tuple[int, int, int, int]:
        """Active 16:9 content rect `(offset_x, offset_y, view_width, view_height)` in client pixels."""
        return self.offset_x, self.offset_y, self.view_width, self.view_height

    @property
    def is_letterboxed(self) -> bool:
        return self.offset_y > 0

    @property
    def is_pillarboxed(self) -> bool:
        return self.offset_x > 0

    def scale_point(self, x: float, y: float, clamp: bool = False) -> tuple[int, int]:
        """Convert canonical `1280x720` coordinates `(x, y)` to client pixel coordinates `(cx, cy)`."""
        cx = int(round(self.offset_x + float(x) * self.scale_x))
        cy = int(round(self.offset_y + float(y) * self.scale_y))
        if clamp:
            cx = max(0, min(self.client_width - 1, cx))
            cy = max(0, min(self.client_height - 1, cy))
        return cx, cy

    def unscale_point(self, cx: float, cy: float) -> tuple[int, int]:
        """Convert client pixel coordinates `(cx, cy)` back to canonical `1280x720` coordinates."""
        x = int(round((float(cx) - self.offset_x) / self.scale_x))
        y = int(round((float(cy) - self.offset_y) / self.scale_y))
        return x, y

    def normalize_frame(self, image_rgb: np.ndarray) -> np.ndarray:
        """
        Crop active 16:9 viewport (removing 16:10 letterbox or 21:9 pillarbox bars if present)
        and resize to exact `(target_height, target_width, 3)` `uint8` RGB.
        """
        if image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
            raise ValueError(f'Expected RGB image (H, W, 3), got shape {image_rgb.shape}')
        h, w = image_rgb.shape[:2]
        if (w, h) != (self.client_width, self.client_height):
            mapper = ResolutionMapper(w, h, target_size=self.target_size, letterbox=self.letterbox)
            return mapper.normalize_frame(image_rgb)

        view = image_rgb[
            self.offset_y:self.offset_y + self.view_height,
            self.offset_x:self.offset_x + self.view_width,
        ]
        if (self.view_width, self.view_height) == (self.target_width, self.target_height):
            return np.ascontiguousarray(view, dtype=np.uint8)

        interp = cv2.INTER_AREA if self.view_width >= self.target_width else cv2.INTER_LINEAR
        resized = cv2.resize(view, (self.target_width, self.target_height), interpolation=interp)
        return np.ascontiguousarray(resized, dtype=np.uint8)


def bgra_bytes_to_rgb(data: bytes | bytearray | memoryview, width: int, height: int) -> np.ndarray:
    """Decode top-down 32-bit BGRA pixel buffer into contiguous `(height, width, 3)` RGB `uint8`."""
    expected = int(width) * int(height) * 4
    if len(data) < expected:
        raise ValueError(f'BGRA buffer too small: got {len(data)} bytes, expected {expected}')
    arr = np.frombuffer(data, dtype=np.uint8, count=expected).reshape(height, width, 4)
    return cv2.cvtColor(arr, cv2.COLOR_BGRA2RGB)


def make_mouse_lparam(x: int, y: int) -> int:
    """Pack Win32 client mouse coordinates `(x, y)` into `LPARAM` (`MAKELPARAM(x, y)`)."""
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def unpack_mouse_lparam(lparam: int) -> tuple[int, int]:
    """Unpack signed 16-bit `(x, y)` client coordinates from a Win32 mouse `LPARAM`."""
    x = lparam & 0xFFFF
    y = (lparam >> 16) & 0xFFFF
    if x >= 0x8000:
        x -= 0x10000
    if y >= 0x8000:
        y -= 0x10000
    return x, y


def make_key_lparam(
    scan_code: int,
    key_up: bool = False,
    repeat_count: int = 1,
    extended: bool = False,
    previous_down: bool | None = None,
) -> int:
    """
    Build Win32 `WM_KEYDOWN` / `WM_KEYUP` `LPARAM` bitfield:
    - Bits 0-15: repeat count
    - Bits 16-23: OEM scan code (`MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)`)
    - Bit 24: extended key flag
    - Bit 30: previous key state (1 for key-up / repeat, 0 for initial press)
    - Bit 31: transition state (1 for key-up, 0 for key-down)
    """
    prev = key_up if previous_down is None else bool(previous_down)
    lparam = (int(repeat_count) & 0xFFFF) | ((int(scan_code) & 0xFF) << 16)
    if extended:
        lparam |= 1 << 24
    if prev:
        lparam |= 1 << 30
    if key_up:
        lparam |= 1 << 31
    return lparam


def resolve_vk(key: str | int) -> int | None:
    """Resolve a key name (e.g. `'W'`, `'Space'`, `'Shift'`, `'Escape'`, `'F5'`) to a Win32 VK code."""
    if isinstance(key, int):
        return key
    token = str(key or '').strip().upper()
    if not token:
        return None
    if token in ('LMB', 'RMB', 'MMB'):
        return None
    return VK_CODES.get(token)


def is_joystick_origin(
    x: float,
    y: float,
    center: tuple[int, int] = JOYSTICK_CENTER,
    radius: float = JOYSTICK_ORIGIN_RADIUS,
) -> bool:
    """Return True if canonical `(x, y)` lies inside APC's mobile virtual joystick area."""
    return math.hypot(float(x) - center[0], float(y) - center[1]) <= radius


def quantize_joystick_wasd(
    dx: float,
    dy: float,
    deadzone: float = JOYSTICK_DEADZONE,
    move_keys: tuple[str, str, str, str] = ('W', 'S', 'A', 'D'),
) -> tuple[str, ...]:
    """
    Quantize a screen-space joystick vector `(dx, dy)` into an 8-direction movement key tuple.
    Screen coordinates: `+dx` is right (`D`), `-dy` is forward/up (`W`).

    Returns:
        tuple[str, ...]: Empty tuple within `deadzone`, or 1-2 keys from `move_keys`.
    """
    if math.hypot(dx, dy) < deadzone:
        return ()
    key_w, key_s, key_a, key_d = move_keys
    # Screen angle in degrees: 0 = up (-y), 90 = right (+x), clockwise
    angle = math.degrees(math.atan2(dx, -dy)) % 360.0
    sector = int(((angle + 22.5) % 360.0) // 45.0)
    sectors: tuple[tuple[str, ...], ...] = (
        (key_w,),          # 0: N
        (key_w, key_d),    # 1: NE
        (key_d,),          # 2: E
        (key_s, key_d),    # 3: SE
        (key_s,),          # 4: S
        (key_s, key_a),    # 5: SW
        (key_a,),          # 6: W
        (key_w, key_a),    # 7: NW
    )
    return sectors[sector]


def _parse_touch_commands(commands: list[str]) -> list[tuple]:
    """
    Parse MaaTouch-format TouchBuilder commands into execution segments:
    `('batch', [(kind, contact, x, y), ...])` or `('wait', ms)`.
    """
    segments: list[tuple] = []
    batch: list[tuple] = []

    def flush():
        if batch:
            segments.append(('batch', list(batch)))
            batch.clear()

    for raw in commands:
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        op = parts[0]
        if op == 'd' and len(parts) >= 4:
            batch.append(('d', int(parts[1]), int(parts[2]), int(parts[3])))
        elif op == 'm' and len(parts) >= 4:
            batch.append(('m', int(parts[1]), int(parts[2]), int(parts[3])))
        elif op == 'u' and len(parts) >= 2:
            batch.append(('u', int(parts[1])))
        elif op == 'c':
            flush()
        elif op == 'w' and len(parts) >= 2:
            flush()
            ms = int(parts[1])
            if ms > 0:
                segments.append(('wait', ms))
    flush()
    return segments


# ---------------------------------------------------------------------------
# Injectable Win32 backend interface + ctypes Win32 implementation
# ---------------------------------------------------------------------------

class Win32Backend(ABC):
    """Abstract Win32 platform backend, injectable for cross-platform unit testing."""

    @abstractmethod
    def enum_windows(self) -> list[WindowInfo]:
        raise NotImplementedError

    @abstractmethod
    def is_window(self, hwnd: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    def is_iconic(self, hwnd: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    def is_window_visible(self, hwnd: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    def get_window_title(self, hwnd: int) -> str:
        raise NotImplementedError

    @abstractmethod
    def get_class_name(self, hwnd: int) -> str:
        raise NotImplementedError

    @abstractmethod
    def get_window_pid(self, hwnd: int) -> int:
        raise NotImplementedError

    @abstractmethod
    def get_process_name(self, pid: int) -> str:
        raise NotImplementedError

    @abstractmethod
    def is_process_alive(self, pid: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    def get_client_rect(self, hwnd: int) -> ClientRect:
        raise NotImplementedError

    @abstractmethod
    def show_window_no_activate(self, hwnd: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    def print_window_bgra(
        self,
        hwnd: int,
        width: int,
        height: int,
        flags: int = PW_RENDERFULLCONTENT,
    ) -> bytes | None:
        raise NotImplementedError

    @abstractmethod
    def post_message(self, hwnd: int, msg: int, wparam: int, lparam: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    def map_virtual_key(self, vk: int, map_type: int = MAPVK_VK_TO_VSC) -> int:
        raise NotImplementedError

    def close_window(self, hwnd: int) -> bool:
        return self.post_message(hwnd, WM_CLOSE, 0, 0)

    def launch_process(self, exe_path: str, args: list[str] | None = None) -> int:
        cmd = [exe_path, *(args or [])]
        proc = subprocess.Popen(cmd)
        return int(proc.pid)

    def set_dpi_aware(self) -> None:
        pass


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ('biSize', ctypes.c_uint32),
        ('biWidth', ctypes.c_int32),
        ('biHeight', ctypes.c_int32),
        ('biPlanes', ctypes.c_uint16),
        ('biBitCount', ctypes.c_uint16),
        ('biCompression', ctypes.c_uint32),
        ('biSizeImage', ctypes.c_uint32),
        ('biXPelsPerMeter', ctypes.c_int32),
        ('biYPelsPerMeter', ctypes.c_int32),
        ('biClrUsed', ctypes.c_uint32),
        ('biClrImportant', ctypes.c_uint32),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ('bmiHeader', _BITMAPINFOHEADER),
        ('bmiColors', ctypes.c_uint32 * 3),
    ]


class _RECT(ctypes.Structure):
    _fields_ = [
        ('left', ctypes.c_long),
        ('top', ctypes.c_long),
        ('right', ctypes.c_long),
        ('bottom', ctypes.c_long),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [
        ('x', ctypes.c_long),
        ('y', ctypes.c_long),
    ]


class CtypesWin32Backend(Win32Backend):
    """
    Pure-Python `ctypes` Win32 backend. Only instantiable on `sys.platform == 'win32'`.
    Uses explicit 64-bit-safe argtypes/restypes and cleans up every GDI handle in `finally`.
    """

    def __init__(self):
        if sys.platform != 'win32':
            raise RuntimeError('CtypesWin32Backend requires Windows (sys.platform == "win32")')

        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        self._kernel32 = ctypes.windll.kernel32
        self._bind_signatures()
        self.set_dpi_aware()

    def _bind_signatures(self) -> None:
        u = self._user32
        g = self._gdi32
        k = self._kernel32

        hwnd_t = ctypes.c_void_p
        hdc_t = ctypes.c_void_p
        hobj_t = ctypes.c_void_p
        bool_t = ctypes.c_int
        uint_t = ctypes.c_uint
        dword_t = ctypes.c_uint32

        u.IsWindow.argtypes = [hwnd_t]
        u.IsWindow.restype = bool_t
        u.IsIconic.argtypes = [hwnd_t]
        u.IsIconic.restype = bool_t
        u.IsWindowVisible.argtypes = [hwnd_t]
        u.IsWindowVisible.restype = bool_t
        u.GetWindowTextLengthW.argtypes = [hwnd_t]
        u.GetWindowTextLengthW.restype = ctypes.c_int
        u.GetWindowTextW.argtypes = [hwnd_t, ctypes.c_wchar_p, ctypes.c_int]
        u.GetWindowTextW.restype = ctypes.c_int
        u.GetClassNameW.argtypes = [hwnd_t, ctypes.c_wchar_p, ctypes.c_int]
        u.GetClassNameW.restype = ctypes.c_int
        u.GetWindowThreadProcessId.argtypes = [hwnd_t, ctypes.POINTER(dword_t)]
        u.GetWindowThreadProcessId.restype = dword_t
        u.GetClientRect.argtypes = [hwnd_t, ctypes.POINTER(_RECT)]
        u.GetClientRect.restype = bool_t
        u.GetWindowRect.argtypes = [hwnd_t, ctypes.POINTER(_RECT)]
        u.GetWindowRect.restype = bool_t
        u.ClientToScreen.argtypes = [hwnd_t, ctypes.POINTER(_POINT)]
        u.ClientToScreen.restype = bool_t
        u.ShowWindow.argtypes = [hwnd_t, ctypes.c_int]
        u.ShowWindow.restype = bool_t
        u.GetDC.argtypes = [hwnd_t]
        u.GetDC.restype = hdc_t
        u.GetWindowDC.argtypes = [hwnd_t]
        u.GetWindowDC.restype = hdc_t
        u.ReleaseDC.argtypes = [hwnd_t, hdc_t]
        u.ReleaseDC.restype = ctypes.c_int
        u.PrintWindow.argtypes = [hwnd_t, hdc_t, uint_t]
        u.PrintWindow.restype = bool_t
        u.PostMessageW.argtypes = [hwnd_t, uint_t, ctypes.c_size_t, ctypes.c_size_t]
        u.PostMessageW.restype = bool_t
        u.MapVirtualKeyW.argtypes = [uint_t, uint_t]
        u.MapVirtualKeyW.restype = uint_t

        g.CreateCompatibleDC.argtypes = [hdc_t]
        g.CreateCompatibleDC.restype = hdc_t
        g.CreateCompatibleBitmap.argtypes = [hdc_t, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = hobj_t
        g.SelectObject.argtypes = [hdc_t, hobj_t]
        g.SelectObject.restype = hobj_t
        g.DeleteObject.argtypes = [hobj_t]
        g.DeleteObject.restype = bool_t
        g.DeleteDC.argtypes = [hdc_t]
        g.DeleteDC.restype = bool_t
        g.GetDIBits.argtypes = [
            hdc_t, hobj_t, uint_t, uint_t, ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), uint_t,
        ]
        g.GetDIBits.restype = ctypes.c_int

        k.OpenProcess.argtypes = [dword_t, bool_t, dword_t]
        k.OpenProcess.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.CloseHandle.restype = bool_t
        k.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, dword_t, ctypes.c_wchar_p, ctypes.POINTER(dword_t),
        ]
        k.QueryFullProcessImageNameW.restype = bool_t
        k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(dword_t)]
        k.GetExitCodeProcess.restype = bool_t

    def set_dpi_aware(self) -> None:
        try:
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (HANDLE)-4
            fn = getattr(self._user32, 'SetProcessDpiAwarenessContext', None)
            if fn is not None:
                fn.argtypes = [ctypes.c_void_p]
                fn.restype = ctypes.c_int
                if fn(ctypes.c_void_p(-4)):
                    return
        except Exception:
            pass
        try:
            self._user32.SetProcessDPIAware()
        except Exception:
            pass

    def enum_windows(self) -> list[WindowInfo]:
        results: list[WindowInfo] = []
        enum_proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t)

        def _cb(hwnd_val, _lparam):
            if not hwnd_val:
                return 1
            hwnd = int(hwnd_val)
            title = self.get_window_title(hwnd)
            class_name = self.get_class_name(hwnd)
            if not title and class_name not in DEFAULT_WINDOW_CLASSES:
                return 1
            visible = self.is_window_visible(hwnd)
            minimized = self.is_iconic(hwnd)
            if not visible and not minimized:
                return 1
            pid = self.get_window_pid(hwnd)
            proc = self.get_process_name(pid) if pid else ''
            rect = self.get_client_rect(hwnd)
            results.append(WindowInfo(
                hwnd=hwnd,
                title=title,
                class_name=class_name,
                pid=pid,
                process_name=proc,
                visible=visible,
                minimized=minimized,
                client_rect=rect,
            ))
            return 1

        cb = enum_proc_t(_cb)
        self._user32.EnumWindows(cb, 0)
        return results

    def is_window(self, hwnd: int) -> bool:
        return bool(hwnd and self._user32.IsWindow(hwnd))

    def is_iconic(self, hwnd: int) -> bool:
        return bool(hwnd and self._user32.IsIconic(hwnd))

    def is_window_visible(self, hwnd: int) -> bool:
        return bool(hwnd and self._user32.IsWindowVisible(hwnd))

    def get_window_title(self, hwnd: int) -> str:
        length = self._user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ''
        buf = ctypes.create_unicode_buffer(length + 1)
        self._user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def get_class_name(self, hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        n = self._user32.GetClassNameW(hwnd, buf, 256)
        return buf.value[:n] if n > 0 else ''

    def get_window_pid(self, hwnd: int) -> int:
        pid = ctypes.c_uint32(0)
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def get_process_name(self, pid: int) -> str:
        if pid <= 0:
            return ''
        handle = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
        if not handle:
            return ''
        try:
            size = ctypes.c_uint32(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if self._kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
            return ''
        finally:
            self._kernel32.CloseHandle(handle)

    def is_process_alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        handle = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_uint32(0)
            if not self._kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return int(code.value) == STILL_ACTIVE
        finally:
            self._kernel32.CloseHandle(handle)

    def get_client_rect(self, hwnd: int) -> ClientRect:
        rect = _RECT()
        if not self._user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return ClientRect(0, 0, 0, 0)
        pt = _POINT(0, 0)
        self._user32.ClientToScreen(hwnd, ctypes.byref(pt))
        return ClientRect(
            left=int(pt.x),
            top=int(pt.y),
            width=max(0, int(rect.right - rect.left)),
            height=max(0, int(rect.bottom - rect.top)),
        )

    def show_window_no_activate(self, hwnd: int) -> bool:
        return bool(self._user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE))

    def _capture_dc_bgra(self, hwnd: int, cap_w: int, cap_h: int, flags: int, use_client_dc: bool) -> bytes | None:
        hwnd_dc = None
        mem_dc = None
        bitmap = None
        old_obj = None
        try:
            hwnd_dc = self._user32.GetDC(hwnd) if use_client_dc else self._user32.GetWindowDC(hwnd)
            if not hwnd_dc:
                return None
            mem_dc = self._gdi32.CreateCompatibleDC(hwnd_dc)
            if not mem_dc:
                return None
            bitmap = self._gdi32.CreateCompatibleBitmap(hwnd_dc, cap_w, cap_h)
            if not bitmap:
                return None
            old_obj = self._gdi32.SelectObject(mem_dc, bitmap)
            if not self._user32.PrintWindow(hwnd, mem_dc, flags):
                return None

            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = cap_w
            bmi.bmiHeader.biHeight = -cap_h  # Top-down DIB
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = BI_RGB

            buf = ctypes.create_string_buffer(cap_w * cap_h * 4)
            lines = self._gdi32.GetDIBits(mem_dc, bitmap, 0, cap_h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
            if lines <= 0:
                return None
            return buf.raw
        finally:
            if old_obj and mem_dc:
                self._gdi32.SelectObject(mem_dc, old_obj)
            if bitmap:
                self._gdi32.DeleteObject(bitmap)
            if mem_dc:
                self._gdi32.DeleteDC(mem_dc)
            if hwnd_dc:
                self._user32.ReleaseDC(hwnd, hwnd_dc)

    def print_window_bgra(
        self,
        hwnd: int,
        width: int,
        height: int,
        flags: int = PW_RENDERFULLCONTENT,
    ) -> bytes | None:
        if width <= 0 or height <= 0:
            return None
        # Try client-only PrintWindow first so windowed mode excludes title bar / borders cleanly
        client_flags = flags | PW_CLIENTONLY
        raw = self._capture_dc_bgra(hwnd, width, height, client_flags, use_client_dc=True)
        if raw is not None:
            return raw

        # Fallback to full-window PrintWindow(PW_RENDERFULLCONTENT) and crop the client area
        win_rect = _RECT()
        if not self._user32.GetWindowRect(hwnd, ctypes.byref(win_rect)):
            return None
        win_w = int(win_rect.right - win_rect.left)
        win_h = int(win_rect.bottom - win_rect.top)
        if win_w <= 0 or win_h <= 0:
            return None
        full = self._capture_dc_bgra(hwnd, win_w, win_h, flags, use_client_dc=False)
        if full is None:
            return None
        crect = self.get_client_rect(hwnd)
        dx = max(0, crect.left - int(win_rect.left))
        dy = max(0, crect.top - int(win_rect.top))
        if dx == 0 and dy == 0 and win_w == width and win_h == height:
            return full
        arr = np.frombuffer(full, dtype=np.uint8).reshape(win_h, win_w, 4)
        crop = arr[dy:dy + height, dx:dx + width]
        if crop.shape[0] != height or crop.shape[1] != width:
            return None
        return np.ascontiguousarray(crop).tobytes()

    def post_message(self, hwnd: int, msg: int, wparam: int, lparam: int) -> bool:
        return bool(self._user32.PostMessageW(hwnd, int(msg), int(wparam) & 0xFFFFFFFF, int(lparam) & 0xFFFFFFFF))

    def map_virtual_key(self, vk: int, map_type: int = MAPVK_VK_TO_VSC) -> int:
        return int(self._user32.MapVirtualKeyW(int(vk), int(map_type)))


def create_win32_backend() -> Win32Backend:
    """Create the default platform Win32 backend on Windows; raise clearly elsewhere."""
    if sys.platform != 'win32':
        raise RequestHumanTakeover(
            f'WindowsPCDevice requires Windows (current platform: {sys.platform}); '
            f'use Game.Platform=cloud_web or Android ADB on non-Windows hosts'
        )
    return CtypesWin32Backend()


# ---------------------------------------------------------------------------
# Window discovery
# ---------------------------------------------------------------------------

def _score_window_candidate(
    win: WindowInfo,
    titles: tuple[str, ...] = DEFAULT_WINDOW_TITLES,
    processes: tuple[str, ...] = DEFAULT_PROCESS_NAMES,
    classes: tuple[str, ...] = DEFAULT_WINDOW_CLASSES,
) -> int:
    """Score a candidate window for auto-detection. Higher is better; 0 means no match."""
    proc_lower = (win.process_name or '').strip().lower()
    title_clean = (win.title or '').strip()
    title_lower = title_clean.lower()
    class_clean = (win.class_name or '').strip()

    proc_match = bool(proc_lower and proc_lower in processes)
    class_match = bool(class_clean and class_clean in classes)
    exact_title = any(title_lower == t.lower() for t in titles)
    sub_title = any(t.lower() in title_lower for t in titles)

    if proc_match and (class_match or sub_title):
        score = 100
    elif proc_match:
        score = 85
    elif class_match and sub_title:
        score = 80
    elif exact_title and proc_lower not in IGNORED_PROCESS_NAMES:
        score = 65
    elif sub_title and proc_lower not in IGNORED_PROCESS_NAMES:
        score = 45
    else:
        return 0

    if win.client_rect.is_valid:
        score += 10
    if not win.minimized:
        score += 5
    return score


def find_game_window(
    backend: Win32Backend,
    selector: str | WindowSelector = 'pc:auto',
    titles: tuple[str, ...] = DEFAULT_WINDOW_TITLES,
    processes: tuple[str, ...] = DEFAULT_PROCESS_NAMES,
    classes: tuple[str, ...] = DEFAULT_WINDOW_CLASSES,
) -> WindowInfo | None:
    """
    Locate the Azur Promilia Windows client window according to `selector`.

    Supports:
    - `pc:auto` / `win:auto`: ranked match on process name, `UnityWndClass`, and game title
    - `pc:<hwnd>` / `win:<hwnd>`: explicit HWND lookup
    - `pc:<title>` / `win:<title>`: case-insensitive substring match on title or process name
    """
    sel = selector if isinstance(selector, WindowSelector) else parse_pc_serial(selector)

    if sel.mode == 'hwnd':
        hwnd = int(sel.value)
        if not backend.is_window(hwnd):
            return None
        pid = backend.get_window_pid(hwnd)
        return WindowInfo(
            hwnd=hwnd,
            title=backend.get_window_title(hwnd),
            class_name=backend.get_class_name(hwnd),
            pid=pid,
            process_name=backend.get_process_name(pid) if pid else '',
            visible=backend.is_window_visible(hwnd),
            minimized=backend.is_iconic(hwnd),
            client_rect=backend.get_client_rect(hwnd),
        )

    windows = backend.enum_windows()

    if sel.mode == 'title':
        needle = str(sel.value).strip().lower()
        matches: list[tuple[int, WindowInfo]] = []
        for win in windows:
            title_l = (win.title or '').lower()
            proc_l = (win.process_name or '').lower()
            if title_l == needle:
                rank = 100
            elif needle in title_l:
                rank = 70
            elif needle in proc_l:
                rank = 60
            else:
                continue
            if win.client_rect.is_valid:
                rank += 10
            if not win.minimized:
                rank += 5
            matches.append((rank, win))
        if not matches:
            return None
        matches.sort(key=lambda item: item[0], reverse=True)
        return matches[0][1]

    # Auto-detection
    scored = [
        (score, win)
        for win in windows
        if (score := _score_window_candidate(win, titles=titles, processes=processes, classes=classes)) > 0
    ]
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


# ---------------------------------------------------------------------------
# Pluggable background capture strategies & WinPCScreenshot
# ---------------------------------------------------------------------------

class CaptureStrategy(ABC):
    """Pluggable Windows window-capture strategy returning client RGB `(H, W, 3)` `uint8`."""
    name: str = 'base'

    @abstractmethod
    def is_available(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def capture(self, hwnd: int, rect: ClientRect) -> np.ndarray | None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class PrintWindowStrategy(CaptureStrategy):
    """
    Primary zero-foreground-steal strategy using Win32 `PrintWindow(..., PW_RENDERFULLCONTENT=2)`
    + GDI `CreateCompatibleDC` / `GetDIBits` -> BGRA -> RGB.
    Works cleanly when the game window is covered or unfocused.
    """
    name = 'PrintWindow'

    def __init__(self, backend: Win32Backend, flags: int = PW_RENDERFULLCONTENT):
        self.backend = backend
        self.flags = int(flags)

    def is_available(self) -> bool:
        return self.backend is not None

    def capture(self, hwnd: int, rect: ClientRect) -> np.ndarray | None:
        if not rect.is_valid:
            return None
        raw = self.backend.print_window_bgra(hwnd, rect.width, rect.height, flags=self.flags)
        if not raw:
            return None
        return bgra_bytes_to_rgb(raw, rect.width, rect.height)


class WGCCaptureStrategy(CaptureStrategy):
    """
    Optional Windows Graphics Capture (WGC) / DXGI Desktop Duplication strategy.
    Dynamically checks for optional `windows_capture` or `dxcam` packages; if absent or failing,
    `WinPCScreenshot` falls back automatically to `PrintWindowStrategy`.
    """
    name = 'WGC'

    def __init__(
        self,
        backend: Win32Backend | None = None,
        grab_fn: Callable[[int, ClientRect], np.ndarray | None] | None = None,
    ):
        self.backend = backend
        self._grab_fn = grab_fn
        self._dxcam_camera = None

    def is_available(self) -> bool:
        if self._grab_fn is not None:
            return True
        if sys.platform != 'win32':
            return False
        return (
            importlib.util.find_spec('windows_capture') is not None
            or importlib.util.find_spec('dxcam') is not None
        )

    def capture(self, hwnd: int, rect: ClientRect) -> np.ndarray | None:
        if not rect.is_valid:
            return None
        if self._grab_fn is not None:
            return self._grab_fn(hwnd, rect)
        if sys.platform != 'win32':
            return None
        # Optional DXCam screen-region fallback (note: only valid when unobscured, hence WGC/PrintWindow fallback)
        if importlib.util.find_spec('dxcam') is not None:
            import dxcam  # type: ignore[import-not-found]
            if self._dxcam_camera is None:
                self._dxcam_camera = dxcam.create(output_color='RGB')
            region = (rect.left, rect.top, rect.left + rect.width, rect.top + rect.height)
            frame = self._dxcam_camera.grab(region=region)
            if frame is not None:
                return np.ascontiguousarray(frame, dtype=np.uint8)
        return None

    def close(self) -> None:
        if self._dxcam_camera is not None:
            try:
                self._dxcam_camera.release()
            except Exception:
                pass
            self._dxcam_camera = None


def is_black_frame(image: np.ndarray, threshold: float = 1.0) -> bool:
    """Return True if an RGB frame is effectively pure black (e.g., DWM paused or minimized)."""
    if image is None or image.size == 0:
        return True
    mean_rgb = cv2.mean(image)[:3]
    return sum(mean_rgb) < threshold


class WinPCScreenshot:
    """
    Zero-foreground-steal background screenshot pipeline for a Windows PC game window.

    Features:
    - Pluggable capture strategy chain (optional WGC -> primary `PrintWindow(PW_RENDERFULLCONTENT)`).
    - Minimized-window detection with non-focus-stealing restore (`SW_SHOWNOACTIVATE`) and clear warnings.
    - Pure black-frame detection with actionable guidance.
    - Automatic cropping (16:10 letterbox / 21:9 pillarbox) and resizing to canonical `(720, 1280, 3)` RGB.
    """

    def __init__(
        self,
        backend: Win32Backend,
        strategies: list[CaptureStrategy] | None = None,
        prefer_wgc: bool = False,
        target_size: tuple[int, int] = SCREEN_SIZE,
        letterbox: bool = True,
        auto_restore_minimized: bool = True,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.backend = backend
        self.target_size = target_size
        self.letterbox = letterbox
        self.auto_restore_minimized = auto_restore_minimized
        self._sleep = sleep_fn

        if strategies is not None:
            self.strategies: list[CaptureStrategy] = list(strategies)
        else:
            chain: list[CaptureStrategy] = []
            if prefer_wgc:
                chain.append(WGCCaptureStrategy(backend))
            chain.append(PrintWindowStrategy(backend, flags=PW_RENDERFULLCONTENT))
            self.strategies = chain

        self.last_client_rect: ClientRect = ClientRect(0, 0, 0, 0)
        self.last_mapper: ResolutionMapper | None = None
        self.last_strategy_name: str = ''
        self.consecutive_black_frames: int = 0
        self._fallback_logged: set[str] = set()

    def _ensure_unminimized(self, hwnd: int) -> ClientRect:
        """Check for minimized state; restore without focus (`SW_SHOWNOACTIVATE`) if enabled."""
        if self.backend.is_iconic(hwnd):
            logger.warning(
                'Windows game window is minimized — Windows DWM pauses rendering while minimized. '
                'Restoring without stealing focus (SW_SHOWNOACTIVATE). '
                'Tip: cover the game window with other apps instead of minimizing it.'
            )
            if self.auto_restore_minimized:
                self.backend.show_window_no_activate(hwnd)
                self._sleep(0.15)
        rect = self.backend.get_client_rect(hwnd)
        if not rect.is_valid:
            if self.backend.is_iconic(hwnd):
                raise GameNotRunningError(
                    'Game window remained minimized (0x0 client area); unminimize the window '
                    '(you may leave it behind other windows without focus).'
                )
            raise GameNotRunningError(
                f'Invalid Windows client area {rect.width}x{rect.height} for hwnd={hwnd}'
            )
        return rect

    def _grab_raw_rgb(self, hwnd: int, rect: ClientRect) -> np.ndarray:
        errors: list[str] = []
        for strategy in self.strategies:
            if not strategy.is_available():
                continue
            try:
                frame = strategy.capture(hwnd, rect)
            except Exception as e:
                errors.append(f'{strategy.name}: {type(e).__name__}: {e}')
                if strategy.name not in self._fallback_logged:
                    logger.warning(f'WinPC capture strategy {strategy.name} failed ({e}), falling back')
                    self._fallback_logged.add(strategy.name)
                continue
            if frame is not None and frame.size > 0:
                self.last_strategy_name = strategy.name
                return frame
            errors.append(f'{strategy.name}: empty frame')
            if strategy.name not in self._fallback_logged:
                logger.warning(f'WinPC capture strategy {strategy.name} returned empty frame, falling back')
                self._fallback_logged.add(strategy.name)
        raise GameNotRunningError(f'All WinPC capture strategies failed for hwnd={hwnd}: {"; ".join(errors)}')

    def capture(self, hwnd: int) -> np.ndarray:
        """
        Capture one canonical `(720, 1280, 3)` `uint8` RGB frame from `hwnd` without stealing focus.
        """
        if not self.backend.is_window(hwnd):
            raise GameNotRunningError(f'Game window handle {hwnd} is no longer valid')

        rect = self._ensure_unminimized(hwnd)
        self.last_client_rect = rect
        mapper = ResolutionMapper(
            rect.width, rect.height, target_size=self.target_size, letterbox=self.letterbox,
        )
        self.last_mapper = mapper

        raw_rgb = self._grab_raw_rgb(hwnd, rect)
        image = mapper.normalize_frame(raw_rgb)

        if is_black_frame(image):
            self.consecutive_black_frames += 1
            logger.warning(
                f'Received a pure black frame from Windows client (count={self.consecutive_black_frames}, '
                f'strategy={self.last_strategy_name}). If the window is minimized or in exclusive fullscreen, '
                f'switch the game to Borderless Windowed / Windowed mode and keep it unminimized.'
            )
            if self.backend.is_iconic(hwnd) and self.auto_restore_minimized:
                self.backend.show_window_no_activate(hwnd)
                self._sleep(0.15)
                rect2 = self.backend.get_client_rect(hwnd)
                if rect2.is_valid:
                    self.last_client_rect = rect2
                    mapper = ResolutionMapper(
                        rect2.width, rect2.height, target_size=self.target_size, letterbox=self.letterbox,
                    )
                    self.last_mapper = mapper
                    image = mapper.normalize_frame(self._grab_raw_rgb(hwnd, rect2))
                    if not is_black_frame(image):
                        self.consecutive_black_frames = 0
        else:
            self.consecutive_black_frames = 0

        return image

    def close(self) -> None:
        for strategy in self.strategies:
            try:
                strategy.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Background input translation (`WinPCControl`)
# ---------------------------------------------------------------------------

@dataclass
class _ContactState:
    mode: str  # 'mouse', 'joystick', 'key'
    x: int
    y: int
    key: str | None = None


class WinPCControl:
    """
    Background low-intrusive Win32 input controller using `PostMessageW`.

    Capabilities:
    - Background mouse `click`, `long_click`, `swipe`, `drag` in client coordinates (never calls
      `SetCursorPos` or steals foreground focus).
    - Virtual joystick -> 8-direction `WASD` key-hold translation with OEM scan codes from
      `MapVirtualKeyW`, releasing cleanly on lift.
    - Configurable mobile HUD hotspot -> PC keybind translation in world/combat mode, while
      clicking UI popups directly via `WM_LBUTTONDOWN` / `WM_LBUTTONUP`.
    - Full MaaTouch `TouchBuilder` command dispatcher (`dispatch_touch_commands`) for seamless
      compatibility with APC's `Joystick`, `CombatController`, and `FieldCombat`.
    """

    def __init__(
        self,
        backend: Win32Backend,
        hwnd_provider: Callable[[], int],
        mapper_provider: Callable[[], ResolutionMapper],
        keybinds: dict[str, str] | None = None,
        hud_hotspots: tuple[HudHotspot, ...] | list[HudHotspot] | None = None,
        input_mode: str = 'auto',
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.backend = backend
        self._hwnd_provider = hwnd_provider
        self._mapper_provider = mapper_provider
        self.keybinds: dict[str, str] = dict(DEFAULT_PC_KEYBINDS)
        if keybinds:
            self.keybinds.update(keybinds)
        self.hud_hotspots: tuple[HudHotspot, ...] = (
            tuple(hud_hotspots) if hud_hotspots is not None else DEFAULT_HUD_HOTSPOTS
        )
        self.input_mode = input_mode  # 'auto' | 'world' | 'combat' | 'ui'
        self._sleep = sleep_fn

        self._lock = threading.Lock()
        self._held_keys: set[str] = set()
        self._wasd_keys: set[str] = set()
        self._contacts: dict[int, _ContactState] = {}

    @property
    def held_keys(self) -> frozenset[str]:
        return frozenset(self._held_keys)

    @property
    def move_keys(self) -> tuple[str, str, str, str]:
        return (
            self.keybinds.get('move_forward', 'W'),
            self.keybinds.get('move_backward', 'S'),
            self.keybinds.get('move_left', 'A'),
            self.keybinds.get('move_right', 'D'),
        )

    def set_input_mode(self, mode: str) -> None:
        if mode not in ('auto', 'world', 'combat', 'ui'):
            raise ValueError(f'Unknown WinPC input_mode: {mode!r}')
        self.input_mode = mode

    def _hwnd(self) -> int:
        hwnd = self._hwnd_provider()
        if not hwnd or not self.backend.is_window(hwnd):
            raise GameNotRunningError('Windows PC game window is not available')
        return hwnd

    def _to_client(self, x: float, y: float) -> tuple[int, int]:
        mapper = self._mapper_provider()
        return mapper.scale_point(x, y, clamp=True)

    # -- Keyboard primitives -------------------------------------------------

    def _post_key(self, hwnd: int, key: str, key_up: bool) -> bool:
        vk = resolve_vk(key)
        if vk is None:
            return False
        scan_code = self.backend.map_virtual_key(vk, MAPVK_VK_TO_VSC)
        extended = vk in EXTENDED_VK_CODES
        lparam = make_key_lparam(scan_code, key_up=key_up, repeat_count=1, extended=extended)
        msg = WM_KEYUP if key_up else WM_KEYDOWN
        return self.backend.post_message(hwnd, msg, vk, lparam)

    def key_down(self, key: str) -> bool:
        norm = str(key).strip()
        if not norm:
            return False
        with self._lock:
            if norm in self._held_keys:
                return True
            hwnd = self._hwnd()
            ok = self._post_key(hwnd, norm, key_up=False)
            if ok:
                self._held_keys.add(norm)
            return ok

    def key_up(self, key: str) -> bool:
        norm = str(key).strip()
        if not norm:
            return False
        with self._lock:
            hwnd = self._hwnd()
            ok = self._post_key(hwnd, norm, key_up=True)
            self._held_keys.discard(norm)
            self._wasd_keys.discard(norm)
            return ok

    def press_key(self, key: str, duration: float = 0.05) -> bool:
        """Tap a key (or mouse pseudo-key `LMB`/`RMB`) in the background."""
        norm = str(key or '').strip()
        if not norm:
            return False
        upper = norm.upper()
        if upper == 'LMB':
            self.click_raw(SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2, hold_ms=int(max(duration, 0.02) * 1000))
            return True
        if upper == 'RMB':
            hwnd = self._hwnd()
            cx, cy = self._to_client(SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2)
            lp = make_mouse_lparam(cx, cy)
            self.backend.post_message(hwnd, WM_MOUSEMOVE, 0, lp)
            self.backend.post_message(hwnd, WM_RBUTTONDOWN, MK_RBUTTON, lp)
            self._sleep(max(float(duration), 0.02))
            self.backend.post_message(hwnd, WM_RBUTTONUP, 0, lp)
            return True

        hwnd = self._hwnd()
        ok = self._post_key(hwnd, norm, key_up=False)
        self._sleep(max(float(duration), 0.01))
        self._post_key(hwnd, norm, key_up=True)
        return ok

    def lookup_keybind(self, action: str) -> str | None:
        return self.keybinds.get(action)

    def press_action(self, action: str, duration: float = 0.05) -> bool:
        key = self.lookup_keybind(action)
        if not key:
            return False
        return self.press_key(key, duration=duration)

    def release_all_keys(self) -> None:
        """Release every held keyboard key and active mouse drag contact safely."""
        with self._lock:
            hwnd = None
            try:
                hwnd = self._hwnd_provider()
            except Exception:
                hwnd = None
            valid = bool(hwnd and self.backend.is_window(hwnd))

            for key in sorted(self._held_keys | self._wasd_keys):
                if valid:
                    try:
                        self._post_key(hwnd, key, key_up=True)
                    except Exception:
                        pass
            self._held_keys.clear()
            self._wasd_keys.clear()

            for contact in list(self._contacts.values()):
                if valid and contact.mode == 'mouse':
                    try:
                        cx, cy = self._to_client(contact.x, contact.y)
                        self.backend.post_message(hwnd, WM_LBUTTONUP, 0, make_mouse_lparam(cx, cy))
                    except Exception:
                        pass
                elif valid and contact.mode == 'rmouse':
                    try:
                        cx, cy = self._to_client(contact.x, contact.y)
                        self.backend.post_message(hwnd, WM_RBUTTONUP, 0, make_mouse_lparam(cx, cy))
                    except Exception:
                        pass
            self._contacts.clear()

    # -- Virtual joystick -> WASD --------------------------------------------

    def joystick_move(self, dx: float, dy: float) -> tuple[str, ...]:
        """
        Update held 8-direction WASD keys for screen-space joystick delta `(dx, dy)`.
        Releases obsolete keys before pressing new ones so opposing keys never overlap.
        """
        target = quantize_joystick_wasd(dx, dy, deadzone=JOYSTICK_DEADZONE, move_keys=self.move_keys)
        target_set = set(target)
        with self._lock:
            hwnd = self._hwnd()
            to_release = self._wasd_keys - target_set
            to_press = target_set - self._wasd_keys
            for key in sorted(to_release):
                self._post_key(hwnd, key, key_up=True)
                self._wasd_keys.discard(key)
                self._held_keys.discard(key)
            for key in sorted(to_press):
                self._post_key(hwnd, key, key_up=False)
                self._wasd_keys.add(key)
                self._held_keys.add(key)
        return target

    def joystick_release(self) -> None:
        """Release all movement keys held by the virtual joystick."""
        with self._lock:
            if not self._wasd_keys:
                return
            hwnd = None
            try:
                hwnd = self._hwnd_provider()
            except Exception:
                hwnd = None
            valid = bool(hwnd and self.backend.is_window(hwnd))
            for key in sorted(self._wasd_keys):
                if valid:
                    self._post_key(hwnd, key, key_up=True)
                self._held_keys.discard(key)
            self._wasd_keys.clear()

    # -- HUD hotspot -> PC keybind translation -------------------------------

    def match_hud_action(
        self,
        x: float,
        y: float,
        button_name: str | None = None,
        force_hud_lookup: bool = False,
    ) -> str | None:
        """
        Resolve a canonical `1280x720` click `(x, y)` (and optional APC button name) to a PC
        semantic action name when HUD translation applies, or `None` for direct mouse click.
        """
        if self.input_mode == 'ui' and not force_hud_lookup:
            return None
        if is_ui_direct_click_button(button_name):
            return None

        # Named HUD buttons translate in 'auto', 'world', and 'combat' modes
        if button_name:
            mapped = HUD_BUTTON_NAME_TO_ACTION.get(str(button_name))
            if mapped is not None:
                return mapped

        # Coordinate-based hotspot matching is active in world/combat mode or dedicated HUD contacts
        if self.input_mode in ('world', 'combat') or force_hud_lookup:
            for spot in self.hud_hotspots:
                if spot.contains(x, y):
                    return spot.action

        return None

    # -- Background mouse operations -----------------------------------------

    def click_raw(self, x: float, y: float, hold_ms: int = 50) -> None:
        """Send background `WM_MOUSEMOVE` + `WM_LBUTTONDOWN` + `WM_LBUTTONUP` at canonical `(x, y)`."""
        hwnd = self._hwnd()
        cx, cy = self._to_client(x, y)
        lp = make_mouse_lparam(cx, cy)
        self.backend.post_message(hwnd, WM_MOUSEMOVE, 0, lp)
        self.backend.post_message(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp)
        if hold_ms > 0:
            self._sleep(hold_ms / 1000.0)
        self.backend.post_message(hwnd, WM_LBUTTONUP, 0, lp)

    def click(self, x: float, y: float, hold_ms: int = 50, button_name: str | None = None) -> str:
        """
        Click canonical `(x, y)` in background:
        - Translates mobile HUD hotspots to PC keybinds when in world/combat mode.
        - Clicks UI popups and general coordinates directly via `WM_LBUTTONDOWN` / `WM_LBUTTONUP`.

        Returns:
            str: `'key:<KEY>'` if translated to a keybind, `'mouse'` if sent as a mouse click.
        """
        action = self.match_hud_action(x, y, button_name=button_name)
        if action:
            key = self.lookup_keybind(action)
            if key and key.upper() not in ('LMB', 'RMB'):
                self.press_key(key, duration=max(hold_ms / 1000.0, 0.03))
                return f'key:{key}'
            if key and key.upper() == 'RMB':
                self.press_key('RMB', duration=max(hold_ms / 1000.0, 0.03))
                return 'key:RMB'
        self.click_raw(x, y, hold_ms=hold_ms)
        return 'mouse'

    def long_click(self, x: float, y: float, duration: float = 1.0, button_name: str | None = None) -> str:
        """Long-click canonical `(x, y)` or hold the corresponding HUD keybind for `duration` seconds."""
        duration = max(float(duration), 0.05)
        action = self.match_hud_action(x, y, button_name=button_name)
        if action:
            key = self.lookup_keybind(action)
            if key and key.upper() not in ('LMB', 'RMB'):
                self.press_key(key, duration=duration)
                return f'key:{key}'
        self.click_raw(x, y, hold_ms=int(round(duration * 1000)))
        return 'mouse'

    def swipe(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
        duration: float = 0.2,
        steps: int | None = None,
    ) -> str:
        """
        Smooth background mouse drag from canonical `p1` to `p2` via interpolated `WM_MOUSEMOVE`
        with `MK_LBUTTON` held. If `p1` originates in the mobile joystick area in world/combat mode,
        translates to a WASD key hold for `duration` seconds instead.
        """
        duration = max(float(duration), 0.05)
        if self.input_mode in ('world', 'combat') and is_joystick_origin(p1[0], p1[1]):
            dx = float(p2[0]) - float(p1[0])
            dy = float(p2[1]) - float(p1[1])
            keys = self.joystick_move(dx, dy)
            try:
                self._sleep(duration)
            finally:
                self.joystick_release()
            return f'wasd:{"+".join(keys)}' if keys else 'wasd:none'

        hwnd = self._hwnd()
        n_steps = max(int(steps) if steps is not None else int(duration / 0.016), 4)
        step_sec = duration / n_steps

        sx, sy = self._to_client(p1[0], p1[1])
        start_lp = make_mouse_lparam(sx, sy)
        self.backend.post_message(hwnd, WM_MOUSEMOVE, 0, start_lp)
        self.backend.post_message(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, start_lp)

        last_lp = start_lp
        for i in range(1, n_steps + 1):
            t = i / float(n_steps)
            nx = p1[0] + (p2[0] - p1[0]) * t
            ny = p1[1] + (p2[1] - p1[1]) * t
            cx, cy = self._to_client(nx, ny)
            last_lp = make_mouse_lparam(cx, cy)
            self._sleep(step_sec)
            self.backend.post_message(hwnd, WM_MOUSEMOVE, MK_LBUTTON, last_lp)

        self.backend.post_message(hwnd, WM_LBUTTONUP, 0, last_lp)
        return 'mouse'

    def drag(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
        duration: float = 0.3,
        hold_end_ms: int = 140,
        steps: int | None = None,
    ) -> str:
        """
        Smooth background drag with an end hold (prevents UI list fling after release).
        """
        if self.input_mode in ('world', 'combat') and is_joystick_origin(p1[0], p1[1]):
            return self.swipe(p1, p2, duration=duration + hold_end_ms / 1000.0, steps=steps)

        hwnd = self._hwnd()
        points = insert_swipe(p0=p1, p3=p2, speed=20)
        if steps is not None and steps >= 2:
            points = [
                [
                    int(round(p1[0] + (p2[0] - p1[0]) * i / steps)),
                    int(round(p1[1] + (p2[1] - p1[1]) * i / steps)),
                ]
                for i in range(steps + 1)
            ]
        step_sec = max(duration / max(len(points) - 1, 1), 0.01)

        sx, sy = self._to_client(points[0][0], points[0][1])
        start_lp = make_mouse_lparam(sx, sy)
        self.backend.post_message(hwnd, WM_MOUSEMOVE, 0, start_lp)
        self.backend.post_message(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, start_lp)

        last_lp = start_lp
        for pt in points[1:]:
            cx, cy = self._to_client(pt[0], pt[1])
            last_lp = make_mouse_lparam(cx, cy)
            self._sleep(step_sec)
            self.backend.post_message(hwnd, WM_MOUSEMOVE, MK_LBUTTON, last_lp)

        if hold_end_ms > 0:
            self._sleep(hold_end_ms / 1000.0)
            self.backend.post_message(hwnd, WM_MOUSEMOVE, MK_LBUTTON, last_lp)
        self.backend.post_message(hwnd, WM_LBUTTONUP, 0, last_lp)
        return 'mouse'

    # -- Text input & Back key -----------------------------------------------

    def input_text(self, text: str, clear: bool = True) -> None:
        """Type ASCII/Unicode text into a focused PC game input field via `WM_CHAR` + `Enter`."""
        hwnd = self._hwnd()
        if clear:
            self._post_key(hwnd, 'END', key_up=False)
            self._post_key(hwnd, 'END', key_up=True)
            for _ in range(24):
                self._post_key(hwnd, 'BACKSPACE', key_up=False)
                self._post_key(hwnd, 'BACKSPACE', key_up=True)
        for ch in str(text):
            self.backend.post_message(hwnd, WM_CHAR, ord(ch), 1)
            self._sleep(0.01)
        self._post_key(hwnd, 'ENTER', key_up=False)
        self._sleep(0.02)
        self._post_key(hwnd, 'ENTER', key_up=True)

    def key_back(self) -> None:
        """Send `Escape` (`WM_KEYDOWN`/`WM_KEYUP`) as the PC equivalent of Android BACK."""
        self.press_key('Escape', duration=0.04)

    # -- MaaTouch TouchBuilder dispatcher ------------------------------------

    def dispatch_touch_commands(self, commands: list[str]) -> None:
        """
        Translate MaaTouch-format `TouchBuilder` commands into background Win32 inputs:
        - `CONTACT_JOYSTICK` (1) or downs inside the joystick zone -> 8-direction WASD key holds.
        - `CONTACT_CAMERA` (2) / `CONTACT_ACTION` (3) on HUD hotspots -> PC keybind press/hold.
        - General drags/taps (including camera drags on empty screen) -> background mouse messages.
        """
        segments = _parse_touch_commands(commands)
        if not segments:
            return
        hwnd = self._hwnd()
        for kind, payload in segments:
            if kind == 'wait':
                self._sleep(payload / 1000.0)
                continue
            for ev in payload:
                op = ev[0]
                contact = ev[1]
                if op == 'd':
                    x, y = ev[2], ev[3]
                    self._touch_down(hwnd, contact, x, y)
                elif op == 'm':
                    x, y = ev[2], ev[3]
                    self._touch_move(hwnd, contact, x, y)
                elif op == 'u':
                    self._touch_up(hwnd, contact)

    def _touch_down(self, hwnd: int, contact: int, x: int, y: int) -> None:
        # 1. Virtual joystick contact -> WASD hold mode
        if contact == CONTACT_JOYSTICK or (
            self.input_mode != 'ui' and is_joystick_origin(x, y)
        ):
            self._contacts[contact] = _ContactState(mode='joystick', x=x, y=y)
            dx = x - JOYSTICK_CENTER[0]
            dy = y - JOYSTICK_CENTER[1]
            if math.hypot(dx, dy) >= JOYSTICK_DEADZONE:
                self.joystick_move(dx, dy)
            return

        # 2. World/combat HUD action contacts (jump, dash, fly up/down, mount, skills)
        is_hud_contact = contact in (CONTACT_CAMERA, CONTACT_ACTION)
        action = self.match_hud_action(x, y, force_hud_lookup=is_hud_contact)
        if action:
            key = self.lookup_keybind(action)
            if key and key.upper() == 'RMB':
                cx, cy = self._to_client(x, y)
                lp = make_mouse_lparam(cx, cy)
                self.backend.post_message(hwnd, WM_MOUSEMOVE, 0, lp)
                self.backend.post_message(hwnd, WM_RBUTTONDOWN, MK_RBUTTON, lp)
                self._contacts[contact] = _ContactState(mode='rmouse', x=x, y=y)
                return
            if key and key.upper() not in ('LMB', 'RMB'):
                self._contacts[contact] = _ContactState(mode='key', x=x, y=y, key=key)
                self.key_down(key)
                return

        # 3. Direct background mouse press
        cx, cy = self._to_client(x, y)
        lp = make_mouse_lparam(cx, cy)
        self.backend.post_message(hwnd, WM_MOUSEMOVE, 0, lp)
        self.backend.post_message(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp)
        self._contacts[contact] = _ContactState(mode='mouse', x=x, y=y)

    def _touch_move(self, hwnd: int, contact: int, x: int, y: int) -> None:
        state = self._contacts.get(contact)
        if state is None:
            if contact == CONTACT_JOYSTICK:
                state = _ContactState(mode='joystick', x=x, y=y)
                self._contacts[contact] = state
            else:
                return
        state.x, state.y = x, y
        if state.mode == 'joystick':
            self.joystick_move(x - JOYSTICK_CENTER[0], y - JOYSTICK_CENTER[1])
        elif state.mode == 'mouse':
            cx, cy = self._to_client(x, y)
            self.backend.post_message(hwnd, WM_MOUSEMOVE, MK_LBUTTON, make_mouse_lparam(cx, cy))

    def _touch_up(self, hwnd: int, contact: int) -> None:
        state = self._contacts.pop(contact, None)
        if state is None:
            if contact == CONTACT_JOYSTICK:
                self.joystick_release()
            return
        if state.mode == 'joystick':
            self.joystick_release()
        elif state.mode == 'key' and state.key:
            self.key_up(state.key)
        elif state.mode == 'mouse':
            cx, cy = self._to_client(state.x, state.y)
            self.backend.post_message(hwnd, WM_LBUTTONUP, 0, make_mouse_lparam(cx, cy))
        elif state.mode == 'rmouse':
            cx, cy = self._to_client(state.x, state.y)
            self.backend.post_message(hwnd, WM_RBUTTONUP, 0, make_mouse_lparam(cx, cy))


# ---------------------------------------------------------------------------
# Full APC Device implementation (`WindowsPCDevice`)
# ---------------------------------------------------------------------------

class WindowsPCDevice(StuckAndClickMixin, DeviceBase):
    """
    Native Windows PC background device driver for AzurPromiliaCopilot (APC).

    Implements the complete APC `Device` contract (`screenshot`, `click`, `multi_click`,
    `long_click`, `swipe`, `swipe_vector`, `swipe_timed`, `drag`, `TouchBuilder` / `touch_send`,
    `input_text`, `key_back`, `is_ime_shown`, `app_is_running`, `app_start`, `app_stop`,
    `reconnect`, `on_idle`, `resolution`, stuck & click guards, live preview).
    """

    is_cloud_web = False
    is_win_pc = True
    package = 'win_pc.manjuu.promilia'
    orientation = 0

    def __init__(
        self,
        config,
        *,
        backend: Win32Backend | None = None,
        strategies: list[CaptureStrategy] | None = None,
        keybinds: dict[str, str] | None = None,
        hud_hotspots: tuple[HudHotspot, ...] | list[HudHotspot] | None = None,
        prefer_wgc: bool = False,
        input_mode: str = 'auto',
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        super().__init__(config)
        self.detect_record = set()
        self.click_record = collections.deque(maxlen=30)
        self.stuck_timer = Timer(60, count=60).start()
        self.stuck_timer_long = Timer(300, count=300).start()

        raw_serial = str(getattr(config, 'Emulator_Serial', '') or 'pc:auto').strip()
        self.serial = raw_serial if is_win_pc_serial(raw_serial) else 'pc:auto'
        self.selector = parse_pc_serial(self.serial)
        self._sleep = sleep_fn
        self._backend: Win32Backend = backend if backend is not None else create_win32_backend()
        self._hwnd: int | None = None
        self._pid: int = 0
        self._window_title: str = ''
        self._screen_size_checked = False
        self._screen_black_checked = False
        self._screenshot_interval = Timer(0.1)

        self.capture = WinPCScreenshot(
            self._backend,
            strategies=strategies,
            prefer_wgc=prefer_wgc,
            target_size=SCREEN_SIZE,
            letterbox=True,
            auto_restore_minimized=True,
            sleep_fn=sleep_fn,
        )
        self.control = WinPCControl(
            self._backend,
            hwnd_provider=self._require_hwnd,
            mapper_provider=self._current_mapper,
            keybinds=keybinds,
            hud_hotspots=hud_hotspots,
            input_mode=input_mode,
            sleep_fn=sleep_fn,
        )

        logger.attr('Platform', 'win_pc')
        logger.attr('Serial', self.serial)
        self._attach_window(required=False)
        self.screenshot_interval_set()

    # -- Window handle & resolution properties -------------------------------

    @property
    def backend(self) -> Win32Backend:
        return self._backend

    @property
    def hwnd(self) -> int | None:
        return self._hwnd

    @property
    def window_title(self) -> str:
        return self._window_title

    @property
    def client_rect(self) -> ClientRect:
        if self._hwnd and self._backend.is_window(self._hwnd):
            rect = self._backend.get_client_rect(self._hwnd)
            if rect.is_valid:
                return rect
        if self.capture.last_client_rect.is_valid:
            return self.capture.last_client_rect
        return ClientRect(0, 0, SCREEN_SIZE[0], SCREEN_SIZE[1])

    @property
    def resolution(self) -> tuple[int, int]:
        """Actual Windows client pixel resolution `(width, height)`."""
        rect = self.client_rect
        return rect.width, rect.height

    @property
    def mapper(self) -> ResolutionMapper:
        return self._current_mapper()

    def scale_point(self, x: float, y: float, clamp: bool = False) -> tuple[int, int]:
        """Map canonical `1280x720` point `(x, y)` to actual Windows client pixels."""
        return self._current_mapper().scale_point(x, y, clamp=clamp)

    def _current_mapper(self) -> ResolutionMapper:
        rect = self.client_rect
        if rect.is_valid:
            return ResolutionMapper(rect.width, rect.height, target_size=SCREEN_SIZE, letterbox=True)
        if self.capture.last_mapper is not None:
            return self.capture.last_mapper
        return ResolutionMapper(SCREEN_SIZE[0], SCREEN_SIZE[1], target_size=SCREEN_SIZE, letterbox=True)

    def _attach_window(self, required: bool = False) -> bool:
        if self._hwnd and self._backend.is_window(self._hwnd):
            return True
        info = find_game_window(self._backend, self.selector)
        if info is None:
            self._hwnd = None
            self._pid = 0
            self._window_title = ''
            if required:
                raise GameNotRunningError(
                    f'Windows game window not found for selector "{self.serial}". '
                    f'Please start Azur Promilia (蓝色星原：旅谣) in Windowed or Borderless Windowed mode.'
                )
            return False
        self._hwnd = info.hwnd
        self._pid = info.pid
        self._window_title = info.title
        logger.attr('Window', f'hwnd={info.hwnd} title={info.title!r} proc={info.process_name!r}')
        if info.client_rect.is_valid:
            logger.attr('ClientSize', f'{info.client_rect.width}x{info.client_rect.height}')
        return True

    def _require_hwnd(self) -> int:
        self._attach_window(required=True)
        assert self._hwnd is not None
        return self._hwnd

    def get_orientation(self) -> int:
        return 0

    # -- AppControl interface ------------------------------------------------

    def app_process_alive(self) -> bool:
        if self._pid > 0 and self._backend.is_process_alive(self._pid):
            return True
        if self._attach_window(required=False):
            return self._pid <= 0 or self._backend.is_process_alive(self._pid)
        return False

    def app_current(self) -> str:
        return self.package if self.app_is_running() else ''

    def app_is_running(self) -> bool:
        if not self._attach_window(required=False):
            return False
        if not self._hwnd or not self._backend.is_window(self._hwnd):
            self._hwnd = None
            return False
        if self._pid > 0 and not self._backend.is_process_alive(self._pid):
            self._hwnd = None
            return False
        return True

    def app_start(self) -> None:
        logger.hr('WindowsPC app start', level=2)
        if self._attach_window(required=False):
            if self._hwnd and self._backend.is_iconic(self._hwnd):
                logger.info('Restoring minimized Windows game window without stealing focus (SW_SHOWNOACTIVATE)')
                self._backend.show_window_no_activate(self._hwnd)
                self._sleep(0.2)
            self._screen_size_checked = False
            self._screen_black_checked = False
            self.stuck_record_clear()
            self.click_record_clear()
            return

        exe_path = str(getattr(self.config, 'Game_ExecutablePath', '') or '').strip()
        if exe_path and os.path.isfile(exe_path):
            logger.info(f'Launching Windows PC game client: {exe_path}')
            self._backend.launch_process(exe_path)
            deadline = time.monotonic() + 30.0
            while time.monotonic() < deadline:
                self._sleep(0.5)
                if self._attach_window(required=False):
                    self.stuck_record_clear()
                    self.click_record_clear()
                    return
            raise GameNotRunningError(f'Timed out waiting for game window after launching {exe_path}')

        raise GameNotRunningError(
            f'Windows PC game window not found for "{self.serial}". '
            f'Please start Azur Promilia (蓝色星原：旅谣) before running APC.'
        )

    def app_stop(self) -> None:
        logger.info('WindowsPC app stop')
        self.control.release_all_keys()
        if self._hwnd and self._backend.is_window(self._hwnd):
            self._backend.close_window(self._hwnd)
        self._hwnd = None
        self.stuck_record_clear()
        self.click_record_clear()

    def reconnect(self) -> None:
        logger.info('WindowsPC reconnect')
        self.control.release_all_keys()
        self._hwnd = None
        self._attach_window(required=False)

    def adb_reconnect(self) -> None:
        """Compatibility alias for tasks calling adb_reconnect()."""
        self.reconnect()

    def on_idle(self) -> None:
        self.control.release_all_keys()
        super().on_idle()

    # -- Screenshot interface ------------------------------------------------

    def screenshot_win_pc(self) -> np.ndarray:
        """Capture one canonical `1280x720` RGB frame from the Windows game client."""
        hwnd = self._require_hwnd()
        return self.capture.capture(hwnd)

    @property
    def screenshot_method(self):
        try:
            return self.__dict__['screenshot_method']
        except KeyError:
            pass
        func = self.screenshot_win_pc
        self.__dict__['screenshot_method'] = func
        return func

    @screenshot_method.setter
    def screenshot_method(self, value):
        self.__dict__['screenshot_method'] = value

    def screenshot(self) -> np.ndarray:
        self.stuck_record_check()
        self._screenshot_interval.wait()
        self._screenshot_interval.reset()

        image = None
        for _ in range(2):
            image = self.screenshot_method()
            if self.check_screen_size(image) and self.check_screen_black(image):
                break

        self.image = image
        self._image_time = time.time()
        self._on_new_screenshot()
        self.screenshot_deque_append(image)
        self.backend_send_preview()
        return self.image

    def screenshot_interval_set(self, interval=None) -> None:
        if interval is None:
            origin = self.config.Optimization_ScreenshotInterval
            interval = limit_in(origin, 0.1, 0.3)
            if interval != origin:
                logger.warning(f'Optimization.ScreenshotInterval {origin} is revised to {interval}')
                self.config.Optimization_ScreenshotInterval = interval
        elif interval == 'combat':
            origin = self.config.Optimization_CombatScreenshotInterval
            interval = limit_in(origin, 0.3, 1.0)
            if interval != origin:
                logger.warning(f'Optimization.CombatScreenshotInterval {origin} is revised to {interval}')
                self.config.Optimization_CombatScreenshotInterval = interval
        elif isinstance(interval, (int, float)):
            pass
        else:
            logger.warning(f'Unknown screenshot interval: {interval}')
            raise ValueError(f'Unknown screenshot interval: {interval}')

        if interval != self._screenshot_interval.limit:
            logger.info(f'Screenshot interval set to {interval}s')
            self._screenshot_interval.limit = interval

    def check_screen_size(self, image: np.ndarray) -> bool:
        if self._screen_size_checked:
            return True
        height, width = image.shape[:2]
        logger.attr('Screen_size', f'{width}x{height}')
        if (width, height) == SCREEN_SIZE:
            self._screen_size_checked = True
            return True
        logger.critical(f'WindowsPC resolution mismatch: {width}x{height}, expected {SCREEN_SIZE[0]}x{SCREEN_SIZE[1]}')
        raise RequestHumanTakeover(f'WindowsPC resolution mismatch: {width}x{height}')

    def check_screen_black(self, image: np.ndarray) -> bool:
        if self._screen_black_checked:
            return True
        if is_black_frame(image):
            logger.warning('Received a pure black screenshot from WindowsPC')
            self._screen_black_checked = True
            return False
        self._screen_black_checked = True
        return True

    # -- Touch / Control / Input interface -----------------------------------

    @cached_property
    def touch(self) -> TouchBuilder:
        return TouchBuilder(self)

    def touch_send(self, builder: TouchBuilder) -> None:
        commands = list(builder.commands)
        builder.clear()
        self.control.dispatch_touch_commands(commands)

    def maatouch_send(self, builder: TouchBuilder) -> None:
        """Compatibility alias for callers invoking maatouch_send directly."""
        self.touch_send(builder)

    def maatouch_release(self) -> None:
        self.control.release_all_keys()

    def set_input_mode(self, mode: str) -> None:
        self.control.set_input_mode(mode)

    def press_key(self, key: str, duration: float = 0.05) -> bool:
        return self.control.press_key(key, duration=duration)

    def press_action(self, action: str, duration: float = 0.05) -> bool:
        return self.control.press_action(action, duration=duration)

    def _resolve_button_point(self, button) -> tuple[int, int, str]:
        if isinstance(button, (tuple, list)) and len(button) == 2:
            x, y = ensure_int(button[0], button[1])
            return x, y, f'POINT({x},{y})'
        resolved = get_button(button)
        x, y = random_rectangle_point(resolved.button)
        x, y = ensure_int(x, y)
        return x, y, str(resolved)

    def click(self, button, control_check: bool = True) -> None:
        if isinstance(button, (tuple, list)) and len(button) == 2:
            x, y, name = self._resolve_button_point(button)
            if control_check:
                self.handle_control_check(name)
        else:
            resolved = get_button(button)
            if control_check:
                self.handle_control_check(resolved)
            x, y = random_rectangle_point(resolved.button)
            x, y = ensure_int(x, y)
            name = str(resolved)
        logger.info('Click %s @ %s' % (point2str(x, y), name))
        self.control.click(x, y, hold_ms=50, button_name=name)

    def multi_click(self, button, n: int, interval=(0.1, 0.2)) -> None:
        resolved = button if isinstance(button, (tuple, list)) else get_button(button)
        self.handle_control_check(resolved)
        click_timer = Timer(0.1)
        for _ in range(n):
            remain = ensure_time(interval) - click_timer.current_time()
            if remain > 0:
                self._sleep(remain)
            click_timer.reset()
            self.click(resolved, control_check=False)

    def long_click(self, button, duration=(1, 1.2)) -> None:
        duration_sec = ensure_time(duration)
        if isinstance(button, (tuple, list)) and len(button) == 2:
            x, y, name = self._resolve_button_point(button)
            self.handle_control_check(name)
        else:
            resolved = get_button(button)
            self.handle_control_check(resolved)
            x, y = random_rectangle_point(resolved.button)
            x, y = ensure_int(x, y)
            name = str(resolved)
        logger.info('Click %s @ %s %ss' % (point2str(x, y), name, duration_sec))
        self.control.long_click(x, y, duration=duration_sec, button_name=name)

    def swipe_timed(self, p1, p2, duration: float = 0.2) -> None:
        p1 = ensure_int(*p1)
        p2 = ensure_int(*p2)
        self.control.swipe(p1, p2, duration=max(float(duration), 0.05))

    def swipe_adb(self, p1, p2, duration: float = 0.2) -> None:
        """Compatibility alias for callers expecting timed swipe."""
        self.swipe_timed(p1, p2, duration=duration)

    def swipe(self, p1, p2, duration=(0.1, 0.2), name: str = 'SWIPE', distance_check: bool = True) -> None:
        self.handle_control_check(name)
        p1, p2 = ensure_int(*p1), ensure_int(*p2)
        duration_sec = ensure_time(duration)
        logger.info('Swipe %s -> %s, %s' % (point2str(*p1), point2str(*p2), duration_sec))
        if distance_check and np.linalg.norm(np.subtract(p1, p2)) < 10:
            logger.info('Swipe distance < 10px, dropped')
            return
        self.control.swipe(p1, p2, duration=duration_sec)

    def swipe_vector(
        self,
        vector,
        box=(123, 159, 1175, 628),
        random_range=(0, 0, 0, 0),
        padding: int = 15,
        duration=(0.1, 0.2),
        name: str = 'SWIPE',
        distance_check: bool = True,
    ) -> None:
        vector = np.array(vector)
        vector += random_rectangle_point(random_range)
        box = np.array(box) + np.append(np.abs(vector) + padding, -np.abs(vector) - padding) / 2
        box = box.astype(int)
        if box[2] <= box[0]:
            box[0] = box[2] = (box[0] + box[2]) // 2
        if box[3] <= box[1]:
            box[1] = box[3] = (box[1] + box[3]) // 2
        center = np.array(random_rectangle_point(box))
        start_point = center - vector / 2
        end_point = start_point + vector
        self.swipe(start_point, end_point, duration=duration, name=name, distance_check=distance_check)

    def drag(self, p1, p2, point_random=(-10, -10, 10, 10), name: str = 'DRAG') -> None:
        self.handle_control_check(name)
        p1, p2 = ensure_int(*p1), ensure_int(*p2)
        logger.info('Drag %s -> %s' % (point2str(*p1), point2str(*p2)))
        p1_r = np.array(p1) - random_rectangle_point(point_random)
        p2_r = np.array(p2) - random_rectangle_point(point_random)
        self.control.drag(tuple(p1_r.tolist()), tuple(p2_r.tolist()), duration=0.25, hold_end_ms=140)

    def is_ime_shown(self) -> bool:
        return False

    def input_text(self, text: str, name: str = 'INPUT_TEXT', clear: bool = True) -> None:
        self.handle_control_check(name)
        logger.info(f'Input text (WindowsPC): {text}')
        self.control.input_text(text, clear=clear)

    def key_back(self, name: str = 'KEY_BACK') -> None:
        self.handle_control_check(name)
        logger.info('Key BACK (WindowsPC Escape)')
        self.control.key_back()
