"""
What the elites (头目) of the open world drop, against what the growth plan still lacks: materials of the gear and
元素微粒. Every elite counts the same for the quests, so this only decides which ones of them are fought.
"""
import time

from tasks.particle.plan import target_camp
from tasks.planner.model import plan_load
from tasks.planner.particle import PLAN_MAX_AGE, particle_need


def elite_lacks(config, now=None):
    """
    Returns:
        dict[tuple, int]: (table, id) -> how many the plan lacks, {} without a plan of the last days
    """
    plan = plan_load(config)
    if plan is None or (now or time.time()) - plan.time > PLAN_MAX_AGE:
        return {}
    out = {item: amount for item, amount in plan.shortfall().items() if item[0] != 'currency'}
    out.update((('currency', currency), amount) for currency, amount in (particle_need(config, now=now) or {}).items())
    return out


def elite_needed(target, boss, lacks):
    """
    Args:
        target (RouteTarget): The elite on a route
        boss (WorldBoss): The same
        lacks (dict[tuple, int]): elite_lacks()

    Returns:
        dict[tuple, float]: (table, id) of a drop the plan lacks -> share of what a fight gives that is needed
    """
    gives = {(table, ident): amount for table, ident, amount in boss.drops}
    camp = target_camp(target)
    if camp is not None:
        gives.update((('currency', currency), amount) for currency, amount in camp.yield_of().items())
    return {item: min(lacks[item] / amount, 1.) for item, amount in gives.items() if amount and lacks.get(item, 0) > 0}
