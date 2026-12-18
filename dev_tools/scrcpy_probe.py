"""
Prototype: receive the screen of an Android device through scrcpy-server and decode it to RGB frames.

It is a minimal scrcpy "client" for frames only: it pushes scrcpy-server, opens an adb forward tunnel,
starts the server with audio and control disabled, parses the video stream (protocol documented in
scrcpy's doc/develop.md, tested with scrcpy 5.1) and decodes H.264/H.265 with PyAV.

    python -m dev_tools.scrcpy_probe --duration 10 --save 2 --out .tmp_proto/frames --compare-screencap

Requirements: adb in PATH (or --adb), PyAV (`pip install av`), numpy, opencv-python-headless for
--save / --compare-screencap. scrcpy-server is not in the repo; download the file `scrcpy-server-v5.1`
from https://github.com/Genymobile/scrcpy/releases/tag/v5.1 and save it as bin/scrcpy-server.jar
(or pass --server, or set SCRCPY_SERVER).

Note: APC's assets are made for 1280x720. scrcpy only scales down (max_size keeps the aspect ratio), it
never forces 1280x720, so the device display itself must be 1280x720 (e.g. `adb shell wm size 1280x720`).
"""
import argparse
import collections
import json
import os
import random
import socket
import struct
import subprocess
import sys
import threading
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SERVER = os.path.join(ROOT, 'bin', 'scrcpy-server.jar')
REMOTE_SERVER = '/data/local/tmp/scrcpy-server.jar'
SERVER_VERSION = '5.1'

CODEC_IDS = {
    0x68323634: 'h264',
    0x68323635: 'h265',
    0x00617631: 'av1',
    0x00767038: 'vp8',
    0x00767039: 'vp9',
}
PYAV_CODECS = {
    'h264': 'h264',
    'h265': 'hevc',
}
# Frame header flags, see Streamer.java
PACKET_FLAG_CONFIG = 1 << 62
PACKET_FLAG_KEY_FRAME = 1 << 61
PTS_MASK = (1 << 61) - 1

Frame = collections.namedtuple('Frame', ['image', 'pts_us', 'key_frame', 'recv_time'])


class ScrcpyError(Exception):
    pass


def resolve_adb_prefix(adb, serial):
    if not serial:
        out = subprocess.run([adb, 'devices'], capture_output=True, text=True, timeout=10)
        serials = [line.split('\t')[0] for line in out.stdout.splitlines()[1:] if line.endswith('\tdevice')]
        if not serials:
            raise ScrcpyError('No device in "adb devices", connect a phone/emulator first')
        if len(serials) > 1:
            raise ScrcpyError(f'Multiple devices {serials}, pass --serial')
        serial = serials[0]
    return [adb, '-s', serial], serial


def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class ScrcpyStream:
    """
    Start scrcpy-server on a device and yield decoded RGB frames.

    Use as a context manager:
        with ScrcpyStream(serial='emulator-5554') as stream:
            for frame in stream.frames(duration=5):
                ...
    """

    def __init__(self, serial=None, adb='adb', server=DEFAULT_SERVER, version=SERVER_VERSION,
                 port=None, max_size=0, bit_rate=8000000, max_fps=0, log_lines=80):
        self.adb_prefix, self.serial = resolve_adb_prefix(adb, serial)
        self.server = server
        self.version = version
        self.port = port or find_free_port()
        self.scid = random.randint(1, 0x7fffffff)
        self.max_size = max_size
        self.bit_rate = bit_rate
        self.max_fps = max_fps
        self.socket_name = f'scrcpy_{self.scid:08x}'
        self._proc = None
        self._sock = None
        self._buf = bytearray()
        self._codec_id = None
        self._codec = None
        self._log_lines = collections.deque(maxlen=log_lines)
        self.device_name = ''
        self.video_size = None
        self._forwarded = False

    def _drain_logs(self, proc):
        for line in proc.stdout:
            self._log_lines.append(line.rstrip())

    def _log_tail(self):
        return '\n'.join(self._log_lines)

    def start(self):
        if not os.path.isfile(self.server):
            raise ScrcpyError(
                f'scrcpy-server not found at {self.server}, download scrcpy-server-v{self.version} '
                f'from https://github.com/Genymobile/scrcpy/releases/tag/v{self.version} or pass --server')
        cmd = self.adb_prefix + ['push', self.server, REMOTE_SERVER]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            raise ScrcpyError(f'adb push failed: {res.stdout}{res.stderr}')

        cmd = self.adb_prefix + ['forward', f'tcp:{self.port}', f'localabstract:{self.socket_name}']
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            raise ScrcpyError(f'adb forward failed: {res.stdout}{res.stderr}')
        self._forwarded = True

        options = [
            f'scid={self.scid:08x}',
            'tunnel_forward=true',
            'audio=false',
            'control=false',
            'video_codec=h264',
            'log_level=info',
            f'video_bit_rate={self.bit_rate}',
        ]
        if self.max_size:
            options.append(f'max_size={self.max_size}')
        if self.max_fps:
            options.append(f'max_fps={self.max_fps}')
        remote = (f'CLASSPATH={REMOTE_SERVER} app_process / com.genymobile.scrcpy.Server '
                  f'{self.version} ' + ' '.join(options))
        self._proc = subprocess.Popen(
            self.adb_prefix + ['shell', remote],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
        )
        threading.Thread(target=self._drain_logs, args=(self._proc,), daemon=True).start()

        # adb forward accepts the connection at once, even before the server has created its local socket;
        # such an early connection is closed immediately, so retry until the server sends its dummy byte.
        handshake_deadline = time.monotonic() + 20
        last_err = None
        dummy = None
        while time.monotonic() < handshake_deadline:
            if self._proc.poll() is not None:
                raise ScrcpyError(f'scrcpy-server exited with code {self._proc.returncode}\n{self._log_tail()}')
            try:
                self._sock = socket.create_connection(('127.0.0.1', self.port), timeout=2)
                self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self._buf.clear()
                dummy = self._recv_exact(1, deadline=time.monotonic() + 5)
                break
            except (OSError, EOFError, TimeoutError) as e:
                last_err = e
                if self._sock is not None:
                    self._sock.close()
                    self._sock = None
                time.sleep(0.15)
        if dummy is None:
            raise ScrcpyError(f'scrcpy-server did not respond: {last_err}\n{self._log_tail()}')
        if dummy != b'\x00':
            raise ScrcpyError(f'Unexpected first byte {dummy!r}\n{self._log_tail()}')
        # Device metadata: 64 bytes name
        self.device_name = self._recv_exact(64, deadline=time.monotonic() + 10).split(b'\x00', 1)[0].decode(
            'utf-8', errors='replace')
        # Codec id
        codec_id, = struct.unpack('>I', self._recv_exact(4, deadline=time.monotonic() + 10))
        if codec_id in (0, 1):
            raise ScrcpyError(f'scrcpy-server disabled the video stream (code {codec_id})\n{self._log_tail()}')
        codec_name = CODEC_IDS.get(codec_id)
        if codec_name not in PYAV_CODECS:
            raise ScrcpyError(f'Unsupported video codec id {codec_id:#x} ({codec_name})')
        self._codec_id = codec_id
        self._codec_name = codec_name
        self._codec = None
        return self

    def _new_codec(self):
        import av
        self._codec = av.CodecContext.create(PYAV_CODECS[self._codec_name], 'r')

    def _fill(self, timeout):
        self._sock.settimeout(timeout)
        chunk = self._sock.recv(65536)
        if not chunk:
            raise EOFError('scrcpy-server closed the video socket')
        self._buf.extend(chunk)

    def _recv_exact(self, n, deadline=None):
        while len(self._buf) < n:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                timeout = min(remaining, 0.5)
            else:
                timeout = 0.5
            try:
                self._fill(timeout)
            except TimeoutError:
                # An idle screen produces no packet at all, this is not the end of the stream
                continue
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data

    def _decode(self, payload):
        import av
        if self._codec is None:
            self._new_codec()
        images = []
        for packet in self._codec.parse(payload):
            try:
                for frame in self._codec.decode(packet):
                    image = frame.to_ndarray(format='rgb24')
                    pts_us = None
                    if frame.pts is not None:
                        pts_us = int(frame.pts * frame.time_base * 1_000_000)
                    images.append((image, pts_us, bool(packet.is_keyframe)))
            except av.error.InvalidDataError:
                # A broken frame should not kill the stream, the next key frame recovers
                pass
        return images

    def frames(self, duration=None):
        """
        Yield decoded frames until `duration` seconds pass (None: forever) or the server stops.

        Raises:
            TimeoutError: if duration elapses
        """
        deadline = None if duration is None else time.monotonic() + duration
        while True:
            try:
                header = self._recv_exact(12, deadline=deadline)
            except TimeoutError:
                return
            except EOFError as e:
                raise ScrcpyError(f'{e}\n{self._log_tail()}') from e
            if header[0] & 0x80:
                # Session packet: session flag (+ client resized bit), width, height.
                # The encoder restarts, the next packets are a codec config and a key frame.
                _, width, height = struct.unpack('>III', header)
                self.video_size = (width, height)
                self._codec = None
                continue
            pts_and_flags, size = struct.unpack('>QI', header)
            try:
                payload = self._recv_exact(size, deadline=deadline)
            except TimeoutError:
                return
            except EOFError as e:
                raise ScrcpyError(f'{e}\n{self._log_tail()}') from e
            recv_time = time.monotonic()
            if pts_and_flags & PACKET_FLAG_CONFIG:
                # Codec config (SPS/PPS), feed it to the decoder
                self._decode(payload)
                continue
            key_frame = bool(pts_and_flags & PACKET_FLAG_KEY_FRAME)
            pts_us = pts_and_flags & PTS_MASK
            for image, frame_pts_us, packet_key in self._decode(payload):
                yield Frame(image, pts_us, key_frame, recv_time)

    def close(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._proc is not None:
            try:
                self._proc.terminate()
            except OSError:
                pass
            self._proc = None
        if self._forwarded:
            subprocess.run(self.adb_prefix + ['forward', '--remove', f'tcp:{self.port}'],
                           capture_output=True, timeout=10)
            self._forwarded = False

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def adb_screencap(adb='adb', serial=None):
    """Returns an RGB image from adb screencap -p, for comparison only."""
    import cv2
    prefix, _ = resolve_adb_prefix(adb, serial)
    png = subprocess.run(prefix + ['exec-out', 'screencap', '-p'], capture_output=True, timeout=20).stdout
    image = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ScrcpyError('screencap -p returned no image')
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def compare_with_screencap(frame, screencap):
    """
    Check whether a frame from scrcpy is usable by template matching like adb screencap frames.
    Takes a few patches of the screencap as templates and matches them on the scrcpy frame.
    """
    import cv2
    result = {'screencap_shape': list(screencap.shape), 'frame_shape': list(frame.shape)}
    if frame.shape != screencap.shape:
        result['error'] = 'shape differs'
        return result
    diff = frame.astype(np.float32) - screencap.astype(np.float32)
    mse = float(np.mean(diff * diff))
    result['psnr_db'] = round(float(10 * np.log10(255 ** 2 / mse)), 2) if mse > 0 else float('inf')
    result['mean_abs_diff'] = round(float(np.mean(np.abs(diff))), 2)

    gray_frame = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
    gray_cap = cv2.cvtColor(screencap, cv2.COLOR_RGB2GRAY)
    h, w = gray_cap.shape
    tw, th = w // 8, h // 8
    patches = []
    for fy in (0.25, 0.5, 0.75):
        for fx in (0.25, 0.5, 0.75):
            x, y = int(fx * w - tw / 2), int(fy * h - th / 2)
            patch = gray_cap[y:y + th, x:x + tw]
            if patch.std() < 5:
                continue  # flat patch, not a meaningful template
            res = cv2.matchTemplate(gray_frame, patch, cv2.TM_CCOEFF_NORMED)
            _, score, _, loc = cv2.minMaxLoc(res)
            patches.append({'at': [x, y], 'score': round(float(score), 4),
                            'found_offset': [loc[0] - x, loc[1] - y]})
    result['templates'] = patches
    if patches:
        result['min_score'] = min(p['score'] for p in patches)
        result['max_offset'] = max(max(abs(v) for v in p['found_offset']) for p in patches)
    return result


def percentile(values, pct):
    if not values:
        return None
    return round(float(np.percentile(values, pct)), 2)


def run_probe(args):
    import cv2
    os.makedirs(args.out, exist_ok=True) if args.save else None
    stats = {'serial': args.serial, 'server': args.server}
    with ScrcpyStream(serial=args.serial, adb=args.adb, server=args.server, version=args.version,
                      max_size=args.max_size, bit_rate=args.bit_rate, max_fps=args.max_fps) as stream:
        stats.update({'resolved_serial': stream.serial, 'device_name': stream.device_name,
                      'codec': stream._codec_name, 'port': stream.port})
        saved = 0
        frame_intervals = []
        decode_times = []
        last_time = None
        first_time = None
        start = time.monotonic()
        frame = None
        for frame in stream.frames(duration=args.duration):
            now = time.monotonic()
            decode_time = (now - frame.recv_time) * 1000
            decode_times.append(decode_time)
            if first_time is None:
                first_time = now
                stats['first_frame_ms'] = round((now - start) * 1000, 1)
            if last_time is not None:
                frame_intervals.append((now - last_time) * 1000)
            last_time = now
            if args.save and saved < args.save and (saved == 0 or len(frame_intervals) >= saved * args.save_every):
                path = os.path.join(args.out, f'scrcpy_{saved:02d}.png')
                cv2.imwrite(path, cv2.cvtColor(frame.image, cv2.COLOR_RGB2BGR))
                saved += 1
        if frame is not None:
            stats['video_size'] = list(frame.image.shape[1::-1])
        else:
            stats['video_size'] = getattr(stream, 'video_size', None)
        stats['frames'] = len(decode_times)
        stats['duration_s'] = round(time.monotonic() - start, 2)
        if first_time is not None and last_time is not None and last_time > first_time:
            stats['fps_after_first'] = round(len(decode_times) / (last_time - first_time), 2)
        stats['frame_interval_ms'] = {
            'p50': percentile(frame_intervals, 50), 'p95': percentile(frame_intervals, 95),
            'max': round(max(frame_intervals), 1) if frame_intervals else None,
        }
        stats['decode_ms'] = {
            'avg': round(float(np.mean(decode_times)), 2) if decode_times else None,
            'p95': percentile(decode_times, 95), 'max': round(max(decode_times), 2) if decode_times else None,
        }
        stats['saved'] = saved
        if frame is not None:
            latest = frame.image
        else:
            latest = None
    # The stream is closed now, take a screencap of the same mostly static screen for comparison
    if args.compare_screencap and latest is not None:
        try:
            cap = adb_screencap(adb=args.adb, serial=stats['resolved_serial'])
            stats['compare_screencap'] = compare_with_screencap(latest, cap)
            cv2.imwrite(os.path.join(args.out, 'screencap.png'), cv2.cvtColor(cap, cv2.COLOR_RGB2BGR))
        except Exception as e:
            stats['compare_screencap'] = {'error': f'{type(e).__name__}: {e}'}
    return stats


def main():
    parser = argparse.ArgumentParser(description='scrcpy frame-grab prototype')
    parser.add_argument('--serial', default=None, help='adb serial, default: the only connected device')
    parser.add_argument('--adb', default='adb', help='adb executable')
    parser.add_argument('--server', default=os.environ.get('SCRCPY_SERVER', DEFAULT_SERVER),
                        help='path to scrcpy-server (matching --version)')
    parser.add_argument('--version', default=SERVER_VERSION)
    parser.add_argument('--duration', type=float, default=10.0)
    parser.add_argument('--max-size', type=int, default=0, help='scrcpy max_size, 0: native resolution')
    parser.add_argument('--bit-rate', type=int, default=8000000)
    parser.add_argument('--max-fps', type=int, default=0)
    parser.add_argument('--save', type=int, default=0, help='how many frames to save as png')
    parser.add_argument('--save-every', type=int, default=1, help='save a frame every N frames')
    parser.add_argument('--out', default=os.path.join(ROOT, '.tmp_proto', 'frames'))
    parser.add_argument('--compare-screencap', action='store_true',
                        help='compare the last frame with adb screencap (PSNR + template matching)')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        stats = run_probe(args)
    except ScrcpyError as e:
        print(f'ERROR: {e}', file=sys.stderr)
        sys.exit(1)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        for k, v in stats.items():
            print(f'{k}: {v}')


if __name__ == '__main__':
    main()
