"""
Versions of the challenge solvers, and what else can turn a lost challenge into a won one.

A spot whose solver failed SOLVER_TRIES times waits (tasks/map/route/record.py RouteRecord) until the version of its
kind changes: the same solver on the same spot fails a fourth time too. Raise the number of a kind with every change
that can win a spot it lost before; shared code (approach, start row, squad) raises every kind it serves.
"""

# Challenge type -> version, 1 for the types not listed
# 12-22: the start row is found from wherever the game offers it (14, 16, 23, 24, 26), one herder for all Dulu (26)
# 12-24: a seed left behind is flown to again, any seed can be taken first (2). The flight as measured (2)
# 12-24: the height by where the marker is drawn, on to the chests in the air (2)
# 12-24: on the run the whole round, by the open side of the pen; on foot to Guagua from every tent (26)
# 12-24: a seed left behind is ridden to again on ground and water as well (2)
# 12-24: every roll by the barrels on the screen, released at a time (19)
# 12-24: a card whose touch was lost is touched again (35), the release counts from the age of the picture (16)
# 12-25: every roll from where the wall around the launch lets her get to, those after three stars are aimed too (19)
# 12-25: the flight is planned for the whole course and steered by where she is on the way (5)
# 12-25: a pilot that looks while it runs (24)
# 12-25: half as long between two looks, the order before the counter is read (26)
# 12-26: the pillars by the angles of the game, the far child before the challenge ends, the board inside one (14)
# 12-26: the tick on a tent is read on any ground, so an old tower with stars missing is taken down (16, 7)
# 12-26: no standing still beside an enemy whose HP bar was not seen as one (the types with a fight)
SOLVER_VERSION = {
    2: 5, 3: 2, 5: 2, 7: 2, 12: 2, 13: 2, 14: 3, 16: 4, 19: 3, 23: 3, 24: 3, 26: 4, 28: 2, 29: 2, 35: 2,
}
# Types with a fight: a higher 星识等级 is worth another try
FIGHT_TYPES = (3, 12, 13, 23, 28, 29)


def solver_version(ptype):
    """
    Args:
        ptype (int): Challenge type, the spawner of a minigame target

    Returns:
        int:
    """
    return SOLVER_VERSION.get(int(ptype), 1)
