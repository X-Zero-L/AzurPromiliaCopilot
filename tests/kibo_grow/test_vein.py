"""源脉 by the bag: what the next press takes is known before the tap"""
import time
from types import SimpleNamespace

import pytest

from module.config.config import Config
from module.report import _vein_waits
from tasks.kibo_grow import feed, grow
from tasks.kibo_grow.grow import KiboGrow
from tasks.kibo_grow.plan import GrowLog, GrowTarget, species_by_name, vein_unpaid, vein_wait_text
from tasks.kibo_planner import catalog
from tasks.planner.model import UNI, Plan
from tests.sim import SimDevice

KIBO = species_by_name('星云伊欧')
NODES = catalog.starsoul_nodes(KIBO)
ECHO = ('common_item', KIBO.starsoul_item)
FRUITS = {('common_item', 1720001 + i): 200 for i in range(4)}
# The first 注能 of IV and the one that takes three 回响
FIRST, FOURTH = [(n.group, n.node) for n in NODES].index((4, 1)), [(n.group, n.node) for n in NODES].index((4, 4))
WAITS = '星云伊欧 源脉 4 阶 3/4，还缺 2 个「星云伊欧的回响」'


@pytest.fixture
def visit(clock, monkeypatch):
    """One visit of KiboGrow to a kibo with `at` presses done"""
    def run(at, echoes=1, veins=None, full=True, materials=(), atk=0, fruits=()):
        main = KiboGrow(Config('template'), device=SimDevice(clock))
        monkeypatch.setattr(main.config.KiboGrow, 'UniReserve', 0)
        plan = Plan(time=int(time.time()), stock={ECHO: echoes, **FRUITS, **dict(fruits)}, stock_full=full)
        bag = dict(plan.stock)
        out = SimpleNamespace(plan=plan, main=main, log=GrowLog(kibo=''), taps=0, looks=0)

        def tap(button):
            cost = catalog.starsoul_node_cost(KIBO, NODES[at + out.taps - refused[0]])
            out.taps += 1
            if any(bag[item] < count for item, count in cost.items() if item != UNI):
                refused[0] += 1
                return
            for item in cost.keys() - {UNI}:
                bag[item] -= cost[item]

        def state(stage=0):
            node = NODES[at + out.taps - refused[0]]
            return node.group, 'infuse' if node.type == 1 else 'break', atk + 10 * (at + out.taps - refused[0])

        def look(button):
            out.looks += 1
            return dict(zip([b.name for b in grow.VEIN_MATERIALS], materials)).get(button.name, '')
        refused = [0]
        main.device.on_click = tap
        for name, value in (('tab_set', lambda vein: None), ('uni_read', lambda: 10 ** 7), ('vein_stable', state),
                            ('screen_settle', lambda *_: None), ('tip_name', look),
                            ('vein_panel', lambda: out.taps - refused[0]), ('vein_ahead', lambda: 0)):
            monkeypatch.setattr(main, name, value)
        monkeypatch.setattr(grow, 'panel_changed', lambda before, after: before != after)
        monkeypatch.setattr(grow, 'plan_load', lambda config: plan)
        monkeypatch.setattr(grow, 'plan_save', lambda config, plan: None)
        main.plan = SimpleNamespace(stock={UNI: 10 ** 7})
        main.veins = dict(veins or {})
        target = GrowTarget(goal=SimpleNamespace(owner='源千代'), species=KIBO, final=KIBO)
        out.done = main.vein_grow(target, KIBO, out.log)
        out.row = main.veins.get('源千代')
        return out
    return run


class TestCount:
    def test_no_tap_the_bag_does_not_pay(self, visit):
        # The run of 12-26 with its 源脉蜕变 of III before: three 注能 of IV, the fourth takes 3 回响
        out = visit(FIRST - 1, echoes=3)
        assert out.done == out.taps == 4 and out.looks == 0
        assert out.log.actions[-1] == WAITS
        assert (out.row['stage'], out.row['node'], out.row['short']) == (4, 4, [[f'common_item:{ECHO[1]}', 2]])
        # Planner counts what was used up
        assert out.plan.spent[ECHO] == 2 and UNI not in out.plan.spent

        # The next day it is known at once, until the 回响 are there: all of IV and three 注能 of V
        again = visit(FOURTH, veins={'源千代': out.row})
        assert (again.taps, again.looks, again.log.actions) == (0, 0, [WAITS])
        paid = visit(FOURTH, echoes=6, veins={'源千代': out.row})
        assert paid.done == paid.taps == 5 and '源脉 5 阶 3/5，还缺 4 个' in paid.log.actions[-1]

    def test_source_fruit(self, visit):
        fruit = next(item for item in catalog.starsoul_node_cost(KIBO, NODES[FIRST + 2]) if item != UNI)
        assert vein_unpaid(KIBO, 4, {ECHO: 9, **FRUITS, fruit: 10}) == {3: {fruit}}
        # What nobody counted is not called short
        assert vein_unpaid(KIBO, 4, FRUITS) == {}

    @pytest.mark.parametrize('at, materials, taps, looks', [
        # Not counted yet, 注能 4 by its two materials
        (FOURTH, ('', '星云伊欧的回响', '尤尼'), 0, 3),
        # 注能 1 asks for 尤尼 only: pressed, and so on to the one that asks for them
        (FIRST, ('尤尼',), 4, 12),
        # The tips do not read: the tap tells, as before
        (FOURTH, (), 1, 3)])
    def test_not_counted_yet(self, visit, at, materials, taps, looks):
        out = visit(at, materials=materials)
        assert (out.taps, out.looks) == (taps, looks)
        assert (out.log.actions[-1] == WAITS) == (taps == 0)
        assert out.row['node'] == (4 if taps == 0 else 0)

    def test_same_fruit_for_more(self, visit):
        # 注能 2 of V takes 5 完美的源脉果, 3 to 5 take 10 each: 7 pay it, the tip shows the same fruit
        perfect = ('common_item', 1720004)
        assert perfect in catalog.starsoul_node_cost(KIBO, NODES[FOURTH + 3])
        assert vein_unpaid(KIBO, 5, {ECHO: 9, **FRUITS, perfect: 7}) == {}
        # What the bag has none of, and 回响 beside it, still tell
        assert vein_unpaid(KIBO, 5, {ECHO: 9, **FRUITS, perfect: 4}) == dict.fromkeys((2, 3, 4, 5), {perfect})
        assert vein_unpaid(KIBO, 5, {ECHO: 1, **FRUITS, perfect: 7}) == dict.fromkeys((4, 5), {ECHO})
        out = visit(FOURTH + 3, echoes=9, fruits={perfect: 7}, materials=('', '尤尼', '完美的源脉果'))
        assert out.done == 1 and out.taps == 2

    def test_count_not_of_this_kibo(self, visit):
        # Pressed by hand, or another 星云伊欧: the count is not used
        row = {'species': KIBO.id, 'stage': 4, 'node': 4, 'atk': 7, 'day': '', 'short': []}
        assert visit(FIRST, veins={'源千代': row}).looks
        # The attack was not read after the last 源脉蜕变
        assert not visit(FIRST, veins={'源千代': {**row, 'node': 1, 'atk': 0}}).looks

    @pytest.mark.parametrize('at, materials, taps, looks, node', [
        # As counted, and tips that do not read: it waits
        (FOURTH, ('', '星云伊欧的回响', '尤尼'), 0, 3, 4), (FOURTH, (), 0, 3, 4),
        # The tip of the 回响 did not open, or a name nothing of the stage takes was read
        (FOURTH, ('', '', '尤尼'), 0, 3, 4), (FOURTH, ('', '星云的响', '尤尼'), 0, 3, 4),
        # 注能 3 is not pressed yet: the page asks for another fruit. The tap tells, and the count begins anew
        (FIRST + 2, ('', '饱满的源脉果', '尤尼'), 2, 6, 0)])
    def test_count_of_an_earlier_day(self, visit, at, materials, taps, looks, node):
        """A wrong count may not hold it back for ever"""
        row = {'species': KIBO.id, 'stage': 4, 'node': 4, 'atk': 0, 'day': '2026-12-20', 'short': []}
        out = visit(at, materials=materials, veins={'源千代': row})
        assert (out.taps, out.looks, out.row['node']) == (taps, looks, node)
        assert (out.log.actions[-1] == WAITS) == (taps == 0)
        # On the same day it is known
        assert not visit(FOURTH, veins={'源千代': {**row, 'day': grow.server_day()}}).looks

    def test_bag_not_known(self, visit):
        # Read to a part only: the game refuses the fourth
        out = visit(FIRST - 1, echoes=3, full=False)
        assert out.done == 4 and out.taps == 5 and not out.looks and not out.plan.spent
        assert out.log.actions[-1] == '源脉 阶段4 注能 未生效 (源脉果 / 回响 不足)' and out.row['node'] == 4

    def test_materials(self, clock, monkeypatch):
        main = KiboGrow(Config('template'), device=SimDevice(clock))
        shown = {}
        monkeypatch.setattr(main, 'tip_name', lambda button: shown.get(grow.VEIN_MATERIALS.index(button), ''))
        for shown, node in (
                ({0: '尤尼'}, 0), ({1: '饱满的源脉果', 2: '尤尼'}, 0), ({1: '星云伊欧的回响', 2: '尤尼'}, 4)):
            assert main.vein_find(KIBO, 4, {ECHO: 1, **FRUITS}) == node

    def test_tip_name(self, clock, monkeypatch):
        main = KiboGrow(Config('template'), device=SimDevice(clock))
        tips = {'on': False}
        monkeypatch.setattr(main, 'appear', lambda button: tips['on'])
        monkeypatch.setattr(main, 'click_interval', lambda button, interval: tips.update(on=button != feed.TIP_CLOSE))
        reads = iter(['星云', '星云伊欧的回响', '星云伊欧的回响'])
        monkeypatch.setattr(feed.OCR_TIP_NAME, 'ocr_single_line', lambda image: next(reads))
        assert main.tip_name(grow.VEIN_MATERIALS[0]) == '星云伊欧的回响'


class TestReport:
    def test_line(self):
        row = {'species': KIBO.id, 'stage': 4, 'node': 4, 'atk': 1, 'day': '2026-12-27',
               'short': [[f'common_item:{ECHO[1]}', 2]]}
        assert _vein_waits({'vein': {'源千代': row}}, '2026-12-27', 'zh-CN') == [WAITS]
        assert 'stage 4, 3/4 waits for 2 "' in _vein_waits({'vein': {'源千代': row}}, '2026-12-27', 'en-US')[0]
        assert not _vein_waits({'vein': {'源千代': row}}, '2026-12-28', 'zh-CN')
        assert not _vein_waits({'vein': {'源千代': {**row, 'short': []}}}, '2026-12-27', 'zh-CN')
        assert not _vein_waits({}, '2026-12-27', 'zh-CN')

    def test_break(self):
        assert vein_wait_text(KIBO, 4, 5, {ECHO: 3}) == '星云伊欧 源脉 4 阶 4/4，蜕变还缺 3 个「星云伊欧的回响」'
