"""The kibo picker of 快捷编队 on live frames (12-21, UID and nickname masked): species by sprite, levels, slots."""
import pytest
from alasio.base.image.imfile import image_load
from alasio.ext import env

from tasks.tool import team_picker as P
from tasks.tool.team import OCR_KIBO_CELLS, backup_last, backup_write, find_kept, plan_all, squad_order, squads_held
from tasks.tool.team_guide import Owned, guide_assign


def frame(name):
    return image_load(f'{env.PROJECT_ROOT}/collection/team/{name}.webp')


def species(image, row, col, text=None):
    names = P.fighters()
    if text is None:
        text = OCR_KIBO_CELLS[row][col].ocr_single_line(image)
    ident, _ = P.identify(P.cell_window(image, row, col), text, names)
    return names.get(ident, '')


def test_sprites_tell_kibo_apart_where_the_labels_fail():
    image = frame('kibo_picker_names')
    # labels read 柔风 / 夜 / 灵仔 / '' on this house: the sprite says which kibo it is
    assert species(image, 0, 0, '柔风') == '柔风鹰'
    assert species(image, 0, 3, '夜') == '夜蝠'
    assert species(image, 0, 6, '南灵仔') == '雷灵仔'
    assert species(image, 1, 0, '') == '嘟噜'
    assert species(image, 2, 3, '星云伊欧') == '星云伊欧'


def test_a_lit_cell_of_the_squad_is_told_by_its_slots():
    image = frame('kibo_picker_names')
    names = P.fighters()
    window = P.cell_window(image, 0, 4)
    # 影蝠 of the squad itself is drawn dimmed under a glow: no sure match against every sprite ...
    assert P.identify(window, '', names)[0] == 0
    # ... but among the squad's own kibo of its level it is the one
    own = [('影蝠', 80), ('嗔怨坊', 56), ('暗夜守望者', 80)]
    assert names[P.identify_own(window, 80, own, names)] == '影蝠'
    lit = frame('kibo_picker_lit')
    window = P.cell_window(lit, 0, 7)
    assert names[P.identify_own(window, 80, own, names, '暗夜守望者')] == '暗夜守望者'
    # the label decides, whatever the glow makes of the sprite (0.34 for 蓬尾狐 here, the floor is 0.33)
    own = [('星云伊欧', 80), ('蓬尾狐', 80), ('暗夜守望者', 80)]
    assert names[P.identify_own(P.cell_window(lit, 0, 0), 80, own, names, '暗夜守望者')] == '暗夜守望者'
    # not of the level its slot shows, or a slot that was not read: nobody, not the next best one
    assert P.identify_own(window, 56, own, names, '暗夜守望者') == 0
    assert P.identify_own(window, 80, own[:2] + [('', 0)], names, '暗夜守望者') == 0


def test_levels_are_read_right_of_lv():
    image = frame('kibo_picker_levels')
    levels = [int(P.OCR_KIBO_LEVELS[0][c].ocr_single_line(image) or 0) for c in (0, 3, 4, 5)]
    assert levels == [27, 32, 80, 35]


def test_busy_labels_and_empty_cells():
    image = frame('kibo_picker_home')
    assert P.label_busy(OCR_KIBO_CELLS[0][1].ocr_single_line(image)) == 'home'
    assert P.label_busy(OCR_KIBO_CELLS[0][8].ocr_single_line(image)) == 'ride'
    assert P.label_busy(OCR_KIBO_CELLS[0][0].ocr_single_line(image)) == ''
    last = frame('kibo_picker_last')
    assert not any(P.cell_occupied(last, r, c) for r in range(3) for c in range(10))
    assert all(P.cell_occupied(image, r, c) for r in range(3) for c in range(10))


@pytest.mark.parametrize('name, slots', [
    ('kibo_editor_squad4', [('影蝠', 80), ('嗔怨坊', 56), ('暗夜守望者', 80)]),
    ('kibo_editor_squad3', [('菜鸡', 33), ('火花雀', 31), ('暗夜守望者', 57)]),
    ('kibo_editor_squad2', [('乐乐蛙', 80), ('', 0), ('', 0)]),
])
def test_slots_show_their_kibo_and_level(name, slots):
    image = frame(name)
    names = P.fighters()
    got = []
    for slot in (1, 2, 3):
        ident, level = P.slot_kibo(image, slot)
        got.append((names.get(ident, ''), level))
    assert got == slots


def test_label_candidates():
    names = P.fighters()
    assert [names[i] for i in P.label_candidates('星彩小黑小白', names)] == ['小黑小白']
    assert '嗔怨坊' in {names[i] for i in P.label_candidates('喷怨坊', names)}
    assert P.label_candidates('', names) == []


DARK = ['源千代', '兰香子', '星临者']


def test_squads_choose_in_order_and_never_take_a_kibo_another_squad_carries():
    pool = [Owned(5, 0, 4, '影蝠', 80), Owned(8, 1, 7, '嗔怨坊', 56), Owned(11, 0, 7, '暗夜守望者', 80),
            Owned(5, 2, 3, '星云伊欧', 45), Owned(1, 0, 9, '蓬尾狐', 70), Owned(6, 1, 3, '乐乐蛙', 80),
            Owned(1, 1, 3, '菜鸡', 33), Owned(1, 1, 5, '火花雀', 31), Owned(11, 2, 3, '暗夜守望者', 57)]
    squads = {
        2: {'names': ['末音', '兰香子', '莉莉'], 'kibo': [['乐乐蛙', 80], ['', 0], ['', 0]]},
        3: {'names': DARK, 'kibo': [['菜鸡', 33], ['火花雀', 31], ['暗夜守望者', 57]]},
        4: {'names': DARK, 'kibo': [['影蝠', 80], ['嗔怨坊', 56], ['暗夜守望者', 80]]},
    }
    for s in squads.values():
        s['levels'] = {n: 80 for n in s['names']}
    held = squads_held(squads, pool)
    assert held[2] == {(6, 1, 3)}
    order = squad_order(list(squads), active=3, combat={'slot': 3, 'restore': 4})
    assert order == [4, 3, 2]
    plan = plan_all(squads, pool, order, lambda n, l, lv, cur: guide_assign(n, l, lv), held=held)
    # the main squad takes the guide picks; 星云伊欧 on 源千代 herself
    assert plan[4]['源千代'].name == '星云伊欧'
    # squad 3 never takes squad 2's 乐乐蛙, squad 2 keeps it
    assert all(k is None or k.name != '乐乐蛙' for k in plan[3].values())
    assert any(k is not None and k.name == '乐乐蛙' for k in plan[2].values())
    keys = [k.key for p in plan.values() for k in p.values() if k is not None]
    assert len(keys) == len(set(keys))
    # with kibo shared across presets squad 3 may carry the same as squad 4
    shared = plan_all(squads, pool, order, lambda n, l, lv, cur: guide_assign(n, l, lv), held=held, share=True)
    assert shared[3]['源千代'].key == shared[4]['源千代'].key


def test_backup_keeps_the_newest_few_and_restore_finds_the_same_kibo(tmp_path, monkeypatch):
    monkeypatch.setattr(env, 'PROJECT_ROOT', tmp_path)
    (tmp_path / 'config').mkdir()
    for i in range(7):
        backup_write('t', {4: {'names': DARK, 'kibo': [['影蝠', 80 - i], ['', 0], ['', 0]]}}, now=i)
    last = backup_last('t')
    assert last['time'] == 6 and last['squads']['4']['kibo'][0] == ['影蝠', 74]
    pool = [Owned(5, 0, 4, '影蝠', 80), Owned(17, 1, 1, '影蝠', 74)]
    assert find_kept(pool, '影蝠', 74, set()).key == (17, 1, 1)
    assert find_kept(pool, '影蝠', 74, {(17, 1, 1)}).key == (5, 0, 4)
    assert find_kept(pool, '星云伊欧', 45, set()) is None


def test_the_slot_being_edited_glows_and_still_shows_its_kibo():
    image = frame('kibo_slot_edited')
    # 影蝠 just put on slot 1 behind the edit glow: no sure match against every sprite, a sure one for 影蝠
    assert P.slot_kibo(image, 1)[0] == 0
    assert P.slot_shows(image, 1, '影蝠')
    assert not P.slot_shows(image, 1, '星云伊欧')
    assert P.slot_shows(image, 3, '暗夜守望者')


def test_the_log_names_every_place_of_a_house():
    line = P.house_line({
        (0, 0): ('蓬尾狐', 80, False, 0.83), (0, 2): ('', 31, False, 0.54), (0, 3): ('乌尔', 0, False, 0.82),
        (1, 0): ('', 0, True, 0.0), (1, 1): ('夜蝠', 0, True, 0.7), (1, 2): ('', 12, False, 0.81),
        (1, 3): ('影蝠', 80, False, 0.0),
    })
    # an empty place, one not told with its poor match, one being ridden (no level), two at work, one that fits two
    # species well, one told by the slots of the squad, an empty row
    assert line == '蓬尾狐80 - ?31~0.54 乌尔0 | 家 家夜蝠~0.70 ?12~0.81 影蝠80 | -'


def test_a_house_is_logged_once_without_another_look(monkeypatch):
    import tasks.tool.team as team_module
    image = frame('kibo_picker_home')
    tool = team_module.TeamSet.__new__(team_module.TeamSet)
    tool.device = type('Device', (), {'image': image})()
    # 显示名字 cannot be switched off here: no levels
    tool.team_toggle_names = lambda on: False
    monkeypatch.setattr(P, 'identify', lambda window, text, names: (0, 0.5))
    lines = []
    monkeypatch.setattr(team_module.logger, 'info', lines.append)
    found = tool.team_kibo_read_house(7, identify_home=False)
    houses = [text for text in lines if text.startswith('[KiboHouse 7] ')]
    assert len(found) == 30 and len(houses) == 1
    places = houses[0].split('] ', 1)[1].replace(' | ', ' ').split(' ')
    assert len(places) == 30
    assert places.count('家') == sum(k.home for k in found) > 0
    assert places.count('?0~0.50') == sum(not k.home for k in found) > 0
    # told by the slots of the squad: not with the match of the search that failed
    monkeypatch.setattr(P, 'identify_own', lambda *args: next(iter(P.fighters())))
    lines.clear()
    tool.team_kibo_read_house(7, identify_home=False, own=[('影蝠', 80)])
    assert '~' not in next(text for text in lines if text.startswith('[KiboHouse 7] '))
