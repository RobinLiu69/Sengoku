"""主程式端的玩家代理：每位玩家在獨立行程中執行，逾時或當機不會影響比賽。"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading

from .model import as_text

WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")
CALL_TIMEOUT = 2.0          # 每次呼叫的秒數上限
LOAD_TIMEOUT = 10.0
MAX_CRASHES = 3             # 逾時/當機次數上限，超過後不再呼叫該玩家的程式


class LoadError(Exception):
    """玩家檔案無法載入。"""


class PlayerProcess:
    def __init__(self, path, seed=0, timeout=CALL_TIMEOUT):
        self.path = os.path.abspath(path)
        self.seed = seed
        self.timeout = timeout
        self.crashes = 0
        self.printed = []       # 玩家程式 print 的內容
        self.process = None
        hello = self.start()
        stem = os.path.splitext(os.path.basename(path))[0]
        self.name = as_text(hello.get("name"), stem, 16)
        self.author = as_text(hello.get("author"), "", 24)
        self.hooks = set(hello["hooks"])
        if "command" not in self.hooks or "build" not in self.hooks:
            self.close()
            raise LoadError("必須定義 build(info) 與 command(state) 兩個函式")

    def start(self):
        env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH", "LD_LIBRARY_PATH")}
        env.update(PYTHONHASHSEED="0", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        self.process = subprocess.Popen(
            [sys.executable, "-s", WORKER, self.path, str(self.seed)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.replies = queue.Queue()
        threading.Thread(target=self.pump, args=(self.process, self.replies), daemon=True).start()
        hello = self.receive(LOAD_TIMEOUT)
        if hello is None or not hello.get("ok"):
            self.close()
            raise LoadError(hello["error"] if hello else "載入逾時或行程異常結束")
        return hello

    @staticmethod
    def pump(process, replies):
        for line in process.stdout:
            replies.put(line)
        replies.put(None)

    def receive(self, timeout):
        try:
            line = self.replies.get(timeout=timeout)
        except queue.Empty:
            return None
        if line is None:
            return None
        data = json.loads(line)
        if data.get("log"):
            self.printed.append(data["log"])
        return data

    def has(self, fn):
        return fn in self.hooks and self.crashes < MAX_CRASHES

    def call(self, fn, state):
        """回傳 （結果, 錯誤訊息）。"""
        reply = None
        try:
            if self.process is None:
                self.start()
            self.process.stdin.write((json.dumps({"fn": fn, "state": state}) + "\n").encode("utf-8"))
            self.process.stdin.flush()
            reply = self.receive(self.timeout)
        except (OSError, LoadError):
            pass
        if reply is None:
            self.crashes += 1
            self.close()
            text = f"逾時（上限 {self.timeout} 秒）或行程異常結束，已重新啟動，全域變數會遺失"
            if self.crashes >= MAX_CRASHES:
                text += f";累計 {MAX_CRASHES} 次，之後不再呼叫此程式"
            return None, text
        return (reply["result"], None) if reply["ok"] else (None, reply["error"])

    def close(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process.stdin.close()
            self.process.stdout.close()
            self.process = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
