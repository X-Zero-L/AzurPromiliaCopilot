"""
The `scrcpy` runtime platform: monitor a phone through the scrcpy video stream.

Most of the implementation already lives in the classic Android `Device` (scrcpy
screenshots, automatic 1280x720 fit, ADB / MaaTouch control). This subclass only
adds what a USB phone needs and forces the scrcpy screenshot source:

- non-TCP serials (such as an `adb devices` USB serial) go through the local
  adb server instead of connecting to adbd directly over TCP;
- the screenshot source is always the scrcpy video stream.
"""
import re

from alasio.adb.protocol.tcp import AdbTCP
from alasio.ext.cache import cached_property
from alasio.logger import logger

from module.device.adb_server import AdbServer, list_adb_devices
from module.device.connection import KNOWN_PORTS, port_open, revise_serial
from module.device.device import Device
from module.exception import RequestHumanTakeover


def is_tcp_serial(serial):
    """
    Whether a serial is a direct TCP endpoint like `127.0.0.1:16384`.
    Other serials (USB serials like `R58M...`) are forwarded by the adb server.
    """
    return bool(re.fullmatch(r'[^:\s]+:\d{1,5}', serial))


class ScrcpyDevice(Device):
    """
    Android device monitored by the scrcpy video stream, controlled by ADB / MaaTouch.
    """

    def __init__(self, config):
        super().__init__(config)
        # Force the scrcpy video stream regardless of Screenshot.Method in the config
        self.__dict__['screenshot_method'] = self.screenshot_scrcpy
        self.__dict__['_screenshot_method_name'] = 'scrcpy'

    def resolve_serial(self, serial):
        """
        Args:
            serial (str): Serial in user config

        Returns:
            str: host:port for direct TCP, or an adb serial for USB devices
        """
        serial = revise_serial(serial)
        if serial and serial != 'auto':
            if is_tcp_serial(serial) or re.fullmatch(r'[^:\s]+', serial):
                return serial
            logger.critical(
                f'Serial "{serial}" is not supported, please use "host:port" for TCP devices, '
                f'e.g. "127.0.0.1:16384", or the USB serial shown by `adb devices`, e.g. "R58M..."')
            raise RequestHumanTakeover

        logger.info('Serial is "auto", searching devices for scrcpy')
        candidates = []
        # Emulators installed on this computer, found by Alasio (Windows only)
        try:
            from alasio.device.search.search import EmulatorSearch
            for found_serial in EmulatorSearch().all_emulator_serials:
                found_serial = revise_serial(found_serial)
                if re.fullmatch(r'127\.0\.0\.1:\d{1,5}', found_serial):
                    candidates.append(int(found_serial.rpartition(':')[2]))
        except Exception as e:
            logger.warning(f'Emulator search failed: {type(e).__name__}: {e}')
        for port in KNOWN_PORTS:
            if port not in candidates:
                candidates.append(port)
        found_ports = [port for port in candidates if port_open('127.0.0.1', port)]
        found = [f'127.0.0.1:{port}' for port in found_ports]

        # USB phones known to the local adb server
        for device_serial, state in list_adb_devices():
            if state != 'device':
                if state == 'unauthorized':
                    logger.critical(
                        f'Device {device_serial} is unauthorized, please unlock the phone and '
                        f'allow USB debugging for this computer')
                else:
                    logger.warning(f'Device {device_serial} is {state}')
                continue
            # An emulator may be reachable both over its local port and through the adb server
            revised = revise_serial(device_serial)
            if is_tcp_serial(revised):
                host, _, port = revised.rpartition(':')
                if host in ('127.0.0.1', 'localhost') and port.isdigit() and int(port) in found_ports:
                    continue
            if device_serial not in found:
                found.append(device_serial)

        logger.attr('LocalDevices', found)
        if len(found) == 1:
            serial = found[0]
            # Save, so a second device started later does not change the device of this config
            self.config.Emulator_Serial = serial
            return serial
        if not found:
            logger.critical(
                'No device found, please connect a phone over USB with USB debugging enabled '
                'and check `adb devices` shows it as "device"')
        else:
            logger.critical(f'Multiple devices found: {found}, please set Emulator.Serial to one of them')
        raise RequestHumanTakeover

    @cached_property
    def host_port(self):
        host, _, port = self.serial.rpartition(':')
        return host, int(port)

    @cached_property
    def adb(self) -> "AdbTCP | AdbServer":
        if is_tcp_serial(self.serial):
            host, port = self.host_port
            return AdbTCP(host=host, port=port)
        return AdbServer(self.serial)
