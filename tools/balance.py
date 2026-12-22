"""平衡測試：各種典型編成在同等花費下兩兩會戰（雙方皆用預設戰術），列出勝率。

用法：python tools/balance.py [預算] [每組場數]
新增或調整道具後執行一次，確認沒有任何編成對所有對手都佔優勢。
"""
import multiprocessing
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sengoku_engine.battle import Battle  # noqa: E402
from sengoku_engine.catalog import RULES  # noqa: E402
from sengoku_engine.model import Army, City, check_loadout, unit_price  # noqa: E402
from sengoku_engine.worldmap import MAPS  # noqa: E402

# 名稱: （陣形, [（兵種, 武器, 鎧甲, 配件, 排, 人數比例）]）
ARCHETYPES = {
    "農兵海":     ("gyorin", [("peasant", "bamboo_spear", "none", "nobori", "front", 1)]),
    "足輕槍":     ("gyorin", [("ashigaru", "yari", "haraate", "none", "front", 1)]),
    "足輕槍重裝": ("gyorin", [("ashigaru", "nagae_yari", "oyoroi", "nobori", "front", 1)]),
    "槍+弓":      ("ganko", [("ashigaru", "yari", "domaru", "none", "front", 1),
                             ("archer", "yumi", "none", "none", "rear", 1)]),
    "槍+大弓":    ("ganko", [("ashigaru", "yari", "domaru", "none", "front", 1),
                             ("archer", "daikyu", "none", "none", "rear", 1)]),
    "弓兵海":     ("ganko", [("archer", "yumi", "haraate", "none", "front", 1),
                             ("archer", "yumi", "none", "none", "rear", 1)]),
    "三段擊":     ("ganko", [("ashigaru", "yari", "domaru", "bohosaku", "front", 1),
                             ("gunner", "tanegashima", "none", "hayago", "rear", 1.2)]),
    "鐵砲齊射":   ("ganko", [("gunner", "tanegashima", "haraate", "none", "front", 1)]),
    "大筒":       ("ganko", [("ashigaru", "yari", "domaru", "none", "front", 1.5),
                             ("gunner", "ozutsu", "none", "none", "rear", 1)]),
    "騎馬突擊":   ("hoshi", [("cavalry", "bajo_yari", "domaru", "none", "front", 1)]),
    "重騎馬":     ("hoshi", [("cavalry", "bajo_yari", "tosei", "umayoroi", "front", 1)]),
    "弓騎馬":     ("ganko", [("cavalry", "yumi", "haraate", "none", "front", 1)]),
    "騎馬鐵砲":   ("ganko", [("cavalry", "bajozutsu", "domaru", "none", "front", 1)]),
    "武士刀":     ("gyorin", [("samurai", "katana", "domaru", "none", "front", 1)]),
    "武士重裝":   ("gyorin", [("samurai", "naginata", "tosei", "none", "front", 1)]),
    "旗本":       ("gyorin", [("hatamoto", "naginata", "tosei", "none", "front", 1)]),
    "旗本+足輕":  ("gyorin", [("hatamoto", "naginata", "tosei", "none", "front", 1),
                              ("ashigaru", "yari", "haraate", "none", "front", 2)]),
    "浪人野太刀": ("gyorin", [("ronin", "nodachi", "haraate", "none", "front", 1)]),
    "僧兵薙刀":   ("gyorin", [("sohei", "naginata", "domaru", "none", "front", 1)]),
    "金碎棒":     ("gyorin", [("ronin", "kanabo", "domaru", "none", "front", 1)]),
    "忍者":       ("kakuyoku", [("ninja", "shuriken", "kusari", "none", "front", 1)]),
    "焙烙":       ("ganko", [("ashigaru", "yari", "domaru", "none", "front", 1),
                             ("engineer", "horoku", "haraate", "none", "front", 1)]),
    "混成":       ("gyorin", [("samurai", "naginata", "domaru", "jindaiko", "front", 1),
                              ("archer", "yumi", "none", "none", "rear", 1.5),
                              ("cavalry", "bajo_yari", "domaru", "none", "front", 0.7)]),
}


def make_army(side, archetype, budget, city):
    formation, parts = ARCHETYPES[archetype]
    army = Army("W1" if side == "west" else "E1", side, archetype, formation, city)
    army.moved = True
    price = sum(unit_price(*p[:4]) * p[5] for p in parts)
    for unit, weapon, armor, gear, row, share in parts:
        check_loadout(unit, weapon, armor, gear)
        total = int(budget / price * share)
        while total > 0:
            army.add({"unit": unit, "weapon": weapon, "armor": armor, "gear": gear, "row": row,
                      "soldiers": min(total, RULES["squad_max"])})
            total -= RULES["squad_max"]
    return army


def duel(a, b, budget, seed):
    """回傳 a 的得分：勝 1、敗 0、未分勝負依剩餘兵力價值比例。"""
    rng = random.Random(seed)
    city = City("field", dict(MAPS["tokaido"]["cities"]["kawanakajima"],
                              terrain=rng.choice(["plain", "mountain", "river"])), None)
    weather = rng.choices(["sunny", "rain", "fog"], [60, 22, 18])[0]
    flip = seed % 2
    armies = {"west": [make_army("west", b if flip else a, budget, city.id)],
              "east": [make_army("east", a if flip else b, budget, city.id)]}
    report = Battle(city, armies, weather, rng, ask=lambda *_: None, note=lambda *_: None).run()
    mine = "east" if flip else "west"
    if report["winner"]:
        return 1.0 if report["winner"] == mine else 0.0
    value = {side: armies[side][0].value + 1 for side in armies}
    return value[mine] / sum(value.values())


def pairing(job):
    a, b, budget, games = job
    return a, b, sum(duel(a, b, budget, seed) for seed in range(games)) / games


def main():
    budget = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    games = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    names = list(ARCHETYPES)
    table = {a: {} for a in names}
    jobs = [(a, b, budget, games) for i, a in enumerate(names) for b in names[i + 1:]]
    with multiprocessing.Pool() as pool:
        for a, b, rate in pool.imap_unordered(pairing, jobs, chunksize=4):
            table[a][b], table[b][a] = rate, 1 - rate
    average = {a: sum(row.values()) / len(row) for a, row in table.items()}
    print(f"預算 {budget}，每組 {games} 場\n平均勝率  剋制（勝率最高 3 個）/ 被剋（勝率最低 3 個）")
    for a in sorted(names, key=average.get, reverse=True):
        row = sorted(table[a], key=table[a].get)
        best = "、".join(f"{b} {table[a][b]:.0%}" for b in row[:-4:-1])
        worst = "、".join(f"{b} {table[a][b]:.0%}" for b in row[:3])
        print(f"{average[a]:5.0%}  {a}\n         剋 {best}\n         怕 {worst}")


if __name__ == "__main__":
    main()
