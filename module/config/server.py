"""
Multi-server registry for Azur Promilia (官服 / B服 / 日服 / 国际服).

Centralizes Android package names, OCR language routing, asset language codes,
and daily server reset timezone/hour metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from alasio.base.servertime import ServerTime

DEFAULT_SERVER = 'cn_official'


@dataclass(frozen=True)
class ServerSpec:
    """Metadata for a single Azur Promilia game server/region."""
    id: str
    name: str
    packages: Tuple[str, ...]
    ocr_lang: str
    asset_lang: str
    utc_offset: int
    reset_hour: int = 4
    reset_minute: int = 0
    timezone_name: str = 'UTC+8'

    @property
    def primary_package(self) -> str:
        return self.packages[0]

    @property
    def reset_time_str(self) -> str:
        return f'{self.reset_hour:02d}:{self.reset_minute:02d}'

    def servertime(self) -> ServerTime:
        """Return an Alasio ServerTime bound to this server's UTC offset."""
        return ServerTime(self.utc_offset)


SERVERS: Dict[str, ServerSpec] = {
    'cn_official': ServerSpec(
        id='cn_official',
        name='官服',
        packages=('com.manjuu.promilia',),
        ocr_lang='zh-CN',
        asset_lang='cn',
        utc_offset=8,
        reset_hour=4,
        timezone_name='UTC+8',
    ),
    'cn_bilibili': ServerSpec(
        id='cn_bilibili',
        name='B服',
        packages=('com.manjuu.promilia.bilibili', 'com.bilibili.promilia'),
        ocr_lang='zh-CN',
        asset_lang='cn',
        utc_offset=8,
        reset_hour=4,
        timezone_name='UTC+8',
    ),
    'jp': ServerSpec(
        id='jp',
        name='日服',
        packages=('com.manjuu.promilia.jp', 'com.yostarjp.promilia'),
        ocr_lang='ja-JP',
        asset_lang='jp',
        utc_offset=9,
        reset_hour=4,
        timezone_name='JST',
    ),
    'global': ServerSpec(
        id='global',
        name='国际服',
        packages=('com.manjuu.promilia.en', 'com.manjuu.promilia.global'),
        ocr_lang='en-US',
        asset_lang='en',
        utc_offset=8,
        reset_hour=4,
        timezone_name='UTC+8',
    ),
}

PACKAGE_TO_SERVER: Dict[str, ServerSpec] = {
    pkg.lower(): spec
    for spec in SERVERS.values()
    for pkg in spec.packages
}


def get_server(server_id: str) -> ServerSpec:
    """
    Look up a ServerSpec by server id.

    Raises:
        ValueError: If `server_id` is not registered in SERVERS
    """
    spec = SERVERS.get(server_id)
    if spec is None:
        raise ValueError(f'Unknown server {server_id!r}, expected one of {sorted(SERVERS)}')
    return spec


def detect_server_from_package(pkg: Optional[str]) -> Optional[ServerSpec]:
    """
    Detect the ServerSpec from an Android package name.

    Returns:
        ServerSpec | None: Matched server spec, or None for 'auto', empty, or unrecognized packages
    """
    if not pkg or not isinstance(pkg, str):
        return None
    normalized = pkg.strip().lower()
    if not normalized or normalized == 'auto':
        return None

    direct = PACKAGE_TO_SERVER.get(normalized)
    if direct is not None:
        return direct

    # Channel suffix fallback strictly scoped to Azur Promilia packages
    if 'promilia' not in normalized:
        return None
    if 'bilibili' in normalized or normalized.endswith('.bili'):
        return SERVERS['cn_bilibili']
    if normalized.endswith('.jp') or '.jp.' in normalized:
        return SERVERS['jp']
    if normalized.endswith('.en') or normalized.endswith('.global') or '.global.' in normalized:
        return SERVERS['global']
    return None


def ocr_lang_for_package(pkg: Optional[str], default: str = 'zh-CN') -> str:
    """Return the OCR language tag ('zh-CN', 'ja-JP', 'en-US') routed for `pkg`."""
    spec = detect_server_from_package(pkg)
    return spec.ocr_lang if spec is not None else default


def servertime_for_package(pkg: Optional[str]) -> ServerTime:
    """Return a ServerTime matching `pkg`'s server, defaulting to cn_official (UTC+8)."""
    spec = detect_server_from_package(pkg) or SERVERS[DEFAULT_SERVER]
    return spec.servertime()


def all_valid_packages() -> Dict[str, str]:
    """Return {package_name: server_id} across all registered servers."""
    return {
        pkg: spec.id
        for spec in SERVERS.values()
        for pkg in spec.packages
    }
