"""產生 bots/（一般）與 bots/elite/（精銳）的陪練程式：把共同核心（bot_core.py）與各家性格合併成獨立的單一檔案。

執行：python tools/make_bots.py      修改陪練時請改這裡或 bot_core.py，再重新產生。
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
BOTS = os.path.join(os.path.dirname(HERE), "bots")

# 沒有另外指定時採用的性格
DEFAULT = {
    "PEACE": 0.4,           # 接受盟約的傾向 0~1
    "TALKS": 4,             # 每隔幾天派使者提議盟約
    "ENVOYS": 3,            # 每次向幾個鄰國提議（從最強的開始）
    "GREAT": 0.12,          # 擁有全國幾成的城算是大國
    "PARITY": 1.0,          # 成為大國後，城池數不到自己幾成的國家就不必締約
    "RENEW": 8,             # 盟約剩幾天時提議續約
    "FLEET": 1,             # 想維持的船數
    "SAVE": 2200,           # 存到這麼多錢才組建新軍
    "BOLD": 0.8,            # 目標守軍戰力在我方的幾倍以內才進攻
    "BRAVE": 0.95,          # 戰力比達到多少主動開戰
    "STORM": 1.0,           # 城防在強攻幾天內可破時採強攻
    "RAID": "siege",        # 遇到堅城時的方式
    "AMBUSH": False, "VOLLEY": True, "FEINT": False, "PLOT": [],
    "PERSUADE": 0.3,        # 勸降成功率達到多少就嘗試
    "NIGHT": 0.75,          # 夜襲成功率達到多少就趁夜進攻
    "PATROL": False,        # 沒有目標時是否出海封鎖敵港
    "STAND": False,         # 敗退時是否留下死守的殿軍
    "BLUFF": False,         # 救援被攻打的城時是否虛張聲勢
    "SNEAK": False,         # 進攻他國時是否偃旗息鼓
    "THRIFT": 1200,         # 手上至少要有這麼多錢才蓋建築
    "PAYBACK": 30,          # 幾天內能回本的建築優先蓋
    "GROW": 0.16,           # 有餘錢時，每次把部隊擴編幾成
    "BIG": 1500,            # 一支部隊擴編到多大為止（城越多上限越高）
    "SPEND": 0.5,           # 每次補員最多花掉幾成的錢
    "MUSTER": 80,           # 至少湊得出這麼多人才組新軍
    "LEVIES": 1,            # 一天最多組建幾支新軍
    "CORPS": 0.5,           # 每座城可以多養幾支部隊
    "REFIT": 0.4,           # 每支小隊換裝最多花掉幾成的錢
    "REMNANT": 0.6,         # 剩滿編的幾成以下才算殘部
    "FUSE": 200,            # 戰力低於多少的殘部併入同城較強的部隊
    "SCOUT": 250,           # 這麼多人以上的部隊要配斥候
    "RESCUE": 1.1,          # 救援時要湊到敵軍戰力的幾倍
    "DOUBT": 0.8,           # 不知虛實的敵城，當作有幾支普通部隊在守
    "RELIEF": 0.35,         # 進攻時把鄰近敵軍的幾成算進需要的戰力
    "COLD": 0.6,            # 嚴寒的地方，進攻的意願打幾折
    "GROUND": 1.0,          # 判斷要不要開戰時，地形與天候的影響算進幾成
    "HOLD": 1.0,            # 進攻時多在意後方被乘虛而入
    "HONOR": 1500,          # 手上有這麼多錢就任命大將
    "FOCUS": 1.4,           # 優先攻打最弱鄰國的程度
    "RESTLESS": 60,         # 領地幾天沒有變動就開始冒險進攻
    "PREDATOR": 1.3,        # 搶別國的城比搶中立城優先多少
    "CONTENT": 0,           # 守成：城數達到各國平均的幾倍就停止擴張（0 表示一直擴張）
    "HUNGRY": 0.7,          # 守成時，城數掉到各國平均的幾倍以下才重新擴張
    "FINALE": 4,            # 守成的國家在天下只剩幾國時出來決戰
    "PATIENCE": 480,        # 守成的國家守到第幾天，天下還沒統一就出來爭天下
    "REVENGE": 20,          # 守成時，在我方城下打了敗仗的國家，幾天內是反擊的對象
    "CRUSH": 2.5,           # 守成時，城數是對方幾倍以上才主動攻打
    "WARDS": 3,             # 守成時，每座前線城池先蓋幾座防備用的建築
    "WEARY": 0.6, "WORN": 0.55,     # 士氣、兵力剩幾成以下就回城休整
    "QUIT": 0.4,            # 會戰中戰力剩敵方幾成以下就撤退
    "TAX": 88,              # 民忠高於多少就加重稅
    "EASE": 16,             # 加重稅後，民忠比 TAX 低多少才改回常稅
    "LIGHT": 45,            # 民忠低於多少就減稅
    "STOCK": 45,            # 國庫留幾天份的米，多的賣掉
    "TRUST": False,         # 會戰中的小隊動作是否全部交給預設戰術
    "LIKES": ["market", "mine", "capital"],
    "FORM": ["gyorin", "gyorin"], "FORMS": ["gyorin", "kakuyoku", "hoshi", "ganko", "hoen"], "MARCH_FORM": "gyorin",
    "HOME_BUILD": ["market", "paddy", "school", "barracks", "office"],
    "FRONT_BUILD": ["yagura", "barracks", "walls", "granary"],
    "ARMY_NAMES": ["一番隊", "二番隊", "三番隊", "四番隊", "五番隊"],
    "LEADERS": ["fierce", "steadfast", "beloved", "sapper", "schemer"],
}
# 精銳陪練：家風、裝備與戰法都和一般陪練相同，只是更會用錢。寫在這裡的會蓋過各家的性格
ELITE = {
    "SAVE": 800, "SPEND": 0.8, "LEVIES": 3, "HONOR": 900,
}
SPEARS = [("ashigaru", "nagae_yari", "okegawa", "nobori"), ("ashigaru", "nagae_yari", "domaru", "nobori"), ("ashigaru", "yari", "domaru", "nobori")]
BOWS = [("archer", "daikyu", "haraate", "none"), ("archer", "yumi", "none", "none")]
SCOUTS = [("hayauma", "bajo_yari", "none", "none")]
LADDERS = [("engineer", "kakeya", "haraate", "hashigo"), ("ashigaru", "yari", "haraate", "hashigo")]
GUNS = [("gunner", "tanegashima", "none", "hayago"), ("gunner", "tanegashima", "haraate", "kappa")]

STYLES = {
    "oda": {
        "title": "織田流", "text": "重商養兵、三段擊。鐵砲成形前以長柄槍撐場。", "DOCTRINE": "firearms",
        "RESEARCH": ["rakuichi", "spear_wall", "drill", "hayago", "irrigation", "volley", "gunpowder", "ozutsu", "kenchi", "tosei",
                     "retainers", "kunikuzushi", "nanban_armor", "masonry", "heino"],
        "KITS": {"front": SPEARS, "wing": [("cavalry", "bajo_yari", "domaru", "none")],
                 "rear": [("gunner", "hazama", "haraate", "hayago"), *GUNS, *BOWS],
                 "siege": LADDERS},
        "OPENING": [("馬迴眾", "marksman", {"front": 0.6, "rear": 0.4}, 400), ("先手一", None, {"siege": 1}, 150), ("先手二", None, {"siege": 1}, 140)],
        "SHARES": [{"front": 0.45, "rear": 0.55}, {"front": 0.5, "rear": 0.4, "wing": 0.1}, {"front": 0.4, "rear": 0.3, "siege": 0.3}],
        "LIKES": ["market", "gunsmith", "capital", "nanban"], "FORM": ["ganko", "ganko"], "LEADERS": ["marksman", "sapper", "steadfast", "marksman"],
        "HOME_BUILD": ["market", "gunworks", "school", "paddy", "barracks"],
    },
    "takeda": {
        "title": "武田流", "text": "騎馬隊擔任兩翼，前排槍隊牽制，鋒矢突擊。", "DOCTRINE": "horse",
        "RESEARCH": ["spear_wall", "rakuichi", "irrigation", "drill", "eight_formations", "smithing", "horsemanship", "retainers", "tosei",
                     "kenchi", "council", "masonry", "siegecraft", "denma", "logistics"],
        "KITS": {"front": SPEARS, "wing": [("cavalry", "bajo_yari", "domaru", "umayoroi"), ("cavalry", "bajo_yari", "domaru", "none")],
                 "rear": BOWS, "siege": LADDERS},
        "OPENING": [("赤備", "rider", {"front": 0.45, "wing": 0.3, "rear": 0.25}, 380), ("先手一", None, {"siege": 1}, 140), ("先手二", None, {"siege": 1}, 130)],
        "SHARES": [{"wing": 0.25, "front": 0.4, "rear": 0.35}, {"wing": 0.4, "front": 0.35, "rear": 0.25}, {"front": 0.5, "rear": 0.2, "siege": 0.3}],
        "LIKES": ["horse", "mine"], "FORM": ["hoshi", "gyorin"], "BRAVE": 0.9, "PEACE": 0.3, "LEADERS": ["rider", "fierce", "sapper", "rider"],
        "HOME_BUILD": ["market", "stable", "paddy", "barracks", "dojo"],
    },
    "iga": {
        "title": "伊賀流", "text": "忍者埋伏、調略與火計，盡量不打硬仗。", "DOCTRINE": "shadow",
        "RESEARCH": ["rakuichi", "irrigation", "ninjutsu", "drill", "smithing", "kenchi", "intrigue", "gunpowder", "masonry", "siegecraft",
                     "tanegashima", "retainers", "eight_formations", "council"],
        "KITS": {"front": SPEARS,
                 "wing": [("ninja", "kusarigama", "kikko", "kemuridama"), ("ninja", "katana", "haraate", "kemuridama")],
                 "rear": [("archer", "dokuya", "none", "none"), *BOWS],
                 "siege": LADDERS},
        "OPENING": [("百地眾", "schemer", {"front": 0.45, "wing": 0.25, "rear": 0.3}, 390), ("下忍一", None, {"siege": 1}, 150), ("下忍二", None, {"siege": 1}, 150)],
        "SHARES": [{"front": 0.5, "wing": 0.15, "rear": 0.35}, {"front": 0.5, "rear": 0.3, "siege": 0.2}],
        "LIKES": ["shinobi", "market"], "AMBUSH": True, "NIGHT": 0.55, "SNEAK": True, "PLOT": ["traitor", "incite", "forge", "arson", "rumor"], "BRAVE": 1.1, "PEACE": 0.6, "RAID": "raid",
        "FORM": ["kakuyoku", "kakuyoku"], "LEADERS": ["raider", "schemer", "sapper"], "HOME_BUILD": ["market", "paddy", "school", "office"],
    },
    "hojo": {
        "title": "北條流", "text": "守成：有了足夠的領地就停手，築城固守、廣結盟約，只收復失地、反擊來犯之敵。", "DOCTRINE": "builder",
        "RESEARCH": ["masonry", "irrigation", "rakuichi", "kenchi", "civil", "sogamae", "spear_wall", "drill", "siegecraft", "smithing", "tosei",
                     "tenshu", "retainers", "heino", "heavy_bow", "council"],
        "KITS": {"front": [("samurai", "yari", "tosei", "nobori"), *SPEARS], "wing": [("samurai", "naginata", "domaru", "nobori")],
                 "rear": BOWS, "siege": LADDERS, "reserve": [("samurai", "katana", "domaru", "none")]},
        "OPENING": [("五色備", "steadfast", {"front": 0.6, "rear": 0.4}, 400), ("先手一", "sapper", {"siege": 1}, 130), ("先手二", None, {"siege": 1}, 100)],
        "SHARES": [{"front": 0.5, "rear": 0.5}, {"front": 0.5, "wing": 0.15, "rear": 0.35}, {"front": 0.5, "rear": 0.35, "reserve": 0.15}],
        "BLUFF": True, "PEACE": 0.8, "BRAVE": 1.05, "SAVE": 1200, "CONTENT": 1.3, "RESCUE": 0.7, "FORM": ["hoen", "gyorin"], "LEADERS": ["steadfast", "sapper", "beloved", "steadfast"],
        "HOME_BUILD": ["market", "paddy", "school", "shrine", "barracks"], "FRONT_BUILD": ["yagura", "shijo", "walls", "moat", "keep", "granary"],
    },
    "shimazu": {
        "title": "島津流", "text": "釣野伏：前隊佯退誘敵，伏兵與鐵砲反擊。", "DOCTRINE": "martial",
        "RESEARCH": ["rakuichi", "irrigation", "smithing", "tanegashima", "drill", "spear_wall", "retainers", "hayago", "eight_formations",
                     "swordsmith", "kenchi", "volley", "council", "tosei"],
        "KITS": {"front": [("samurai", "jumonji", "tosei", "nobori"), *SPEARS],
                 "wing": [("ronin", "nodachi", "domaru", "nobori"), ("ronin", "katana", "domaru", "nobori")],
                 "rear": [*GUNS, *BOWS], "siege": LADDERS},
        "OPENING": [("釣野伏", "schemer", {"front": 0.5, "wing": 0.15, "rear": 0.35}, 430), ("先手一", None, {"siege": 1}, 150), ("先手二", None, {"siege": 1}, 150)],
        "SHARES": [{"front": 0.45, "wing": 0.2, "rear": 0.35}, {"front": 0.4, "rear": 0.3, "siege": 0.3}],
        "STAND": True, "SNEAK": True, "FEINT": True, "AMBUSH": True, "PEACE": 0.4, "FORM": ["kakuyoku", "gyorin"], "LEADERS": ["rearguard", "marksman", "fierce"],
        "LIKES": ["gunsmith", "market", "nanban"],
    },
    "mori": {
        "title": "毛利流", "text": "水軍掌握制海權，從海上選弱點登陸，兼用調略。", "DOCTRINE": "naval",
        "RESEARCH": ["rakuichi", "atake", "shuinsen", "irrigation", "ninjutsu", "smithing", "gunpowder", "tanegashima", "ozutsu", "tekko",
                     "drill", "intrigue", "masonry", "kenchi", "retainers"],
        "KITS": {"front": [("suigun", "yari", "okegawa", "nobori"), ("suigun", "yari", "domaru", "nobori"), *SPEARS],
                 "wing": [("suigun", "katana", "haraate", "nobori"), ("ronin", "katana", "domaru", "nobori")],
                 "rear": [("archer", "yumi", "none", "hiya"), *BOWS], "siege": LADDERS},
        "OPENING": [("村上水軍", "admiral", {"front": 0.6, "rear": 0.4}, 400), ("先手一", None, {"siege": 1}, 130), ("先手二", None, {"siege": 1}, 130)],
        "SHARES": [{"front": 0.5, "wing": 0.15, "rear": 0.35}, {"front": 0.4, "rear": 0.3, "siege": 0.3}],
        "PATROL": True, "FLEET": 7, "PEACE": 0.5, "PLOT": ["incite", "forge", "traitor"], "FORM": ["gyorin", "funazonae"], "LIKES": ["port", "market", "nanban", "water"],
        "LEADERS": ["admiral", "schemer", "sapper"], "HOME_BUILD": ["harbor", "market", "paddy", "school", "barracks"],
    },
    "honganji": {
        "title": "本願寺流", "text": "一揆眾與僧兵不畏死，民心穩固，以人海與鐵砲推進。", "DOCTRINE": "faith",
        "RESEARCH": ["irrigation", "spear_wall", "smithing", "rakuichi", "tanegashima", "kenchi", "drill", "hayago", "masonry", "medicine",
                     "sogamae", "retainers", "heino", "volley"],
        "KITS": {"front": [("ikko", "nagae_yari", "haraate", "jindaiko"), ("ikko", "yari", "haraate", "jindaiko"), *SPEARS],
                 "wing": [("sohei", "naginata", "domaru", "nobori")],
                 "rear": [("negoro", "tanegashima", "haraate", "none"), ("ikko", "tanegashima", "none", "none"), *BOWS], "siege": LADDERS},
        "OPENING": [("門徒眾", "beloved", {"front": 0.65, "rear": 0.35}, 360), ("講眾一", None, {"siege": 1}, 120), ("講眾二", None, {"siege": 1}, 120)],
        "SHARES": [{"front": 0.6, "rear": 0.4}, {"front": 0.45, "wing": 0.25, "rear": 0.3}, {"front": 0.4, "rear": 0.3, "siege": 0.3}],
        "LIKES": ["temple", "granary", "market"], "BRAVE": 0.9, "PLOT": ["incite"], "LEADERS": ["beloved", "steadfast", "fierce"],
        "HOME_BUILD": ["paddy", "market", "barracks", "shrine", "school"], "FORM": ["gyorin", "gyorin"],
    },
    "uesugi": {
        "title": "上杉流", "text": "家格高，威信與勸降並用；少而精的武士與車懸之陣，以預備隊輪番接戰。", "DOCTRINE": "court",
        "RESEARCH": ["rakuichi", "drill", "irrigation", "smithing", "eight_formations", "retainers", "swordsmith", "kenchi", "tosei",
                     "council", "horsemanship", "masonry", "siegecraft", "heino"],
        "KITS": {"front": SPEARS, "wing": [("samurai", "jumonji", "tosei", "nobori"), ("samurai", "naginata", "domaru", "nobori")],
                 "rear": BOWS, "siege": LADDERS,
                 "reserve": [("hatamoto", "jumonji", "tosei", "none"), ("samurai", "katana", "domaru", "none")]},
        "OPENING": [("毘沙門", "fierce", {"front": 0.45, "wing": 0.15, "rear": 0.4}, 410), ("先手一", None, {"siege": 1}, 150), ("先手二", None, {"siege": 1}, 150)],
        "SHARES": [{"front": 0.35, "wing": 0.25, "reserve": 0.1, "rear": 0.3}, {"front": 0.4, "rear": 0.3, "siege": 0.3}],
        "BRAVE": 0.85, "PEACE": 0.8, "FORM": ["kurumagakari", "gyorin"], "FORMS": ["gyorin", "kakuyoku", "koyaku", "engetsu"],
        "PERSUADE": 0.25, "LEADERS": ["envoy", "steadfast", "fierce", "rider"], "HOME_BUILD": ["market", "dojo", "paddy", "barracks", "school"],
    },
}


def render(key, elite=False):
    """某家陪練的完整程式碼。"""
    style = {**STYLES[key], **(ELITE if elite else {})}
    kind = "精銳陪練" if elite else "陪練"
    title, text = style.pop("title"), style.pop("text")
    lines = [f'"""{kind}：{title}。{text}', "", "由 tools/make_bots.py 產生；可以當作範例閱讀，但要修改請改 tools/ 內的原始檔。", '"""', "",
             f'NAME = "{title}"', f'AUTHOR = "{kind}"', "", "# ------------------------------------------------------------------ 性格"]
    for name, value in {**DEFAULT, **style}.items():
        if name == "KITS":
            value = {**value, "scout": SCOUTS}
            lines.append("KITS = {              # 每個角色想要的裝備，由好到差；取得不到就用下一套")
            for role, options in value.items():
                rows = f",\n{' ' * (len(role) + 9)}".join('("' + '", "'.join(o) + '")' for o in options)
                lines.append(f'    "{role}": [{rows}],')
            lines.append("}")
        elif name in ("OPENING", "SHARES"):
            lines += [f"{name} = [", *[f"    {row!r}," for row in value], "]"]
        else:
            lines.append(f"{name} = {value!r}")
    with open(os.path.join(HERE, "bot_core.py"), encoding="utf-8") as file:
        core = file.read()
    return "\n".join(lines) + "\n\n" + core


def main():
    for elite, folder in ((False, BOTS), (True, os.path.join(BOTS, "elite"))):
        os.makedirs(folder, exist_ok=True)
        for key in STYLES:
            with open(os.path.join(folder, key + ".py"), "w", encoding="utf-8", newline="\n") as file:
                file.write(render(key, elite))
    print(f"已產生一般與精銳陪練各 {len(STYLES)} 個：{'、'.join(STYLES)}")


if __name__ == "__main__":
    main()
