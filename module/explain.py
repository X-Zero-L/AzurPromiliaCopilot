"""
What a stop or a pause means to the player: a title, the likely cause and the next step, in Chinese, English and
Japanese. Used by the log, the push messages and the daily report.

    explain('no_device').title('zh-CN')     # 没找到模拟器
    explain(error).step('en-US')            # an exception, or the reason of a PauseEntry

Every reason has an entry: NeedPlayerError.key, module.pause.REASONS and the ends of the scheduler below. A reason
without one gets the general text (tests/test_explain.py names it).
"""
from dataclasses import dataclass, replace
from typing import Tuple

from module.exception import NeedPlayerError, RequestHumanTakeover
from module.pause import reason_of
from module.update import newer_version

# The order of the texts below
LANGS = ('zh-CN', 'en-US', 'ja-JP')
# A stop the player gets no closer reason for
GENERAL = 'exception'
FEEDBACK = ('还会发生的话，在「实用工具 → 生成反馈包」里打包日志，发到 GitHub issue',
            'If it happens again, pack the logs with Tools > Feedback Pack and post them in a GitHub issue',
            'また起きる場合は、「ツール → フィードバックパック生成」でログをまとめ、GitHub issue に送ってください')
# At a start APC stops with what is wrong with the emulator, later on it tries again: true for both
AGAIN = ('APC 已经停了的话，再启动一次', 'If APC stopped, start it again',
         'APC が停止している場合は、もう一度起動してください')


@dataclass(frozen=True)
class Explanation:
    key: str
    titles: Tuple[str, str, str]
    causes: Tuple[str, str, str]
    steps: Tuple[str, str, str]

    @staticmethod
    def _text(texts, lang):
        return texts[LANGS.index(lang) if lang in LANGS else 0]

    def title(self, lang=LANGS[0]):
        return self._text(self.titles, lang)

    def cause(self, lang=LANGS[0]):
        return self._text(self.causes, lang)

    def step(self, lang=LANGS[0]):
        return self._text(self.steps, lang)


def _table(rows):
    return {key: Explanation(key, *texts) for key, texts in rows.items()}


EXPLAIN = _table({
    # The device
    'no_device': (
        ('没找到模拟器', 'No emulator found', 'エミュレーターが見つかりません'),
        ('模拟器没有启动，或者没有打开 ADB', 'The emulator is not running, or its ADB is off',
         'エミュレーターが起動していないか、ADB がオフになっています'),
        ('启动模拟器后再点启动；还是找不到就在「APC 设置 → 模拟器设置」填写地址，例如 127.0.0.1:16384',
         'Start the emulator, then start APC again; if it is still not found, enter its address under APC Settings > '
         'Emulator Settings, e.g. 127.0.0.1:16384',
         'エミュレーターを起動してから APC を起動してください。それでも見つからない場合は、'
         '「APC 設定 → エミュレーター設定」にアドレスを入力してください（例：127.0.0.1:16384）'),
    ),
    'several_devices': (
        ('找到多个模拟器', 'Several emulators found', 'エミュレーターが複数見つかりました'),
        ('同时开着几个模拟器，APC 不知道用哪一个',
         'More than one emulator is running and APC does not know which to use',
         '複数のエミュレーターが起動していて、どれを使えばよいか判断できません'),
        ('关掉多余的模拟器，或者在「APC 设置 → 模拟器设置」填写要用的那个的地址',
         'Close the others, or enter the address of the right one under APC Settings > Emulator Settings',
         '使わないエミュレーターを閉じるか、「APC 設定 → エミュレーター設定」に使うもののアドレスを入力してください'),
    ),
    'bad_serial': (
        ('模拟器地址写法不对', 'The emulator address is not valid', 'エミュレーターのアドレスの形式が違います'),
        ('地址要写成「IP:端口」', 'The address has to be host:port', 'アドレスは「IP:ポート」の形で書く必要があります'),
        ('在「APC 设置 → 模拟器设置」改成 auto，或者改成 127.0.0.1:16384 这样的写法',
         'Set it to auto under APC Settings > Emulator Settings, or to something like 127.0.0.1:16384',
         '「APC 設定 → エミュレーター設定」で auto にするか、127.0.0.1:16384 のような形に直してください'),
    ),
    'adb_rejected': (
        ('设备拒绝了 ADB 连接', 'The device refused the ADB connection', '端末が ADB 接続を拒否しました'),
        ('设备上还没有允许这台电脑调试', 'USB debugging of this computer was not allowed on the device',
         'このパソコンからのデバッグが端末で許可されていません'),
        ('看设备屏幕，在「允许 USB 调试」弹窗里点允许，然后重新启动 APC',
         'Allow USB debugging in the dialog on the device, then start APC again',
         '端末の画面で「USB デバッグを許可」を選んでから、APC をもう一度起動してください'),
    ),
    'device_not_running': (
        ('模拟器没有回应', 'The emulator does not answer', 'エミュレーターが応答しません'),
        ('模拟器关掉了、卡住了，或者 ADB 断开了', 'It was closed, it hangs, or ADB lost the connection',
         'エミュレーターが閉じられた、固まった、または ADB の接続が切れました'),
        ('看一眼模拟器，卡住就重启它；APC 会自己再试',
         'Have a look at the emulator and restart it if it hangs; APC tries again',
         'エミュレーターを確認し、固まっていたら再起動してください。APC は自動で再試行します'),
    ),
    'device_no_answer': (
        ('连不上设备', 'The device does not answer', '端末に接続できません'),
        ('设置里的地址没有回应：模拟器没有启动、ADB 没有打开，或者地址不对',
         'Nothing answers at the address in the settings: the emulator is not running, its ADB is off, or the address '
         'is wrong',
         '設定のアドレスから応答がありません。エミュレーターが起動していない、ADB がオフ、'
         'またはアドレスが間違っています'),
        ('打开模拟器（手机要先连好 ADB），在「APC 设置 → 模拟器设置」核对地址，然后重新启动 APC',
         'Start the emulator (on a phone turn on ADB first), check the address under APC Settings > Emulator Settings, '
         'then start APC again',
         'エミュレーターを起動し（スマホの場合は先に ADB で接続し）、「APC 設定 → エミュレーター設定」'
         'のアドレスを確認してから、APC をもう一度起動してください'),
    ),
    # An emulator APC opens by itself, module/device/emulator.py
    'emulator_unknown': (
        ('没找到可以打开的模拟器', 'No emulator to open was found', '起動できるエミュレーターが見つかりません'),
        ('这台电脑上没找到 APC 能打开的模拟器，或者没有一个对得上设置里的地址',
         'APC found no emulator it can open on this computer, or none fits the address in the settings',
         'APC が起動できるエミュレーターがこのパソコンに見つからないか、設定のアドレスに合うものがありません'),
        ('自己把模拟器打开就行。想让 APC 来开，就在「APC 设置 → 模拟器设置」填写「模拟器装在哪里」，'
         '多开的再填「多开时打开哪一个」。' + AGAIN[0],
         'Open the emulator yourself. To have APC open it, enter "Folder of the Emulator" under APC Settings > '
         'Emulator Settings, and with several instances "Instance to Open". ' + AGAIN[1],
         'ご自身でエミュレーターを起動してください。APC に起動させたい場合は、「APC 設定 → エミュレーター設定」'
         'の「エミュレーターのフォルダー」を入力し、複数のインスタンスがあるときは「起動するインスタンス」'
         'も入力してください。' + AGAIN[2]),
    ),
    'several_emulators': (
        ('装了好几个模拟器，请选一个', 'Several emulators, choose one',
         'エミュレーターが複数あります。1つ選んでください'),
        ('对得上设置的模拟器不止一个，APC 不会乱开', 'More than one emulator fits the settings, APC does not guess',
         '設定に合うエミュレーターが複数あるため、APC は勝手に選びません'),
        ('在「APC 设置 → 模拟器设置」选「打开哪种模拟器」，多开的再填「多开时打开哪一个」；'
         '找到了哪些写在日志里。' + AGAIN[0],
         'Choose "Emulator to Open" under APC Settings > Emulator Settings, and with several instances "Instance to '
         'Open"; the log lists the ones that were found. ' + AGAIN[1],
         '「APC 設定 → エミュレーター設定」の「起動するエミュレーターの種類」を選び、'
         '複数のインスタンスがあるときは「起動するインスタンス」も入力してください。見つかったものはログにあります。'
         + AGAIN[2]),
    ),
    'emulator_fails': (
        ('模拟器打不开', 'The emulator does not come up', 'エミュレーターが起動しません'),
        ('APC 打开了模拟器，但它一直没有启动好，或者它的命令行工具没有回应',
         'APC opened the emulator but it did not come up, or its command line tool gives no answer',
         'APC がエミュレーターを起動しましたが、起動が終わらないか、コマンドラインツールが応答しません'),
        ('自己打开一次模拟器，看它报什么错：虚拟化没开、磁盘满了、要更新都很常见。只是启动慢的话，'
         '在「APC 设置 → 模拟器设置」调大「最多等几分钟」。' + AGAIN[0],
         'Open the emulator yourself and see what it says: virtualization off, a full disk or an update are common. If '
         'it is only slow, raise "Longest Wait" under APC Settings > Emulator Settings. ' + AGAIN[1],
         'ご自身で一度エミュレーターを起動し、表示されるエラーを確認してください。仮想化がオフ、ディスクの空き不足、'
         '更新待ちがよくある原因です。起動が遅いだけの場合は、「APC 設定 → エミュレーター設定」の「待ち時間の上限（分）'
         '」を大きくしてください。' + AGAIN[2]),
    ),
    'emulator_admin': (
        ('模拟器要用管理员身份打开', 'The emulator needs administrator rights',
         'エミュレーターの起動に管理者権限が必要です'),
        ('模拟器是以管理员身份运行的，APC 没有这个权限，打不开它，也看不出开着的是哪一个',
         'The emulator runs as administrator, APC has no such rights: it can not open it, nor see which one is open',
         'エミュレーターが管理者として実行されています。APC にはその権限がないため、起動できず、'
         'どれが開いているかも分かりません'),
        ('用管理员身份运行 APC，或者取消模拟器的「以管理员身份运行」；也可以自己先打开模拟器。' + AGAIN[0],
         'Run APC as administrator, or turn that off for the emulator; or open the emulator yourself. ' + AGAIN[1],
         'APC を管理者として実行するか、エミュレーターの「管理者として実行」をオフにしてください。'
         '先にご自身でエミュレーターを起動しても構いません。' + AGAIN[2]),
    ),
    'emulator_no_adb': (
        ('模拟器开着，但 ADB 连不上', 'The emulator is open, its ADB is not',
         'エミュレーターは起動中ですが、ADB に接続できません'),
        ('模拟器里的 ADB 调试没有打开，设置里的地址不对，或者模拟器卡住了',
         'ADB is off in the settings of the emulator, the address in the settings is wrong, or the emulator hangs',
         'エミュレーターの ADB デバッグがオフ、設定のアドレスが違う、またはエミュレーターが固まっています'),
        ('在模拟器的设置里打开 ADB 调试（雷电和蓝叠默认是关的），核对「APC 设置 → 模拟器设置」里的地址；'
         '都没问题就重启一次模拟器。' + AGAIN[0],
         'Turn on ADB debugging in the settings of the emulator (off by default in LDPlayer and BlueStacks) and check '
         'the address under APC Settings > Emulator Settings; if both are right, restart the emulator. ' + AGAIN[1],
         'エミュレーターの設定で ADB デバッグをオンにし（LDPlayer と BlueStacks は初期設定でオフです）、'
         '「APC 設定 → エミュレーター設定」のアドレスを確認してください。どちらも問題なければ、'
         'エミュレーターを再起動してください。' + AGAIN[2]),
    ),
    'emulator_hung': (
        ('模拟器卡住了，请重启它', 'The emulator hangs, please restart it',
         'エミュレーターが固まっています。再起動してください'),
        ('它开着但没有回应。它是你自己打开的，APC 不去关它；或者 APC 关了，但没关掉',
         'It is open but does not answer. You opened it, so APC does not close it; or APC tried and could not',
         '起動していますが応答がありません。ご自身で開いたものなので APC は閉じません。または、'
         'APC が閉じようとして失敗しました'),
        ('重启这个模拟器。以后想让 APC 来做，就在「APC 设置 → 模拟器设置」'
         '打开「我自己打开的模拟器卡住了也重启」。' + AGAIN[0],
         'Restart this emulator. To have APC do it, turn on "Also Restart an Emulator I Opened" under APC Settings > '
         'Emulator Settings. ' + AGAIN[1],
         'このエミュレーターを再起動してください。今後 APC に任せたい場合は、「APC 設定 → エミュレーター設定」'
         'の「自分で開いたエミュレーターも再起動」をオンにしてください。' + AGAIN[2]),
    ),
    'resolution': (
        ('分辨率不对', 'Wrong resolution', '解像度が違います'),
        ('APC 只认识 1280×720 的画面', 'APC only knows a screen of 1280x720',
         'APC が対応しているのは 1280×720 の画面だけです'),
        ('在模拟器设置里把分辨率改成 1280×720（横屏），重启模拟器后再启动 APC',
         'Set the emulator to 1280x720 (landscape), restart it, then start APC again',
         'エミュレーターの設定で解像度を 1280×720（横向き）にし、エミュレーターを再起動してから APC を起動してく'
         'ださい'),
    ),
    'no_touch': (
        ('没法点击设备', 'The device can not be touched', '端末をタップできません'),
        ('触控程序 MaaTouch 在这台设备上启动不了', 'The touch helper MaaTouch does not start on this device',
         'タップ用のプログラム MaaTouch がこの端末で起動しません'),
        ('重启模拟器再试；还不行就换一个模拟器版本，或者反馈你的模拟器型号',
         'Restart the emulator; if that does not help, try another version of it, or report which one you use',
         'エミュレーターを再起動してください。それでも直らない場合は、エミュレーターの別のバージョンを試すか、'
         'お使いの機種を報告してください'),
    ),
    # The client
    'no_client': (
        ('没找到游戏', 'The game is not installed', 'ゲームが見つかりません'),
        ('这台设备上没有安装蓝色星原，或者装的渠道 APC 不认识',
         'Azur Promilia is not on this device, or it is a client APC does not know',
         'この端末に『アズールプロミリア』がインストールされていないか、APC の知らないクライアントです'),
        ('安装游戏后再启动；渠道服在「APC 设置 → 游戏设置」把包名选成自定义，再填写包名',
         'Install the game; for another client choose Custom as package name under APC Settings > Game Settings and '
         'enter it',
         'ゲームをインストールしてから起動してください。ほかのクライアントの場合は、「APC 設定 → ゲーム設定」'
         'でパッケージ名を「カスタムパッケージ名」にして入力してください'),
    ),
    'several_clients': (
        ('装了多个渠道的游戏', 'Several game clients are installed', '複数のゲームクライアントがあります'),
        ('官服、B 服等装在同一台设备上，APC 不知道用哪一个',
         'Clients of several channels are on this device and APC does not know which to use',
         '複数のサーバーのクライアントが同じ端末にあり、どれを使えばよいか判断できません'),
        ('在「APC 设置 → 游戏设置」选择要用的渠道', 'Choose the client under APC Settings > Game Settings',
         '「APC 設定 → ゲーム設定」で使うクライアントを選んでください'),
    ),
    'no_custom_package': (
        ('没有填写自定义包名', 'The custom package name is empty', 'カスタムパッケージ名が空欄です'),
        ('包名选了自定义，但没有填写', 'The package name is set to Custom, but none was entered',
         'パッケージ名がカスタムになっていますが、入力されていません'),
        ('在「APC 设置 → 游戏设置」填写包名，或者改回自动',
         'Enter it under APC Settings > Game Settings, or go back to auto',
         '「APC 設定 → ゲーム設定」でパッケージ名を入力するか、自動検出に戻してください'),
    ),
    'game_not_running': (
        ('游戏没有在运行', 'The game is not running', 'ゲームが起動していません'),
        ('游戏闪退、被关掉，或者掉线了', 'It crashed, was closed, or lost the connection',
         'ゲームが落ちた、閉じられた、または接続が切れました'),
        ('不用处理，APC 会重新启动游戏；一直起不来就看一眼设备和网络',
         'Nothing to do, APC starts it again; if it never comes up, check the device and the network',
         '対応は不要です。APC がゲームを起動し直します。いつまでも起動しない場合は、'
         '端末とネットワークを確認してください'),
    ),
    'game_bug': (
        ('游戏出错了', 'The game has an error', 'ゲームでエラーが発生しました'),
        ('游戏客户端自己出了问题', 'The fault is in the game client', 'ゲームクライアント側の問題です'),
        ('不用处理，APC 会重启游戏后再试', 'Nothing to do, APC restarts the game and tries again',
         '対応は不要です。APC がゲームを再起動して、もう一度試します'),
    ),
    'maintenance': (
        ('游戏正在维护', 'The game is under maintenance', 'ゲームはメンテナンス中です'),
        ('服务器维护中，暂时进不去', 'The servers are down for maintenance',
         'サーバーのメンテナンス中のため、ログインできません'),
        ('不用处理，维护结束后 APC 自己继续，并去领维护补偿',
         'Nothing to do, APC goes on after the maintenance and claims the compensation',
         '対応は不要です。メンテナンスが終わると APC が自動で再開し、お詫びの報酬も受け取ります'),
    ),
    'game_update': (
        ('游戏客户端需要更新', 'The game client needs an update', 'ゲームの更新が必要です'),
        ('游戏提示有新版本，重启后仍然进不去', 'The game asks for a new version and a restart does not bring it',
         '新しいバージョンがあると表示され、再起動してもゲームに入れません'),
        ('在设备上把游戏更新到最新版本（应用商店、模拟器游戏中心或官网），APC 会自动再试；云游戏由平台更新，等待即可',
         'Update the game on the device (app store, game center of the emulator or website), APC tries again by '
         'itself. The cloud game is updated by its platform, just wait',
         '端末でゲームを最新版に更新してください（アプリストア、エミュレーターのゲームセンター、または公式サイト）。'
         'APC は自動で再試行します。クラウド版は運営側で更新されるので、お待ちください'),
    ),
    'other_device': (
        ('账号在别的设备上登录了', 'The account is in use on another device', '別の端末でログインされました'),
        ('你在手机或别的设备上打开了游戏，这边下线了。APC 先等着，不会马上登录回来把你挤下线',
         'You opened the game on your phone or another device and this one was logged out. APC waits, it does not '
         'throw you out by logging in at once',
         'スマホなど別の端末でゲームを開いたため、こちらはログアウトされました。APC はすぐには再ログインせず、'
         '待機します'),
        ('放心玩，到时间 APC 自己登录回来，那时别的设备会下线。想让它马上回来，停止后重新启动 APC；等多久、'
         '要不要自己回来在「APC 设置 → 出错处理」里选。如果不是你本人登录的，请尽快改密码',
         'Play on, APC logs in again when the time is up, and the other device is logged out then. Stop and start APC '
         'to have it back at once. How long it waits, and if it comes back at all, is set under APC Settings > Error '
         'Handling. If it was not you, change your password soon',
         'そのまま遊んで構いません。時間になると APC が再ログインし、別の端末はログアウトされます。'
         'すぐに戻したい場合は、APC を停止してから起動し直してください。待ち時間や自動で戻るかどうかは「APC 設定 → エラ'
         'ー処理」で選べます。ご自身のログインでない場合は、早めにパスワードを変更してください'),
    ),
    'other_device_stop': (
        ('账号在别的设备上登录了', 'The account is in use on another device', '別の端末でログインされました'),
        ('你在手机或别的设备上打开了游戏，这边下线了。按你的设置，APC 停下来等你启动',
         'You opened the game on your phone or another device and this one was logged out. By your settings APC '
         'stopped until you start it',
         'スマホなど別の端末でゲームを開いたため、こちらはログアウトされました。設定に従って、APC は停止しました'),
        ('玩完以后启动 APC，它会登录回来，那时别的设备会下线。如果不是你本人登录的，请尽快改密码',
         'Start APC when you are done, it logs in again and the other device is logged out. If it was not you, change '
         'your password soon',
         '遊び終わったら APC を起動してください。再ログインし、別の端末はログアウトされます。'
         'ご自身のログインでない場合は、早めにパスワードを変更してください'),
    ),
    'client_check': (
        ('游戏报告客户端行为异常', 'The game reported the client', 'ゲームがクライアントの異常を報告しました'),
        ('游戏提示检测到客户端行为异常并断开了连接，APC 已停止，没有重启游戏，也不会重试',
         'The game says it detected abnormal behaviour of the client and closed the connection. APC stopped, it did '
         'not restart the game and does not try again',
         'クライアントの異常な動作を検出したと表示され、接続が切られました。APC は停止しました。'
         'ゲームの再起動も再試行もしません'),
        ('先自己打开游戏，看看账号和公告有没有异常，再决定要不要启动 APC；当时的画面在 log/client_check',
         'Open the game yourself first and look at your account and the notices, then decide whether to start APC '
         'again. The screenshot is in log/client_check',
         'まずご自身でゲームを開き、アカウントとお知らせに異常がないか確認してから、APC を起動するか決めてください。'
         'その時の画面は log/client_check にあります'),
    ),
    'account_banned': (
        ('游戏提示账号被封禁', 'The game says the account is banned', 'アカウントが停止されたと表示されました'),
        ('登录时游戏提示账号已被封禁，APC 已停止，不会重试',
         'The game says at the login that the account is banned. APC stopped and does not try again',
         'ログイン時に、アカウントが停止されていると表示されました。APC は停止し、再試行しません'),
        ('自己打开游戏查看封禁时间和理由，有疑问请联系游戏客服',
         'Open the game yourself to see the time and the reason of the ban, and ask the customer service of the game',
         'ご自身でゲームを開いて停止期間と理由を確認し、ご不明な点はゲームのサポートにお問い合わせください'),
    ),
    # Accounts
    'game_login': (
        ('游戏需要你登录', 'The game needs you to log in', 'ゲームへのログインが必要です'),
        ('渠道账号没有登录，或者登录过期了', 'The channel account is not logged in, or the login expired',
         'アカウントにログインしていないか、ログインの有効期限が切れています'),
        ('在设备上手动登录一次游戏，然后重新启动 APC', 'Log in to the game by hand once, then start APC again',
         '端末で一度手動でログインしてから、APC をもう一度起動してください'),
    ),
    'real_name': (
        ('游戏要求实名认证', 'The game asks for real-name verification', 'ゲームが実名認証を求めています'),
        ('渠道弹出了实名认证，只能由你本人完成', 'The channel shows a verification that only you can do',
         '実名認証の画面が表示されています。ご本人にしかできません'),
        ('在设备上完成认证，然后重新启动 APC', 'Finish it on the device, then start APC again',
         '端末で認証を済ませてから、APC をもう一度起動してください'),
    ),
    'system_question': (
        ('系统弹窗挡住了游戏', 'A system window is in front of the game', 'システムの画面がゲームをふさいでいます'),
        ('设备在问权限或安装之类的问题，要由你来选，APC 不替你决定',
         'The device asks for a permission or an installation; that is your choice, APC does not make it',
         '端末が権限やインストールについて確認しています。APC は代わりに選びません'),
        ('在设备上选好，然后重新启动 APC', 'Answer it on the device, then start APC again',
         '端末で選んでから、APC をもう一度起動してください'),
    ),
    'bilibili_login': (
        ('哔哩哔哩没有登录', 'Bilibili is not logged in', 'Bilibili にログインしていません'),
        ('B 站 App 里没有登录账号，打不开云试玩', 'The Bilibili app has no account, the cloud game can not be opened',
         'Bilibili アプリにログインしていないため、クラウド試遊を開けません'),
        ('在设备的哔哩哔哩 App 里登录，然后重新启动 APC',
         'Log in to the Bilibili app on the device, then start APC again',
         '端末の Bilibili アプリでログインしてから、APC をもう一度起動してください'),
    ),
    'no_bilibili': (
        ('没有安装哔哩哔哩 App', 'The Bilibili app is not installed', 'Bilibili アプリがインストールされていません'),
        ('选了 B 站云试玩，但设备上没有哔哩哔哩 App', 'Bilibili cloud is chosen, but the app is not on the device',
         'B站クラウドが選ばれていますが、端末に Bilibili アプリがありません'),
        ('安装哔哩哔哩 App，或者在「APC 设置」改用网页云游戏',
         'Install the app, or switch to the web cloud game under APC Settings',
         'Bilibili アプリをインストールするか、「APC 設定」で Web クラウド版に切り替えてください'),
    ),
    # The cloud game
    'cloud_login': (
        ('云游戏需要重新登录', 'The cloud game needs a new login', 'クラウドゲームに再ログインが必要です'),
        ('云游戏还没有登录，或者登录过期、账号在别处登录了',
         'It was never logged in, the login expired, or the account logged in elsewhere',
         'まだログインしていない、有効期限が切れた、または別の場所でログインされました'),
        ('在 APC 的「云游戏登录」里重新登录，然后重新启动',
         'Log in again on the Cloud Login page of APC, then start again',
         'APC の「クラウドゲームのログイン」でログインし直してから、もう一度起動してください'),
    ),
    'cloud_time': (
        ('云游戏时长用完了', 'The cloud game time is used up', 'クラウドゲームの利用時間がなくなりました'),
        ('今天的免费时长已经用完', 'The free time of today is gone', '今日の無料時間を使い切りました'),
        ('等时长刷新，或者自己决定要不要续时长；APC 从不购买时长',
         'Wait until it is refilled, or decide yourself about more time; APC never buys any',
         '時間が回復するまで待つか、時間を追加するかご自身で決めてください。APC が時間を購入することはありません'),
    ),
    'no_browser': (
        ('没找到浏览器', 'No browser found', 'ブラウザが見つかりません'),
        ('网页云游戏需要 Chrome、Edge 或其他 Chromium 浏览器',
         'The web cloud game needs Chrome, Edge or another Chromium browser',
         'Web クラウド版には Chrome、Edge、またはほかの Chromium 系ブラウザが必要です'),
        ('安装 Chrome 或 Edge，或者在「APC 设置 → 云游戏设置」填写浏览器的位置',
         'Install Chrome or Edge, or enter the path of the browser under APC Settings > Cloud Game',
         'Chrome か Edge をインストールするか、「APC 設定 → クラウドゲーム設定」でブラウザの場所を入力してください'),
    ),
    'browser_in_use': (
        ('云游戏浏览器正被另一个 APC 使用', 'Another APC uses the cloud game browser',
         '別の APC がクラウドゲームのブラウザを使用中です'),
        ('同一个配置开了两个 APC', 'Two APC run with the same config', '同じ設定で APC が2つ起動しています'),
        ('关掉另一个 APC；这一个会自己继续', 'Close the other APC; this one goes on by itself',
         'もう一方の APC を閉じてください。こちらは自動で続けます'),
    ),
    'cloud_channel': (
        ('B 站云游戏暂时登录不了', 'Bilibili cloud gaming can not log in for now',
         'B站クラウドに今はログインできません'),
        ('连续换了很多台云端机器，没有一台能登录；登录不了的机器在 B 站云游戏里很常见，多半不是你的设置有问题',
         'Many cloud machines were tried and none of them could log in; machines that can not are common in Bilibili '
         'cloud gaming, it is most likely not a matter of your settings',
         '何台ものクラウド機を試しましたが、どれもログインできませんでした。B站クラウドではよくあることで、'
         '設定の問題ではない可能性が高いです'),
        ('不用处理，APC 过一会儿自己再试。想用手机看看云游戏能不能进，请先停止 APC，否则它会把手机挤下线。'
         + FEEDBACK[0],
         'Nothing to do, APC tries again later. To see if the cloud game opens on your phone, stop APC first, or it '
         'takes the session back. ' + FEEDBACK[1],
         '対応は不要です。APC がしばらくしてから再試行します。スマホでクラウドゲームに入れるか試す場合は、'
         '先に APC を停止してください。停止しないと、スマホ側がログアウトされます。' + FEEDBACK[2]),
    ),
    'cloud_update': (
        ('B 站云游戏的游戏更新后登录不了', 'Bilibili cloud: the game does not log in after its update',
         'B站クラウド：更新後のゲームがログインできません'),
        ('云端机器上的游戏还是旧版本，每次进去都要更新并重启；APC 试了两次，游戏重启后都连不上登录',
         'The game on the cloud machines is still the old version, each session has to update and restart it; APC '
         'tried twice, and the restarted game could not log in',
         'クラウド機のゲームがまだ旧バージョンで、毎回更新と再起動が必要です。APC が2回試しましたが、再起動後の'
         'ゲームはログインできませんでした'),
        ('不用处理，APC 过一两个小时再试，等 B 站更新云端机器上的游戏。急着玩可以先停止 APC，用手机或模拟器进游戏。'
         + FEEDBACK[0],
         'Nothing to do, APC tries again in an hour or two; Bilibili has to update the game on its machines. To play '
         'now, stop APC first and use your phone or an emulator. ' + FEEDBACK[1],
         '対応は不要です。B站がクラウド機のゲームを更新するまで、APC が1〜2時間おきに再試行します。すぐに遊ぶ場合は、'
         '先に APC を停止してから、スマホかエミュレーターを使ってください。' + FEEDBACK[2]),
    ),
    'cloud_channel_stop': (
        ('B 站云游戏一直登录不了', 'Bilibili cloud gaming still can not log in',
         'B站クラウドにログインできないままです'),
        ('试了十几个小时，换了很多台云端机器，没有一台能登录，APC 停了下来',
         'For more than ten hours none of many cloud machines could log in, APC stopped',
         '10時間以上、何台ものクラウド機を試しましたが、どれもログインできなかったため、APC は停止しました'),
        ('用手机哔哩哔哩 App 打开云游戏，看能不能进：能进就更新 APC 再启动，手机上也进不去就过一阵再启动。'
         + FEEDBACK[0],
         'Open the cloud game in the Bilibili app on your phone. If it works there, update APC and start it again; if '
         'not, start APC later. ' + FEEDBACK[1],
         'スマホの Bilibili アプリでクラウドゲームを開けるか確認してください。開ける場合は APC を更新してから起動し、'
         '開けない場合は時間をおいて起動してください。' + FEEDBACK[2]),
    ),
    # A task
    'stuck': (
        ('卡在一个画面不动了', 'Stuck on one screen', '同じ画面で止まりました'),
        ('画面很久没有变化，常见原因是网络慢、游戏卡住，或者出现了 APC 不认识的弹窗',
         'The screen did not change for long: a slow network, a frozen game, or a popup APC does not know',
         '画面が長い間変わりませんでした。通信が遅い、ゲームが固まった、または APC の知らないポップアップが出たことが主'
         'な原因です'),
        ('不用马上处理，APC 会重启游戏再试。' + FEEDBACK[0],
         'Nothing to do now, APC restarts the game and tries again. ' + FEEDBACK[1],
         'すぐに対応する必要はありません。APC がゲームを再起動して、もう一度試します。' + FEEDBACK[2]),
    ),
    'guide_waits': (
        ('游戏的新手引导等你点一下', 'A guide of the game waits for you', 'ゲームのチュートリアルが操作を待っています'),
        ('第一次打开某个功能时，游戏会变暗，只让点它指的那个按钮；'
         '这一步要花东西、卖东西、买东西或开始战斗，或者 APC 点了没反应',
         'On the first visit of a feature the game dims the screen and takes one button only; '
         'this step spends, sells, buys or starts a fight, or did not take the click of APC',
         '初めて使う機能では画面が暗くなり、指示されたボタンしか押せません。この手順は消費・売却・購入・戦闘を伴うか、'
         'APC がタップしても反応しませんでした'),
        ('打开游戏，照引导点完，APC 会自己继续；不想等就在总览里再运行一次这个任务。'
         '也可以在「出错处理 → 新手引导要花东西时」改成用游戏自带的跳过',
         'Open the game and follow the guide to its end, APC goes on by itself; run the task from the overview if you '
         'do not want to wait. Error Handling can also be set to use the skip of the game',
         'ゲームを開いて最後まで案内に従ってください。その後 APC は自動で続けます。待ちたくない場合は、'
         '概要からこのタスクをもう一度実行してください。「エラー処理 → 初回チュートリアルで消費を伴う時の動作」で、'
         'ゲーム標準のスキップを使うように変更もできます'),
    ),
    'guide_stop': (
        ('游戏的新手引导一直在等你', 'A guide of the game is still waiting for you',
         'ゲームのチュートリアルが操作を待ったままです'),
        ('重启了几次游戏，每次进去都被引导挡住主界面，这一步只有你能点。APC 停了下来，不再重启游戏',
         'The game was restarted a few times and a guide covers the main screen each time, only you can go on with '
         'it. APC stopped and does not restart the game any more',
         '何度かゲームを再起動しましたが、毎回チュートリアルがメイン画面をふさいでいます。'
         'この手順はご自身にしか進められません。APC は停止し、これ以上再起動しません'),
        ('打开游戏，照引导点完，再启动 APC。也可以在「出错处理 → 新手引导要花东西时」改成用游戏自带的跳过',
         'Open the game, follow the guide to its end and start APC again. Error Handling can also be set to use the '
         'skip of the game',
         'ゲームを開いて最後まで案内に従ってから、APC を起動してください。「エラー処理 → 初回チュートリアルで消費を伴う'
         '時の動作」で、ゲーム標準のスキップを使うように変更もできます'),
    ),
    'too_many_click': (
        ('同一个按钮点了很多次没反应', 'A button was clicked many times without effect',
         '同じボタンを何度押しても反応がありません'),
        ('条件没有满足（例如材料不够），或者按钮位置变了',
         'A condition is not met (e.g. missing items), or the button moved',
         '条件を満たしていない（素材不足など）か、ボタンの位置が変わりました'),
        ('不用马上处理，APC 会重启游戏再试。' + FEEDBACK[0],
         'Nothing to do now, APC restarts the game and tries again. ' + FEEDBACK[1],
         'すぐに対応する必要はありません。APC がゲームを再起動して、もう一度試します。' + FEEDBACK[2]),
    ),
    'page_unknown': (
        ('遇到了不认识的页面', 'An unknown page', '知らない画面が出ました'),
        ('可能是新活动、游戏更新后改了界面，或者有没见过的弹窗',
         'A new event, a screen changed by an update, or a popup APC has not seen before',
         '新しいイベント、更新で変わった画面、または初めて見るポップアップの可能性があります'),
        ('看一眼游戏，关掉挡住的弹窗。' + FEEDBACK[0], 'Look at the game and close what is in the way. ' + FEEDBACK[1],
         'ゲームを確認し、邪魔なポップアップを閉じてください。' + FEEDBACK[2]),
    ),
    GENERAL: (
        ('APC 出错了', 'APC ran into an error', 'APC でエラーが発生しました'),
        ('程序里有没处理到的情况', 'Something the program does not handle', 'プログラムが想定していない状況です'),
        ('先更新到最新版。' + FEEDBACK[0], 'Update to the newest version first. ' + FEEDBACK[1],
         'まず最新版に更新してください。' + FEEDBACK[2]),
    ),
    # The end of the scheduler
    'nothing_works': (
        ('连续几个任务都失败了', 'Several tasks failed in a row', '複数のタスクが続けて失敗しました'),
        ('问题多半不在某个任务，而在设备、网络或者游戏更新后的界面',
         'The fault is most likely not in a task but in the device, the network, or a game update',
         '原因は個々のタスクではなく、端末、ネットワーク、または更新で変わったゲーム画面にある可能性が高いです'),
        ('看一眼游戏能不能正常操作，再重新启动 APC。' + FEEDBACK[0],
         'Check that the game works, then start APC again. ' + FEEDBACK[1],
         'ゲームが普通に操作できるか確認してから、APC をもう一度起動してください。' + FEEDBACK[2]),
    ),
    'no_task': (
        ('没有开启任何任务', 'No task is switched on', 'オンのタスクがありません'),
        ('所有任务都是关闭的', 'Every task is off', 'すべてのタスクがオフになっています'),
        ('在左边的页面里开启想要的任务，或者用「实用工具 → 一键方案配置」',
         'Switch on the tasks you want, or use Tools > One-Click Presets',
         '左のページで必要なタスクをオンにするか、「ツール → ワンクリックプリセット」を使ってください'),
    ),
    'need_player': (
        ('需要你处理', 'APC needs you', 'ご自身の対応が必要です'),
        ('有一步只能由你来做', 'There is a step only you can do', 'ご自身にしかできない手順があります'),
        ('看日志最后几行，处理后重新启动 APC', 'Read the last lines of the log, then start APC again',
         'ログの最後の数行を確認し、対応してから APC をもう一度起動してください'),
    ),
    # Things to do that stop nothing
    'event_shop_plan': (
        ('活动商店今天只列清单，点名的除外，明天开始买',
         'The event shop only lists today (except goods you want first) and buys from tomorrow on',
         'イベントショップは今日は一覧だけ、指名した商品以外は明日から購入します'),
        ('活动货币只有一次，花掉就回不来', 'The currency of an event comes once and cannot be returned',
         'イベントの通貨は一度きりで、使うと戻りません'),
        ('想换顺序或不买，今天在「商店 → 活动商店」里改',
         'To change the order or keep the points, use Shops > Event Shop today',
         '順番を変えたい、または買いたくない場合は、今日のうちに「ショップ → イベントショップ」で変更してください'),
    ),
    'shop_off': (
        ('自动买东西现在默认关闭', 'Buying is off by default now', '自動購入は初期設定でオフになりました'),
        ('花掉的货币拿不回来，所以要不要自动买由你决定。下面这些现在是关着的，每周、每月限购的东西也不会自动买',
         'What is spent cannot be got back, so it is your choice. What is named below is off, goods with a weekly or '
         'monthly limit are not bought either',
         '使った通貨は戻らないため、自動で購入するかどうかはご自身で決めていただきます。下の項目は現在オフで、'
         '毎週・毎月の限定商品も自動では購入しません'),
        ('想自动买的话，先看一遍「商店」页里的购买类别，再打开下面这些开关',
         'To have APC buy, look at the classes on the page Shops, then turn on the switches named below',
         '自動で購入したい場合は、「ショップ」ページの購入カテゴリを確認してから、下のスイッチをオンにしてください'),
    ),
    'event_shop_closing': (
        ('活动商店快关了，APC 不会替你买', 'An event shop closes soon and APC does not buy there',
         'イベントショップがまもなく終了します。APC は購入しません'),
        ('自动买活动商店是关着的，活动结束后剩下的活动货币就没用了',
         'Buying from the event shop is off, and what is left of the currency is worth nothing after the event',
         'イベントショップの自動購入がオフです。イベントが終わると、残った通貨は使えなくなります'),
        ('进游戏看看还剩多少，自己换掉；或者在「商店」页打开「商店」和「活动商店」',
         'Look in the game what is left and trade it, or turn on Shops and the event shop on the page Shops',
         'ゲームで残りを確認してご自身で交換するか、「ショップ」ページで「ショップ」と「イベントショップ」'
         'をオンにしてください'),
    ),
    'event_reward_left': (
        ('限时活动还有奖励没拿到，要你自己去做', 'An event has rewards left that wait for you',
         '期間限定イベントに未獲得の報酬があります'),
        ('活动页上还有红点，但没有能直接领取的奖励：要先完成活动里的内容。活动一结束就拿不到了',
         'Its tab on the events page has a red dot and nothing to claim: something in the event has to be done first. '
         'After the event the rewards are gone',
         'イベント画面に赤い点が残っていますが、すぐ受け取れる報酬はありません。'
         '先にイベントの内容を進める必要があります。終了後は受け取れません'),
        ('在结束前进游戏打开活动页看一看，做完下面的活动',
         'Open the events page in the game before the end and finish the events named below',
         '終了前にゲームでイベント画面を開き、下のイベントを進めてください'),
    ),
    'event_shop_locked': (
        ('活动商店里你点名先买的商品还没解锁', 'Goods you want first from the event shop are locked',
         '先に買いたいイベント商品がまだ解放されていません'),
        ('APC 为它留着活动货币，解锁后自动购买；活动只剩两天时不再留',
         'APC keeps the currency for them and buys them once unlocked; in the last two days it keeps nothing',
         'APC はその分のイベント通貨を残し、解放されたら自動で購入します。イベント終了の2日前からは残しません'),
        ('在活动里完成下面的条件；不想等的话，在「商店 → 活动商店」的「最先购买的商品」里去掉它',
         'Do what is written below in the event; if you do not want to wait, take them out of "Goods to buy first" in '
         'Shops > Event Shop',
         'イベントで下の条件を達成してください。待ちたくない場合は、「ショップ → イベントショップ」の「最初に買う商品」'
         'から外してください'),
    ),
    'mine_unstaffed': (
        ('家园有采集建筑没有奇波干活', 'A gathering building at home has no kibo',
         'キボが働いていない採集施設があります'),
        ('劳作位可能满了，或者没有会这个工种的奇波；空着的时候什么都不产',
         'The labour pool may be full, or nobody in it knows the work; an empty building brings nothing',
         '労働枠がいっぱいか、その職種のキボがいない可能性があります。空いている間は何も生産されません'),
        ('打开「家园 → 劳作管理」，换一只会这个工种的奇波进来；也可以开启「平衡各工种」让 APC 换',
         'Open 家园 > 劳作管理 and put in a kibo that knows the work, or switch on "Balance the work types"',
         'ゲームの農園の労働管理で、その職種のキボを配置してください。APC の「労働管理」の「職種のバランス調整」'
         'をオンにして任せることもできます'),
    ),
    'kibo_room_kept': (
        ('奇波小屋快满了，剩下的空位留给特殊奇波',
         'The kibo boxes are nearly full, the last slots are kept for special kibo',
         'キボ小屋がもうすぐ満杯です。残りの枠は特殊キボ用に空けておきます'),
        ('星结过的普通奇波先不抓，它们的蛋孵好了也先不领；特殊奇波、珍迹和第一次抓的种类照常，最后一个空位只留给特殊奇波和珍迹',
         'Ordinary kibo star-linked before are not caught and their hatched eggs not taken; special kibo, 珍迹 and '
         'first catches go on, the very last slot is only for special kibo and 珍迹',
         '捕まえたことのある普通のキボは捕獲せず、孵化した卵も受け取りません。特殊キボ、珍種、'
         '初めて捕まえる種類は通常どおりです。最後の1枠は特殊キボと珍種だけに使います'),
        ('腾出一些位置就会继续；不想留，把「特殊奇波」里的「给特殊奇波留的空位」填 0',
         'Make some room and it goes on; to keep none, set "Free slots kept for special kibo" of Special Kibo to 0',
         '枠を空けると再開します。空けておく必要がなければ、「特殊キボ」の「特殊キボのために空けておく枠」'
         'を 0 にしてください'),
    ),
    'kibo_box_full': (
        ('奇波小屋满了', 'The kibo box is full', 'キボ小屋が満杯です'),
        ('没有空位了：抓不了奇波，也孵不了蛋', 'There is no room: no kibo can be caught and no egg hatched',
         '空きがないため、キボの捕獲も卵の孵化もできません'),
        ('请在「奇波小屋」里腾出一些位置，之后 APC 会自己继续；APC 不会自己放生',
         'Make some room in 奇波小屋, APC then goes on by itself; it releases nothing by itself',
         'キボ小屋の枠を空けてください。その後 APC は自動で続けます。APC が勝手にキボとお別れすることはありません'),
    ),
    'special_cards_lost': (
        ('特殊奇波的星结卡连续落空，今天不再扔',
         'Too many star-link cards in a row caught no special kibo, no more cards at them today',
         '特殊キボを連続で捕獲できず、今日はもうカードを使いません'),
        ('一张接一张没抓到，按成功率早该抓到好几只了，可能是捕捉出了问题；先停下来，免得把卡丢光，普通奇波照抓',
         'One after the other without a catch, their rates promised several: something may be wrong with catching. '
         'It stops before all cards are gone, ordinary kibo are caught as usual',
         '捕獲率どおりなら何体か捕まえているはずの枚数を使っても、1体も捕獲できませんでした。'
         '捕獲に問題があるかもしれないので、カードがなくなる前に止めます。普通のキボは通常どおり捕獲します'),
        ('4:00 之后会自己继续；第二天还这样，在「实用工具 → 生成反馈包」里打包日志，发到 GitHub issue。'
         '多少张就停在「特殊奇波」里改，填 0 不停',
         'It goes on by itself after 04:00; if it happens again, pack the logs with Tools > Feedback Pack and post '
         'them in a GitHub issue. The number is a setting of Special Kibo, 0 never stops',
         '4:00 を過ぎると自動で再開します。翌日も続く場合は、「ツール → フィードバックパック生成」でログをまとめ、'
         'GitHub issue に送ってください。止める枚数は「特殊キボ」で変更でき、0 にすると止めません'),
    ),
    'cards_lost': (
        ('星结卡连续落空，今天不再扔卡', 'Too many star-link cards in a row caught nothing, no more cards today',
         '連続で捕獲できず、今日はもうカードを使いません'),
        ('一张接一张没抓到，按成功率早该抓到好几只了，可能是捕捉出了问题；先停下来，免得把卡丢光，其它照常',
         'One after the other without a catch, their rates promised several: something may be wrong with catching. '
         'It stops before all cards are gone, special kibo and other tasks go on as usual',
         '捕獲率どおりなら何体か捕まえているはずの枚数を使っても、1体も捕獲できませんでした。'
         '捕獲に問題があるかもしれないので、カードがなくなる前に止めます。ほかは通常どおりです'),
        ('4:00 之后会自己继续；第二天还这样，在「实用工具 → 生成反馈包」里打包日志，发到 GitHub issue。'
         '多少张就停在「特殊奇波」里改，填 0 不停',
         'It goes on by itself after 04:00; if it happens again, pack the logs with Tools > Feedback Pack and post '
         'them in a GitHub issue. The number is a setting of Special Kibo, 0 never stops',
         '4:00 を過ぎると自動で再開します。翌日も続く場合は、「ツール → フィードバックパック生成」でログをまとめ、'
         'GitHub issue に送ってください。止める枚数は「特殊キボ」で変更でき、0 にすると止めません'),
    ),
})


# Failures a newer APC may have fixed, and if what the player can do himself is still worth reading then
UPDATE_FIRST = {'stuck': False, 'too_many_click': False, GENERAL: False, 'page_unknown': True, 'nothing_works': True}


def update_first(entry, version):
    """
    Args:
        entry (Explanation):
        version (str): Newer than the running one

    Returns:
        Explanation: Its first step is the update
    """
    first = (f'先更新到 {version} 再试，新版本可能已经修好了。',
             f'Update to {version} and try again, it may be fixed there. ',
             f'まず {version} に更新してもう一度お試しください。新しいバージョンで直っているかもしれません。')
    rest = entry.steps if UPDATE_FIRST[entry.key] else FEEDBACK
    return replace(entry, steps=tuple(a + b for a, b in zip(first, rest)))


def explain(reason):
    """
    Args:
        reason (str | BaseException | None): A key of EXPLAIN, or the exception behind a stop

    Returns:
        Explanation: The general one for a reason that has none
    """
    if isinstance(reason, NeedPlayerError):
        reason = reason.key if reason.key in EXPLAIN else 'need_player'
    elif isinstance(reason, RequestHumanTakeover):
        reason = 'no_task' if 'No task waiting' in str(reason) else 'need_player'
    elif isinstance(reason, BaseException):
        reason = reason_of(reason)
    entry = EXPLAIN.get(reason) or EXPLAIN[GENERAL]
    version = newer_version() if entry.key in UPDATE_FIRST else ''
    return update_first(entry, version) if version else entry
