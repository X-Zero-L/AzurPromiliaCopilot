"""
Prioritized release / update-pack mirror resolver and SHA-256 verified downloader
for AzurPromiliaCopilot (APC).

Resolution priority:
    1. Mirror酱 (MirrorChyan) CDK API — when a CDK and resource_id are configured
    2. Domestic GitHub acceleration proxy mirrors — in configured order
    3. Direct GitHub Releases / raw.githubusercontent.com pack channel

Every download enforces a socket timeout and mandatory SHA-256 verification before
atomically committing the destination file.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
import re
import socket
import tempfile
from typing import Callable, Iterable, List, Optional, Sequence, Tuple
import urllib.error
import urllib.parse
import urllib.request

GITHUB_OWNER = 'X-Zero-L'
GITHUB_REPO = 'AzurPromiliaCopilot'
PACKS_BRANCH = 'packs'

MIRRORCHYAN_API_BASE = 'https://mirrorchyan.com/api/resources'
DEFAULT_MIRRORCHYAN_RESOURCE = 'apc'

# Ordered domestic GitHub acceleration proxies (prefix or "{url}" template)
DEFAULT_PROXY_MIRRORS: Tuple[str, ...] = (
    'https://gh-proxy.com/',
    'https://ghfast.top/',
)

DEFAULT_API_TIMEOUT = 10.0
DEFAULT_DOWNLOAD_TIMEOUT = 30.0
_SHA256_RE = re.compile(r'^[0-9a-fA-F]{64}$')
_CHUNK_SIZE = 65536


class UpdaterError(Exception):
    """Base error for updater mirror resolution and downloads."""


class ChecksumRequiredError(UpdaterError, ValueError):
    """Raised when no valid SHA-256 checksum is supplied for mandatory verification."""


class ChecksumMismatchError(UpdaterError):
    """Raised when a downloaded file does not match its expected SHA-256 checksum."""

    def __init__(self, expected: str, actual: str, source: str = ''):
        self.expected = expected.lower()
        self.actual = actual.lower()
        self.source = source
        prefix = f'[{source}] ' if source else ''
        super().__init__(f'{prefix}SHA-256 mismatch: expected {self.expected}, got {self.actual}')


class UpdateDownloadError(UpdaterError):
    """Raised when all candidate download sources fail."""

    def __init__(self, message: str, attempts: Sequence[Tuple[str, str]] = ()):
        self.attempts = tuple(attempts)
        super().__init__(message)


@dataclass(frozen=True)
class ResolvedSource:
    """One candidate download source in resolution priority order."""
    source: str  # 'mirrorchyan', 'gh_proxy', 'github_direct'
    url: str
    version: Optional[str] = None
    sha256: Optional[str] = None
    expected_size: Optional[int] = None
    mirror: Optional[str] = None


@dataclass(frozen=True)
class DownloadResult:
    """Outcome of a verified download."""
    path: str
    source: ResolvedSource
    sha256: str
    size: int
    attempts: Tuple[Tuple[str, str], ...] = field(default_factory=tuple)


def normalize_sha256(checksum: Optional[str]) -> str:
    """
    Validate and normalize a 64-character hexadecimal SHA-256 digest.

    Raises:
        ChecksumRequiredError: If missing, empty, or malformed
    """
    if not checksum or not isinstance(checksum, str):
        raise ChecksumRequiredError('Mandatory SHA-256 checksum is required')
    cleaned = checksum.strip().lower()
    if cleaned.startswith('sha256:'):
        cleaned = cleaned[7:].strip()
    if not _SHA256_RE.fullmatch(cleaned):
        raise ChecksumRequiredError(f'Invalid SHA-256 checksum format: {checksum!r}')
    return cleaned


def redact_cdk(text: str, cdk: Optional[str]) -> str:
    """Scrub a Mirror酱 CDK from logs and error messages."""
    if not text:
        return ''
    out = re.sub(r'(cdk=)[^&\s]+', r'\1***', text)
    if cdk and cdk.strip():
        out = out.replace(cdk.strip(), '***')
    return out


def validate_url(url: str, allow_http: bool = False) -> str:
    """Ensure a resolved URL uses https (or http only when explicitly allowed)."""
    parsed = urllib.parse.urlparse(url)
    allowed = ('https', 'http') if allow_http else ('https',)
    if parsed.scheme not in allowed or not parsed.netloc:
        raise ValueError(f'Unsupported or insecure URL: {url!r}')
    return url


def github_release_url(
    tag: str,
    asset: str,
    owner: str = GITHUB_OWNER,
    repo: str = GITHUB_REPO,
) -> str:
    """Build a direct GitHub Releases asset download URL."""
    safe_tag = urllib.parse.quote(tag.strip('/'), safe='.+_-')
    safe_asset = urllib.parse.quote(asset.strip('/'), safe='.+_-')
    return f'https://github.com/{owner}/{repo}/releases/download/{safe_tag}/{safe_asset}'


def github_pack_url(
    pack_path: str,
    owner: str = GITHUB_OWNER,
    repo: str = GITHUB_REPO,
    branch: str = PACKS_BRANCH,
) -> str:
    """Build a direct raw.githubusercontent.com packrepo download URL."""
    rel = pack_path.lstrip('/')
    return f'https://raw.githubusercontent.com/{owner}/{repo}/refs/heads/{branch}/packrepo/{rel}'


def wrap_proxy_url(direct_url: str, proxy_mirror: str) -> str:
    """Wrap a direct GitHub URL with a domestic GitHub acceleration proxy mirror."""
    proxy = proxy_mirror.strip()
    if '{url}' in proxy:
        return proxy.format(url=direct_url)
    return f'{proxy.rstrip("/")}/{direct_url}'


def sha256_file(path: str, chunk_size: int = _CHUNK_SIZE) -> str:
    """Compute the lowercase hex SHA-256 digest of a file on disk."""
    hasher = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_sha256(path: str, expected_sha256: str) -> bool:
    """
    Verify a file on disk against a mandatory SHA-256 digest using constant-time comparison.

    Raises:
        ChecksumRequiredError: If `expected_sha256` is missing or malformed
    """
    expected = normalize_sha256(expected_sha256)
    actual = sha256_file(path)
    return hmac.compare_digest(actual, expected)


def _default_http_get(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': 'AzurPromiliaCopilot-Updater/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _default_http_stream(url: str, timeout: float) -> Iterable[bytes]:
    req = urllib.request.Request(url, headers={'User-Agent': 'AzurPromiliaCopilot-Updater/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            chunk = resp.read(_CHUNK_SIZE)
            if not chunk:
                break
            yield chunk


def query_mirrorchyan(
    cdk: str,
    resource_id: str = DEFAULT_MIRRORCHYAN_RESOURCE,
    current_version: str = '',
    os_name: str = 'win',
    arch: str = 'x64',
    channel: str = 'stable',
    timeout: float = DEFAULT_API_TIMEOUT,
    api_base: str = MIRRORCHYAN_API_BASE,
    http_get: Optional[Callable[[str, float], bytes]] = None,
    allow_http: bool = False,
) -> ResolvedSource:
    """
    Query the Mirror酱 (MirrorChyan) CDK API for the latest release package URL and SHA-256.

    Raises:
        UpdaterError: On timeout, network failure, non-zero API code, or invalid response payload
    """
    cleaned_cdk = (cdk or '').strip()
    if not cleaned_cdk:
        raise UpdaterError('MirrorChyan CDK is not configured')
    safe_res = urllib.parse.quote(resource_id.strip('/'), safe='._-')
    params = {
        'cdk': cleaned_cdk,
        'os': os_name,
        'arch': arch,
        'channel': channel,
    }
    if current_version:
        params['current_version'] = current_version
    query = urllib.parse.urlencode(params)
    api_url = f'{api_base.rstrip("/")}/{safe_res}/latest?{query}'
    validate_url(api_url, allow_http=allow_http)

    fetcher = http_get or _default_http_get
    try:
        raw = fetcher(api_url, timeout)
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
        raise UpdaterError(f'MirrorChyan request failed: {redact_cdk(str(exc), cleaned_cdk)}') from exc

    try:
        payload = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as exc:
        raise UpdaterError(f'MirrorChyan returned invalid JSON: {exc}') from exc

    if not isinstance(payload, dict):
        raise UpdaterError('MirrorChyan response is not a JSON object')

    code = payload.get('code')
    if code != 0:
        msg = redact_cdk(str(payload.get('msg', '')), cleaned_cdk)
        raise UpdaterError(f'MirrorChyan API error code={code}: {msg}')

    data = payload.get('data') or {}
    download_url = data.get('url') if isinstance(data, dict) else None
    if not download_url or not isinstance(download_url, str):
        raise UpdaterError('MirrorChyan response missing data.url')
    validate_url(download_url, allow_http=allow_http)

    sha_raw = data.get('sha256')
    sha_norm = normalize_sha256(sha_raw) if sha_raw else None
    filesize = data.get('filesize')
    return ResolvedSource(
        source='mirrorchyan',
        url=download_url,
        version=data.get('version_name'),
        sha256=sha_norm,
        expected_size=int(filesize) if isinstance(filesize, int) else None,
        mirror='mirrorchyan',
    )


def resolve_download_sources(
    direct_url: str,
    *,
    expected_sha256: Optional[str] = None,
    mirrorchyan_cdk: Optional[str] = None,
    mirrorchyan_resource: str = DEFAULT_MIRRORCHYAN_RESOURCE,
    current_version: str = '',
    os_name: str = 'win',
    arch: str = 'x64',
    channel: str = 'stable',
    proxy_mirrors: Sequence[str] = DEFAULT_PROXY_MIRRORS,
    api_timeout: float = DEFAULT_API_TIMEOUT,
    http_get: Optional[Callable[[str, float], bytes]] = None,
    allow_http: bool = False,
    errors: Optional[List[Tuple[str, str]]] = None,
) -> List[ResolvedSource]:
    """
    Build prioritized download candidates:
        1. Mirror酱 CDK API (when `mirrorchyan_cdk` is provided; timeout/API errors fall back safely)
        2. Domestic GitHub acceleration proxy mirrors
        3. Direct GitHub URL

    Args:
        direct_url: Direct GitHub Releases or raw.githubusercontent.com URL
        expected_sha256: Known SHA-256 digest for the target artifact (optional here; mandatory on download)
        mirrorchyan_cdk: Optional Mirror酱 CDK secret
        errors: Optional list populated with (source, redacted_error) if Mirror酱 lookup fails

    Returns:
        list[ResolvedSource]: Ordered download candidates
    """
    validate_url(direct_url, allow_http=allow_http)
    norm_sha = normalize_sha256(expected_sha256) if expected_sha256 else None
    sources: List[ResolvedSource] = []

    if mirrorchyan_cdk and mirrorchyan_cdk.strip():
        try:
            mc = query_mirrorchyan(
                cdk=mirrorchyan_cdk,
                resource_id=mirrorchyan_resource,
                current_version=current_version,
                os_name=os_name,
                arch=arch,
                channel=channel,
                timeout=api_timeout,
                http_get=http_get,
                allow_http=allow_http,
            )
            # Prefer explicit caller checksum if provided, else MirrorChyan's checksum
            if norm_sha and not mc.sha256:
                mc = ResolvedSource(
                    source=mc.source,
                    url=mc.url,
                    version=mc.version,
                    sha256=norm_sha,
                    expected_size=mc.expected_size,
                    mirror=mc.mirror,
                )
            sources.append(mc)
        except UpdaterError as exc:
            if errors is not None:
                errors.append(('mirrorchyan', redact_cdk(str(exc), mirrorchyan_cdk)))

    for proxy in proxy_mirrors:
        if not proxy or not proxy.strip():
            continue
        proxied = wrap_proxy_url(direct_url, proxy)
        validate_url(proxied, allow_http=allow_http)
        sources.append(ResolvedSource(
            source='gh_proxy',
            url=proxied,
            sha256=norm_sha,
            mirror=proxy.strip(),
        ))

    sources.append(ResolvedSource(
        source='github_direct',
        url=direct_url,
        sha256=norm_sha,
        mirror='github',
    ))
    return sources


def download_and_verify(
    dest_path: str,
    direct_url: str,
    *,
    expected_sha256: Optional[str] = None,
    mirrorchyan_cdk: Optional[str] = None,
    mirrorchyan_resource: str = DEFAULT_MIRRORCHYAN_RESOURCE,
    current_version: str = '',
    os_name: str = 'win',
    arch: str = 'x64',
    channel: str = 'stable',
    proxy_mirrors: Sequence[str] = DEFAULT_PROXY_MIRRORS,
    api_timeout: float = DEFAULT_API_TIMEOUT,
    download_timeout: float = DEFAULT_DOWNLOAD_TIMEOUT,
    http_get: Optional[Callable[[str, float], bytes]] = None,
    http_stream: Optional[Callable[[str, float], Iterable[bytes]]] = None,
    allow_http: bool = False,
) -> DownloadResult:
    """
    Download an update artifact across prioritized mirror sources with timeout-safe fallback
    and mandatory SHA-256 checksum verification before atomically writing `dest_path`.

    Raises:
        ChecksumRequiredError: If neither caller nor Mirror酱 provides a valid SHA-256 digest
        UpdateDownloadError: If every candidate source fails (timeout, network, or checksum mismatch)
    """
    attempts: List[Tuple[str, str]] = []
    sources = resolve_download_sources(
        direct_url,
        expected_sha256=expected_sha256,
        mirrorchyan_cdk=mirrorchyan_cdk,
        mirrorchyan_resource=mirrorchyan_resource,
        current_version=current_version,
        os_name=os_name,
        arch=arch,
        channel=channel,
        proxy_mirrors=proxy_mirrors,
        api_timeout=api_timeout,
        http_get=http_get,
        allow_http=allow_http,
        errors=attempts,
    )

    caller_sha = normalize_sha256(expected_sha256) if expected_sha256 else None
    if caller_sha is None and not any(src.sha256 for src in sources):
        raise ChecksumRequiredError('Mandatory SHA-256 checksum is required before downloading')

    streamer = http_stream or _default_http_stream
    dest_dir = os.path.dirname(os.path.abspath(dest_path)) or '.'
    os.makedirs(dest_dir, exist_ok=True)

    for src in sources:
        target_sha = caller_sha or src.sha256
        if not target_sha:
            attempts.append((src.source, 'skipped: no SHA-256 checksum available for source'))
            continue

        fd, tmp_path = tempfile.mkstemp(prefix='.apc-update-', suffix='.part', dir=dest_dir)
        try:
            hasher = hashlib.sha256()
            size = 0
            with os.fdopen(fd, 'wb') as out_f:
                for chunk in streamer(src.url, download_timeout):
                    if not chunk:
                        continue
                    out_f.write(chunk)
                    hasher.update(chunk)
                    size += len(chunk)

            actual_sha = hasher.hexdigest()
            if not hmac.compare_digest(actual_sha, target_sha):
                raise ChecksumMismatchError(expected=target_sha, actual=actual_sha, source=src.source)

            os.replace(tmp_path, dest_path)
            return DownloadResult(
                path=dest_path,
                source=src,
                sha256=actual_sha,
                size=size,
                attempts=tuple(attempts),
            )
        except Exception as exc:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            attempts.append((src.source, redact_cdk(str(exc), mirrorchyan_cdk)))

    summary = '; '.join(f'{name}: {err}' for name, err in attempts)
    raise UpdateDownloadError(f'All update sources failed ({summary})', attempts=attempts)
