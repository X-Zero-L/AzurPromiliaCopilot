"""
Fingers over a new connection of adb: the touch program ends with the connection and leaves them down in the game, the
next one does not know them (#80).
"""
import threading
from types import SimpleNamespace

import pytest
from alasio.adb.protocol.const import AdbConnectionTimeout, AdbStreamClosed, AdbStreamTimeout

from module.device import control, screenshot
from module.device.control import CONTACT_JOYSTICK, TouchBuilder, is_touch_down
from module.device.device import Device
from tasks.combat.combat import Combat
from tasks.combat.controller import CONTACT_ATTACK
from tasks.map.control import joystick as joystick_module
from tasks.map.control.joystick import FLY_DOWN_BUTTON, FLY_UP_BUTTON, Joystick


class Stream:
    """The touch program: it takes one command after the other and knows only the fingers it put down itself"""

    def __init__(self, phone):
        self.phone, self.state = phone, 'opened'
        self.queue, self.fingers, self.free = [], set(), 0.
        self.header = b'^ 10 1279 719 255\n$ 1234\n'

    def take_data(self):
        header, self.header = self.header, b''
        return header

    def run(self):
        while self.state == 'opened' and self.queue and self.free <= self.phone.now:
            op, *args = self.queue.pop(0).split()
            if op == 'w':
                self.free = max(self.free, self.phone.sent) + int(args[0]) / 1000
            elif op == 'd':
                self.fingers.add(args[0])
                self.phone.down[int(args[0])] = (int(args[1]), int(args[2]))
                self.phone.moments.append((max(self.free, self.phone.sent), 'down', int(args[0])))
            elif op == 'm' and args[0] in self.fingers:
                self.phone.down[int(args[0])] = (int(args[1]), int(args[2]))
            elif op == 'u' and args[0] in self.fingers:
                self.fingers.discard(args[0])
                self.phone.down.pop(int(args[0]), None)
                self.phone.moments.append((max(self.free, self.phone.sent), 'up', int(args[0])))

    def close(self):
        # Killed in the middle of what it does, nothing is lifted
        self.state = 'closed'


class Phone:
    """adbd, its touch programs and the fingers that are down in the game"""

    def __init__(self):
        self.now = self.sent = 100.
        self.down, self.streams, self.log = {}, [], []
        # When a finger went down or up
        self.moments = []
        self.connects = 0
        self.refuse_start = False
        self.on_send = None

    def connect(self):
        self.connects += 1
        self.log.append('connect')

    def disconnect(self):
        self.log.append('disconnect')
        for stream in self.streams:
            stream.close()

    def shell(self, cmd, timeout=20):
        return SimpleNamespace(stdout=control.MAATOUCH_REMOTE.encode())

    def open_stream(self, service):
        if self.refuse_start:
            raise AdbConnectionTimeout('Timeout when opening stream')
        self.streams.append(Stream(self))
        return self.streams[-1]

    def sendto_stream(self, stream, data):
        if self.on_send is not None:
            self.on_send(stream)
        if stream.state != 'opened':
            raise AdbStreamClosed('Cannot send to a stream in state closed')
        self.sent = self.now
        self.log.append(data.decode())
        stream.queue += data.decode().splitlines()
        stream.run()

    def sleep(self, seconds):
        self.now += seconds
        for stream in self.streams:
            stream.run()

    def held(self):
        # What was sent last takes a moment
        self.sleep(0.1)
        return self.down

    def rest(self):
        """
        Returns:
            float: ms between the last lift and the finger that goes down after it
        """
        self.sleep(1.)
        gaps = [after[0] - before[0] for before, after in zip(self.moments, self.moments[1:])
                if (before[1], after[1]) == ('up', 'down')]
        return round(gaps[-1] * 1000)


@pytest.fixture
def phone():
    return Phone()


@pytest.fixture
def device(phone, monkeypatch):
    clock = SimpleNamespace(time=lambda: phone.now, perf_counter=lambda: phone.now, sleep=phone.sleep)
    monkeypatch.setattr(control, 'time', clock)
    monkeypatch.setattr(joystick_module, 'time', clock)
    device = Device.__new__(Device)
    device.__dict__['adb'] = phone
    device.serial = 'fake'
    device.config = None
    device.stuck_record_clear = lambda: None
    return device


def fight(device):
    main = Combat.__new__(Combat)
    main.device = device
    return main


def test_stick_is_lifted_and_pushed_again(device, phone):
    stick = Joystick(device)
    stick.steer(0., run=True)
    held = phone.down[CONTACT_JOYSTICK]
    device.adb_reconnect()
    assert phone.connects == 1 and not phone.held() and not stick.is_down
    # The same bearing, the loop of a walk asks for it with every look
    stick.steer(0., run=True)
    assert phone.held() == {CONTACT_JOYSTICK: held} and stick.is_down
    stick.release()
    assert not phone.held()


def test_reconnect_without_a_finger_starts_nothing(device, phone):
    device.adb_reconnect()
    device.touch.down(1, 2).commit().wait(50).up().commit().send()
    device.adb_reconnect()
    assert len(phone.streams) == 1 and not phone.held()


def test_every_finger_is_lifted(device, phone):
    stick = Joystick(device)
    stick.steer(90.)
    stick.fly_up_hold()
    assert len(phone.held()) == 2
    device.adb_reconnect()
    assert not phone.held() and stick.action_point is None and not stick.is_down
    stick.fly_up_hold()
    assert list(phone.held().values()) == [FLY_UP_BUTTON]


def test_fly_button_is_kept(device, phone):
    # The descent before she gets off the mount presses the button once, every look after that only keeps it
    stick = Joystick(device)
    stick.fly_down_hold()
    device.adb_reconnect()
    assert not phone.held() and stick.action_point is None
    stick.action_keepalive()
    assert list(phone.held().values()) == [FLY_DOWN_BUTTON]
    sent = len(phone.log)
    stick.action_keepalive()
    assert len(phone.log) == sent
    # Let go while the device had lifted it: nobody wants it any more
    for let_go in (stick.fly_vertical_release, lambda: stick.fly_down_hold(False)):
        stick.fly_down_hold()
        device.adb_reconnect()
        let_go()
        stick.action_keepalive()
        assert not phone.held()


def test_held_attack_is_pressed_again(device, phone):
    main = fight(device)
    main.control_hold()
    device.adb_reconnect()
    assert not phone.held()
    main.control_hold()
    assert list(phone.held()) == [CONTACT_ATTACK]
    sent = len(phone.log)
    main.control_hold()
    assert len(phone.log) == sent
    main.control_release()
    assert not phone.held()


def test_push_cut_off(device, phone):
    # The lift stands at the end of the batch and is never carried out: the touch program is killed while it waits
    sleep = phone.sleep

    def cut(seconds):
        if seconds > 1:
            sleep(0.5)
            assert CONTACT_JOYSTICK in phone.held()
            device.adb_reconnect()
            sleep(seconds - 0.5)
        else:
            sleep(seconds)
    control.time.sleep = cut
    Joystick(device).push(0., 2., run=True)
    assert phone.connects == 1 and not phone.held()


def test_touch_program_does_not_start(device, phone):
    # The screenshot goes on, the next touch lifts the finger
    stick = Joystick(device)
    stick.steer(0.)
    phone.refuse_start = True
    device.adb_reconnect()
    assert phone.held() and stick.is_down
    phone.refuse_start = False
    stick.release()
    assert not phone.held() and not stick.is_down


def test_touch_program_ends_by_itself(device, phone):
    # Its stream is closed right when something is sent: another one, the connection is fine
    stick = Joystick(device)
    stick.steer(0.)

    def close(stream):
        phone.on_send = None
        stream.close()
    phone.on_send = close
    device.touch.down(5, 6).commit().up().commit().send()
    assert phone.connects == 0 and len(phone.streams) == 2
    assert not phone.held() and not stick.is_down


class TestRest:
    """The game misses a finger that goes down right after a lift"""

    @pytest.fixture
    def stick(self, device, phone):
        stick = Joystick(device)
        stick.steer(0., run=True)
        phone.sleep(1.)
        return stick

    def test_new_connection(self, device, phone, stick):
        device.adb_reconnect()
        stick.steer(0., run=True)
        assert phone.rest() >= control.TOUCH_LIFT_REST and list(phone.down) == [CONTACT_JOYSTICK]

    @pytest.mark.parametrize('lift', [Joystick.release, Joystick.rest, lambda stick: stick.push(0., 0.5)],
                             ids=['release', 'rest', 'push'])
    def test_own_lift(self, device, phone, stick, lift):
        # Turned round at once, e.g. away from a cliff: the push is not lost
        lift(stick)
        stick.steer(180., run=True)
        assert phone.rest() >= control.TOUCH_LIFT_REST and list(phone.down) == [CONTACT_JOYSTICK]

    def test_lift_long_ago(self, device, phone, stick):
        # Most pushes come a picture or more after the lift, they do not wait
        stick.release()
        phone.sleep(control.TOUCH_LIFT_REST / 1000)
        begin = phone.now
        stick.steer(180.)
        assert phone.moments[-1][:2] == (begin, 'down')

    def test_no_picture(self, device, phone, stick):
        device.on_blind()
        stick.steer(0., run=True)
        assert phone.connects == 0 and phone.rest() >= control.TOUCH_LIFT_REST
        assert list(phone.down) == [CONTACT_JOYSTICK]

    def test_touch_program_ends(self, device, phone, stick):
        # The tap it was given is sent to the next one, right behind the lift. It is over when the call returns
        def close(stream):
            phone.on_send = None
            stream.close()
        phone.on_send = close
        stick.jump()
        up, down, lift = phone.moments[-3:]
        assert [up[1:], down[1:], lift[1:]] == [('up', 1), ('down', 2), ('up', 2)]
        assert (down[0] - up[0]) * 1000 >= control.TOUCH_LIFT_REST - 1

    def test_new_connection_while_it_rests(self, device, phone, stick):
        # The push still waits in the touch program when that is gone: she does not stand with a stick that counts
        device.adb_reconnect()
        control.time.sleep = lambda seconds: phone.sleep(0.05)
        stick.steer(0., run=True)
        assert not phone.down and stick.is_down
        device.adb_reconnect()
        assert not stick.is_down
        stick.steer(0., run=True)
        assert phone.rest() >= control.TOUCH_LIFT_REST and list(phone.down) == [CONTACT_JOYSTICK]

    def test_two_batches_are_cut_off(self, device, phone, stick):
        # The stick is let go in the middle of a long press of another finger, then the touch program is gone
        control.time.sleep = lambda seconds: phone.sleep(0.05)
        device.touch.down(5, 6).commit().wait(2000).up().commit().send()
        device.on_blind()
        assert 0 in phone.down
        device.adb_reconnect()
        assert not phone.held()

    def test_usual_touch_does_not_wait(self, device, phone, stick):
        # A turn with the finger down, a lift and another finger right after it
        start = phone.now
        stick.steer(90., run=True)
        stick.release()
        stick.jump()
        assert phone.now - start < control.TOUCH_LIFT_REST / 1000


def test_threads_do_not_mix(device, phone):
    # The thread of the screenshots reconnects while the main thread is sending
    device.touch.down(5, 6).commit().up().commit().send()
    reconnected = threading.Event()

    def reconnect():
        device.adb_reconnect()
        reconnected.set()
    thread = threading.Thread(target=reconnect, daemon=True)

    def send(stream):
        phone.on_send = None
        thread.start()
        # It would be through by then
        assert not reconnected.wait(0.3)
    phone.on_send = send
    TouchBuilder(device, contact=CONTACT_ATTACK).down(7, 8).commit().send()
    thread.join(5)
    order = [entry if 'connect' in entry else entry[:3] for entry in phone.log[-4:]]
    assert order == ['d 3', 'disconnect', 'connect', 'd 3']
    assert not phone.held() and not is_touch_down(device, CONTACT_ATTACK)


def test_hold_goes_on(device, phone, monkeypatch):
    # A hold steers once and waits for its time, the connection is new in the middle of it
    monkeypatch.setattr(joystick_module, 'Timer', lambda limit: SimpleNamespace(
        start=lambda end=phone.now + limit: SimpleNamespace(reached=lambda: phone.now >= end)))
    held = []

    def look():
        phone.sleep(0.5)
        held.append(CONTACT_JOYSTICK in phone.down)
        if len(held) == 3:
            device.adb_reconnect()
    device.screenshot = look
    Joystick(device).hold(0., 5.)
    assert len(held) == 10 and all(held) and phone.connects == 1 and not phone.held()


class TestBlind:
    """A picture that does not come while she walks"""

    @pytest.fixture
    def looks(self, device, phone, monkeypatch):
        """Seconds of the next screencaps, 0.2 after them"""
        costs, limits = [], []

        class Screencap:
            def __enter__(self):
                self.left = costs.pop(0) if costs else 0.2
                return self

            def __exit__(self, *args):
                pass

            def recv_until_close(self, timeout):
                limits.append(round(timeout, 2))
                phone.sleep(min(self.left, timeout))
                self.left -= timeout
                if self.left > 0:
                    raise AdbStreamTimeout('Timeout when receiving stream until close')
                return b'picture'

        touch = phone.open_stream
        phone.open_stream = lambda service: Screencap() if 'screencap' in service else touch(service)
        device.screenshot = lambda: device.screencap('screencap')
        monkeypatch.setattr(screenshot, 'time', control.time)
        monkeypatch.setattr(joystick_module, 'Timer', lambda limit: Clock(phone, limit))
        return SimpleNamespace(costs=costs, limits=limits)

    def test_stops_and_goes_on(self, device, phone, looks):
        down = []
        run = phone.sleep

        def sleep(seconds):
            run(seconds)
            down.append((round(phone.now, 1), CONTACT_JOYSTICK in phone.down))
        control.time.sleep = phone.sleep = sleep
        device.screenshot()
        looks.costs[:] = [0.2, 99.]
        start = phone.now
        Joystick(device).hold(0., 8.)
        held = [at - start for at, is_down in down if is_down]
        # Let go 1.5 s after the last look, the whole hang is 3 s, then the new connection and on
        assert not [at for at in held if 2.0 < at < 3.2] and max(held) > 6
        assert phone.connects == 1 and not phone.held()

    def test_usual_looks_do_not_stop_her(self, device, phone, looks):
        looks.costs[:] = [0.8, 0.5, 1.0, 1.4, 0.8, 1.2]
        Joystick(device).hold(0., 5.)
        assert sum(entry.startswith('d 1') for entry in phone.log) == 1

    def test_slow_device(self, device, phone, looks):
        looks.costs[:] = [0.9] * 5 + [2.5, 0.9]
        device.screenshot()
        Joystick(device).hold(0., 7.)
        assert sum(entry.startswith('d 1') for entry in phone.log) == 1

    def test_dead_connection(self, device, phone, looks):
        # The lift does not get through: the screenshot goes on waiting, its own new connection lifts the finger
        stick = Joystick(device)
        stick.steer(0.)
        device.screenshot()

        def refuse(stream):
            phone.on_send = None
            raise AdbConnectionTimeout('Timeout when sendto stream')
        phone.on_send = refuse
        looks.costs[:] = [99.]
        assert device.screenshot() == b'picture'
        assert phone.connects == 1 and not phone.held() and not stick.is_down

    def test_no_touch_program(self, device, phone, looks):
        # It did not start again, nothing can be lifted before the next touch
        stick = Joystick(device)
        stick.steer(0.)
        phone.refuse_start = True
        device.adb_reconnect()
        phone.refuse_start = False
        looks.costs[:] = [2.5]
        assert device.screenshot() == b'picture'
        stick.release()
        assert not phone.held() and not stick.is_down

    def test_only_the_stick(self, device, phone, looks):
        # A finger that aims a star-link card throws it when it is lifted
        aim = TouchBuilder(device, contact=3)
        aim.down(1100, 600).commit().send()
        device.screenshot()
        looks.costs[:] = [2.5]
        device.screenshot()
        assert list(phone.held()) == [3]


class Clock:
    def __init__(self, phone, limit):
        self.phone, self.end = phone, phone.now + limit

    def start(self):
        return self

    def reached(self):
        return self.phone.now >= self.end
