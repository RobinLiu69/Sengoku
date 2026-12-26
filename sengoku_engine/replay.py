"""回放與總排名的 HTML 輸出（單一檔案、離線可開）。"""
from __future__ import annotations

import base64
import html
import json
import os
import zlib

from .battle import CODES
from .catalog import ACTIONS, ROWS, RULES
from .coastline import COASTLINE
from .describe import glossary
from .lanes import LANES
from .realm import BRANCHES, BUILDINGS, DOCTRINES, PLOTS, REALM, SEASONS, TECHS
from .worldmap import REGIONS

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "replay_template.html")
# 依「與前面所有顏色差異最大」的順序排列；國家多時顏色仍會相近，所以地圖與圖表一律同時標示國名
PALETTE = ("d74748 35df8b 2b59c8 437200 c7aff5 f5ae4b b253bc 558a97 14d3f7 82574b c1908c 94ab39 58a2f2 a7c8a6 ad215f "
           "f3669a f4741e b180fc 9c7b31 6c5594 4bb3a1 15985b ff97ce 6b76d2 98738e b0cd26 3f6e5d 1f6a96 e1b1a3 92339b "
           "9c99c2 9bc4e1 c79512 746208 768b09 b36955 a2a276 a33e23 c1587d 23dbc1 e97873 49ba4e d47abf f592fe 0081e7 "
           "6349c1 9260da 8c4a6d").split()


def paint(factions, cities):
    """分配顏色：由西往東依序挑選，盡量與最近幾個鄰國不同。"""
    def rgb(code):
        return [int(code[i:i + 2], 16) for i in (0, 2, 4)]

    def gap(a, b):
        return sum(w * (x - y) ** 2 for w, x, y in zip((3, 4, 2), rgb(a), rgb(b)))

    def place(fid):
        home = cities[factions[fid]["home"]]
        return home["x"], home["y"]

    free, colors = list(PALETTE[:max(8, len(factions))]), {}
    for fid in sorted(factions, key=place):
        x, y = place(fid)
        near = sorted(colors, key=lambda o: (place(o)[0] - x) ** 2 + (place(o)[1] - y) ** 2)[:5]
        best = max(free, key=lambda c: min((gap(c, colors[o]) for o in near), default=0))
        free.remove(best)
        colors[fid] = best
    return colors


class Track(list):
    """一個欄位隨時間的變化：[隔幾天, 新值, 隔幾天, 新值…]，沒有變動就不記。"""
    __slots__ = ("day", "value")

    def __init__(self):
        super().__init__()
        self.day, self.value = 0, None

    def put(self, day, value):
        if value != self.value or not self:
            self += (day - self.day, value)
            self.day, self.value = day, value


def steps(values):
    """數列改記與前一項的差；變化小的數列壓縮後會短很多。"""
    return [b - a for a, b in zip([0, *values], values)]


CITY_FIELDS = ("defense", "max_defense", "loyalty", "income", "farm", "recruit", "stores", "buildings", "project", "dam")
ARMY_FIELDS = ("name", "formation", "pace", "siege_mode", "leader", "max_food", "goal", "ships", "hired", "siege", "speed", "record",
               "works")
SKIPPED = ("caught",)                   # 避戰失敗之後就是會戰，不必重複記
SECRET = ("envoy", "spy", "intercept", "exposed", "trace")       # 只有當事國知道的事件；暗中失敗或匿名的調略另外判斷
VERBS = ("攻打", "包圍", "圍攻", "水攻")    # 攻城每日的代碼：a + 3 ×（方式）+（0 沒人抵抗、1 抵抗、2 死守）


class Packer:
    """把比賽紀錄轉成精簡格式：國家、城池、裝備改用索引，部隊與城池的每個欄位各自只記變動。"""

    def __init__(self, replay):
        self.replay = replay
        self.cities, self.factions = replay["map"]["cities"], replay["factions"]
        self.city = {cid: i for i, cid in enumerate(self.cities)}
        self.city[None] = -1
        self.who = {fid: i for i, fid in enumerate(self.factions)}
        self.who[None] = -1
        self.kits = {}                  # {（兵種, 武器, 鎧甲, 配件）: 索引}
        self.army = {}                  # {部隊 id: 索引}
        self.armies = []

    def kit(self, *parts):
        return self.kits.setdefault(parts, len(self.kits))

    def spot(self, place):
        return self.city[place] if isinstance(place, str) else [self.city[place[0]], self.city[place[1]], place[2]]

    def track_armies(self, day, rows):
        for aid, place, state, _, food, power, head, squads in rows:
            if aid not in self.army:
                self.army[aid] = len(self.armies)
                self.armies.append({"id": aid, "f": self.who[aid.split("-")[0]], "spot": Track(), "state": Track(), "food": Track(),
                                    "power": Track(), "squads": Track(), **{key: Track() for key in ARMY_FIELDS}})
            army = self.armies[self.army[aid]]
            army["last"] = day
            for key, value in (("spot", self.spot(place)), ("state", state), ("food", food), ("power", power)):
                army[key].put(day, value)
            if head:
                for key, value in zip(ARMY_FIELDS, head):
                    army[key].put(day, self.city[value] if key == "goal" else value)
            if squads:
                army["squads"].put(day, [[self.kit(*s[:4]), *s[4:]] for s in squads])

    def battle(self, day, b):
        sides = []
        for fid, s in b["sides"].items():
            sides.append({"f": self.who[fid], "result": s["result"], "power": s["power"], "kills": s["kills"], "after": s["after"],
                          "hunted": s["hunted"], "prestige": s.get("prestige", 0),
                          "men": b["series"][fid],
                          "squads": [[self.army.get(r[0].rpartition("-")[0], -1), self.kit(*r[1:5]), *r[5:]] for r in s["roster"]]})
        return {"d": day, "city": self.city[b["city"]],
                "road": b["road"] and [*[self.city[c] for c in b["road"]["ends"]], round(b["road"]["at"] / b["road"]["length"], 2)],
                "place": b["place"], "kind": b["kind"], "terrain": b["terrain"], "weather": b["weather"], "temp": b["temperature"],
                "owner": self.who[b["owner"]], "wall": b["wall"], "defense": b["defense"], "text": b["text"], "rounds": b["rounds"],
                "night": b["night"], "duels": [[turn, self.army.get(a, -1), self.army.get(o, -1), *rest] for turn, a, o, *rest in b["duels"]],
                "surprised": [self.who[f] for f in b["surprised"]], "blind": [self.who[f] for f in b["blind"]], "hostile": [[self.who[x], self.who[y]] for x, y in b["hostile"]],
                "armies": [[self.army.get(a[0], -1), *a[1:], b["formations"][a[0]]] for a in b["armies"]], "sides": sides}

    def secrecy(self, e):
        """事件對旁人的保密程度：0 看得到當地就知道、1 只有當事國知道，或是一段文字（得知此事、但不知道是誰做的）。"""
        if e["type"] != "plot" or e["act"] == "persuade":
            return int(e["type"] in SECRET)
        if len(e["who"]) == 1:
            return 1
        victim = next(f for f in e["who"] if f != e["by"])
        done = e["text"].endswith("得手")
        return f"{self.factions[victim]['name']}的{self.cities[e['city']]['name']}遭人{PLOTS[e['act']]['name']}" if done else 0

    def sieges(self):
        """把逐日的攻城紀錄接成一次次的攻城：[城, 守方, 首日, 每日代碼, 各攻方, 攻下的國家]。

        每日代碼見 VERBS；- 是當天沒有攻城，= 是洪水灌城，! 是城破。
        """
        found, going, owners = [], {}, [None] * len(self.cities)
        for day, frame in enumerate(self.replay["frames"]):
            for e in frame["events"]:
                if e["type"] not in ("siege", "captured", "deluge"):
                    continue
                i = self.city[e["city"]]
                siege = going.get(i)
                if siege is None or siege[2] + len(siege[3]) < day - 2 or siege[5] >= 0 or siege[1] != self.who[owners[i]]:
                    siege = going[i] = [i, self.who[owners[i]], day, "", [], -1]
                    found.append(siege)
                siege[3] += "-" * (day - siege[2] - len(siege[3]))
                if e["type"] == "siege":
                    verb = next(n for n in (3, 2, 1, 0) if VERBS[n] in e["text"])
                    code = chr(97 + 3 * verb + (2 if "守軍死守" in e["text"] else "守軍抵抗" in e["text"]))
                else:
                    code = "!" if e["type"] == "captured" else "="
                if len(siege[3]) > day - siege[2]:          # 同一天淹城之後還有攻城的紀錄
                    code, siege[3] = code if code == "!" else siege[3][-1], siege[3][:-1]
                siege[3] += code
                siege[4] += [self.who[f] for f in e["who"] if f != owners[i] and self.who[f] not in siege[4]]
                if code == "!":
                    siege[5] = self.who[e["by"]]
            owners = frame["owners"]
        return found

    def road(self, a, b, length, kind, name):
        """[城, 城, 路程, 種類, 地名, 途中各點]；直線的路沒有途中各點。"""
        points = LANES.get((a, b)) or " ".join(reversed(LANES.get((b, a), "").split()))
        return [self.city[a], self.city[b], length, kind, name, [int(v) for v in points.replace(",", " ").split()]]

    def insight(self):
        """各國每天所知的情況：{國家: {"city", "army", "court", "ghosts"}}，數字的編碼見範本裡的「視角」一節。"""
        eyes = {fid: {"city": {}, "army": {}, "court": Track(), "ghosts": Track()} for fid in self.factions}
        for day, fid, note in self.replay["insight"]:
            own, mine = self.who, eyes[fid]
            for i, owner, late, probed in note["cities"]:
                who = own[fid] if owner == "me" else -1 if owner == "neutral" else own[owner]
                mine["city"].setdefault(i, Track()).put(day, (who + 1) * 100 + (late + 1) * 10 + probed)
            for aid, level, late, men in note["armies"]:
                if aid in self.army:
                    mine["army"].setdefault(self.army[aid], Track()).put(day, men * 100 + level * 10 + late)
            if note["court"]:
                home, spies, letters, silent = note["court"]
                mine["court"].put(day, [self.city[home], [[self.city[c], *rest] for c, *rest in spies], letters, [self.city[c] for c in silent]])
            if note["ghosts"] != 0:
                mine["ghosts"].put(day, [[name, own[a], own[b], men, self.city[p], self.city[q], t] for name, a, b, men, p, q, t in note["ghosts"]])
        return eyes

    def pack(self):
        replay, frames = self.replay, self.replay["frames"]
        cities = [{key: Track() for key in ("owner", *CITY_FIELDS)} for _ in self.cities]
        realm = {fid: Track() for fid in self.factions}
        learned = {fid: {} for fid in self.factions}
        events, battles, sieges = [], [], {}
        for day, frame in enumerate(frames):
            for track, owner in zip(cities, frame["owners"]):
                track["owner"].put(day, self.who[owner])
            for cid, values in frame["cities"].items():
                for key, value in zip(CITY_FIELDS, values):
                    cities[self.city[cid]][key].put(day, value)
            self.track_armies(day, frame["armies"])
            for fid, (tax, ships, pacts, queue) in frame["realm"].items():
                realm[fid].put(day, [tax, ships, [[self.who[o], *p] for o, p in pacts.items()], queue])
            for e in frame["events"]:
                if e["type"] == "tech":
                    learned[e["by"]][e["tech"]] = day
                if e["type"] in SKIPPED:
                    continue
                if e["type"] in ("siege", "standoff", "blockade"):      # 連日圍攻、對峙或封鎖只記第一天
                    key = e["type"], e["city"], e["by"]
                    fresh, sieges[key] = sieges.get(key, -9) < day - 3, day
                    if not fresh:
                        continue
                events.append([day, e["type"], e["text"], self.city[e["city"]], [self.who[f] for f in e["who"]],
                               self.who[e["by"]] if e["by"] in self.who else -1, [self.city[c] for c in e["road"]] if e["road"] else 0,
                               self.secrecy(e), *([1] if e["fake"] else [])])
            battles += [self.battle(day, b) for b in frame["battles"]]
        colors, eyes = paint(self.factions, self.cities), self.insight()
        regions = list(frames[0]["weather"])
        nations = []
        for fid, f in self.factions.items():
            nations.append(dict(f, home=self.city[f["home"]], fallen_by=self.who[f["fallen_by"]], color="#" + colors[fid],
                                techs={t: learned[fid].get(t, 0) for t in f["techs"]}, realm=realm[fid], eyes=eyes[fid],
                                history=[steps([row[i] for row in f["history"]]) for i in range(len(f["history"][0]))]))
        fixed = ("name", "region", "x", "y", "terrain", "castle", "trait", "port", "slots")
        return {
            "map": {"name": replay["map"]["name"], "coast": COASTLINE,
                    "cities": [{key: c[key] for key in fixed} for c in self.cities.values()],
                    "roads": [self.road(*road) for road in replay["map"]["roads"]]},
            "nations": nations, "result": dict(replay["result"], winner=self.who[replay["result"]["winner"]]), "seed": replay["seed"],
            "last": len(frames) - 1, "season_days": RULES["season_days"],
            "seasons": [[key, s["name"]] for key, s in SEASONS.items()],
            **{key: {r: self.series(frames, key, r) for r in regions} for key in ("weather", "snow", "swell")},
            "temperature": {r: steps([f["temperature"][r] for f in frames]) for r in regions}, "cities": cities, "armies": self.armies,
            "events": events, "battles": battles, "sieges": self.sieges(), "kits": [list(k) for k in self.kits],
            "book": glossary(), "region": REGIONS, "actions": {CODES[a]: name for a, name in ACTIONS.items()},
            "rows": ROWS, "tree": {key: [t["branch"], t["cost"], t["needs"]] for key, t in TECHS.items()}, "branches": BRANCHES,
            "taxes": {key: t["name"] for key, t in REALM["tax"].items()},
            "lag": REALM["intel"]["max_delay"], "typical": REALM["intel"]["typical"],
            # 算出使番從各城到居城要幾天，才知道某國在哪一天得知某件事
            "ride": [REALM["intel"]["courier"], REALM["intel"]["siege"],
                     {key: t["effects"]["courier"] for table in (TECHS, DOCTRINES) for key, t in table.items() if "courier" in t["effects"]},
                     [key for key, b in BUILDINGS.items() if "vision" in b["effects"]]],
        }

    @staticmethod
    def series(frames, key, region):
        track = Track()
        for day, frame in enumerate(frames):
            track.put(day, frame[key][region])
        return track


def write_replay(replay, path):
    with open(TEMPLATE, encoding="utf-8") as file:
        page = file.read()
    raw = json.dumps(Packer(replay).pack(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    title = f"{replay['map']['name']}・{len(replay['factions'])} 國大戰"
    page = page.replace("__TITLE__", html.escape(title))
    page = page.replace("__DATA__", base64.b64encode(zlib.compress(raw, 6)).decode("ascii"))
    with open(path, "w", encoding="utf-8") as file:
        file.write(page)


def write_index(standings, wars, failed, path):
    cell = html.escape
    heads = "".join(f"<th class=n>第 {w['turn']} 場" for w in wars)
    rows = ""
    for i, r in enumerate(standings, 1):
        ranks = "".join(f"<td class=n><a href=\"{cell(report)}\" title=\"開啟戰報\">第 {rank} 名</a></td>"
                        for rank, report in zip(r["ranks"], r["reports"]))
        rows += (f"<tr{' class=bot' if r['bot'] else ''}><td class=n>{i}</td><th scope=row>{cell(r['name'])}"
                 f"<small>{cell(r['author'])}</small></th><td class=n>{r['points']:g}</td><td class=n>{r['crowns'] or '—'}</td>"
                 f"<td class=n>{r['peak']}</td>{ranks}<td class=n>{r['problems'] or '—'}</td></tr>")
    names = {r["tag"]: r["name"] for r in standings}
    battles = "".join(f"<tr><td class=n>{w['turn']}</td><td>{cell(names[w['winner']])}</td><td class=n>{w['days']}</td>"
                      f"<td>{cell(w['reason'])}</td><td><a href=\"{cell(w['file'])}\">觀看回放</a></td></tr>" for w in wars)
    broken = "".join(f"<li>{cell(os.path.basename(p))}：{cell(e)}</li>" for p, e in failed)
    page = f"""<!DOCTYPE html>
<html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>戰國 AI 兵法 大戰結果</title>
<style>
:root {{ color-scheme: dark; --paper:#0e1525; --ink:#ece6d6; --mute:#a3a9bb; --line:#2d3856; --gold:#cfa95f; }}
body {{ margin:0; padding:32px 20px 64px; background:var(--paper); color:var(--ink);
  font:16px/1.6 "Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif; }}
main {{ max-width:1040px; margin:auto; }}
h1,h2 {{ font-family:"Noto Serif TC","Songti TC","PMingLiU",serif; line-height:1.3; }}
p {{ color:var(--mute); }}
.scroll {{ overflow-x:auto; }}
table {{ border-collapse:collapse; width:100%; }}
th,td {{ text-align:left; padding:8px 12px; border-bottom:1px solid var(--line); white-space:nowrap; }}
.n {{ text-align:right; font-variant-numeric:tabular-nums; }}
.bot th {{ font-weight:400; color:var(--mute); }}
small {{ margin-left:8px; font-weight:400; color:var(--mute); }}
a {{ color:var(--gold); }}
</style><main>
<h1>大戰結果</h1>
<div class=scroll><table><tr><th class=n>場次<th>勝者<th class=n>天數<th>結果<th>
{battles}</table></div>
<h2>總排名</h2>
<p>每場的積分是排在自己後面的國家數，統一天下者再加總國數的一半。點選名次可開啟該玩家的戰報。</p>
<div class=scroll><table><tr><th class=n>名次<th>大名<th class=n>積分<th class=n>統一<th class=n>最多城數{heads}<th class=n>執行問題
{rows}</table></div>
{f'<h2>無法載入</h2><ul>{broken}</ul>' if broken else ''}
</main></html>"""
    with open(path, "w", encoding="utf-8") as file:
        file.write(page)
