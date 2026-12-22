"""由道具目錄產生 README 數值表、範例輸入與玩家包，確保規則書與程式一致。"""
from __future__ import annotations

import json
import os
import re
import zipfile

from .catalog import (ARMORS, EFFECTS, FORMATION_EFFECTS, FORMATIONS, GEARS, RULES, TACTICS, TERRAIN, UNITS,
                      WEAPON_CLASSES, WEAPONS, WEATHER)
from .match import Match
from .sandbox import PlayerProcess
from .worldmap import MAPS, TRAITS

KIT_FILES = ("README.md", "examples/my_strategy.py", "examples/sample_input.json")


def effect_text(effects, limits=()):
    parts = list(limits)
    for key, value in effects.items():
        parts.append(EFFECTS[key][1].format(v=value))
    return "；".join(parts) or "—"


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def item_limits(item):
    limits = []
    if "only" in item:
        limits.append("限" + "、".join({"foot": "步兵", "mounted": "騎乘"}[t] for t in item["only"]))
    if "classes" in item:
        limits.append("限武器類別 " + "/".join(item["classes"]))
    return limits


def units_table():
    return table(
        ["id", "名稱", "費用", "近戰", "遠程", "防禦", "士氣", "速度", "攻城", "鎧甲重量上限", "可用武器類別", "特性"],
        [[f"`{k}`", u["name"], u["cost"], u["melee"], u["ranged"], u["defense"], u["morale"], u["speed"], u["siege"],
          u["max_weight"], " ".join(u["weapons"]),
          effect_text(u["effects"], ["騎乘"] if "mounted" in u["tags"] else [])] for k, u in UNITS.items()])


def weapons_table():
    return table(
        ["id", "名稱", "類別", "費用", "攻擊", "穿甲", "重量", "後排出手", "打後排", "裝填", "攻城", "特性"],
        [[f"`{k}`", w["name"], f"`{w['class']}` {WEAPON_CLASSES[w['class']]}", w["cost"], w["attack"], w["pierce"],
          w["weight"], f"×{w['rear_power']}" if w["rear_power"] else "✗", f"×{w['vs_rear']}" if w["vs_rear"] else "✗",
          w["reload"], w["siege"], effect_text(w["effects"], item_limits(w))] for k, w in WEAPONS.items()])


def armors_table():
    return table(["id", "名稱", "費用", "近戰防禦", "遠程防禦", "重量", "特性"],
                 [[f"`{k}`", a["name"], a["cost"], a["melee_def"], a["ranged_def"], a["weight"],
                   effect_text(a["effects"])] for k, a in ARMORS.items()])


def gears_table():
    return table(["id", "名稱", "費用", "重量", "效果"],
                 [[f"`{k}`", g["name"], g["cost"], g["weight"], effect_text(g["effects"], item_limits(g))]
                  for k, g in GEARS.items()])


def formations_table():
    return table(["id", "名稱", "效果"],
                 [[f"`{k}`", f["name"], "；".join(FORMATION_EFFECTS[e].format(v=v) for e, v in f["effects"].items())]
                  for k, f in FORMATIONS.items()])


def environment_table():
    words = dict(WEAPON_CLASSES, flank="迂迴", charge="突擊", mounted="騎乘單位")
    total = sum(w["weight"] for w in WEATHER.values())

    def describe(mods):
        return "；".join(f"{words[k]}傷害 ×{v}" for k, v in mods.items()) or "—"
    rows = [["天候", f"`{k}`", w["name"], f"{w['weight'] / total:.0%}", describe(w["mods"])] for k, w in WEATHER.items()]
    rows += [["地形", f"`{k}`", t["name"], "—", describe(t["mods"])] for k, t in TERRAIN.items()]
    return table(["種類", "id", "名稱", "機率", "影響（攻擊方）"], rows)


def cities_table():
    data = MAPS["tokaido"]
    home = {cid: side for side, cid in data["capitals"].items()}
    roads = {cid: [] for cid in data["cities"]}
    for a, b, length in data["roads"]:
        roads[a].append(f"{b} {length}")
        roads[b].append(f"{a} {length}")
    note = {"west": "（西軍本城）", "east": "（東軍本城）"}
    return table(["id", "名稱", "收入", "城防", "徵兵上限", "地形", "特產", "道路（目的地 路程）"],
                 [[f"`{cid}`", c["name"] + note.get(home.get(cid), ""), c["income"], c["defense"], c["recruit"],
                   c["terrain"], f"`{c['trait']}` {TRAITS[c['trait']]['name']}", "、".join(roads[cid])]
                  for cid, c in data["cities"].items()])


def traits_table():
    return table(["id", "名稱", "效果"], [[f"`{k}`", t["name"], t["desc"]] for k, t in TRAITS.items()])


def limits_table():
    r = RULES
    return table(["項目", "數值"], [
        ["開局資金", f"{r['start_gold']} 金（沒花完會保留到開戰後）"],
        ["部隊", f"最多 {r['max_armies']} 支；每支最多 {r['max_squads']} 個小隊"],
        ["小隊人數", f"{r['squad_min']}~{r['squad_max']} 人"],
        ["會戰前排", f"每方最多 {r['front_limit']} 個小隊，超出者自動改為後排"],
        ["比賽天數", f"{r['max_days']} 天；每場會戰最多 {r['battle_rounds']} 回合"],
        ["兵糧", f"基本 {r['base_food']} 天；在我方城池過夜會補滿，否則每天 -1"],
        ["斷糧（兵糧 0）", f"每天損失 {r['starve_loss']:.0%} 兵力、{r['starve_morale']} 士氣"],
        ["士氣恢復", f"我方城池過夜 +{r['rest_home']}，其他地方 +{r['rest_field']}"],
        ["城防", f"沒有被敵軍佔據時每天修復 {r['repair']}；易主後重設為上限的 {r['captured_defense']:.0%}"],
    ])


def score_text():
    r = RULES
    return (f"分數 = 城池數 × {r['score_city']} + 現存士兵的總費用 × {r['score_army']}"
            f" + 消滅敵軍的總費用 × {r['score_kill']}")


def evade_text():
    e = RULES["evade"]
    return (f"避戰成功率 = {e['base']} + {e['speed']} ×（我軍速度 − 敵軍最快速度）+ 隱密部隊 {e['stealth']}"
            f" + 霧天 {e['fog']}，限制在 {e['min']}~{e['max']} 之間，每支部隊分別判定")


def actions_table():
    t = TACTICS
    return table(["do", "名稱", "使用條件", "效果"], [
        ["`attack`", "普通攻擊", "—", "基準"],
        ["`charge`", "突擊", "近戰武器", f"傷害 ×{t['charge']}（每場會戰首次；之後 ×{t['recharge']}），"
         f"並額外打擊士氣 {t['charge_shock']}；該回合受到傷害 ×{t['charge_taken']}"],
        ["`guard`", "堅守", "—", f"受近戰傷害 ×{t['guard_melee_taken']}、受遠程傷害 ×{t['guard_ranged_taken']}，"
         f"士氣 +{t['guard_morale']}；仍會攻擊但傷害 ×{t['guard']}。持長柄或馬防柵者被突擊時，"
         f"抵銷對方的突擊加成，並立刻反擊（普通攻擊的 {t['counter']} 倍）"],
        ["`flank`", "迂迴", "騎乘兵種、忍者", f"無視前後排，可打任何目標；傷害 ×{t['flank']}，額外打擊士氣 "
         f"{t['flank_shock']}。敵方前排只要有人堅守，打後排的傷害再 ×{t['flank_blocked']}"],
        ["`shift`", "換排", "—", f"前排與後排互換，該回合不攻擊，受到傷害 ×{t['exposed_taken']}"],
        ["`retreat`", "撤退", "—", f"回合結束時脫離會戰，該回合不攻擊，受到傷害 ×{t['exposed_taken']}"],
    ])


def formula_text():
    r, t = RULES, TACTICS
    crowd = "、".join(f"{c:.0%}" for c in r["crowding"])
    return f"""```text
殺傷人數 = 攻擊方人數 × {t['kill_rate']} × 攻擊 ÷ 防禦 × 各種倍率 × 亂數(0.9~1.1)

攻擊 = 兵種近戰（或遠程）+ 武器攻擊      ← 弓、鐵砲、投擲用「遠程」，其餘用「近戰」
防禦 = 兵種防禦 + 鎧甲近戰（或遠程）防禦 ×（1 − 武器穿甲）
```

- **倍率**：動作、前後排、兵種/武器/配件特性、陣形、天候、地形全部相乘。
- **守城**：在自己的城作戰，受到傷害再減少（城防全滿時 {r['wall_bonus']:.0%}，依城防比例計）。
- **以逸待勞**：當天沒有移動的部隊，受到傷害 ×{r['dug_in']}。
- **集火遞減**：同一回合打同一個目標時，第 1、2、3 支以後的小隊傷害依序為 {crowd}。
- **士氣**：損失 = {t['morale_rate']} × 該回合傷亡 ÷ 會戰開始時人數，再加上突擊、迂迴、鐵砲等額外打擊（攻擊方滿 {t['shock_size']} 人才有全額）。
- **潰逃**：士氣歸零即潰逃，退出該場會戰；每 100 人潰逃會讓其他友軍士氣再降 {t['rout_shock']}。
- **戰後**：傷亡的 {r['wounded_return']:.0%} 會歸隊。敗方潰逃的小隊再損失 {t['pursuit_routed']:.0%}、撤退的小隊損失 {t['pursuit_withdrawn']:.0%}（勝方有存活的騎乘單位時 ×{t['pursuit_mounted']}）。"""


TABLES = {
    "limits": limits_table, "score": score_text, "evade": evade_text, "actions": actions_table,
    "formula": formula_text,
    "units": units_table, "weapons": weapons_table, "armors": armors_table, "gears": gears_table,
    "formations": formations_table, "environment": environment_table, "cities": cities_table, "traits": traits_table,
}


def render_readme(text):
    for name, build in TABLES.items():
        pattern = re.compile(rf"(<!-- BEGIN:{name} -->\n).*?(<!-- END:{name} -->)", re.S)
        text, count = pattern.subn(lambda m: m.group(1) + build() + "\n" + m.group(2), text)
        if count != 1:
            raise ValueError(f"README 缺少 {name} 表格標記")
    return text


class Recorder:
    """包住玩家，記下每個函式收到的輸入。"""

    def __init__(self, player):
        self.player = player
        self.name, self.author = player.name, player.author
        self.inputs = []

    def has(self, fn):
        return self.player.has(fn)

    def call(self, fn, state):
        self.inputs.append((fn, json.loads(json.dumps(state))))
        return self.player.call(fn, state)


def sample_input(root):
    """跑一場真實比賽，為每個函式各挑一筆有代表性的輸入。"""
    with PlayerProcess(os.path.join(root, "examples", "my_strategy.py"), 1) as west, \
            PlayerProcess(os.path.join(root, "bots", "oda.py"), 2) as east:
        recorder = Recorder(west)
        Match(recorder, east, seed=1).play()

    def pick(fn, good):
        states = [s for f, s in recorder.inputs if f == fn]
        return next((s for s in states if good(s)), states[0])
    return {
        "build": pick("build", lambda s: True),
        "command": pick("command", lambda s: s["enemy_armies"] and s["events"] and any(a["road"] for a in s["my_armies"])),
        "engage": pick("engage", lambda s: True),
        "battle": pick("battle", lambda s: s["round"] == 2 and len(s["my_squads"]) > 1),
    }


def update(root):
    readme = os.path.join(root, "README.md")
    with open(readme, encoding="utf-8") as file:
        text = render_readme(file.read())
    with open(readme, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
    with open(os.path.join(root, "examples", "sample_input.json"), "w", encoding="utf-8", newline="\n") as file:
        json.dump(sample_input(root), file, ensure_ascii=False, indent=1)
        file.write("\n")


def make_kit(root, folder):
    path = os.path.join(folder, "sengoku_player_kit.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in KIT_FILES:
            archive.write(os.path.join(root, name), "sengoku_player_kit/" + os.path.basename(name))
    return path
