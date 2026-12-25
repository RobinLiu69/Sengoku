"""國家層面的資料：四季、城格、特產、建築、文明樹、家風、大將、船艦、道路、外交與調略。

各國的加成（BONUSES）一律用「加總」計算：來自家風、已研究的技術與大將的同名加成直接相加。
要新增技術或建築，只需在表格加一筆資料，再執行 `python sengoku.py docs` 更新 README。
"""

REALM = {
    "research": 8,             # 每國每日基本研究點
    "tax": {                   # 稅率：收入與兵糧倍率、每日民忠變化
        "light": {"name": "輕稅", "rate": 0.8, "loyalty": 1.0},
        "normal": {"name": "常稅", "rate": 1.0, "loyalty": 0.0},
        "heavy": {"name": "重稅", "rate": 1.25, "loyalty": -1.5},
    },
    "loyalty": {"neutral": 60, "home": 90, "captured": 35, "recover": 0.8, "goal": 75,   # 每日往 goal 回升 recover
                "floor": 0.4,           # 民忠 0 時的收入倍率，100 時為 1
                "revolt": 15, "chance": 0.06},                                           # 低於 revolt 時每日發生一揆的機率
    "trade": {"buy": 1.3, "sell": 0.6, "daily": 1500},       # 每單位米的買賣價（金），以及每日買賣上限
    "farm": {"base": 20, "recruit": 0.25},                    # 城的農產 = (base + 徵兵上限 × recruit) × 地形 × 城格
    "repair": 0.05,                                           # 沒有被他國部隊控制時，每日修復的城防比例
    "captured_defense": 0.5,                                  # 攻下城池後剩餘的城防比例
    "max_leaders": 3,                                         # 大將人數上限（另有加成）
    "leader_cost": 400,                                       # 任命大將的費用
    "leader_level": {"max": 5, "exp": 30, "step": 0.25},      # 升級所需經驗 = exp × 等級；每級讓大將效果增加 step
    "leader_death": 0.1,                                      # 敗戰時大將陣亡的機率
    "hire": 0.5,                                              # 雇船渡海，每人每次的費用
    "sea_speed": 4,                                           # 海上基本速度
    "plots": 1,                                               # 每國每日調略次數
    "envoy_days": 5,                                          # 外交提議的有效天數
    "pact_days": [10, 120],                                   # 盟約天數的範圍
    "break_notice": 5,                                        # 片面毀約後，盟約再維持幾天
    "break_loyalty": 8,                                       # 片面毀約時，自己所有城池損失的民忠
    "max_pacts": {"truce": 3, "alliance": 1},                 # 每國同時擁有的盟約數上限
    "hegemon": 0.4,                                           # 擁有全國這個比例的城池後，成為天下公敵，所有盟約失效
    "prestige": {"start": 50, "drift": 0.3,                   # 威信 0~100，每日往基準值回復 drift
                 "win": 3, "lose": -4, "evade": -1,           # 會戰勝敗與避戰（依敵我規模調整）
                 "take": 1, "fallen": -2, "home": -10, "break": -15, "turned": -3,     # 攻下敵城、失城、失去居城、毀約、城池被勸降
                 "capital": 0.5,                              # 領有京都，每天增加
                 "loyalty": 0.008, "morale": 0.1, "plot": 0.003, "persuade": 0.006},   # 與 50 每差 1 點：每日民忠、士氣上限、調略與勸降成功率
    "blockade": {"cut": 0.5, "toll": 0.3, "scale": 300},      # 海上封鎖：港口城減少的收入、封鎖方抽得的比例、達到全額所需人數
    "flood": {"cost": 100, "scale": 4, "base": 400, "most": 0.34, "rain": 1.5, "stores": 3, "defense": 0.06, "morale": 12,
              "drown": 0.12, "spoil": 0.5},                   # 水攻：每日花費、堤防進度、淹水後每天的影響；潰堤灌城那天淹死的守軍、泡爛的存糧
    "mine": {"power": 2.0, "collapse": 0.01, "most": 0.4},    # 坑道：黑鍬眾的攻城力倍率、每日損失、每天最多挖垮城防上限的比例
    "intel": {
        "courier": 25,                                        # 使番一天跑的路程：每滿一天的路程，報告與軍令就晚一天
        "max_delay": 6, "siege": 2,                           # 最多晚幾天（被包圍的城也是）；居城被包圍時全部再晚幾天
        "blur": 0.35, "typical": 1.7,                         # 遠望人數的誤差；估計戰力時每名士兵的戰力
        "scouts": 30, "screen": 0.5, "spot": 0.5,             # 部隊裡有這麼多早馬或忍者，才算有斥候；遇敵時少於對方斥候的這個比例就被驅離；識破埋伏的機率
        "fresh": 30, "unknown": {"siege": 0.5, "plot": 0.2},          # 城內情況幾天內探過才算探明；沒有探明的他國城池，攻城力與調略成功率的扣減
        "intercept": 0.08, "intercept_max": 0.4,              # 軍令途經每座敵城被截獲的機率、上限
        "move": {"cost": 500, "days": 20, "loyalty": 50},     # 遷移居城：費用、間隔天數、民忠要求
        "spy": {"limit": 4, "per": 6, "speed": 12,            # 細作：人數上限（每有幾座城再多 1 人）、一天的路程；各種任務的費用見 MISSIONS
                "chance": 0.85, "ninja": 0.25,                # 抵達時的成功率；城內有對方忍者時的扣減
                "risk": 0.015, "alert": 0.15,                 # 在城內每天被發現的機率、對方每點警戒增加的機率；再乘上任務的風險
                "turn": 0.25, "lie": [0.5, 1.8],              # 被捕後遭收買的機率；假情報把數字縮小或誇大的倍率
                "plot": 0.2, "roots": 30, "trace": 0.15},      # 城內有細作時調略成功率的加成；經營滿這麼多天，任務效果加倍；破壞與離間每天留下痕跡的機率
        "forge": {"men": [200, 4000], "days": 6, "most": 12}, # 偽報：可以虛報的人數、持續天數、一國同時最多信幾支
        "decoy": 50,                                          # 發一道假軍令的費用
    },
}

# 國家加成的說明；{v} 為百分比，{n} 為數值
BONUSES = {
    "income": "收入 {v}", "farm": "農產 {v}", "recruit": "徵兵上限 {v}", "upkeep": "軍餉 {v}", "research": "研究點 {v}",
    "build_cost": "建築費用 {v}", "ship_cost": "造船費用 {v}", "horse_cost": "騎馬兵種費用 {v}", "gun_cost": "鐵砲與砲的小隊費用 {v}",
    "training": "新兵練度 {n}", "loyalty": "每日民忠 {n}", "siege": "攻城力 {v}", "defense": "城防上限 {v}",
    "wounded": "傷兵歸隊比例 {v}", "food": "兵糧上限 {n} 天", "plot": "調略成功率 {v}", "highway": "街道行軍速度 {v}",
    "sea": "海戰傷害 {v}", "sail": "海上速度 {n}", "leaders": "大將人數上限 {n}", "port_income": "港口城收入 {v}",
    "mine_income": "金銀山收入 {v}", "morale": "士氣上限 {n}", "stores": "城的存糧 {n} 天", "storm": "強攻損失 {v}",
    "polearm": "長柄傷害 {v}", "blade": "刀劍傷害 {v}", "blunt": "打擊傷害 {v}", "bow": "弓傷害 {v}", "gun": "鐵砲傷害 {v}",
    "cannon": "砲傷害 {v}", "horse": "騎馬兵種傷害 {v}", "taken": "受到傷害 {v}",
    "persuade": "勸降成功率 {v}", "works": "築陣與堤防進度 {v}", "retreat": "敗退時被追擊損失 {v}", "prestige": "威信基準 {n}",
    "night": "夜襲成功率 {v}", "truces": "停戰國數上限 {n}",
    "courier": "使番速度 {v}", "spies": "細作人數上限 {n}", "watch": "識破與收買敵方細作的機率 {v}",
}

# ---------------------------------------------------------------- 四季與各地氣候
# farm：農產倍率（四季平均為 1）；temp：平均氣溫；rain：雨、暴風雨的相對頻率
SEASONS = {
    "spring": {"name": "春", "farm": 0.6, "temp": 13, "weather": {"clear": 45, "cloudy": 25, "wind": 10, "rain": 14, "fog": 6}},
    "summer": {"name": "夏", "farm": 0.8, "temp": 30, "weather": {"clear": 42, "cloudy": 18, "wind": 5, "rain": 28, "fog": 3, "storm": 4}},
    "autumn": {"name": "秋", "farm": 2.2, "temp": 16, "weather": {"clear": 42, "cloudy": 20, "wind": 12, "rain": 12, "fog": 7, "storm": 7}},
    "winter": {"name": "冬", "farm": 0.4, "temp": 1, "weather": {"clear": 42, "cloudy": 28, "wind": 14, "rain": 12, "fog": 4}},
}
# temp：與全國平均的氣溫差；snow：冬季降雪（占雨天與陰天轉為雪的比例）；typhoon：暴風雨頻率倍率
CLIMATES = {
    "kyushu":   {"name": "九州", "temp": 3, "snow": 0.05, "typhoon": 1.8},
    "shikoku":  {"name": "四國", "temp": 2, "snow": 0.05, "typhoon": 1.6},
    "chugoku":  {"name": "中國", "temp": 1, "snow": 0.2, "typhoon": 1.0},
    "kinai":    {"name": "近畿", "temp": 0, "snow": 0.2, "typhoon": 1.0},
    "hokuriku": {"name": "北陸", "temp": -1, "snow": 0.9, "typhoon": 0.6},
    "tokai":    {"name": "東海", "temp": 2, "snow": 0.05, "typhoon": 1.3},
    "koshin":   {"name": "甲信", "temp": -4, "snow": 0.6, "typhoon": 0.4},
    "kanto":    {"name": "關東", "temp": 1, "snow": 0.15, "typhoon": 1.0},
    "ou":       {"name": "奧羽", "temp": -3, "snow": 0.8, "typhoon": 0.5},
    "mutsu":    {"name": "陸奧", "temp": -6, "snow": 1.0, "typhoon": 0.4},
    "ezo":      {"name": "蝦夷", "temp": -9, "snow": 1.0, "typhoon": 0.2},
}
HARVESTS = {"rich": {"name": "豐收", "farm": 1.35, "weight": 20}, "normal": {"name": "平年", "farm": 1.0, "weight": 60},
            "poor": {"name": "凶作", "farm": 0.6, "weight": 20}}

# ---------------------------------------------------------------- 道路
# terrain：在此路上交戰時的地形；march：行軍路程倍率；weather：天候拖慢行軍的程度（1=完整影響）
ROUTES = {
    "highway": {"name": "街道", "terrain": "plain", "march": 1.0, "weather": 0.4},
    "road":    {"name": "道路", "terrain": "plain", "march": 1.0, "weather": 1.0},
    "forest":  {"name": "林道", "terrain": "forest", "march": 1.05, "weather": 1.0},
    "river":   {"name": "渡河道", "terrain": "river", "march": 1.05, "weather": 1.3},
    "pass":    {"name": "山道", "terrain": "pass", "march": 1.15, "weather": 1.6},
    "sea":     {"name": "海路", "terrain": "sea", "march": 1.0, "weather": 0},
}

# ---------------------------------------------------------------- 城格
# income/farm/defense：基本值倍率；slots：建築格數；wall：城防全滿時守城方少受的傷害
# storm：強攻一天的損失比例；cannon：砲攻城力倍率；stores：被包圍時可撐的天數
CASTLES = {
    "flat":     {"name": "平城", "income": 1.15, "farm": 1.1, "defense": 0.9, "slots": 4, "wall": 0.3, "storm": 0.03, "cannon": 1.25, "stores": 12},
    "hilltop":  {"name": "平山城", "income": 1.0, "farm": 1.0, "defense": 1.15, "slots": 4, "wall": 0.4, "storm": 0.045, "cannon": 1.0, "stores": 14},
    "mountain": {"name": "山城", "income": 0.9, "farm": 0.8, "defense": 1.2, "slots": 3, "wall": 0.5, "storm": 0.07, "cannon": 0.6, "stores": 10},
    "water":    {"name": "水城", "income": 1.1, "farm": 1.1, "defense": 1.1, "slots": 4, "wall": 0.42, "storm": 0.06, "cannon": 0.9, "stores": 18},
    "fortress": {"name": "要塞", "income": 0.9, "farm": 0.8, "defense": 1.3, "slots": 3, "wall": 0.55, "storm": 0.08, "cannon": 0.75, "stores": 20},
    "capital":  {"name": "京", "income": 1.2, "farm": 1.0, "defense": 1.0, "slots": 5, "wall": 0.25, "storm": 0.03, "cannon": 1.3, "stores": 8, "research": 5},
    "port":     {"name": "港町", "income": 1.2, "farm": 0.8, "defense": 0.85, "slots": 4, "wall": 0.3, "storm": 0.03, "cannon": 1.2, "stores": 15},
    "temple":   {"name": "寺內町", "income": 1.05, "farm": 0.9, "defense": 1.0, "slots": 3, "wall": 0.38, "storm": 0.05, "cannon": 1.0, "stores": 14, "loyalty": 0.5},
    "manor":    {"name": "館", "income": 0.95, "farm": 1.15, "defense": 0.7, "slots": 3, "wall": 0.2, "storm": 0.02, "cannon": 1.4, "stores": 8},
}

# ---------------------------------------------------------------- 特產
# discount：["kind" 兵種類型 / "class" 武器類別 / "unit" 兵種, 清單, 倍率]
TRAITS = {
    "none":     {"name": "無", "desc": "—"},
    "market":   {"name": "商都", "desc": "基本收入高；可徵募傾奇者"},
    "mine":     {"name": "金銀山", "desc": "基本收入高；研究灰吹法後再提高"},
    "capital":  {"name": "京", "desc": "全國收入最高；我軍駐留時士氣每日回滿", "rest": 1000},
    "horse":    {"name": "牧場", "desc": "徵募騎馬兵種 ×0.8；可徵募流鏑馬", "discount": ["kind", ["horse"], 0.8]},
    "gunsmith": {"name": "鐵砲鍛冶", "desc": "不必研究就能徵募鐵砲眾與火繩銃；鐵砲小隊 ×0.8", "discount": ["class", ["gun", "cannon"], 0.8]},
    "temple":   {"name": "寺社", "desc": "可徵募僧兵、一揆眾、山伏，僧兵與一揆眾 ×0.8；我軍駐留時士氣每日回滿", "rest": 1000,
                 "discount": ["unit", ["sohei", "ikko"], 0.8]},
    "granary":  {"name": "穀倉", "desc": "農產 ×1.4", "farm": 1.4},
    "lumber":   {"name": "木材", "desc": "在此建築與造船費用 ×0.75", "build": 0.75},
    "shinobi":  {"name": "忍里", "desc": "不必研究就能徵募忍者與忍具，忍者 ×0.8", "discount": ["unit", ["ninja"], 0.8]},
    "nanban":   {"name": "南蠻貿易", "desc": "收入 ×1.25；每日 +3 研究點", "income": 1.25, "research": 3},
}

# ---------------------------------------------------------------- 建築（每座城同時只能蓋一種，格數由城格決定）
BUILDINGS = {
    "market":    {"name": "市集", "cost": 600, "days": 10, "effects": {"income": 0.3}},
    "paddy":     {"name": "新田", "cost": 500, "days": 10, "effects": {"farm": 0.35}},
    "granary":   {"name": "米倉", "cost": 350, "days": 8, "effects": {"stores": 12, "farm": 0.1}},
    "barracks":  {"name": "兵營", "cost": 600, "days": 10, "effects": {"recruit": 0.6}},
    "dojo":      {"name": "道場", "cost": 600, "days": 10, "effects": {"training": 25}},
    "stable":    {"name": "馬場", "cost": 700, "days": 12, "effects": {"horse_cost": -0.15}},
    "smithy":    {"name": "鍛冶場", "cost": 800, "days": 12, "effects": {"kit_cost": -0.12}, "needs": ["smithing"]},
    "gunworks":  {"name": "鐵砲工房", "cost": 1100, "days": 14, "effects": {"gun_cost": -0.2}, "needs": ["tanegashima"]},
    "school":    {"name": "學問所", "cost": 700, "days": 12, "effects": {"research": 4}},
    "shrine":    {"name": "寺社", "cost": 450, "days": 8, "effects": {"loyalty": 1.0, "rest": 25}},
    "office":    {"name": "奉行所", "cost": 500, "days": 10, "effects": {"loyalty": 0.5, "guard": 0.35}},
    "beacon":    {"name": "烽火台", "cost": 200, "days": 5, "effects": {"vision": 1}},
    "shijo":     {"name": "支城", "cost": 700, "days": 12, "effects": {"militia": 150}, "needs": ["masonry"]},
    "yagura":    {"name": "櫓", "cost": 500, "days": 10, "effects": {"wall": 0.06, "shoot": 0.012}},
    "moat":      {"name": "水堀", "cost": 600, "days": 12, "effects": {"resist": 0.2, "storm": 0.5}},
    "walls":     {"name": "石垣", "cost": 900, "days": 14, "effects": {"defense": 0.5, "wall": 0.04}, "needs": ["masonry"]},
    "keep":      {"name": "天守", "cost": 2400, "days": 24, "effects": {"defense": 0.6, "loyalty": 0.5, "wall": 0.05},
                  "needs": ["tenshu"]},
    "harbor":    {"name": "船塢", "cost": 700, "days": 12, "effects": {"income": 0.2, "ship_cost": -0.2}, "port": True},
}
BUILDING_EFFECTS = {
    "income": "收入 {v}", "farm": "農產 {v}", "stores": "存糧 {n} 天", "recruit": "徵兵上限 {v}",
    "training": "此城新兵練度 {n}，駐軍每日練度 +1", "horse_cost": "在此徵募騎馬兵種 {v}",
    "kit_cost": "在此徵募所有兵種 {v}", "gun_cost": "在此徵募鐵砲與砲的小隊 {v}", "research": "每日研究點 {n}",
    "loyalty": "每日民忠 {n}", "rest": "駐軍每日士氣恢復 {n}", "guard": "敵方調略成功率 -{p}", "vision": "視野 {n} 城",
    "wall": "守城方少受傷害 {v}", "militia": "地侍守城，相當於戰力 {n} 的守軍（依民忠）", "shoot": "攻城的敵軍每日損失 {p}", "resist": "受到的攻城力 -{p}",
    "storm": "強攻的敵軍損失 {v}", "defense": "城防上限 {v}", "ship_cost": "造船費用 {v}",
}

# ---------------------------------------------------------------- 文明樹
# needs：前置技術（全部都要）；cost：研究點；effects：國家加成；unlock 由 catalog 與本檔的 needs 自動推得
BRANCHES = {"economy": "農商", "arms": "武備", "fire": "火器", "tactics": "兵學", "fort": "築城", "naval": "水軍"}
TECHS = {
    "irrigation":  {"name": "灌溉", "branch": "economy", "cost": 100, "needs": [], "effects": {"farm": 0.15}},
    "rakuichi":    {"name": "樂市樂座", "branch": "economy", "cost": 120, "needs": [], "effects": {"income": 0.12}},
    "denma":       {"name": "傳馬制", "branch": "economy", "cost": 160, "needs": ["rakuichi"], "effects": {"highway": 0.3, "courier": 0.4}},
    "kenchi":      {"name": "檢地", "branch": "economy", "cost": 260, "needs": ["irrigation"], "effects": {"income": 0.1, "farm": 0.1}},
    "mining":      {"name": "灰吹法", "branch": "economy", "cost": 240, "needs": ["rakuichi"], "effects": {"mine_income": 0.6, "income": 0.04}},
    "medicine":    {"name": "金創醫術", "branch": "economy", "cost": 220, "needs": ["irrigation"], "effects": {"wounded": 0.12}},
    "logistics":   {"name": "兵站", "branch": "economy", "cost": 320, "needs": ["denma"], "effects": {"food": 6}},
    "heino":       {"name": "兵農分離", "branch": "economy", "cost": 600, "needs": ["kenchi", "retainers"],
                    "effects": {"upkeep": -0.25, "training": 15, "recruit": 0.25}},

    "spear_wall":  {"name": "槍衾", "branch": "arms", "cost": 100, "needs": [], "effects": {"polearm": 0.04}},
    "smithing":    {"name": "鍛造", "branch": "arms", "cost": 120, "needs": [], "effects": {}},
    "heavy_bow":   {"name": "強弓", "branch": "arms", "cost": 180, "needs": ["smithing"], "effects": {"bow": 0.05}},
    "swordsmith":  {"name": "名刀匠", "branch": "arms", "cost": 220, "needs": ["smithing"], "effects": {"blade": 0.05}},
    "horsemanship": {"name": "馬術調練", "branch": "arms", "cost": 220, "needs": ["spear_wall"], "effects": {"horse": 0.05}},
    "tosei":       {"name": "當世具足", "branch": "arms", "cost": 380, "needs": ["smithing"], "effects": {}},
    "nanban_armor": {"name": "南蠻具足", "branch": "arms", "cost": 560, "needs": ["tosei", "tanegashima"], "effects": {"taken": -0.03}},

    "tanegashima": {"name": "鐵砲傳來", "branch": "fire", "cost": 200, "needs": ["smithing"], "effects": {}},
    "gunpowder":   {"name": "火藥調合", "branch": "fire", "cost": 240, "needs": ["smithing"], "effects": {}},
    "hayago":      {"name": "早合", "branch": "fire", "cost": 360, "needs": ["tanegashima"], "effects": {}},
    "ozutsu":      {"name": "大筒", "branch": "fire", "cost": 420, "needs": ["tanegashima", "gunpowder"], "effects": {"siege": 0.1}},
    "volley":      {"name": "三段擊", "branch": "fire", "cost": 560, "needs": ["hayago", "drill"], "effects": {"gun": 0.12}},
    "kunikuzushi": {"name": "國崩", "branch": "fire", "cost": 680, "needs": ["ozutsu"], "effects": {"cannon": 0.1}},

    "drill":       {"name": "調練", "branch": "tactics", "cost": 100, "needs": [], "effects": {"training": 12}},
    "retainers":   {"name": "旗本", "branch": "tactics", "cost": 220, "needs": ["drill"], "effects": {"morale": 5}},
    "eight_formations": {"name": "八陣圖", "branch": "tactics", "cost": 260, "needs": ["drill"], "effects": {}},
    "kuribiki":    {"name": "繰引", "branch": "tactics", "cost": 240, "needs": ["drill"], "effects": {"retreat": -0.25}},
    "ninjutsu":    {"name": "忍術", "branch": "tactics", "cost": 180, "needs": [], "effects": {"plot": 0.1, "night": 0.05, "spies": 2, "watch": 0.1}},
    "envoys":      {"name": "取次", "branch": "tactics", "cost": 260, "needs": ["ninjutsu"], "effects": {"persuade": 0.1, "truces": 1}},
    "intrigue":    {"name": "調略", "branch": "tactics", "cost": 340, "needs": ["ninjutsu"], "effects": {"plot": 0.2, "loyalty": 0.3}},
    "council":     {"name": "軍評定", "branch": "tactics", "cost": 420, "needs": ["retainers", "eight_formations"], "effects": {"leaders": 3, "taken": -0.03}},

    "masonry":     {"name": "穴太眾", "branch": "fort", "cost": 120, "needs": [], "effects": {"defense": 0.1}},
    "siegecraft":  {"name": "攻城術", "branch": "fort", "cost": 220, "needs": ["masonry"], "effects": {"siege": 0.25, "storm": -0.2}},
    "civil":       {"name": "土木普請", "branch": "fort", "cost": 200, "needs": ["masonry"], "effects": {"works": 0.5, "build_cost": -0.1}},
    "sogamae":     {"name": "總構", "branch": "fort", "cost": 340, "needs": ["masonry"], "effects": {"defense": 0.25, "stores": 6}},
    "tenshu":      {"name": "天守閣", "branch": "fort", "cost": 520, "needs": ["sogamae"], "effects": {"loyalty": 0.4}},

    "navy":        {"name": "水軍法", "branch": "naval", "cost": 120, "needs": [], "effects": {"sea": 0.05}},
    "shuinsen":    {"name": "朱印船", "branch": "naval", "cost": 300, "needs": ["navy", "rakuichi"], "effects": {"port_income": 0.35}},
    "atake":       {"name": "安宅船", "branch": "naval", "cost": 340, "needs": ["navy"], "effects": {"sea": 0.05}},
    "tekko":       {"name": "鐵甲船", "branch": "naval", "cost": 600, "needs": ["atake", "ozutsu"], "effects": {"sea": 0.1}},
}

# ---------------------------------------------------------------- 家風（build() 時選一種，整場不變）
DOCTRINES = {
    "martial":  {"name": "武勇", "desc": "精兵主義", "effects": {"training": 25, "blade": 0.07, "polearm": 0.07}},
    "horse":    {"name": "騎馬", "desc": "騎馬兵種便宜而強，行軍與傳令迅速", "effects": {"horse_cost": -0.2, "horse": 0.08, "highway": 0.3, "courier": 0.3}, "techs": ["horsemanship"]},
    "firearms": {"name": "鐵砲", "desc": "開局就會鍛造與鐵砲", "effects": {"gun_cost": -0.1}, "techs": ["smithing", "tanegashima"]},
    "commerce": {"name": "重商", "desc": "以錢養兵", "effects": {"income": 0.25, "port_income": 0.2}},
    "agrarian": {"name": "農政", "desc": "糧多兵多", "effects": {"farm": 0.25, "recruit": 0.25, "loyalty": 0.3}},
    "faith":    {"name": "宗門", "desc": "任何城都能徵募僧兵與一揆眾", "effects": {"loyalty": 0.7, "morale": 8}},
    "shadow":   {"name": "諜報", "desc": "任何城都能徵募忍者，擅長諜報、調略與夜襲", "effects": {"plot": 0.2, "night": 0.05, "spies": 2, "watch": 0.1}},
    "naval":    {"name": "水軍", "desc": "開局擁有船隊", "effects": {"ship_cost": -0.25, "sea": 0.12, "sail": 1, "port_income": 0.15},
                 "techs": ["navy"], "ships": {"sekibune": 4}},
    "builder":  {"name": "築城", "desc": "建築便宜、城堅固", "effects": {"build_cost": -0.2, "defense": 0.15, "siege": 0.05}},
    "scholar":  {"name": "學問", "desc": "研究較快", "effects": {"research": 0.4}},
    "court":    {"name": "名門", "desc": "家格高，擅長勸降與外交", "effects": {"prestige": 10, "persuade": 0.05, "truces": 1, "leaders": 1}},
}

# ---------------------------------------------------------------- 大將（每支部隊一位，等級會隨會戰提升）
# battle：會戰中的效果（鍵同 catalog.EFFECTS 與 FORMATION_EFFECTS）；其餘鍵由各規則使用
LEADERS = {
    "fierce":   {"name": "猛將", "valor": 5, "desc": "近戰傷害 ×1.08、突擊傷害 ×1.1", "battle": {"melee_dealt": 1.08, "charge_dealt": 1.1}},
    "steadfast": {"name": "守將", "valor": 3, "desc": "受到傷害 ×0.93", "battle": {"taken": 0.93}},
    "rider":    {"name": "騎將", "valor": 4, "desc": "騎馬兵種傷害 ×1.1、全騎馬部隊速度 +1", "battle": {"horse_dealt": 1.1}, "ride": 1},
    "marksman": {"name": "砲術家", "valor": 2, "desc": "遠程傷害 ×1.09", "battle": {"ranged_dealt": 1.09}},
    "schemer":  {"name": "智將", "valor": 1, "desc": "不會被奇襲或佯退所騙；火計成功率 ×1.4；埋伏更難識破", "battle": {}, "cunning": True},
    "admiral":  {"name": "水將", "valor": 3, "desc": "海戰傷害 ×1.2、海上速度 +1", "battle": {"sea_dealt": 1.2}, "sail": 1},
    "sapper":   {"name": "築城名手", "valor": 1, "desc": "攻城力 +30%、強攻損失 -30%", "battle": {}, "siege": 0.3, "storm": -0.3},
    "beloved":  {"name": "仁將", "valor": 2, "desc": "士氣損失 ×0.85、傷兵歸隊 +10%", "battle": {"morale_taken": 0.85}, "wounded": 0.1},
    "rearguard": {"name": "殿將", "valor": 3, "desc": "我軍敗退時，被追擊的損失 -40%", "battle": {}, "cover": 0.4},
    "raider":   {"name": "夜討名手", "valor": 4, "desc": "夜襲成功率 +15%；迂迴傷害 ×1.1", "battle": {"flank_dealt": 1.1}, "night": 0.15},
    "envoy":    {"name": "外交僧", "valor": 0, "desc": "全國勸降成功率 +12%、調略成功率 +10%（同類大將不疊加）", "battle": {}, "persuade": 0.12, "plot": 0.1},
}
SURNAMES = ("佐久", "真山", "鬼庭", "柿崎", "山縣", "馬淵", "內藤", "高阪", "原田", "鳥居", "本多", "榊原", "井上", "酒井", "蜂須", "前野",
            "黑川", "竹中", "藤堂", "加賀", "片倉", "留守", "直江", "甘粕", "宇佐", "島崎", "長曾", "吉弘", "高橋", "立花", "小早", "吉良",
            "清水", "蒲生", "柴山", "丹羽", "瀧川", "可兒", "渡邊", "赤井", "大谷", "石川", "鍋島", "新納", "種子", "伊集", "九鬼", "村上")
GIVENS = ("信盛", "昌景", "景家", "長政", "忠勝", "康政", "直政", "元忠", "正勝", "孝高", "重治", "高虎", "清正", "景綱", "政景", "兼續",
          "定滿", "清興", "親直", "鑑理", "紹運", "宗茂", "隆景", "元春", "宗治", "氏鄉", "勝重", "長秀", "一益", "吉長", "守綱", "直次",
          "吉繼", "數正", "直茂", "忠元", "時堯", "忠棟", "嘉隆", "武吉", "義弘", "通康", "昌信", "虎綱", "幸隆", "昌幸", "信綱", "盛次")

# ---------------------------------------------------------------- 船艦（國家統一調度；出海時自動配給，優先用好船）
SHIPS = {
    "kobaya":    {"name": "小早", "cost": 150, "crew": 40, "speed": 2, "attack": 1.0, "defense": 0.9, "needs": []},
    "sekibune":  {"name": "關船", "cost": 450, "crew": 90, "speed": 1, "attack": 1.2, "defense": 1.15, "needs": ["navy"]},
    "atakebune": {"name": "安宅船", "cost": 1100, "crew": 160, "speed": 0, "attack": 1.45, "defense": 1.5, "needs": ["atake"]},
    "tekkosen":  {"name": "鐵甲船", "cost": 2200, "crew": 180, "speed": -1, "attack": 1.7, "defense": 2.1, "needs": ["tekko"], "fireproof": True},
}
HIRED = {"name": "雇船", "speed": 0, "attack": 0.8, "defense": 0.75}

# ---------------------------------------------------------------- 部隊的行軍方式與攻城方式
PACES = {
    "normal": {"name": "常行", "desc": "一般行軍"},
    "forced": {"name": "強行軍", "desc": "速度 ×1.5，但每天士氣 -6，會戰開始時體力只有 60", "speed": 1.5, "morale": 6, "stamina": 60},
    "fortify": {"name": "築陣", "desc": "原地挖壕立柵（在路上、敵城下都可以），三天完成。被攻擊時少受 20% 傷害，圍攻效率降低三成；移動後作廢，主動攻擊時無效",
                "speed": 0},
    "patrol": {"name": "巡航", "desc": "在海路中途下錨封鎖兩端的港口：敵方港口收入最多減半，並抽取帆別錢。要全隊搭乘自己的船"},
    "ambush": {"name": "埋伏", "desc": "原地不動（在路上也可以）。地形掩蔽 0.3 以上時敵軍看不見，且主動攻擊時為奇襲", "speed": 0},
}
# 虛實：敵人從遠處估計這支部隊時，人數看起來是實際的幾倍；要多立旗幟或隱藏炊煙，所以走得慢些
GUISES = {
    "true":  {"name": "如實", "desc": "不做掩飾", "seems": 1.0, "speed": 1.0},
    "large": {"name": "虛張聲勢", "desc": "多立旗幟、多燃篝火", "seems": 1.8, "speed": 0.9},
    "small": {"name": "偃旗息鼓", "desc": "收起旗幟、不舉炊煙", "seems": 0.5, "speed": 0.9},
}
SIEGES = {
    "siege":    {"name": "圍攻", "desc": "一般攻城", "power": 1.0},
    "storm":    {"name": "強攻", "desc": "攻城力 ×1.8，但攻城方依城格每日損失兵力", "power": 1.8},
    "encircle": {"name": "包圍", "desc": "攻城力 ×0.3；戰力勝過守軍時斷其補給，城內存糧耗盡後城防每日 -25%、守軍斷糧", "power": 0.3},
    "raid":     {"name": "掠奪", "desc": "不攻城，改為奪取金錢與米、補充 2 天兵糧，並降低民忠", "power": 0.0},
    "mine":     {"name": "坑道", "desc": "只有黑鍬眾出力，攻城力加倍，守軍最多擋下一半，每天最多挖垮城防上限的 40%；每天坍方損失 1%。守方的黑鍬眾會對挖，一人抵銷一人。水城與濕地不能挖", "power": 0.0,
                 "needs": ["siegecraft"]},
    "flood":    {"name": "水攻", "desc": "花幾天築堤（依人數與城防，雨天加快，每天 100 金），灌城時淹死一成多的守軍、存糧泡爛一半，之後城內的部隊出不了城也打不出來。限河川、濕地與水城，結冰時停工",
                 "power": 0.0, "needs": ["civil"]},
}
ENCIRCLE_DECAY = 0.25
RAID = {"gold": 1.0, "rice": 1.0, "loyalty": 6, "food": 2, "scale": 200}      # 人數達 scale 時掠奪量為該城一日所得的全額

# ---------------------------------------------------------------- 外交與調略
PACTS = {
    "truce":    {"name": "停戰", "desc": "雙方不能互相攻擊，也不能攻對方的城"},
    "alliance": {"name": "同盟", "desc": "停戰，再加上共享視野、可在對方城池補給與休息"},
}
# 細作的任務。risk：每天被發現機率的倍率。effects 的數字在經營滿 REALM["intel"]["spy"]["roots"] 天時加倍：
# siege 攻城力、night 夜襲成功率、gate 攻城會戰時城牆保護的減少、calm 攻下後多出的民忠、leak 探得軍令的機率、
# stores 每天毀掉幾天的存糧、defense 每天毀掉城防上限的比例、delay 每天讓工程延誤一天的機率、loyalty 每天降低的民忠、morale 每天降低的守軍士氣、watch 警戒
MISSIONS = {
    "scout":    {"name": "探查", "cost": 40, "risk": 0, "effects": {}, "desc": "抵達當天看清城內與城裡的所有部隊，然後回來"},
    "stay":     {"name": "潛伏", "cost": 80, "risk": 1, "effects": {}, "desc": "只看不動手"},
    "gate":     {"name": "策反", "cost": 120, "risk": 1.5, "effects": {"siege": 0.2, "night": 0.15, "gate": 0.35, "calm": 20}, "desc": "收買守將與豪族，等我軍攻城時打開城門"},
    "listen":   {"name": "探聽", "cost": 100, "risk": 1.5, "effects": {"leak": 0.5}, "desc": "打聽部隊的移動軍令：在他國居城可以聽到全國的，在其他城只聽得到城內部隊的"},
    "sabotage": {"name": "破壞", "cost": 120, "risk": 3, "effects": {"stores": 2, "defense": 0.05, "delay": 0.3}, "desc": "燒糧倉、毀城牆、拖延工程"},
    "sow":      {"name": "離間", "cost": 120, "risk": 2.5, "effects": {"loyalty": 1.5, "morale": 3}, "desc": "散布流言，讓百姓與守軍離心"},
    "guard":    {"name": "目付", "cost": 60, "risk": 0, "effects": {"watch": 0.15}, "desc": "派在自己的城裡，抓出敵國細作"},
}
REALM["intel"]["spy"].update({act: mission["cost"] for act, mission in MISSIONS.items()})

PLOTS = {
    "incite":   {"name": "煽動", "cost": 200, "chance": 0.55, "desc": "目標城民忠 -18", "loyalty": 18},
    "arson":    {"name": "燒糧", "cost": 250, "chance": 0.5, "desc": "目標國損失 15% 存米（最多 1500），目標城存糧減半", "rice": 0.15, "limit": 1500},
    "traitor":  {"name": "內應", "cost": 400, "chance": 0.4, "desc": "目標城城防 -30%", "defense": 0.3},
    "rumor":    {"name": "流言", "cost": 200, "chance": 0.55, "desc": "目標城內該國部隊士氣 -20", "morale": 20},
    "forge":    {"name": "偽報", "cost": 250, "chance": 0.6, "desc": "讓城主以為有大軍正朝這座城逼近，持續 6 天。`men` 是虛報的人數，`as` 可以嫁禍給別國；附近有斥候就會被識破"},
    "persuade": {"name": "勸降", "cost": 800, "chance": 0.1, "siege": 0.2, "hungry": 0.2, "desc": "勸相鄰的中立城，或民忠低於 45、沒有駐軍的他國城池直接歸順，城防與建築都保留。威信越高越容易；居城不會投降",
                 "loyalty": 45},
}
