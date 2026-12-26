"""
T05 变身菜鸡: the way through the seeds.

The chick runs, falls off every edge unhurt, and the flight button spreads her leaves: she rises to a fixed height over
the place she stood on and stays there, slowly to be steered. The second tap folds them, she drops. So half of the seeds
stand on roofs or in the air, three above each other where the game wants her to take off.
"""
import heapq
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple

import numpy as np

from tasks.explore.minigames.chick_field import BODY, CELL, CLEAR, STEP, field

# Metres a second on the ground and with her leaves spread: 142 and 86 strides of 12-13..12-21
RUN = 5.7
GLIDE = 2.5
# Metres the flight button lifts her, and seconds until she is there
LIFT = 7.
LIFT_TIME = 2.6
# Seconds from the tap until her leaves fold by themselves: 35 to 39 in two flights without a second tap
FLIGHT = 33.
# Metres a second she drops, and seconds until she runs again
DROP = 8.
LAND = .4
# Seconds to stop at a place
STOP = .3
# The middle of her body over her feet. A seed is taken from this far
MIDDLE = .6
REACH = 1.2
# What a metre beside a wall or an edge counts, and one from which she can fall where no way on foot leads out
CLOSE, PIT = 2., 6.
# So much down to the next cell she slides, whatever is uphill of her
SLIDE = .15
MOVES = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]


@dataclass(frozen=True)
class Step:
    """
    `how`: run, lift, glide, fold. `points`: (x, z, feet, lowest, highest) of the corners, the last two of the floor
    since the corner before, or where she takes off or folds her leaves. `height`: of her feet at its end
    """
    how: str
    points: tuple
    height: float


class Move(NamedTuple):
    """
    `node`: where it ends, ('ground', node) or ('air', cell, level). `seeds`: bits of what it takes, `after`: seconds
    until she takes off
    """
    seconds: float
    node: tuple
    seeds: int
    steps: tuple
    after: float = None


class Way:
    """What the search keeps of a way so far"""

    def __init__(self, time, node, left, up=0., before=None, move=None):
        self.time, self.node, self.left = time, node, left
        # When she took off, in the air
        self.up = up
        self.before, self.move = before, move

    def go(self, move):
        up = self.up if move.after is None else self.time + move.after
        return Way(self.time + move.seconds, move.node, self.left & ~move.seeds, up, self, move)

    @property
    def steps(self):
        """
        Returns:
            list[tuple]: (how, from, to, height, bits of the seeds that count after it)
        """
        out, way = [], self
        while way.move is not None:
            took = way.move.seeds & way.before.left
            out.append([(*s, took if s is way.move.steps[-1] else 0) for s in way.move.steps])
            way = way.before
        return [s for steps in reversed(out) for s in steps]


class Ways:
    """
    The least ways over the floors and through the air of a course.

    A node of the ground is a cell and one of its floors, a node of the air a cell at one height.

    Args:
        things: (x, z, height) of who stands on the course and is not in its data
    """

    def __init__(self, field, things=()):
        self.field = field
        f = field
        self.size = f.rows * f.columns
        layers = self.layers = f.layers
        used = np.flatnonzero(~f.none.ravel())
        # Of each node its cell, and the nodes of a cell by layer
        self.cells = (used // layers).astype(np.int32)
        self.floors = f.floors.ravel()[used]
        nodes = np.full(self.size * layers, -1)
        nodes[used] = np.arange(len(used))
        nodes = self.nodes = nodes.reshape(f.rows, f.columns, layers)
        # Where all of her has room at the height of a floor
        fits = self.fits = np.stack([self._fits(f.floors[:, :, k]) for k in range(layers)], 2) & ~f.none
        self.next = []
        for dj, di in MOVES:
            to = np.full(nodes.shape, -1)
            for k in range(layers):
                # The neighbour's floor she comes to from this one
                floors = np.roll(f.floors, (-dj, -di), (0, 1))
                none = np.roll(f.none, (-dj, -di), (0, 1))
                roof = np.roll(f.ceilings, (-dj, -di), (0, 1))
                free = np.roll(fits, (-dj, -di), (0, 1))
                there = np.roll(nodes, (-dj, -di), (0, 1))
                y = f.floors[:, :, k:k + 1]
                can = ~none & (floors <= y + STEP)
                layer = np.where(can.any(2), layers - 1 - can[:, :, ::-1].argmax(2), -1)
                at = np.maximum(layer, 0)[..., None]

                def take(values, at=at):
                    return np.take_along_axis(values, at, 2)[..., 0]

                # Down an edge or a steep bank her middle has to have room, on the same floor all of her
                falls = take(floors) < y[..., 0] - SLIDE
                ok = (layer >= 0) & ~f.none[:, :, k] & (take(roof) >= y[..., 0] + BODY) & (falls | take(free))
                to[:, :, k] = np.where(ok, take(there), -1)
            if dj:
                to[-1 if dj > 0 else 0] = -1
            if di:
                to[:, -1 if di > 0 else 0] = -1
            self.next.append(to.ravel()[used])
        self.costs = [CELL * math.hypot(*m) for m in MOVES]
        clear = np.stack([self._fits(f.floors[:, :, k], f.clear, edge=1.) for k in range(layers)], 2)
        self.weight = np.where(clear.ravel()[used], 1., CLOSE)
        self.back = [self._reverse(table) for table in self.next]
        # What stands in the way and is not in the data: (cells, height)
        self.blocks = []
        self._grounds, self._skies, self._tables, self._free = {}, {}, {}, {}
        # Of the planner: its moves, and its places in the air
        self.known, self.goals = {}, {}
        for x, z, height in things:
            self.block((x, z), height, radius=.7)
            near = np.hypot(*(np.subtract(f.place(divmod(self.cells, f.columns)), [[x], [z]]))) < .7 + CLEAR
            self.weight[near & (np.abs(self.floors - height) < 1.5)] = CLOSE
        self.keep()

    @staticmethod
    def _reverse(table):
        """Where a step comes from: the nodes sorted by where they lead, and where those of each node begin"""
        sources = np.flatnonzero(table >= 0)
        order = np.argsort(table[sources], kind='stable')
        return sources[order], np.searchsorted(table[sources][order], np.arange(len(table) + 1))

    def toward(self, begin):
        """
        Args:
            begin: Metres still to go from each node, inf for most

        Returns:
            np.ndarray: The least metres to go from each node, first on foot
        """
        dist = np.asarray(begin, float).copy()
        front = np.flatnonzero(np.isfinite(dist))
        while len(front):
            changed = []
            for (sources, first), cost in zip(self.back, self.costs):
                many = first[front + 1] - first[front]
                at = np.repeat(first[front] - np.concatenate([[0], np.cumsum(many)[:-1]]), many) + np.arange(many.sum())
                via, to = sources[at], np.repeat(front, many)
                far = dist[to] + cost * self.weight[to]
                better = far < dist[via] - 1e-6
                via, far = via[better], far[better]
                order = np.argsort(-far, kind='stable')
                dist[via[order]] = far[order]
                changed.append(via)
            front = np.unique(np.concatenate(changed))
        return dist

    def avoid(self, home):
        """Ways beside a fall to where she does not come home from on foot are taken only where there is no other."""
        f = self.field
        falls = np.zeros(len(self.cells), bool)
        for table in self.next:
            falls |= home & (table >= 0) & ~home[table]
        beside = np.zeros(self.size, bool)
        beside[self.cells[falls]] = True
        beside = beside.reshape(f.rows, f.columns)
        near = np.any([np.roll(beside, step, (0, 1)) for step in f.clear], axis=0)
        self.weight = np.where(near.ravel()[self.cells] & home, PIT, self.weight)

    def keep(self):
        """What is known now is where `unblock` goes back to."""
        self.kept = ([t.copy() for t in self.next], list(self.blocks), dict(self._grounds), dict(self._skies),
                     dict(self._tables), dict(self._free), dict(self.known), dict(self.goals))

    def unblock(self):
        tables, blocks, *known = self.kept
        self.next, self.blocks = [t.copy() for t in tables], list(blocks)
        self._grounds, self._skies, self._tables, self._free, self.known, self.goals = map(dict, known)

    @property
    def changed(self):
        """If something was blocked since `keep`"""
        return len(self.blocks) > len(self.kept[1])

    def forget_moves(self):
        """The planner has to find its moves again, over the same ways."""
        self.known = {}
        self.kept = *self.kept[:6], {}, self.kept[7]

    def block(self, point, height, radius=.4):
        """
        Something stands there that is not in the data. All ways that do not lead there stay known: to find them again
        takes seconds in which she stands still.
        """
        f = self.field
        rows, columns = np.indices((f.rows, f.columns))
        x, z = f.place((rows, columns))
        gap = np.hypot(x - point[0], z - point[1]).ravel()
        there = (gap[self.cells] <= radius) & (np.abs(self.floors - height) < 1.5)
        cuts = []
        for table in self.next:
            # Who is in it already comes out on the short way
            cut = np.flatnonzero((table >= 0) & there[table] & ~(there & (gap[self.cells[table]] > gap[self.cells])))
            cuts.append((cut, table[cut]))
            table[cut] = -1
        inside = np.flatnonzero(gap <= radius)
        self.blocks.append((inside, height))
        grounds = {start for start, (_, parent) in self._grounds.items()
                   if any((parent[to] == via).any() for via, to in cuts)}
        skies = {key for key, (dist, _) in self._skies.items()
                 if self._stops(height, key[1]) and np.isfinite(dist[inside]).any()}
        for known, lost in ((self._grounds, grounds), (self._skies, skies),
                            (self._free, [y for y in self._free if self._stops(height, y)]),
                            (self._tables, [y for y in self._tables if self._stops(height, y)])):
            for key in list(lost):
                del known[key]
        self.known = {key: moves for key, moves in self.known.items()
                      if not any(how == 'run' and at in grounds or how == 'glide' and (at, y) in skies
                                 for move in moves for how, at, _, y in move.steps)}
        self.goals = {key: found for key, found in self.goals.items() if (found[0], key[1] * LEVEL) not in skies}

    @staticmethod
    def _stops(height, y):
        """If something at a height is in the way of her in the air"""
        return abs(y - height) < 2.

    def _fits(self, heights, body=None, edge=math.inf):
        """
        Returns:
            np.ndarray: bool (rows, columns), all of her has room where her feet are at these heights, and there is no
                fall of more than `edge`
        """
        f = self.field
        out = np.ones(heights.shape, bool)
        for dj, di in body or f.body:
            floors, roof, none = (np.roll(v, (dj, di), (0, 1)) for v in (f.floors, f.ceilings, f.none))
            can = ~none & (floors <= heights[..., None] + STEP)
            layer = np.where(can.any(2), f.layers - 1 - can[:, :, ::-1].argmax(2), -1)
            top = np.take_along_axis(roof, np.maximum(layer, 0)[..., None], 2)[..., 0]
            out &= (layer >= 0) & (top >= heights + BODY)
            if edge < math.inf:
                out &= np.take_along_axis(floors, np.maximum(layer, 0)[..., None], 2)[..., 0] > heights - edge
        return out

    def _spread(self, start, tables, weight, begin=0.):
        """Least metres from a node, or several with metres gone before, to all, and the node each is reached from."""
        dist = np.full(len(tables[0]), np.inf)
        parent = np.full(len(tables[0]), -1)
        front, marks = np.atleast_1d(start), np.zeros(len(tables[0]), bool)
        dist[front] = begin
        while len(front):
            for table, cost in zip(tables, self.costs):
                to = table[front]
                ok = to >= 0
                to, via = to[ok], front[ok]
                far = dist[via] + cost * weight[to]
                better = far < dist[to] - 1e-6
                to, via, far = to[better], via[better], far[better]
                # The last write of a node stays: the nearest one
                if tables is self.next:
                    # Two floors of a cell may lead to the same one beside it
                    order = np.argsort(-far, kind='stable')
                    to, via, far = to[order], via[order], far[order]
                dist[to], parent[to] = far, via
                marks[to] = True
            front = np.flatnonzero(marks)
            marks[front] = False
        return dist.astype(np.float32), parent.astype(np.int32)

    def node(self, point, height):
        """The node of the floor under a place, None without one."""
        f = self.field
        j, i = f.cell(point)
        can = np.flatnonzero(~f.none[j, i] & (f.floors[j, i] <= height + STEP))
        return None if not len(can) else int(self.nodes[j, i, can[-1]])

    def height(self, node):
        return float(self.floors[node])

    def ground(self, start):
        if start not in self._grounds:
            self._grounds[start] = self._spread(start, self.next, self.weight)
        return self._grounds[start]

    def free(self, height):
        """bool (rows, columns), where she can be in the air"""
        if height not in self._free:
            free = self.field.air(height)
            for inside, y in self.blocks:
                if self._stops(y, height):
                    free.ravel()[inside] = False
            self._free[height] = free
        return self._free[height]

    def table(self, height):
        """
        Returns:
            tuple[list, np.ndarray]: The neighbours of each cell in the air by direction, and what a metre there counts
        """
        if height in self._tables:
            return self._tables[height]
        free = self.free(height)
        weight = np.where(self.field.wide(free, self.field.clear), 1., CLOSE).ravel()
        nodes = np.arange(self.size).reshape(free.shape)
        tables = []
        for dj, di in MOVES:
            to = np.where(np.roll(free, (-dj, -di), (0, 1)), np.roll(nodes, (-dj, -di), (0, 1)), -1)
            if dj:
                to[-1 if dj > 0 else 0] = -1
            if di:
                to[:, -1 if di > 0 else 0] = -1
            tables.append(to.ravel())
        self._tables[height] = tables, weight
        return self._tables[height]

    def sky(self, cell, height):
        if (cell, height) not in self._skies:
            self._skies[cell, height] = self._spread(cell, *self.table(height))
        return self._skies[cell, height]

    def straight(self, node, point, tables, weight, cells):
        """
        Straight from a node to a place.

        Returns:
            int: The node she ends on, None if something is in the way
        """
        f = self.field
        at = divmod(int(cells[node]), f.columns)
        begin = f.place(at)
        steps = max(1, math.ceil(math.dist(begin, point) / CELL * 3))
        for n in range(1, steps + 1):
            cell = f.cell((begin[0] + (point[0] - begin[0]) * n / steps, begin[1] + (point[1] - begin[1]) * n / steps))
            if cell == at:
                continue
            node = int(tables[MOVES.index((cell[0] - at[0], cell[1] - at[1]))][node])
            if node < 0 or weight[node] > 1.:
                return None
            at = cell
        return node

    def corners(self, parent, node, tables, weight, cells):
        """
        The way from the start to a node with as few turns as there can be.

        Returns:
            list[tuple]: Nodes after the start, each with all nodes since the one before
        """
        nodes = []
        while node >= 0:
            nodes.append(node)
            node = int(parent[node])
        nodes.reverse()
        out, at = [], 0
        while at < len(nodes) - 1:
            to = at + 1
            # Twice as far while it goes straight, then back by halves
            jump = 4
            while jump:
                far = min(to + jump, len(nodes) - 1)
                place = self.field.place(divmod(int(cells[nodes[far]]), self.field.columns))
                if far > to and self.straight(nodes[at], place, tables, weight, cells) == nodes[far]:
                    to, jump = far, jump * 2
                else:
                    jump //= 2
            out.append((nodes[to], nodes[at:to + 1]))
            at = to
        return out


# Heights she flies at are kept in steps of this many metres
LEVEL = .5
# Seconds it takes to come back to a group of seeds
BACK = 5.
# Metres beside her way she may be
ASIDE = .4
# Seconds before her leaves fold in which she is over a floor
LEAVE = 6.
# Seconds a take-off beside a wall counts more, and a landing beside an edge
TIGHT, EDGE = 1.5, 4.
# Every how many cells she may take off
COARSE = 3
# Floors looked at for a way over more than one of them
BEYOND = 12
# What the kept hops were made with, and the mark for no way
MOVED = RUN, GLIDE, LIFT, LIFT_TIME, DROP, LAND, REACH, CLOSE, PIT, TIGHT
NEVER = 65535


class Planner:
    """
    Args:
        field (Field): The floors of the course
        seeds: (x, z, height over the challenge) of all seeds
        things: The same of who stands there
        home: The place (x, z) she starts at
    """

    def __init__(self, field, seeds, things=(), lift=LIFT, home=(0., 0.)):
        self.field, self.seeds, self.lift = field, tuple(seeds), lift
        self.layers = field.layers
        self.ways = Ways(field, things)
        begin = np.full(len(self.ways.cells), np.inf)
        begin[self.ways.node(home, 1.)] = 0.
        self.ways.avoid(np.isfinite(self.ways.toward(begin)))
        self.low = [self._beside(s) for s in seeds]
        # Where she falls past those that no floor is near enough to
        self.past = [self._past(s) if low is None else None for s, low in zip(seeds, self.low)]
        self.groups = self._groups()
        self.far = {}
        # From how far each seed is planned to be taken
        self.planned = [REACH - .05] * len(seeds)
        self.reach = list(self.planned)
        # Bits of the seeds without a way from the start, see first()
        self.never = 0
        # Cells beside an edge by height, and those she did not come down on in this round
        self.edges, self.lost = {}, np.zeros(self.ways.size, bool)
        f = field
        # Where she can take off, and at which level she flies then
        cells = np.zeros((f.rows, f.columns), bool)
        cells[::COARSE, ::COARSE] = True
        spots = set(np.flatnonzero(cells.ravel()).tolist())
        spots |= {self.cell(n) for n in self.low if n is not None}
        self.rises = {}
        for cell in sorted(spots):
            for node in self.ways.nodes.reshape(-1, self.layers)[cell]:
                level = None if node < 0 else self._rise(cell, self.height(node))
                if level is not None:
                    self.rises[int(node)] = level
        self.takeoffs = np.array(sorted(self.rises), int)
        by = {}
        for node, level in self.rises.items():
            by.setdefault(level, []).append(node)
        self.by_level = {k: np.array(v) for k, v in by.items()}
        # Seconds more for a take-off beside a wall
        self.tight = {k: (self.ways.weight[v] > 1) * TIGHT for k, v in self.by_level.items()}
        if field.hops:
            self.far = self._kept(field.hops)

    def _groups(self):
        """The seeds that are taken together, as bits: rows and stacks"""
        out = []
        for q, (x, z, y) in enumerate(self.seeds):
            near = [g for g in out if any(g >> p & 1 and math.dist((x, z), s[:2]) < 6 and abs(y - s[2]) < 3.5
                                          for p, s in enumerate(self.seeds))]
            out = [g for g in out if g not in near] + [sum(near) | 1 << q]
        return out

    def _worth(self, way):
        """What the ways are told by: a group left half full costs the way back."""
        return way.time + BACK * sum(way.left & g != 0 for g in self.groups)

    def _beside(self, seed):
        """The node on the ground a seed is taken from: under it, or as near as there is room."""
        best = None
        reach = math.ceil(REACH / CELL)
        j0, i0 = self.field.cell(seed)
        for j in range(max(j0 - reach, 0), min(j0 + reach + 1, self.field.rows)):
            for i in range(max(i0 - reach, 0), min(i0 + reach + 1, self.field.columns)):
                for k in range(self.layers):
                    y = self.field.floors[j, i, k]
                    if self.field.none[j, i, k] or abs(seed[2] - y - MIDDLE) > REACH:
                        continue
                    if self.field.ceilings[j, i, k] < y + BODY:
                        continue
                    node = int(self.ways.nodes[j, i, k])
                    if not any(t[node] >= 0 for t in self.ways.next):
                        continue
                    gap = math.dist((*self.field.place((j, i)), y + MIDDLE), seed)
                    if gap < REACH and (best is None or gap < best[0]):
                        best = gap, node
        return None if best is None else best[1]

    def _past(self, seed):
        """
        Returns:
            int | None: The cell nearest to a seed in which she falls past it with nothing in between
        """
        f, (x, z, y) = self.field, seed
        layer = f.under(y + REACH)
        cx, cz = f.place(np.indices(layer.shape))
        gap = np.hypot(cx - x, cz - z)
        falls = ((layer >= 0) & (f._take(f.floors, layer) < y - MIDDLE - .5)
                 & (f._take(f.ceilings, layer) > y + BODY + REACH))
        gap = np.where(falls & self._room(y - MIDDLE), gap, np.inf).ravel()
        cell = int(np.argmin(gap))
        return cell if gap[cell] < REACH - .15 else None

    def _room(self, y):
        return self.ways.free(round(y / LEVEL) * LEVEL)

    def _rise(self, cell, floor):
        """The level she flies at after a take-off, None if there is something over her."""
        j, i = divmod(cell, self.field.columns)
        for dj, di in self.field.body:
            a, b = j + dj, i + di
            if not (0 <= a < self.field.rows and 0 <= b < self.field.columns):
                return None
            f = self.field.floors[a, b]
            over = self.field.ceilings[a, b][~self.field.none[a, b] & (f <= floor + STEP)]
            if not len(over) or over[-1] < floor + self.lift + BODY:
                return None
        return round((floor + self.lift) / LEVEL)

    def taken(self, x, z, low, high):
        """The seeds (bits) she takes going up or down at a place."""
        top = high + MIDDLE + REACH * .7
        return sum(1 << q for q, s in enumerate(self.seeds) if low - .4 <= s[2] <= top
                   and math.dist(s[:2], (x, z)) < REACH * .75)

    def flown(self, q, level):
        """Metres beside a seed she may be when she flies by at a level, None if that is too high or too low."""
        up = abs(self.seeds[q][2] - level * LEVEL - MIDDLE)
        side = math.sqrt(max(self.reach[q] ** 2 - up ** 2, 0.)) - ASIDE
        return side if side >= 0 else None

    def closer(self, q):
        """A seed was not taken where it was planned to be: nearer to it the next time, if there is such a way."""
        least = min((abs(self.seeds[q][2] - level * LEVEL - MIDDLE) for level in self.by_level), default=0.)
        reach = max(self.reach[q] - .2, math.hypot(least, ASIDE) + .01)
        if reach < self.reach[q]:
            self.reach[q] = reach
            self.ways.forget_moves()

    def _moves(self, node):
        """
        Returns:
            list[Move]: All ways from a node that take at least one seed more, whatever is left
        """
        known = self.ways.known
        if node not in known:
            moves = self._ground(node[1]) if node[0] == 'ground' else self._air(*node[1:])
            known[node] = sorted(moves, key=lambda m: m.seconds)
        return known[node]

    def _spot(self, cell):
        return self.field.place(divmod(cell, self.field.columns))

    def _seed_cell(self, q):
        return int(np.ravel_multi_index(self.field.cell(self.seeds[q]), (self.field.rows, self.field.columns)))

    def _fold(self, cell, y):
        """
        Returns:
            tuple[int, float, int]: The node she drops to, the seconds and the seeds she takes, None without a floor
        """
        node = self.ways.node(self._spot(cell), y)
        if node is None or self.lost[cell]:
            return None
        end = self.height(node)
        return node, (y - end) / DROP + LAND + self._edge(cell, y) * EDGE, self.taken(*self._spot(cell), end, y)

    def _edge(self, cell, y):
        """If she comes down on another floor a step beside a cell."""
        if y not in self.edges:
            f = self.field
            under = f.under(y)
            floors = np.where(under < 0, -99., f._take(f.floors, under))
            self.edges[y] = np.any([np.abs(np.roll(floors, move, (0, 1)) - floors) > 1. for move in MOVES], 0).ravel()
        return self.edges[y][cell]

    def missed(self, *points, radius=.4):
        """
        She folded her leaves there and came down on another floor, or was shut in there: not there again in this round.
        """
        cells = self.field.place(np.indices((self.field.rows, self.field.columns)))
        for point in points:
            self.lost |= (np.hypot(*np.subtract(cells, np.reshape(point, (2, 1, 1)))) < radius).ravel()
        self.ways.forget_moves()

    def reopen(self):
        """
        No way is left: what was blocked and where she missed a landing may be tried again. To the last seed of 20010
        leads one landing, and once she had slipped off it she went up and down for the rest of the round.
        """
        if self.ways.changed:
            self.ways.unblock()
        if self.lost.any():
            self.lost[:] = False
            self.ways.forget_moves()

    @staticmethod
    def _over(node):
        return node[1], node[2] * LEVEL

    def _glides(self, at, level):
        y = level * LEVEL
        dist, _ = self.ways.sky(at, y)
        for q in range(len(self.seeds)):
            side = self.flown(q, level)
            if side is not None:
                cell = self._near(dist, self._seed_cell(q), side)
                if cell is not None:
                    yield Move(dist[cell] / GLIDE, ('air', cell, level), 1 << q, (('glide', at, cell, y),))
            elif self._under(q, y) is not None:
                cell, seeds = self._under(q, y)
                down = self._fold(cell, y) if np.isfinite(dist[cell]) else None
                if down is not None and down[2] | seeds:
                    yield Move(dist[cell] / GLIDE + down[1], ('ground', down[0]), down[2] | seeds,
                               (('glide', at, cell, y), ('fold', cell, cell, self.height(down[0]))))

    def _under(self, q, y):
        """
        Returns:
            tuple[int, int] | None: The cell over which she folds her leaves at a height for a seed, and the seed
                (bit) if she takes it on the way down, None if she is not over it
        """
        if self.low[q] is not None:
            return (self.cell(self.low[q]), 0) if self.height(self.low[q]) < y else None
        return (self.past[q], 1 << q) if self.past[q] is not None and self.seeds[q][2] - MIDDLE < y else None

    def _air(self, at, level):
        yield from self._glides(at, level)
        y = level * LEVEL
        down = self._fold(at, y)
        if down is None:
            return
        node, seconds, took = down
        fold = 'fold', at, at, self.height(node)
        if took:
            yield Move(seconds, ('ground', node), took, (fold,))
        for move in self._moves(('ground', node)):
            yield Move(seconds + move.seconds, move.node, took | move.seeds, (fold, *move.steps),
                       None if move.after is None else seconds + move.after)

    def _ground(self, at):
        moves = self._known_direct(at)
        taken = 0
        for move in moves:
            taken |= move.seeds
        yield from moves
        # What is too high for one flight. That she can have one seed of a group from here says nothing of the others:
        # down in a pit it was one she had long taken, and to the last four there was "no way" for a minute (10105)
        for g, seeds in enumerate(self.groups):
            seeds &= ~taken
            hop = self._hop(at, g) if seeds else None
            if hop is None or hop.node[1] == at:
                continue
            for move in self._known_direct(hop.node[1]):
                if move.seeds & seeds:
                    yield Move(hop.seconds + move.seconds, move.node, hop.seeds | move.seeds, (*hop.steps, *move.steps),
                               hop.after if move.after is None else hop.seconds + move.after)

    def _known_direct(self, at):
        known = self.ways.known
        if ('direct', at) not in known:
            known['direct', at] = list(self._direct(at))
        return known['direct', at]

    def _direct(self, at):
        ways = self.ways
        dist, _ = ways.ground(at)
        for q, node in enumerate(self.low):
            if node is not None and np.isfinite(dist[node]):
                yield Move(dist[node] / RUN + STOP, ('ground', node), 1 << q, (('run', at, node, self.height(node)),))
        lows = [n for n in self.low if n is not None]
        flights = {}
        # From where she stands, whatever that place is
        level = self._rise(self.cell(at), self.height(at))
        if level is not None and at not in self.rises:
            y, cell = level * LEVEL, self.cell(at)
            took = self.taken(*self._spot(cell), self.height(at), self.height(at) + self.lift)
            for move in self._glides(cell, level):
                steps = ('lift', at, at, y), *move.steps
                yield Move(LIFT_TIME + move.seconds, move.node, took | move.seeds, steps, 0.)
        for level, nodes in self.by_level.items():
            far = dist[nodes]
            if not np.isfinite(far).any():
                continue
            y = level * LEVEL
            # The stacks: what the take-off itself takes
            for n in np.flatnonzero(np.isfinite(far) & np.isin(nodes, lows)):
                node = int(nodes[n])
                after = far[n] / RUN + STOP
                took = self.taken(*self._spot(self.cell(node)), self.height(node), self.height(node) + self.lift)
                yield Move(after + LIFT_TIME, ('air', self.cell(node), level), took,
                           (('run', at, node, self.height(node)), ('lift', node, node, y)), after)
            for q, low in enumerate(self.low):
                side = self.flown(q, level)
                fly, under = side is not None, self._under(q, y)
                if not fly and (under is None or low is not None and np.isfinite(dist[low])):
                    continue
                aim = (self._seed_cell(q), level, side) if fly else (under[0], level, *(0.,) * (under[1] > 0))
                goal, back = self._back(*aim)
                if goal is None:
                    continue
                total = far / RUN + back + self.tight[level]
                n = int(np.argmin(total))
                if np.isfinite(total[n]):
                    flights.setdefault(q, []).append((total[n], level, fly, goal, int(nodes[n]), far[n] / RUN + STOP))
        for q, found in flights.items():
            # A few heights are enough
            for seconds, level, fly, goal, node, after in sorted(found)[:4]:
                y = level * LEVEL
                took = self.taken(*self._spot(self.cell(node)), self.height(node), self.height(node) + self.lift)
                seconds += STOP + LIFT_TIME
                steps = (('run', at, node, self.height(node)), ('lift', node, node, y),
                         ('glide', self.cell(node), goal, y))
                if fly:
                    yield Move(seconds, ('air', goal, level), took | 1 << q, steps, after)
                    continue
                down = self._fold(goal, y)
                past = self._under(q, y)[1]
                if down is not None and down[2] | past:
                    yield Move(seconds + down[1], ('ground', down[0]), took | down[2] | past,
                               (*steps, ('fold', goal, goal, self.height(down[0]))), after)

    def _far(self, g):
        """
        The way to a group of seeds with one flight more than it takes, that ends on a floor nearer to it.

        Returns:
            np.ndarray, np.ndarray: For each take-off place the seconds from the tap until she has the first seed of the
                group, and the cell she lands on
        """
        ways, f = self.ways, self.field
        if g in self.far:
            return self.far[g]
        begin = np.full(len(ways.cells), np.inf)
        for q in range(len(self.seeds)):
            if not self.groups[g] >> q & 1:
                continue
            if self.low[q] is not None:
                begin[self.low[q]] = 0.
            for level, nodes in self.by_level.items():
                side = self.flown(q, level)
                if side is not None:
                    goal, back = self._back(self._seed_cell(q), level, side)
                    if goal is not None:
                        begin[nodes] = np.minimum(begin[nodes], (back + LIFT_TIME) * RUN)
        near = ways.toward(begin) / RUN
        out, lands = np.full(len(ways.cells), np.inf), np.zeros(len(ways.cells), int)
        for level, nodes in self.by_level.items():
            y = level * LEVEL
            under = f.under(y).ravel()
            floors = ways.nodes.reshape(-1, self.layers)[np.arange(ways.size), np.maximum(under, 0)]
            ok = ways.free(y).ravel() & (under >= 0) & (floors >= 0)
            seconds = np.where(ok, near[floors] + (y - ways.floors[floors]) / DROP + LAND, np.inf)
            cells = np.flatnonzero(np.isfinite(seconds))
            if not len(cells):
                continue
            dist, parent = ways._spread(cells, *ways.table(y), begin=seconds[cells] * GLIDE)
            out[nodes] = dist[ways.cells[nodes]] / GLIDE + LIFT_TIME + self.tight[level]
            goal = ways.cells[nodes]
            while (parent[goal] >= 0).any():
                goal = np.where(parent[goal] >= 0, parent[goal], goal)
            lands[nodes] = goal
        # Kept when something blocks a way: that changes little
        self.far[g] = out[self.takeoffs], lands[self.takeoffs]
        return self.far[g]

    def hops(self):
        """
        Returns:
            dict: `_far` of all groups as whole numbers, to be kept with the floors: it takes longer than all else
        """
        found = [self._far(g) for g in range(len(self.groups))]
        seconds = np.array([s for s, _ in found])
        seconds = np.where(np.isfinite(seconds), np.round(np.minimum(seconds, 600) * 100), NEVER)
        return {'groups': np.array(self.groups, np.int64), 'takeoffs': self.takeoffs.astype(np.int32),
                'moves': np.array(MOVED), 'lands': np.array([c for _, c in found], np.int32),
                'seconds': seconds.astype(np.uint16)}

    def _kept(self, hops):
        """`hops` that were made for this very course"""
        same = (hops['groups'].tolist() == self.groups and hops['moves'].tolist() == list(MOVED)
                and np.array_equal(hops['takeoffs'], self.takeoffs))
        if not same:
            return {}
        seconds = np.where(hops['seconds'] == NEVER, np.inf, hops['seconds'] / 100.)
        return dict(enumerate(zip(seconds, hops['lands'])))

    def _hop(self, at, g):
        """
        Returns:
            Move | None: To a floor from which a group of seeds can be reached, without a seed
        """
        dist = self.ways.ground(at)[0]
        far, lands = self._far(g)
        total = np.where(self.lost[lands], np.inf, dist[self.takeoffs] / RUN + far)
        n = int(np.argmin(total)) if len(total) else -1
        if n < 0 or not np.isfinite(total[n]):
            return None
        node, goal = int(self.takeoffs[n]), int(lands[n])
        y = self.rises[node] * LEVEL
        down = self._fold(goal, y)
        if down is None:
            return None
        after = dist[node] / RUN + STOP
        glide = self.ways.sky(self.cell(node), y)[0][goal] / GLIDE
        if LIFT_TIME + glide > FLIGHT:
            return None
        took = self.taken(*self._spot(self.cell(node)), self.height(node), self.height(node) + self.lift)
        return Move(after + LIFT_TIME + glide + down[1], ('ground', down[0]), took | down[2],
                    (('run', at, node, self.height(node)), ('lift', node, node, y),
                     ('glide', self.cell(node), goal, y), ('fold', goal, goal, self.height(down[0]))), after)

    def start(self, point, height, flying=False):
        """
        Returns:
            tuple | None: The node of the search she is at, or the nearest she can leave: readings end in walls too
        """
        f, ways = self.field, self.ways
        j0, i0 = f.cell(point)
        cells = [(math.hypot(j - j0, i - i0), j, i) for j in range(max(j0 - 6, 0), min(j0 + 7, f.rows))
                 for i in range(max(i0 - 6, 0), min(i0 + 7, f.columns))]
        level = round(height / LEVEL)
        closed, nearest = np.zeros(len(ways.cells), bool), None
        for _, j, i in sorted(cells):
            if flying:
                if ways.free(level * LEVEL)[j, i]:
                    return 'air', j * f.columns + i, level
                continue
            node = ways.node(f.place((j, i)), height)
            if node is None or self.height(node) < height - 1.5 or closed[node]:
                continue
            nearest = node if nearest is None else nearest
            # A crack in the ground beside her is no way out
            reached = np.isfinite(ways.ground(node)[0])
            if (self._rise(self.cell(node), self.height(node)) is not None or reached[self.takeoffs].any()
                    or any(n is not None and reached[n] for n in self.low)):
                return 'ground', node
            closed |= reached
        return None if nearest is None else ('ground', nearest)

    def first(self, point):
        """
        Returns:
            Way: From a place at the challenge through all seeds
        """
        # Of an earlier round
        self.ways.unblock()
        if self.reach != self.planned or self.lost.any():
            self.reach = list(self.planned)
            self.lost[:] = False
            self.ways.forget_moves()
        node = self.start(point, .5)
        if node is None:
            return None
        # Later there is no time for it
        self.hops()
        way = self.search(node, beam=10)
        self.never = way.left
        self.ways.keep()
        return way

    def height(self, node):
        return self.ways.height(node)

    def cell(self, node):
        return int(self.ways.cells[node])

    def reached(self, point):
        """
        Returns:
            np.ndarray: bool per node, all floors she can come to from a place on the ground
        """
        ways, f = self.ways, self.field
        start = np.array([ways.node(point, 1.)])
        seen, flown = np.zeros(len(ways.cells), bool), {}
        while len(start):
            seen |= np.isfinite(ways._spread(start, ways.next, ways.weight)[0])
            new = np.zeros(seen.shape, bool)
            for level, nodes in self.by_level.items():
                y = level * LEVEL
                sky = flown.setdefault(level, np.zeros(ways.size, bool))
                cells = np.unique(ways.cells[nodes[seen[nodes]]])
                cells = cells[~sky[cells]]
                if len(cells):
                    sky |= np.isfinite(ways._spread(cells, *ways.table(y))[0])
                under = f.under(y).ravel()
                over = np.flatnonzero(sky & (under >= 0))
                new[ways.nodes.reshape(-1, self.layers)[over, under[over]]] = True
            start = np.flatnonzero(new & ~seen)
        return seen

    def _near(self, dist, cell, reach=REACH * .7):
        """The reached cell nearest to one that has no room itself."""
        if np.isfinite(dist[cell]):
            return cell
        f = self.field
        j, i = divmod(cell, f.columns)
        r = int(reach / CELL)
        best = None
        for a in range(max(j - r, 0), min(j + r + 1, f.rows)):
            for b in range(max(i - r, 0), min(i + r + 1, f.columns)):
                gap = math.hypot(a - j, b - i)
                if gap * CELL <= reach and np.isfinite(dist[a * f.columns + b]) and (best is None or gap < best[0]):
                    best = gap, a * f.columns + b
        return None if best is None else best[1]

    def _back(self, cell, level, reach=REACH * .7):
        """The free cell at a cell and a level, and the seconds to glide there from all take-off places of the level."""
        known, key = self.ways.goals, (cell, level, reach)
        if key not in known:
            y = level * LEVEL
            goal = self._near(np.where(self.ways.free(y).ravel(), 0., np.inf), cell, reach)
            nodes = self.by_level[level]
            back = None if goal is None else self.ways.sky(goal, y)[0][self.ways.cells[nodes]] / GLIDE
            known[key] = goal, back
        return known[key]

    def steps(self, way):
        """
        Returns:
            list[tuple[Step, int]]: What to do for a way that was found, and the seeds (bits) that should count by it
        """
        out = []
        place = lambda cell: self.field.place(divmod(cell, self.field.columns))  # noqa: E731
        for how, at, to, height, took in way.steps:
            points = ()
            if how == 'run' and at == to and not out:
                # She is there, but not exactly
                points = (*place(self.cell(at)), height, height, height),
            elif how == 'run' and at != to:
                nodes = self.ways.corners(self.ways.ground(at)[1], to, self.ways.next, self.ways.weight,
                                          self.ways.cells)
                floors = self.ways.floors
                points = tuple((*place(self.cell(n)), float(floors[n]), float(floors[via].min()),
                                float(floors[via].max())) for n, via in nodes)
            elif how == 'glide' and at != to:
                cells = self.ways.corners(self.ways.sky(at, height)[1], to, *self.ways.table(height),
                                          range(self.ways.size))
                points = tuple((*place(c), height, height, height) for c, _ in cells)
            elif how == 'fold':
                points = (*place(at), height, height, height),
            elif how == 'lift':
                floor = self.height(at)
                points = (*place(self.cell(at)), floor, floor, floor),
            if not points and how in ('run', 'glide'):
                if out:
                    out[-1] = out[-1][0], out[-1][1] | took
                continue
            if out and points and out[-1][0].how == how:
                # No stop at the seeds on the way
                before, seeds = out.pop()
                points, took = before.points + points, seeds | took
            out.append((Step(how, points, height), took))
        return out

    def search(self, node, left=None, beam=60, limit=150., aloft=0.):
        """
        Args:
            node: ('ground', node) or ('air', cell, level)
            left (int): Bits of the seeds that are still there, None for all
            aloft (float): Seconds she is in the air already

        Returns:
            Way: The one with the most seeds before `limit` seconds, the fastest of them
        """
        every = (1 << len(self.seeds)) - 1
        start = Way(0., node, every if left is None else left, up=-aloft)
        layers = {start.left.bit_count(): {(start.node, start.left): start}}
        best = start
        for count in range(start.left.bit_count(), 0, -1):
            ways = sorted(layers.pop(count, {}).values(), key=self._worth)[:beam]
            for way in ways:
                for move in self._moves(way.node):
                    if not move.seeds & way.left:
                        continue
                    new = way.go(move)
                    # Up there her leaves fold by themselves
                    folds = move.steps[-1][0] == 'fold'
                    aloft = new.time - new.up if folds or new.node[0] == 'air' else 0.
                    if new.time > limit or aloft > FLIGHT + folds:
                        continue
                    # Over no floor at all they must not
                    if not folds and new.left and aloft > FLIGHT - LEAVE and self._fold(*self._over(new.node)) is None:
                        continue
                    n = new.left.bit_count()
                    kept = layers.setdefault(n, {})
                    old = kept.get((new.node, new.left))
                    if old is None or new.time < old.time:
                        kept[new.node, new.left] = new
                    if (n, new.time) < (best.left.bit_count(), best.time):
                        best = new
        return best

    def beyond(self, node, left):
        """
        When `search` finds no way: over as many floors as it takes to the first of the seeds. A search knows of one
        flight more than a seed needs, and out of the yard below the last but one of 20010 it takes two.

        Args:
            node: See `search`
            left (int): Bits of the seeds that are still there

        Returns:
            Way | None: That ends at one of them
        """
        ways, seen, count = [(0., 0, Way(0., node, left))], set(), 0
        while ways and len(seen) < BEYOND:
            _, _, way = heapq.heappop(ways)
            if way.left != left:
                return way
            if way.node in seen:
                continue
            seen.add(way.node)
            moves = [m for m in self._moves(way.node) if m.seeds & left]
            if way.node[0] == 'ground':
                moves += [m for m in (self._hop(way.node[1], g) for g in range(len(self.groups))) if m is not None]
            elif (down := self._fold(*self._over(way.node))) is not None:
                cell = way.node[1]
                moves.append(Move(down[1], ('ground', down[0]), down[2],
                                  (('fold', cell, cell, self.height(down[0])),)))
            for move in moves:
                count += 1
                on = way.go(move)
                heapq.heappush(ways, (on.time, count, on))
        return None


@lru_cache(maxsize=1)
def planner(spec):
    """
    Returns:
        Planner | None: None for a course without data
    """
    course = field(spec)
    return None if course is None else course_planner(spec, course)


def course_planner(spec, course):
    seeds, people = ([(x, z, y - spec.pos[2]) for x, z, y in map(spec.object_world_pos, spec.objects_by_tag(*tags))]
                     for tags in (('zz',), ('npc', 'qb')))
    return Planner(course, seeds, people, home=spec.pos[:2])
