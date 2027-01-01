"""Unit tests for Official & Bilibili (B服) package detection, Bilibili SDK focus guard, and login."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from module.base.button import ClickButton
from module.config.server import (
    SERVERS,
    detect_server_from_package,
    is_channel_sdk_package,
    is_promilia_package,
)
from module.device.app_control import AppControl
from module.device.config import DeviceConfig
from module.exception import RequestHumanTakeover
from tasks.login.login import Login

ROOT = Path(__file__).resolve().parents[2]


def _ocr_row(text: str, box=(560, 460, 720, 510)):
    return SimpleNamespace(ocr_text=text, button=ClickButton(box, name=text))


def test_server_registry_has_only_real_servers():
    assert set(SERVERS.keys()) == {'cn_official', 'cn_bilibili', 'cn_bilibili_cloud', 'jp_official'}
    assert detect_server_from_package('com.manjuu.promilia').id == 'cn_official'
    assert detect_server_from_package('com.manjuu.promilia.bilibili').id == 'cn_bilibili'
    assert detect_server_from_package('com.bilibili.promilia').id == 'cn_bilibili'
    assert detect_server_from_package('cn_bilibili_cloud').id == 'cn_bilibili_cloud'
    jp = detect_server_from_package('com.Yostar.AzurpromiliaJP')
    assert jp.id == 'jp_official' and jp.asset_lang == 'jp' and jp.utc_offset == 8 and jp.reset_hour == 4

    alas_cfg = json.loads((ROOT / 'module/config/alas/alas_config.json').read_text(encoding='utf-8'))
    pkg_options = alas_cfg['card-Alas-Game']['Game']['PackageName']['option']
    assert pkg_options == [
        'auto',
        'com.manjuu.promilia',
        'com.manjuu.promilia.bilibili',
        'cn_bilibili_cloud',
        'com.Yostar.AzurpromiliaJP',
        'custom',
    ]

    # Custom package input fallback still works without polluting SERVERS with non-existent OEM channels
    assert is_promilia_package('com.manjuu.promilia.customtest')
    assert detect_server_from_package('com.manjuu.promilia.customtest').id == 'cn_custom'
    assert not is_promilia_package('com.android.settings')


def test_app_control_auto_detects_bilibili_and_dual_install_foreground():
    dc = DeviceConfig()
    assert hasattr(dc, 'Game_CustomPackage')

    # 1. Single B服 package installed -> auto-detected zero-config
    app = AppControl.__new__(AppControl)
    app.config = SimpleNamespace(Game_PackageName='auto', Game_CustomPackage='')
    app.adb_shell = lambda cmd: 'package:com.android.shell\npackage:com.manjuu.promilia.bilibili\n'
    assert app.package == 'com.manjuu.promilia.bilibili'

    # 2. Both 官服 and B服 installed side-by-side -> locks onto foreground B服 automatically!
    app2 = AppControl.__new__(AppControl)
    app2.config = SimpleNamespace(Game_PackageName='auto', Game_CustomPackage='')
    app2.adb_shell = lambda cmd: (
        'package:com.manjuu.promilia\npackage:com.manjuu.promilia.bilibili\n'
        if 'pm list' in cmd
        else 'mCurrentFocus=Window{123 u0 com.manjuu.promilia.bilibili/com.unity3d.player.UnityPlayerActivity}'
    )
    assert app2.package == 'com.manjuu.promilia.bilibili'

    # 3. Custom package input
    app3 = AppControl.__new__(AppControl)
    app3.config = SimpleNamespace(Game_PackageName='custom', Game_CustomPackage='com.manjuu.promilia.test')
    assert app3.package == 'com.manjuu.promilia.test'


def test_bilibili_sdk_overlay_package_recognition():
    assert is_channel_sdk_package('tv.danmaku.bili')
    assert is_channel_sdk_package('com.bsgamesdk.sdk')
    assert is_channel_sdk_package('com.bilibili.app.in')
    assert not is_channel_sdk_package('com.manjuu.promilia.bilibili')


def test_bilibili_sdk_login_modals():
    clicked = []
    swiped = []
    login = Login.__new__(Login)
    login.device = SimpleNamespace(
        click=lambda btn: clicked.append(btn),
        swipe=lambda a, b: swiped.append((a, b)),
    )

    # 1. Bilibili SDK User Agreement & Privacy Policy modal -> clicks 同意 (and checks box on retry)
    rows_agree = [
        _ocr_row('哔哩哔哩游戏用户协议与隐私政策', (420, 150, 860, 190)),
        _ocr_row('我已阅读并同意用户协议和隐私政策', (440, 430, 840, 460)),
        _ocr_row('不同意', (430, 500, 560, 545)),
        _ocr_row('同意', (700, 500, 840, 545)),
    ]
    assert login.handle_channel_sdk_login(rows=rows_agree) is True
    assert clicked[-1].area == (700, 500, 840, 545)

    # Second attempt ticks checkbox + scrolls before clicking 同意
    clicked.clear()
    assert login.handle_channel_sdk_login(rows=rows_agree) is True
    assert len(clicked) == 2 and clicked[0].name == 'SDK_AGREE_CHECKBOX'
    assert len(swiped) == 1

    # 2. Saved-account Bilibili SDK login card -> clicks 登录, never clicks 切换账号
    clicked.clear()
    rows_bili_saved = [
        _ocr_row('bilibili', (580, 150, 700, 190)),
        _ocr_row('欢迎回来，星原旅者', (490, 260, 790, 300)),
        _ocr_row('切换账号', (580, 520, 700, 555)),
        _ocr_row('登录', (480, 430, 800, 485)),
    ]
    assert login.handle_channel_sdk_login(rows=rows_bili_saved) is True
    assert len(clicked) == 1 and clicked[0].area == (480, 430, 800, 485)

    # 3. Payment / crystal dialog is strictly ignored by SDK handler
    clicked.clear()
    rows_pay = [
        _ocr_row('购买秘虹晶礼包', (500, 200, 780, 240)),
        _ocr_row('确认登录', (540, 460, 740, 510)),
    ]
    assert login.handle_channel_sdk_login(rows=rows_pay) is False
    assert clicked == []

    # 4. Signed-out SDK asking for phone/password raises RequestHumanTakeover after 4 checks
    rows_unauth = [
        _ocr_row('哔哩哔哩账号登录', (500, 160, 780, 200)),
        _ocr_row('请输入手机号', (450, 260, 750, 300)),
        _ocr_row('获取验证码', (760, 260, 880, 300)),
        _ocr_row('登录', (480, 430, 800, 485)),
    ]
    for _ in range(3):
        assert login.handle_channel_sdk_login(rows=rows_unauth) is False
    with pytest.raises(RequestHumanTakeover):
        login.handle_channel_sdk_login(rows=rows_unauth)

    # 5. Title-screen 开始旅程 OCR fallback taps LOGIN_START immediately and marks _login_start_clicked
    clicked.clear()
    login._login_start_clicked = False
    rows_title = [
        _ocr_row('371141.3371141', (10, 690, 260, 715)),
        _ocr_row('开始旅程', (580, 530, 700, 570)),
    ]
    assert login.handle_channel_sdk_login(rows=rows_title) is True
    assert login._login_start_clicked is True
    assert len(clicked) == 1 and clicked[0].name == 'LOGIN_START'


def test_bilibili_sdk_secondary_agreement_confirm_picks_foreground_button():
    import numpy as np

    # Dimmed background modal (luma ~90) behind bright foreground confirm dialog (luma ~220)
    img = np.full((720, 1280, 3), 90, dtype=np.uint8)
    img[405:455, 660:880] = 225  # foreground `同意`
    img[555:605, 660:920] = 105  # dimmed background `同意`

    clicked = []
    swiped = []
    login = Login.__new__(Login)
    login._sdk_agree_attempts = 1
    login.device = SimpleNamespace(
        image=img,
        click=lambda btn: clicked.append(btn),
        swipe=lambda a, b: swiped.append((a, b)),
    )

    rows_secondary = [
        _ocr_row('用户协议与隐私政策提示', (460, 110, 820, 150)),
        _ocr_row('我已仔细阅读并同意所有协议内容。', (440, 290, 840, 330)),
        _ocr_row('重新阅读', (370, 410, 590, 450)),
        _ocr_row('同意', (660, 410, 880, 450)),
        _ocr_row('拒绝', (340, 560, 560, 600)),
        _ocr_row('同意', (660, 560, 920, 600)),
    ]
    assert login.handle_channel_sdk_login(rows=rows_secondary) is True
    assert len(clicked) == 1
    assert clicked[0].area == (660, 410, 880, 450)
    assert swiped == []

    # Next modal: bilibili游戏隐私政策提示 -> clicks `同意`
    clicked.clear()
    rows_bili_privacy = [
        _ocr_row('bilibili游戏隐私政策提示', (460, 110, 820, 150)),
        _ocr_row('我们将依据《哔哩哔哩隐私政策》来帮助您了解', (260, 190, 1000, 240)),
        _ocr_row('拒绝', (440, 550, 600, 605)),
        _ocr_row('同意', (660, 550, 820, 605)),
    ]
    assert login.handle_channel_sdk_login(rows=rows_bili_privacy) is True
    assert clicked[-1].area == (660, 550, 820, 605)


def test_subscription_letter_is_closed():
    """12-21 report: the 飞信订约 附加服务 letter after login has no close text, a tap outside closes it."""
    clicked = []
    login = Login.__new__(Login)
    login.device = SimpleNamespace(click=lambda btn: clicked.append(btn))
    rows = [
        _ocr_row('附加服务', (520, 140, 760, 180)),
        _ocr_row('飞信订约存续期间,在【交易站】处提交订单,', (330, 250, 960, 280)),
        _ocr_row('将享受', (330, 290, 430, 320)),
        _ocr_row('收益提升5%的额外福利!', (470, 290, 860, 320)),
    ]
    assert login.handle_channel_sdk_login(rows=rows) is True
    assert clicked and clicked[-1].name == 'SUBSCRIPTION_LETTER_CLOSE'
    # an unrelated 附加服务 text alone is not taken for the letter
    clicked.clear()
    assert login.handle_channel_sdk_login(rows=[_ocr_row('附加服务', (520, 140, 760, 180))]) is False
    assert not clicked


@pytest.mark.parametrize('title, close, wait', [
    ('アズールプロミリア没有响应', '关闭应用', '等待'),
    ('アズールプロミリアは応答していません', 'アプリを閉じる', '待機'),
    ("アズールプロミリア isn't responding", 'Close app', 'Wait'),
])
def test_game_not_responding(title, close, wait):
    # JP 01-01: the start label behind the dialog was tapped 12 times
    clicked = []
    login = Login.__new__(Login)
    login.device = SimpleNamespace(click=clicked.append)
    rows = [
        _ocr_row('36345832.36345832.36345832.36345832', (200, 75, 420, 90)),
        _ocr_row(title, (440, 290, 840, 325)),
        _ocr_row(close, (470, 360, 560, 385)),
        _ocr_row(wait, (470, 410, 520, 435)),
        _ocr_row('旅を始める', (560, 560, 720, 600)),
    ]
    assert login.handle_channel_sdk_login(rows=rows) is True
    assert [button.area for button in clicked] == [(470, 410, 520, 435)]
    # the button not read: no tap on the label behind it
    clicked.clear()
    assert login.handle_channel_sdk_login(rows=rows[:3] + rows[4:]) is False
    assert not clicked
