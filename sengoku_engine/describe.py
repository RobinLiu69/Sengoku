"""把目錄資料轉成中文說明；README 的表格與回放頁的圖鑑共用，兩邊不會互相矛盾。"""
from __future__ import annotations

from .catalog import (ARMORS, EFFECTS, FORMATION_EFFECTS, FORMATIONS, GEARS, KINDS, STYLES, TERRAIN, UNITS, WEAPON_CLASSES,
                      WEAPONS, WEATHER)
from .model import explain
from .realm import (BONUSES, BUILDING_EFFECTS, BUILDINGS, CASTLES, DOCTRINES, LEADERS, MISSIONS, PACES, PACTS, PLOTS, ROUTES, SHIPS,
                    SIEGES, TECHS, TRAITS)

EMPTY = "—"
WORDS = dict(WEAPON_CLASSES, **KINDS, flank="迂迴", charge="突擊")


def effect_text(effects, limits=()):
    """兵種、武器、鎧甲、配件的效果。"""
    return "；".join([*limits, *(EFFECTS[key][1].format(v=value) for key, value in effects.items())]) or EMPTY


def bonus_text(effects, table=BONUSES):
    """國家加成或建築效果；{v} 有正負號的百分比、{p} 百分比、{n} 數值。"""
    return "；".join(table[key].format(v=f"{value:+.0%}" if isinstance(value, (int, float)) else value, p=f"{value:.1%}".replace(".0%", "%"),
                                      n=f"{value:+g}") for key, value in effects.items()) or EMPTY


def mods_text(mods):
    return "；".join(f"{WORDS[key]} ×{value}" for key, value in mods.items()) or EMPTY


def item_limits(item):
    limits = []
    if "only" in item:
        limits.append("限" + "、".join({"foot": "步行兵種", "mounted": "騎馬兵種"}[t] for t in item["only"]))
    if "classes" in item:
        limits.append("限" + "、".join(WEAPON_CLASSES[c] for c in item["classes"]))
    return limits


def needs_text(item):
    return explain(item["needs"]) if item.get("needs") else ""


def formation_text(key):
    return "；".join(FORMATION_EFFECTS[e].format(v=v) for e, v in FORMATIONS[key]["effects"].items())


def unlocks(tech):
    """研究這項技術後能使用的項目。"""
    names = [item["name"] for table in (UNITS, WEAPONS, ARMORS, GEARS, FORMATIONS) for item in table.values()
             if any(f"tech:{tech}" in need.split("+") for need in item["needs"])]
    return names + [item["name"] for table in (BUILDINGS, SHIPS) for item in table.values() if tech in item.get("needs", ())]


def tech_text(key):
    effects, gained = bonus_text(TECHS[key]["effects"]), unlocks(key)
    return "；".join(([effects] if effects != EMPTY else []) + ([f"可用 {'、'.join(gained)}"] if gained else []))


def doctrine_text(key):
    data = DOCTRINES[key]
    extra = [f"開局已研究{'、'.join(TECHS[t]['name'] for t in data['techs'])}"] if data.get("techs") else []
    extra += [f"開局擁有{SHIPS[s]['name']} {n} 艘" for s, n in data.get("ships", {}).items()]
    return "；".join([data["desc"], bonus_text(data["effects"]), *extra])


def ship_text(key):
    ship = SHIPS[key]
    return (f"載 {ship['crew']} 人，海戰傷害 ×{ship['attack']}、防禦 ×{ship['defense']}，速度 {ship['speed']:+d}"
            + ("，不怕火計" if ship.get("fireproof") else ""))


def castle_text(key):
    c = CASTLES[key]
    text = (f"收入 ×{c['income']}、農產 ×{c['farm']}、城防 ×{c['defense']}；建築 {c['slots']} 格；守城方少受 {c['wall']:.0%} 傷害；"
            f"強攻每日損失 {c['storm']:.1%}；存糧 {c['stores']} 天")
    return text + (f"；每日研究點 +{c['research']}" if c.get("research") else "") + (f"；每日民忠 +{c['loyalty']}" if c.get("loyalty") else "")


def terrain_text(key):
    t = TERRAIN[key]
    return f"{mods_text(t['mods'])}；圍攻效率 {'／'.join(f'{w:.0%}' for w in t['width'])}；掩蔽 {t['cover']:.0%}"


def weather_text(key):
    w = WEATHER[key]
    sea = f"；出海每日損失約 {w['sea']:.0%}" if w["sea"] else ""
    mods = f"{mods_text(w['mods'])}；" if w["mods"] else ""
    return f"{mods}行軍路程 ×{w['march']}；火計成功率 {w['fire']:.0%}{sea}"


def glossary():
    """回放頁的圖鑑：{種類: {id: [名稱, 說明]}}。"""
    def book(table, text):
        return {key: [item["name"], text(key)] for key, item in table.items()}

    def unit(key):
        u = UNITS[key]
        return (f"{KINDS[u['kind']]}。近戰 {u['melee']}、遠程 {u['ranged']}、防禦 {u['defense']}、士氣 {u['morale']}、速度 {u['speed']}"
                + ("" if not u["effects"] else f"。{effect_text(u['effects'])}"))

    def weapon(key):
        w = WEAPONS[key]
        return (f"{WEAPON_CLASSES[w['class']]}。攻擊 {w['attack']}、穿甲 {w['pierce']:.0%}"
                + (f"、每 {w['reload']} 回合一擊" if w["reload"] > 1 else "") + ("" if not w["effects"] else f"。{effect_text(w['effects'])}"))

    def armor(key):
        a = ARMORS[key]
        return f"{STYLES[a['style']]}甲。近戰防禦 {a['melee_def']}、遠程防禦 {a['ranged_def']}" + (
            "" if not a["effects"] else f"。{effect_text(a['effects'])}")

    def formation(key):
        beats = "、".join(FORMATIONS[f]["name"] for f in FORMATIONS[key]["beats"])
        return formation_text(key) + (f"；剋 {beats}" if beats else "")

    return {
        "unit": book(UNITS, unit), "weapon": book(WEAPONS, weapon), "armor": book(ARMORS, armor),
        "gear": book(GEARS, lambda k: effect_text(GEARS[k]["effects"])), "formation": book(FORMATIONS, formation),
        "weather": book(WEATHER, weather_text), "terrain": book(TERRAIN, terrain_text), "castle": book(CASTLES, castle_text),
        "trait": book(TRAITS, lambda k: TRAITS[k]["desc"]), "building": book(BUILDINGS, lambda k: bonus_text(BUILDINGS[k]["effects"], BUILDING_EFFECTS)),
        "tech": book(TECHS, tech_text), "doctrine": book(DOCTRINES, doctrine_text), "leader": book(LEADERS, lambda k: LEADERS[k]["desc"]),
        "ship": book(SHIPS, ship_text), "pace": book(PACES, lambda k: PACES[k]["desc"]), "siege": book(SIEGES, lambda k: SIEGES[k]["desc"]),
        "route": book(ROUTES, lambda k: ""), "pact": book(PACTS, lambda k: PACTS[k]["desc"]), "plot": book(PLOTS, lambda k: PLOTS[k]["desc"]),
        "mission": book(MISSIONS, lambda k: MISSIONS[k]["desc"]),
    }
