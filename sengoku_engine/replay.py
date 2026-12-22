"""回放與總排名的 HTML 輸出（單一檔案、離線可開）。"""
from __future__ import annotations

import base64
import html
import json
import os
import zlib

from . import catalog
from .coastline import COASTLINE
from .worldmap import REGIONS, TRAITS

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "replay_template.html")
# 依「與前面所有顏色差異最大」的順序排列；國家多時顏色仍會相近，所以地圖與圖表一律同時標示國名
PALETTE = ("d74748 35df8b 2b59c8 437200 c7aff5 f5ae4b b253bc 558a97 14d3f7 82574b c1908c 94ab39 58a2f2 a7c8a6 ad215f "
           "f3669a f4741e b180fc 9c7b31 6c5594 4bb3a1 15985b ff97ce 6b76d2 98738e b0cd26 3f6e5d 1f6a96 e1b1a3 92339b "
           "9c99c2 9bc4e1 c79512 746208 768b09 b36955 a2a276 a33e23 c1587d 23dbc1 e97873 49ba4e d47abf f592fe 0081e7 "
           "6349c1 9260da 8c4a6d").split()


def labels():
    names = {key: {k: v["name"] for k, v in table.items()} for key, table in (
        ("unit", catalog.UNITS), ("weapon", catalog.WEAPONS), ("armor", catalog.ARMORS), ("gear", catalog.GEARS),
        ("formation", catalog.FORMATIONS), ("weather", catalog.WEATHER), ("terrain", catalog.TERRAIN),
        ("trait", TRAITS))}
    return dict(names, region=REGIONS)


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


def pack(replay):
    """轉成精簡格式：國家與城池改用索引，城池歸屬只記變動。"""
    cities, factions = replay["map"]["cities"], replay["factions"]
    city = {cid: i for i, cid in enumerate(cities)}
    who = {fid: i for i, fid in enumerate(factions)}
    who[None] = -1
    colors = paint(factions, cities)
    frames, before = [], [None] * len(city)
    for frame in replay["frames"]:
        moved = [[i, who[o]] for i, (o, p) in enumerate(zip(frame["owners"], before)) if o != p]
        before = frame["owners"]
        armies = []
        for aid, name, soldiers, spot, retreating in frame["armies"]:
            place = [city[spot]] if isinstance(spot, str) else [city[spot[0]], city[spot[1]], spot[2]]
            armies.append([aid, who[aid.split("-")[0]], name, soldiers, retreating, *place])
        battles = []
        for b in frame["battles"]:
            battles.append({"c": city[b["city"]], "o": who[b["owner"]], "t": b["text"], "h": [[who[x], who[y]] for x, y in b["hostile"]],
                            "s": [{"f": who[fid], "r": s["result"], "p": s["power"], "k": s["kills"], "a": s["after"],
                                   "n": b["series"][fid], "q": [r[1:] for r in s["roster"]]}
                                  for fid, s in b["sides"].items()]})
        frames.append({"w": frame["weather"], "o": moved, "a": armies, "b": battles,
                       "e": [[e["type"], e["text"], city[e["city"]] if e["city"] else -1, [who[f] for f in e["who"]]]
                             for e in frame["events"] if e["type"] not in ("siege", "standoff", "evaded", "caught")]})
    return {
        "map": {"name": replay["map"]["name"], "coast": COASTLINE, "cities": [dict(c, id=cid) for cid, c in cities.items()],
                "roads": [[city[a], city[b], n, int(sea)] for a, b, n, sea in replay["map"]["roads"]]},
        "factions": [dict(f, home=city[f["home"]], fallen_by=who[f["fallen_by"]], color="#" + colors[fid])
                     for fid, f in factions.items()],
        "result": dict(replay["result"], winner=who[replay["result"]["winner"]]), "seed": replay["seed"],
        "frames": frames, "labels": labels(),
    }


def write_replay(replay, path):
    with open(TEMPLATE, encoding="utf-8") as file:
        page = file.read()
    raw = json.dumps(pack(replay), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    title = f"{replay['map']['name']}・{len(replay['factions'])} 國大戰"
    page = page.replace("__TITLE__", html.escape(title))
    page = page.replace("__DATA__", base64.b64encode(zlib.compress(raw, 9)).decode("ascii"))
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
