import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_Game_Platform = t.Literal['android', 'cloud_web', 'scrcpy']
LITERAL_Game_PackageName = t.Literal[
    'auto', 'com.manjuu.promilia', 'com.manjuu.promilia.bilibili', 'cn_bilibili_cloud', 'com.Yostar.AzurpromiliaJP',
    'custom',
]


class Game(a.GroupBase):
    Platform: LITERAL_Game_Platform = 'android'
    PackageName: LITERAL_Game_PackageName = 'auto'
    CustomPackage: str = ''


LITERAL_CloudGame_Provider = t.Literal['official', 'bilibili', 'custom']
LITERAL_CloudGame_Quality = t.Literal['raw', 'uhd', 'hd', 'sd']
LITERAL_CloudGame_Fps = t.Literal['30', '60']


class CloudGame(a.GroupBase):
    Provider: LITERAL_CloudGame_Provider = 'official'
    CustomUrl: str = ''
    BrowserPath: str = 'auto'
    Headless: bool = True
    Quality: LITERAL_CloudGame_Quality = 'raw'
    Fps: LITERAL_CloudGame_Fps = '30'
    IdleExit: bool = True


LITERAL_Screenshot_Method = t.Literal['auto', 'ADB', 'scrcpy']


class Screenshot(a.GroupBase):
    Method: LITERAL_Screenshot_Method = 'auto'
