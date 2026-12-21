"""Shapes of the land, and measurements on it. Plain Python, no numpy.

The builder keeps the ground as a grid of heights: one value for each corner
of a cell, row by row, with the border around the playable area. A function
here takes the size of that grid (``tw`` x ``th``) and the ``border``, and
works in cells of the playable area: grid point ``(gx, gy)`` is the place
``(gx - border, gy - border)``.

Three kinds of things live here:

* shapes with a soft edge: a round shape with an irregular outline (a lake, a
  mesa, the coast of an island) and a band along a line (a river, a chain of
  mountains). Each gives the cells it touches and a weight 0..1 for each;
* soft random relief that looks the same for every player;
* ``Ground``: where units can go on the finished terrain, and the routes
  between places. The generator asks it before it places a building.
"""

from __future__ import annotations

import math
import random
from array import array
from collections import deque

TWO_PI = 2.0 * math.pi


# ── Noise ──────────────────────────────────────────────────────────────────

class ValueNoise:
    """Smooth 2D noise in -1..1 from a lattice of random values."""

    def __init__(self, seed: int | None):
        self._rng_seed = random.Random(seed).getrandbits(32)
        self._cache: dict[tuple[int, int], float] = {}

    def _lattice(self, ix: int, iy: int) -> float:
        key = (ix, iy)
        value = self._cache.get(key)
        if value is None:
            n = (ix * 374761393 + iy * 668265263 + self._rng_seed * 2246822519) & 0xFFFFFFFF
            n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
            n ^= n >> 16
            value = n / 0x7FFFFFFF - 1.0
            self._cache[key] = value
        return value

    def at(self, x: float, y: float) -> float:
        ix, iy = math.floor(x), math.floor(y)
        fx, fy = x - ix, y - iy
        sx = fx * fx * (3.0 - 2.0 * fx)
        sy = fy * fy * (3.0 - 2.0 * fy)
        a = self._lattice(ix, iy)
        b = self._lattice(ix + 1, iy)
        c = self._lattice(ix, iy + 1)
        d = self._lattice(ix + 1, iy + 1)
        top = a + (b - a) * sx
        bottom = c + (d - c) * sx
        return top + (bottom - top) * sy


def relief_field(
    tw: int, th: int, border: int, cx: float, cy: float,
    order: int, scale: float, seed: int | None, octaves: int = 3, step: int = 4,
) -> array:
    """Soft random values of about -1..1 for every grid point.

    The field looks the same after a turn of ``1 / order`` around
    ``(cx, cy)``: each player sees the same hills. It is the mean of the
    noise at the ``order`` turned places. ``scale`` is the size of the
    largest hills in cells. The noise is made every ``step`` cells and
    stretched between them, which is exact enough for hills that large.
    """
    order = max(1, int(order))
    noises = [ValueNoise(None if seed is None else seed + 7919 * octave) for octave in range(max(1, octaves))]
    turns = [(math.cos(TWO_PI * k / order), math.sin(TWO_PI * k / order)) for k in range(order)]
    span = sum(0.5 ** octave for octave in range(len(noises)))
    # The mean of ``order`` fields is flatter than one field: bring it back.
    norm = math.sqrt(order) / order / span * 1.6
    cw, ch = (tw - 1) // step + 2, (th - 1) // step + 2

    # Near the centre, the turned places are near each other and their noise
    # is nearly the same: the mean is not flatter there. Without a correction
    # the middle of the map would be one high star.
    def gain(radius: float, size: float) -> float:
        if order < 2:
            return 1.0
        alike = 0.0
        for k in range(1, order):
            apart = 2.0 * radius * math.sin(math.pi * k / order) * size / scale
            alike += math.exp(-4.0 * apart * apart)
        return 1.0 / math.sqrt(1.0 + alike)

    sizes = [2.0 ** octave for octave in range(len(noises))]
    reach = int(math.hypot(max(cx + border, tw - border - cx), max(cy + border, th - border - cy)) / step) + 3
    gains = [[gain(i * step, size) for size in sizes] for i in range(reach + 1)]
    coarse = []
    sums = [0.0] * len(noises)
    for j in range(ch):
        y = j * step - border - cy
        for i in range(cw):
            x = i * step - border - cx
            for o in range(len(noises)):
                sums[o] = 0.0
            for cos, sin in turns:
                rx = (x * cos - y * sin) / scale + 91.3
                ry = (x * sin + y * cos) / scale + 47.7
                for o, noise in enumerate(noises):
                    sums[o] += noise.at(rx * sizes[o], ry * sizes[o])
            even = gains[min(reach, int(math.hypot(x, y) / step + 0.5))]
            total = 0.0
            weight = 1.0
            for o in range(len(noises)):
                total += weight * sums[o] * even[o]
                weight *= 0.5
            value = total * norm
            coarse.append(-1.0 if value < -1.0 else 1.0 if value > 1.0 else value)

    field = array("f", bytes(4 * tw * th))
    columns = [(gx // step, (gx % step) / step) for gx in range(tw)]
    for gy in range(th):
        r0 = (gy // step) * cw
        r1 = r0 + cw
        fy = (gy % step) / step
        row = gy * tw
        for gx, (i, fx) in enumerate(columns):
            a = coarse[r0 + i]
            c = coarse[r1 + i]
            top = a + (coarse[r0 + i + 1] - a) * fx
            bottom = c + (coarse[r1 + i + 1] - c) * fx
            field[row + gx] = top + (bottom - top) * fy
    return field


# ── Shapes ─────────────────────────────────────────────────────────────────

def lobes(rng: random.Random, order: int = 1, count: int = 3, strength: float = 0.22) -> tuple:
    """Random waves that make the outline of a round shape irregular.

    Each wave is (number of waves around the shape, size, phase). With
    ``order`` above 1, the outline looks the same after a turn of
    ``1 / order``: use it for a shape in the middle of a map for ``order``
    players.
    """
    waves = []
    for i in range(count):
        number = order * (i + 1) if order > 1 else i + 2
        size = strength * rng.uniform(0.55, 1.0) / (i + 1) ** 0.6
        # Many small waves with a large size give a saw. Keep the outline soft.
        waves.append((number, min(size, 0.7 / number), rng.uniform(0.0, TWO_PI)))
    return tuple(waves)


def outline(radius: float, waves: tuple = (), turn: float = 0.0, steps: int = 720) -> list[float]:
    """The radius of a shape in each direction, as a table of ``steps`` values.

    ``turn`` (radians) turns the shape, for the copy of another player.
    """
    table = []
    for i in range(steps):
        angle = TWO_PI * i / steps - turn
        factor = 1.0
        for number, size, phase in waves:
            factor += size * math.sin(number * angle + phase)
        table.append(radius * (factor if factor > 0.4 else 0.4))
    return table


def box_outline(
    half_width: float, half_height: float, power: float = 5.0,
    waves: tuple = (), turn: float = 0.0, steps: int = 720,
) -> list[float]:
    """The outline of a box with round corners, as a table like ``outline``.

    ``power`` 2 gives an ellipse; a higher value gives sharper corners. The
    outline of the land of a map: the coast of an island, the foot of the
    mountains around a valley.
    """
    table = []
    exponent = max(2.0, float(power))
    for i in range(steps):
        angle = TWO_PI * i / steps
        cos, sin = abs(math.cos(angle)) / half_width, abs(math.sin(angle)) / half_height
        radius = (cos ** exponent + sin ** exponent) ** (-1.0 / exponent)
        factor = 1.0
        for number, size, phase in waves:
            factor += size * math.sin(number * (angle - turn) + phase)
        table.append(radius * (factor if factor > 0.4 else 0.4))
    return table


def outline_radius(table: list[float], dx: float, dy: float) -> float:
    """The radius of the outline in the direction (dx, dy)."""
    steps = len(table)
    return table[int((math.atan2(dy, dx) % TWO_PI) * steps / TWO_PI) % steps]


def shape_cells(
    tw: int, th: int, border: int, cx: float, cy: float,
    table: list[float], edge: float, outside: bool = False,
) -> tuple[list[int], list[float]]:
    """The grid points of a round shape and a weight 0..1 for each.

    Inside the outline the weight is 1, and it falls to 0 over ``edge`` cells
    before the outline. An edge as wide as the shape makes a hill: the weight
    falls from the centre to the outline, in each direction over the whole
    way, so the lobes of the outline fade out toward the top. With
    ``outside`` it is the other way round: 0 inside, and 1 from ``edge``
    cells beyond the outline to the end of the grid (the sea around an
    island, the mountains around a valley).
    """
    steps = len(table)
    scale = steps / TWO_PI
    r_max, r_min = max(table), min(table)
    edge = max(0.5, float(edge))
    indexes: list[int] = []
    weights: list[float] = []
    atan2, sqrt = math.atan2, math.sqrt
    add_index, add_weight = indexes.append, weights.append
    if outside:
        x0, x1, y0, y1 = 0, tw - 1, 0, th - 1
        none2 = r_min * r_min
        all2 = (r_max + edge) ** 2
    else:
        x0 = max(0, int(math.floor(cx - r_max)) + border)
        x1 = min(tw - 1, int(math.ceil(cx + r_max)) + border)
        y0 = max(0, int(math.floor(cy - r_max)) + border)
        y1 = min(th - 1, int(math.ceil(cy + r_max)) + border)
        none2 = r_max * r_max
        all2 = max(0.0, r_min - edge) ** 2
    for gy in range(y0, y1 + 1):
        dy = gy - border - cy
        dy2 = dy * dy
        row = gy * tw
        for gx in range(x0, x1 + 1):
            dx = gx - border - cx
            d2 = dx * dx + dy2
            if outside:
                if d2 <= none2:
                    continue
                if d2 >= all2:
                    weight = 1.0
                else:
                    t = (sqrt(d2) - table[int((atan2(dy, dx) % TWO_PI) * scale) % steps]) / edge
                    if t <= 0.0:
                        continue
                    weight = 1.0 if t >= 1.0 else t * t * (3.0 - 2.0 * t)
            else:
                if d2 >= none2:
                    continue
                if d2 <= all2:
                    weight = 1.0
                else:
                    reach = table[int((atan2(dy, dx) % TWO_PI) * scale) % steps]
                    t = (reach - sqrt(d2)) / (edge if edge < reach else reach)
                    if t <= 0.0:
                        continue
                    weight = 1.0 if t >= 1.0 else t * t * (3.0 - 2.0 * t)
            add_index(row + gx)
            add_weight(weight)
    return indexes, weights


def band_cells(
    tw: int, th: int, border: int,
    points: list[tuple[float, float]],
    half_width: float | list[float],
    edge: float,
    strengths: list[float] | None = None,
) -> tuple[list[int], list[float]]:
    """The grid points of a band along a line of points, with a weight each.

    The weight is 1 on the line and falls to 0 over the last ``edge`` cells
    before ``half_width``. ``half_width`` and ``strengths`` can give a value
    for each point of the line: a river that gets wider, a chain of mountains
    with peaks and saddles.
    """
    count = len(points)
    widths = list(half_width) if isinstance(half_width, (list, tuple)) else [float(half_width)] * count
    powers = list(strengths) if strengths is not None else [1.0] * count
    edge = max(0.5, float(edge))
    best: dict[int, float] = {}
    sqrt = math.sqrt
    get = best.get
    for n in range(count - 1):
        ax, ay = points[n]
        bx, by = points[n + 1]
        w0, w1 = widths[n], widths[n + 1]
        s0, s1 = powers[n], powers[n + 1]
        reach = max(w0, w1)
        x0 = max(0, int(math.floor(min(ax, bx) - reach)) + border)
        x1 = min(tw - 1, int(math.ceil(max(ax, bx) + reach)) + border)
        y0 = max(0, int(math.floor(min(ay, by) - reach)) + border)
        y1 = min(th - 1, int(math.ceil(max(ay, by) + reach)) + border)
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        for gy in range(y0, y1 + 1):
            py = gy - border - ay
            row = gy * tw
            for gx in range(x0, x1 + 1):
                px = gx - border - ax
                if length2 > 1e-9:
                    t = (px * dx + py * dy) / length2
                    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
                else:
                    t = 0.0
                ex, ey = px - dx * t, py - dy * t
                width = w0 + (w1 - w0) * t
                d2 = ex * ex + ey * ey
                if d2 >= width * width:
                    continue
                u = (width - sqrt(d2)) / edge
                weight = (1.0 if u >= 1.0 else u * u * (3.0 - 2.0 * u)) * (s0 + (s1 - s0) * t)
                i = row + gx
                if weight > get(i, 0.0):
                    best[i] = weight
    return list(best.keys()), list(best.values())


def wavy_line(
    rng: random.Random, start: tuple[float, float], end: tuple[float, float],
    swing: float, spacing: float = 7.0, pinned: bool = True,
) -> list[tuple[float, float]]:
    """A line from ``start`` to ``end`` that swings to both sides, like a river.

    ``swing`` is the most it leaves the straight line, in cells. With
    ``pinned`` the two ends stay where they are.
    """
    sx, sy = start
    ex, ey = end
    length = math.hypot(ex - sx, ey - sy)
    if length < 1e-6:
        return [start, end]
    steps = max(2, int(length / max(2.0, spacing)))
    ux, uy = (ex - sx) / length, (ey - sy) / length
    nx, ny = -uy, ux
    waves = [(rng.uniform(0.8, 1.6), rng.uniform(0.0, TWO_PI), 1.0), (rng.uniform(2.2, 3.6), rng.uniform(0.0, TWO_PI), 0.45)]
    points = []
    for i in range(steps + 1):
        t = i / steps
        offset = sum(size * math.sin(TWO_PI * number * t + phase) for number, phase, size in waves) / 1.45
        if pinned:
            offset *= math.sin(math.pi * t) ** 0.6
        along = length * t
        points.append((sx + ux * along + nx * offset * swing, sy + uy * along + ny * offset * swing))
    return points


def line_length(points: list[tuple[float, float]]) -> float:
    return sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(points, points[1:]))


def point_along(points: list[tuple[float, float]], share: float) -> tuple[float, float, float, float]:
    """The point at a share (0..1) of the length of a line, and the direction there."""
    total = line_length(points)
    wanted = total * min(max(share, 0.0), 1.0)
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        length = math.hypot(bx - ax, by - ay)
        if length <= 1e-9:
            continue
        if wanted <= length:
            t = wanted / length
            return ax + (bx - ax) * t, ay + (by - ay) * t, (bx - ax) / length, (by - ay) / length
        wanted -= length
    (ax, ay), (bx, by) = points[-2], points[-1]
    length = math.hypot(bx - ax, by - ay) or 1.0
    return bx, by, (bx - ax) / length, (by - ay) / length


def distance_to_line(points: list[tuple[float, float]], x: float, y: float) -> float:
    """The distance from a place to a line of points."""
    best = float("inf")
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 <= 1e-9 else min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / length2))
        best = min(best, math.hypot(x - ax - dx * t, y - ay - dy * t))
    return best


# ── Where units can go ─────────────────────────────────────────────────────

class Ground:
    """The finished terrain, as the pathfinder of the game sees it.

    ``blocked`` has one byte for each cell of the grid: 1 where no ground
    unit can stand (a cliff, water, or ground outside the playable area).
    ``water`` has 1 where the cell is under water. ``heights`` are the world
    heights of the grid points. Places are in cells of the playable area.
    """

    STEP = 3    # the routes use every third cell

    def __init__(self, tw: int, th: int, border: int, heights, blocked: bytearray, water: bytearray):
        self.tw, self.th, self.border = tw, th, border
        self.width, self.height = tw - 2 * border, th - 2 * border
        self.heights = heights
        self.blocked = blocked
        self.water = water
        self._row_bits: list[int] | None = None
        self._grown: dict[int, list[int]] = {}
        self._nodes: bytearray | None = None
        self._fields: dict[int, array] = {}
        self._main: bytearray | None = None

    # ── single cells ──

    def _bits(self) -> list[int]:
        """One integer for each row: byte x is 1 where cell x is blocked."""
        if self._row_bits is None:
            tw = self.tw
            self._row_bits = [
                int.from_bytes(self.blocked[y * tw:(y + 1) * tw], "little") for y in range(self.th)
            ]
        return self._row_bits

    def _grow(self, reach: int) -> list[int]:
        """The blocked cells, made larger by ``reach`` cells to every side."""
        grown = self._grown.get(reach)
        if grown is None:
            wide = []
            for value in self._bits():
                for _ in range(reach):
                    value |= (value << 8) | (value >> 8)
                wide.append(value)
            grown = []
            last = self.th - 1
            for y in range(self.th):
                value = 0
                for other in range(max(0, y - reach), min(last, y + reach) + 1):
                    value |= wide[other]
                grown.append(value)
            self._grown[reach] = grown
        return grown

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return int(math.floor(x)) + self.border, int(math.floor(y)) + self.border

    def inside(self, x: float, y: float, margin: float = 0.0) -> bool:
        return margin <= x <= self.width - margin and margin <= y <= self.height - margin

    def is_free(self, x: float, y: float, room: float = 0.0) -> bool:
        """True if no cell within ``room`` cells of the place is blocked."""
        gx, gy = self.cell(x, y)
        if not (0 <= gx < self.tw and 0 <= gy < self.th):
            return False
        return not (self._grow(max(0, int(math.ceil(room))))[gy] >> (gx * 8)) & 1

    def is_water(self, x: float, y: float) -> bool:
        gx, gy = self.cell(x, y)
        return 0 <= gx < self.tw and 0 <= gy < self.th and bool(self.water[gy * self.tw + gx])

    def water_near(self, x: float, y: float, reach: int) -> bool:
        """True if a cell within ``reach`` cells is under water."""
        gx, gy = self.cell(x, y)
        tw = self.tw
        x0, x1 = max(0, gx - reach), min(tw, gx + reach + 1)
        for row in range(max(0, gy - reach), min(self.th, gy + reach + 1)):
            if any(self.water[row * tw + x0:row * tw + x1]):
                return True
        return False

    def height_at(self, x: float, y: float) -> float:
        gx = min(max(int(round(x)) + self.border, 0), self.tw - 1)
        gy = min(max(int(round(y)) + self.border, 0), self.th - 1)
        return self.heights[gy * self.tw + gx]

    def slope_at(self, x: float, y: float, reach: int = 3) -> float:
        """The difference between the highest and the lowest ground near a place."""
        gx, gy = self.cell(x, y)
        tw = self.tw
        low, high = float("inf"), float("-inf")
        for row in range(max(0, gy - reach), min(self.th, gy + reach + 1)):
            values = self.heights[row * tw + max(0, gx - reach):row * tw + min(tw, gx + reach + 1)]
            if values:
                low, high = min(low, min(values)), max(high, max(values))
        return high - low if high >= low else 0.0

    def clear_line(self, a: tuple[float, float], b: tuple[float, float], room: int = 2) -> bool:
        """True if units can go straight from ``a`` to ``b``."""
        grown = self._grow(room)
        steps = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) * 1.5))
        border, tw, th = self.border, self.tw, self.th
        for i in range(steps + 1):
            t = i / steps
            gx = int(math.floor(a[0] + (b[0] - a[0]) * t)) + border
            gy = int(math.floor(a[1] + (b[1] - a[1]) * t)) + border
            if not (0 <= gx < tw and 0 <= gy < th) or (grown[gy] >> (gx * 8)) & 1:
                return False
        return True

    # ── routes ──

    def _node_grid(self) -> bytearray:
        """1 for each coarse cell that a vehicle can stand in the middle of."""
        if self._nodes is None:
            step = self.STEP
            grown = self._grow(step)
            nw, nh = self.tw // step, self.th // step
            nodes = bytearray(nw * nh)
            for j in range(nh):
                value = grown[j * step + 1]
                row = j * nw
                for i in range(nw):
                    if not (value >> ((i * step + 1) * 8)) & 1:
                        nodes[row + i] = 1
            self._nodes = nodes
        return self._nodes

    def _node_of(self, x: float, y: float) -> int | None:
        """The coarse cell nearest to a place that units can use, or None."""
        step = self.STEP
        nw, nh = self.tw // step, self.th // step
        nodes = self._node_grid()
        gx, gy = self.cell(x, y)
        ci, cj = min(max(gx // step, 0), nw - 1), min(max(gy // step, 0), nh - 1)
        for reach in range(0, 14):
            best, best_d = None, 0.0
            for j in range(max(0, cj - reach), min(nh - 1, cj + reach) + 1):
                for i in range(max(0, ci - reach), min(nw - 1, ci + reach) + 1):
                    if max(abs(i - ci), abs(j - cj)) == reach and nodes[j * nw + i]:
                        d = (i - ci) ** 2 + (j - cj) ** 2
                        if best is None or d < best_d:
                            best, best_d = j * nw + i, d
            if best is not None:
                return best
        return None

    def _node_place(self, node: int) -> tuple[float, float]:
        step = self.STEP
        nw = self.tw // step
        return (node % nw) * step + 1.5 - self.border, (node // nw) * step + 1.5 - self.border

    def _field(self, target: int) -> array:
        """Steps from every coarse cell to ``target``; -1 where there is no way."""
        field = self._fields.get(target)
        if field is None:
            step = self.STEP
            nw, nh = self.tw // step, self.th // step
            nodes = self._node_grid()
            field = array("i", [-1]) * (nw * nh)
            field[target] = 0
            queue = deque([target])
            while queue:
                node = queue.popleft()
                i, j = node % nw, node // nw
                value = field[node] + 1
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    ni, nj = i + di, j + dj
                    if 0 <= ni < nw and 0 <= nj < nh:
                        other = nj * nw + ni
                        if nodes[other] and field[other] < 0:
                            field[other] = value
                            queue.append(other)
            self._fields[target] = field
        return field

    def connected(self, a: tuple[float, float], b: tuple[float, float]) -> bool:
        """True if ground units can go from ``a`` to ``b``."""
        node_a, node_b = self._node_of(*a), self._node_of(*b)
        if node_a is None or node_b is None:
            return False
        return self._field(node_b)[node_a] >= 0

    def on_main_land(self, x: float, y: float, anchor: tuple[float, float]) -> bool:
        """True if the place is on the land that ``anchor`` is on."""
        node, home = self._node_of(x, y), self._node_of(*anchor)
        if node is None or home is None:
            return False
        px, py = self._node_place(node)
        if math.hypot(px - x, py - y) > 4.0 * self.STEP:
            return False
        return self._field(home)[node] >= 0

    def snap(self, x: float, y: float, anchor: tuple[float, float]) -> tuple[float, float] | None:
        """The place nearest to (x, y) that units can reach from ``anchor``."""
        home = self._node_of(*anchor)
        if home is None:
            return None
        field = self._field(home)
        step = self.STEP
        nw, nh = self.tw // step, self.th // step
        gx, gy = self.cell(x, y)
        ci, cj = min(max(gx // step, 0), nw - 1), min(max(gy // step, 0), nh - 1)
        for reach in range(0, max(nw, nh)):
            best, best_d = None, 0.0
            for j in range(max(0, cj - reach), min(nh - 1, cj + reach) + 1):
                for i in range(max(0, ci - reach), min(nw - 1, ci + reach) + 1):
                    if max(abs(i - ci), abs(j - cj)) == reach and field[j * nw + i] >= 0:
                        d = (i - ci) ** 2 + (j - cj) ** 2
                        if best is None or d < best_d:
                            best, best_d = j * nw + i, d
            if best is not None:
                if reach == 0 and self.is_free(x, y, 2):
                    return x, y
                return self._node_place(best)
        return None

    def route(self, a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]] | None:
        """A way for ground units from ``a`` to ``b``, as a line of few points.

        None if there is no way.
        """
        node_a, node_b = self._node_of(*a), self._node_of(*b)
        if node_a is None or node_b is None:
            return None
        field = self._field(node_b)
        if field[node_a] < 0:
            return None
        step = self.STEP
        nw, nh = self.tw // step, self.th // step
        path = [node_a]
        node = node_a
        # Go down the field. Among the cells one step nearer, take the one
        # that keeps the direction to the target: the way has fewer corners.
        tx, ty = node_b % nw, node_b // nw
        while node != node_b:
            i, j = node % nw, node // nw
            value = field[node]
            best, best_d = None, 0.0
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ni, nj = i + di, j + dj
                if 0 <= ni < nw and 0 <= nj < nh:
                    other = nj * nw + ni
                    if field[other] == value - 1:
                        d = (ni - tx) ** 2 + (nj - ty) ** 2
                        if best is None or d < best_d:
                            best, best_d = other, d
            if best is None:
                return None
            node = best
            path.append(node)
        places = [self._node_place(n) for n in path]
        if self.is_free(a[0], a[1], 2):
            places[0] = a
        if self.is_free(b[0], b[1], 2):
            places[-1] = b
        return self._straighten(places)

    def _straighten(self, places: list[tuple[float, float]]) -> list[tuple[float, float]]:
        """Leave out the points of a way that a straight line can skip."""
        if len(places) <= 2:
            return places
        result = [places[0]]
        at = 0
        last = len(places) - 1
        while at < last:
            # The farthest point that a straight line reaches.
            low, high = at + 1, last
            if self.clear_line(places[at], places[high]):
                low = high
            else:
                while high - low > 1:
                    middle = (low + high) // 2
                    if self.clear_line(places[at], places[middle]):
                        low = middle
                    else:
                        high = middle
            at = low
            result.append(places[at])
        return result


def resample(points: list[tuple[float, float]], spacing: float) -> list[tuple[float, float]]:
    """Points along a line, about ``spacing`` cells apart. The ends stay."""
    if len(points) < 2:
        return list(points)
    result = [points[0]]
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        length = math.hypot(bx - ax, by - ay)
        pieces = max(1, int(round(length / spacing)))
        for k in range(1, pieces + 1):
            t = k / pieces
            result.append((ax + (bx - ax) * t, ay + (by - ay) * t))
    return result
