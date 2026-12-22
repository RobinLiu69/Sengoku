"""回放與聯賽結果的 HTML 輸出（單一檔案、離線可開）。"""
from __future__ import annotations

import html
import json
import os

from . import catalog

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "replay_template.html")


def labels():
    names = {key: {k: v["name"] for k, v in table.items()} for key, table in (
        ("unit", catalog.UNITS), ("weapon", catalog.WEAPONS), ("armor", catalog.ARMORS), ("gear", catalog.GEARS),
        ("formation", catalog.FORMATIONS), ("weather", catalog.WEATHER), ("terrain", catalog.TERRAIN))}
    names["action"] = dict(catalog.ACTIONS, wait="接近", reload="裝填")
    return names


def write_replay(replay, path):
    with open(TEMPLATE, encoding="utf-8") as file:
        page = file.read()
    data = json.dumps(dict(replay, labels=labels()), ensure_ascii=False, separators=(",", ":"))
    title = f"{replay['players']['west']['name']} 對 {replay['players']['east']['name']}"
    page = page.replace("__TITLE__", html.escape(title))
    page = page.replace("__DATA__", data.replace("<", "\\u003c"))
    with open(path, "w", encoding="utf-8") as file:
        file.write(page)


def write_index(standings, games, failed, path):
    cell = html.escape
    names = {row["tag"]: row["name"] for row in standings}
    rows = "".join(
        f"<tr><td class=n>{i}</td><th scope=row>{cell(r['name'])}<small>{cell(r['author'])}</small></th>"
        f"<td class=n>{r['points']}</td><td class=n>{r['wins']}</td><td class=n>{r['draws']}</td>"
        f"<td class=n>{r['losses']}</td><td class=n>{r['margin']:+d}</td>"
        f"<td><a href=\"log_{cell(r['tag'])}.txt\">紀錄</a></td></tr>" for i, r in enumerate(standings, 1))
    matches = ""
    for g in games:
        marks = {side: " class=win" if g["result"]["winner"] == side else "" for side in ("west", "east")}
        score = g["result"]["score"]
        matches += (f"<tr><td class=n>{g['index']}</td><td{marks['west']}>{cell(names[g['west']])}</td>"
                    f"<td{marks['east']}>{cell(names[g['east']])}</td>"
                    f"<td class=n>{score['west']}:{score['east']}</td>"
                    f"<td>第 {g['result']['days']} 天，{cell(g['result']['reason'])}</td>"
                    f"<td><a href=\"{cell(g['file'])}\">回放</a></td></tr>")
    broken = "".join(f"<li>{cell(os.path.basename(p))}:{cell(e)}</li>" for p, e in failed)
    page = f"""<!DOCTYPE html>
<html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>戰國 AI 兵法 聯賽結果</title>
<style>
:root {{ color-scheme: dark; --paper:#0e1525; --ink:#ece6d6; --line:#2d3856; --gold:#cfa95f; }}
body {{ margin:0; padding:32px 20px 64px; background:var(--paper); color:var(--ink);
  font:16px/1.6 "Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif; }}
main {{ max-width:900px; margin:auto; }}
h1,h2 {{ font-family:"Noto Serif TC","Songti TC","PMingLiU",serif; line-height:1.3; }}
.scroll {{ overflow-x:auto; }}
table {{ border-collapse:collapse; width:100%; }}
th,td {{ text-align:left; padding:8px 12px; border-bottom:1px solid var(--line); white-space:nowrap; }}
.n {{ text-align:right; font-variant-numeric:tabular-nums; }}
small {{ margin-left:8px; font-weight:400; opacity:.7; }}
.win {{ color:var(--gold); font-weight:700; }}
a {{ color:var(--gold); }}
</style><main>
<h1>聯賽結果</h1>
<div class=scroll><table><tr><th class=n>名次<th>大名<th class=n>積分<th class=n>勝<th class=n>和<th class=n>敗<th class=n>分差<th>
{rows}</table></div>
<h2>對戰列表</h2>
<div class=scroll><table><tr><th class=n>場次<th>西軍<th>東軍<th class=n>比分<th>結果<th>
{matches}</table></div>
{f'<h2>無法載入</h2><ul>{broken}</ul>' if broken else ''}
</main></html>"""
    with open(path, "w", encoding="utf-8") as file:
        file.write(page)
