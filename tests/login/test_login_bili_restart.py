"""
Bilibili cloud: the game restarts for its update in the same session and has to log in once more (issue #96, 12-29).
The order and the times of the messages are those of the player's log, the login loop and the login channel are the
real ones. No network, no account. What a repaired channel does is an assumption: nobody saw one yet.
"""
import json
import threading
from types import SimpleNamespace

import pytest

import module.device.bili_cloud as bili
from assets.login.asset import LOGIN_START
from module.config.config import Config
from module.device.bili_cloud import BilibiliCloudDevice
from module.exception import CloudUpdateError, GameNotRunningError
from module.explain import explain
from module.pause import reason_of
from tasks.login.login import Login
from tests.login.test_login import GAME, RESTART, UpdateLaunch

CID = '1234509876'
TOKEN = 'secret-access-token'
BIND = {'status': 'MSG_SDK_WS_CONNECTED_BIND', 'from': f'm_{CID}', 'to': CID}


class Channel:
    """The access websocket: the server acknowledges what APC sends, the game only answers if that reaches it"""
    is_open = True

    def __init__(self, device, messages):
        self.device = device
        self.messages = list(messages)

    def send_text(self, text):
        message = json.loads(text)
        if message['ack']:
            self.device.acks.append(message)
            return
        self.messages.insert(0, {**message, 'ack': 1})
        kind = json.loads(message['payload'])['type']
        self.device.sent.append((kind, message))
        if kind == 'login' and self.device.reached:
            self.messages.append(self.device.game('login'))

    def recv_text(self, timeout=2.0):
        if not self.messages:
            self.device._stop_event.set()
            return ''
        return json.dumps(self.messages.pop(0))


class BiliLaunch(UpdateLaunch):
    """
    Args:
        times (int): Cloud sessions with the old game, that is updated and restarted once in each
        works (int): Which start of the restarted game gets what APC sends: 0 the restart itself, 1... the relaunches
        reconnect (bool): If it gets that after another connection of the login channel
        relaunch (int): The code of the platform for a relaunch
        silent (bool): The restarted game binds and says nothing else, the second session of the log
    """
    is_bilibili_cloud = True

    def __init__(self, *args, works=None, reconnect=False, relaunch=0, silent=False, **kwargs):
        self.works, self.reconnect, self.relaunch, self.silent = works, reconnect, relaunch, silent
        self.due, self.sent, self.acks, self.repaired, self.starts = [], [], [], [], []
        self._haima = SimpleNamespace(relaunch_game=self.relaunch_game)
        self.launches = 0
        self._cid, self._bili_mid, self._bili_access_key, self._bili_buvid = CID, '445566', TOKEN, 'XY00'
        self._last_app_mid, self._terminated_reason, self._access_ws = 0, '', None
        self._stop_event, self._stream_ready_event = threading.Event(), threading.Event()
        self.reached, self.mid, self.updated = True, 0, False
        self._reset_cloud_sso_state()
        super().__init__(*args, **kwargs)

    def game(self, kind):
        # Counted from the beginning by each start of the game
        self.mid += 1
        return {'from': f'm_{CID}', 'to': CID, 'mid': str(self.mid), 'type': 1, 'ack': 0,
                'payload': json.dumps({'type': kind})}

    def talk(self, *messages):
        self._stop_event.clear()
        self._access_ws = Channel(self, messages)
        self._access_ws_loop()

    def show(self):
        # The restarted game has the update
        old = self.times > 0 and not self.updated
        self.screen, self.updated = 'dialog' if old else 'title', True

    def app_start(self):
        self.updated = False
        super().app_start()
        self.times -= 1
        self._reset_cloud_sso_state()
        self.due, self.reached, self.mid = [], True, 0
        self.talk(BIND, BIND, self.game('init'), self.game('initLogin'))
        assert self._cloud_sso_confirmed
        self.talk(BIND)

    def app_stop(self):
        super().app_stop()
        self._reset_cloud_sso_state()

    def ask(self, wait, times):
        """The game asks for the login: init once a second until it is answered"""
        if self.silent:
            return
        now = self.clock.now
        self.due += [(now + wait + second, 'init') for second in range(times)]
        self.due.append((now + wait + 0.05, 'initLogin'))

    def screenshot(self):
        now = self.clock.now
        due, self.due = [k for t, k in sorted(self.due) if t <= now], [d for d in self.due if d[0] > now]
        for kind in due:
            if kind == 'bind':
                self.talk(BIND)
            elif not self._cloud_sso_confirmed:
                self.talk(self.game(kind))
        return super().screenshot()

    def _reconnect_access_ws(self):
        self.repaired.append('reconnect')
        self._reset_cloud_channel()
        self.reached = self.reached or self.reconnect

    def relaunch_game(self):
        self.repaired.append('relaunch')
        if self.relaunch == 0:
            self.restart()
        return {'code': self.relaunch}

    def restart(self):
        """22 s until it binds, then it asks four times"""
        self.mid, self.due = 0, [(self.clock.now + 22.1, 'bind')]
        self.reached = self.launches == self.works
        self.launches += 1
        self.ask(23, 4)

    def on_click(self, button):
        restarts = len(self.taps)
        if button.name == LOGIN_START.name:
            self.starts.append(self.clock.now)
            if self._cloud_sso_confirmed:
                self.screen = 'world'
            else:
                self.ask(0.25, 5)
            return
        super().on_click(button)
        if len(self.taps) > restarts:
            self.launches = 0
            self.restart()


for name in ('_reset_cloud_sso_state', '_reset_cloud_channel', '_access_ws_loop', '_access_ended', '_side_of',
             '_flush_cloud_sdk_timers', '_send_access_app_message', '_send_access_app_ack', '_send_cloud_login_token',
             '_handle_cloud_app_message', '_cloud_sso_facts', 'channel_restarted', 'channel_restart_state',
             'channel_start_tapped', '_restart_facts', '_repair_restarted_game', '_relaunch_game'):
    setattr(BiliLaunch, name, BilibiliCloudDevice.__dict__[name])


@pytest.fixture
def lines(monkeypatch):
    out = []
    for level in ('info', 'warning', 'error'):
        monkeypatch.setattr(bili.logger, level, lambda text, *_: out.append(str(text)))
    return out


@pytest.fixture
def launch(clock, monkeypatch):
    monkeypatch.setattr(bili, 'time', SimpleNamespace(monotonic=lambda: clock.now, time=lambda: clock.now))

    def run(**kwargs):
        run.device = device = BiliLaunch(clock, [(0, GAME)], **kwargs)
        login = Login(Config('template'), device=device)
        for name in ('handle_channel_sdk_login', 'ui_additional', 'handle_dorm'):
            monkeypatch.setattr(login, name, lambda *args, **kwargs: False)
        monkeypatch.setattr(login, 'dialog_text', lambda: RESTART if device.screen == 'dialog' else '')
        monkeypatch.setattr(login, 'update_progress', lambda: '')
        monkeypatch.setattr('tasks.login.login.save_frame', lambda *args, **kwargs: '')
        monkeypatch.setattr(
            'tasks.tool.game_settings.ensure_game_settings_calibrated_once', lambda *args, **kwargs: None)
        login.app_restart()
        return device
    return run


class TestRestartedGame:
    def test_it_logs_in_by_itself(self, launch):
        """Not touched: no repair, and 开始旅程 only after the login"""
        device = launch(works=0)
        assert device.screen == 'world' and device.calls == ['stop', 'start']
        assert device.repaired == [] and len(device.starts) == 1
        assert device.starts[0] - device.taps[0] > 23
        # A key and a token for each start of the game, though its messages have the numbers of the first ones
        assert [kind for kind, _ in device.sent] == ['rsa_key', 'login'] * 2
        # Acknowledged at the first start only
        assert len(device.acks) == 3

    def test_the_channel_connected_again(self, launch):
        device = launch(reconnect=True)
        assert device.screen == 'world' and device.calls == ['stop', 'start']
        assert device.repaired == ['reconnect']
        # The one that makes it ask, and the one that enters the game
        assert len(device.starts) == 2

    @pytest.mark.parametrize('works', [1, 3])
    @pytest.mark.parametrize('silent', [False, True])
    def test_the_game_relaunched(self, launch, works, silent, monkeypatch):
        if silent:
            # Only a start that works says more than its bind
            real = BiliLaunch.ask

            def ask(device, wait, times):
                device.silent = not device.reached
                real(device, wait, times)
            monkeypatch.setattr(BiliLaunch, 'ask', ask)
        device = launch(works=works)
        assert device.screen == 'world' and device.calls == ['stop', 'start']
        assert device.repaired == ['reconnect'] + ['relaunch'] * works
        assert len(device.starts) == 2

    @pytest.mark.parametrize('silent', [False, True])
    def test_the_log_of_issue_96(self, launch, clock, silent):
        """Before: 12 taps in five minutes, then 20 machines, and the same again without an end"""
        with pytest.raises(CloudUpdateError) as e:
            launch(times=100, silent=silent)
        device = launch.device
        assert device.calls == ['stop', 'start', 'stop', 'start', 'stop']
        assert device.repaired == ['reconnect', 'relaunch', 'relaunch', 'relaunch'] * 2 and len(device.starts) == 2
        # A session that is lost ends soon
        assert clock.now - device.taps[0] < 2 * 180
        assert reason_of(e.value) == 'cloud_update'
        for lang, word in (('zh-CN', '更新'), ('en-US', 'update'), ('ja-JP', '更新')):
            assert word in explain(e.value).title(lang)

    def test_the_platform_refuses_the_relaunch(self, launch):
        with pytest.raises(CloudUpdateError):
            launch(times=100, relaunch=1001)
        assert launch.device.repaired == ['reconnect', 'relaunch'] * 2

    def test_what_the_log_tells(self, launch, lines):
        with pytest.raises(CloudUpdateError):
            launch(times=100)
        text = '\n'.join(lines)
        # The token of the restarted game was not in the log of the player: one line for a session
        assert 'initLogin -> SSO login token sent' in text.split('restarts in the same cloud machine')[1]
        assert 'rsa_key ack from apc after' in text
        assert 'does not log in, repair=none: server=-, binds=1, restart>bind=2' in text
        assert 'reason=init_unanswered' in text and 'reason=tap_unanswered' in text
        assert 'does not log in, repair=relaunch 3/3: ' in text and 'relaunch of the game: code=0' in text
        for private in (CID, TOKEN, '445566'):
            assert private not in text

    @pytest.mark.parametrize('kwargs, repair', [
        ({'works': 0}, 'none'), ({'reconnect': True}, 'reconnect'), ({'works': 2}, 'relaunch 2/3')])
    def test_the_log_names_what_worked(self, launch, lines, kwargs, repair):
        launch(**kwargs)
        assert f'The restarted game logs in, repair={repair}: ' in '\n'.join(lines)

    def test_no_restart_nothing_to_wait_for(self, launch):
        device = launch(times=0)
        assert device.screen == 'world' and not device.repaired and len(device.starts) == 1


def test_the_request_for_a_relaunch(monkeypatch):
    client = bili.HaimaSaasClient('key')
    sent = []
    monkeypatch.setattr(client, 'post', lambda *args, **kwargs: sent.append((args, kwargs)) or ({}, {'code': 0}))
    # No session, nothing to relaunch
    assert client.relaunch_game() == {} and not sent
    client.cid, client.server_key = CID, 'server-key'
    assert client.relaunch_game() == {'code': 0}
    assert sent == [((312, {'cid': CID, 'envType': 'Formal'}), {'use_server_key': True})]


class TestConnectAgain:
    @pytest.fixture
    def device(self, monkeypatch):
        device = BilibiliCloudDevice.__new__(BilibiliCloudDevice)
        device._reset_cloud_sso_state()
        device._session_lock, device._running = threading.Lock(), True
        device._stop_event, device._stream_ready_event = threading.Event(), threading.Event()
        device._terminated_reason, device._cid = '', CID
        device._access_urls = [f'wss://{host}.invalid/websocket?cid={CID}&sign=abc' for host in ('one', 'two')]
        device._access_server = '192.0.2.1'
        device.old = device._access_ws = SimpleNamespace(is_open=True, closed=0)
        device.old.close = lambda: setattr(device.old, 'closed', device.old.closed + 1)
        device.opened = []

        class WS:
            fails = 0

            def __init__(self, url, timeout=15.0):
                assert device.old.closed == 1
                if WS.fails:
                    WS.fails -= 1
                    raise ConnectionError(f'refused {url}')
                self.peer = '192.0.2.2'
                device.opened.append(url)
                self.is_open = False

        self.ws = WS
        monkeypatch.setattr(bili, '_HaimaWS', WS)
        return device

    @pytest.mark.parametrize('fails', [0, 1])
    def test_the_same_address(self, device, lines, fails):
        """The next one only if the first does not answer"""
        self.ws.fails = fails
        device._cloud_sdk_bind_count, device._cloud_aes_key = 4, 'old'
        device._reconnect_access_ws()
        assert device.opened == [device._access_urls[fails]]
        assert device._access_server == '192.0.2.2'
        assert device._access_ws is not device.old and not device._terminated_reason
        assert device._cloud_sdk_bind_count == 0 and device._cloud_aes_key == ''
        assert CID not in ''.join(lines) and 'sign' not in ''.join(lines)

    def test_it_fails(self, device, lines):
        self.ws.fails = 2
        with pytest.raises(GameNotRunningError):
            device._reconnect_access_ws()
        assert 'sign' not in ''.join(lines) and CID not in ''.join(lines)
        # The lock of the session is free again, app_stop() needs it
        assert device._session_lock.acquire(blocking=False)

    def test_the_session_is_closed_already(self, device):
        device._running = False
        with pytest.raises(GameNotRunningError):
            device._reconnect_access_ws()
        assert not device.opened and not device.old.closed
