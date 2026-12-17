"""
Screen streaming through scrcpy-server, over the direct ADB connection of APC.

APC talks to the adbd of the device itself (`AdbTCP`), so it needs neither the adb server nor
`adb forward`: scrcpy-server is started with `tunnel_forward=true`, which listens on the device
local socket `scrcpy_<scid>` and the stream is opened with the ADB service `localabstract:<name>`.

Protocol: https://github.com/Genymobile/scrcpy/blob/master/doc/develop.md
"""
import os
import random
import struct
import threading
import time
from collections import deque

from alasio.adb.protocol.const import (
    AdbConnectionClosed,
    AdbConnectionTimeout,
    AdbStreamClosed,
    AdbStreamTimeout,
)
from alasio.logger import logger

SCRCPY_SERVER_LOCAL = 'bin/scrcpy-server.jar'
SCRCPY_SERVER_REMOTE = '/data/local/tmp/scrcpy-server.jar'
# Must match the server jar, see docs/THIRD_PARTY.md
SCRCPY_SERVER_VERSION = '5.1'

CODEC_IDS = {
    0x68323634: 'h264',
    0x68323635: 'h265',
    0x00617631: 'av1',
    0x00767038: 'vp8',
    0x00767039: 'vp9',
}
PYAV_CODECS = {'h264': 'h264', 'h265': 'hevc'}

# Header of a media packet: 64 bits pts_and_flags, 32 bits payload size
PACKET_FLAG_CONFIG = 1 << 62
PACKET_FLAG_KEY_FRAME = 1 << 61
PTS_MASK = (1 << 61) - 1
# A media packet can not be larger than this, a bigger size means the stream is out of sync
MAX_PACKET_SIZE = 64 * 1024 * 1024


class ScrcpyError(Exception):
    pass


def _default_codec_factory(codec_name):
    try:
        import av
    except ImportError as e:
        raise ScrcpyError('PyAV is not installed, install the "av" package to use scrcpy') from e
    return av.CodecContext.create(PYAV_CODECS[codec_name], 'r')


def _is_invalid_data_error(e):
    if type(e).__name__ == 'InvalidDataError':
        return True
    try:
        import av
        return isinstance(e, av.error.InvalidDataError)
    except Exception:
        return False


class ScrcpyStream:
    """
    One scrcpy-server session, a reader thread decodes the H.264 stream and keeps the latest frame.

    The screen produces no packet while it is static, so the latest decoded frame stays available
    for `get_image()` until the screen changes.
    """

    def __init__(self, connection, server_file=None, bit_rate=8_000_000, codec_factory=None,
                 connect_timeout=15.0, first_frame_timeout=10.0):
        """
        Args:
            connection (Connection): Device connection with `.adb`, `.adb_shell`, `.adb_push`, `.adb_shell_stream`
            server_file (str): Local scrcpy-server jar, default `bin/scrcpy-server.jar` of the project
            bit_rate (int): Video bit rate of the encoder
            codec_factory (callable): `(codec_name) -> CodecContext`, for tests
            connect_timeout (float): Seconds to wait for scrcpy-server to listen
            first_frame_timeout (float): Seconds to wait for the first decoded frame
        """
        self._conn = connection
        self._adb = connection.adb
        if server_file is None:
            from alasio.ext import env
            server_file = os.path.join(str(env.PROJECT_ROOT), SCRCPY_SERVER_LOCAL)
        self.server_file = server_file
        self.bit_rate = bit_rate
        self._codec_factory = codec_factory or _default_codec_factory
        self.connect_timeout = connect_timeout
        self.first_frame_timeout = first_frame_timeout

        self.device_name = ''
        self.video_size = None
        self._codec_id = None
        self._codec_name = None
        self._codec = None
        self._buf = b''

        self._shell_stream = None
        self._stream = None
        self._reader = None
        self._log_reader = None
        self._stop = threading.Event()
        self._server_log = deque(maxlen=20)
        self._log_lock = threading.Lock()

        self._cond = threading.Condition()
        self._image = None
        self._image_seq = 0
        self._error = None
        self._last_handout_time = None
        self._last_handout_seq = 0
        self._started = False

    """
    Start / stop
    """

    def start(self):
        """
        Push scrcpy-server if needed, start it on the device and connect the video stream.

        Returns:
            ScrcpyStream: self
        """
        try:
            self._start()
            self._started = True
            return self
        except Exception:
            self.close()
            raise

    def _start(self):
        with open(self.server_file, 'rb') as f:
            server_bytes = f.read()
        remote_size = self._conn.adb_shell(f'stat -c %s {SCRCPY_SERVER_REMOTE}').strip()
        if remote_size != str(len(server_bytes)):
            self._conn.adb_push(server_bytes, SCRCPY_SERVER_REMOTE, mode='755')

        scid = random.getrandbits(31)
        socket_name = f'scrcpy_{scid:08x}'
        cmd = (
            f'CLASSPATH={SCRCPY_SERVER_REMOTE} app_process / com.genymobile.scrcpy.Server '
            f'{SCRCPY_SERVER_VERSION} scid={scid:08x} tunnel_forward=true audio=false control=false '
            f'video_codec=h264 log_level=info video_bit_rate={int(self.bit_rate)}'
        )
        logger.info(f'Start scrcpy-server: {socket_name}')
        self._shell_stream = self._conn.adb_shell_stream(cmd)
        self._log_reader = threading.Thread(target=self._drain_logs, name='ScrcpyLog', daemon=True)
        self._log_reader.start()

        deadline = time.monotonic() + self.connect_timeout
        last_err = None
        while time.monotonic() < deadline:
            if self._shell_stream.state != 'opened':
                raise ScrcpyError(f'scrcpy-server exited before listening{self._log_tail()}')
            stream = None
            try:
                stream = self._adb.open_stream(f'localabstract:{socket_name}')
                buf = b''
                dummy, buf = self._poll_recv_exact(stream, buf, 1, min(deadline, time.monotonic() + 3))
                if dummy != b'\x00':
                    raise ScrcpyError(f'unexpected first byte {dummy!r} from scrcpy-server')
                self._stream = stream
                self._buf = buf
                break
            except (AdbStreamClosed, ScrcpyError, TimeoutError) as e:
                # scrcpy-server may not have created its local socket yet
                last_err = e
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                time.sleep(0.1)
            except (AdbConnectionClosed, AdbConnectionTimeout, AdbStreamTimeout) as e:
                raise ScrcpyError(f'ADB connection lost while connecting scrcpy-server: {e}') from e
        if self._stream is None:
            raise ScrcpyError(f'scrcpy-server did not respond: {last_err}{self._log_tail()}')

        # Device metadata: 64 bytes device name, then the 4 bytes codec id
        deadline = time.monotonic() + 10
        name, self._buf = self._poll_recv_exact(self._stream, self._buf, 64, deadline)
        self.device_name = name.split(b'\x00', 1)[0].decode('utf-8', errors='replace')
        codec_id, self._buf = self._poll_recv_exact(self._stream, self._buf, 4, deadline)
        self._codec_id = struct.unpack('>I', codec_id)[0]
        if self._codec_id in (0, 1):
            raise ScrcpyError(f'scrcpy-server disabled the video stream (code {self._codec_id}){self._log_tail()}')
        codec_name = CODEC_IDS.get(self._codec_id)
        if codec_name not in PYAV_CODECS:
            raise ScrcpyError(f'unsupported scrcpy video codec id {self._codec_id:#x} ({codec_name})')
        self._codec_name = codec_name
        self._codec = None
        logger.info(f'scrcpy-server connected: device={self.device_name}, codec={codec_name}')

        self._reader = threading.Thread(target=self._read_loop, name='ScrcpyReader', daemon=True)
        self._reader.start()

    def is_alive(self):
        return (
            self._started
            and self._reader is not None
            and self._reader.is_alive()
            and self._error is None
        )

    def close(self):
        self._stop.set()
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.close()
            except Exception as e:
                logger.debug(f'Failed to close scrcpy video stream: {type(e).__name__}: {e}')
        reader = self._reader
        if reader is not None and reader.is_alive() and reader is not threading.current_thread():
            reader.join(timeout=2)
        shell = self._shell_stream
        self._shell_stream = None
        if shell is not None:
            try:
                shell.close()
            except Exception as e:
                logger.debug(f'Failed to close scrcpy shell stream: {type(e).__name__}: {e}')
        log_reader = self._log_reader
        if log_reader is not None and log_reader.is_alive():
            log_reader.join(timeout=1)
        with self._cond:
            self._cond.notify_all()

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    """
    Stream reading
    """

    def _poll_recv_exact(self, stream, buf, n, deadline):
        while len(buf) < n:
            chunks = stream.take_chunks()
            if chunks:
                buf += b''.join(chunks)
            if len(buf) < n:
                if stream.state != 'opened':
                    raise ScrcpyError('scrcpy-server closed the video stream')
                if time.monotonic() >= deadline:
                    raise TimeoutError
                time.sleep(0.002)
        return buf[:n], buf[n:]

    def _drain_logs(self):
        stream = self._shell_stream
        buf = b''
        while not self._stop.is_set() and stream is not None:
            try:
                data = stream.take_data()
                state = stream.state
            except Exception:
                break
            if data:
                buf += data
                while b'\n' in buf:
                    line, buf = buf.split(b'\n', 1)
                    text = line.decode('utf-8', errors='replace').strip()
                    if text:
                        with self._log_lock:
                            self._server_log.append(text)
                        logger.debug(f'[scrcpy] {text}')
            elif state != 'opened':
                break
            else:
                self._stop.wait(0.05)

    def _log_tail(self):
        with self._log_lock:
            if not self._server_log:
                return ''
            return '\n  server log:\n    ' + '\n    '.join(self._server_log)

    def _read_loop(self):
        try:
            stream = self._stream
            buf = self._buf
            self._buf = b''
            while not self._stop.is_set():
                chunks = stream.take_chunks()
                if chunks:
                    buf += b''.join(chunks)
                # The handshake may have taken more than its bytes out of the stream;
                # parse `buf` even without new chunks
                offset = 0
                while len(buf) - offset >= 12:
                    header = buf[offset:offset + 12]
                    if header[0] & 0x80:
                        # Session packet: encoder restarts, the next packets are config + key frame
                        _, width, height = struct.unpack('>III', header)
                        self.video_size = (width, height)
                        self._codec = None
                        offset += 12
                        continue
                    pts_and_flags, size = struct.unpack('>QI', header)
                    if size > MAX_PACKET_SIZE:
                        raise ScrcpyError(f'invalid scrcpy packet size {size}')
                    if len(buf) - offset < 12 + size:
                        break
                    payload = buf[offset + 12:offset + 12 + size]
                    offset += 12 + size
                    self._decode_packet(payload, bool(pts_and_flags & PACKET_FLAG_CONFIG))
                if offset:
                    buf = buf[offset:]
                if chunks:
                    continue
                if stream.state != 'opened':
                    if not self._stop.is_set():
                        raise ScrcpyError(f'scrcpy video stream closed{self._log_tail()}')
                    break
                time.sleep(0.002)
        except Exception as e:
            if not self._stop.is_set():
                if not isinstance(e, ScrcpyError):
                    e = ScrcpyError(f'scrcpy stream failed: {type(e).__name__}: {e}{self._log_tail()}')
                with self._cond:
                    self._error = e
                    self._cond.notify_all()

    def _decode_packet(self, payload, is_config):
        if self._codec is None:
            self._codec = self._codec_factory(self._codec_name)
        for packet in self._codec.parse(payload):
            try:
                for frame in self._codec.decode(packet):
                    if is_config:
                        continue
                    image = frame.to_ndarray(format='rgb24')
                    with self._cond:
                        self._image = image
                        self._image_seq += 1
                        self._cond.notify_all()
            except Exception as e:
                if _is_invalid_data_error(e):
                    # A broken frame should not kill the stream, the next key frame recovers
                    continue
                raise

    """
    Frames
    """

    def get_image(self, timeout=None, min_interval=0.01):
        """
        Latest decoded frame in RGB.

        Waits for the first frame. When called again immediately after the previous call and no new
        frame arrived, waits at most `min_interval` for one, which keeps back-to-back callers (the
        combat FrameGrabber) from spinning on a static screen.

        Args:
            timeout (float): Seconds to wait for the first frame, default `first_frame_timeout`
            min_interval (float):

        Returns:
            np.ndarray: RGB image

        Raises:
            ScrcpyError: If the stream failed or gave no frame in time
        """
        if timeout is None:
            timeout = self.first_frame_timeout
        with self._cond:
            deadline = time.monotonic() + timeout
            while self._image is None and self._error is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise ScrcpyError(f'scrcpy-server produced no frame in {timeout}s{self._log_tail()}')
                self._cond.wait(left)
            if self._error is not None:
                raise self._error
            if self._last_handout_time is not None and self._image_seq == self._last_handout_seq:
                wait = self._last_handout_time + min_interval - time.monotonic()
                if wait > 0:
                    self._cond.wait(wait)
            if self._error is not None:
                raise self._error
            self._last_handout_time = time.monotonic()
            self._last_handout_seq = self._image_seq
            return self._image
