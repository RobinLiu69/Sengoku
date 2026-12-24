#!/usr/bin/env python3
"""戰國 AI 兵法 — 主程式（主辦者使用）。

  python sengoku.py check 玩家.py             檢查玩家檔案，並在練習地圖與陪練試打
  python sengoku.py war   [檔案或資料夾 ...]  所有玩家同場爭天下（預設 players/，不足的國家由陪練補滿）
  python sengoku.py kit                       產生要發給玩家的壓縮檔
  python sengoku.py docs                      道具或規則有更動時，更新 README 數值表與範例輸入
"""
import argparse
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from sengoku_engine import docs  # noqa: E402
from sengoku_engine.catalog import ARMORS, FORMATIONS, GEARS, ROWS, RULES, UNITS, WEAPONS  # noqa: E402
from sengoku_engine.match import Match  # noqa: E402
from sengoku_engine.realm import DOCTRINES, REALM, TECHS  # noqa: E402
from sengoku_engine.sandbox import LoadError, LocalPlayer, PlayerProcess  # noqa: E402
from sengoku_engine.war import capacity, enlist, find_players, fresh_seed, run_wars  # noqa: E402
from sengoku_engine.worldmap import MAPS, load_map  # noqa: E402

OUTPUT = os.path.join(ROOT, "output")
BOTS = os.path.join(ROOT, "bots")
ELITE = os.path.join(BOTS, "elite")
LEVELS = {"normal": "一般陪練", "elite": "精銳陪練", "mixed": "一般與精銳各半的陪練"}
CHECK_MAP, CHECK_ROUNDS = "chubu", 4


def pad(text, width, right=False):
    """依中文字寬補空白。"""
    text = str(text)
    space = " " * max(0, width - sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text))
    return space + text if right else text + space


def sparring(level):
    """陪練名單：normal 一般、elite 精銳、mixed 各半（輪流出場）。"""
    normal, elite = find_players([BOTS]), find_players([ELITE])
    if level == "mixed":
        half = len(normal) // 2         # 錯開流派，國數少時也看得到不同的家風
        return [bot for pair in zip(normal, elite[half:] + elite[:half]) for bot in pair]
    return elite if level == "elite" else normal


def clean(folder):
    """清掉上次的輸出，只刪本程式產生的檔案。"""
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if re.fullmatch(r"war_\d+\.html|report_.+_\d+\.md|index\.html|standings\.json", name):
                os.remove(os.path.join(folder, name))


def show_build(path):
    """列出開局編成；build() 有問題時回傳 False。"""
    with PlayerProcess(path) as player:
        print(f"載入成功：{player.name}（玩家：{player.author or '未填'}）")
        missing = [h for h in ("engage", "battle") if h not in player.hooks]
        if missing:
            print(f"未定義 {'、'.join(missing)}，將使用預設行為")
        match = Match([player, LocalPlayer({})], 1, CHECK_MAP)
        plan, error = player.call("build", match.build_state("F1"))
        if error:
            print(f"build() 執行失敗：{error}")
            return False
        faction = match.factions["F1"]
        match.settle(faction, plan)
        match.refresh_economy()
    home, queue = match.cities[faction.home], [TECHS[t]["name"] for t in faction.queue]
    print(f"\n開局編成（花費 {RULES['start_gold'] - faction.gold}，剩餘 {faction.gold} 金；"
          f"每日軍餉 {match.upkeep(faction)}，居城日收入 {home.income}；"
          f"每日吃米 {faction.soldiers * RULES['ration']:.0f}，存米 {faction.rice:.0f}）")
    print(f"  家風：{DOCTRINES[faction.doctrine]['name'] if faction.doctrine else '未選'}｜稅率：{REALM['tax'][faction.tax]['name']}｜"
          f"研究：{'、'.join(queue[:8]) + '…' * (len(queue) > 8) or '未排定'}")
    for army in faction.armies:
        print(f"  {army.name}｜{FORMATIONS[army.formation]['name']}｜{army.soldiers} 人｜"
              f"速度 {army.speed:g}｜戰力 {army.power:.0f}｜攻城 {army.siege():.0f}"
              + (f"｜大將 {army.leader.name}（{army.leader.data['name']}）" if army.leader else ""))
        for s in army.squads:
            gear = "" if s.gear == "none" else "+" + GEARS[s.gear]["name"]
            print(f"     {ROWS[s.row]} {pad(UNITS[s.unit]['name'], 9)}{s.soldiers:>5} 人  "
                  f"{WEAPONS[s.weapon]['name']}+{ARMORS[s.armor]['name']}{gear}（每人 {s.price} 金）")
    idle = {WEAPONS[s.weapon]["name"] for a in faction.armies for s in a.squads
            if s.row == "rear" and not WEAPONS[s.weapon]["rear_power"]}
    if idle:
        print(f"  [提醒] {'、'.join(sorted(idle))}不能從後排攻擊，請改放前排或側翼")
    for line in match.issues["F1"]:
        print("  [警告]", line)
    return True


def show_standings(standings, limit=None):
    print(f"\n{pad('名次', 6)}{pad('大名', 18)}{pad('積分', 8, True)}{pad('統一', 6, True)}{pad('最多城數', 10, True)}  各場名次")
    for i, r in enumerate(standings[:limit], 1):
        print(f"{i:>4}  {pad(r['name'], 18)}{r['points']:>8g}{r['crowns']:>6}{r['peak']:>10}  "
              f"{'、'.join(map(str, r['ranks']))}{'' if r['bot'] else '  ←玩家'}")


def warn_isolation(entries):
    """作業系統沒有把關時提醒主辦者。"""
    if any(e["guard"] != "kernel" for e in entries):
        print("[提醒] 這台電腦不支援核心層級的隔離，只執行你信任的人交來的檔案；要公開徵件請在 Linux 上執行")


def cmd_check(args):
    if not show_build(args.player):
        return 1
    folder = os.path.join(OUTPUT, "check")
    clean(folder)
    bots = sparring(args.bots)
    entries, _ = enlist([args.player], bots, min(len(bots) + 1, capacity(CHECK_MAP)), args.seed)
    print(f"\n在{MAPS[CHECK_MAP]['name']}與{LEVELS[args.bots]}試打：", end="")
    standings, _ = run_wars(entries, folder, CHECK_ROUNDS, args.seed, CHECK_MAP)
    show_standings(standings)
    row = next(r for r in standings if not r["bot"])
    print("\n戰報（可交給玩家，貼給 AI 檢討）：")
    for name in row["reports"]:
        print("  " + os.path.join(folder, name))
    print(f"回放與總表：{os.path.join(folder, 'index.html')}")
    if row["problems"]:
        print(f"程式共有 {row['problems']} 則執行問題，詳見戰報的「執行問題」一節")
    return 0


def cmd_war(args):
    paths = find_players(args.players or [os.path.join(ROOT, "players")])
    folder = os.path.join(OUTPUT, "war")
    limit = capacity(args.map)
    total = len(load_map(args.map)["cities"]) // 6 if args.nations is None else args.nations
    if total > limit:
        print(f"{MAPS[args.map]['name']}最多 {limit} 國")
        return 1
    seed = fresh_seed() if args.seed is None else args.seed
    entries, failed = enlist(paths, sparring(args.bots), total, seed)
    warn_isolation(entries)
    clean(folder)
    standings, _ = run_wars(entries, folder, args.rounds, seed, args.map, args.days, failed)
    show_standings(standings)
    print(f"\n結果頁：{os.path.join(folder, 'index.html')}（含回放與每位玩家的戰報）｜重現這場：--seed {seed}")
    return 0


def cmd_kit(args):
    os.makedirs(OUTPUT, exist_ok=True)
    print("玩家包：" + docs.make_kit(ROOT, OUTPUT))
    return 0


def cmd_docs(args):
    docs.update(ROOT)
    print("已更新 README.md 數值表與 examples/sample_input.json")
    return 0


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("必須大於 0")
    return value


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="指令")
    sub = commands.add_parser("check", help="檢查玩家檔案")
    sub.add_argument("player")
    sub.add_argument("--seed", type=int, default=1)
    sub.add_argument("--bots", choices=LEVELS, default="normal", help="、".join(f"{k}={v}" for k, v in LEVELS.items()))
    sub.set_defaults(run=cmd_check)
    sub = commands.add_parser("war", help="所有玩家同場爭天下")
    sub.add_argument("players", nargs="*")
    sub.add_argument("--rounds", type=positive, default=1, help="場數；每場重新分配居城，建議 3 場以上再看總排名")
    sub.add_argument("--nations", type=int, help="總國數；玩家不足時由陪練補滿，0 表示不加陪練（預設為城數的 1/6，日本全圖 24 國）")
    sub.add_argument("--map", choices=MAPS, default="japan",
                     help="、".join(f"{k}={m['name']}（最多 {capacity(k)} 國）" for k, m in MAPS.items()))
    sub.add_argument("--seed", type=int, help="亂數種子；相同種子可重現同一場。預設隨機產生並印出，正式比賽請用預設")
    sub.add_argument("--bots", choices=LEVELS, default="normal", help="、".join(f"{k}={v}" for k, v in LEVELS.items()))
    sub.add_argument("--days", type=positive, help=f"天數上限（預設 {RULES['max_days']}）")
    sub.set_defaults(run=cmd_war)
    commands.add_parser("kit", help="產生玩家包").set_defaults(run=cmd_kit)
    commands.add_parser("docs", help="更新文件").set_defaults(run=cmd_docs)
    args = parser.parse_args()
    try:
        return args.run(args)
    except LoadError as err:
        print(f"無法進行：{err}")
        return 1
    except FileNotFoundError as err:
        print(f"找不到檔案：{err.filename}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
