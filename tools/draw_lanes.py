"""算出回放地圖上彎著走的路：海路繞著海岸航行，靠海的陸路不穿過海面。改了城池座標、道路或海岸線之後執行一次。

用法：python tools/draw_lanes.py　（寫入 sengoku_engine/lanes.py，約 5 秒；只影響回放的畫面，不影響路程與規則）
"""
import heapq
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sengoku_engine.coastline import COASTLINE  # noqa: E402
from sengoku_engine.worldmap import CITIES, ROADS  # noqa: E402

CELL = 4                    # 每格的邊長（地圖單位）
OFFING = 5                  # 船離岸幾格以上才算舒服
FOUL = 30                   # 走錯地方（船上岸、人下海）的代價倍率
CROSSING = 0.05             # 陸路有這個比例以上在海面上才需要改道
STEPS = [(dx, dy, math.hypot(dx, dy)) for dx in range(-2, 3) for dy in range(-2, 3) if math.gcd(dx, dy) == 1]


def rings(path):
    """SVG 路徑（只有 M、l、z）轉成多邊形。"""
    shapes = []
    for part in path.split("M")[1:]:
        start, _, rest = part.rstrip("z").partition("l")
        x, y = map(int, re.findall(r"-?\d+", start))
        shape, moves = [(x, y)], list(map(int, re.findall(r"-?\d+", rest)))
        for dx, dy in zip(moves[::2], moves[1::2]):
            x, y = x + dx, y + dy
            shape.append((x, y))
        shapes.append(shape)
    return shapes


class Chart:
    """方格化的海陸圖。"""

    def __init__(self):
        xs, ys = [c[3] for c in CITIES], [c[4] for c in CITIES]
        self.x, self.y = min(xs) - 240, min(ys) - 240
        self.wide, self.tall = (max(xs) + 240 - self.x) // CELL, (max(ys) + 240 - self.y) // CELL
        self.land = [bytearray(self.wide) for _ in range(self.tall)]
        shapes = rings(COASTLINE)
        for row in range(self.tall):
            y, cuts = self.y + (row + 0.5) * CELL, []
            for shape in shapes:
                for (ax, ay), (bx, by) in zip(shape, shape[1:] + shape[:1]):
                    if (ay > y) != (by > y):
                        cuts.append(ax + (bx - ax) * (y - ay) / (by - ay))
            cuts.sort()
            for a, b in zip(cuts[::2], cuts[1::2]):
                for col in range(max(0, round((a - self.x) / CELL)), min(self.wide, round((b - self.x) / CELL))):
                    self.land[row][col] = 1
        self.shore = {want: self.offing(want) for want in (0, 1)}

    def offing(self, want):
        """每格離「不能走的地方」幾格遠，只算到 OFFING。"""
        far = [[0 if self.land[r][c] != want else OFFING for c in range(self.wide)] for r in range(self.tall)]
        ring = [(r, c) for r in range(self.tall) for c in range(self.wide) if not far[r][c]]
        for n in range(1, OFFING):
            fresh = []
            for r, c in ring:
                for y, x in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                    if 0 <= y < self.tall and 0 <= x < self.wide and far[y][x] > n:
                        far[y][x] = n
                        fresh.append((y, x))
            ring = fresh
        return far

    def cell(self, x, y):
        return min(self.wide - 1, max(0, int((x - self.x) // CELL))), min(self.tall - 1, max(0, int((y - self.y) // CELL)))

    def foul(self, a, b, want):
        """線段有多少比例走在不該走的地方。"""
        n = max(2, int(math.dist(a, b) / 2))
        spots = [self.cell(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
        return sum(self.land[r][c] != want for c, r in spots) / (n + 1)

    def route(self, a, b, want):
        """a 到 b 的最省力路線（A*）；want：1 走陸地，0 走海面。"""
        start, goal, shore = self.cell(*a), self.cell(*b), self.shore[want]
        best, back, queue = {start: 0}, {}, [(math.dist(start, goal), start)]
        while queue:
            _, here = heapq.heappop(queue)
            if here == goal:
                break
            for dx, dy, length in STEPS:
                x, y = here[0] + dx, here[1] + dy
                if not (0 <= x < self.wide and 0 <= y < self.tall):
                    continue
                far = shore[y][x]
                cost = best[here] + length * (FOUL if not far else 1 + 0.35 * (OFFING - far))
                if cost < best.get((x, y), math.inf):
                    best[x, y], back[x, y] = cost, here
                    heapq.heappush(queue, (cost + math.dist((x, y), goal), (x, y)))
        path = [goal]
        while path[-1] != start:
            path.append(back[path[-1]])
        middle = [(self.x + (c + 0.5) * CELL, self.y + (r + 0.5) * CELL) for c, r in path[-2:0:-1]]
        return [a, *middle, b]


def simplify(points, slack):
    """Douglas–Peucker：去掉離直線不到 slack 的點。"""
    if len(points) < 3:
        return points
    (ax, ay), (bx, by) = points[0], points[-1]
    size = math.dist(points[0], points[-1]) or 1
    gaps = [abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / size for x, y in points[1:-1]]
    worst = max(range(len(gaps)), key=gaps.__getitem__)
    if gaps[worst] <= slack:
        return [points[0], points[-1]]
    return simplify(points[:worst + 2], slack)[:-1] + simplify(points[worst + 1:], slack)


def smooth(points, rounds=2):
    """Chaikin：把轉角削圓，頭尾不動。"""
    for _ in range(rounds):
        cut = [points[0]]
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            cut += [(ax * 0.75 + bx * 0.25, ay * 0.75 + by * 0.25), (ax * 0.25 + bx * 0.75, ay * 0.25 + by * 0.75)]
        points = [*cut, points[-1]]
    return points


def main():
    chart, spot = Chart(), {c[0]: (c[3], c[4]) for c in CITIES}
    lanes, before, after = {}, [], []
    for a, b, _, *rest in ROADS:
        want = 0 if rest and rest[0] == "sea" else 1
        straight = chart.foul(spot[a], spot[b], want)
        if want and straight <= CROSSING:
            continue
        path = simplify(smooth(simplify(chart.route(spot[a], spot[b], want), 3)), 0.8)
        length = sum(map(math.dist, path, path[1:]))
        wrong = sum(chart.foul(p, q, want) * math.dist(p, q) for p, q in zip(path, path[1:])) / length
        lanes[a, b] = " ".join(f"{round(x)},{round(y)}" for x, y in path[1:-1])
        if not want:
            before.append(straight)
            after.append((wrong * length, wrong, a, b))
    with open(os.path.join(ROOT, "sengoku_engine", "lanes.py"), "w", encoding="utf-8") as file:
        file.write('"""回放地圖上彎著走的路：{（城, 城）: 途中各點 "x,y x,y …"}，座標與 worldmap.py 相同；沒有列出的路畫成直線。\n\n'
                   '由 tools/draw_lanes.py 產生。不影響任何規則。\n"""\n\nLANES = {\n')
        for (a, b), points in lanes.items():
            file.write(f'    ("{a}", "{b}"): "{points}",\n')
        file.write("}\n")
    print(f"{len(lanes)} 條路；海路壓在陸地上的比例 {sum(before) / len(before):.0%} → {sum(x[1] for x in after) / len(after):.0%}")
    for size, share, a, b in sorted(after, reverse=True)[:8]:
        print(f"  {a}—{b}：仍有 {size:.0f}（{share:.0%}）在陸地上")


if __name__ == "__main__":
    main()
