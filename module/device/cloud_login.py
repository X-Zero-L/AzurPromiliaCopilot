"""
Interactive Web Cloud Game login & session manager for APC Web UI, Desktop App, and CLI.

Supports two seamless login modes backed by the same persistent Chromium profile
(`config/cloud_profile/<config_name>/`):
1. In-App Interactive Mode (`headless=True`): streams the live login page to APC's Web/App UI
   with direct mouse click/drag + keyboard forwarding AND quick phone/SMS/password helpers.
   Works identically on desktop and remote headless servers, and lets the user naturally complete
   any agreement prompt or slider verification directly inside APC.
2. Visible Browser Window Mode (`headless=False`): opens a local desktop Chromium/Edge window
   straight to the official cloud game page, watches for successful login, flushes the profile
   to disk, and closes automatically.
"""
import base64
import json
import threading
import time

from alasio.logger import logger

from module.device.browser import (
    ChromiumProcess,
    candidate_browsers,
    clear_session_profile,
    cloud_profile_dir,
    read_session_meta,
    resolve_browser_candidates,
    write_session_meta,
)
from module.device.cloud_cdp import CDPClient
from module.device.cloud_patch import (
    APC_RUNTIME_JS,
    CLOUDGAME_INDEX_JS_PATTERN,
    CLOUDGAME_URL,
    mask_uid,
    patch_cloudgame_js,
    resolve_cloudgame_url,
)

LOGIN_VIEWPORT = (1280, 720)
_STRIP_HEADERS = frozenset({'content-encoding', 'content-length', 'transfer-encoding', 'connection'})


class CloudLoginSession:
    """One interactive login browser session bound to a specific APC config."""

    def __init__(
        self,
        config_name: str,
        browser_path: str,
        headless: bool = True,
        provider: str = 'official',
        custom_url: str = '',
    ):
        self.config_name = config_name
        self.browser_path = browser_path
        self.headless = headless
        self.provider, self.target_url = resolve_cloudgame_url(provider, custom_url)
        self.profile_dir = cloud_profile_dir(config_name)
        self._lock = threading.Lock()
        self._browser: ChromiumProcess | None = None
        self._cdp: CDPClient | None = None
        self._started_at = 0.0
        self._state = 'idle'  # idle | starting | ready | logged_in | error | closed
        self._message = ''
        # '', or while the browser starts 'first' or 'again': the page has a text for each. start() holds the lock for
        # up to a minute then, so this is read without it
        self.launch = ''
        self._meta: dict = read_session_meta(config_name)

    @property
    def is_active(self) -> bool:
        return (
            self._state in ('starting', 'ready')
            and self._browser is not None
            and self._browser.is_alive()
            and self._cdp is not None
            and self._cdp.is_connected
        )

    def start(self) -> dict:
        self.launch = 'first'
        try:
            return self._start()
        finally:
            self.launch = ''

    def _start(self) -> dict:
        with self._lock:
            self._state = 'starting'
            self._message = 'Launching browser...'
            self._started_at = time.time()
            try:
                browser = ChromiumProcess(
                    browser_path=self.browser_path,
                    profile_dir=self.profile_dir,
                    headless=self.headless,
                    width=LOGIN_VIEWPORT[0],
                    height=LOGIN_VIEWPORT[1],
                    role='login',
                    on_again=self._launch_again,
                )
                ws_url = browser.start(timeout=25.0)
                cdp = CDPClient(ws_url, connect_timeout=10.0)
                self._browser = browser
                self._cdp = cdp
                cdp.call('Page.enable')
                cdp.call('Runtime.enable')
                if self.headless:
                    cdp.call(
                        'Emulation.setDeviceMetricsOverride',
                        {
                            'width': LOGIN_VIEWPORT[0],
                            'height': LOGIN_VIEWPORT[1],
                            'deviceScaleFactor': 1,
                            'mobile': False,
                        },
                    )
                cdp.call('Page.addScriptToEvaluateOnNewDocument', {'source': APC_RUNTIME_JS})
                cdp.on('Fetch.requestPaused', self._on_fetch_paused)
                cdp.call(
                    'Fetch.enable',
                    {
                        'patterns': [
                            {'urlPattern': CLOUDGAME_INDEX_JS_PATTERN, 'requestStage': 'Response'}
                        ]
                    },
                )
                cdp.call('Page.navigate', {'url': self.target_url})
                self._state = 'ready'
                self._message = 'Loading cloud game login page...'
            except Exception as e:
                self._state = 'error'
                self._message = str(e)
                self._close_locked()
                raise
            self.launch = ''

        return self.snapshot()

    def _launch_again(self) -> None:
        self._message = 'The browser did not start properly, starting it again...'
        self.launch = 'again'

    def _on_fetch_paused(self, params: dict) -> None:
        cdp = self._cdp
        req_id = params.get('requestId')
        if cdp is None or not req_id:
            return
        status_code = params.get('responseStatusCode', 200)
        raw_headers = params.get('responseHeaders') or []
        try:
            body_res = cdp.call('Fetch.getResponseBody', {'requestId': req_id}, timeout=15.0)
            body_str = body_res.get('body', '')
            if body_res.get('base64Encoded'):
                body_str = base64.b64decode(body_str).decode('utf-8', errors='replace')
            patched, _ = patch_cloudgame_js(body_str)
            headers = [
                h for h in raw_headers
                if str(h.get('name', '')).lower() not in _STRIP_HEADERS
            ]
            headers.append({'name': 'content-type', 'value': 'application/javascript; charset=utf-8'})
            cdp.call(
                'Fetch.fulfillRequest',
                {
                    'requestId': req_id,
                    'responseCode': status_code,
                    'responseHeaders': headers,
                    'body': base64.b64encode(patched.encode('utf-8')).decode('ascii'),
                },
                timeout=15.0,
            )
        except Exception:
            try:
                cdp.call('Fetch.continueResponse', {'requestId': req_id}, timeout=5.0)
            except Exception:
                pass

    def _eval(self, js: str, timeout: float = 8.0):
        cdp = self._cdp
        if cdp is None or not cdp.is_connected:
            raise RuntimeError('Login browser is not connected')
        return cdp.evaluate(js, timeout=timeout)

    def poll_login(self, auto_open_dialog: bool = False) -> dict:
        """
        Inspect live page state. If authenticated on the lobby, persist non-secret summary
        metadata to `session_meta.json` and close the login browser cleanly so credentials flush.
        """
        with self._lock:
            if self._state in ('closed', 'logged_in', 'error'):
                return self.snapshot_locked()
            if self._browser is None or not self._browser.is_alive() or self._cdp is None or not self._cdp.is_connected:
                self._state = 'closed'
                self._message = 'Browser closed'
                self._close_locked()
                return self.snapshot_locked()

            try:
                self._eval(APC_RUNTIME_JS, timeout=5.0)
                st = self._eval('window.__apcBridge.status()', timeout=5.0)
            except Exception as e:
                self._message = f'Waiting for page: {e}'
                return self.snapshot_locked()

            if not isinstance(st, dict):
                return self.snapshot_locked()

            body = st.get('bodyText', '')
            has_token = bool(st.get('hasToken'))
            uid = str(st.get('uid') or '')
            terminated_401 = st.get('sessionTerminateCode') == 401
            lobby_ready = any(
                lbl in body for lbl in ('云试玩', '秒玩', '开始云游戏', '开始游戏', '启动游戏', '立即畅玩', '进入游戏')
            ) or bool(st.get('hasVideo'))

            if self.provider == 'custom' and lobby_ready and not terminated_401:
                meta = {
                    'logged_in': True,
                    'provider': 'custom',
                    'uid_masked': mask_uid(uid) if uid else 'custom',
                    'unlimited_card': False,
                    'unlimited_days': 0.0,
                    'free_minutes': 0,
                    'paid_minutes': 0,
                    'browser_path': self.browser_path,
                }
                write_session_meta(self.config_name, meta)
                self._meta = meta
                self._state = 'logged_in'
                self._message = f'Logged in ({meta["uid_masked"]})'
                time.sleep(1.0)
                self._close_locked()
                return self.snapshot_locked()

            if has_token and uid and not terminated_401 and lobby_ready:
                card = st.get('unlimitedCard') or {}
                t_info = st.get('time') or {}
                rem_ms = card.get('unlimitedCardRemainingMillis') or card.get('remainingMillis') or 0
                try:
                    unlimited_days = round(float(rem_ms) / 86400000.0, 1) if rem_ms else 0.0
                except (TypeError, ValueError):
                    unlimited_days = 0.0
                meta = {
                    'logged_in': True,
                    'provider': self.provider,
                    'uid_masked': mask_uid(uid),
                    'unlimited_card': bool(card.get('unlimitedCardEffective') or card.get('effective')),
                    'unlimited_days': unlimited_days,
                    'free_minutes': int(
                        t_info.get('freeTime') or t_info.get('freeMinutesBalance') or t_info.get('freeMinutes') or 0
                    ),
                    'paid_minutes': int(
                        t_info.get('paidTime') or t_info.get('paidMinutesBalance') or t_info.get('paidMinutes') or 0
                    ),
                    'browser_path': self.browser_path,
                }
                write_session_meta(self.config_name, meta)
                self._meta = meta
                self._state = 'logged_in'
                self._message = f'Logged in ({meta["uid_masked"]})'
                logger.info(f'CloudLogin succeeded for config "{self.config_name}": {meta["uid_masked"]}')
                # Brief pause so Chromium flushes cookies/localStorage to user-data-dir before exit
                time.sleep(1.0)
                self._close_locked()
                return self.snapshot_locked()

            if auto_open_dialog and not has_token:
                # Accept first-time privacy/user agreement gate if present and open the phone/SMS modal
                try:
                    self._ensure_login_dialog_ready_locked(wait_for_inputs=False)
                except Exception:
                    pass

            if terminated_401:
                self._message = 'Session expired, please log in again'
            elif has_token:
                self._message = 'Verifying account session...'
            else:
                self._message = 'Please complete login in the view below'
            return self.snapshot_locked()

    def capture_jpeg(self, quality: int = 80) -> bytes | None:
        if self.launch:
            return None
        with self._lock:
            cdp = self._cdp
            if cdp is None or not cdp.is_connected or self._state != 'ready':
                return None
            try:
                res = cdp.call(
                    'Page.captureScreenshot',
                    {'format': 'jpeg', 'quality': int(max(30, min(95, quality)))},
                    timeout=6.0,
                )
                data = res.get('data')
                return base64.b64decode(data) if data else None
            except Exception as e:
                logger.warning(f'CloudLogin capture_jpeg transient error: {type(e).__name__}: {e}')
                return None

    def send_mouse(self, event_type: str, x: float, y: float, button: str = 'left', click_count: int = 1) -> None:
        allowed = {'mousePressed', 'mouseMoved', 'mouseReleased'}
        if event_type not in allowed:
            return
        with self._lock:
            cdp = self._cdp
            if cdp is None or not cdp.is_connected:
                return
            cx = max(0.0, min(float(LOGIN_VIEWPORT[0] - 1), float(x)))
            cy = max(0.0, min(float(LOGIN_VIEWPORT[1] - 1), float(y)))
            buttons = 1 if event_type == 'mousePressed' or (event_type == 'mouseMoved' and button == 'left_held') else 0
            btn = 'left' if button in ('left', 'left_held') else button
            cdp.call(
                'Input.dispatchMouseEvent',
                {
                    'type': event_type,
                    'x': cx,
                    'y': cy,
                    'button': btn if event_type != 'mouseMoved' else 'none',
                    'buttons': buttons,
                    'clickCount': click_count if event_type != 'mouseMoved' else 0,
                },
                timeout=5.0,
            )

    def send_text(self, text: str) -> None:
        with self._lock:
            cdp = self._cdp
            if cdp is None or not cdp.is_connected or not text:
                return
            cdp.call('Input.insertText', {'text': str(text)}, timeout=5.0)

    def send_key(self, key: str) -> None:
        key_map = {
            'Backspace': ('Backspace', 8),
            'Enter': ('Enter', 13),
            'Tab': ('Tab', 9),
            'Escape': ('Escape', 27),
        }
        spec = key_map.get(key)
        if spec is None:
            return
        name, vk = spec
        with self._lock:
            cdp = self._cdp
            if cdp is None or not cdp.is_connected:
                return
            for kind in ('rawKeyDown', 'keyUp'):
                cdp.call(
                    'Input.dispatchKeyEvent',
                    {
                        'type': kind,
                        'key': name,
                        'code': name,
                        'windowsVirtualKeyCode': vk,
                        'nativeVirtualKeyCode': vk,
                    },
                    timeout=5.0,
                )

    def _cdp_click_point_locked(self, x: float, y: float) -> None:
        cdp = self._cdp
        if cdp is None or not cdp.is_connected:
            return
        cx = max(0.0, min(float(LOGIN_VIEWPORT[0] - 1), float(x)))
        cy = max(0.0, min(float(LOGIN_VIEWPORT[1] - 1), float(y)))
        for kind, btns in (('mousePressed', 1), ('mouseReleased', 0)):
            cdp.call(
                'Input.dispatchMouseEvent',
                {
                    'type': kind,
                    'x': cx,
                    'y': cy,
                    'button': 'left',
                    'buttons': btns,
                    'clickCount': 1,
                },
                timeout=5.0,
            )

    def _ensure_login_dialog_ready_locked(self, wait_for_inputs: bool = True) -> dict:
        """
        Ensure the Manjuu Cloud Game phone/SMS login dialog is open and ready:
        1. If the first-time user/privacy agreement gate (`我已仔细阅读并同意...` + `同意`) is shown,
           tick its checkbox and click the leaf `同意` button.
        2. If no visible text/tel `<input>` is mounted yet, click the leaf `登录` / `开始游戏` button.
        3. When `wait_for_inputs=True`, poll briefly until the phone/code inputs finish mounting.
        """
        step_js = """(() => {
            const hasTextInputs = () => Array.from(document.querySelectorAll('input')).some(
                e => e.type !== 'checkbox' && e.type !== 'hidden' && e.getBoundingClientRect().width > 50
            );
            if (hasTextInputs()) return { ready: true, action: 'already_open' };

            const bodyText = document.body ? (document.body.innerText || '') : '';
            if (bodyText.includes('仔细阅读并同意') || (bodyText.includes('拒绝') && bodyText.includes('同意'))) {
                for (const cb of document.querySelectorAll('input[type="checkbox"]')) {
                    if (!cb.checked) cb.click();
                }
                const agreeCandidates = Array.from(document.querySelectorAll('button, [role="button"], span, div'))
                    .filter(el => {
                        const t = (el.innerText || '').trim();
                        const r = el.getBoundingClientRect();
                        return t === '同意' && r.width >= 20 && r.width <= 260 && r.height >= 16 && r.height <= 80;
                    })
                    .sort((a, b) => (a.children.length - b.children.length) ||
                        (a.getBoundingClientRect().width * a.getBoundingClientRect().height -
                         b.getBoundingClientRect().width * b.getBoundingClientRect().height));
                if (agreeCandidates.length > 0) {
                    agreeCandidates[0].click();
                    return { ready: false, action: 'accepted_agreement' };
                }
            }

            const loginCandidates = Array.from(document.querySelectorAll('button, [role="button"], span, div'))
                .filter(el => {
                    const t = (el.innerText || '').trim();
                    const r = el.getBoundingClientRect();
                    return (t === '登录' || t === '立即登录' || t === '请登录' || t === '开始游戏')
                        && r.width >= 20 && r.width <= 320 && r.height >= 16 && r.height <= 90;
                })
                .sort((a, b) => (a.children.length - b.children.length) ||
                    (a.getBoundingClientRect().width * a.getBoundingClientRect().height -
                     b.getBoundingClientRect().width * b.getBoundingClientRect().height));
            if (loginCandidates.length > 0) {
                loginCandidates[0].click();
                return { ready: false, action: 'clicked_login' };
            }
            return { ready: false, action: 'waiting' };
        })()"""
        max_rounds = 10 if wait_for_inputs else 2
        last_res = {'ready': False}
        for _ in range(max_rounds):
            res = self._eval(step_js, timeout=4.0)
            if isinstance(res, dict):
                last_res = res
                if res.get('ready'):
                    return res
            if not wait_for_inputs:
                break
            time.sleep(0.2)
        return last_res

    def _fill_input_and_click_button_locked(
        self,
        input_selector_js: str,
        value: str,
        button_regex_src: str,
        max_btn_width: int = 360,
    ) -> dict:
        """
        Fill a React/Vue controlled `<input>` natively via CDP focus + clear + `Input.insertText`,
        allow React a render tick to enable the submit/send button, and click the smallest/leafmost
        matching button (never an outer `_formFieldGap` form-row wrapper).
        """
        self._ensure_login_dialog_ready_locked(wait_for_inputs=True)
        prep_js = f"""(() => {{
            for (const cb of document.querySelectorAll('input[type="checkbox"]')) {{
                if (!cb.checked) cb.click();
            }}
            const el = ({input_selector_js})();
            if (!el) return {{ ok: false, reason: 'input_not_found' }};
            const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
            el.focus();
            if (setter) setter.call(el, '');
            else el.value = '';
            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            const r = el.getBoundingClientRect();
            return {{ ok: true, x: r.left + r.width / 2, y: r.top + r.height / 2 }};
        }})()"""
        prep = self._eval(prep_js, timeout=5.0)
        if not isinstance(prep, dict) or not prep.get('ok'):
            return prep if isinstance(prep, dict) else {'ok': False, 'reason': 'input_not_found'}

        self._cdp_click_point_locked(float(prep['x']), float(prep['y']))
        # Clear any residual text via Ctrl+A + Backspace, then insertText for genuine React InputEvent
        self._eval(
            f"""(() => {{
                const el = ({input_selector_js})();
                if (el && el.select) el.select();
            }})()""",
            timeout=3.0,
        )
        if self._cdp is not None and self._cdp.is_connected:
            self._cdp.call('Input.insertText', {'text': str(value)}, timeout=5.0)
        self._eval(
            f"""(() => {{
                const el = ({input_selector_js})();
                if (!el) return;
                if (el.value !== {json.dumps(str(value))}) {{
                    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
                    if (setter) setter.call(el, {json.dumps(str(value))});
                    else el.value = {json.dumps(str(value))};
                    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                }}
                el.dispatchEvent(new Event('change', {{ bubbles: true }}));
            }})()""",
            timeout=3.0,
        )
        # Allow React/Preact state update to remove `_sendBtnInactive` before clicking the button
        time.sleep(0.25)

        btn_js = f"""(() => {{
            const re = new RegExp({json.dumps(button_regex_src)});
            const cands = Array.from(document.querySelectorAll('button, [role="button"], a, span, div'))
                .filter(el => {{
                    if (el.querySelector('input')) return false;
                    const txt = (el.innerText || '').trim();
                    if (!re.test(txt) || txt.length > 12) return false;
                    const r = el.getBoundingClientRect();
                    return r.width >= 24 && r.width <= {int(max_btn_width)} && r.height >= 16 && r.height <= 90;
                }})
                .sort((a, b) => (a.children.length - b.children.length) ||
                    (a.getBoundingClientRect().width * a.getBoundingClientRect().height -
                     b.getBoundingClientRect().width * b.getBoundingClientRect().height));
            if (cands.length === 0) return {{ ok: false, reason: 'button_not_found' }};
            const target = cands[0];
            const r = target.getBoundingClientRect();
            target.click();
            return {{
                ok: true,
                clicked: (target.innerText || '').trim(),
                cls: target.className || '',
                x: r.left + r.width / 2,
                y: r.top + r.height / 2,
            }};
        }})()"""
        btn = self._eval(btn_js, timeout=5.0)
        if isinstance(btn, dict) and btn.get('ok') and 'x' in btn and 'y' in btn:
            # If `.click()` didn't already trigger navigation/countdown, ensure pointer event fires too
            if '_inactive_' in str(btn.get('cls', '')):
                self._cdp_click_point_locked(float(btn['x']), float(btn['y']))
        return btn if isinstance(btn, dict) else {'ok': False, 'reason': 'button_not_found'}

    def fill_phone_and_send_sms(self, phone: str) -> dict:
        digits = ''.join(ch for ch in str(phone or '') if ch.isdigit())
        if len(digits) < 7:
            raise ValueError('Please enter a valid phone number')
        phone_finder = """() => {
            for (const el of document.querySelectorAll('input')) {
                const ph = (el.placeholder || '') + ' ' + (el.name || '') + ' ' + (el.type || '');
                if (/手机|phone|tel/i.test(ph) && el.getBoundingClientRect().width > 50) return el;
            }
            const visible = Array.from(document.querySelectorAll('input')).filter(
                e => e.type !== 'checkbox' && e.type !== 'hidden' && e.getBoundingClientRect().width > 50
            );
            return visible[0] || null;
        }"""
        with self._lock:
            res = self._fill_input_and_click_button_locked(
                input_selector_js=phone_finder,
                value=digits,
                button_regex_src=r'^(获取验证码|发送验证码|重新获取)$',
                max_btn_width=240,
            )
            if isinstance(res, dict) and res.get('ok'):
                self._message = 'SMS code requested (if a verification slider appears, complete it in the view)'
            else:
                self._message = f'Could not trigger SMS automatically ({res}); you can click directly in the view'
            return {'result': res, 'session': self.snapshot_locked()}

    def submit_sms_code(self, code: str) -> dict:
        digits = ''.join(ch for ch in str(code or '') if ch.isdigit())
        if len(digits) < 4:
            raise ValueError('Please enter the SMS verification code')
        code_finder = """() => {
            for (const el of document.querySelectorAll('input')) {
                const ph = (el.placeholder || '') + ' ' + (el.name || '');
                if (/验证码|code|sms/i.test(ph) && el.getBoundingClientRect().width > 50) return el;
            }
            const visible = Array.from(document.querySelectorAll('input')).filter(
                e => e.type !== 'checkbox' && e.type !== 'hidden' && e.getBoundingClientRect().width > 50
            );
            return visible[1] || visible[0] || null;
        }"""
        with self._lock:
            res = self._fill_input_and_click_button_locked(
                input_selector_js=code_finder,
                value=digits,
                button_regex_src=r'^(登\s*录|立即登录|进入游戏|确认登录)$',
                max_btn_width=400,
            )

        # Wait briefly and poll login state
        for _ in range(6):
            time.sleep(0.8)
            snap = self.poll_login(auto_open_dialog=False)
            if snap['state'] == 'logged_in':
                return {'result': res, 'session': snap}
        return {'result': res, 'session': self.snapshot()}

    def snapshot_locked(self) -> dict:
        return {
            'config_name': self.config_name,
            'state': self._state,
            'headless': self.headless,
            'message': self._message,
            'launch': self.launch,
            'viewport': {'width': LOGIN_VIEWPORT[0], 'height': LOGIN_VIEWPORT[1]},
            'meta': self._meta,
        }

    def snapshot(self) -> dict:
        with self._lock:
            return self.snapshot_locked()

    def _close_locked(self) -> None:
        cdp = self._cdp
        browser = self._browser
        self._cdp = None
        self._browser = None
        closed_via_cdp = False
        if cdp is not None:
            try:
                if cdp.is_connected:
                    cdp.call('Browser.close', timeout=2.5)
                    closed_via_cdp = True
            except Exception:
                pass
            try:
                cdp.close()
            except Exception:
                pass
        if browser is not None:
            try:
                if closed_via_cdp and browser.proc is not None:
                    try:
                        browser.proc.wait(timeout=2.5)
                    except Exception:
                        pass
                browser.stop(graceful_cdp=not closed_via_cdp)
            except Exception:
                pass

    def close(self) -> dict:
        with self._lock:
            if self._state != 'logged_in':
                self._state = 'closed'
                self._message = 'Closed'
            self._close_locked()
            return self.snapshot_locked()


class CloudLoginManager:
    """Process-wide registry of active interactive cloud login sessions (keyed by config_name)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: dict[str, CloudLoginSession] = {}

    def get_status(
        self,
        config_name: str,
        configured_browser: str = 'auto',
        provider: str = 'official',
        custom_url: str = '',
    ) -> dict:
        meta = read_session_meta(config_name)
        browsers = candidate_browsers()
        with self._lock:
            sess = self._sessions.get(config_name)
        if getattr(sess, 'launch', ''):
            # snapshot() would wait until the browser is there
            session_info = sess.snapshot_locked()
        else:
            session_info = sess.poll_login(auto_open_dialog=sess.headless) if sess and sess.is_active else (
                sess.snapshot() if sess else None
            )
        # Re-read meta if poll_login just updated it
        meta = read_session_meta(config_name)
        try:
            prov, target_url = resolve_cloudgame_url(provider, custom_url)
        except ValueError:
            prov, target_url = str(provider or 'official'), str(custom_url or CLOUDGAME_URL)
        return {
            'config_name': config_name,
            'provider': prov,
            'target_url': target_url,
            'meta': meta,
            'browsers': browsers,
            'configured_browser': configured_browser,
            'profile_dir': cloud_profile_dir(config_name),
            'session': session_info,
        }

    def start_login(
        self,
        config_name: str,
        headless: bool = True,
        configured_browser: str = 'auto',
        provider: str = 'official',
        custom_url: str = '',
    ) -> dict:
        with self._lock:
            old = self._sessions.pop(config_name, None)
        if old is not None:
            old.close()
        if str(provider or 'official').strip().lower() == 'bilibili':
            from module.device.bili_cloud import BiliCloudLoginSession
            sess = BiliCloudLoginSession(config_name=config_name, headless=headless)
            with self._lock:
                self._sessions[config_name] = sess
            return sess.start()
        candidates = resolve_browser_candidates(configured_browser)
        last_err: Exception | None = None
        for idx, browser_path in enumerate(candidates):
            sess = CloudLoginSession(
                config_name=config_name,
                browser_path=browser_path,
                headless=headless,
                provider=provider,
                custom_url=custom_url,
            )
            with self._lock:
                self._sessions[config_name] = sess
            try:
                return sess.start()
            except Exception as e:
                last_err = e
                logger.warning(f'CloudLogin browser launch failed ({browser_path}): {type(e).__name__}: {e}')
                if idx + 1 < len(candidates):
                    logger.info(f'Retrying CloudLogin with fallback browser: {candidates[idx + 1]}')
                    continue
                raise
        raise last_err if last_err is not None else RuntimeError('Failed to launch CloudLogin browser')

    def get_session(self, config_name: str) -> CloudLoginSession | None:
        with self._lock:
            return self._sessions.get(config_name)

    def stop_login(self, config_name: str) -> dict:
        with self._lock:
            sess = self._sessions.pop(config_name, None)
        if sess is not None:
            return sess.close()
        return {'config_name': config_name, 'state': 'closed', 'message': 'No active session'}

    def verify_saved_session(
        self,
        config_name: str,
        configured_browser: str = 'auto',
        provider: str = 'official',
        custom_url: str = '',
    ) -> dict:
        """
        Verify persisted credentials against the live cloud lobby in headless Chromium and refresh
        `session_meta.json` (account status, 畅玩卡 days, remaining minutes).
        """
        # Always close any active in-app / window login session on this config first
        self.stop_login(config_name)
        if str(provider or 'official').strip().lower() == 'bilibili':
            from module.device.bili_cloud import verify_bili_saved_session
            verify_bili_saved_session(config_name)
            return self.get_status(config_name, configured_browser, provider=provider, custom_url=custom_url)
        candidates = resolve_browser_candidates(configured_browser)
        last_err: Exception | None = None
        for idx, browser_path in enumerate(candidates):
            sess = CloudLoginSession(
                config_name=config_name,
                browser_path=browser_path,
                headless=True,
                provider=provider,
                custom_url=custom_url,
            )
            try:
                try:
                    sess.start()
                except Exception as e:
                    last_err = e
                    logger.warning(f'CloudVerify browser launch failed ({browser_path}): {type(e).__name__}: {e}')
                    if idx + 1 < len(candidates):
                        logger.info(f'Retrying CloudVerify with fallback browser: {candidates[idx + 1]}')
                        continue
                    raise
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    snap = sess.poll_login(auto_open_dialog=False)
                    if snap['state'] == 'logged_in':
                        return self.get_status(
                            config_name, configured_browser, provider=provider, custom_url=custom_url
                        )
                    time.sleep(0.8)
                # Not logged in or expired -> update meta
                write_session_meta(
                    config_name, {'logged_in': False, 'provider': provider, 'browser_path': browser_path}
                )
                return self.get_status(config_name, configured_browser, provider=provider, custom_url=custom_url)
            finally:
                sess.close()
        raise last_err if last_err is not None else RuntimeError('Failed to verify CloudLogin session')

    def logout(
        self,
        config_name: str,
        configured_browser: str = 'auto',
        provider: str = 'official',
        custom_url: str = '',
    ) -> dict:
        self.stop_login(config_name)
        clear_session_profile(config_name)
        return self.get_status(config_name, configured_browser, provider=provider, custom_url=custom_url)


CLOUD_LOGIN_MANAGER = CloudLoginManager()
