#!/usr/bin/env python3
"""戰國 AI 兵法 — 主程式（主辦者使用）。

  python sengoku.py check  玩家.py                 檢查玩家檔案，並與陪練試打
  python sengoku.py fight  西軍.py 東軍.py         打一場並輸出回放
  python sengoku.py league [檔案或資料夾 ...]      循環賽（預設 players/）
  python sengoku.py kit                            產生要發給玩家的壓縮檔
  python sengoku.py docs                           道具有更動時，更新 README 數值表與範例輸入
"""
import argparse
import os
import sys
import unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from sengoku_engine import docs  # noqa: E402
from sengoku_engine.battle import SIDES  # noqa: E402
from sengoku_engine.catalog import ARMORS, FORMATIONS, GEARS, RULES, UNITS, WEAPONS  # noqa: E402
from sengoku_engine.league import find_players, play_match, run_league, safe_filename  # noqa: E402
from sengoku_engine.match import SIDE_NAMES, Match  # noqa: E402
from sengoku_engine.replay import write_replay  # noqa: E402
from sengoku_engine.sandbox import LoadError, PlayerProcess  # noqa: E402

OUTPUT = os.path.join(ROOT, "output")
BOTS = os.path.join(ROOT, "bots")


def pad(text, width):
    """依中文字寬補空白。"""
    text = str(text)
    return text + " " * max(0, width - sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text))


def show_issues(issues, limit=20):
    if not issues:
        print("  沒有錯誤")
    for line in issues[:limit]:
        print("  -", line)
    if len(issues) > limit:
        print(f"  …另有 {len(issues) - limit} 則")


def cmd_check(args):
    with PlayerProcess(args.player) as player, PlayerProcess(args.player) as dummy:
        print(f"載入成功：{player.name}(玩家：{player.author or '未填'})")
        missing = [h for h in ("engage", "battle") if h not in player.hooks]
        if missing:
            print(f"未定義 {'、'.join(missing)}，將使用預設行為")
        match = Match(player, dummy)
        build, error = player.call("build", match.build_state("west"))
        if error:
            print(f"build() 執行失敗：{error}")
            return 1
        from sengoku_engine.model import muster
        faction = match.factions["west"]
        warnings = muster(faction, build)
        print(f"\n開局編成(花費 {RULES['start_gold'] - faction.gold}，剩餘 {faction.gold} 金)")
        for army in faction.armies:
            print(f"  {army.id} {army.name}|{FORMATIONS[army.formation]['name']}|{army.soldiers} 人|"
                  f"速度 {army.speed}|戰力 {army.power:.0f}|攻城 {army.siege:.0f}")
            for s in army.squads:
                gear = "" if s.gear == "none" else "+" + GEARS[s.gear]["name"]
                row = "前排" if s.row == "front" else "後排"
                print(f"     {row} {pad(UNITS[s.unit]['name'], 9)}{s.soldiers:>4} 人  "
                      f"{WEAPONS[s.weapon]['name']}+{ARMORS[s.armor]['name']}{gear}（每人 {s.price} 金）")
        print("編成警告:")
        show_issues(warnings)
    print("\n與陪練試打:")
    issues = []
    for bot in find_players([BOTS]):
        replay, notes = play_match(args.player, bot, 1)
        result = replay["result"]
        word = {"west": "勝", "east": "敗", None: "平手"}[result["winner"]]
        score = result["score"]
        print(f"  {word}  對 {pad(replay['players']['east']['name'], 10)} "
              f"{score['west']}:{score['east']}  第 {result['days']} 天，{result['reason']}")
        issues += [i for i in notes["west"]["issues"] if i not in issues and "天：編成：" not in i]
    print("\n執行問題:")
    show_issues(issues)
    return 0


def cmd_fight(args):
    os.makedirs(OUTPUT, exist_ok=True)
    replay, notes = play_match(args.west, args.east, args.seed)
    result, players = replay["result"], replay["players"]
    for frame in replay["frames"]:
        for event in frame["events"]:
            if event["type"] in ("battle", "captured", "destroyed", "end"):
                print(f"第 {frame['day']:>2} 天  {event['text']}")
    print(f"\n西軍 {players['west']['name']} {result['score']['west']} : "
          f"{result['score']['east']} {players['east']['name']} 東軍")
    for side in SIDES:
        print(f"\n{SIDE_NAMES[side]}問題紀錄:")
        show_issues(notes[side]["issues"])
        if notes[side]["printed"]:
            print(f"{SIDE_NAMES[side]} print 輸出:\n{notes[side]['printed'][:2000]}")
    name = "_vs_".join(safe_filename(os.path.splitext(os.path.basename(p))[0]) for p in (args.west, args.east))
    path = os.path.join(OUTPUT, f"{name}_{args.seed}.html")
    write_replay(replay, path)
    print(f"\n回放：{path}")
    return 0


def cmd_league(args):
    paths = find_players(args.players or [os.path.join(ROOT, "players")])
    if args.bots:
        paths = find_players(paths + [BOTS])
    folder = os.path.join(OUTPUT, "league")
    if os.path.isdir(folder):       # 清掉上次聯賽的輸出，只刪本程式產生的檔案類型
        for name in os.listdir(folder):
            if name.endswith((".html", ".json", ".txt")):
                os.remove(os.path.join(folder, name))
    standings = run_league(paths, folder, args.rounds, args.seed)
    print(f"\n名次  {pad('大名', 18)}積分  勝  和  敗   分差")
    for i, r in enumerate(standings, 1):
        print(f"{i:>4}  {pad(r['name'], 18)}{r['points']:>4}{r['wins']:>4}{r['draws']:>4}{r['losses']:>4}{r['margin']:>+7}")
    print(f"\n結果頁：{os.path.join(folder, 'index.html')}")
    return 0


def cmd_kit(args):
    os.makedirs(OUTPUT, exist_ok=True)
    print("玩家包:", docs.make_kit(ROOT, OUTPUT))
    return 0


def cmd_docs(args):
    docs.update(ROOT)
    print("已更新 README.md 數值表與 examples/sample_input.json")
    return 0


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="指令")
    sub = commands.add_parser("check", help="檢查玩家檔案")
    sub.add_argument("player")
    sub.set_defaults(run=cmd_check)
    sub = commands.add_parser("fight", help="打一場")
    sub.add_argument("west")
    sub.add_argument("east")
    sub.add_argument("--seed", type=int, default=1, help="亂數種子；相同種子可重現同一場")
    sub.set_defaults(run=cmd_fight)
    sub = commands.add_parser("league", help="循環賽")
    sub.add_argument("players", nargs="*")
    sub.add_argument("--rounds", type=int, default=3, help="輪數；每輪每組對手交換東西軍各打一場")
    sub.add_argument("--seed", type=int, default=1)
    sub.add_argument("--bots", action="store_true", help="加入 bots/ 的陪練")
    sub.set_defaults(run=cmd_league)
    commands.add_parser("kit", help="產生玩家包").set_defaults(run=cmd_kit)
    commands.add_parser("docs", help="更新文件").set_defaults(run=cmd_docs)
    args = parser.parse_args()
    try:
        return args.run(args)
    except LoadError as err:
        print(f"無法載入玩家程式：{err}")
        return 1
    except FileNotFoundError as err:
        print(f"找不到檔案：{err.filename}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
