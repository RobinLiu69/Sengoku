"""戰報：把一場大戰濃縮成一份 Markdown，讓玩家看懂輸贏原因，並可整份貼給自己的 AI 檢討。"""
from __future__ import annotations

import re

from .catalog import ARMORS, FORMATIONS, GEARS, KINDS, ROWS, TERRAIN, UNITS, WEAPON_CLASSES, WEAPONS, WEATHER
from .match import Match
from .realm import DOCTRINES, TECHS

RESULT = {"win": "勝", "lose": "敗", "draw": "未分勝負", "collapse": "同歸於盡"}
# history 每日紀錄的欄位，以及會戰小隊紀錄的欄位
CITY, MEN, GOLD, INCOME, RICE, TECH, FAME = map(Match.HISTORY.index, ("cities", "soldiers", "gold", "income", "rice", "techs", "prestige"))
UNIT, WEAPON, ARMOR, GEAR, ROW, START, END, STATUS, KILLS = 1, 2, 3, 4, 5, 6, 7, 9, 10


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]


def kind(unit, weapon):
    """粗分兵種類型，用來統計剋制關係。"""
    if UNITS[unit]["kind"] in ("horse", "shadow"):
        return KINDS[UNITS[unit]["kind"]]
    cls = WEAPONS[weapon]["class"]
    return "刀劍打擊步兵" if cls in ("blade", "blunt") else WEAPON_CLASSES[cls] + ("步兵" if cls == "polearm" else "")


def composition(roster):
    """把參戰小隊合併成「兵種（武器） 人數」的短句。"""
    total = {}
    for r in roster:
        key = f"{UNITS[r[UNIT]]['name']}（{WEAPONS[r[WEAPON]]['name']}）"
        total[key] = total.get(key, 0) + r[START]
    parts = sorted(total.items(), key=lambda kv: -kv[1])
    return "、".join(f"{k} {v}" for k, v in parts[:4]) + ("…" if len(parts) > 4 else "")


def median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else 0


class Report:
    def __init__(self, replay, fid):
        self.replay, self.fid = replay, fid
        self.factions = replay["factions"]
        self.me = self.factions[fid]
        self.history = self.me["history"]
        self.cities = replay["map"]["cities"]
        self.ids = list(self.cities)
        self.battles = [b for f in replay["frames"] for b in f["battles"] if fid in b["sides"]]
        self.count = len(self.factions)
        winner = replay["result"]["winner"]
        self.rival = winner if winner != fid else next(f for f, i in self.factions.items() if i["rank"] == 2)

    def name(self, fid):
        return self.factions[fid]["name"] if fid else "中立"

    def city(self, cid):
        return self.cities[cid]["name"]

    def at(self, fid, day, field):
        history = self.factions[fid]["history"]
        return history[day][field] if day < len(history) else 0

    def standing(self, day):
        """某天依城數、兵力的名次。"""
        key = {f: (self.at(f, day, CITY), self.at(f, day, MEN)) for f in self.factions}
        return 1 + sum(v > key[self.fid] for v in key.values())

    # ---------------------------------------------------------------- 各段落
    def result(self):
        me, days = self.me, self.replay["result"]["days"]
        peak = max(range(len(self.history)), key=lambda d: self.history[d][CITY])
        lines = [f"- 名次：**{me['rank']} / {self.count}**"]
        if me["fallen_day"]:
            by = f"，亡於{self.name(me['fallen_by'])}" if me["fallen_by"] else ""
            lines.append(f"- 第 {me['fallen_day']} 天滅亡{by}")
        lines.append(f"- 全場結果：第 {days} 天，{self.replay['result']['reason']}")
        lines.append(f"- 居城：{self.city(me['home'])}；最盛時 {self.history[peak][CITY]} 城（第 {peak} 天）")
        lines.append(f"- 家風：{DOCTRINES[me['doctrine']]['name'] if me['doctrine'] else '未選（build() 可以選一種，免費的優勢）'}")
        lines.append("- 研究順序：" + ("、".join(TECHS[t]["name"] for t in me["techs"]) or "沒有完成任何研究"))
        return lines

    def timeline(self):
        last = len(self.history) - 1
        days = sorted({0, last, *(d for d in (10, 20, 30, 45, 60, 90) if d < last),
                       *(round(last * i / 8) for i in range(3, 8) if last * i / 8 > 90)})
        rows = [[d, self.standing(d), self.history[d][CITY], self.history[d][MEN], self.history[d][INCOME],
                 self.history[d][GOLD], self.history[d][RICE], self.history[d][TECH], self.history[d][FAME], f"{self.at(self.rival, d, CITY)} 城 / {self.at(self.rival, d, MEN)} 人"]
                for d in days]
        return table(["天", "當時名次", "城", "兵力", "每日收入", "庫存金", "存米", "技術", "威信", f"對照：{self.name(self.rival)}"], rows)

    def turning_points(self):
        """找出城數變化最劇烈的時段，並列出對手。"""
        moves = []
        for frame in self.replay["frames"]:
            for e in frame["events"]:
                if e["type"] == "captured" and self.fid in (e["by"], e["from"]):
                    lost = e["from"] == self.fid
                    moves.append((frame["day"], -1 if lost else 1, e["by"] if lost else e["from"], e["city"]))
        lines, used = [], []
        for sign, word in ((-1, "失守"), (1, "擴張")):
            spans = []
            same = [m for m in moves if m[1] == sign]           # 已依日期排序
            days, end = [m[0] for m in same], 0
            for i, day in enumerate(days):
                while end < len(days) and days[end] < day + 20:
                    end += 1
                first = days.index(day)
                if end - first >= 3:
                    spans.append((end - first, -day, same[first:end]))
            for size, day, group in sorted(spans, key=lambda x: (-x[0], x[1])):
                start, end = group[0][0], group[-1][0]
                if len([u for u in used if u[0] == sign]) >= 2 or any(
                        u[0] == sign and start <= u[2] + 10 and end >= u[1] - 10 for u in used):
                    continue
                used.append((sign, start, end))
                foes = {}
                for _, _, other, _ in group:
                    foes[other] = foes.get(other, 0) + 1
                who = "、".join(f"{self.name(f)} {n} 城" for f, n in sorted(foes.items(), key=lambda kv: -kv[1])[:3])
                where = "、".join(self.city(m[3]) for m in group[:6]) + ("…" if size > 6 else "")
                lines.append((start, f"- 第 {start}~{end} 天**{word} {size} 城**（{'敗給' if sign < 0 else '取自'} {who}）：{where}"))
        return [text for _, text in sorted(lines)] or ["- 沒有明顯的大幅擴張或失守"]

    def savings(self, fid):
        """第 10 天以後的平均庫存金，以及相當於幾天的收入。"""
        rows = self.factions[fid]["history"][10:]
        idle = sum(h[GOLD] for h in rows) / max(1, len(rows))
        return idle, idle / max(1, sum(h[INCOME] for h in rows) / max(1, len(rows)))

    def undefended(self):
        """失守的城數，以及其中失守前三天內沒有我軍在城內應戰的城數。"""
        fought = {(b["city"], b["day"]) for b in self.battles}
        lost = [(e["city"], f["day"]) for f in self.replay["frames"] for e in f["events"]
                if e["type"] == "captured" and e["from"] == self.fid]
        return len(lost), sum(all((city, day - back) not in fought for back in range(4)) for city, day in lost)

    def key_numbers(self):
        s, days = self.me["stats"], len(self.history)
        idle, self.idle_days = self.savings(self.fid)
        top_idle, self.top_idle = self.savings(self.rival)
        early = min(30, days - 1)
        others = [self.at(f, early, CITY) for f in self.factions]
        self.early = (self.history[early][CITY], median(others), max(others))
        self.trade = s["killed"] / max(1, s["lost"])
        top = self.factions[self.rival]["stats"]
        return table(["項目", "我軍", f"對照：{self.name(self.rival)}"], [
            [f"第 {early} 天城數（全場中位 {self.early[1]}、最高 {self.early[2]}）", self.early[0], self.at(self.rival, early, CITY)],
            ["平均閒置資金（相當於幾天收入）", f"{idle:.0f}（{self.idle_days:.1f} 天）", f"{top_idle:.0f}（{self.top_idle:.1f} 天）"],
            ["攻下 / 失去城池", f"{s['taken']} / {s['fallen']}", f"{top['taken']} / {top['fallen']}"],
            ["徵兵總數", s["raised"], top["raised"]],
            ["會戰 勝 / 敗 / 平", f"{s['wins']} / {s['losses']} / {s['draws']}", f"{top['wins']} / {top['losses']} / {top['draws']}"],
            ["殺傷 / 損失（交換比）", f"{s['killed']} / {s['lost']}（{self.trade:.2f}）",
             f"{top['killed']} / {top['lost']}（{top['killed'] / max(1, top['lost']):.2f}）"],
            ["　其中敗退時被追擊的損失", s["hunted"], top["hunted"]],
            ["攻城折損／斷糧／欠餉逃兵", f"{s['stormed']} / {s['starved']} / {s['deserted']}",
             f"{top['stormed']} / {top['starved']} / {top['deserted']}"],
            ["受凍／海難", f"{s['frozen']} / {s['drowned']}", f"{top['frozen']} / {top['drowned']}"],
            ["完成技術／建築", f"{len(self.me['techs'])} / {s['built']}",
             f"{len(self.factions[self.rival]['techs'])} / {top['built']}"],
            ["一揆／調略得手／奇襲", f"{s['revolts']} / {s['plots']} / {s['ambushes']}",
             f"{top['revolts']} / {top['plots']} / {top['ambushes']}"],
            ["派出細作／捕獲敵諜／截獲使番／誤信偽報", f"{s['spies']} / {s['caught']} / {s['intercepts']} / {s['fooled']}",
             f"{top['spies']} / {top['caught']} / {top['intercepts']} / {top['fooled']}"],
            ["勸降／夜襲得手／一騎討", f"{s['persuaded']} / {s['nights']} / {s['duels']}",
             f"{top['persuaded']} / {top['nights']} / {top['duels']}"]])

    def foe_side(self, battle):
        return [f for f in battle["sides"] if [self.fid, f] in battle["hostile"] or [f, self.fid] in battle["hostile"]]

    def big_battles(self):
        if not self.battles:
            return ["沒有打過會戰。"]
        cost = sorted(self.battles, key=lambda b: b["sides"][self.fid]["after"] - b["sides"][self.fid]["before"])[:5]
        best = sorted(self.battles, key=lambda b: -b["sides"][self.fid]["kills"])[:3]
        chosen = sorted({id(b): b for b in cost + best}.values(), key=lambda b: b["day"])
        rows = []
        for b in chosen:
            mine = b["sides"][self.fid]
            foes = self.foe_side(b)
            power = sum(b["sides"][f]["power"] for f in foes)
            land = f"{WEATHER[b['weather']]['name']}／{TERRAIN[b['terrain']]['name']}"
            role = "守城" if b["owner"] == self.fid else {"city": "攻城", "sea": "海戰"}.get(b["kind"], "野戰")
            trick = "，遭夜襲" if b["night"] and self.fid in b["surprised"] else "，夜襲" if b["night"] else "，遭奇襲" if self.fid in b["surprised"] else "，奇襲" if b["surprised"] else ""
            rows.append([b["day"], f"{b['place']}（{role}，{land}{trick}）", "、".join(map(self.name, foes)),
                         f"{mine['power']}：{power}", RESULT[mine["result"]], f"{mine['before']}→{mine['after']}" + (f"（追擊 -{mine['hunted']}）" if mine["hunted"] else ""),
                         composition(mine["roster"]), composition([r for f in foes for r in b["sides"][f]["roster"]])])
        return table(["天", "地點", "對手", "戰力 我：敵", "結果", "我軍人數", "我軍編成", "敵軍編成"], rows)

    def match_ups(self):
        """各類小隊的投入與損耗；以及面對不同敵軍主力時的勝率。"""
        mine, versus = {}, {}
        for b in self.battles:
            for r in b["sides"][self.fid]["roster"]:
                row = mine.setdefault(f"{UNITS[r[UNIT]]['name']}（{WEAPONS[r[WEAPON]]['name']}）", [0, 0, 0, 0])
                for i, v in enumerate((r[START], r[START] - r[END], r[KILLS], r[START] * (r[STATUS] == "routed"))):
                    row[i] += v
            foes = {}
            for f in self.foe_side(b):
                for r in b["sides"][f]["roster"]:
                    k = kind(r[UNIT], r[WEAPON])
                    foes[k] = foes.get(k, 0) + r[START]
            if foes:
                row = versus.setdefault(max(foes, key=foes.get), [0, 0])
                row[0] += b["sides"][self.fid]["result"] == "win"
                row[1] += 1
        self.versus = versus
        rows = [[k, a, f"{lost / a:.0%}", f"{killed / a:.0%}", f"{routed / a:.0%}"]
                for k, (a, lost, killed, routed) in sorted(mine.items(), key=lambda kv: -kv[1][0])[:8]]
        lines = table(["我軍小隊", "累計出戰人次", "損失率", "殺傷率", "潰逃率"], rows) if rows else ["（沒有會戰）"]
        if versus:
            lines += ["", "面對不同敵軍主力的勝率：" + "；".join(
                f"{k} {w}/{n}" for k, (w, n) in sorted(versus.items(), key=lambda kv: -kv[1][1]))]
        return lines

    def diagnosis(self, issues):
        """依固定規則列出可能的問題，按影響的先後排列：程式錯誤、開局、錢、會戰、補給、防守。"""
        s, notes = self.me["stats"], []
        serious = [i for i in issues if "執行失敗" in i or "編成：" in i or "必須" in i or "不存在" in i
                   or int((re.search(r"起共 (\d+) 次", i) or [0, 0])[1]) >= 5]
        if serious:
            notes.append(f"**程式有 {len(serious)} 類需要處理的問題**，見下方「執行問題」，請先修正這些再談戰術。")
        mine, middle, best = self.early
        if mine < middle or mine <= best * 0.5:
            notes.append(f"**開局擴張偏慢**：第 30 天 {mine} 城，中位 {middle}、最高 {best}。考慮開局多分幾支小部隊收中立城、加入攻城配件。")
        if self.idle_days > 2.5 and self.idle_days > 1.5 * self.top_idle:
            notes.append(f"**資金閒置**：平均庫存相當於 {self.idle_days:.1f} 天的收入（{self.name(self.rival)} {self.top_idle:.1f} 天）。"
                         "考慮降低徵兵門檻、同一天在多座城徵兵。")
        tried = [(sum(b["sides"][f]["power"] for f in self.foe_side(b)), b["sides"][self.fid]) for b in self.battles]
        rash = [m for p, m in tried if m["power"] < 0.8 * p and m["result"] in ("lose", "collapse")]
        waste = [m for p, m in tried if m["power"] > 1.2 * p and m["result"] == "lose"]
        if len(rash) >= 3 and len(rash) > 0.3 * len(tried):
            notes.append(f"**以寡擊眾**：{len(tried)} 場會戰中有 {len(rash)} 場在戰力不到敵方 0.8 倍時戰敗。"
                         "檢查 `engage()` 的門檻，以及部隊是否分得太散、沒有及時合併。")
        if len(waste) >= 2:
            notes.append(f"**占優勢卻輸**：{len(waste)} 場戰力高於敵方 1.2 倍仍戰敗，多半是被剋制或戰術失當，請對照上方的編成。")
        if s["hunted"] > 0.4 * s["lost"] and s["hunted"] > 0.05 * s["raised"]:
            notes.append(f"**敗退時損失慘重**：會戰損失 {s['lost']} 人中有 {s['hunted']} 人死在追擊。沒把握的仗用 `engage()` 避開；"
                         "真要撤就趁早，留一支小隊 `stand` 或 `hold` 殿後，別讓全軍一起轉身。")
        low = sum(h[FAME] < 20 for h in self.history) / len(self.history)
        if low > 0.3:
            notes.append(f"**威信低落**：有 {low:.0%} 的日子威信不到 20，民忠與士氣都會受拖累，城也容易被勸降。少打敗仗、少毀約。")
        idle, total = self.useless_rear()
        if idle and sum(idle.values()) > 0.05 * total:
            notes.append(f"**後排無法出手**：{'、'.join(idle)}不能從後排攻擊，排在後排只能乾等。改放前排或側翼，或換成弓、鐵砲。")
        draws = s["draws"]
        if draws >= 5 and draws > 0.25 * len(tried):
            notes.append(f"**會戰拖太久**：{draws} 場打滿回合未分勝負。考慮提高突擊與士氣打擊，或先削弱再決戰。")
        for k, (w, n) in self.versus.items():
            if n >= 5 and w / n < 0.3:
                notes.append(f"**怕{k}**：面對以{k}為主的敵軍 {n} 場只勝 {w} 場。查 README 的剋制關係調整編成或目標選擇。")
        if s["starved"] > 0.05 * max(1, s["raised"]):
            hungry = sum(h[RICE] < h[MEN] * 0.1 for h in self.history) / len(self.history)
            notes.append(f"**補給不足**：斷糧損失 {s['starved']} 人，占徵兵的 {s['starved'] / max(1, s['raised']):.0%}。" + (
                f"有 {hungry:.0%} 的日子國庫存米不夠全軍吃一天，問題在米不夠：多蓋新田、秋收前少徵兵，或用 trade 買米。" if hungry > 0.1
                else "國庫有米，問題在部隊離開領地太久：兵糧剩 3 天就回城，或帶兵糧袋。"))
        if s["deserted"] > 0.1 * max(1, s["raised"]):
            notes.append(f"**養不起軍隊**：付不出軍餉而逃散 {s['deserted']} 人。徵兵前先比較 `upkeep` 與 `income`，"
                         "收入撐不住時先搶城、別再擴軍。")
        if s["frozen"] > 0.03 * max(1, s["raised"]):
            notes.append(f"**冬天在外受凍**：凍死 {s['frozen']} 人。氣溫 -3°C 以下時讓部隊留在我方城內，或替小隊配蓑衣。")
        if s["stormed"] > 0.12 * max(1, s["raised"]):
            notes.append(f"**強攻代價太高**：攻城折損 {s['stormed']} 人，占徵兵的 {s['stormed'] / max(1, s['raised']):.0%}。"
                         "山城與要塞改用圍攻或包圍，強攻留給平城與館。")
        if s["revolts"] >= 3:
            notes.append(f"**民心不穩**：發生 {s['revolts']} 次一揆。停用重稅、在新占的城留守軍，或蓋寺社與奉行所。")
        days = len(self.history)
        if days > 90 and len(self.me["techs"]) < days / 60:
            notes.append(f"**研究太少**：{days - 1} 天只完成 {len(self.me['techs'])} 項技術。用 research 指令排好順序，並蓋學問所。")
        lost, empty = self.undefended()
        if lost >= 5 and empty > 0.75 * lost:
            notes.append(f"**城池沒有人守**：失去的 {lost} 座城裡，有 {empty} 座失守前三天內沒有我軍應戰。"
                         "考慮在邊境留守軍，或看到敵軍接近時回防。")
        if days > 90 and s["spies"] < days / 60:
            notes.append(f"**很少派細作**：{days - 1} 天只派出 {s['spies']} 人。敵城的守軍、民忠與敵國的家底要靠細作才看得到，見 README「情報」一章。")
        if self.trade < 0.7 and s["lost"] > 200:
            notes.append(f"**交換比偏低**：每損失 1 人只殺傷 {self.trade:.2f} 人。檢查裝備性價比與 `battle()` 的目標選擇。")
        return [f"{i}. {n}" for i, n in enumerate(notes, 1)] or ["沒有偵測到明顯問題。請從轉捩點與重要會戰找靈感。"]

    def useless_rear(self):
        """排在後排、武器卻不能從後排攻擊的人次（{武器名稱: 人次}），以及全部出戰人次。"""
        idle, total = {}, 0
        for b in self.battles:
            for r in b["sides"][self.fid]["roster"]:
                total += r[START]
                if r[ROW] == "rear" and not WEAPONS[r[WEAPON]]["rear_power"]:
                    name = WEAPONS[r[WEAPON]]["name"]
                    idle[name] = idle.get(name, 0) + r[START]
        return idle, total

    def loadouts(self):
        """最常用的完整裝備，方便 AI 對照程式。"""
        seen = {}
        for b in self.battles:
            for r in b["sides"][self.fid]["roster"]:
                kit = [table[r[slot]]["name"] for slot, table in ((UNIT, UNITS), (WEAPON, WEAPONS), (ARMOR, ARMORS), (GEAR, GEARS))
                       if r[slot] != "none"]
                key = f"{'+'.join(kit)}（{ROWS[r[ROW]]}）"
                seen[key] = seen.get(key, 0) + r[START]
        return "、".join(k for k, _ in sorted(seen.items(), key=lambda kv: -kv[1])[:5])

    def formations(self):
        """各陣形的使用次數與勝率。"""
        used = {}
        for b in self.battles:
            for shape in {b["formations"][a[0]] for a in b["armies"] if a[0].startswith(self.fid + "-")}:
                row = used.setdefault(shape, [0, 0])
                row[0] += b["sides"][self.fid]["result"] == "win"
                row[1] += 1
        return "；".join(f"{FORMATIONS[k]['name']} {w}/{n}" for k, (w, n) in sorted(used.items(), key=lambda kv: -kv[1][1]))

    def render(self, note, turn):
        issues = note["issues"]
        author = f"（玩家：{self.me['author']}）" if self.me["author"] else ""
        numbers, ups = self.key_numbers(), self.match_ups()
        printed = note["printed"].strip()
        parts = [
            [f"# 戰報：{self.me['name']}{author}第 {turn} 場", "",
             f"地圖 {self.replay['map']['name']}，{self.count} 國，亂數種子 {self.replay['seed']}。",
             "這份戰報可以整份貼給你的 AI，搭配 README 的「教學」章節一起檢討。"],
            ["## 結果", "", *self.result()],
            ["## 自動診斷", "", "依固定規則從數據推測，僅供參考；越前面的越早影響戰局。", "", *self.diagnosis(issues)],
            ["## 國力走勢", "", *self.timeline()],
            ["## 轉捩點", "", *self.turning_points()],
            ["## 關鍵數字", "", *numbers],
            ["## 重要會戰", "", "損失最大與戰果最大的幾場。", "", *self.big_battles()],
            ["## 編成表現", "", *([f"主要編成：{self.loadouts()}", "", f"各陣形勝場：{self.formations()}", ""] if self.battles else []), *ups],
            ["## 執行問題", "", *([f"- {i}" for i in issues[:30]] or ["沒有錯誤。"]),
             *([f"- …另有 {len(issues) - 30} 類"] if len(issues) > 30 else [])],
        ]
        if printed:
            parts.append(["## print 輸出（最後 60 行）", "", "```text", *printed.splitlines()[-60:], "```"])
        return "\n\n".join("\n".join(p) for p in parts) + "\n"


def write_report(replay, fid, note, path, turn=1):
    with open(path, "w", encoding="utf-8") as file:
        file.write(Report(replay, fid).render(note, turn))
