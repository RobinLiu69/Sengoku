"""主程式端的玩家代理：每位玩家在獨立行程中執行，逾時或當機不會影響比賽。"""
from __future__ import annotations

import atexit
import json
import marshal
import os
import queue
import select
import socket
import subprocess
import sys
import threading
import time

from .model import as_text
from .worker import assemble

WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")
CALL_TIMEOUT = 2.0          # 每次呼叫的秒數上限
LOAD_TIMEOUT = 10.0
MAX_CRASHES = 3             # 逾時/當機次數上限，超過後不再呼叫該玩家的程式
MAX_THINKING = 300.0        # 整場比賽累計的運算秒數上限（CPU 時間），用完後不再呼叫


class LoadError(Exception):
    """玩家檔案無法載入。"""


class PollChannel:
    """直接向作業系統等待子行程的輸出（Linux、macOS）。"""

    def __init__(self, process):
        self.fd = process.stdout.fileno()
        self.buffer = b""
        self.ready = False          # wait() 已確認有資料可讀，不必再問一次

    def read(self, timeout):
        """讀一行回覆；逾時或行程結束時回傳 None。"""
        deadline = time.monotonic() + timeout
        while not self.buffer.endswith(b"\n"):
            if not self.ready and not self.wait([self], deadline - time.monotonic()):
                return None
            self.ready = False
            chunk = os.read(self.fd, 1 << 16)
            if not chunk:
                return None
            self.buffer += chunk
        line, self.buffer = self.buffer, b""
        return line

    @staticmethod
    def wait(channels, timeout):
        """等到至少一個有輸出，回傳它們；逾時則回傳空的 list。"""
        poller, table = select.poll(), {}
        for channel in channels:
            poller.register(channel.fd, select.POLLIN)
            table[channel.fd] = channel
        found = [table[fd] for fd, _ in poller.poll(max(0.0, timeout) * 1000)]
        for channel in found:
            channel.ready = True
        return found


class ThreadChannel:
    """用執行緒讀取子行程的輸出（Windows 不能對管線使用 poll）。"""

    def __init__(self, process):
        self.lines = queue.Queue()
        threading.Thread(target=self.pump, args=(process, self.lines), daemon=True).start()

    @staticmethod
    def pump(process, lines):
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    def read(self, timeout):
        try:
            return self.lines.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return None

    @staticmethod
    def wait(channels, timeout):
        """無法同時等待多個佇列：有人已經回覆就先收，否則從最早送出的開始收。"""
        return [c for c in channels if not c.lines.empty()] or channels[:1]


Channel = PollChannel if hasattr(select, "poll") else ThreadChannel


def launch_python(*args, **streams):
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH", "LD_LIBRARY_PATH")}
    env.update(PYTHONHASHSEED="0", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.Popen([sys.executable, "-s", WORKER, *args], stderr=subprocess.DEVNULL, env=env, **streams)


class Nursery:
    """主程式端的育成行程代理（見 worker.nursery）；Windows 不支援，改為每位玩家各自啟動 Python。"""

    supported = hasattr(os, "fork") and hasattr(socket, "send_fds")
    current = None

    def __init__(self):
        self.owner = os.getpid()
        self.control, remote = socket.socketpair()
        with remote:
            self.process = launch_python("--nursery", stdin=remote, stdout=subprocess.DEVNULL)
        self.control.settimeout(LOAD_TIMEOUT)

    @classmethod
    def get(cls):
        """目前行程專屬的育成行程；多場同時進行時，分身出來的行程要另外建立，不能共用連線。"""
        if cls.current and cls.current.owner != os.getpid():
            cls.current.control.close()             # 分身時連帶複製來的連線
            cls.current.process.returncode = 0      # 那是父行程的子行程，不由這裡等待
            cls.current = None
        cls.current = cls.current or cls()
        return cls.current

    @classmethod
    def shutdown(cls):
        nursery, cls.current = cls.current, None
        if nursery and nursery.owner == os.getpid():
            nursery.control.close()
            nursery.process.wait()

    def request(self, message, pipes=()):
        socket.send_fds(self.control, [json.dumps(message).encode()], pipes)
        answer = self.control.recv(64)
        if not answer:
            raise ConnectionError("育成行程已結束")
        return answer

    def spawn(self, path, seed):
        theirs_in, stdin = os.pipe()
        stdout, theirs_out = os.pipe()
        child = Offspring(self, open(stdin, "wb"), open(stdout, "rb"))
        try:
            child.pid = int(self.request({"path": path, "seed": seed}, [theirs_in, theirs_out]))
        except OSError:
            child.stdin.close()
            child.stdout.close()
            raise
        finally:
            os.close(theirs_in)
            os.close(theirs_out)
        return child


class Offspring:
    """由育成行程分身出的玩家行程，介面與 subprocess.Popen 用到的部分相同。"""

    def __init__(self, nursery, stdin, stdout):
        self.nursery, self.stdin, self.stdout, self.pid = nursery, stdin, stdout, None

    def kill(self):
        pid, self.pid = self.pid, None
        if pid and self.nursery is Nursery.current:
            try:
                self.nursery.request({"kill": pid})
            except OSError:         # 育成行程已不在，玩家也已一併終止
                Nursery.shutdown()

    def wait(self):
        """kill() 返回時已經回收完畢。"""


def start_worker(path, seed):
    if Nursery.supported:
        try:
            return Nursery.get().spawn(path, seed)
        except OSError:
            Nursery.shutdown()
    return launch_python(path, str(seed), stdin=subprocess.PIPE, stdout=subprocess.PIPE)


atexit.register(Nursery.shutdown)


class PlayerProcess:
    packed = True               # 告訴 Match：地圖與城池可以用精簡格式傳送

    def __init__(self, path, seed=0, timeout=CALL_TIMEOUT, wait=True):
        """wait=False 時只啟動行程就返回，之後要呼叫 join()；用來同時載入許多玩家。"""
        self.path = os.path.abspath(path)
        self.seed = seed
        self.timeout = timeout
        self.crashes = 0
        self.thinking = 0.0
        self.static = None      # 整場不變的地圖資料，重新啟動時要再送一次
        self.known = None       # 子行程目前記得的城池狀態（Sight）
        self.printed = []       # 玩家程式 print 的內容
        self.process = None
        self.launch()
        if wait:
            self.join()

    def join(self):
        """等待載入完成並讀取玩家資訊；檔案有問題時丟出 LoadError。"""
        hello = self.greet()
        stem = os.path.splitext(os.path.basename(self.path))[0]
        self.name = as_text(hello.get("name"), stem, 16)
        self.author = as_text(hello.get("author"), "", 24)
        self.hooks = set(hello["hooks"])
        if "command" not in self.hooks or "build" not in self.hooks:
            self.close()
            raise LoadError("必須定義 build(info) 與 command(state) 兩個函式")

    def launch(self):
        self.process = start_worker(self.path, self.seed)
        self.channel = Channel(self.process)
        self.known = None

    def greet(self):
        hello = self.receive(LOAD_TIMEOUT)
        if hello is None or not hello.get("ok"):
            self.close()
            raise LoadError(hello["error"] if hello else "載入逾時或行程異常結束")
        return hello

    def receive(self, timeout):
        line = self.channel.read(timeout)
        if line is None:
            return None
        try:
            data = json.loads(line.decode("ascii"))
        except (ValueError, RecursionError) as err:      # 例如巢狀太深的回傳值
            return {"ok": False, "error": f"{type(err).__name__}: 回傳內容無法解析"}
        for key in ("log", "error"):            # 無法寫進檔案的殘缺字元換成問號
            if data.get(key):
                data[key] = str(data[key]).encode("utf-8", "replace").decode("utf-8")
        if data.get("log"):
            self.printed.append(data["log"])
        return data

    def has(self, fn):
        return fn in self.hooks and self.crashes < MAX_CRASHES and self.thinking < MAX_THINKING

    def write(self, message):
        data = marshal.dumps(message)
        self.process.stdin.write(len(data).to_bytes(4, "little") + data)
        self.process.stdin.flush()

    def setup(self, static):
        """送出整場不變的資料；沒有回覆，錯誤會在下一次呼叫時發現。

        static 是 {"cities", "distance"}，或 Match.pack_static() 的精簡格式。
        """
        self.static = static if "world" in static else {"static": static}
        try:
            self.write(self.static)
        except OSError:
            self.close()

    def send(self, fn, state):
        """送出一次呼叫；state["cities"] 若是 Sight，只傳與子行程所知不同的城池。"""
        self.deadline = time.monotonic() + self.timeout
        try:
            if self.process is None:
                self.launch()
                self.greet()
                if self.static is not None:
                    self.write(self.static)
            sight = state.get("cities")
            if hasattr(sight, "since"):
                state = dict(state, cities=sight.since(self.known))
                self.known = sight
            self.write({"fn": fn, "state": state})
        except (OSError, LoadError):
            self.close()

    def collect(self):
        """取回 send() 的結果，回傳（結果, 錯誤訊息）。"""
        reply = self.receive(max(0.05, self.deadline - time.monotonic())) if self.process else None
        if reply is None:
            self.crashes += 1
            self.close()
            text = f"逾時（上限 {self.timeout} 秒）或行程異常結束，已重新啟動，全域變數會遺失"
            if self.crashes >= MAX_CRASHES:
                text += f"；累計 {MAX_CRASHES} 次，之後不再呼叫此程式"
            return None, text
        self.thinking += reply.get("cpu", 0.0)
        if self.thinking >= MAX_THINKING:
            return None, f"累計運算時間超過 {MAX_THINKING:.0f} 秒，之後不再呼叫此程式"
        return (reply["result"], None) if reply["ok"] else (None, reply["error"])

    def call(self, fn, state):
        self.send(fn, state)
        return self.collect()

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


def call_many(jobs, width=max(1, (os.cpu_count() or 2))):
    """jobs：[（玩家, 函式名, 產生 state 的函式）]，結果依序回傳。

    獨立行程的玩家同時運算，最多 width 位；有人算完就立刻補上下一位，準備 state 時前面的玩家也不必等。
    """
    results, running = [None] * len(jobs), {}

    def finish():
        """收下至少一位已完成、逾時或沒能啟動的玩家。"""
        ready = [p for p in running if not p.process]
        if not ready:
            rest = min([p.deadline for p in running]) - time.monotonic()
            done = Channel.wait([p.channel for p in running], rest)
            now = time.monotonic()
            ready = [p for p in running if p.channel in done or p.deadline <= now]
        for player in ready:
            results[running.pop(player)] = player.collect()

    for index, (player, fn, make) in enumerate(jobs):
        state = make()
        if not hasattr(player, "send"):
            results[index] = player.call(fn, state)
            continue
        while len(running) >= width:
            finish()
        player.send(fn, state)
        running[player] = index
    while running:
        finish()
    return results


def load_players(jobs):
    """jobs：[（檔案, 亂數種子）]。同時載入，回傳與 jobs 同順序的 PlayerProcess 或 LoadError / OSError。"""
    players, results = [], []
    for path, seed in jobs:
        try:
            players.append(PlayerProcess(path, seed, wait=False))
        except OSError as err:
            players.append(err)
    for player in players:
        try:
            if isinstance(player, PlayerProcess):
                player.join()
            results.append(player)
        except LoadError as err:
            results.append(err)
    return results


class LocalPlayer:
    """在主程式行程內執行的玩家（測試與平衡工具用）；資料同樣經過 JSON 轉換。"""

    def __init__(self, functions, name="測試", author=""):
        self.functions, self.name, self.author = functions, name, author
        self.static = None

    def has(self, fn):
        return callable(self.functions.get(fn))

    def setup(self, static):
        self.static = json.loads(json.dumps(static))

    def call(self, fn, state):
        result = self.functions[fn](assemble(self.static, json.loads(json.dumps(state))))
        return json.loads(json.dumps(result)), None
