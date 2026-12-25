from types import SimpleNamespace

import pytest

import tasks.planner.particle as particle
from module.config.config_file import ConfigFile
from tasks.planner.model import CharacterState, Need, Plan, StarState, Targets

NOW = 2_000_000


STAR = StarState(rank=3, slotted=(True,) * 5)


def plan(amounts, star=STAR, age=0):
    needs = [Need(item=('currency', c), amount=n, owner=o, part='star') for o, c, n in amounts]
    needs.append(Need(item=('currency', 2), amount=9000, owner='a', part='star'))
    return Plan(time=NOW - age, characters=[CharacterState(name='a', level=80, exp=0, star=star)], targets=[Targets()],
                needs=needs)


def held(**amounts):
    return {c: amounts.get(f'c{c}', 0) for c in particle.PARTICLES}


class TestParticleNeed:
    def need(self, monkeypatch, saved, amounts):
        monkeypatch.setattr(particle, 'plan_load', lambda config: saved)
        return particle.particle_need('x', amounts, now=NOW)

    def test_missing(self, monkeypatch):
        saved = plan([('a', 702, 500), ('b', 702, 300), ('a', 704, 100), ('b', 708, 40)])
        assert self.need(monkeypatch, saved, held(c702=200, c704=100)) == {702: 600, 708: 40}

    def test_nothing_needed(self, monkeypatch):
        assert self.need(monkeypatch, plan([('a', 702, 500)]), held(c702=500)) == {}

    def test_given_since(self, monkeypatch):
        # 5 runes of 40 given after the Planner ran: 443 were held, 500 needed. 57 are missing, not 257
        saved = plan([('a', 702, 500), ('b', 704, 40)])
        saved.spend([('currency', 702, 40)] * 5 + [('currency', 704, 40), ('common_item', 1531006, 5)])
        assert self.need(monkeypatch, saved, held(c702=243)) == {702: 57}

    def test_unknown(self, monkeypatch):
        monkeypatch.setattr(particle, 'particle_amounts', lambda config, now=None: None)
        saved = plan([('a', 702, 500)])
        assert self.need(monkeypatch, None, held()) is None
        assert self.need(monkeypatch, saved, None) is None
        assert self.need(monkeypatch, plan([('a', 702, 500)], age=4 * particle.DAY), held()) is None
        # 星赐 of the character unread: no need known is not no need
        assert self.need(monkeypatch, plan([], star=None), held()) is None

    def test_saved_amounts(self, monkeypatch, tmp_path):
        file = ConfigFile('x', 'particle', folder=str(tmp_path))
        monkeypatch.setattr(particle, 'ConfigFile', lambda config, name: file)
        assert particle.particle_amounts('x', now=NOW) is None
        file.save({'cap': 8000})
        assert particle.particle_amounts('x', now=NOW) is None
        file.save({'cap': 8000, 'amounts': {str(c): n for c, n in held(c702=5).items()}, 'read': NOW - 60})
        assert particle.particle_amounts('x', now=NOW) == held(c702=5)
        assert particle.particle_amounts('x', now=NOW + particle.DAY) is None


class TestTake:
    """What Grow gives with a rune is not owned any more, however old the read of the 元素石炉 is"""

    @staticmethod
    def file(monkeypatch, tmp_path, data=None):
        file = ConfigFile('x', 'particle', folder=str(tmp_path))
        if data:
            file.save(data)
        monkeypatch.setattr(particle, 'ConfigFile', lambda config, name: file)
        return file

    def test_lowered(self, monkeypatch, tmp_path):
        file = self.file(monkeypatch, tmp_path, {
            'cap': 6000, 'read': NOW, 'amounts': {str(c): n for c, n in held(c702=100, c705=30).items()}})
        config = SimpleNamespace(is_template_config=False)
        # A rune, its particles twice, 尤尼, and more of 705 than the read had
        particle.particle_take(config, [
            ('common_item', 702, 1), ('currency', 702, 40), ('currency', 702, 40), ('currency', 2, 3000),
            ('currency', 705, 40)])
        assert particle.particle_amounts(config, now=NOW) == held(c702=20)
        # Not a new read: it is as old as it was
        assert file.load()['read'] == NOW and file.load()['cap'] == 6000

    @pytest.mark.parametrize('template, data', [
        (False, None), (False, {'cap': 6000}), (True, {'amounts': {'702': 50}})])
    def test_nothing_to_lower(self, monkeypatch, tmp_path, template, data):
        file = self.file(monkeypatch, tmp_path, data)
        before = file.load() if data else None
        particle.particle_take(SimpleNamespace(is_template_config=template), [('currency', 702, 40)])
        assert file.exists() == bool(data)
        if data:
            assert {key: file.load()[key] for key in before} == before
