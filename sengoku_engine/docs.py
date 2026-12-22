"""由道具目錄產生 README 數值表、範例輸入與玩家包，確保規則書與程式一致。"""
from __future__ import annotations

import json
import os
import re
import zipfile

from .catalog import (ARMORS, EFFECTS, FORMATION_EFFECTS, FORMATIONS, GEARS, RULES, TACTICS, TERRAIN, UNITS,
                      WEAPON_CLASSES, WEAPONS, WEATHER)
from .match import MAX_ORDERS, Match
from .sandbox import CALL_TIMEOUT, MAX_THINKING, PlayerProcess
from .worker import assemble
from .worldmap import CITIES_PER_FACTION, MAPS, REGIONS, TRAITS, load_map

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
    """每個地方一列，列出城池 id、名稱與特產；其餘數值程式裡都拿得到。"""
    cities = load_map("japan")["cities"]
    rows = []
    for region, name in REGIONS.items():
        here = [f"`{cid}` {c['name']}" + ("" if c["trait"] == "none" else f"（{TRAITS[c['trait']]['name']}）")
                for cid, c in cities.items() if c["region"] == region]
        rows.append([f"`{region}` {name}", len(here), "、".join(here)])
    return table(["地方", "城數", "城池"], rows)


def maps_table():
    rows = []
    for mid, data in MAPS.items():
        count = len(load_map(mid)["cities"])
        rows.append([data["name"], count, count // CITIES_PER_FACTION, "、".join(REGIONS[r] for r in data["regions"])])
    return table(["地圖", "城數", "最多國家", "範圍"], rows)


def traits_table():
    counts = {}
    for c in load_map("japan")["cities"].values():
        counts[c["trait"]] = counts.get(c["trait"], 0) + 1
    return table(["id", "名稱", "全圖城數", "效果"],
                 [[f"`{k}`", t["name"], counts.get(k, 0), t["desc"]] for k, t in TRAITS.items()])


def limits_table():
    r, home = RULES, RULES["home"]
    cities = load_map("japan")["cities"].values()

    def span(key):
        values = [c[key] for c in cities]
        return f"{min(values)}~{max(values)}"
    return table(["項目", "數值"], [
        ["開局", f"{r['start_gold']} 金（沒花完會保留）、居城一座"],
        ["兵力", f"**人數沒有上限**，只受資金、軍餉與各城徵兵上限約束。小隊最少 {r['squad_min']} 人"],
        ["部隊數", f"同時最多 {r['max_armies']} 支部隊，每支最多 {r['max_squads']} 種不同的小隊（相同裝備與前後排的小隊會自動合併成一支）"],
        ["居城", f"收入至少 {home['income']}、城防至少 {home['defense']}、每日徵兵上限至少 {home['recruit']}"],
        ["一般城", f"收入 {span('income')}、城防 {span('defense')}、每日徵兵上限 {span('recruit')}"],
        ["軍餉", f"每日支付全軍原價（兵種與裝備）的 {r['upkeep']:.1%}。完全付不出時每日逃散 {r['desertion']:.0%} 兵力，欠一部分則按比例"],
        ["天數", f"最多 {r['max_days']} 天；每場會戰最多 {r['battle_rounds']} 回合"],
        ["兵糧", f"基本 {r['base_food']} 天；在我方城池過夜會補滿，否則每天 -1"],
        ["斷糧（兵糧 0）", f"每天損失 {r['starve_loss']:.0%} 兵力、{r['starve_morale']} 士氣"],
        ["士氣恢復", f"我方城池過夜 +{r['rest_home']}，其他地方 +{r['rest_field']}"],
        ["城防修復", f"城內沒有他國部隊時，每天修復上限的 {r['repair']:.0%}；易主後剩上限的 {r['captured_defense']:.0%}"],
        ["每日指令", f"最多 {MAX_ORDERS} 個"],
    ])


def program_text():
    return (f"- 每次函式呼叫限時 {CALL_TIMEOUT:g} 秒，整場累計運算時間上限 {MAX_THINKING:.0f} 秒"
            f"（{RULES['max_days']} 天平均下來每天約 {MAX_THINKING / RULES['max_days'] * 1000:.0f} 毫秒）")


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
殺傷人數 = 攻擊方人數 × {t['kill_rate']} × 攻擊 ÷ 防禦 × 各種倍率 × 亂數（0.9~1.1）

攻擊 = 兵種近戰（或遠程）+ 武器攻擊      ← 弓、鐵砲、投擲用「遠程」，其餘用「近戰」
防禦 = 兵種防禦 + 鎧甲近戰（或遠程）防禦 ×（1 − 武器穿甲）
```

- **倍率**：動作、前後排、兵種/武器/配件特性、陣形、天候、地形全部相乘。
- **守城**：在自己的城作戰，受到傷害再減少（城防全滿時 {r['wall_bonus']:.0%}，依城防比例計）。
- **以逸待勞**：當天沒有移動的部隊，受到傷害 ×{r['dug_in']}。
- **圍攻**：攻擊者達到目標人數的第 1、2、3 倍時，效率依序為 {crowd}，再多就擠不進去，會自動轉攻其他目標。沒有指定目標的小隊會自行分散到戰果最好的位置。
- **掩護**：前排人數 × {r['screen']} 少於後排人數時，前排擋不住，後排視同前排。
- **士氣**：損失 = {t['morale_rate']} × 該回合傷亡 ÷ 會戰開始時人數，再加上突擊、迂迴、鐵砲等額外打擊（攻擊者達到目標人數的 {t['shock_size']} 倍才有全額）。
- **潰逃**：士氣歸零即潰逃，退出該場會戰，並打擊友軍士氣：損失 {t['rout_shock']} × 潰逃人數 ÷ 我軍開戰人數。
- **戰後**：傷亡的 {r['wounded_return']:.0%} 會歸隊。敗方潰逃的小隊再損失 {t['pursuit_routed']:.0%}、撤退的小隊損失 {t['pursuit_withdrawn']:.0%}（勝方有存活的騎乘單位時 ×{t['pursuit_mounted']}）。
- **「全部隊」效果**（陣太鼓、旗本、兵糧袋）：不疊加，攜帶者達到全部隊 {r['aura_share']:.0%} 才有全額，不足按比例減少。

所有規則只看人數**比例**：一萬人對一萬人，和一百人對一百人的過程相同。"""


TABLES = {
    "limits": limits_table, "maps": maps_table, "program": program_text, "evade": evade_text, "actions": actions_table,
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
        self.static, self.inputs = None, []

    def has(self, fn):
        return self.player.has(fn)

    def setup(self, static):
        self.static = json.loads(json.dumps(static))
        self.player.setup(static)

    def call(self, fn, state):
        self.inputs.append((fn, assemble(self.static, json.loads(json.dumps(state)))))
        return self.player.call(fn, state)


def sample_input(root):
    """在練習地圖跑一場真實對局，為每個函式各挑一筆有代表性的輸入。"""
    bots = [os.path.join(root, "bots", name) for name in ("oda.py", "takeda.py", "hojo.py")]
    players = [PlayerProcess(path, i) for i, path in enumerate([os.path.join(root, "examples", "my_strategy.py"), *bots])]
    try:
        recorder = Recorder(players[0])
        Match([recorder, *players[1:]], 1, "chubu", max_days=80).play()
    finally:
        for player in players:
            player.close()

    def pick(fn, good):
        states = [s for f, s in recorder.inputs if f == fn]
        return next((s for s in states if good(s)), states[0])
    return {
        "build": pick("build", lambda s: True),
        "command": pick("command", lambda s: s["enemy_armies"] and any(a["road"] for a in s["my_armies"])
                        and any(a["city"] for a in s["my_armies"]) and any("winners" in e and e["mine"] for e in s["events"])),
        "engage": pick("engage", lambda s: s["defending"]),
        "battle": pick("battle", lambda s: s["round"] == 2 and len(s["my_squads"]) > 1),
    }


def compact(value, depth=0):
    """輸出 JSON：外層逐行展開，放得進一行的內容不換行，方便閱讀又不會太長。"""
    line = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, (dict, list)) or not value or (depth > 1 and len(line) <= 150):
        return line
    pad = " " * (depth + 1)
    if isinstance(value, dict):
        items = [f"{json.dumps(k, ensure_ascii=False)}: {compact(v, depth + 1)}" for k, v in value.items()]
    else:
        items = [compact(v, depth + 1) for v in value]
    left, right = "{}" if isinstance(value, dict) else "[]"
    return left + "\n" + ",\n".join(pad + item for item in items) + "\n" + " " * depth + right


def update(root):
    readme = os.path.join(root, "README.md")
    with open(readme, encoding="utf-8") as file:
        text = render_readme(file.read())
    with open(readme, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
    with open(os.path.join(root, "examples", "sample_input.json"), "w", encoding="utf-8", newline="\n") as file:
        file.write(compact(sample_input(root)) + "\n")


def make_kit(root, folder):
    path = os.path.join(folder, "sengoku_player_kit.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in KIT_FILES:
            archive.write(os.path.join(root, name), "sengoku_player_kit/" + os.path.basename(name))
    return path
