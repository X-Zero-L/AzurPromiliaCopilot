"""
ADB over the local adb server, for phones connected over USB.

`AdbTCP` speaks the ADB protocol to adbd directly over TCP, which only emulators
and phones in TCP mode have. A phone connected over USB has no such TCP port:
its transport lives in the adb server (`adb.exe`), which owns the USB interface
and exposes every device as a smart-socket service on 127.0.0.1:5037.

Each logical stream (scrcpy video, control, shell) opens its own connection to
the adb server, sends `host:transport:<serial>` and one service request, and
then owns the raw byte stream. The adb server multiplexes them over the single
USB transport.
"""
import os
import shutil
import socket
import subprocess
import threading
import time
from functools import cached_property

from alasio.adb.protocol.const import (
    AdbAuthRejected,
    AdbConnectionClosed,
    AdbConnectionFailed,
    AdbConnectionTimeout,
    AdbMessageInvalid,
    AdbStreamClosed,
    AdbStreamTimeout,
    ShellResult,
)
from alasio.logger import logger

DEFAULT_ADB_SERVER_HOST = '127.0.0.1'
DEFAULT_ADB_SERVER_PORT = 5037
# Seconds to wait for a reply of the adb server (connect, transport, service)
REQUEST_TIMEOUT = 5.0


def adb_server_address():
    """
    Address of the local adb server, honoring `ADB_SERVER_SOCKET` and
    `ANDROID_ADB_SERVER_PORT` like the adb client does.

    Returns:
        tuple[str, int]: host, port
    """
    socket_spec = os.environ.get('ADB_SERVER_SOCKET', '').strip()
    if socket_spec.startswith('tcp:'):
        host, sep, port = socket_spec[4:].rpartition(':')
        if sep and port.isdigit():
            return host or DEFAULT_ADB_SERVER_HOST, int(port)
    port_spec = os.environ.get('ANDROID_ADB_SERVER_PORT', '').strip()
    if port_spec.isdigit():
        return DEFAULT_ADB_SERVER_HOST, int(port_spec)
    return DEFAULT_ADB_SERVER_HOST, DEFAULT_ADB_SERVER_PORT


def _adb_executable():
    """
    Find the adb executable configured in deploy.yaml or on PATH.
    """
    exe = ''
    try:
        from alasio.deploy.config.model import DeployConfig
        exe = str(DeployConfig().config.data.Adb.AdbExecutable or '').strip()
    except Exception:
        exe = ''
    if exe:
        if exe.lower() in ('adb', 'adb.exe'):
            found = shutil.which(exe)
            if found:
                return found
        else:
            candidates = [exe]
            if not os.path.isabs(exe):
                try:
                    from alasio.ext import env
                    candidates.insert(0, os.path.join(str(env.PROJECT_ROOT), exe))
                except Exception:
                    pass
            for candidate in candidates:
                if os.path.isfile(candidate):
                    return candidate
    return shutil.which('adb') or ''


def start_adb_server():
    """
    Start the local adb server with `adb start-server`.

    Returns:
        bool: True if the command ran
    """
    exe = _adb_executable()
    if not exe:
        logger.warning('adb executable not found, unable to start the adb server')
        return False
    logger.info(f'Start adb server: {exe} start-server')
    creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    try:
        result = subprocess.run(
            [exe, 'start-server'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=15, creationflags=creationflags)
    except Exception as e:
        logger.warning(f'Failed to start adb server: {type(e).__name__}: {e}')
        return False
    output = result.stdout.decode('utf-8', errors='replace').strip()
    if result.returncode != 0:
        logger.warning(f'Failed to start adb server (exit {result.returncode}): {output}')
        return False
    if output:
        logger.debug(f'adb start-server: {output}')
    return True


class _AdbServerFailure(Exception):
    """
    The adb server answered FAIL with an error message.
    """


def _encode_request(payload):
    data = payload.encode('utf-8')
    return f'{len(data):04x}'.encode('ascii') + data


def _recv_exact(sock, size):
    buf = bytearray()
    while len(buf) < size:
        try:
            chunk = sock.recv(size - len(buf))
        except socket.timeout as e:
            raise AdbConnectionTimeout(f'Timed out reading the adb server') from e
        except OSError as e:
            raise AdbConnectionClosed(f'Connection to the adb server lost: {e}') from e
        if not chunk:
            raise AdbConnectionClosed('adb server closed the connection')
        buf.extend(chunk)
    return bytes(buf)


def _read_status(sock):
    status = _recv_exact(sock, 4)
    if status == b'OKAY':
        return
    if status == b'FAIL':
        raw_len = _recv_exact(sock, 4)
        try:
            length = int(raw_len, 16)
        except ValueError as e:
            raise AdbMessageInvalid(f'invalid FAIL length {raw_len!r} from adb server') from e
        message = _recv_exact(sock, length).decode('utf-8', errors='replace') if length else ''
        raise _AdbServerFailure(message)
    raise AdbMessageInvalid(f'invalid status {status!r} from adb server')


def list_adb_devices(host=None, port=None, timeout=2.0, start_server=True):
    """
    List the devices known to the local adb server.

    Args:
        host (str | None):
        port (int | None):
        timeout (float):
        start_server (bool): Start the adb server if it is not running

    Returns:
        list[tuple[str, str]]: (serial, state) pairs, e.g. [('R58M...', 'device')]
    """
    if host is None or port is None:
        host, port = adb_server_address()
    for attempt in range(2):
        sock = None
        try:
            try:
                sock = socket.create_connection((host, port), timeout=timeout)
            except ConnectionRefusedError:
                if attempt == 0 and start_server and start_adb_server():
                    continue
                raise
            sock.settimeout(timeout)
            sock.sendall(_encode_request('host:devices'))
            _read_status(sock)
            raw_len = _recv_exact(sock, 4)
            length = int(raw_len, 16)
            payload = _recv_exact(sock, length).decode('utf-8', errors='replace')
            devices = []
            for line in payload.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    devices.append((parts[0], parts[1]))
            return devices
        except Exception as e:
            if attempt == 0 and start_server and isinstance(e, ConnectionRefusedError):
                continue
            logger.debug(f'Unable to list adb devices at {host}:{port}: {type(e).__name__}: {e}')
            return []
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    return []


class AdbServerStream:
    """
    One service stream forwarded by the adb server over a dedicated socket.

    Exposes the same interface as `AdbStreamTCP` for the parts APC uses:
    `state`, `take_chunks()`, `take_data()`, `recv_until_close()`, `close()`
    and the context manager protocol.
    """

    def __init__(self, protocol, sock, service):
        self.protocol = protocol
        self.service = service
        self.local_id = 0
        self.remote_id = 0
        self.state = 'opened'
        self._sock = sock
        self._cond = threading.Condition()
        self._send_lock = threading.Lock()
        self._chunks = []
        self._reader = None
        self._closed = False
        self._socket_closed = False

    def __str__(self):
        return f'AdbServerStream(serial={self.protocol.serial}, state={self.state}, service={self.service})'

    __repr__ = __str__

    def start(self):
        self._reader = threading.Thread(
            target=self._reader_loop, name='AdbServerStream', daemon=True)
        self._reader.start()

    def _shutdown_socket(self):
        with self._cond:
            if self._socket_closed:
                return
            self._socket_closed = True
            sock = self._sock
            self._sock = None
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def _mark_closed(self):
        with self._cond:
            self.state = 'closed'
            self._cond.notify_all()

    def _reader_loop(self):
        try:
            while True:
                with self._cond:
                    if self._closed:
                        break
                    sock = self._sock
                if sock is None:
                    break
                try:
                    data = sock.recv(65536)
                except OSError:
                    break
                if not data:
                    break
                with self._cond:
                    if self._closed:
                        break
                    self._chunks.append(data)
                    self._cond.notify_all()
        finally:
            self._mark_closed()
            self._shutdown_socket()
            self.protocol.remove_stream(self)

    def take_chunks(self):
        with self._cond:
            if not self._chunks:
                return []
            chunks = self._chunks
            self._chunks = []
            return chunks

    def take_data(self):
        chunks = self.take_chunks()
        if not chunks:
            return b''
        if len(chunks) == 1:
            return chunks[0]
        return b''.join(chunks)

    def recv_until_close(self, timeout=20):
        """
        Wait until the service closes the stream and return everything received.

        Raises:
            AdbStreamTimeout: The service did not close in time
            AdbConnectionClosed: The adb server connection was lost
        """
        deadline = time.perf_counter() + timeout
        chunks = []
        with self._cond:
            while True:
                if self._chunks:
                    chunks.extend(self._chunks)
                    self._chunks = []
                if self.state != 'opened':
                    break
                left = deadline - time.perf_counter()
                if left <= 0:
                    raise AdbStreamTimeout('Timeout when receiving stream until close')
                self._cond.wait(left)
        if chunks:
            return b''.join(chunks)
        return b''

    def send_data(self, data):
        if not data:
            return
        with self._cond:
            if self.state != 'opened' or self._sock is None:
                raise AdbStreamClosed(f'Stream is closed: {self}')
            sock = self._sock
        try:
            with self._send_lock:
                sock.sendall(data)
        except socket.timeout as e:
            raise AdbConnectionTimeout('Timed out writing to the adb server') from e
        except OSError as e:
            self._mark_closed()
            self._shutdown_socket()
            raise AdbConnectionClosed(f'Connection to the adb server lost: {e}') from e

    def close(self):
        with self._cond:
            if not self._closed:
                self._closed = True
                self.state = 'closed'
                self._cond.notify_all()
        self._shutdown_socket()
        reader = self._reader
        if reader is not None and reader.is_alive() and reader is not threading.current_thread():
            reader.join(timeout=2)
        self.protocol.remove_stream(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            self.close()
        except Exception as e:
            if exc_type is None:
                raise
            logger.debug(f'Failed to close stream after an error: {type(e).__name__}: {e}')


class AdbServer:
    """
    ADB transport through the local adb server, for a USB device serial.
    """

    def __init__(self, serial, host=None, port=None, timeout=REQUEST_TIMEOUT):
        self.serial = str(serial).strip()
        if host is None or port is None:
            host, port = adb_server_address()
        self.host = host
        self.port = int(port)
        self.timeout = timeout
        self._connected = False
        self._streams = set()
        self._streams_lock = threading.Lock()
        self._connect_lock = threading.Lock()

    def __str__(self):
        return f'AdbServer(serial={self.serial}, server={self.host}:{self.port})'

    __repr__ = __str__

    @property
    def is_connected(self):
        return self._connected

    def _create_socket(self):
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except ConnectionRefusedError:
            if start_adb_server():
                try:
                    sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
                except socket.timeout as e:
                    raise AdbConnectionTimeout(f'Timed out connecting to adb server {self.host}:{self.port}') from e
                except OSError as e:
                    raise AdbConnectionFailed(
                        f'adb server is not running at {self.host}:{self.port}: {e}') from e
            else:
                raise AdbConnectionFailed(
                    f'adb server is not running at {self.host}:{self.port}, '
                    f'please install adb or add it to PATH')
        except socket.timeout as e:
            raise AdbConnectionTimeout(f'Timed out connecting to adb server {self.host}:{self.port}') from e
        except OSError as e:
            raise AdbConnectionFailed(
                f'Unable to connect to adb server {self.host}:{self.port}: {e}') from e
        sock.settimeout(self.timeout)
        return sock

    def _open_transported(self, service):
        """
        Open a raw adb server connection transported to `self.serial`,
        then send one device service request and verify it was accepted.
        """
        sock = self._create_socket()
        try:
            sock.sendall(_encode_request(f'host:transport:{self.serial}'))
            try:
                _read_status(sock)
            except _AdbServerFailure as e:
                message = str(e)
                logger.critical(
                    f'USB device "{self.serial}" is not available through the adb server: {message}')
                lower = message.lower()
                if 'unauthorized' in lower:
                    logger.critical(
                        'Please unlock the phone and allow USB debugging for this computer, '
                        'then check `adb devices` shows the device as "device"')
                    raise AdbAuthRejected(
                        f'Adb server reports device {self.serial} as unauthorized') from e
                elif 'offline' in lower:
                    logger.critical(
                        'The device is offline, reconnect the USB cable or run `adb reconnect offline`')
                elif 'not found' in lower or 'no devices' in lower:
                    logger.critical(
                        f'Device "{self.serial}" was not found, connect it over USB and check `adb devices`')
                raise AdbConnectionFailed(f'Adb server refused transport {self.serial}: {message}') from e

            if service is not None:
                sock.sendall(_encode_request(service))
                try:
                    _read_status(sock)
                except _AdbServerFailure as e:
                    raise AdbStreamClosed(f'Device refused the service {service}: {e}') from e
            return sock
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

    def connect(self):
        with self._connect_lock:
            if self._connected:
                return
            logger.info(f'Connect to USB device {self.serial} via adb server {self.host}:{self.port}')
            sock = self._open_transported(service=None)
            sock.settimeout(None)
            try:
                sock.close()
            except OSError:
                pass
            self._connected = True

    def disconnect(self):
        self._connected = False
        with self._streams_lock:
            streams = list(self._streams)
            self._streams.clear()
        for stream in streams:
            try:
                stream.close()
            except Exception as e:
                logger.debug(f'Failed to close stream on disconnect: {type(e).__name__}: {e}')

    def add_stream(self, stream):
        with self._streams_lock:
            self._streams.add(stream)

    def remove_stream(self, stream):
        with self._streams_lock:
            self._streams.discard(stream)

    def open_stream(self, service):
        """
        Open a device service stream (e.g. `shell:cmd`, `exec:cmd`,
        `shell,v2:cmd`, `localabstract:name`).

        Args:
            service (str):

        Returns:
            AdbServerStream:
        """
        if '\x00' in service:
            raise AdbMessageInvalid('service contains a null byte')
        if not self._connected:
            raise AdbConnectionClosed(f'Not connected to USB device {self.serial}')
        sock = self._open_transported(service)
        sock.settimeout(None)
        stream = AdbServerStream(self, sock, service)
        self.add_stream(stream)
        stream.start()
        return stream

    def sendto_stream(self, stream, data):
        if not isinstance(stream, AdbServerStream):
            raise AdbStreamClosed(f'Not an AdbServerStream: {stream}')
        if stream.protocol is not self:
            raise AdbStreamClosed('Stream belongs to another adb server connection')
        stream.send_data(data)

    def shell(self, cmd, timeout=20, shell_v2=True):
        """
        Run a command on the device and collect its output.

        Args:
            cmd (str): Command line, passed to `sh -c` on the device
            timeout (int | float): Seconds to wait for completion
            shell_v2 (bool): Use shell_v2 (separate stdout/stderr and exit code) if supported

        Returns:
            ShellResult:
        """
        if shell_v2:
            try:
                with self.open_stream(f'shell,v2:{cmd}') as stream:
                    data = stream.recv_until_close(timeout=timeout)
                return ShellResult.from_shell_v2(data)
            except AdbStreamClosed:
                # Old adb server or device without shell_v2
                pass
        with self.open_stream(f'shell:{cmd}') as stream:
            data = stream.recv_until_close(timeout=timeout)
        return ShellResult.from_shell_v1(data)

    @cached_property
    def sdk_ver(self):
        try:
            result = self.shell('getprop ro.build.version.sdk', shell_v2=False)
            sdk = int(result.stdout.decode('utf-8', errors='replace').strip())
        except Exception as e:
            logger.warning(f'Unable to get SDK version of {self.serial}: {type(e).__name__}: {e}')
            sdk = 0
        if sdk:
            logger.info(f'[sdk_ver]: {sdk}')
        else:
            logger.error(f'SDK version invalid: {sdk}')
        return sdk
