from dataclasses import replace

from module.config.config import Config
from module.config.config_file import ConfigFile
from tasks.kibo.keywords import KiboDna, KiboSpecies, KiboStarSoul
from tasks.kibo_grow.plan import (
    GrowTarget, MutationStop, VeinBudget, dna_by_name, evolve_next, factor_fruit_wanted, fruit_dna, grow_targets,
    kibo_replaced, mutation_keep, species_by_name, target_of, vein_cost, vein_presses, vein_target)
from tasks.kibo_planner.auto import synthesize_plan
from tasks.kibo_planner.model import KiboGoal, KiboPlan
from tasks.planner.model import CharacterState, Plan, plan_save

BAT = KiboSpecies.instances[500573]  # 小夜蝠 -> 夜蝠 (Lv45) -> 影蝠 (Lv60, 血月雾华) -> 怯影之翼
HANNYA = KiboSpecies.instances[500319]  # 笑般若 -> 嗔怨坊 (Lv40) -> 狱鬼面 (Lv60)


def goal(species, final, starsoul=21, dna=()):
    return KiboGoal(goal_id=f'pillar1:{final.id}', pillar=1, kind='combat_build', species_id=final.id,
                    species_name=final.cn, owner='源千代', current_species_id=species.id, target_starsoul=starsoul,
                    dna_ids=tuple(dna))


def target(species=BAT, final_id=500360, **kwargs):
    plan = KiboPlan(goals=[goal(species, KiboSpecies.instances[final_id], **kwargs)])
    return grow_targets(plan)[0]


class TestTargets:
    def test_only_owned_combat_goals(self):
        codex = KiboGoal(goal_id='pillar2:500091', pillar=2, kind='codex', species_id=500091, species_name='拱拱',
                         owner='星临图志')
        nameless = KiboGoal(goal_id='pillar1:team:1', pillar=1, kind='combat_build', species_id=0,
                            species_name='出战奇波', owner='兰香子')
        plan = KiboPlan(goals=[goal(BAT, KiboSpecies.instances[500360]), codex, nameless])
        targets = grow_targets(plan)
        assert [t.species.id for t in targets] == [500573]
        # The kibo read on the device after an evolution is still the plan's
        assert target_of(targets, KiboSpecies.instances[500574]) is targets[0]
        assert target_of(targets, HANNYA) is None

    def test_only_of_the_damage_dealer(self):
        final = KiboSpecies.instances[500360]
        goals = [replace(goal(species, final), goal_id=ident, owner=owner) for species, ident, owner in (
            (HANNYA, 'pillar1:500321', '兰香子'), (BAT, 'pillar1:500360', '源千代'),
            (KiboSpecies.instances[500816], 'pillar1:500816', '星临者'),
            # Waits in the queue of TeamSet, she has another one with her
            (KiboSpecies.instances[500557], 'pillar1:queue:500557', '源千代'))]
        assert len(grow_targets(KiboPlan(goals=goals))) == 4
        assert [t.species.id for t in grow_targets(KiboPlan(goals=goals), carry=True)] == [500573]

    def test_replaced(self):
        queue = [{'member': '末音', 'kibo': '雷灵朵', 'level': 23, 'current': '小夜蝠', 'current_level': 80}]
        assert kibo_replaced(queue, '末音', BAT) == '雷灵朵'
        # Another one carries it, and she has another one with her by now
        assert kibo_replaced(queue, '兰香子', BAT) == '' and kibo_replaced(queue, '末音', HANNYA) == ''
        assert kibo_replaced([], '末音', BAT) == ''

    def test_species_by_name(self):
        assert species_by_name('小夜蝠') is BAT
        # One character misread
        assert species_by_name('小夜蛹') is BAT
        assert species_by_name('') is None

    def test_planner_names_squad_kibo(self, tmp_path, monkeypatch):
        from alasio.ext.path import PathStr
        monkeypatch.setattr('module.config.config_file.env.PROJECT_ROOT', PathStr(str(tmp_path)))
        (tmp_path / 'config').mkdir()
        cfg = Config('template', task='KiboPlanner')
        cfg.config_name = 'kg_test'
        cfg.is_template_config = False
        cfg.auto_save = False
        plan_save(cfg, Plan(player_level=51, characters=[
            CharacterState(name='源千代', level=74, exp=0, kibo=80),
            CharacterState(name='兰香子', level=70, exp=0, kibo=1),
            CharacterState(name='星临者', level=70, exp=0, kibo=80)]))
        ConfigFile(cfg, 'team').save({'kibo': {
            '2': {'末音': '乐乐蛙', '兰香子': '小音浮', '莉莉': '乐乐蛙'},
            '4': {'源千代': '小夜蝠', '兰香子': '笑般若', '星临者': '暗夜守望者'}}})
        plan = synthesize_plan(cfg)
        combat = [g for g in plan.goals if g.kind == 'combat_build']
        assert [(g.owner, g.current_species_id, g.species_id) for g in combat] == [
            ('源千代', 500573, 500360), ('兰香子', 500319, 500321), ('星临者', 500816, 500816)]
        assert combat[0].current_level == 80 and combat[0].target_starsoul == 21


class TestEvolve:
    def test_next_stage_by_level(self):
        t = target()
        assert evolve_next(BAT, t, 80).id == 500574
        assert evolve_next(BAT, t, 29) is None
        # The plan's final form stays
        assert evolve_next(KiboSpecies.instances[500360], t, 80) is None

    def test_not_past_the_plan(self):
        t = target(final_id=500574)
        assert evolve_next(BAT, t, 80).id == 500574
        assert evolve_next(KiboSpecies.instances[500574], t, 80) is None


class TestVein:
    def test_target_stage(self):
        track = KiboStarSoul.instances[1100]
        # 21 planned nodes = the whole track, the last 源脉蜕变 included
        assert vein_target(track, 21) == (5, True)
        # Node 5 is 110203, the 源脉蜕变 of stage 2
        assert vein_target(track, 5) == (2, True)
        assert vein_target(track, 4) == (2, False)
        assert vein_target(track, 0) == (0, False)
        # VeinStage: nothing beyond it, and it is finished
        assert vein_target(track, 21, highest=3) == (3, True)
        assert vein_target(track, 4, highest=2) == (2, False) and vein_target(track, 5, highest=3) == (2, True)

    def test_presses(self):
        track = KiboStarSoul.instances[2100]
        assert vein_presses(track, 1, 3) == 9 and vein_presses(track, 4, 5) == 11
        assert vein_presses(track, 4, 3) == 0

    def test_cost_and_budget(self):
        track = KiboStarSoul.instances[1000]
        assert vein_cost(track, 1) == 10000
        assert vein_cost(track, 5) == 60000
        budget = VeinBudget(uni=230000, reserve=200000)
        assert budget.allows(24000)
        budget.pay(24000)
        assert not budget.allows(10000)


class TestFactors:
    def test_names(self):
        assert dna_by_name('好胜.优良').id == 533011
        assert dna_by_name('伺机而动').id == 536019
        # The dot lost by OCR, live 12-18 on a 因子突变 result
        assert dna_by_name('机敏普通').cn == '机敏·普通'
        assert fruit_dna('使奇波获得因子「好胜·优良」。').id == 533011

    def test_fruit_wanted(self):
        t = target()
        owned = [KiboDna.instances[i] for i in (536019, 533013, 533076)]  # 伺机而动 稳重·普通 敏锐·普通
        better = KiboDna.instances[533011]  # 好胜·优良, recommended for 小夜蝠
        assert factor_fruit_wanted(better, owned, t)
        # The same trait as good or better already there
        assert not factor_fruit_wanted(KiboDna.instances[533076], owned, t)
        assert not factor_fruit_wanted(KiboDna.instances[533010], owned + [better], t)
        # Not recommended, not planned
        assert not factor_fruit_wanted(KiboDna.instances[533014], owned, t)
        # No free slot
        assert not factor_fruit_wanted(better, owned + [KiboDna.instances[533001]] * 5, t)

    def test_mutation_stop(self):
        t = target(dna=(533012,))
        stop = MutationStop(budget=2)
        owned = [KiboDna.instances[536019]]
        assert stop.next_roll(2, owned, t)
        assert not stop.next_roll(0, owned, t) and stop.reason == 'no_charge'
        stop.used = 2
        assert not stop.next_roll(5, owned, t) and stop.reason == 'budget'
        assert not MutationStop(budget=9).next_roll(5, owned + [KiboDna.instances[533012]], t)

    def test_mutation_keep(self):
        t = target(dna=(533012,))
        normal, good = KiboDna.instances[533013], KiboDna.instances[533014]
        assert mutation_keep(normal, good, t)
        assert not mutation_keep(good, normal, t)
        # Gold and planned factors are never replaced, a planned one always taken
        assert not mutation_keep(KiboDna.instances[536019], good, t)
        assert mutation_keep(good, KiboDna.instances[533012], t)
        assert not mutation_keep(None, good, t)


def test_targets_type():
    assert isinstance(target(), GrowTarget)


def test_panel_changed():
    import cv2
    from tasks.kibo_grow.grow import VEIN_PANEL, panel_changed

    def crop(name):
        x1, y1, x2, y2 = VEIN_PANEL
        image = cv2.imread(f'collection/kibo_grow/{name}.webp')
        return image[y1:y2, x1:x2]

    # vein_infuse is stage I before a 注能, vein_break the same kibo after it
    assert panel_changed(crop('vein_infuse'), crop('vein_break'))
    assert not panel_changed(crop('vein_break'), crop('vein_break'))


def test_names_in_the_game_language():
    # The JP client writes the kibo and factor names in JP (勇敢・普通), a label keeps its kana
    from module.base.lang import set_game_lang
    from tasks.kibo.keywords import KiboDna, KiboSpecies
    from tasks.kibo_grow.feed import cjk
    from tasks.kibo_grow.plan import dna_by_name, fruit_dna, species_by_name
    dna = next(d for d in KiboDna.instances.values() if d.cn == '勇敢·普通')
    species = next(s for s in KiboSpecies.instances.values() if s.jp and s.jp != s.cn and len(s.jp) >= 3)
    set_game_lang('jp')
    try:
        assert dna_by_name(cjk('勇敢・普通')) is dna
        assert fruit_dna('キボに因子「勇敢・普通」を付与する。') is dna
        assert species_by_name(cjk(f'{species.jp}')) is species
    finally:
        set_game_lang('cn')
    assert dna_by_name('勇敢·普通') is dna
    assert species_by_name(species.cn) is species
