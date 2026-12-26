"""天下大戰：所有玩家同場對決，可進行多場並輪換居城，最後統計總排名。"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import random
import re
import secrets

from .match import Match, condense
from .replay import write_index, write_replay
from .report import write_report
from .sandbox import LoadError, PlayerProcess, load_players
from .worldmap import CITIES_PER_FACTION, load_map, pick_homes, routes

# 用陪練補滿人數時使用的大名名號
DAIMYO = ("島津", "大友", "龍造寺", "毛利", "長宗我部", "尼子", "宇喜多", "三好", "本願寺", "淺井", "朝倉", "織田", "德川",
          "今川", "武田", "上杉", "北條", "里見", "佐竹", "結城", "蘆名", "伊達", "最上", "南部", "安東", "蠣崎", "六角",
          "北畠", "齋藤", "村上", "小笠原", "長野", "宇都宮", "相馬", "大崎", "山名", "赤松", "河野", "一條", "伊東",
          "相良", "有馬", "松浦", "少貳", "大內", "波多野", "畠山", "神保")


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


def safe_filename(text):
    return re.sub(r"[^\w\-]+", "_", text, flags=re.UNICODE).strip("_") or "player"


def fresh_seed():
    """正式比賽的種子要猜不到：規則與亂數都是公開的，知道種子就能預知天候與每次擲骰。"""
    return secrets.randbits(48)


def private_seed(seed, index):
    """玩家程式拿到的種子；由雜湊產生，看不出比賽本身的種子。"""
    return int.from_bytes(hashlib.sha256(f"{seed}/{index}".encode()).digest()[:6], "big")


def capacity(map_id):
    return len(load_map(map_id)["cities"]) // CITIES_PER_FACTION


def draw_lot(seed, player):
    """玩家抽到的籤，用來排參賽順序；居城、國家編號與玩家程式的種子都依順序分配。

    籤由比賽種子、NAME 與 AUTHOR 決定，和檔名、交件順序無關，改版後也不變；都相同（或都沒填）時才比檔案內容。
    """
    with open(player.path, "rb") as file:
        content = hashlib.sha256(file.read()).hexdigest()
    return [hashlib.sha256(json.dumps([seed, *part]).encode()).digest()
            for part in ((player.declared, player.author), (content,))]


def enlist(paths, bots=(), total=0, seed=0, progress=print):
    """載入所有玩家並抽籤排順序，人數不足 total 時以陪練補滿。回傳（參賽名單, [（檔案, 無法載入的原因）]）。"""
    entries, failed = [], []
    bots = bots[:max(0, total)]
    loaded = {}                 # 同一個陪練檔案只需載入一次
    for path, player in zip([*paths, *bots], load_players([(path, 0) for path in [*paths, *bots]])):
        if isinstance(player, PlayerProcess):
            player.close()
        loaded[path] = player

    def add(path, name=None, author=None):
        player = loaded[path]
        if isinstance(player, Exception):
            raise player
        tag = base = safe_filename(name or os.path.splitext(os.path.basename(path))[0])
        count = 2
        while tag in [e["tag"] for e in entries]:
            tag, count = f"{base}_{count}", count + 1
        title, count = name or player.name, 2
        while title in [e["name"] for e in entries]:        # 不能冒用別人的名號
            title, count = f"{name or player.name}（{count}）", count + 1
        entries.append({"path": os.path.abspath(path), "tag": tag, "name": title, "guard": player.guard,
                        "author": player.author if author is None else author, "bot": name is not None})

    for path in paths:
        if isinstance(loaded[path], Exception):
            failed.append((path, str(loaded[path])))
            progress(f"[略過] {path}：{loaded[path]}")
    ready = [path for path in paths if not isinstance(loaded[path], Exception)]
    for path in sorted(ready, key=lambda path: draw_lot(seed, loaded[path])):
        add(path)
    names = [n for n in DAIMYO if n not in [e["name"] for e in entries]]
    random.Random(seed).shuffle(names)
    for index in range(max(0, total - len(entries)) if bots else 0):
        path = bots[index % len(bots)]
        rank = "精銳陪練" if os.path.basename(os.path.dirname(path)) == "elite" else "陪練"
        add(path, names[index % len(names)], f"{rank}・{os.path.splitext(os.path.basename(path))[0]}")
    return entries, failed


def seats(count, rounds, turn, seed, map_id):
    """第 turn 場的居城分配。每場重新挑選居城，並讓玩家輪流坐到地圖的不同位置。"""
    homes = pick_homes(load_map(map_id), routes(map_id)[0], count, random.Random(seed + turn))
    chairs = list(range(count))
    random.Random(seed).shuffle(chairs)
    shift = round(turn * count / rounds)
    return [homes[(chair + shift) % count] for chair in chairs]


def play_war(entries, seed=0, map_id="japan", homes=None, max_days=None):
    """進行一場大戰，回傳（回放資料, [每位玩家的 {"issues", "printed"}]）。"""
    players = []
    try:
        players = load_players([(entry["path"], private_seed(seed, index)) for index, entry in enumerate(entries)])
        for player, entry in zip(players, entries):
            if isinstance(player, Exception):
                raise player
            player.name, player.author = entry["name"], entry["author"]
        match = Match(players, seed, map_id, homes, max_days)
        match.play()
        notes = [{"issues": condense(match.issues[fid]), "printed": "".join(match.players[fid].printed)}
                 for fid in match.factions]
        return match.replay(), notes
    finally:
        for player in players:
            if isinstance(player, PlayerProcess):
                player.close()


def war_job(job):
    """一場大戰（在獨立行程執行）：輸出回放與每位玩家的戰報，回傳摘要。"""
    turn, entries, seed, map_id, homes, max_days, folder = job
    replay, notes = play_war(entries, seed, map_id, homes, max_days)
    page = f"war_{turn}.html"
    write_replay(replay, os.path.join(folder, page))
    ranks = {}
    for entry, note, (fid, info) in zip(entries, notes, replay["factions"].items()):
        report = f"report_{entry['tag']}_{turn}.md"
        write_report(replay, fid, note, os.path.join(folder, report), turn)
        peak = max(h[0] for h in info["history"])
        ranks[entry["tag"]] = {"rank": info["rank"], "cities": info["history"][-1][0], "peak": peak,
                               "fallen_day": info["fallen_day"], "report": report, "problems": len(note["issues"])}
    result = replay["result"]
    winner = entries[list(replay["factions"]).index(result["winner"])]["tag"]
    return {"turn": turn, "seed": seed, "file": page, "days": result["days"], "reason": result["reason"],
            "unified": result["unified"], "winner": winner, "ranks": ranks}


def run_wars(entries, folder, rounds=1, seed=1, map_id="japan", max_days=None, failed=(), progress=print):
    """進行 rounds 場大戰並統計總排名。積分 = 每場排在自己後面的國家數，統一天下者再加總國數的一半。"""
    limit = capacity(map_id)
    if not 2 <= len(entries) <= limit:
        raise LoadError(f"此地圖需要 2~{limit} 個國家，目前 {len(entries)} 個")
    os.makedirs(folder, exist_ok=True)
    jobs = [(turn + 1, entries, seed + turn, map_id, seats(len(entries), rounds, turn, seed, map_id), max_days, folder)
            for turn in range(rounds)]
    progress(f"{len(entries)} 國，共 {rounds} 場")
    wars = []
    with concurrent.futures.ProcessPoolExecutor(max(1, min(rounds, os.cpu_count() or 2))) as pool:
        for war in pool.map(war_job, jobs):
            wars.append(war)
            progress(f"第 {war['turn']} 場：第 {war['days']} 天，{war['reason']}")

    standings = []
    for entry in entries:
        rows = [war["ranks"][entry["tag"]] for war in wars]
        crowns = sum(war["unified"] and war["winner"] == entry["tag"] for war in wars)
        points = sum(len(entries) - r["rank"] for r in rows) + crowns * (len(entries) / 2)
        standings.append({"tag": entry["tag"], "name": entry["name"], "author": entry["author"], "bot": entry["bot"],
                          "points": points, "crowns": crowns, "ranks": [r["rank"] for r in rows],
                          "average": sum(r["rank"] for r in rows) / rounds, "peak": max(r["peak"] for r in rows),
                          "reports": [r["report"] for r in rows], "problems": sum(r["problems"] for r in rows)})
    standings.sort(key=lambda r: (-r["points"], r["average"], r["tag"]))
    with open(os.path.join(folder, "standings.json"), "w", encoding="utf-8") as file:
        json.dump({"standings": standings, "wars": wars, "failed": list(failed)}, file, ensure_ascii=False, indent=1)
    write_index(standings, wars, failed, os.path.join(folder, "index.html"))
    return standings, wars
