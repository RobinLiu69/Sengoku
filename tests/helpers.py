"""測試共用的編成與工具。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sengoku_engine.match import Match  # noqa: E402
from sengoku_engine.sandbox import LocalPlayer  # noqa: E402

SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "none", "soldiers": 100, "row": "front"}
RIDER = {"unit": "cavalry", "weapon": "bajo_yari", "armor": "domaru", "gear": "none", "soldiers": 100, "row": "front"}
BOW = {"unit": "archer", "weapon": "yumi", "armor": "none", "gear": "none", "soldiers": 100, "row": "rear"}
SIEGE = {"unit": "engineer", "weapon": "yari", "armor": "none", "gear": "hashigo", "soldiers": 600}
BOTS = os.path.join(ROOT, "bots")
EXAMPLE = os.path.join(ROOT, "examples", "my_strategy.py")
HOMES = ("gifu", "kofu", "hamamatsu", "ueda")


def one_army(*squads, **extra):
    return lambda info: {"armies": [dict({"squads": [dict(s) for s in squads]}, **extra)]}


def march_to(target):
    return lambda state: [{"type": "move", "army": a["id"], "to": target} for a in state["my_armies"]]


def set_sky(match, weather="clear", temperature=15):
    """固定全國天候與氣溫，讓測試不受運氣影響。"""
    climate = match.climate
    climate.advance = lambda day: False
    climate.weather, climate.forecast = (dict.fromkeys(climate.regions, weather) for _ in range(2))
    climate.temperature = dict.fromkeys(climate.regions, temperature)


def ready(*players, homes=HOMES, seed=1, **options):
    """在練習地圖建立比賽並完成開局編成，由測試自行逐日推進。players：各國的函式 dict。天候固定為晴天。"""
    match = Match([LocalPlayer(p) for p in players], seed, "chubu", list(homes[:len(players)]), **options)
    set_sky(match)
    for fid, player in match.players.items():
        if player.has("build"):
            match.settle(match.factions[fid], player.call("build", match.build_state(fid))[0])
    match.begin()
    return match


def place(match, army, city):
    army.city, army.road, army.destination = city, None, None
    match.locate()


def on_road(match, army, start, end, done=0.0):
    """把部隊放到兩座相鄰城池之間的路上。"""
    city = match.cities[start]
    army.city, army.destination = None, end
    army.road = {"from": start, "to": end, "done": done, "length": city.neighbors[end], "kind": city.roads[end]}
    match.locate()


def agent(act="stay", lie=None, since=0, by="F2"):
    """已經在城內的細作；lie：已被 by 收買，送回的數字是實際的幾倍。"""
    return {"act": act, "arrive": 0, "inside": True, "since": since, "lie": lie, "by": by if lie else None, "heard": {}}


def give(match, fid, *cities):
    for cid in cities:
        match.cities[cid].owner = fid
    match.refresh_economy()


def events(match, kind):
    return [e for e in match.day_events if e["type"] == kind]
