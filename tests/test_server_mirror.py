import hashlib
import json
import socket

import pytest

from deploy.updater_mirror import (
    ChecksumRequiredError,
    UpdateDownloadError,
    download_and_verify,
    github_pack_url,
    github_release_url,
    normalize_sha256,
    redact_cdk,
    resolve_download_sources,
    sha256_file,
    validate_url,
    verify_sha256,
    wrap_proxy_url,
)
from module.config.server import (
    SERVERS,
    ServerSpec,
    all_valid_packages,
    detect_server_from_package,
    get_server,
    ocr_lang_for_package,
    servertime_for_package,
)


class TestServerRegistry:
    def test_all_four_servers_registered(self):
        assert set(SERVERS.keys()) == {'cn_official', 'cn_bilibili', 'jp', 'global'}
        assert SERVERS['cn_official'].name == '官服'
        assert SERVERS['cn_bilibili'].name == 'B服'
        assert SERVERS['jp'].name == '日服'
        assert SERVERS['global'].name == '国际服'

    def test_ocr_lang_and_reset_time_routing(self):
        cn = get_server('cn_official')
        bili = get_server('cn_bilibili')
        jp = get_server('jp')
        gl = get_server('global')

        assert (cn.ocr_lang, cn.utc_offset, cn.reset_time_str) == ('zh-CN', 8, '04:00')
        assert (bili.ocr_lang, bili.utc_offset, bili.reset_time_str) == ('zh-CN', 8, '04:00')
        assert (jp.ocr_lang, jp.utc_offset, jp.reset_time_str) == ('ja-JP', 9, '04:00')
        assert (gl.ocr_lang, gl.utc_offset, gl.reset_time_str) == ('en-US', 8, '04:00')

        assert isinstance(cn, ServerSpec)
        assert cn.primary_package == 'com.manjuu.promilia'
        assert 'com.manjuu.promilia' in all_valid_packages()

    @pytest.mark.parametrize('pkg,expected_id,expected_ocr', [
        ('com.manjuu.promilia', 'cn_official', 'zh-CN'),
        (' COM.MANJUU.PROMILIA ', 'cn_official', 'zh-CN'),
        ('com.manjuu.promilia.bilibili', 'cn_bilibili', 'zh-CN'),
        ('com.bilibili.promilia', 'cn_bilibili', 'zh-CN'),
        ('com.manjuu.promilia.jp', 'jp', 'ja-JP'),
        ('com.yostarjp.promilia', 'jp', 'ja-JP'),
        ('com.manjuu.promilia.en', 'global', 'en-US'),
        ('com.manjuu.promilia.global', 'global', 'en-US'),
        ('com.manjuu.promilia.channel.bilibili', 'cn_bilibili', 'zh-CN'),
    ])
    def test_detect_server_from_package(self, pkg, expected_id, expected_ocr):
        spec = detect_server_from_package(pkg)
        assert spec is not None
        assert spec.id == expected_id
        assert ocr_lang_for_package(pkg) == expected_ocr

    @pytest.mark.parametrize('pkg', [None, '', 'auto', 'com.example.other', 'com.android.settings'])
    def test_detect_server_returns_none_for_unknown_or_auto(self, pkg):
        assert detect_server_from_package(pkg) is None
        assert ocr_lang_for_package(pkg) == 'zh-CN'

    def test_servertime_and_unknown_server_error(self):
        from datetime import timedelta

        assert servertime_for_package('com.manjuu.promilia.jp').tz.utcoffset(None) == timedelta(hours=9)
        assert servertime_for_package('auto').tz.utcoffset(None) == timedelta(hours=8)
        with pytest.raises(ValueError, match='Unknown server'):
            get_server('kr')


class TestMirrorUpdater:
    def test_url_builders_and_validation(self):
        rel = github_release_url('v0.3.2', 'apc-win-x64.zip')
        assert rel == 'https://github.com/X-Zero-L/AzurPromiliaCopilot/releases/download/v0.3.2/apc-win-x64.zip'
        pack = github_pack_url('latest.pack')
        assert pack == 'https://raw.githubusercontent.com/X-Zero-L/AzurPromiliaCopilot/refs/heads/packs/packrepo/latest.pack'
        assert wrap_proxy_url(rel, 'https://gh-proxy.com/') == f'https://gh-proxy.com/{rel}'
        assert wrap_proxy_url(rel, 'https://mirror.example/fetch?u={url}') == f'https://mirror.example/fetch?u={rel}'
        with pytest.raises(ValueError):
            validate_url('http://insecure.example/a.zip')
        assert validate_url('https://secure.example/a.zip') == 'https://secure.example/a.zip'

    def test_priority_order_with_mirrorchyan_cdk(self):
        direct = github_release_url('v0.3.2', 'apc.zip')
        payload = b'apc-release-binary'
        digest = hashlib.sha256(payload).hexdigest()

        def fake_get(url, timeout):
            assert 'cdk=MY_SECRET_CDK' in url
            assert timeout == 5.0
            return json.dumps({
                'code': 0,
                'msg': 'success',
                'data': {
                    'version_name': 'v0.3.2',
                    'url': 'https://cdn.mirrorchyan.com/apc/v0.3.2.zip',
                    'sha256': digest,
                    'filesize': len(payload),
                },
            }).encode('utf-8')

        sources = resolve_download_sources(
            direct,
            expected_sha256=digest,
            mirrorchyan_cdk='MY_SECRET_CDK',
            proxy_mirrors=('https://gh-proxy.com/',),
            api_timeout=5.0,
            http_get=fake_get,
        )
        assert [s.source for s in sources] == ['mirrorchyan', 'gh_proxy', 'github_direct']
        assert sources[0].url == 'https://cdn.mirrorchyan.com/apc/v0.3.2.zip'
        assert sources[1].url == f'https://gh-proxy.com/{direct}'
        assert sources[2].url == direct

    def test_skips_mirrorchyan_when_no_cdk(self):
        direct = github_release_url('v0.3.2', 'apc.zip')
        sources = resolve_download_sources(
            direct,
            mirrorchyan_cdk='',
            proxy_mirrors=('https://gh-proxy.com/', 'https://ghfast.top/'),
            http_get=lambda url, timeout: pytest.fail('must not query MirrorChyan without CDK'),
        )
        assert [s.source for s in sources] == ['gh_proxy', 'gh_proxy', 'github_direct']

    def test_timeout_safe_fallback_and_cdk_redaction(self, tmp_path):
        direct = github_release_url('v0.3.2', 'apc.zip')
        payload = b'verified-apc-archive-bytes'
        digest = hashlib.sha256(payload).hexdigest()
        dest = str(tmp_path / 'apc.zip')
        secret_cdk = 'TOP_SECRET_CDK_998877'

        def failing_mc(url, timeout):
            raise socket.timeout(f'timed out requesting {url}')

        calls = []

        def flaky_stream(url, timeout):
            calls.append((url, timeout))
            if url.startswith('https://gh-proxy.com/'):
                raise TimeoutError('proxy read timeout')
            if url.startswith('https://ghfast.top/'):
                yield b'corrupted-bytes-wrong-hash'
                return
            yield payload[:10]
            yield payload[10:]

        result = download_and_verify(
            dest,
            direct,
            expected_sha256=digest,
            mirrorchyan_cdk=secret_cdk,
            proxy_mirrors=('https://gh-proxy.com/', 'https://ghfast.top/'),
            api_timeout=3.0,
            download_timeout=12.0,
            http_get=failing_mc,
            http_stream=flaky_stream,
        )

        assert result.source.source == 'github_direct'
        assert result.sha256 == digest
        assert result.size == len(payload)
        assert verify_sha256(dest, digest) is True
        assert sha256_file(dest) == digest
        with open(dest, 'rb') as f:
            assert f.read() == payload

        # All prior failures recorded, CDK completely scrubbed
        assert [name for name, _ in result.attempts] == ['mirrorchyan', 'gh_proxy', 'gh_proxy']
        for _name, err in result.attempts:
            assert secret_cdk not in err
        assert secret_cdk not in redact_cdk(f'https://x?cdk={secret_cdk}&a=1', secret_cdk)
        # No leftover .part files in tmp_path
        assert [p.name for p in tmp_path.iterdir()] == ['apc.zip']

    def test_mirrorchyan_api_error_falls_back_to_proxy(self, tmp_path):
        direct = github_release_url('v0.3.2', 'apc.zip')
        payload = b'from-domestic-proxy'
        digest = hashlib.sha256(payload).hexdigest()
        dest = str(tmp_path / 'apc.zip')

        def invalid_cdk_api(url, timeout):
            return json.dumps({'code': 7001, 'msg': 'CDK expired'}).encode('utf-8')

        def proxy_stream(url, timeout):
            assert url.startswith('https://gh-proxy.com/')
            yield payload

        result = download_and_verify(
            dest,
            direct,
            expected_sha256=digest,
            mirrorchyan_cdk='EXPIRED_CDK',
            proxy_mirrors=('https://gh-proxy.com/',),
            http_get=invalid_cdk_api,
            http_stream=proxy_stream,
        )
        assert result.source.source == 'gh_proxy'
        assert result.attempts[0][0] == 'mirrorchyan'
        assert '7001' in result.attempts[0][1]

    def test_mandatory_sha256_rejects_missing_or_malformed(self, tmp_path):
        direct = github_release_url('v0.3.2', 'apc.zip')
        dest = str(tmp_path / 'apc.zip')

        with pytest.raises(ChecksumRequiredError):
            download_and_verify(
                dest,
                direct,
                expected_sha256=None,
                http_stream=lambda u, t: pytest.fail('must not download without mandatory SHA-256'),
            )
        with pytest.raises(ChecksumRequiredError):
            normalize_sha256('not-a-valid-sha')
        with pytest.raises(ChecksumRequiredError):
            verify_sha256(dest, '')
        assert not (tmp_path / 'apc.zip').exists()

    def test_all_sources_checksum_mismatch_leaves_no_output_file(self, tmp_path):
        direct = github_release_url('v0.3.2', 'apc.zip')
        expected = hashlib.sha256(b'good-data').hexdigest()
        dest = str(tmp_path / 'apc.zip')

        with pytest.raises(UpdateDownloadError) as exc_info:
            download_and_verify(
                dest,
                direct,
                expected_sha256=expected,
                proxy_mirrors=('https://gh-proxy.com/',),
                http_stream=lambda u, t: iter([b'tampered-data']),
            )

        assert len(exc_info.value.attempts) == 2
        assert all('SHA-256 mismatch' in err for _, err in exc_info.value.attempts)
        assert not (tmp_path / 'apc.zip').exists()
        assert list(tmp_path.iterdir()) == []
