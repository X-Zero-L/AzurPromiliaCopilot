"""
元素微粒 of the growth plan: how many each 星赐 rune still to give costs, against what the account holds.

The counts are read where the game shows them all, at the 元素石炉 (tasks/particle/ui.py particle_read), and kept in
config/<name>.particle.json: 'amounts' {'700': 443, ...} and 'read', the unix time of that read. What Grow gives for
runes and gear is taken off them, the time stays.
"""
import time

from module.config.config_file import ConfigFile
from tasks.planner.model import plan_load

# 地 水 火 风 冰 雷 木 光 暗
PARTICLES = tuple(range(700, 709))
DAY = 24 * 3600
# Counts of an older read are not used: 星赐 and the 元素石炉 spend them, ParticleFarm adds to them
AMOUNTS_MAX_AGE = DAY
# The Planner runs daily, an older plan is one that is no longer kept
PLAN_MAX_AGE = 3 * DAY


def particle_amounts(config, now=None):
    """
    Returns:
        dict[int, int] | None: currency id -> amount held, None if they were not read in the last day
    """
    file = ConfigFile(config, 'particle')
    if not file.exists():
        return None
    data = file.load()
    amounts = {int(k): v for k, v in (data.get('amounts') or {}).items()}
    if set(amounts) != set(PARTICLES):
        return None
    if (now or time.time()) - data.get('read', 0) > AMOUNTS_MAX_AGE:
        return None
    return amounts


def particle_take(config, refs):
    """
    Lower the counts saved by what was given since their read, else the next Planner counts it as owned again.

    Args:
        config (Config):
        refs (Iterable[tuple]): (table, id, amount) given, what is no particle is passed over
    """
    given = [(str(ident), amount) for table, ident, amount in refs if table == 'currency' and ident in PARTICLES]
    file = ConfigFile(config, 'particle')
    if not given or config.is_template_config or not file.exists():
        return
    data = file.load()
    amounts = data.get('amounts') or {}
    for key, amount in given:
        if key in amounts:
            amounts[key] = max(amounts[key] - amount, 0)
    file.save(data)


def plan_particle_need(plan, amounts):
    """
    What the plan needs, less what Grow gave for it since the Planner ran: its needs still hold that, the counts do
    not. What Grow gave a character that is not planned counts as well, until the next Planner.

    Args:
        plan (Plan):
        amounts (dict[int, int]): currency id -> amount held now

    Returns:
        dict[int, int] | None: currency id -> amount missing for the whole plan, those with nothing missing left out;
            None if nothing is known to be missing but the 星赐 of a planned character is unread
    """
    need = {}
    for item, row in plan.rows().items():
        table, currency = item
        if table == 'currency' and currency in PARTICLES:
            missing = row.need - plan.spent.get(item, 0) - amounts.get(currency, 0)
            if missing > 0:
                need[currency] = missing
    if not need and any(t.star and c.star is None for c, t in zip(plan.characters, plan.targets)):
        return None
    return need


def particle_need(config, amounts=None, now=None):
    """
    What ParticleFarm is to bring for the growth plan.

    Args:
        config (Config):
        amounts (dict[int, int] | None): The counts just read, None or {} to take the ones saved

    Returns:
        dict[int, int] | None: currency id (700 .. 708) -> amount missing; {} if the plan needs none; None if that is
            unknown: no plan, a plan older than PLAN_MAX_AGE, or no counts
    """
    plan = plan_load(config)
    if plan is None or not plan.characters or (now or time.time()) - plan.time > PLAN_MAX_AGE:
        return None
    amounts = amounts or particle_amounts(config, now=now)
    if not amounts:
        return None
    return plan_particle_need(plan, amounts)
