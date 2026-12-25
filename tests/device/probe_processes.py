"""Probe, never merged: why one of two fake players was gone (test_bluestacks_processes, run 51774184679)"""
import collections, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, os.getcwd())
import psutil
from module.device import emulator
from module.device.emulator import OPEN, STOPPED, BlueStacks5
from tests.device.test_emulator import wait_for

csc = Path(os.environ['WINDIR'], 'Microsoft.NET', 'Framework64', 'v4.0.30319', 'csc.exe')
top = Path(tempfile.mkdtemp())
exe = top / 'fake.exe'
subprocess.run([str(csc), '/nologo', f'/out:{exe}', str(Path('tests/device/fake_console.cs').resolve())], check=True)
opened = []
popen = subprocess.Popen


class Kept(popen):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        opened.append(self)


subprocess.Popen = Kept
print('cpus', os.cpu_count(), 'psutil', psutil.__version__, flush=True)


def burners(n):
    return [popen([sys.executable, '-c', 'while 1: pass']) for _ in range(n)]


def folder(name):
    path = top / name
    path.mkdir()
    (path / 'HD-Player.exe').write_bytes(exe.read_bytes())
    for one in ('Pie64', 'Pie64_1'):
        (path / f'HD-Player.exe.instance_{one}.stay').write_bytes(b'')
        (path / f'HD-Player.exe._instance_{one}.stay').write_bytes(b'')
    return path


def pair(name):
    """The body of the test. Returns what went wrong"""
    path = folder(name)
    opened.clear()
    players = [BlueStacks5('', one, path / 'HD-Player.exe') for one in ('Pie64', 'Pie64_1')]
    start = time.monotonic()
    said = ''
    try:
        for player in players:
            player.open()
        if not wait_for(lambda: all(p.look().state == OPEN for p in players)):
            said = 'never both open'
        else:
            first = players[0].look()
            players[1].close(force=True)
            if not wait_for(lambda: players[1].look().state == STOPPED):
                said = 'not closed'
            elif players[0].look() != first:
                time.sleep(0.5)
                said = f'the other one is gone, alive by its handle: {opened[0].poll() is None}, looked again {players[0].look()}'
        if not said:
            # Longer than the test: does it stay
            time.sleep(1.5)
            if players[0].look() != first:
                said = f'the other one is gone later, code {opened[0].poll()}'
    finally:
        codes = [hex(p.poll() & 0xffffffff) if p.poll() is not None else 'alive' for p in opened[:2]]
        for p in opened:
            if p.poll() is None:
                p.kill()
    calls = path / 'calls.txt'
    return said and f'{said} | codes {codes} | {time.monotonic() - start:.1f}s | calls {calls.read_text().split(chr(10)) if calls.exists() else None}'


end = time.monotonic() + float(os.environ.get('PROBE_SECONDS', 420))
for load in (0, 2 * os.cpu_count()):
    burning, n, bad = burners(load), 0, collections.Counter()
    stop = time.monotonic() + (end - time.monotonic()) / (2 if not load else 1)
    while time.monotonic() < stop:
        n += 1
        said = pair(f'p{load}_{n}')
        if said:
            bad[said.split(' | codes')[0]] += 1
            print(f'load {load} round {n}: {said}', flush=True)
    print(f'LOAD {load}: {n} rounds, bad: {dict(bad)}', flush=True)
    for p in burning:
        p.kill()

# A player that stays: is it ever overlooked
burning = burners(2 * os.cpu_count())
path = folder('one')
player = BlueStacks5('', 'Pie64', path / 'HD-Player.exe')
opened.clear()
player.open()
assert wait_for(lambda: player.look().state == OPEN)
mine = opened[0]
churning = True


def churn():
    while churning:
        popen([sys.executable, '-c', 'pass'], stdout=subprocess.DEVNULL).wait()


threading.Thread(target=churn, daemon=True).start()
n = missed = 0
stop = time.monotonic() + 50
while time.monotonic() < stop:
    n += 1
    look = BlueStacks5('', 'Pie64', path / 'HD-Player.exe').look()
    if look.state != OPEN:
        missed += 1
        try:
            cmd = psutil.Process(mine.pid).cmdline()
        except Exception as e:
            cmd = repr(e)
        print('OVERLOOKED', look, 'alive', mine.poll() is None, cmd, flush=True)
        if mine.poll() is not None:
            break
churning = False
print(f'LOOKS {n}, overlooked {missed}, alive {mine.poll() is None}', flush=True)
for p in burning:
    p.kill()
if mine.poll() is None:
    mine.kill()

# The test itself, over and over with the computer busy
burning = burners(2 * os.cpu_count())
red = 0
for n in range(1, 41):
    out = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests/device/test_emulator.py', '-k', 'bluestacks'], capture_output=True, text=True)
    if out.returncode:
        red += 1
        print(f'TEST round {n}', out.stdout[-3000:], flush=True)
print(f'TESTS {n}, red {red}: {out.stdout.splitlines()[-1]}', flush=True)
for p in burning:
    p.kill()
