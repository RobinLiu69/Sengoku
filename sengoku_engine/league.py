"""單場比賽與循環賽的執行、記錄輸出。"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re

from .battle import SIDES
from .match import SIDE_NAMES, Match, condense
from .replay import write_index, write_replay
from .sandbox import LoadError, PlayerProcess


def find_players(paths):
    """展開檔案與資料夾，回傳玩家檔案清單（略過底線開頭的檔案）。"""
    files = []
    for path in paths:
        if os.path.isdir(path):
            files += [os.path.join(path, name) for name in sorted(os.listdir(path))
                      if name.endswith(".py") and not name.startswith("_")]
        else:
            files.append(path)
    unique = []
    for path in files:
        if os.path.abspath(path) not in map(os.path.abspath, unique):
            unique.append(path)
    return unique


def play_match(west_path, east_path, seed):
    """進行一場比賽，回傳 (回放資料, {side: {"issues", "printed"}})。"""
    with PlayerProcess(west_path, seed * 2 + 1) as west, PlayerProcess(east_path, seed * 2 + 2) as east:
        match = Match(west, east, seed)
        match.play()
        notes = {side: {"issues": condense(match.issues[side]), "printed": "".join(player.printed)}
                 for side, player in (("west", west), ("east", east))}
        return match.replay(), notes


def safe_filename(text):
    return re.sub(r"[^\w\-]+", "_", text, flags=re.UNICODE).strip("_") or "player"


def league_game(job):
    """循環賽中的一場（在獨立行程執行）。"""
    index, west, east, seed, folder = job
    replay, notes = play_match(west["path"], east["path"], seed)
    filename = f"{index:03d}_{west['tag']}_vs_{east['tag']}.html"
    write_replay(replay, os.path.join(folder, filename))
    return {"index": index, "west": west["tag"], "east": east["tag"], "seed": seed, "file": filename,
            "result": replay["result"], "notes": {west["tag"]: notes["west"], east["tag"]: notes["east"]}}


def run_league(paths, folder, rounds, seed, progress=print):
    """所有玩家兩兩對戰，每輪交換東西軍各打一場。回傳排名。"""
    entries, failed = [], []
    for path in paths:
        try:
            with PlayerProcess(path) as player:
                tag = safe_filename(os.path.splitext(os.path.basename(path))[0])
                while tag in [e["tag"] for e in entries]:
                    tag += "_2"
                entries.append({"path": os.path.abspath(path), "tag": tag, "name": player.name,
                                "author": player.author})
        except (LoadError, OSError) as err:
            failed.append((path, str(err)))
            progress(f"[略過] {path}:{err}")
    if len(entries) < 2:
        raise LoadError("至少需要兩位能成功載入的玩家")

    os.makedirs(folder, exist_ok=True)
    jobs = []
    for turn in range(rounds):
        for i, a in enumerate(entries):
            for b in entries[i + 1:]:
                for west, east in ((a, b), (b, a)):
                    jobs.append((len(jobs) + 1, west, east, seed + turn, folder))
    progress(f"{len(entries)} 位玩家，共 {len(jobs)} 場")
    workers = max(1, min(len(jobs), (os.cpu_count() or 2) - 1, 60))
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        games = list(pool.map(league_game, jobs))

    table = {e["tag"]: dict(tag=e["tag"], name=e["name"], author=e["author"], points=0, wins=0, draws=0, losses=0,
                            margin=0) for e in entries}
    for game in games:
        winner = game["result"]["winner"]
        score = game["result"]["score"]
        for side in SIDES:
            row = table[game[side]]
            foe = "east" if side == "west" else "west"
            row["margin"] += score[side] - score[foe]
            row["wins"] += winner == side
            row["losses"] += winner == foe
            row["draws"] += winner is None
            row["points"] += 3 if winner == side else 1 if winner is None else 0
    standings = sorted(table.values(), key=lambda r: (-r["points"], -r["margin"], r["tag"]))

    for entry in entries:
        lines = []
        for game in games:
            if entry["tag"] in game["notes"]:
                note = game["notes"][entry["tag"]]
                side = "west" if game["west"] == entry["tag"] else "east"
                lines.append(f"===== {game['file']}({SIDE_NAMES[side]}){outcome(game, side)}")
                lines += note["issues"] or ["（沒有錯誤）"]
                if note["printed"]:
                    lines += ["--- print 輸出", note["printed"]]
        with open(os.path.join(folder, f"log_{entry['tag']}.txt"), "w", encoding="utf-8") as file:
            file.write("\n".join(lines) + "\n")
    for game in games:
        del game["notes"]
    with open(os.path.join(folder, "standings.json"), "w", encoding="utf-8") as file:
        json.dump({"standings": standings, "games": games, "failed": failed}, file, ensure_ascii=False, indent=1)
    write_index(standings, games, failed, os.path.join(folder, "index.html"))
    return standings


def outcome(game, side):
    winner = game["result"]["winner"]
    word = "平手" if winner is None else "勝" if winner == side else "敗"
    return f"{word}|{game['result']['reason']}|第 {game['result']['days']} 天"
