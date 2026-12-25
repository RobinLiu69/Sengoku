"""道具目錄：兵種、武器、鎧甲、配件、陣形、天候、地形與會戰數值。

要擴充道具，只需在下面的表格加一筆資料，再執行 `python sengoku.py docs`,
README 的數值表就會自動更新。效果(effects)可用的鍵都列在 EFFECTS;
只有要發明「全新種類」的效果時才需要修改 battle.py 等規則程式。

needs：取得條件，符合清單中任何一項即可；一項之內用 + 連接代表要同時符合。
       tech=已研究的技術, trait=徵募城的特產, castle=城格, region=地方, doctrine=家風, port=港口城
國家層面的資料（技術、建築、城格、船艦…）在 realm.py。
"""

# ---------------------------------------------------------------- 全域規則數值
RULES = {
    "max_days": 1800,          # 天數上限；通常遠在此之前就會有人統一天下
    "season_days": 30,         # 一季的天數，四季為一年
    "start_gold": 10000,       # 開局資金（未花完會保留）
    "start_rice": 1500,        # 開局兵糧米
    "home": {"income": 120, "farm": 110, "defense": 900, "recruit": 300, "slots": 5},  # 居城的最低水準
    "max_armies": 40,          # 每國部隊數上限（為了模擬速度，人數本身沒有上限）
    "command": {"base": 12, "city": 2},     # 指揮得動的部隊數：base + city × 城數，最多 max_armies
    "max_squads": 12,          # 每支部隊的小隊數上限（同上）
    "squad_min": 10,           # 建立小隊的最少人數
    "battle_rounds": 10,       # 每場會戰的回合數上限
    "field": {"side": 36, "all": 96, "least": 12},     # 戰場容得下的小隊數：每方上限、全場合計、多國混戰時每方至少
    "harass": 50,              # 城內敵軍不到這個人數時只是騷擾，不影響收入、徵兵與修復，也圍不住城
    "cordon": 0.1,             # 鄰城的敵軍達到敗軍（或避戰部隊）人數的這個比例，才堵得住去路
    "screen": 3,               # 前排人數 × 此值 < 後排（或預備隊）的人數時，前排掩護不了後面；堅守的人擋迂迴也用同一個值
    "overrun": 5,              # 敵方前面的人數超過我方前面的這個倍數時，會越過前面的人，後排與預備隊都失去掩護
    "wing_screen": 3,          # 側翼人數 × 此值 < 敵方側翼人數時，側翼視同失守
    "centre": 1.5,             # 側翼人數 > 前排人數 × 此值時，中央空虛
    "aura_share": 0.25,        # 「全部隊」效果要有這個比例的士兵攜帶才有全額，不足則按比例減少；奇襲與側翼追擊也是
    "upkeep": 0.0025,          # 軍餉：每日支付全軍原價的比例
    "desertion": 0.05,         # 完全付不出軍餉時，每日逃散的兵力比例（只欠一部分則按比例減少）
    "ration": 0.1,             # 每名士兵每日吃掉的米
    "base_food": 10,           # 部隊離開領地後可支撐的天數
    "starve_loss": 0.08,       # 斷糧每日損失兵力比例
    "starve_morale": 10,       # 斷糧每日士氣損失
    "rest_home": 15,           # 在我方城池過夜恢復的士氣
    "rest_field": 5,           # 在其他地方過夜恢復的士氣
    "wounded_return": {"win": 0.35, "draw": 0.25, "collapse": 0.1, "lose": 0.1},   # 戰場上的傷亡戰後可歸隊的比例；敗方只能丟下傷兵
    "baggage": {"lost": 0.5, "seized": 2},  # 會戰敗北丟棄的隨身兵糧比例；勝方因此補充的天數
    "worthy": 0.15,            # 對手的戰力達我方的這個比例，會戰的練度、大將經驗與奪得的兵糧才有全額
    "brush_off": 0.1,          # 會戰占去一天不到這個比例，就只是趕走小股敵軍，不耽誤行軍
    "garrison": {"ratio": 0.45, "shoot": 0.015, "fallen": 0.35},   # 守軍戰力達攻方的 ratio ×（1 − 城牆）時完全守住；射擊損失；落城損失
    "breach": 1.1,             # 強襲有城牆的守軍時，第 2、3 倍人力的效率再 ×（1 − 此值 × 城牆）
    "trapped": 1.6,            # 前一天就被包圍的城，守軍敗走時追擊損失的倍率
    "works": {"daily": 0.34, "shield": 0.2, "gap": 0.3},   # 築陣：每天完成的比例；完成時少受的傷害、圍攻效率的折減
    "night": {"base": 0.45, "stealth": 0.2, "fog": 0.1, "cunning": 0.25, "watch": 0.2, "works": 0.15, "min": 0.1, "max": 0.9,
              "blind": 0.15, "wall": 0.6, "pursuit": 0.5},     # 夜襲成功率的各項加減（blind：敵情不明）；成功時城牆只剩幾成效果；夜間追擊的倍率
    "duel": {"accept": 0.25, "luck": 6, "death": 0.4, "refuse": 4, "lose": 14, "win": 8, "exp": 10},   # 一騎討
    "snow": {"fall": {"snow": 1.5, "blizzard": 3.0}, "max": 10, "slow": 0.08},     # 積雪深度：每天增加、上限、每層拖慢行軍的程度
    "swell": {"rise": {"rain": 1.5, "storm": 4.0}, "max": 6, "fall": 1.0, "slow": 0.12},   # 河川增水：同上，只影響渡河道
    "dug_in": 0.9,             # 當天沒有移動的部隊，受到傷害的倍率
    "equip_refund": 0.5,       # 換裝時舊裝備的折抵比例
    "evade": {"base": 0.5, "speed": 0.15, "stealth": 0.15, "fog": 0.15, "min": 0.1, "max": 0.85,   # 避戰成功率
              "loss": 0.04, "morale": 10},  # 避戰成功也會有人脫隊（敵軍較快時更多），士氣下降
    "training": {"start": 30, "battle": 6, "victory": 4, "effect": 0.002},  # 練度：新兵、每場會戰、勝利加成、每點的攻防
    "cold": {"below": -3, "loss": 0.012, "morale": 4},      # 嚴寒：氣溫低於此值，在外的部隊每日凍傷與士氣損失
    "heat": {"above": 31, "stamina": 1.5, "morale": 2},     # 酷暑：重裝小隊體力消耗倍率、在外行軍的士氣損失
}

# ---------------------------------------------------------------- 效果說明
# 種類：mul=倍率相乘, add=數值相加, flag=有無, army_min/army_max=部隊內取最佳值（不疊加）
EFFECTS = {
    "vs_mounted":     ("mul", "對騎乘傷害 ×{v}"),
    "vs_foot":        ("mul", "對步兵傷害 ×{v}"),
    "vs_heavy":       ("mul", "對重步兵傷害 ×{v}"),
    "vs_missile":     ("mul", "對射手傷害 ×{v}"),
    "dealt":          ("mul", "造成傷害 ×{v}"),
    "charge":         ("mul", "突擊傷害 ×{v}"),
    "flank":          ("mul", "迂迴傷害 ×{v}"),
    "volley":         ("mul", "齊射傷害 ×{v}"),
    "rough":          ("mul", "在山地、森林、山道傷害 ×{v}"),
    "wet":            ("mul", "在濕地、河川、海岸傷害 ×{v}"),
    "sea":            ("mul", "海戰傷害 ×{v}"),
    "home":           ("mul", "在我方城池作戰時傷害 ×{v}"),
    "morale_damage":  ("mul", "造成的士氣傷害 ×{v}"),
    "melee_taken":    ("mul", "受近戰傷害 ×{v}"),
    "ranged_taken":   ("mul", "受遠程傷害 ×{v}"),
    "bow_taken":      ("mul", "受弓傷害 ×{v}"),
    "gun_taken":      ("mul", "受鐵砲傷害 ×{v}"),
    "polearm_taken":  ("mul", "受長柄傷害 ×{v}"),
    "flank_taken":    ("mul", "受迂迴傷害 ×{v}"),
    "pursuit_taken":  ("mul", "敗退時被追擊損失 ×{v}"),
    "hunter":         ("mul", "追擊敗軍時一人抵 {v} 人"),
    "siege_mult":     ("mul", "攻城力 ×{v}"),
    "tiring":         ("mul", "體力消耗 ×{v}"),
    "morale":         ("add", "士氣上限 {v:+d}"),
    "shock":          ("add", "每次攻擊額外打擊士氣 {v}"),
    "wounded":        ("add", "戰後傷兵歸隊比例 {v:+.0%}"),
    "rally":          ("add", "鼓舞額外恢復士氣 {v}"),
    "fearless":       ("flag", "無懼：不受震撼與友軍潰逃影響"),
    "stealth":        ("flag", "隱密（全隊皆隱密時，敵軍須同城才看得見）"),
    "no_rain":        ("flag", "不受雨天影響"),
    "cold_proof":     ("flag", "不受嚴寒影響"),
    "barricade":      ("flag", "堅守時抵銷敵方突擊加成，並視為持長柄反擊"),
    "ignite":         ("flag", "可以使用火計"),
    "skirmisher":     ("flag", "可以使用游擊"),
    "lob":            ("mul", "打敵方後排時傷害 ×{v}"),
    "desperate":      ("mul", "以寡擊眾時傷害 ×{v}"),
    "digger":         ("mul", "築陣與築堤時一人抵 {v} 人"),
    "levy":           ("mul", "徵募時只占 {v} 倍的徵兵上限"),
    "army_morale":    ("army_min", "全部隊士氣損失 ×{v}"),
    "army_food":      ("army_max", "全部隊兵糧上限 +{v} 天"),
    "army_scout":     ("army_max", "部隊視野 +{v} 城"),
}

# ---------------------------------------------------------------- 兵種
WEAPON_CLASSES = {
    "polearm": "長柄", "blade": "刀劍", "blunt": "打擊",
    "bow": "弓", "gun": "鐵砲", "thrown": "投擲", "cannon": "砲",
}
MELEE_CLASSES = ("polearm", "blade", "blunt")
KINDS = {"light": "輕步兵", "heavy": "重步兵", "missile": "射手", "horse": "騎馬", "shadow": "忍", "support": "工兵"}

UNITS = {
    "peasant":  {"name": "農兵", "kind": "light", "cost": 2, "melee": 5, "ranged": 4, "defense": 5, "morale": 35,
                 "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["polearm", "bow", "thrown"], "effects": {"digger": 2}},
    "ashigaru": {"name": "足輕", "kind": "light", "cost": 4, "melee": 8, "ranged": 8, "defense": 8, "morale": 60,
                 "speed": 3, "siege": 1.0, "max_weight": 2, "weapons": ["polearm", "blade", "bow", "gun", "thrown"],
                 "effects": {}},
    "ikko":     {"name": "一揆眾", "kind": "light", "cost": 4, "melee": 8, "ranged": 5, "defense": 6, "morale": 95,
                 "speed": 3, "siege": 1.0, "max_weight": 1, "weapons": ["polearm", "blunt", "bow", "gun"],
                 "effects": {"fearless": True}, "needs": ["trait:temple", "castle:temple", "doctrine:faith"]},
    "ronin":    {"name": "浪人", "kind": "light", "cost": 5, "melee": 14, "ranged": 7, "defense": 8, "morale": 55,
                 "speed": 3, "siege": 1.0, "max_weight": 2, "weapons": ["polearm", "blade", "blunt"], "effects": {"levy": 0.5}},
    "kabuki":   {"name": "傾奇者", "kind": "light", "cost": 9, "melee": 18, "ranged": 7, "defense": 8, "morale": 80,
                 "speed": 4, "siege": 0.8, "max_weight": 1, "weapons": ["polearm", "blade", "blunt"],
                 "effects": {"charge": 1.15, "desperate": 1.5, "fearless": True}, "needs": ["trait:market", "trait:capital", "tech:retainers"]},
    "samurai":  {"name": "武士", "kind": "heavy", "cost": 11, "melee": 16, "ranged": 12, "defense": 13, "morale": 80,
                 "speed": 3, "siege": 1.0, "max_weight": 3, "weapons": ["polearm", "blade", "blunt", "bow"], "effects": {}},
    "onna":     {"name": "女武者", "kind": "heavy", "cost": 10, "melee": 14, "ranged": 13, "defense": 12, "morale": 80,
                 "speed": 3, "siege": 0.8, "max_weight": 2, "weapons": ["polearm", "bow"],
                 "effects": {"home": 1.25}},
    "sohei":    {"name": "僧兵", "kind": "heavy", "cost": 8, "melee": 12, "ranged": 9, "defense": 10, "morale": 90,
                 "speed": 3, "siege": 0.8, "max_weight": 2, "weapons": ["polearm", "blunt", "bow"],
                 "effects": {"fearless": True}, "needs": ["trait:temple", "castle:temple", "doctrine:faith"]},
    "yamabushi": {"name": "山伏", "kind": "light", "cost": 7, "melee": 12, "ranged": 9, "defense": 10, "morale": 80,
                  "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["polearm", "blunt", "thrown"],
                  "effects": {"rough": 1.2, "cold_proof": True, "tiring": 0.7},
                  "needs": ["castle:mountain", "trait:temple"]},
    "hatamoto": {"name": "旗本", "kind": "heavy", "cost": 17, "melee": 21, "ranged": 14, "defense": 17, "morale": 100,
                 "speed": 3, "siege": 1.0, "max_weight": 3, "weapons": ["polearm", "blade", "blunt", "bow"],
                 "effects": {"army_morale": 0.85}, "needs": ["tech:retainers"]},
    "nobushi":  {"name": "野伏", "kind": "light", "cost": 4, "melee": 10, "ranged": 9, "defense": 7, "morale": 50,
                 "speed": 4, "siege": 0.6, "max_weight": 1, "weapons": ["polearm", "blade", "bow", "thrown"],
                 "effects": {"hunter": 2.0, "rough": 1.3, "pursuit_taken": 0.7}},
    "archer":   {"name": "弓兵", "kind": "missile", "cost": 6, "melee": 6, "ranged": 15, "defense": 7, "morale": 60,
                 "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["bow", "blade"], "effects": {"lob": 1.6}},
    "ainu":     {"name": "蝦夷弓手", "kind": "missile", "cost": 8, "melee": 9, "ranged": 16, "defense": 8, "morale": 75,
                 "speed": 3, "siege": 0.6, "max_weight": 1, "weapons": ["bow", "blade"],
                 "effects": {"cold_proof": True, "rough": 1.12, "morale_damage": 1.15, "skirmisher": True},
                 "needs": ["region:ezo", "region:mutsu"]},
    "gunner":   {"name": "鐵砲眾", "kind": "missile", "cost": 7, "melee": 6, "ranged": 15, "defense": 7, "morale": 60,
                 "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["gun", "blade"], "effects": {"dealt": 1.15},
                 "needs": ["tech:tanegashima", "trait:gunsmith"]},
    "negoro":   {"name": "根來眾", "kind": "missile", "cost": 13, "melee": 10, "ranged": 19, "defense": 9, "morale": 85,
                 "speed": 3, "siege": 0.8, "max_weight": 2, "weapons": ["gun", "polearm"],
                 "effects": {"fearless": True, "volley": 1.1}, "needs": ["trait:temple+tech:hayago", "trait:gunsmith+tech:hayago"]},
    "ishibiya": {"name": "石火矢眾", "kind": "support", "cost": 8, "melee": 5, "ranged": 15, "defense": 7, "morale": 60,
                 "speed": 3, "siege": 1.0, "max_weight": 1, "weapons": ["cannon", "blade"], "effects": {},
                 "needs": ["tech:ozutsu"]},
    "cavalry":  {"name": "騎馬武者", "kind": "horse", "cost": 14, "melee": 15, "ranged": 14, "defense": 13, "morale": 80,
                 "speed": 5, "siege": 0.4, "max_weight": 3, "weapons": ["polearm", "blade", "bow", "gun"],
                 "effects": {"charge": 1.25}},
    "hayauma":  {"name": "早馬", "kind": "horse", "cost": 8, "melee": 12, "ranged": 13, "defense": 10, "morale": 70,
                 "speed": 7, "siege": 0.3, "max_weight": 1, "weapons": ["polearm", "blade", "bow"],
                 "effects": {"army_scout": 1, "skirmisher": True, "vs_missile": 1.15, "pursuit_taken": 0.4}},
    "yabusame": {"name": "流鏑馬", "kind": "horse", "cost": 12, "melee": 10, "ranged": 20, "defense": 12, "morale": 80,
                 "speed": 5, "siege": 0.3, "max_weight": 2, "weapons": ["bow", "blade"],
                 "effects": {"skirmisher": True}, "needs": ["tech:horsemanship", "trait:horse"]},
    "ninja":    {"name": "忍者", "kind": "shadow", "cost": 10, "melee": 11, "ranged": 11, "defense": 7, "morale": 70,
                 "speed": 4, "siege": 1.2, "max_weight": 0, "weapons": ["blade", "thrown", "bow"],
                 "effects": {"stealth": True, "army_scout": 1, "flank": 1.2},
                 "needs": ["tech:ninjutsu", "trait:shinobi", "doctrine:shadow"]},
    "engineer": {"name": "黑鍬眾", "kind": "support", "cost": 5, "melee": 6, "ranged": 8, "defense": 8, "morale": 55,
                 "speed": 3, "siege": 4.0, "max_weight": 1, "weapons": ["polearm", "blade", "blunt", "thrown"], "effects": {"digger": 3}},
    "suigun":   {"name": "水軍眾", "kind": "light", "cost": 7, "melee": 11, "ranged": 12, "defense": 9, "morale": 70,
                 "speed": 3, "siege": 0.8, "max_weight": 1, "weapons": ["polearm", "blade", "bow", "gun", "thrown"],
                 "effects": {"sea": 1.35, "wet": 1.12}, "needs": ["port"]},
}
for _unit in UNITS.values():
    _unit["tags"] = ["mounted" if _unit["kind"] == "horse" else "foot"] + (["infiltrator"] if _unit["kind"] == "shadow" else [])
    _unit.setdefault("needs", [])

# ---------------------------------------------------------------- 武器
# rear_power：從後排攻擊時的傷害倍率（0=後排不能攻擊）
# vs_rear   ：攻擊敵方後排時的傷害倍率（0=打不到後排）
# reload    ：每幾回合可攻擊一次（1=每回合）
# only      ：["foot"] 代表只有步兵能用
WEAPONS = {
    "bamboo_spear": {"name": "竹槍", "class": "polearm", "cost": 1, "attack": 3, "pierce": 0.0, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"vs_mounted": 1.4}},
    "yari":         {"name": "素槍", "class": "polearm", "cost": 3, "attack": 7, "pierce": 0.1, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"vs_mounted": 1.7}},
    "nagae_yari":   {"name": "長柄槍", "class": "polearm", "cost": 4, "attack": 8, "pierce": 0.1, "weight": 1,
                     "rear_power": 0.8, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["foot"],
                     "effects": {"vs_mounted": 1.9}, "needs": ["tech:spear_wall"]},
    "jumonji":      {"name": "十文字槍", "class": "polearm", "cost": 7, "attack": 12, "pierce": 0.3, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0,
                     "effects": {"vs_mounted": 1.8, "vs_heavy": 1.12}, "needs": ["tech:swordsmith"]},
    "naginata":     {"name": "薙刀", "class": "polearm", "cost": 5, "attack": 10, "pierce": 0.1, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["foot"],
                     "effects": {"vs_mounted": 1.2, "vs_foot": 1.05}},
    "bajo_yari":    {"name": "馬上槍", "class": "polearm", "cost": 5, "attack": 9, "pierce": 0.2, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["mounted"],
                     "effects": {"charge": 1.2}},
    "katana":       {"name": "打刀", "class": "blade", "cost": 4, "attack": 8, "pierce": 0.1, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"vs_foot": 1.08}},
    "tachi":        {"name": "太刀", "class": "blade", "cost": 5, "attack": 10, "pierce": 0.1, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"flank": 1.15}},
    "nodachi":      {"name": "野太刀", "class": "blade", "cost": 6, "attack": 18, "pierce": 0.2, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["foot"],
                     "effects": {"melee_taken": 1.1, "charge": 1.1, "vs_mounted": 1.25}, "needs": ["tech:swordsmith"]},
    "kusarigama":   {"name": "鎖鎌", "class": "blade", "cost": 5, "attack": 10, "pierce": 0.1, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "only": ["foot"],
                     "effects": {"shock": 3, "vs_heavy": 1.15}, "needs": ["tech:ninjutsu", "trait:shinobi", "doctrine:shadow"]},
    "kanabo":       {"name": "金碎棒", "class": "blunt", "cost": 6, "attack": 11, "pierce": 0.6, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0.5, "effects": {"shock": 1}},
    "ono":          {"name": "大斧", "class": "blunt", "cost": 6, "attack": 12, "pierce": 0.35, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 1.2, "only": ["foot"],
                     "effects": {"melee_taken": 1.06}, "needs": ["tech:smithing"]},
    "kakeya":       {"name": "掛矢", "class": "blunt", "cost": 4, "attack": 7, "pierce": 0.4, "weight": 1,
                     "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 3.0, "only": ["foot"], "effects": {},
                     "needs": ["tech:siegecraft"]},
    "hankyu":       {"name": "半弓", "class": "bow", "cost": 3, "attack": 5, "pierce": 0.0, "weight": 0,
                     "rear_power": 1.0, "vs_rear": 0.6, "reload": 1, "siege": 0, "effects": {}},
    "yumi":         {"name": "和弓", "class": "bow", "cost": 5, "attack": 9, "pierce": 0.1, "weight": 0,
                     "rear_power": 1.0, "vs_rear": 0.55, "reload": 1, "siege": 0, "effects": {}},
    "daikyu":       {"name": "大弓", "class": "bow", "cost": 7, "attack": 15, "pierce": 0.4, "weight": 1,
                     "rear_power": 1.0, "vs_rear": 0.55, "reload": 1, "siege": 0, "only": ["foot"], "effects": {},
                     "needs": ["tech:heavy_bow"]},
    "oyumi":        {"name": "弩", "class": "bow", "cost": 7, "attack": 42, "pierce": 0.5, "weight": 1,
                     "rear_power": 0.8, "vs_rear": 0, "reload": 2, "siege": 0.3, "only": ["foot"], "effects": {"shock": 2},
                     "needs": ["tech:heavy_bow"]},
    "dokuya":       {"name": "毒矢", "class": "bow", "cost": 6, "attack": 7, "pierce": 0.0, "weight": 0,
                     "rear_power": 1.0, "vs_rear": 0.7, "reload": 1, "siege": 0, "effects": {"morale_damage": 1.5, "vs_mounted": 1.2},
                     "needs": ["region:ezo", "region:mutsu", "tech:ninjutsu"]},
    "tanegashima":  {"name": "火繩銃", "class": "gun", "cost": 8, "attack": 56, "pierce": 0.5, "weight": 0,
                     "rear_power": 0.8, "vs_rear": 0, "reload": 2, "siege": 0, "only": ["foot"],
                     "effects": {"shock": 4}, "needs": ["tech:tanegashima", "trait:gunsmith"]},
    "hazama":       {"name": "狹間筒", "class": "gun", "cost": 12, "attack": 64, "pierce": 0.65, "weight": 1,
                     "rear_power": 1.0, "vs_rear": 0.6, "reload": 2, "siege": 0.3, "only": ["foot"],
                     "effects": {"shock": 5}, "needs": ["tech:volley"]},
    "bajozutsu":    {"name": "馬上筒", "class": "gun", "cost": 7, "attack": 48, "pierce": 0.4, "weight": 0,
                     "rear_power": 0, "vs_rear": 0, "reload": 2, "siege": 0, "only": ["mounted"],
                     "effects": {"shock": 4}, "needs": ["tech:hayago"]},
    "tsubute":      {"name": "印地礫", "class": "thrown", "cost": 1, "attack": 4, "pierce": 0.0, "weight": 0,
                     "rear_power": 0.5, "vs_rear": 0.5, "reload": 1, "siege": 0, "only": ["foot"], "effects": {"shock": 1.5}},
    "shuriken":     {"name": "手裏劍", "class": "thrown", "cost": 3, "attack": 7, "pierce": 0.0, "weight": 0,
                     "rear_power": 0, "vs_rear": 0.8, "reload": 1, "siege": 0, "effects": {"morale_damage": 1.2}},
    "horoku":       {"name": "焙烙玉", "class": "thrown", "cost": 6, "attack": 44, "pierce": 0.3, "weight": 1,
                     "rear_power": 0, "vs_rear": 0.5, "reload": 2, "siege": 2, "effects": {"shock": 6, "ignite": True, "sea": 1.2},
                     "needs": ["tech:gunpowder"]},
    "bohiya":       {"name": "棒火矢", "class": "cannon", "cost": 9, "attack": 64, "pierce": 0.4, "weight": 1,
                     "rear_power": 1.0, "vs_rear": 0.7, "reload": 2, "siege": 3, "only": ["foot"],
                     "effects": {"shock": 5, "ignite": True, "sea": 1.2}, "needs": ["tech:ozutsu"]},
    "ozutsu":       {"name": "大筒", "class": "cannon", "cost": 14, "attack": 84, "pierce": 0.75, "weight": 2,
                     "rear_power": 1.0, "vs_rear": 0.6, "reload": 3, "siege": 5, "only": ["foot"],
                     "effects": {"shock": 8}, "needs": ["tech:ozutsu"]},
    "kunikuzushi":  {"name": "國崩", "class": "cannon", "cost": 28, "attack": 165, "pierce": 1.0, "weight": 4,
                     "rear_power": 1.0, "vs_rear": 0.8, "reload": 3, "siege": 16, "only": ["foot"],
                     "effects": {"shock": 12, "vs_mounted": 0.7}, "needs": ["tech:kunikuzushi"]},
}

# ---------------------------------------------------------------- 鎧甲
STYLES = {"cloth": "布", "mail": "鎖", "lamellar": "札", "plate": "板"}
ARMORS = {
    "none":       {"name": "無甲", "style": "cloth", "cost": 0, "melee_def": 0, "ranged_def": 0, "weight": 0, "effects": {}},
    "haraate":    {"name": "腹當", "style": "cloth", "cost": 2, "melee_def": 2, "ranged_def": 2, "weight": 0, "effects": {}},
    "kusari":     {"name": "鎖帷子", "style": "mail", "cost": 4, "melee_def": 5, "ranged_def": 2, "weight": 0, "effects": {}},
    "kikko":      {"name": "龜甲帷子", "style": "mail", "cost": 6, "melee_def": 6, "ranged_def": 5, "weight": 0,
                   "effects": {"flank_taken": 0.85}, "needs": ["tech:ninjutsu", "trait:shinobi", "doctrine:shadow"]},
    "domaru":     {"name": "胴丸", "style": "lamellar", "cost": 3, "melee_def": 5, "ranged_def": 4, "weight": 1, "effects": {}},
    "oyoroi":     {"name": "大鎧", "style": "lamellar", "cost": 5, "melee_def": 8, "ranged_def": 8, "weight": 2,
                   "effects": {"bow_taken": 0.8}},
    "okegawa":    {"name": "桶側胴", "style": "plate", "cost": 5, "melee_def": 6, "ranged_def": 8, "weight": 1, "effects": {},
                   "needs": ["tech:smithing"]},
    "tosei":      {"name": "當世具足", "style": "plate", "cost": 7, "melee_def": 12, "ranged_def": 10, "weight": 2, "effects": {},
                   "needs": ["tech:tosei"]},
    "nanban":     {"name": "南蠻胴具足", "style": "plate", "cost": 8, "melee_def": 14, "ranged_def": 16, "weight": 3,
                   "effects": {"gun_taken": 0.7}, "needs": ["tech:nanban_armor"]},
}
# 武器類別對鎧甲形式的傷害倍率
VS_ARMOR = {
    "polearm": {"cloth": 1.0, "mail": 1.15, "lamellar": 1.0, "plate": 0.95},
    "blade":   {"cloth": 1.2, "mail": 0.85, "lamellar": 1.0, "plate": 0.85},
    "blunt":   {"cloth": 0.9, "mail": 1.1, "lamellar": 1.1, "plate": 1.2},
    "bow":     {"cloth": 1.1, "mail": 1.15, "lamellar": 0.9, "plate": 0.85},
    "gun":     {"cloth": 1.0, "mail": 1.1, "lamellar": 1.1, "plate": 1.0},
    "thrown":  {"cloth": 1.15, "mail": 1.0, "lamellar": 0.95, "plate": 0.9},
    "cannon":  {"cloth": 1.0, "mail": 1.0, "lamellar": 1.0, "plate": 1.05},
}

# ---------------------------------------------------------------- 配件（每小隊最多一種）
GEARS = {
    "none":        {"name": "無", "cost": 0, "weight": 0, "effects": {}},
    "hyoro":       {"name": "兵糧袋", "cost": 1, "weight": 0, "effects": {"army_food": 6}},
    "nidata":      {"name": "小荷駄", "cost": 3, "weight": 1, "effects": {"army_food": 18}, "needs": ["tech:logistics"]},
    "mino":        {"name": "蓑衣", "cost": 1, "weight": 0, "effects": {"cold_proof": True, "no_rain": True}},
    "nobori":      {"name": "軍旗", "cost": 1, "weight": 0, "effects": {"morale": 15}},
    "horagai":     {"name": "法螺貝", "cost": 1, "weight": 0, "effects": {"rally": 6, "morale": 5}},
    "jindaiko":    {"name": "陣太鼓", "cost": 2, "weight": 0, "effects": {"army_morale": 0.8}},
    "kemuridama":  {"name": "煙玉", "cost": 1, "weight": 0, "effects": {"pursuit_taken": 0.5, "flank": 1.15}},
    "makibishi":   {"name": "撒菱", "cost": 1, "weight": 0, "only": ["foot"], "effects": {"flank_taken": 0.6, "pursuit_taken": 0.7},
                    "needs": ["tech:ninjutsu", "trait:shinobi", "doctrine:shadow"]},
    "taketaba":    {"name": "竹束", "cost": 2, "weight": 1, "only": ["foot"], "effects": {"ranged_taken": 0.55}},
    "bohosaku":    {"name": "馬防柵", "cost": 2, "weight": 1, "only": ["foot"], "effects": {"barricade": True}},
    "hiya":        {"name": "火矢", "cost": 2, "weight": 0, "classes": ["bow"],
                    "effects": {"morale_damage": 1.2, "siege_mult": 2.0, "ignite": True}, "needs": ["tech:gunpowder"]},
    "hayago":      {"name": "早合", "cost": 3, "weight": 0, "classes": ["gun"], "effects": {"dealt": 1.25}, "needs": ["tech:hayago"]},
    "kappa":       {"name": "桐油雨具", "cost": 1, "weight": 0, "classes": ["gun", "bow", "thrown", "cannon"],
                    "effects": {"no_rain": True}},
    "hashigo":     {"name": "雲梯鉤繩", "cost": 2, "weight": 0, "only": ["foot"], "effects": {"siege_mult": 2.5}},
    "kusuribako":  {"name": "藥箱", "cost": 2, "weight": 0, "effects": {"wounded": 0.25}},
    "horo":        {"name": "母衣", "cost": 2, "weight": 0, "only": ["mounted"], "effects": {"ranged_taken": 0.7}},
    "umayoroi":    {"name": "馬鎧", "cost": 3, "weight": 1, "only": ["mounted"],
                    "effects": {"polearm_taken": 0.65, "gun_taken": 0.85}, "needs": ["tech:horsemanship"]},
}
for _table in (WEAPONS, ARMORS, GEARS):
    for _item in _table.values():
        _item.setdefault("needs", [])

# ---------------------------------------------------------------- 陣形（每支部隊一種，可每天免費更換，也可在會戰中變陣）
# beats：剋制的陣形，對它們造成的傷害 × TACTICS["formation_edge"]
FORMATIONS = {
    "gyorin":       {"name": "魚鱗", "effects": {"melee_dealt": 1.12}, "beats": ["kakuyoku", "koyaku"]},
    "kakuyoku":     {"name": "鶴翼", "effects": {"flank_dealt": 1.2, "ranged_dealt": 1.08, "melee_taken": 1.06},
                     "beats": ["hoshi", "engetsu", "haisui"]},
    "hoshi":        {"name": "鋒矢", "effects": {"charge_dealt": 1.25, "melee_taken": 1.08}, "beats": ["ganko", "choda"]},
    "ganko":        {"name": "雁行", "effects": {"ranged_dealt": 1.15, "melee_dealt": 0.92}, "beats": ["hoen", "gyorin"]},
    "hoen":         {"name": "方圓", "effects": {"taken": 0.88, "dealt": 0.92, "flank_taken": 0.7}, "beats": ["kurumagakari", "hoshi"]},
    "choda":        {"name": "長蛇", "effects": {"march": 1, "dealt": 0.88}, "beats": []},
    "engetsu":      {"name": "偃月", "effects": {"melee_dealt": 1.18, "flank_taken": 1.12}, "beats": ["gyorin", "hoen"],
                     "needs": ["tech:eight_formations"]},
    "koyaku":       {"name": "衡軛", "effects": {"taken": 0.92, "charge_taken": 0.8}, "beats": ["engetsu", "hoshi", "haisui"],
                     "needs": ["tech:eight_formations"]},
    "kurumagakari": {"name": "車懸", "effects": {"melee_dealt": 1.1, "tiring": 0.6, "ranged_dealt": 0.9},
                     "beats": ["kakuyoku", "ganko"], "needs": ["tech:eight_formations"]},
    "haisui":       {"name": "背水", "effects": {"desperate": 1.3, "morale_taken": 0.7, "taken": 1.05, "no_retreat": 1},
                     "beats": [], "needs": ["tech:retainers"]},
    "funazonae":    {"name": "船備", "effects": {"sea_dealt": 1.18, "sea_taken": 0.92, "land_dealt": 0.9}, "beats": [],
                     "needs": ["tech:navy", "doctrine:naval"]},
}
for _item in FORMATIONS.values():
    _item.setdefault("needs", [])
FORMATION_EFFECTS = {
    "melee_dealt": "近戰傷害 ×{v}", "ranged_dealt": "遠程傷害 ×{v}", "charge_dealt": "突擊傷害 ×{v}",
    "flank_dealt": "迂迴傷害 ×{v}", "dealt": "所有傷害 ×{v}", "taken": "受到傷害 ×{v}",
    "melee_taken": "受近戰傷害 ×{v}", "charge_taken": "受突擊傷害 ×{v}", "flank_taken": "受迂迴傷害 ×{v}",
    "morale_taken": "士氣損失 ×{v}", "tiring": "體力消耗 ×{v}", "march": "行軍速度 {v:+d}",
    "desperate": "以寡擊眾時所有傷害 ×{v}", "no_retreat": "不能撤退，敗北時追擊損失加倍", "sea_dealt": "海戰傷害 ×{v}", "sea_taken": "海戰受到傷害 ×{v}",
    "land_dealt": "陸戰傷害 ×{v}",
}

# ---------------------------------------------------------------- 天候與地形
# mods：傷害倍率；鍵可以是武器類別、動作或兵種類型
# fire：火計成功率；march：行軍路程倍率；sea：出海的風險（每日損失兵力與船的比例）；pursuit：敗軍被追擊的損失倍率
WEATHER = {
    "clear":    {"name": "晴", "mods": {}, "fire": 0.6, "march": 1.0, "sea": 0, "pursuit": 1.0},
    "cloudy":   {"name": "陰", "mods": {}, "fire": 0.45, "march": 1.0, "sea": 0, "pursuit": 1.0},
    "wind":     {"name": "強風", "mods": {"bow": 0.8, "thrown": 0.9}, "fire": 0.9, "march": 1.0, "sea": 0.01, "pursuit": 1.0},
    "rain":     {"name": "雨", "mods": {"gun": 0.3, "thrown": 0.5, "cannon": 0.5, "bow": 0.8}, "fire": 0.03, "march": 1.2, "sea": 0, "pursuit": 0.9},
    "fog":      {"name": "霧", "mods": {"gun": 0.7, "bow": 0.6, "thrown": 0.8, "cannon": 0.7, "flank": 1.25},
                 "fire": 0.3, "march": 1.05, "sea": 0, "pursuit": 0.6},
    "storm":    {"name": "暴風雨", "mods": {"gun": 0.1, "bow": 0.5, "thrown": 0.4, "cannon": 0.2, "charge": 0.85, "horse": 0.9},
                 "fire": 0.0, "march": 1.5, "sea": 0.12, "pursuit": 0.6},
    "snow":     {"name": "雪", "mods": {"horse": 0.85, "charge": 0.85, "gun": 0.8}, "fire": 0.15, "march": 1.3, "sea": 0, "pursuit": 0.8},
    "blizzard": {"name": "大雪", "mods": {"horse": 0.7, "charge": 0.7, "bow": 0.5, "gun": 0.4, "thrown": 0.6, "cannon": 0.4},
                 "fire": 0.0, "march": 1.8, "sea": 0.06, "pursuit": 0.55},
}
# 夜戰：看不清楚，遠程武器與騎馬都不利，繞後的人不容易被發現
NIGHT = {"bow": 0.65, "gun": 0.6, "thrown": 0.85, "cannon": 0.5, "horse": 0.85, "charge": 0.9, "flank": 1.2}
# width：戰場正面。攻擊者達到目標人數的第 1、2、3… 倍時的效率；越窄，人多的優勢越小
# cover：適合埋伏的程度；fire：火計成功率倍率；farm：農地倍率；pursuit：敗軍被追擊的損失倍率
TERRAIN = {
    "plain":    {"name": "平原", "mods": {"horse": 1.12, "charge": 1.05}, "width": [1.0, 0.85, 0.65], "cover": 0.1, "fire": 0.9, "farm": 1.2, "pursuit": 1.1},
    "hills":    {"name": "丘陵", "mods": {"bow": 1.08, "gun": 1.05, "horse": 0.95}, "width": [1.0, 0.75, 0.5], "cover": 0.35,
                 "fire": 1.0, "farm": 0.9, "pursuit": 1.0},
    "forest":   {"name": "森林", "mods": {"horse": 0.7, "bow": 0.8, "gun": 0.85, "cannon": 0.6, "shadow": 1.2, "flank": 1.15},
                 "width": [1.0, 0.6, 0.35], "cover": 0.6, "fire": 1.4, "farm": 0.6, "pursuit": 0.7},
    "mountain": {"name": "山地", "mods": {"horse": 0.7, "bow": 1.1, "gun": 1.1, "cannon": 0.8}, "width": [1.0, 0.55, 0.3],
                 "cover": 0.5, "fire": 1.0, "farm": 0.5, "pursuit": 0.75},
    "marsh":    {"name": "濕地", "mods": {"horse": 0.6, "heavy": 0.88, "light": 1.06, "charge": 0.75}, "width": [1.0, 0.6, 0.3],
                 "cover": 0.4, "fire": 0.6, "farm": 1.1, "pursuit": 0.9},
    "river":    {"name": "河川", "mods": {"charge": 0.8, "horse": 0.95, "bow": 1.05}, "width": [1.0, 0.7, 0.45], "cover": 0.2,
                 "fire": 0.7, "farm": 1.3, "pursuit": 1.25},
    "coast":    {"name": "海岸", "mods": {"bow": 1.05, "cannon": 1.1}, "width": [1.0, 0.8, 0.6], "cover": 0.15, "fire": 0.9, "farm": 0.8, "pursuit": 1.0},
    "pass":     {"name": "山道", "mods": {"horse": 0.75, "bow": 1.1, "gun": 1.1, "flank": 0.6}, "width": [1.0, 0.35, 0.1],
                 "cover": 0.65, "fire": 1.0, "farm": 0, "pursuit": 0.6},
    "sea":      {"name": "海上", "mods": {"horse": 0.35, "charge": 0.7, "flank": 0.6, "bow": 1.15, "gun": 1.15, "thrown": 1.3,
                                         "cannon": 1.4, "polearm": 0.85}, "width": [1.0, 0.7, 0.45], "cover": 0, "fire": 1.2, "farm": 0, "pursuit": 0.8},
}
SITES = [key for key in TERRAIN if key not in ("pass", "sea")]      # 城池所在地可能的地形
ROUGH, WET = ("mountain", "forest", "pass"), ("marsh", "river", "coast")

# ---------------------------------------------------------------- 會戰數值
ROWS = {"front": "前排", "wing": "側翼", "rear": "後排", "reserve": "預備"}
ACTIONS = {
    "attack":   "普通攻擊",
    "charge":   "突擊",
    "guard":    "堅守",
    "flank":    "迂迴",
    "volley":   "齊射",
    "skirmish": "游擊",
    "feint":    "佯退",
    "fire":     "火計",
    "rally":    "鼓舞",
    "shift":    "換排",
    "stand":    "死守",
    "retreat":  "撤退",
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
    "flank_blocked": 0.6,           # 敵方前面堅守的人夠多時，迂迴打後排的傷害
    "guard": 0.5,                   # 堅守時造成傷害
    "guard_melee_taken": 0.6,       # 堅守時受近戰傷害
    "guard_ranged_taken": 0.75,     # 堅守時受遠程傷害
    "guard_morale": 2,              # 堅守每回合恢復士氣
    "counter": 0.8,                 # 長柄堅守反擊突擊者的傷害（相對普通攻擊）
    "stumble": 0.3,                 # 小隊裡撞上長柄（或追擊佯退）的人達到這個比例，整隊才會混亂
    "counter_ranged": 0.5,          # 靠馬防柵反擊的弓、鐵砲、投擲、砲手，反擊再乘上此值（視為持素槍）
    "volley": 1.6,                  # 齊射造成傷害（下一回合要重新裝填）
    "volley_shock": 3,              # 齊射命中的額外士氣打擊
    "skirmish": 0.75,               # 游擊造成傷害
    "skirmish_taken": 0.5,         # 游擊時受到傷害
    "feint_taken": 0.75,            # 佯退時受到傷害
    "disorder_dealt": 0.75,         # 混亂的小隊造成傷害
    "disorder_taken": 1.3,          # 混亂的小隊受到傷害
    "fire": 0.6,                    # 火計造成傷害
    "burn_loss": 0.03,              # 起火的小隊每回合損失兵力
    "burn_morale": 6,               # 起火的小隊每回合損失士氣
    "burn_rounds": 2,               # 起火持續回合數
    "rally": 8,                     # 鼓舞為同部隊的小隊恢復的士氣
    "exposed_taken": 1.15,          # 換排或鼓舞時受到傷害
    "regroup_taken": 1.12,          # 變陣的回合受到傷害
    "envelop": 1.2,                 # 側翼包抄敵方後排的傷害
    "cornered": 0.75,               # 開戰時戰力不到敵方的這個比例，就算以寡擊眾
    "hollow_taken": 1.15,           # 中央空虛的一方受到傷害
    "formation_edge": 1.1,          # 陣形相剋的傷害
    "surprise_taken": 1.25,         # 被奇襲的一方第 1 回合受到傷害
    "surprise_morale": 10,          # 被奇襲的一方開戰時損失士氣
    "blind_taken": 1.5,             # 敵情不明、對方卻看得清我方時，最初幾回合受到傷害
    "blind_rounds": 3,
    "shock_size": 0.5,              # 額外士氣打擊達到全額所需的攻擊方人數（相對目標人數）
    "rout_shock": 25,               # 我軍全數潰逃時對應的士氣損失，依潰逃人數比例計
    "tired": 0.7,                   # 體力歸零時造成傷害的倍率（體力 100 時為 1，按比例）
    "reserve_rest": 12,             # 預備隊每回合恢復體力
    "reserve_morale": 3,            # 預備隊每回合恢復士氣
    "retreat_taken": 1.35,          # 撤退的回合背對敵軍，受到傷害
    "retreat_morale": 15,           # 奉命撤退的小隊損失士氣
    "retreat_shock": 15,            # 我軍全數撤退時對應的士氣損失，留下的小隊依撤退人數比例承受
    "pursuit_routed": 0.25,         # 戰敗後，潰逃的小隊被同樣多、同樣快的敵軍追擊的損失
    "pursuit_withdrawn": 0.16,      # 同上，奉命撤退的小隊
    "pursuit_max": 2.5,             # 追擊強度（追兵對敗兵的人數比 × 速度比平方 × 體力）的上限
    "pursuit_wing": 1.2,            # 勝方側翼人數夠多時追擊損失的倍率：退路被包抄
    "pursuit_cap": 0.8,             # 追擊損失的上限
    "pursuit_head": 0.4,            # 殿軍每多撐一回合，先離開的小隊被追擊的損失再乘上此值
    "rearguard": 0.2,               # 殿軍人數達到敵軍的這個比例才有全額掩護，不足則按比例減少
    "stand": 1.1,                   # 死守造成傷害
    "stand_taken": 0.85,            # 死守時受到傷害
    "stand_share": 0.35,            # 死守的人數不能超過我軍開戰人數的這個比例
    "stand_cover": 2,               # 死守的小隊當殿軍時，一人抵幾人
    "stand_doom": 0.9,              # 會戰打輸時，死守的小隊損失的比例
    "rout_morale": 0.15,            # 潰逃小隊戰後的最低士氣比例
    "victory_morale": 10,           # 勝方小隊戰後恢復士氣
}
# 每個動作每回合消耗的體力
STAMINA = {"attack": 5, "charge": 12, "flank": 10, "guard": 2, "volley": 5, "skirmish": 8, "feint": 7, "fire": 5,
           "rally": 0, "shift": 4, "stand": 5, "retreat": 4, "wait": 0, "reload": 1}
