"""由道具目錄產生 README 數值表、範例輸入與玩家包，確保規則書與程式一致。"""
from __future__ import annotations

import json
import os
import re
import zipfile

from . import describe as say
from .catalog import (ARMORS, FORMATIONS, GEARS, KINDS, NIGHT, RULES, STAMINA, STYLES, TACTICS, TERRAIN, UNITS, VS_ARMOR,
                      WEAPON_CLASSES, WEAPONS, WEATHER)
from .intel import DISPATCHED
from .match import Match
from .orders import MAX_ORDERS
from .realm import (BRANCHES, BUILDING_EFFECTS, BUILDINGS, CASTLES, CLIMATES, DOCTRINES, GUISES, HARVESTS, HIRED, LEADERS, MISSIONS, PACES, PACTS,
                    PLOTS, REALM, ROUTES, SEASONS, SHIPS, SIEGES, TECHS, TRAITS)
from .sandbox import CALL_TIMEOUT, MAX_THINKING, PlayerProcess
from .sight import HIDING
from .worker import assemble
from .worldmap import CITIES_PER_FACTION, MAPS, REGIONS, load_map

KIT_FILES = ("README.md", "examples/my_strategy.py", "examples/sample_input.json")
EMPTY = say.EMPTY


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def simple(source, *columns, header):
    """常見的表格：id、名稱，再加上幾個由 id 算出來的欄位。"""
    return table(["id", "名稱", *header], [[f"`{k}`", item["name"], *(c(k) for c in columns)] for k, item in source.items()])


# ---------------------------------------------------------------- 編成
def units_table():
    def row(k):
        u = UNITS[k]
        return [f"`{k}`", u["name"], KINDS[u["kind"]], u["cost"], u["melee"], u["ranged"], u["defense"], u["morale"], u["speed"],
                u["siege"], u["max_weight"], " ".join(u["weapons"]), say.effect_text(u["effects"]), say.needs_text(u) or EMPTY]
    return table(["id", "名稱", "類型", "費用", "近戰", "遠程", "防禦", "士氣", "速度", "攻城", "鎧重上限", "可用武器類別", "特性",
                  "取得條件"], map(row, UNITS))


def weapons_table():
    def row(k):
        w = WEAPONS[k]
        return [f"`{k}`", w["name"], f"`{w['class']}`", w["cost"], w["attack"], f"{w['pierce']:.0%}", w["weight"],
                f"×{w['rear_power']}" if w["rear_power"] else "✗", f"×{w['vs_rear']}" if w["vs_rear"] else "✗", w["reload"],
                w["siege"], say.effect_text(w["effects"], say.item_limits(w)), say.needs_text(w) or EMPTY]
    return table(["id", "名稱", "類別", "費用", "攻擊", "穿甲", "重量", "後排出手", "打後排", "裝填", "攻城", "特性", "取得條件"],
                 map(row, WEAPONS))


def armors_table():
    def row(k):
        a = ARMORS[k]
        return [f"`{k}`", a["name"], STYLES[a["style"]], a["cost"], a["melee_def"], a["ranged_def"], a["weight"],
                say.effect_text(a["effects"]), say.needs_text(a) or EMPTY]
    return table(["id", "名稱", "形式", "費用", "近戰防禦", "遠程防禦", "重量", "特性", "取得條件"], map(row, ARMORS))


def gears_table():
    return table(["id", "名稱", "費用", "重量", "效果", "取得條件"],
                 [[f"`{k}`", g["name"], g["cost"], g["weight"], say.effect_text(g["effects"], say.item_limits(g)),
                   say.needs_text(g) or EMPTY] for k, g in GEARS.items()])


def vs_armor_table():
    return table(["武器類別", *(f"{name}甲" for name in STYLES.values())],
                 [[f"`{c}` {WEAPON_CLASSES[c]}", *(f"×{row[s]}" for s in STYLES)] for c, row in VS_ARMOR.items()])


def formations_table():
    return simple(FORMATIONS, say.formation_text, lambda k: "、".join(FORMATIONS[f]["name"] for f in FORMATIONS[k]["beats"]) or EMPTY,
                  lambda k: say.needs_text(FORMATIONS[k]) or EMPTY, header=["效果", "剋制", "取得條件"])


# ---------------------------------------------------------------- 天地
def terrain_table():
    return simple(TERRAIN, lambda k: say.mods_text(TERRAIN[k]["mods"]), lambda k: "／".join(f"{w:.0%}" for w in TERRAIN[k]["width"]),
                  lambda k: TERRAIN[k]["cover"], lambda k: f"×{TERRAIN[k]['fire']}",
                  lambda k: f"×{TERRAIN[k]['farm']}" if TERRAIN[k]["farm"] else EMPTY,
                  header=["攻擊方傷害", "圍攻效率", "掩蔽", "火計", "農產"])


def weather_table():
    return simple(WEATHER, lambda k: say.mods_text(WEATHER[k]["mods"]), lambda k: f"×{WEATHER[k]['march']}",
                  lambda k: f"{WEATHER[k]['fire']:.0%}", lambda k: f"約 {WEATHER[k]['sea']:.0%}" if WEATHER[k]["sea"] else EMPTY,
                  header=["攻擊方傷害", "行軍路程", "火計成功率", "海上每日損失"])


def seasons_table():
    def chances(k):
        rows, total = SEASONS[k]["weather"], sum(SEASONS[k]["weather"].values())
        return "、".join(f"{WEATHER[w]['name']} {v / total:.0%}" for w, v in rows.items())
    return simple(SEASONS, lambda k: f"×{SEASONS[k]['farm']}", lambda k: f"{SEASONS[k]['temp']}°C", chances,
                  header=["農產", "平均氣溫", "天候機率（冬季的雨與陰天依地方變成雪、大雪）"])


def climates_table():
    counts = {}
    for c in load_map("japan")["cities"].values():
        counts[c["region"]] = counts.get(c["region"], 0) + 1
    return simple(CLIMATES, lambda k: counts[k], lambda k: f"{CLIMATES[k]['temp']:+d}°C", lambda k: f"{CLIMATES[k]['snow']:.0%}",
                  lambda k: f"×{CLIMATES[k]['typhoon']}", header=["城數", "氣溫差", "冬季降雪", "暴風雨頻率"])


def routes_table():
    kinds = [r[3] for r in load_map("japan")["roads"]]
    return simple(ROUTES, lambda k: kinds.count(k), lambda k: f"`{ROUTES[k]['terrain']}` {TERRAIN[ROUTES[k]['terrain']]['name']}",
                  lambda k: "依船速" if k == "sea" else f"×{ROUTES[k]['march']}",
                  lambda k: "只有海難" if k == "sea" else f"{ROUTES[k]['weather']:.0%}",
                  header=["全圖條數", "交戰地形", "路程", "天候影響"])


def maps_table():
    rows = []
    for mid, data in MAPS.items():
        count = len(load_map(mid)["cities"])
        rows.append([data["name"], count, count // CITIES_PER_FACTION, "、".join(REGIONS[r] for r in data["regions"])])
    return table(["地圖", "城數", "最多國家", "範圍"], rows)


def cities_table():
    """每個地方一列，列出城池 id、名稱、城格與特產；其餘數值程式裡都拿得到。"""
    cities, rows = load_map("japan")["cities"], []
    for region, name in REGIONS.items():
        here = [f"`{cid}` {c['name']}（{CASTLES[c['castle']]['name']}{'' if c['trait'] == 'none' else '・' + TRAITS[c['trait']]['name']}）"
                for cid, c in cities.items() if c["region"] == region]
        rows.append([f"`{region}` {name}", "、".join(here)])
    return table(["地方", "城池（城格・特產）"], rows)


# ---------------------------------------------------------------- 城與國
def castles_table():
    counts = [c["castle"] for c in load_map("japan")["cities"].values()]

    def extra(k):
        words = {"research": "每日研究點", "loyalty": "每日民忠"}
        return "；".join(f"{word} +{CASTLES[k][key]}" for key, word in words.items() if key in CASTLES[k]) or EMPTY
    columns = [lambda k: counts.count(k), *(lambda k, key=key: f"×{CASTLES[k][key]}" for key in ("income", "farm", "defense")),
               lambda k: CASTLES[k]["slots"], lambda k: f"{CASTLES[k]['wall']:.0%}", lambda k: f"{CASTLES[k]['storm']:.1%}",
               lambda k: f"×{CASTLES[k]['cannon']}", lambda k: CASTLES[k]["stores"], extra]
    return simple(CASTLES, *columns, header=["全圖城數", "收入", "農產", "城防", "建築格", "守城減傷", "強攻每日損失", "砲攻城", "存糧（天）",
                                             "其他"])


def traits_table():
    counts = [c["trait"] for c in load_map("japan")["cities"].values()]
    return simple(TRAITS, lambda k: counts.count(k), lambda k: TRAITS[k]["desc"], header=["全圖城數", "效果"])


def buildings_table():
    def needs(k):
        b = BUILDINGS[k]
        return "、".join([f"研究「{TECHS[t]['name']}」" for t in b.get("needs", ())] + ["港口城"] * bool(b.get("port"))) or EMPTY
    return simple(BUILDINGS, lambda k: BUILDINGS[k]["cost"], lambda k: BUILDINGS[k]["days"],
                  lambda k: say.bonus_text(BUILDINGS[k]["effects"], BUILDING_EFFECTS), needs, header=["費用", "天數", "效果", "條件"])


def techs_table():
    return table(["分支", "id", "名稱", "研究點", "前置", "效果"],
                 [[BRANCHES[t["branch"]], f"`{k}`", t["name"], t["cost"], "、".join(f"`{n}`" for n in t["needs"]) or EMPTY,
                   say.tech_text(k)] for branch in BRANCHES for k, t in TECHS.items() if t["branch"] == branch])


def doctrines_table():
    return simple(DOCTRINES, say.doctrine_text, header=["效果"])


def leaders_table():
    return simple(LEADERS, lambda k: LEADERS[k]["valor"], lambda k: LEADERS[k]["desc"], header=["武藝", "效果（1 級）"])


def ships_table():
    def row(k):
        s = SHIPS[k]
        return [f"`{k}`", s["name"], s["cost"], s["crew"], f"{s['speed']:+d}", f"×{s['attack']}", f"×{s['defense']}",
                "、".join(f"研究「{TECHS[t]['name']}」" for t in s["needs"]) + ("；不怕火計" if s.get("fireproof") else "") or EMPTY]
    return table(["id", "名稱", "費用", "載員", "速度", "海戰傷害", "海戰防禦", "條件"], [
        *map(row, SHIPS), [EMPTY, HIRED["name"], f"每人每次 {REALM['hire']}", EMPTY, f"{HIRED['speed']:+d}", f"×{HIRED['attack']}",
                           f"×{HIRED['defense']}", "船不夠時自動雇用"]])


def modes_table():
    return table(["種類", "id", "名稱", "效果"], [
        [word, f"`{k}`", item["name"], item["desc"]] for word, source in (("行軍 `pace`", PACES), ("攻城 `siege`", SIEGES))
        for k, item in source.items()])


def diplomacy_table():
    rows = [["盟約 `pact`", f"`{k}`", p["name"], EMPTY, EMPTY, p["desc"]] for k, p in PACTS.items()]
    rows += [["調略 `plot`", f"`{k}`", p["name"], p["cost"], f"{p['chance']:.0%}", p["desc"]] for k, p in PLOTS.items()]
    return table(["種類", "id", "名稱", "費用", "基本成功率", "效果"], rows)


# ---------------------------------------------------------------- 數值與公式
def limits_table():
    r, home, loyal, trade = RULES, RULES["home"], REALM["loyalty"], REALM["trade"]
    days = r["season_days"]
    return table(["項目", "數值"], [
        ["開局", f"{r['start_gold']} 金、{r['start_rice']} 米（沒花完會保留）、居城一座"],
        ["曆法", f"一季 {days} 天，四季為一年，第 1 天是春季第 1 天。最多 {r['max_days']} 天"],
        ["兵力", f"**人數沒有上限**，只受資金、米與各城徵兵上限約束。小隊最少 {r['squad_min']} 人"],
        ["部隊數", f"最多 {r['command']['base']} ＋ {r['command']['city']} × 城數支（上限 {r['max_armies']}），每支最多 {r['max_squads']} 種不同的小隊（相同裝備與位置的小隊會自動合併）"],
        ["戰場容量", f"會戰每方最多 {r['field']['side']} 個小隊上場，三國以上混戰時合計 {r['field']['all']} 個（每方至少 {r['field']['least']} 個）。"
                     "由戰力最高的先上，其餘留在後方：打贏時無傷，打輸時跟著潰散，損失比例相同"],
        ["騷擾", f"城內敵軍合計不到 {r['harass']} 人時，不影響有主之城的收入、徵兵、建築與修復，不耽誤行軍，也圍不住任何城"],
        ["居城", f"基本收入至少 {home['income']}、農產 {home['farm']}、城防 {home['defense']}、每日徵兵上限 {home['recruit']}、建築 {home['slots']} 格"],
        ["軍餉", f"每日支付全軍原價（兵種與裝備）的 {r['upkeep']:.2%}。完全付不出時每日逃散 {r['desertion']:.0%} 兵力，欠一部分則按比例"],
        ["吃米", f"每名士兵每天 {r['ration']} 米。在我方或盟國城內吃國庫的米，並把隨身兵糧補滿；在外吃隨身兵糧（基本 {r['base_food']} 天）"],
        ["斷糧（兵糧 0）", f"每天損失 {r['starve_loss']:.0%} 兵力、{r['starve_morale']} 士氣"],
        ["買賣米", f"買 {trade['buy']} 金、賣 {trade['sell']} 金，每日合計上限 {trade['daily']} 米"],
        ["士氣恢復", f"我方城池過夜 +{r['rest_home']}，其他地方 +{r['rest_field']}"],
        ["練度", f"新兵 {r['training']['start']}，每場會戰 +{r['training']['battle']}（獲勝再 +{r['training']['victory']}；對手戰力不到我方的 {r['worthy']:.0%} 時依比例減少），"
                 f"上限 100；每 1 點讓造成的傷害 +{r['training']['effect']:.1%}、受到的傷害以同樣比例減少"],
        ["嚴寒", f"氣溫低於 {r['cold']['below']}°C 時，不在我方或盟國城內的部隊每天損失 {r['cold']['loss']:.1%} 兵力、{r['cold']['morale']} 士氣，且不恢復士氣"],
        ["酷暑", f"氣溫高於 {r['heat']['above']}°C 時，行軍的部隊不恢復士氣並損失 {r['heat']['morale']}；裝備重量 3 以上的小隊體力消耗 ×{r['heat']['stamina']}"],
        ["民忠", f"居城 {loyal['home']}、中立城 {loyal['neutral']}、剛攻下 {loyal['captured']}。低於 {loyal['goal']} 時每日 +{loyal['recover']}；"
                 f"收入與農產倍率為 {loyal['floor']:.0%}（民忠 0）到 100%（民忠 100）"],
        ["一揆", f"民忠低於 {loyal['revolt']} 時每日 {loyal['chance']:.0%} 機率發生：沒有我軍駐守就獨立成中立城，有駐軍則損失一些人並平定"],
        ["稅率", "；".join(f"`{k}` {t['name']}：收入與農產 ×{t['rate']}、每日民忠 {t['loyalty']:+g}" for k, t in REALM["tax"].items())],
        ["城防修復", f"城沒有被敵軍控制時，每天修復上限的 {REALM['repair']:.0%}；易主後剩上限的 {REALM['captured_defense']:.0%}"],
        ["研究", f"每國每天 {REALM['research']} 點，再加上學問所等加成"],
        ["大將", f"任命 {REALM['leader_cost']} 金，最多 {REALM['max_leaders']} 位，每支部隊一位；最高 {REALM['leader_level']['max']} 級，"
                 f"每升一級效果增加 {REALM['leader_level']['step']:.0%}；敗戰時有 {REALM['leader_death']:.0%} 機率陣亡"],
        ["每日指令", f"最多 {MAX_ORDERS} 個"],
    ])


def program_text():
    return (f"- 每次函式呼叫限時 {CALL_TIMEOUT:g} 秒，整場累計運算時間上限 {MAX_THINKING:.0f} 秒"
            f"（{RULES['max_days']} 天平均下來每天約 {MAX_THINKING / RULES['max_days'] * 1000:.0f} 毫秒）")


def evade_text():
    e = RULES["evade"]
    return (f"成功的部隊會有 {e['loss']:.0%} ×（敵軍最快速度 ÷ 該小隊速度）² 的人脫隊，並失去 {e['morale']} 士氣。\n\n"
            f"避戰成功率 = {e['base']} + {e['speed']} ×（我軍速度 − 敵軍最快速度）+ 隱密部隊 {e['stealth']}"
            f" + 霧天 {e['fog']}，限制在 {e['min']}~{e['max']} 之間，每支部隊分別判定。"
            "從前一天就被包圍的城裡避戰，成功率減半")


def diplomacy_text():
    r = REALM
    return "\n".join([
        f"- **締約**：兩國都對彼此提議同一種盟約就成立（提議有效 {r['envoy_days']} 天），期限取較短的一方，"
        f"範圍 {r['pact_days'][0]}~{r['pact_days'][1]} 天。每國最多 {r['max_pacts']['truce']} 個停戰、{r['max_pacts']['alliance']} 個同盟。",
        f"- **毀約**：片面毀約後盟約還會維持 {r['break_notice']} 天，而且自己所有城池民忠 -{r['break_loyalty']}、威信 {r['prestige']['break']}。",
        f"- **天下公敵**：擁有全國 {r['hegemon']:.0%} 以上城池的國家不能有任何盟約；只剩兩國時所有盟約失效。",
        "- **同盟結束**：不論到期、毀約或成為天下公敵，當時駐在對方城裡的部隊都算**已在城內**，見[城內與城外](#守軍強襲與落城)。停戰的部隊只駐在城外。",
        f"- **調略**：每天最多 {r['plots']} 次，目標城要在視野內，當天立即判定。目標城內有敵方忍者部隊時成功率 -20%，有我方忍者部隊時 +15%，有我方細作接應時 +{r['intel']['spy']['plot']:.0%}，"
        "再加上威信、技術、家風與外交僧的加成，扣掉奉行所的防備。得手時對方不知道是誰做的，見[虛實與偽報](#虛實與偽報)。`persuade` 勸降另有條件，見[威信與勸降](#威信與勸降)。",
    ])


def actions_table():
    t = TACTICS

    def row(do, name, needs, text):
        return [f"`{do}`", name, needs, STAMINA[do], text]
    return table(["do", "名稱", "使用條件", "體力", "效果"], [
        row("attack", "普通攻擊", EMPTY, "基準"),
        row("charge", "突擊", "近戰武器", f"傷害 ×{t['charge']}（每場會戰首次；之後 ×{t['recharge']}），額外打擊士氣 {t['charge_shock']}；"
            f"該回合受到傷害 ×{t['charge_taken']}"),
        row("guard", "堅守", EMPTY, f"受近戰傷害 ×{t['guard_melee_taken']}、受遠程傷害 ×{t['guard_ranged_taken']}，士氣 +{t['guard_morale']}；"
            f"仍會攻擊但傷害 ×{t['guard']}。持長柄或馬防柵者被突擊時，抵銷對方的突擊加成、立刻反擊（普通攻擊的 {t['counter']} 倍），"
            f"對方小隊若有 {t['stumble']:.0%} 以上的人撞上來，下回合陷入混亂。每人每回合只反擊一次；持弓、鐵砲、投擲、砲者反擊時視為持素槍，傷害再 ×{t['counter_ranged']}"),
        row("flank", "迂迴", "騎馬兵種、忍者", f"無視前後排，可打任何目標；傷害 ×{t['flank']}，額外打擊士氣 {t['flank_shock']}。"
            f"敵方前面有人堅守時，打後排的傷害最多再 ×{t['flank_blocked']}（堅守人數 × {RULES['screen']} 達到後排人數才有全額）；從後排繞出去的小隊之後留在側翼"),
        row("volley", "齊射", "遠程武器", f"傷害 ×{t['volley']}，額外打擊士氣 {t['volley_shock']}；下一回合要重新裝填"),
        row("skirmish", "游擊", "早馬、流鏑馬、蝦夷弓手", f"傷害 ×{t['skirmish']}，但受到傷害 ×{t['skirmish_taken']}"),
        row("feint", "佯退", "輕步兵、騎馬兵種、忍者", f"不攻擊，受到傷害 ×{t['feint_taken']}；用近戰追擊它的小隊若投入 {t['stumble']:.0%} 以上的人，下回合陷入混亂"),
        row("fire", "火計", "火矢、焙烙玉、棒火矢", f"傷害 ×{t['fire']}，並依天候、地形的火計成功率點燃目標：{t['burn_rounds']} 回合內每回合再損失 "
            f"{t['burn_loss']:.0%} 兵力與 {t['burn_morale']} 士氣。投入人數不到目標一半時，成功率按比例降低"),
        row("rally", "鼓舞", EMPTY, f"不攻擊，同部隊所有小隊恢復最多 {t['rally']} 士氣（占部隊四分之一以上人數才有全額）並解除混亂；受到傷害 ×{t['exposed_taken']}"),
        row("shift", "換排", EMPTY, f"換到 `row` 指定的位置（省略時前後排互換），不攻擊，受到傷害 ×{t['exposed_taken']}"),
        row("stand", "死守", f"最多我軍的 {t['stand_share']:.0%}", f"從此不會潰逃、也不能離開；下這個命令的回合傷害 ×{t['stand']}、受到傷害 ×{t['stand_taken']}，"
            f"當殿軍時一人抵 {t['stand_cover']} 人。會戰打輸時損失 {t['stand_doom']:.0%}"),
        row("retreat", "撤退", "不是背水之陣", f"回合結束時脫離會戰，不攻擊，受到傷害 ×{t['retreat_taken']}，自己失去 {t['retreat_morale']} 士氣；"
            f"還留在場上的友軍也會動搖（{t['retreat_shock']} × 撤退人數 ÷ 開戰人數）。會戰打輸時還要被追擊，見[追擊與殿軍](#追擊與殿軍)"),
    ])


def formula_text():
    r, t = RULES, TACTICS
    return f"""```text
殺傷人數 = 攻擊方人數 × {t['kill_rate']} × 攻擊 ÷ 防禦 × 各種倍率 × 亂數（0.9~1.1）

攻擊 = 兵種近戰（或遠程）+ 武器攻擊      ← 弓、鐵砲、投擲、砲用「遠程」，其餘用「近戰」
防禦 = 兵種防禦 + 鎧甲近戰（或遠程）防禦 ×（1 − 武器穿甲）
```

- **倍率**：動作、位置、兵種／武器／配件特性、武器對鎧甲形式、陣形與陣形相剋、大將、技術與家風、練度、體力、天候、地形全部相乘。
- **守城**：在自己的城作戰，受到傷害再減少（城防全滿時依城格，見[城格](#城格與特產)；依目前城防比例計算）。
- **築陣**：完成的陣地讓受到的傷害 ×{1 - r['works']['shield']:g}、圍攻效率 ×{1 - r['works']['gap']:g}，見[築陣、坑道與水攻](#築陣坑道與水攻)。
- **夜戰**：{say.mods_text(NIGHT)}，見[夜襲](#夜襲)。
- **以逸待勞**：當天沒有移動的部隊，受到傷害 ×{r['dug_in']}（海戰不適用）。
- **圍攻**：攻擊者達到目標人數的第 1、2、3 倍時效率遞減，再多就擠不進去，會自動轉攻其他目標。效率由地形決定：平原最寬，山道最窄。
- **掩護**：前排人數 × {r['screen']} 少於後排人數時，前排擋不住，後排視同前排。前排加側翼人數 × {r['screen']} 少於預備隊人數時，預備隊也打得到，而且不能休息。敵方前排加側翼的人數超過我方前排加側翼的 {r['overrun']} 倍時，敵軍會越過前面的人，後排與預備隊都失去掩護。
- **包抄**：我方側翼人數 × {r['wing_screen']} 少於敵方側翼時，敵方側翼可以直接攻擊我方後排，傷害 ×{t['envelop']}。
- **中央空虛**：側翼人數超過前排 × {r['centre']} 時，全軍受到傷害 ×{t['hollow_taken']}。
- **以寡擊眾**：開戰時戰力不到敵方的 {t['cornered']:.0%}，背水之陣與傾奇者的傷害才會提高。
- **體力**：每支小隊從 100 開始，依動作消耗，裝備越重消耗越多。體力越低傷害越低，歸零時剩 {t['tired']:.0%}。預備隊每回合恢復 {t['reserve_rest']}。
- **混亂**：造成傷害 ×{t['disorder_dealt']}、受到傷害 ×{t['disorder_taken']}，持續一回合。
- **奇襲**：埋伏的一方主動攻擊時，被奇襲者開戰先失去 {t['surprise_morale']} 士氣，第 1 回合受到傷害 ×{t['surprise_taken']}。奇襲方人數達對方的 {r['aura_share']:.0%} 才有全額，不足按比例減少，夜襲也一樣。
- **敵情不明**：對方看得清我方、我方卻看不清對方時（見[遇敵](#視野與詳細程度)），前 {t['blind_rounds']} 回合受到傷害 ×{t['blind_taken']}。
- **士氣**：損失 = {t['morale_rate']} × 該回合傷亡 ÷ 會戰開始時人數，再加上突擊、迂迴、鐵砲等額外打擊（攻擊者達到目標人數的 {t['shock_size']} 倍才有全額）。
- **潰逃**：士氣歸零即潰逃，退出該場會戰，並打擊友軍士氣：損失 {t['rout_shock']} × 潰逃人數 ÷ 我軍開戰人數。
- **戰後**：戰場上的傷亡有一部分會歸隊——勝方 {r['wounded_return']['win']:.0%}、未分勝負 {r['wounded_return']['draw']:.0%}、敗方只有 {r['wounded_return']['lose']:.0%}（來不及帶走傷兵）；金創醫術、名醫等再加成。
- **「全部隊」效果**（陣太鼓、旗本、兵糧袋、小荷駄）：不疊加，攜帶者達到全部隊 {r['aura_share']:.0%} 才有全額，不足按比例減少。

所有規則只看人數**比例**：一萬人對一萬人，和一百人對一百人的過程相同。"""


def pursuit_text():
    r, t, g = RULES, TACTICS, RULES["baggage"]
    grounds = "、".join(f"{x['name']} ×{x['pursuit']}" for x in TERRAIN.values())
    skies = "、".join(f"{x['name']} ×{x['pursuit']}" for x in WEATHER.values() if x["pursuit"] != 1)
    return f"""```text
追擊強度 = 勝方剩餘人數 ÷ 敗方剩餘人數 ×（勝方速度 ÷ 這支小隊的速度）² ×（0.5 + 0.5 × 勝方體力）      ← 最高 {t['pursuit_max']}
追擊損失 = 基本比例 × 追擊強度 × 地形 × 天候 × 其他                                                ← 最高 {t['pursuit_cap']:.0%}

基本比例：潰逃的小隊 {t['pursuit_routed']:.0%}，奉命撤退的小隊 {t['pursuit_withdrawn']:.0%}
```

- **地形與天候**：{grounds}；{skies}。
- **退路**：勝方有側翼在場時最多 ×{t['pursuit_wing']}（占勝方 {r['aura_share']:.0%} 才有全額）；從前一天就被包圍的城裡敗走 ×{r['trapped']}；背水之陣 ×2；夜戰 ×{r['night']['pursuit']}。技術「繰引」與殿將再減少，野伏追擊時一人抵兩人。
- **殿軍**：先離開的小隊，之後每回合只要還有友軍在場上撐著，追擊損失就再 ×{t['pursuit_head']}（殿軍人數達敵軍的 {t['rearguard']:.0%} 才有全額）。主力離開後，剩下的殿軍撐到最後一回合也會跟著撤走，仍算敗北。
- **捨奸**：下令 `stand` 死守的小隊不會潰逃，掩護效果是一般殿軍的 {t['stand_cover']} 倍，但打輸時幾乎全滅。
- **輜重**：敗軍丟下隨身兵糧的 {g['lost']:.0%}，勝方每支部隊因此多 {g['seized']} 天兵糧（對手太弱時較少）。
- **士氣**：潰逃的小隊戰後只剩一成多士氣（最低 {t['rout_morale']:.0%}），之後照一般的士氣恢復。

會戰中的 `state["retreat_loss"]` 是「現在全軍撤退，追擊會損失多少比例」的估計，不含殿軍的掩護。"""


def siege_text():
    r, g = RULES, RULES["garrison"]
    full = [f"{c['name']} {g['ratio'] * (1 - c['wall']):.0%}" for c in CASTLES.values()]
    return f"""- **會戰占去的時間**：打過會戰的部隊當天只剩一部分時間能攻城。占去的比例 = 回合數 ÷ {r['battle_rounds']} × min(1, 2 × 敵方戰力 ÷ 我方戰力)。
- **守軍**：城主與盟國在城內的部隊會讓攻城變慢。攻城力 ×（1 − 守軍戰力 ÷ 攻方戰力 ÷ {g['ratio']} ÷（1 − 城牆））；也就是守軍戰力達到攻方的這個比例就完全攻不動（城防全滿時）：{"、".join(full)}。攻城方另外每天最多損失 {g['shoot']:.1%} 的人（守軍的射擊）。
- **落城**：城防歸零時還在城內的守軍損失 {g['fallen']:.0%}、士氣大降，突圍往鄰城敗走。
- **強襲**：`engage()` 選 `attack` 攻打在城內 `hold` 的守軍，就是直接打進城。守軍少受傷害，而且城門與缺口擠不進太多人（第 2、3 倍人力的效率再 ×（1 − {r['breach']} × 城牆））。大約需要的戰力：平城 1.4 倍、平山城 1.7 倍、山城與要塞 2～3 倍。城防越低，城牆的效果越小。
- **籠城與出城**：守方選 `hold` 是籠城，有城牆保護；選 `attack` 是出城野戰，**沒有城牆保護**。
- **城內與城外**：[同盟結束](#外交與調略)時駐在對方城裡的部隊**已在城內**，會戰與攻城都不受城牆阻擋，水堀與櫓也沒有作用，強攻時只會被守軍所傷。離開那座城、或城易主就失去資格；和城外的部隊混編時，效果依城內的人所占的比例（部隊的 `inside`）計算。其他部隊不論停戰多久、在城下待了幾天，都算在城外，照一般規則攻城。"""


def snow_text():
    s, w = RULES["snow"], RULES["swell"]

    def rises(rule):
        return "、".join(f"{WEATHER[k]['name']} +{v:g}" for k, v in rule.items())
    return f"""- **積雪**：各地方累積，{rises(s['fall'])}，最深 {s['max']}；沒下雪的日子依氣溫融化，越暖越快。每 1 層讓行軍再慢 {s['slow']:.0%}（乘上道路的「天候影響」），深雪中的山道幾乎走不動，街道影響較小。
- **增水**：{rises(w['rise'])}，最高 {w['max']}，其他日子每天退 {w['fall']:g}。只影響 `river` 渡河道，每 1 級再慢 {w['slow']:.0%}。

目前的深度在 `state["snow"]` 與 `state["swell"]`（`{{地方 id: 值}}`）。"""


def prestige_text():
    p, b = REALM["prestige"], REALM["prestige"]["win"]
    c = PLOTS["persuade"]
    return f"""威信（0~100，開局 {p['start']}）是天下人怎麼看你，每國的威信都公開。

- **增減**：會戰獲勝最多 +{b}（以寡擊眾再多一半；小規模的勝仗按比例減少）、戰敗最多 {p['lose']}、避戰最多 {p['evade']}；攻下敵城 +{p['take']}、失城 {p['fallen']}、失去居城 {p['home']}；毀約 {p['break']}；城池被勸降 {p['turned']}。
- **上洛**：領有特產為 `capital` 的城（京都）時，每天 +{p['capital']}。
- **回歸**：每天往基準值（{p['start']}，名門較高）靠近 {p['drift']}。功績要持續累積，汙名也會慢慢被淡忘。
- **影響**：與 50 每差 10 點，每日民忠 ±{p['loyalty'] * 10:g}、全軍士氣上限 ±{p['morale'] * 10:g}、調略成功率 ±{p['plot'] * 10:.0%}、勸降成功率 ±{p['persuade'] * 10:.0%}。

**勸降**（調略 `persuade`，{c['cost']} 金）不流血就取得城池，城防與建築都保留。對象是與我方城池相鄰、沒有被第三國包圍（{RULES['harass']} 人以上）的城。他國的城要民忠低於 {c['loyalty']}、沒有駐軍、而且不是居城才可能答應，不符合時費用照扣。

```text
成功率 = {c['chance']} + 威信（見上，他國的城再扣掉對方威信的影響）+ 我軍兵臨城下（城內有 {RULES['harass']} 人以上）{c['siege']} + 城內存糧耗盡 {c['hungry']}
         +（{c['loyalty']} − 民忠）× 0.01（他國的城）+ 技術、家風、外交僧 − 奉行所的防備
```"""


def blockade_text():
    b = REALM["blockade"]
    return (f"**海上封鎖**：行軍方式設成 `patrol` 的部隊走上海路後，會在航路中途下錨，封鎖兩端的敵國港口：收入最多 -{b['cut']:.0%}，"
            f"封鎖方每天抽得該城基本收入最多 {b['toll']:.0%} 的帆別錢。{b['scale']} 人以上才有全額，而且要**全隊都搭自己的船**（雇船不肯打仗）。"
            "巡航中一樣會消耗兵糧、遇上海難與敵方船隊。改回 `normal` 就繼續原本的航程。")


def works_text():
    w, f, m = RULES["works"], REALM["flood"], REALM["mine"]
    return f"""- **築陣**（`pace: "fortify"`）：在原地挖壕立柵，每天完成 {w['daily']:.0%}（土木普請與黑鍬眾加快），部隊的 `works` 是完成的比例，有新的人加入時依人數平均。完成時受到傷害 -{w['shield']:.0%}，敵人第 2、3 倍人力的圍攻效率 -{w['gap']:.0%}。移動就作廢；主動 `attack` 時得不到陣地的保護；在自己的城裡已經有城牆，不再加成。
- **坑道**（攻城方式 `mine`，要研究攻城術）：只有黑鍬眾出力，攻城力 ×{m['power']}，守軍最多擋下一半；每天最多挖垮城防上限的 {m['most']:.0%}，坍方損失 {m['collapse']:.0%} 的黑鍬眾。守方有黑鍬眾就會對挖，一人抵銷一人。水城與濕地不能挖。
- **水攻**（攻城方式 `flood`，要研究土木普請）：只能用在水城，或地形為 `river`、`marsh` 的城；結冰（0°C 以下）時停工。每國每天花 {f['cost']} 金，堤防（城的 `dam`）每天的進度 = 人力 ÷ {f['scale']} ÷（城防上限 + {f['base']}），黑鍬眾一人抵三人、農兵抵兩人，雨天 ×{f['rain']}，每天最多 {f['most']:.0%}；沒人維持就逐漸崩壞。
  - 完成那天：守軍淹死 {f['drown']:.0%}、存糧泡爛 {f['spoil']:.0%}。
  - 之後每天：城防 -{f['defense']:.0%}、存糧多減 {f['stores']} 天、守軍士氣 -{f['morale']}、補給斷絕；城內的部隊**出不了城、不能主動出擊也不能避戰**（只有水軍眾組成的部隊能乘船進出），當天趕到的援軍要自己打。
- **支城**：建築「支城」的地侍會替你守城，效果相當於少量守軍。"""


def night_text():
    n = RULES["night"]
    return f"""`engage()` 回傳 `"night"` 就是夜襲：和 `attack` 一樣開戰，但有成敗之分。

```text
成功率 = {n['base']} + 全隊隱密 {n['stealth']} + 霧天 {n['fog']} + 夜討名手 0.15 + 忍術、諜報的加成 + 城內有我方細作策反 {MISSIONS['gate']['effects']['night']}
         − 對方有智將 {n['cunning']} − 對方已築陣 {n['works']} − 守方城內有櫓或奉行所 {n['watch']} − 敵情不明 {n['blind']}      （限制在 {n['min']}~{n['max']}）
```

- **得手**：對方遭到奇襲（開戰先失去士氣、第 1 回合受傷加重）；攻城時城牆的保護只剩 {n['wall']:.0%}。
- **被識破**：反過來是自己中伏，遭到奇襲。
- 不論成敗都是夜戰：{say.mods_text(NIGHT)}，追擊損失 ×{n['pursuit']}。海上沒有夜襲。

`state["night_chance"]` 是對每個國家的成功率，看不出來的事（例如遠望時對方有沒有智將）不會算進去。"""


def duel_text():
    d = RULES["duel"]
    return f"""有大將的部隊可以向敵方大將叫陣。在 `battle()` 的回傳加上 `"duel"`：

```python
return {{"duel": "F4-2"}}                 # 由我方最勇武的大將，向敵方部隊 F4-2 的大將叫陣
return {{"duel": {{"F1-1": "F4-2"}}}}       # 指定由哪支部隊的大將出馬
```

- **應戰**：對方這回合也下了 `duel`、或武藝比我方高時一定應戰；否則只有 {d['accept']:.0%} 機率應戰。**怯戰**的部隊士氣 -{d['refuse']}。
- **勝負**：比較武藝 `valor`（依大將種類，每升一級 +1），雙方差距再加上 ±{d['luck']} 的運氣。
- **結果**：勝方部隊士氣 +{d['win']}、敗方部隊 -{d['lose']}；敗者有 {d['death']:.0%} 機率當場討死。勝者得到 {d['exp']} 經驗。
- **份量**：上面的士氣增減都是整支部隊的；對方部隊的人數比自己少時，依人數比例減少。
- 每位大將每場會戰只有一次。`my_leaders`、`enemy_leaders` 列出還在場的大將：`army`、`faction`、`kind`、`name`、`level`、`valor`、`dueled`（本場是否已經單挑過）。"""


def sight_text():
    i = REALM["intel"]
    return f"""- 看得到我方城池與鄰城，以及我軍所在城池與鄰城；在路上的部隊只看得到道路兩端的城。烽火台與斥候各讓視野多 1 城；部隊所在地起霧時少 1 城。同盟國共享視野，盟友的部隊與城池一律看得清楚。
- **斥候**：部隊裡有 {i['scouts']} 人以上的早馬或忍者就算帶了斥候，除了看得更遠，鄰城與相連道路上的敵軍也能**偵知**。
- 道路上的他國部隊，只要道路任一端在視野內就看得到。
- **守在城裡的部隊看不見**：躲在自己（或盟國）城牆後的守軍，從遠處連有沒有人都看不出來，**不會**出現在 `enemy_armies` 裡，那座城的 `garrison`（有沒有守軍）則是 `None`，意思是**不知道**，不是沒有。要有斥候在鄰城、細作在城內，或我軍已經到了那座城，才看得到守軍，`garrison` 也才會是 `True` 或 `False`。走在路上的部隊看得見。
- 全隊都是忍者的部隊、以及在掩蔽 {HIDING} 以上的地方**埋伏**且當天沒移動的部隊，遠處看不見；在城內時只有城主、同城的國家與城內的細作看得見。海上無處可躲。

看得到不代表看得清楚。每支他國部隊都附上 `detail`：

| `detail` | 程度 | 什麼時候 | 知道什麼 |
|---|---|---|---|
| 1 | 遠望 | 在視野內，守在自家城裡的除外 | 哪一國、在哪裡、速度、是否築陣，以及**估計**的人數（誤差約 ±{i['blur']:.0%}，受[虛實](#虛實與偽報)影響）與戰力（一律以每人 {i['typical']} 估計，看不出是精兵還是農兵）。其他欄位是 `None`，`squads` 是空的 |
| 2 | 偵知 | 在我方城內、與我軍同城，或在斥候的範圍內 | 再加上確切人數與戰力、陣形、大將、行軍與攻城方式，每支小隊的兵種與裝備 |
| 3 | 內情 | 城內有我方細作、或同城的我軍全隊都是忍者；盟友的部隊 | 再加上士氣、練度、兵糧與**目的地** |

城池也分成兩半：**城外**看得到的（歸屬、城防、水攻堤防）只要在視野內就會更新；**城內**的情況（徵兵、民忠、收入、農產、存糧、建築）要有細作或全隊忍者的部隊在城內才會更新，我方與盟友的城則一直都知道。
沒有新消息時，`cities` 停在**上次所知**的樣子：`seen` 是城外情況的日期，`probed` 是城內情況的日期。你不知道的城可能早就換了主人。
**開局只知道自己的城**：地圖上的資料（位置、地形、城格、特產、港口、道路）人人都有，但別的城是誰的、城防多少、城內如何，都要看到或探到才知道；在那之前這些欄位（從 `owner` 到 `project`）與 `seen`、`probed` 都是 `None`，計算前要先判斷。

**遇敵**：兩軍碰頭時，前線大將在 `engage()` 看到的敵軍也有 `detail`，`powers`、`enemy_power` 與 `night_chance` 都以他看到的為準：

- **內情（3）**：我軍斥候沒有被驅離，或城內有我方細作接應。斥候人數不到對方斥候的 {i['screen']:.0%} 就會被驅離，等於沒有斥候。
- **偵知（2）**：在我方或盟國的城，或我軍當天沒有移動。
- **遠望（1）**：其餘情況，也就是行軍途中突然撞上。人數與戰力只是估計，虛實也會影響。這時如果對方看得清我方，開戰後就是[敵情不明](#傷害與士氣)的一方。
- **識破埋伏**：看得到內情的一方，有 {i['spot']:.0%} 機率發現埋伏的敵軍，不會遭到奇襲；全隊都是忍者的部隊除外。

**探明**：{i['fresh']} 天內知道過城內情況（`day - probed` 不超過 {i['fresh']}）的城才算探明。沒有探明的他國城池，我方攻城力 -{i['unknown']['siege']:.0%}、調略成功率 -{i['unknown']['plot']:.0%}；中立城不受影響。"""


def courier_text():
    i, beacon = REALM["intel"], BUILDINGS["beacon"]["name"]
    return f"""你坐鎮在居城（`me["home"]`），前線的報告與你的軍令都要靠使番傳遞。使番一天跑 {i['courier']} 路程，**離居城每滿一天的路程，報告就晚一天到、軍令也晚一天生效**，最多 {i['max_delay']} 天。每座城的 `delay` 就是到那裡的天數；居城附近是 0，當天往返。

- **報告**：`cities`、`my_armies`、`enemy_armies` 與 `events` 都是使番送來的，內容是出發那天早上的樣子，日期寫在 `seen`（事件是 `day`）。遠方的部隊可能已經走到別處，甚至已經覆沒。
- **軍令**：{'、'.join(f'`{k}`' for k in DISPATCHED)} 這些對部隊下的指令，等使番到了才執行，路上的寫在 `me["couriers"]`。之後下的同類軍令如果先到，舊的就作廢。送達時情勢已變而無法執行，會收到 `undelivered` 事件，不算錯誤。
- **當天就生效的**：對城池與國政的指令（組建新軍、建築、造船、研究、稅率、買賣、外交、調略、細作），由各地奉行照預定的方針處理。`engage()` 與 `battle()` 是前線大將當場的判斷，不必等使番。
- **加快**：研究傳馬制 +{TECHS['denma']['effects']['courier']:.0%}；有{beacon}的我方城池早 1 天。
- **音訊斷絕**：我方的城被切斷補給後，除非城內有全隊忍者的部隊，否則往來都要 {i['max_delay']} 天，這些城列在 `me["silent"]`。居城被包圍時，所有訊息再晚 {i['siege']} 天。
- **截獲**：移動的軍令每經過一座敵國的城，有 {i['intercept']:.0%} 機率被截獲（最多 {i['intercept_max']:.0%}）。對方會收到 `intercept` 事件（`source` 是 `courier`），得知是哪支部隊、多少人、要去哪裡；你不會知道，只會發現軍令晚了一天。
- **外交**：提議與遣使也要等使者走完兩國居城之間的路，金米同樣到了才入帳。

**居城可以遷移**：`{{"type": "home", "city": "kiyosu"}}`，{i['move']['cost']} 金，要是民忠 {i['move']['loyalty']} 以上的我方城池，{i['move']['days']} 天內只能遷一次，走到新居城（至少一天）之後才生效。居城失守時會自動退往最近的我方城池，並損失威信；失去最後一座城的同一天又攻下別的城，就改以那座城為居城。"""


def spy_text():
    s, watch = REALM["intel"]["spy"], MISSIONS["guard"]["effects"]["watch"]
    words = {"siege": "攻城力 +{:.0%}", "night": "夜襲守軍的成功率 +{:.0%}", "gate": "攻城會戰時城牆的保護 -{:.0%}", "calm": "攻下後民忠多 {:g}",
             "leak": "每道軍令探得的機率 {:.0%}", "stores": "存糧每天 -{:g} 天", "defense": "城防每天 -{:.0%}", "delay": "工程每天有 {:.0%} 機率延誤一天",
             "loyalty": "民忠每天 -{:g}", "morale": "守軍士氣每天 -{:g}", "watch": "警戒 +{:g}"}
    rows = table(["`act`", "名稱", "費用", "風險", "作用", "效果"], [
        [f"`{k}`", m["name"], m["cost"], f"×{m['risk']:g}" if m["risk"] else "—", m["desc"],
         "、".join(words[e].format(v) for e, v in m["effects"].items()) or "—"] for k, m in MISSIONS.items()])
    return f"""`{{"type": "spy", "city": "kofu", "act": "gate"}}` 派細作去一座城執行任務。同時最多 {s['limit']} 人（每有 {s['per']} 座城 +1、忍術 +{TECHS['ninjutsu']['effects']['spies']}、家風「諜報」 +{DOCTRINES['shadow']['effects']['spies']}），從最近的我方城池出發，一天走 {s['speed']} 路程。除了目付，都只能派去不屬於自己的城。

{rows}

- **看得一清二楚**：除了目付，細作在城內時每天都看得到城內情況與城裡的所有部隊（`detail` 3），報告由使番送回。在他國的**居城**，還能知道該國的金、米、總兵力與技術（`factions` 裡的 `gold`、`rice`、`soldiers`、`techs`，日期是 `spied`）。
- **經營**：任務效果隨日子增強，滿 {s['roots']} 天時加倍（從 `since` 算起）。對這座城的調略成功率另外 +{s['plot']:.0%}，同樣會加倍。
- **換任務**：對已經在城內的細作再下一次 `spy`，付新任務的費用就能改做別的，但要重新經營。
- **召回**：`"act": "recall"` 召回細作，空出名額。
- **被捕**：潛入他國城池的成功率 = {s['chance']} + 調略加成 − 警戒；在城內每天有（{s['risk']:.1%} + 警戒 × {s['alert']}）× 任務風險的機率被發現。警戒 = 奉行所 {BUILDINGS['office']['effects']['guard']} + 城內有該國忍者部隊 {s['ninja']} + 忍術、諜報各 {TECHS['ninjutsu']['effects']['watch']} + 目付 {watch}（經營後加倍）。去中立城不會失手。捕獲細作的一方會問出派遣國的國情，寫進 `factions`。
- **痕跡**：破壞與離間每天有 {s['trace']:.0%} 機率讓城主察覺有人搞鬼（`trace` 事件），但不知道是誰。
- **反間**：被捕的細作有 {s['turn']:.0%}（再加忍術、諜報的加成）機率被收買。派出者**不會收到任何通知**，只會繼續收到假報告：部隊人數、存糧與民忠都變成實際的 {s['lie'][0]:g} 倍或 {s['lie'][1]:g} 倍，探得的軍令去向是假的，遇敵時前線大將看到的敵軍也是假的，任務效果全部**反過來變成扣減**（破壞與離間則是不動手）。把他召回來時才會查明；收買他的一方丟了那座城，他就恢復原樣。
- **操控反間**：你收買來的細作列在 `me["turned"]`。`{{"type": "feed", "city": "gifu", "from": "F2", "as": "small", "to": "kofu"}}` 決定他送回什麼：`as` 是把人數誇大（`large`）還是縮小（`small`），`to` 是我方部隊的假去向；省略的維持原樣（一開始都是隨機的）。"""


def deceit_text():
    i, forge = REALM["intel"], PLOTS["forge"]
    rows = table(["`as`", "名稱", "作法", "遠望的人數", "行軍速度"], [
        [f"`{k}`", g["name"], g["desc"], f"×{g['seems']:g}", f"×{g['speed']:g}"] for k, g in GUISES.items()])
    return f"""**虛實**：`{{"type": "guise", "army": "F1-1", "as": "large"}}` 改變敵人從遠處估計你的人數，會記住。對方[看得清楚](#視野與詳細程度)（`detail` 2 以上）時就看得出來。

{rows}

**偽報**（調略 `forge`，{forge['cost']} 金，基本成功率 {forge['chance']:.0%}）：讓目標城的城主以為有大軍正在逼近。得手後，他的 `enemy_armies` 會多出一支並不存在的部隊（`detail` 是 1），持續 {i['forge']['days']} 天。

```python
{{"type": "plot", "city": "kofu", "act": "forge", "men": 2500, "as": "F3"}}
```

`men` 是虛報的人數（{i['forge']['men'][0]}~{i['forge']['men'][1]}），`as` 嫁禍給另一國，省略則是自己。對方在那附近有斥候或細作時會立刻識破，並知道是誰造的謠（`exposed` 事件）。

**假軍令**：`{{"type": "decoy", "army": "F1-1", "to": "kofu"}}`，{i['decoy']} 金。部隊不會動，但這道軍令和真的一樣可能被截獲或被細作探得，對方分不出真假。

**匿名**：其他調略得手時，受害者只知道出了事（事件的 `faction` 是 `None`）；失手才會被查出是誰做的。"""


def harvest_text():
    total = sum(h["weight"] for h in HARVESTS.values())
    return "每年秋季第一天，各地方分別決定收成：" + "、".join(
        f"`{k}` {h['name']}（{h['weight'] / total:.0%}，農產 ×{h['farm']}）" for k, h in HARVESTS.items()) + "，影響到冬季開始為止。"


TABLES = {
    "limits": limits_table, "maps": maps_table, "program": program_text, "evade": evade_text, "actions": actions_table,
    "formula": formula_text, "pursuit": pursuit_text, "besiege": siege_text, "units": units_table, "weapons": weapons_table, "armors": armors_table, "gears": gears_table,
    "vs_armor": vs_armor_table, "formations": formations_table, "terrain": terrain_table, "weather": weather_table,
    "seasons": seasons_table, "climates": climates_table, "harvest": harvest_text, "routes": routes_table, "cities": cities_table,
    "castles": castles_table, "traits": traits_table, "buildings": buildings_table, "techs": techs_table,
    "doctrines": doctrines_table, "leaders": leaders_table, "ships": ships_table, "modes": modes_table,
    "diplomacy": diplomacy_table, "pacts": diplomacy_text, "snow": snow_text, "prestige": prestige_text, "blockade": blockade_text,
    "works": works_text, "night": night_text, "duel": duel_text,
    "sight": sight_text, "courier": courier_text, "spy": spy_text, "deceit": deceit_text,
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


TYPICAL = {         # 每個函式的範例輸入要符合的條件，讓各種欄位都有內容可看
    "build": lambda s: True,
    "command": lambda s: s["enemy_armies"] and any(a["road"] for a in s["my_armies"])
    and any(a["city"] for a in s["my_armies"]) and any("winners" in e and e["mine"] for e in s["events"]),
    "engage": lambda s: s["defending"],
    "battle": lambda s: s["round"] == 2 and len(s["my_squads"]) > 1,
}


def sample_input(root):
    """在練習地圖跑真實對局，為每個函式各挑一筆有代表性的輸入；這一場挑不齊就換下一個種子。"""
    paths = [os.path.join(root, "examples", "my_strategy.py"), *(os.path.join(root, "bots", name) for name in ("oda.py", "takeda.py", "hojo.py"))]
    for seed in range(1, 30):
        players = [PlayerProcess(path, i) for i, path in enumerate(paths)]
        try:
            recorder = Recorder(players[0])
            Match([recorder, *players[1:]], seed, "chubu", max_days=100).play()
        finally:
            for player in players:
                player.close()
        found = {fn: next((s for f, s in recorder.inputs if f == fn and good(s)), None) for fn, good in TYPICAL.items()}
        if all(found.values()):
            return found
    raise RuntimeError("找不到合適的範例輸入")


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
    sample = compact(sample_input(root)) + "\n"
    with open(readme, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
    with open(os.path.join(root, "examples", "sample_input.json"), "w", encoding="utf-8", newline="\n") as file:
        file.write(sample)


def make_kit(root, folder):
    path = os.path.join(folder, "sengoku_player_kit.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in KIT_FILES:
            archive.write(os.path.join(root, name), "sengoku_player_kit/" + os.path.basename(name))
    return path
