"""平衡測試：各種典型編成在同等花費下兩兩會戰（雙方皆用預設戰術），列出勝率。

用法：python tools/balance.py [預算] [每組場數] [地形]
新增或調整道具後執行一次，確認沒有任何編成對所有對手都佔優勢。不指定地形時，每場隨機抽地形與天候。
"""
import multiprocessing
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sengoku_engine.battle import Battle, Site  # noqa: E402
from sengoku_engine.catalog import TERRAIN  # noqa: E402
from sengoku_engine.model import Army, check_loadout, unit_price  # noqa: E402

SPEAR = ("ashigaru", "yari", "domaru", "none", "front", 1)
# 名稱: （陣形, [（兵種, 武器, 鎧甲, 配件, 排, 人數比例）]）；初期＝開局就能組，其餘需要技術或特產
EARLY = {
    "農兵海": ("gyorin", [("peasant", "bamboo_spear", "none", "nobori", "front", 1)]),
    "足輕槍": ("gyorin", [("ashigaru", "yari", "haraate", "none", "front", 1)]),
    "槍+弓": ("ganko", [SPEAR, ("archer", "yumi", "none", "none", "rear", 0.8)]),
    "弓兵海": ("ganko", [("archer", "yumi", "haraate", "none", "front", 1), ("archer", "yumi", "none", "none", "rear", 1)]),
    "竹束槍": ("gyorin", [("ashigaru", "yari", "haraate", "taketaba", "front", 1)]),
    "浪人刀": ("gyorin", [("ronin", "katana", "domaru", "none", "front", 1)]),
    "武士刀": ("gyorin", [("samurai", "katana", "domaru", "none", "front", 1)]),
    "武士薙刀": ("gyorin", [("samurai", "naginata", "domaru", "none", "front", 1)]),
    "女武者": ("ganko", [("onna", "naginata", "domaru", "none", "front", 1), ("onna", "yumi", "haraate", "none", "rear", 0.7)]),
    "金碎棒": ("gyorin", [("ronin", "kanabo", "domaru", "none", "front", 1)]),
    "騎馬突擊": ("hoshi", [("cavalry", "bajo_yari", "domaru", "none", "front", 1)]),
    "槍+騎馬翼": ("kakuyoku", [("ashigaru", "yari", "domaru", "none", "front", 1), ("cavalry", "bajo_yari", "domaru", "none", "wing", 0.35)]),
    "早馬": ("ganko", [("hayauma", "yumi", "haraate", "none", "front", 1)]),
    "傾奇者": ("hoshi", [("kabuki", "katana", "haraate", "none", "front", 1)]),
    "一揆眾": ("gyorin", [("ikko", "yari", "haraate", "none", "front", 1)]),
    "僧兵": ("gyorin", [("sohei", "naginata", "domaru", "none", "front", 1)]),
    "山伏": ("gyorin", [("yamabushi", "naginata", "haraate", "none", "front", 1)]),
    "忍者": ("kakuyoku", [("ninja", "katana", "kusari", "none", "front", 1)]),
    "水軍眾": ("gyorin", [("suigun", "yari", "domaru", "none", "front", 1)]),
    "槍+預備武士": ("gyorin", [("ashigaru", "yari", "domaru", "none", "front", 1), ("samurai", "katana", "domaru", "none", "reserve", 0.35)]),
}
LATE = {
    "長柄雙列": ("gyorin", [("ashigaru", "nagae_yari", "okegawa", "nobori", "front", 1), ("ashigaru", "nagae_yari", "haraate", "nobori", "rear", 0.6)]),
    "大弓陣": ("ganko", [("ashigaru", "nagae_yari", "okegawa", "none", "front", 1), ("archer", "daikyu", "none", "none", "rear", 0.9)]),
    "弩陣": ("ganko", [("ashigaru", "nagae_yari", "okegawa", "none", "front", 1), ("archer", "oyumi", "none", "none", "rear", 0.9)]),
    "鐵砲陣": ("ganko", [("ashigaru", "nagae_yari", "domaru", "bohosaku", "front", 1), ("gunner", "tanegashima", "none", "none", "rear", 0.9)]),
    "三段擊": ("ganko", [("ashigaru", "nagae_yari", "domaru", "bohosaku", "front", 1), ("gunner", "tanegashima", "none", "hayago", "rear", 0.9)]),
    "大筒陣": ("ganko", [("ashigaru", "nagae_yari", "okegawa", "none", "front", 1), ("ishibiya", "ozutsu", "none", "none", "rear", 0.5)]),
    "國崩陣": ("ganko", [("ashigaru", "nagae_yari", "okegawa", "none", "front", 1), ("ishibiya", "kunikuzushi", "none", "none", "rear", 0.25)]),
    "赤備": ("hoshi", [("cavalry", "bajo_yari", "tosei", "umayoroi", "front", 1)]),
    "騎馬鐵砲": ("ganko", [("cavalry", "bajozutsu", "domaru", "none", "front", 1)]),
    "流鏑馬": ("ganko", [("yabusame", "yumi", "haraate", "horo", "front", 1)]),
    "重武士": ("gyorin", [("samurai", "jumonji", "tosei", "none", "front", 1)]),
    "旗本": ("gyorin", [("hatamoto", "jumonji", "tosei", "none", "front", 1)]),
    "野太刀隊": ("gyorin", [("ronin", "nodachi", "domaru", "nobori", "front", 1)]),
    "大斧隊": ("gyorin", [("ronin", "ono", "okegawa", "nobori", "front", 1)]),
    "忍軍": ("kakuyoku", [("ashigaru", "yari", "okegawa", "makibishi", "front", 1), ("ninja", "kusarigama", "kikko", "kemuridama", "wing", 0.4)]),
    "火攻": ("ganko", [("ashigaru", "yari", "okegawa", "none", "front", 1), ("archer", "yumi", "none", "hiya", "rear", 0.9)]),
    "焙烙": ("ganko", [("ashigaru", "yari", "okegawa", "none", "front", 1), ("engineer", "horoku", "haraate", "none", "front", 0.6)]),
    "根來眾": ("ganko", [("ikko", "nagae_yari", "haraate", "none", "front", 1), ("negoro", "tanegashima", "haraate", "none", "rear", 0.6)]),
    "南蠻胴": ("gyorin", [("samurai", "naginata", "nanban", "none", "front", 1)]),
    "混成": ("kakuyoku", [("samurai", "jumonji", "tosei", "jindaiko", "front", 1), ("gunner", "tanegashima", "none", "hayago", "rear", 0.8),
                         ("cavalry", "bajo_yari", "domaru", "none", "wing", 0.3)]),
}
ARCHETYPES = {**EARLY, **LATE}


def make_army(fid, archetype, budget):
    formation, parts = ARCHETYPES[archetype]
    army = Army(f"{fid}-1", fid, archetype, formation, "field")
    army.moved = True
    price = sum(unit_price(*p[:4]) * p[5] for p in parts)
    for unit, weapon, armor, gear, row, share in parts:
        check_loadout(unit, weapon, armor, gear)
        army.add({"unit": unit, "weapon": weapon, "armor": armor, "gear": gear, "row": row,
                  "soldiers": int(budget / price * share)}, 30)
    return army


def duel(a, b, budget, seed, terrain=None):
    """回傳 a 的得分：勝 1、敗 0、未分勝負依剩餘兵力價值比例。"""
    rng = random.Random(seed)
    place = terrain or rng.choices(["plain", "hills", "forest", "river", "mountain", "coast", "marsh"], [34, 16, 10, 14, 8, 10, 8])[0]
    weather = rng.choices(["clear", "cloudy", "wind", "rain", "fog", "snow"], [44, 22, 10, 14, 5, 5])[0]
    armies = {"F1": [make_army("F1", a, budget)], "F2": [make_army("F2", b, budget)]}
    sides = Battle(Site("野外", place, weather), armies, {"F1": {"F2"}, "F2": {"F1"}}, rng,
                   ask=lambda states: {}, note=lambda *_: None).run()["sides"]
    if sides["F1"]["result"] in ("win", "lose"):
        return 1.0 if sides["F1"]["result"] == "win" else 0.0
    value = {fid: armies[fid][0].value + 1 for fid in armies}
    return value["F1"] / sum(value.values())


def pairing(job):
    a, b, budget, games, terrain = job
    return a, b, sum(duel(a, b, budget, seed, terrain) for seed in range(games)) / games


def main():
    budget = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    games = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    terrain = sys.argv[3] if len(sys.argv) > 3 else None
    if terrain and terrain not in TERRAIN:
        sys.exit(f"沒有地形 {terrain}，可用：{', '.join(TERRAIN)}")
    with multiprocessing.Pool() as pool:
        for title, group in (("開局可用", EARLY), ("研究後", LATE)):
            names = list(group)
            table = {a: {} for a in names}
            jobs = [(a, b, budget, games, terrain) for i, a in enumerate(names) for b in names[i + 1:]]
            for a, b, rate in pool.imap_unordered(pairing, jobs, chunksize=4):
                table[a][b], table[b][a] = rate, 1 - rate
            average = {a: sum(row.values()) / len(row) for a, row in table.items()}
            print(f"\n== {title}（預算 {budget}，每組 {games} 場，{TERRAIN[terrain]['name'] if terrain else '隨機地形與天候'}）")
            for a in sorted(names, key=average.get, reverse=True):
                row = sorted(table[a], key=table[a].get)
                best = "、".join(f"{b} {table[a][b]:.0%}" for b in row[:-4:-1])
                worst = "、".join(f"{b} {table[a][b]:.0%}" for b in row[:3])
                print(f"{average[a]:5.0%}  {a}　剋 {best}　｜　怕 {worst}")


if __name__ == "__main__":
    main()
