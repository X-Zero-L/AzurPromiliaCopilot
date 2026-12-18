import collections
import struct
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from alasio.adb.protocol.const import AdbStreamClosed

from module.device.scrcpy import PACKET_FLAG_CONFIG, PACKET_FLAG_KEY_FRAME, ScrcpyError, ScrcpyStream
from module.device.screenshot import Screenshot

CODEC_H264 = 0x68323634


def handshake(name=b'FakePhone', codec_id=CODEC_H264):
    return b'\x00' + name.ljust(64, b'\x00') + struct.pack('>I', codec_id)


def session_packet(width=1280, height=720):
    return struct.pack('>III', 0x80000000, width, height)


def config_packet(payload=b'\x01'):
    return struct.pack('>QI', PACKET_FLAG_CONFIG, len(payload)) + payload


def media_packet(payload, key=False):
    flags = PACKET_FLAG_KEY_FRAME if key else 0
    return struct.pack('>QI', flags | 1000, len(payload)) + payload


class FakeStream:
    """An ADB stream with a queue of chunks, mimicking `AdbStreamTCP`."""

    def __init__(self, chunks=(), state='opened'):
        self.chunks = collections.deque(chunks)
        self.state = state

    def push(self, data):
        self.chunks.append(data)

    def take_chunks(self):
        out = []
        while self.chunks:
            out.append(self.chunks.popleft())
        return out

    def take_data(self):
        return b''.join(self.take_chunks())

    def close(self):
        self.state = 'closed'


class FakeAdb:
    def __init__(self, opens=()):
        self.opens = collections.deque(opens)
        self.services = []

    def open_stream(self, service):
        self.services.append(service)
        if not service.startswith('localabstract:'):
            raise AssertionError(f'Unexpected service: {service}')
        if not self.opens:
            raise AssertionError('No stream prepared')
        item = self.opens.popleft()
        if isinstance(item, Exception):
            raise item
        return item


class FakeConnection:
    def __init__(self, tmp_path, opens=(), remote_size=None, server_bytes=b'server-bytes'):
        self.server_bytes = server_bytes
        self.remote_size = remote_size
        self.adb = FakeAdb(opens)
        self.shell_cmds = []
        self.pushed = []
        self.shell_stream = FakeStream([b'[server] INFO: Device: fake\n'])
        self.shell_stream.state = 'opened'

    def adb_shell(self, cmd, timeout=20):
        if 'stat -c %s' in cmd:
            if self.remote_size is not None:
                return self.remote_size
            return str(len(self.server_bytes))
        return ''

    def adb_push(self, data, remote, mode='755'):
        self.pushed.append((data, remote, mode))

    def adb_shell_stream(self, cmd):
        self.shell_cmds.append(cmd)
        return self.shell_stream


class FakePacket:
    def __init__(self, payload):
        self.payload = payload


class FakeFrame:
    def __init__(self, value):
        self.value = value

    def to_ndarray(self, format='rgb24'):
        assert format == 'rgb24'
        return np.full((2, 2, 3), self.value, dtype=np.uint8)


class FakeCodec:
    def __init__(self, name):
        self.name = name
        self.parsed = 0

    def parse(self, payload):
        self.parsed += 1
        return [FakePacket(payload)]

    def decode(self, packet):
        return [FakeFrame(packet.payload[0])]


class FakeCodecFactory:
    def __init__(self):
        self.codecs = []

    def __call__(self, name):
        codec = FakeCodec(name)
        self.codecs.append(codec)
        return codec


def make_stream(tmp_path, conn, factory, **kwargs):
    server_file = tmp_path / 'scrcpy-server.jar'
    server_file.write_bytes(conn.server_bytes)
    return ScrcpyStream(conn, server_file=str(server_file), codec_factory=factory, **kwargs)


def wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class TestScrcpyStream:
    def test_start_and_get_image(self, tmp_path):
        stream = FakeStream([handshake() + session_packet() + config_packet()
                             + media_packet(b'\x2a', key=True)])
        conn = FakeConnection(tmp_path, opens=[stream])
        factory = FakeCodecFactory()
        scrcpy = make_stream(tmp_path, conn, factory)
        scrcpy.start()
        try:
            assert scrcpy.device_name == 'FakePhone'
            assert scrcpy.video_size == (1280, 720)
            assert conn.pushed == []
            assert 'scid=' in conn.shell_cmds[0]
            assert 'tunnel_forward=true' in conn.shell_cmds[0]
            assert 'video_codec=h264' in conn.shell_cmds[0]
            assert conn.adb.services[0].startswith('localabstract:scrcpy_')
            assert len(factory.codecs) == 1
            image = scrcpy.get_image(timeout=2)
            assert image.shape == (2, 2, 3)
            assert int(image[0, 0, 0]) == 0x2a
            assert scrcpy.is_alive()
        finally:
            scrcpy.close()
        assert stream.state == 'closed'
        assert conn.shell_stream.state == 'closed'

    def test_retries_until_server_listens(self, tmp_path):
        stream = FakeStream([handshake() + session_packet() + media_packet(b'\x05')])
        conn = FakeConnection(tmp_path, opens=[AdbStreamClosed('refused'), stream])
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory(), connect_timeout=3)
        scrcpy.start()
        try:
            assert len(conn.adb.services) == 2
            assert int(scrcpy.get_image(timeout=2)[0, 0, 0]) == 5
        finally:
            scrcpy.close()

    def test_pushes_server_when_missing(self, tmp_path):
        stream = FakeStream([handshake() + session_packet() + media_packet(b'\x05')])
        conn = FakeConnection(tmp_path, opens=[stream], remote_size='0')
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory())
        scrcpy.start()
        try:
            assert len(conn.pushed) == 1
            data, remote, mode = conn.pushed[0]
            assert data == conn.server_bytes
            assert remote == '/data/local/tmp/scrcpy-server.jar'
            assert mode == '755'
        finally:
            scrcpy.close()

    def test_fragmented_packets(self, tmp_path):
        data = handshake() + session_packet() + config_packet() + media_packet(b'\x09', key=True)
        stream = FakeStream([data[i:i + 1] for i in range(len(data))])
        conn = FakeConnection(tmp_path, opens=[stream])
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory())
        scrcpy.start()
        try:
            assert int(scrcpy.get_image(timeout=2)[0, 0, 0]) == 9
        finally:
            scrcpy.close()

    def test_static_screen_keeps_last_frame(self, tmp_path):
        stream = FakeStream([handshake() + session_packet() + media_packet(b'\x07', key=True)])
        conn = FakeConnection(tmp_path, opens=[stream])
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory())
        scrcpy.start()
        try:
            first = scrcpy.get_image(timeout=2)
            time.sleep(0.05)
            second = scrcpy.get_image(timeout=2)
            assert int(second[0, 0, 0]) == 7
            assert first is second or np.array_equal(first, second)
            assert scrcpy.is_alive()
        finally:
            scrcpy.close()

    def test_waits_for_first_frame(self, tmp_path):
        stream = FakeStream([handshake()])
        conn = FakeConnection(tmp_path, opens=[stream])
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory(), first_frame_timeout=2)
        scrcpy.start()
        result = []
        error = []

        def worker():
            try:
                result.append(scrcpy.get_image(timeout=2))
            except Exception as e:
                error.append(e)

        thread = threading.Thread(target=worker)
        thread.start()
        try:
            time.sleep(0.05)
            assert thread.is_alive()
            stream.push(session_packet() + config_packet() + media_packet(b'\x08'))
            thread.join(timeout=2)
            assert not thread.is_alive()
            assert not error
            assert int(result[0][0, 0, 0]) == 8
        finally:
            scrcpy.close()

    def test_session_packet_resets_codec(self, tmp_path):
        stream = FakeStream([handshake() + session_packet(1280, 720) + media_packet(b'\x0a')])
        conn = FakeConnection(tmp_path, opens=[stream])
        factory = FakeCodecFactory()
        scrcpy = make_stream(tmp_path, conn, factory)
        scrcpy.start()
        try:
            assert int(scrcpy.get_image(timeout=2)[0, 0, 0]) == 0x0a
            assert len(factory.codecs) == 1
            stream.push(session_packet(720, 1280) + config_packet() + media_packet(b'\x0b'))
            assert wait_until(lambda: int(scrcpy.get_image(timeout=2, min_interval=0)[0, 0, 0]) == 0x0b)
            assert scrcpy.video_size == (720, 1280)
            assert len(factory.codecs) == 2
        finally:
            scrcpy.close()

    def test_closed_stream_raises(self, tmp_path):
        stream = FakeStream([handshake() + session_packet() + media_packet(b'\x03')])
        conn = FakeConnection(tmp_path, opens=[stream])
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory())
        scrcpy.start()
        try:
            assert int(scrcpy.get_image(timeout=2)[0, 0, 0]) == 3
            stream.close()
            assert wait_until(lambda: not scrcpy.is_alive())
            with pytest.raises(ScrcpyError):
                scrcpy.get_image(timeout=2)
        finally:
            scrcpy.close()

    def test_disabled_video_stream_fails_start(self, tmp_path):
        stream = FakeStream([handshake(codec_id=0)])
        conn = FakeConnection(tmp_path, opens=[stream])
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory())
        with pytest.raises(ScrcpyError):
            scrcpy.start()
        assert stream.state == 'closed'
        assert conn.shell_stream.state == 'closed'

    def test_no_frame_times_out(self, tmp_path):
        stream = FakeStream([handshake()])
        conn = FakeConnection(tmp_path, opens=[stream])
        scrcpy = make_stream(tmp_path, conn, FakeCodecFactory(), first_frame_timeout=0.1)
        scrcpy.start()
        try:
            with pytest.raises(ScrcpyError):
                scrcpy.get_image(timeout=0.1)
        finally:
            scrcpy.close()


class FakeScreenshot(Screenshot):
    def __init__(self, method='auto'):
        self.config = SimpleNamespace(Screenshot_Method=method, Emulator_ScreenshotMethod='ADB')
        self.adb_calls = 0
        self.adb_png_calls = 0

    def screenshot_adb(self):
        self.adb_calls += 1
        return 'adb'

    def screenshot_adb_png(self):
        self.adb_png_calls += 1
        return 'adb_png'


class FakeScrcpyStream:
    fail_start = False
    image = np.full((2, 2, 3), 11, dtype=np.uint8)
    instances = []

    def __init__(self, connection):
        self.connection = connection
        self.closed = False
        self.alive = True
        FakeScrcpyStream.instances.append(self)

    def start(self):
        if FakeScrcpyStream.fail_start:
            raise ScrcpyError('boom')
        return self

    def is_alive(self):
        return self.alive

    def get_image(self, timeout=None):
        return FakeScrcpyStream.image

    def close(self):
        self.closed = True
        self.alive = False


class TestScreenshotSelection:
    @pytest.mark.parametrize('method, expected, expected_name', [
        ('auto', 'screenshot_adb', 'ADB'),
        ('ADB', 'screenshot_adb', 'ADB'),
        ('scrcpy', 'screenshot_scrcpy', 'scrcpy'),
        ('bogus', 'screenshot_adb', 'ADB'),
    ])
    def test_method_selection(self, method, expected, expected_name):
        dev = FakeScreenshot(method)
        assert dev.screenshot_method.__func__.__name__ == expected
        assert dev.screenshot_method_name == expected_name

    def test_legacy_config_defaults_to_adb(self):
        dev = FakeScreenshot()
        del dev.config.Screenshot_Method
        assert dev.screenshot_method.__func__.__name__ == 'screenshot_adb'
        assert dev.screenshot_method_name == 'ADB'

    def test_scrcpy_success_reuses_stream(self, monkeypatch):
        monkeypatch.setattr('module.device.screenshot.ScrcpyStream', FakeScrcpyStream)
        FakeScrcpyStream.fail_start = False
        FakeScrcpyStream.instances = []
        dev = FakeScreenshot('scrcpy')
        image = dev.screenshot_method()
        assert image.shape == (2, 2, 3)
        dev.screenshot_method()
        assert len(FakeScrcpyStream.instances) == 1
        dev.scrcpy_release()
        assert FakeScrcpyStream.instances[0].closed

    def test_scrcpy_failure_falls_back_to_adb_once(self, monkeypatch):
        monkeypatch.setattr('module.device.screenshot.ScrcpyStream', FakeScrcpyStream)
        FakeScrcpyStream.fail_start = True
        FakeScrcpyStream.instances = []
        dev = FakeScreenshot('scrcpy')
        assert dev.screenshot_method() == 'adb'
        assert dev.adb_calls == 1
        assert dev.screenshot_method_name == 'ADB (scrcpy fell back)'
        assert dev.screenshot_method() == 'adb'
        assert dev.adb_calls == 2
        assert len(FakeScrcpyStream.instances) == 1
        dev.scrcpy_release(reset=True)
        assert dev.screenshot_method() == 'adb'
        assert len(FakeScrcpyStream.instances) == 2
