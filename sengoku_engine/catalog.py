"""道具目錄：兵種、武器、鎧甲、配件、陣形、天候、地形。

要擴充道具，只需在下面的表格加一筆資料，再執行 `python sengoku.py docs`,
README 的數值表就會自動更新。效果(effects)可用的鍵都列在 EFFECTS;
只有要發明「全新種類」的效果時才需要修改 battle.py / match.py。
"""

# ---------------------------------------------------------------- 全域規則數值
RULES = {
    "max_days": 3000,          # 天數上限；通常遠在此之前就會有人統一天下
    "start_gold": 10000,       # 開局資金（未花完會保留）
    "home": {"income": 120, "defense": 600, "recruit": 300},  # 居城的最低收入、城防、每日徵兵上限
    "max_armies": 40,          # 每國部隊數上限（為了模擬速度，人數本身沒有上限）
    "max_squads": 12,          # 每支部隊的小隊數上限（同上）
    "squad_min": 10,           # 建立小隊的最少人數
    "battle_rounds": 8,        # 每場會戰的回合數上限
    "crowding": [1.0, 0.8, 0.6],  # 圍攻目標時，相當於目標人數第 1、2、3 倍的攻擊者效率；再多就擠不進去
    "screen": 3,               # 前排人數 × 此值 < 後排人數時，前排掩護不了後排
    "aura_share": 0.25,        # 「全部隊」效果要有這個比例的士兵攜帶才有全額，不足則按比例減少
    "upkeep": 0.003,           # 軍餉：每日支付全軍原價的比例
    "desertion": 0.05,         # 完全付不出軍餉時，每日逃散的兵力比例（只欠一部分則按比例減少）
    "base_food": 10,           # 部隊離開領地後可支撐的天數
    "starve_loss": 0.08,       # 斷糧每日損失兵力比例
    "starve_morale": 10,       # 斷糧每日士氣損失
    "rest_home": 15,           # 在我方城池過夜恢復的士氣
    "rest_field": 5,           # 在其他地方過夜恢復的士氣
    "wounded_return": 0.25,    # 會戰傷亡中，戰後可歸隊的比例
    "repair": 0.05,            # 沒有敵軍的城池每日修復的城防（佔上限比例）
    "captured_defense": 0.5,   # 城池易主後的城防比例
    "evade": {"base": 0.5, "speed": 0.15, "stealth": 0.15, "fog": 0.15, "min": 0.1, "max": 0.85},  # 避戰成功率
    "wall_bonus": 0.3,         # 城防全滿時，守城方減少的受傷比例
    "dug_in": 0.9,             # 當天沒有移動的部隊，受到傷害的倍率
    "equip_refund": 0.5,       # 換裝時舊裝備的折抵比例
}

# ---------------------------------------------------------------- 效果說明
# 種類：mul=倍率相乘, add=數值相加, flag=有無, army_min/army_max=部隊內取最佳值（不疊加）
EFFECTS = {
    "vs_mounted":     ("mul", "對騎乘傷害 ×{v}"),
    "vs_foot":        ("mul", "對步兵傷害 ×{v}"),
    "dealt":          ("mul", "造成傷害 ×{v}"),
    "charge":         ("mul", "突擊傷害 ×{v}"),
    "flank":          ("mul", "迂迴傷害 ×{v}"),
    "morale_damage":  ("mul", "造成的士氣傷害 ×{v}"),
    "melee_taken":    ("mul", "受近戰傷害 ×{v}"),
    "ranged_taken":   ("mul", "受遠程傷害 ×{v}"),
    "bow_taken":      ("mul", "受弓傷害 ×{v}"),
    "gun_taken":      ("mul", "受鐵砲傷害 ×{v}"),
    "polearm_taken":  ("mul", "受長柄傷害 ×{v}"),
    "pursuit_taken":  ("mul", "敗退時被追擊損失 ×{v}"),
    "siege_mult":     ("mul", "攻城力 ×{v}"),
    "morale":         ("add", "士氣上限 {v:+d}"),
    "shock":          ("add", "每次攻擊額外打擊士氣 {v}"),
    "wounded":        ("add", "戰後傷兵歸隊比例 {v:+.0%}"),
    "fearless":       ("flag", "無懼：不受震撼與友軍潰逃影響"),
    "stealth":        ("flag", "隱密（全隊皆隱密時，敵軍須同城才看得見）"),
    "no_rain":        ("flag", "不受雨天影響"),
    "barricade":      ("flag", "堅守時抵銷敵方突擊加成，並視為持長柄反擊"),
    "army_morale":    ("army_min", "全部隊士氣損失 ×{v}"),
    "army_food":      ("army_max", "全部隊兵糧上限 +{v} 天"),
    "army_scout":     ("army_max", "部隊視野 +{v} 城"),
}

# ---------------------------------------------------------------- 兵種
WEAPON_CLASSES = {
    "polearm": "長柄", "blade": "刀劍", "blunt": "打擊",
    "bow": "弓", "gun": "鐵砲", "thrown": "投擲",
}
MELEE_CLASSES = ("polearm", "blade", "blunt")

UNITS = {
    "peasant":  {"name": "農兵", "cost": 2, "melee": 5, "ranged": 4, "defense": 5, "morale": 35,
                 "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["polearm", "bow"],
                 "tags": ["foot"], "effects": {}},
    "ashigaru": {"name": "足輕", "cost": 4, "melee": 8, "ranged": 8, "defense": 8, "morale": 60,
                 "speed": 3, "siege": 1.0, "max_weight": 2, "weapons": ["polearm", "blade", "bow", "gun"],
                 "tags": ["foot"], "effects": {}},
    "archer":   {"name": "弓兵", "cost": 6, "melee": 6, "ranged": 15, "defense": 7, "morale": 60,
                 "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["bow", "blade"],
                 "tags": ["foot"], "effects": {}},
    "gunner":   {"name": "鐵砲眾", "cost": 7, "melee": 6, "ranged": 15, "defense": 7, "morale": 60,
                 "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["gun", "blade"],
                 "tags": ["foot"], "effects": {}},
    "ronin":    {"name": "浪人", "cost": 5, "melee": 15, "ranged": 7, "defense": 9, "morale": 55,
                 "speed": 3, "siege": 1.0, "max_weight": 2, "weapons": ["polearm", "blade", "blunt"],
                 "tags": ["foot"], "effects": {}},
    "sohei":    {"name": "僧兵", "cost": 8, "melee": 12, "ranged": 9, "defense": 10, "morale": 90,
                 "speed": 3, "siege": 0.8, "max_weight": 2, "weapons": ["polearm", "blunt", "bow"],
                 "tags": ["foot"], "effects": {"fearless": True}},
    "samurai":  {"name": "武士", "cost": 10, "melee": 16, "ranged": 12, "defense": 13, "morale": 80,
                 "speed": 3, "siege": 1.0, "max_weight": 3, "weapons": ["polearm", "blade", "blunt", "bow"],
                 "tags": ["foot"], "effects": {}},
    "hatamoto": {"name": "旗本", "cost": 17, "melee": 21, "ranged": 14, "defense": 17, "morale": 100,
                 "speed": 3, "siege": 1.0, "max_weight": 3, "weapons": ["polearm", "blade", "blunt", "bow"],
                 "tags": ["foot"], "effects": {"army_morale": 0.85}},
    "cavalry":  {"name": "騎馬武者", "cost": 14, "melee": 15, "ranged": 14, "defense": 13, "morale": 80,
                 "speed": 5, "siege": 0.4, "max_weight": 3, "weapons": ["polearm", "blade", "bow", "gun"],
                 "tags": ["mounted"], "effects": {"charge": 1.25}},
    "ninja":    {"name": "忍者", "cost": 10, "melee": 11, "ranged": 11, "defense": 7, "morale": 70,
                 "speed": 4, "siege": 1.2, "max_weight": 0, "weapons": ["blade", "thrown"],
                 "tags": ["foot", "infiltrator"], "effects": {"stealth": True, "army_scout": 1, "flank": 1.2}},
    "engineer": {"name": "黑鍬眾", "cost": 5, "melee": 6, "ranged": 8, "defense": 8, "morale": 55,
                 "speed": 3, "siege": 4.0, "max_weight": 1, "weapons": ["polearm", "blade", "thrown"],
                 "tags": ["foot"], "effects": {}},
}

# ---------------------------------------------------------------- 武器
# rear_power：從後排攻擊時的傷害倍率（0=後排不能攻擊）
# vs_rear   :攻擊敵方後排時的傷害倍率（0=打不到後排）
# reload    :每幾回合可攻擊一次（1=每回合）
# tags 限定 :only=["foot"] 代表只有步兵能用
WEAPONS = {
    "bamboo_spear": {"name": "竹槍", "class": "polearm", "cost": 1, "attack": 3, "pierce": 0.0, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"vs_mounted": 1.4}},
    "yari":         {"name": "素槍", "class": "polearm", "cost": 3, "attack": 7, "pierce": 0.1, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"vs_mounted": 1.7}},
    "nagae_yari":   {"name": "長柄槍", "class": "polearm", "cost": 4, "attack": 6, "pierce": 0.1, "weight": 1,
                     "rear_power": 0.7, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["foot"],
                     "effects": {"vs_mounted": 1.9}},
    "naginata":     {"name": "薙刀", "class": "polearm", "cost": 5, "attack": 10, "pierce": 0.1, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["foot"],
                     "effects": {"vs_mounted": 1.2, "vs_foot": 1.05}},
    "bajo_yari":    {"name": "馬上槍", "class": "polearm", "cost": 5, "attack": 9, "pierce": 0.2, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["mounted"],
                     "effects": {"charge": 1.2}},
    "katana":       {"name": "打刀", "class": "blade", "cost": 4, "attack": 9, "pierce": 0.1, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"vs_foot": 1.1}},
    "tachi":        {"name": "太刀", "class": "blade", "cost": 5, "attack": 10, "pierce": 0.1, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"flank": 1.15}},
    "nodachi":      {"name": "野太刀", "class": "blade", "cost": 6, "attack": 18, "pierce": 0.2, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["foot"],
                     "effects": {"melee_taken": 1.1, "charge": 1.1}},
    "kanabo":       {"name": "金碎棒", "class": "blunt", "cost": 6, "attack": 11, "pierce": 0.6, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0.5, "effects": {"shock": 1}},
    "hankyu":       {"name": "半弓", "class": "bow", "cost": 3, "attack": 5, "pierce": 0.0, "weight": 0,
                     "rear_power": 1.0, "vs_rear": 0.6, "reload": 1, "siege": 0, "effects": {}},
    "yumi":         {"name": "和弓", "class": "bow", "cost": 5, "attack": 8, "pierce": 0.1, "weight": 0,
                     "rear_power": 1.0, "vs_rear": 0.7, "reload": 1, "siege": 0, "effects": {}},
    "daikyu":       {"name": "大弓", "class": "bow", "cost": 7, "attack": 12, "pierce": 0.3, "weight": 1,
                     "rear_power": 1.0, "vs_rear": 0.8, "reload": 1, "siege": 0, "only": ["foot"], "effects": {}},
    "tanegashima":  {"name": "火繩銃", "class": "gun", "cost": 8, "attack": 56, "pierce": 0.5, "weight": 0,
                     "rear_power": 0.8, "vs_rear": 0, "reload": 2, "siege": 0, "only": ["foot"],
                     "effects": {"shock": 4}},
    "bajozutsu":    {"name": "馬上筒", "class": "gun", "cost": 7, "attack": 48, "pierce": 0.4, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 2, "siege": 0, "only": ["mounted"],
                     "effects": {"shock": 4}},
    "ozutsu":       {"name": "大筒", "class": "gun", "cost": 14, "attack": 85, "pierce": 0.8, "weight": 2,
                     "rear_power": 1.0, "vs_rear": 0.6, "reload": 3, "siege": 4, "only": ["foot"],
                     "effects": {"shock": 8}},
    "shuriken":     {"name": "手裏劍", "class": "thrown", "cost": 3, "attack": 7, "pierce": 0.0, "weight": 0,
                     "rear_power": 0, "vs_rear": 0.8, "reload": 1, "siege": 0, "effects": {"morale_damage": 1.2}},
    "horoku":       {"name": "焙烙玉", "class": "thrown", "cost": 6, "attack": 44, "pierce": 0.3, "weight": 1,
                     "rear_power": 0, "vs_rear": 0.5, "reload": 2, "siege": 2, "effects": {"shock": 6}},
}

# ---------------------------------------------------------------- 鎧甲
ARMORS = {
    "none":       {"name": "無甲", "cost": 0, "melee_def": 0, "ranged_def": 0, "weight": 0, "effects": {}},
    "haraate":    {"name": "腹當", "cost": 2, "melee_def": 2, "ranged_def": 2, "weight": 0, "effects": {}},
    "kusari":     {"name": "鎖帷子", "cost": 4, "melee_def": 5, "ranged_def": 2, "weight": 0, "effects": {}},
    "domaru":     {"name": "胴丸", "cost": 3, "melee_def": 5, "ranged_def": 4, "weight": 1, "effects": {}},
    "okegawa":    {"name": "桶側胴", "cost": 5, "melee_def": 6, "ranged_def": 8, "weight": 1, "effects": {}},
    "oyoroi":     {"name": "大鎧", "cost": 5, "melee_def": 8, "ranged_def": 8, "weight": 2,
                   "effects": {"bow_taken": 0.75}},
    "tosei":      {"name": "當世具足", "cost": 7, "melee_def": 12, "ranged_def": 10, "weight": 2, "effects": {}},
    "nanban":     {"name": "南蠻胴具足", "cost": 9, "melee_def": 13, "ranged_def": 15, "weight": 3,
                   "effects": {"gun_taken": 0.7}},
}

# ---------------------------------------------------------------- 配件（每小隊最多一種）
GEARS = {
    "none":        {"name": "無", "cost": 0, "weight": 0, "effects": {}},
    "hyoro":       {"name": "兵糧袋", "cost": 1, "weight": 0, "effects": {"army_food": 6}},
    "nobori":      {"name": "軍旗", "cost": 1, "weight": 0, "effects": {"morale": 15}},
    "kemuridama":  {"name": "煙玉", "cost": 1, "weight": 0, "effects": {"pursuit_taken": 0.2, "flank": 1.15}},
    "taketaba":    {"name": "竹束", "cost": 2, "weight": 1, "only": ["foot"], "effects": {"ranged_taken": 0.65}},
    "bohosaku":    {"name": "馬防柵", "cost": 2, "weight": 1, "only": ["foot"], "effects": {"barricade": True}},
    "jindaiko":    {"name": "陣太鼓", "cost": 2, "weight": 0, "effects": {"army_morale": 0.8}},
    "hiya":        {"name": "火矢", "cost": 2, "weight": 0, "classes": ["bow"],
                    "effects": {"morale_damage": 1.3, "siege_mult": 2.0}},
    "hayago":      {"name": "早合", "cost": 3, "weight": 0, "classes": ["gun"], "effects": {"dealt": 1.25}},
    "kappa":       {"name": "桐油雨具", "cost": 1, "weight": 0, "classes": ["gun", "bow", "thrown"],
                    "effects": {"no_rain": True}},
    "hashigo":     {"name": "雲梯鉤繩", "cost": 2, "weight": 0, "only": ["foot"], "effects": {"siege_mult": 2.5}},
    "kusuribako":  {"name": "藥箱", "cost": 2, "weight": 0, "effects": {"wounded": 0.25}},
    "horo":        {"name": "母衣", "cost": 2, "weight": 0, "only": ["mounted"], "effects": {"ranged_taken": 0.7}},
    "umayoroi":    {"name": "馬鎧", "cost": 3, "weight": 1, "only": ["mounted"],
                    "effects": {"polearm_taken": 0.65, "gun_taken": 0.85}},
}

# ---------------------------------------------------------------- 陣形（每支部隊一種，可每天免費更換）
FORMATIONS = {
    "gyorin":   {"name": "魚鱗", "effects": {"melee_dealt": 1.12}},
    "hoshi":    {"name": "鋒矢", "effects": {"charge_dealt": 1.25, "melee_taken": 1.08}},
    "kakuyoku": {"name": "鶴翼", "effects": {"flank_dealt": 1.2, "ranged_dealt": 1.08, "melee_taken": 1.06}},
    "ganko":    {"name": "雁行", "effects": {"ranged_dealt": 1.15, "melee_dealt": 0.92}},
    "hoen":     {"name": "方圓", "effects": {"taken": 0.88, "dealt": 0.92, "flank_taken": 0.7}},
    "choda":    {"name": "長蛇", "effects": {"march": 1, "dealt": 0.88}},
}
FORMATION_EFFECTS = {
    "melee_dealt": "近戰傷害 ×{v}", "ranged_dealt": "遠程傷害 ×{v}", "charge_dealt": "突擊傷害 ×{v}",
    "flank_dealt": "迂迴傷害 ×{v}", "dealt": "所有傷害 ×{v}", "taken": "受到傷害 ×{v}",
    "melee_taken": "受近戰傷害 ×{v}", "flank_taken": "受迂迴傷害 ×{v}", "march": "行軍速度 {v:+d}",
}

# ---------------------------------------------------------------- 天候與地形
# 內容為傷害倍率；鍵可以是武器類別、"flank"、"charge" 或 "mounted"
WEATHER = {
    "sunny": {"name": "晴", "weight": 60, "mods": {}},
    "rain":  {"name": "雨", "weight": 22, "mods": {"gun": 0.3, "thrown": 0.5, "bow": 0.8}},
    "fog":   {"name": "霧", "weight": 18, "mods": {"gun": 0.7, "bow": 0.6, "thrown": 0.8, "flank": 1.25}},
}
TERRAIN = {
    "plain":    {"name": "平原", "mods": {"mounted": 1.1}},
    "mountain": {"name": "山地", "mods": {"mounted": 0.75, "bow": 1.1, "gun": 1.1}},
    "river":    {"name": "河川", "mods": {"charge": 0.8}},
}

# ---------------------------------------------------------------- 會戰數值
ACTIONS = {
    "attack":  "普通攻擊",
    "charge":  "突擊",
    "guard":   "堅守",
    "flank":   "迂迴",
    "shift":   "換排",
    "retreat": "撤退",
}
TACTICS = {
    "kill_rate": 0.07,              # 基礎殺傷率
    "morale_rate": 130,             # 兵力全滅時對應的士氣損失
    "charge": 1.35,                 # 首次突擊造成傷害
    "recharge": 1.15,               # 之後的突擊造成傷害
    "charge_taken": 1.2,            # 突擊時受到傷害
    "charge_shock": 4,              # 突擊命中的額外士氣打擊
    "flank": 1.15,                  # 迂迴造成傷害
    "flank_shock": 5,               # 迂迴命中的額外士氣打擊
    "flank_blocked": 0.6,           # 敵前排有人堅守時，迂迴打後排的傷害
    "guard": 0.5,                   # 堅守時造成傷害
    "guard_melee_taken": 0.6,       # 堅守時受近戰傷害
    "guard_ranged_taken": 0.75,     # 堅守時受遠程傷害
    "guard_morale": 2,              # 堅守每回合恢復士氣
    "counter": 0.8,                 # 長柄堅守反擊突擊者的傷害（相對普通攻擊）
    "exposed_taken": 1.15,          # 換排或撤退時受到傷害
    "shock_size": 0.5,              # 額外士氣打擊達到全額所需的攻擊方人數（相對目標人數）
    "rout_shock": 25,               # 我軍全數潰逃時對應的士氣損失，依潰逃人數比例計
    "pursuit_routed": 0.12,         # 戰敗後潰逃小隊被追擊的損失
    "pursuit_withdrawn": 0.05,      # 戰敗後撤退小隊被追擊的損失
    "pursuit_mounted": 1.5,         # 勝方有騎乘單位時的追擊倍率
    "rout_morale": 0.3,             # 潰逃小隊戰後的最低士氣比例
    "victory_morale": 10,           # 勝方小隊戰後恢復士氣
}
