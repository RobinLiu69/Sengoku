"""主程式端的玩家代理：每位玩家在獨立行程中執行，逾時或當機不會影響比賽。

玩家行程回報的內容一律不可信：大小、型別、巢狀深度與數值都在這裡檢查，運算時間由主程式自己向作業系統查。
"""
from __future__ import annotations

import atexit
import json
import marshal
import os
import queue
import re
import select
import socket
import subprocess
import sys
import threading
import time

from .model import as_text
from .worker import HOOKS, MAX_LOG, assemble

WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")
CALL_TIMEOUT = 2.0          # 每次呼叫的秒數上限（CPU 時間；電腦忙碌而輪不到時會再等）
PATIENCE = 5                # 最多等到時限的幾倍，不論對方有沒有在運算
LOAD_TIMEOUT = 10.0
FIELD = ("engage", "battle")    # 戰場上的呼叫：次數由對手決定，所以和國政（build、command）分開計算下面兩項上限
MAX_CRASHES = 3             # 逾時/當機次數上限，超過後不再呼叫
MAX_THINKING = 300.0        # 整場比賽累計的運算秒數上限（CPU 時間），用完後不再呼叫
MAX_LINE = 4_000_000        # 一則回覆的位元組上限
MAX_DEPTH = 60              # 回傳值的巢狀層數上限
HUGE = 10 ** 15             # 回傳的數字超過這個範圍時以此為限


class LoadError(Exception):
    """玩家檔案無法載入。"""


def tidy_int(text):
    return int(text) if len(text) < 16 else -HUGE if text[0] == "-" else HUGE


def tidy_float(text):
    return max(-float(HUGE), min(float(HUGE), float(text)))


DECODER = json.JSONDecoder(parse_int=tidy_int, parse_float=tidy_float, parse_constant=lambda _: None)
PLAIN = json.JSONDecoder(parse_constant=lambda _: None)     # 沒有大數字時用，不必逐一檢查每個數字，快得多
LONG = re.compile(rb"[0-9]{16}|[0-9][eE]")                  # 可能超過 HUGE 的數字：16 位以上，或有指數


def too_deep(value):
    level = [value]             # 一層一層往下看，只留下還有內容的 dict 與 list
    for _ in range(MAX_DEPTH):
        level = [x for item in level for x in (item.values() if isinstance(item, dict) else item) if isinstance(x, (dict, list))]
        if not level:
            return False
    return True


def decode(line):
    """解讀玩家行程的一則回覆，回傳欄位與型別都確定的 dict。"""
    try:
        data = (DECODER if LONG.search(line) else PLAIN).decode(line.decode("ascii"))
        if not isinstance(data, dict) or too_deep(data):
            raise ValueError
    except (ValueError, RecursionError):
        return {"ok": False, "error": "回傳內容無法解析或巢狀太深", "cpu": None, "log": "", "result": None}

    def text(key):          # 殘缺的字元換成問號，否則寫不進報表
        return data[key].encode("utf-8", "replace").decode("utf-8") if isinstance(data.get(key), str) else ""
    cpu = data.get("cpu")
    return {**data, "ok": data.get("ok") is True, "error": text("error")[:400], "log": text("log")[:MAX_LOG], "result": data.get("result"),
            "cpu": cpu if type(cpu) in (int, float) else None}


def cpu_clock(pid):
    """某個行程至今用掉的 CPU 秒數，由作業系統提供；只有 Linux 支援，其他系統或行程已結束時為 None。"""
    try:
        return time.clock_gettime((~pid << 3) | 2)
    except (AttributeError, OSError, OverflowError, TypeError):
        return None


class PollChannel:
    """以不阻塞的管線與子行程收發（Linux、macOS）。

    read()、write() 的 patience 是函式，回傳還可以等幾秒，0 以下表示不再等。
    """

    def __init__(self, process):
        self.fd, self.out = process.stdout.fileno(), process.stdin.fileno()
        os.set_blocking(self.out, False)
        self.buffer = bytearray()
        self.ready = False          # wait() 已確認有資料可讀，不必再問一次

    def read(self, patience):
        """讀一行回覆；逾時、太長或行程結束時回傳 None。"""
        while not self.buffer.endswith(b"\n"):
            if not self.ready:
                rest = patience()
                if rest <= 0:
                    return None
                if not self.wait([self], rest):
                    continue
            self.ready = False
            chunk = os.read(self.fd, 1 << 16)
            self.buffer += chunk
            if not chunk or len(self.buffer) > MAX_LINE:
                return None
        line, self.buffer = bytes(self.buffer), bytearray()
        return line

    def write(self, data, patience):
        """送出資料；對方一直不收就丟出 TimeoutError，主程式不會跟著卡住。"""
        view, poller = memoryview(data), select.poll()
        poller.register(self.out, select.POLLOUT)
        while view:
            try:
                view = view[os.write(self.out, view):]
            except BlockingIOError:
                rest = patience()
                if rest <= 0:
                    raise TimeoutError("玩家行程沒有接收資料") from None
                poller.poll(rest * 1000)

    def close(self):
        pass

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
    """用執行緒收發（Windows 不能對管線使用 poll）；對方不收資料時卡住的是執行緒，不是主程式。"""

    def __init__(self, process):
        self.lines, self.outbox = queue.Queue(), queue.Queue()
        for work, box in ((self.pump, self.lines), (self.push, self.outbox)):
            threading.Thread(target=work, args=(process, box), daemon=True).start()

    @staticmethod
    def pump(process, lines):
        try:
            line = process.stdout.readline(MAX_LINE)
            while line.endswith(b"\n"):
                lines.put(line)
                line = process.stdout.readline(MAX_LINE)
        except (OSError, ValueError):       # 管線已經關閉
            pass
        lines.put(None)

    @staticmethod
    def push(process, outbox):
        try:
            for data in iter(outbox.get, None):
                process.stdin.write(data)
                process.stdin.flush()
        except (OSError, ValueError):
            pass

    def read(self, patience):
        while True:
            rest = patience()
            try:
                return self.lines.get(timeout=max(0.0, rest))
            except queue.Empty:
                if rest <= 0:
                    return None

    def write(self, data, patience):
        self.outbox.put(data)

    def close(self):
        self.outbox.put(None)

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
        self.failures = {"國政": 0, "戰場": 0}          # 逾時/當機的次數
        self.spent = {"國政": 0.0, "戰場": 0.0}         # 累計的運算秒數
        self.latest = {}        # {函式名: 上一次呼叫的運算秒數}
        self.meter = 0.0        # 上次結算時，目前這個子行程用掉的 CPU 秒數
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
        self.guard = hello.get("guard") if hello.get("guard") in ("kernel", "limits") else "none"     # 隔離等級，見 lockdown.py
        stem = os.path.splitext(os.path.basename(self.path))[0]
        self.declared = as_text(hello.get("name"), "", 16)      # 檔案裡填的 NAME；沒填時顯示名稱改用檔名
        self.name = self.declared or stem
        self.author = as_text(hello.get("author"), "", 24)
        hooks = hello.get("hooks")
        self.hooks = {h for h in HOOKS if isinstance(hooks, list) and h in hooks}
        if "command" not in self.hooks or "build" not in self.hooks:
            self.close()
            raise LoadError("必須定義 build(info) 與 command(state) 兩個函式")

    @staticmethod
    def phase(fn):
        return "戰場" if fn in FIELD else "國政"

    @property
    def crashes(self):
        return sum(self.failures.values())

    @property
    def thinking(self):
        return sum(self.spent.values())

    def launch(self):
        self.process = start_worker(self.path, self.seed)
        self.channel = Channel(self.process)
        self.known, self.meter = None, 0.0

    def greet(self):
        self.expect(LOAD_TIMEOUT)
        hello = self.receive()
        if hello is None or not hello["ok"]:
            self.close()
            raise LoadError(hello["error"] if hello else "載入逾時或行程異常結束")
        self.settle(hello["cpu"])
        return hello

    # ---------------------------------------------------------------- 計時
    def expect(self, timeout):
        """開始計時：timeout 秒內要完成。"""
        self.allowed = timeout
        self.deadline = time.monotonic() + timeout
        self.limit = time.monotonic() + PATIENCE * timeout

    def patience(self):
        """還可以等幾秒，0 以下表示逾時。電腦忙碌而輪不到玩家運算時，把沒用到的時間補給他，最多等到 PATIENCE 倍。"""
        now = time.monotonic()
        if now >= self.deadline:
            clock = cpu_clock(self.process.pid)
            if clock is not None:
                rest = self.allowed - (clock - self.meter)
                if rest > 0.005:
                    self.deadline = min(self.limit, now + rest)
        return self.deadline - now

    def settle(self, reported):
        """結算這次呼叫用掉的 CPU 秒數；以作業系統的紀錄為準，查不到才採用玩家行程回報的。"""
        clock = cpu_clock(self.process.pid) if self.process else None
        total = max(self.meter, reported or 0.0 if clock is None else clock)
        used, self.meter = total - self.meter, total
        return used

    # ---------------------------------------------------------------- 收發
    def receive(self):
        line = self.channel.read(self.patience)
        if line is None:
            return None
        data = decode(line)
        room = MAX_LOG - sum(map(len, self.printed))
        if data["log"] and room > 0:
            self.printed.append(data["log"][:room])
        return data

    def has(self, fn):
        phase = self.phase(fn)
        return fn in self.hooks and self.failures[phase] < MAX_CRASHES and self.spent[phase] < MAX_THINKING

    def write(self, message):
        data = marshal.dumps(message)
        self.channel.write(len(data).to_bytes(4, "little") + data, self.patience)

    def setup(self, static):
        """送出整場不變的資料；沒有回覆，錯誤會在下一次呼叫時發現。

        static 是 {"cities", "distance"}，或 Match.pack_static() 的精簡格式。
        """
        self.static = static if "world" in static else {"static": static}
        try:
            self.expect(LOAD_TIMEOUT)
            self.write(self.static)
        except OSError:
            self.close()

    def send(self, fn, state):
        """送出一次呼叫；state["cities"] 若是 Sight，只傳與子行程所知不同的城池。"""
        self.calling = fn
        try:
            if self.process is None:
                self.launch()
                self.greet()
                if self.static is not None:
                    self.write(self.static)
            self.expect(self.timeout)
            sight = state.get("cities")
            if hasattr(sight, "since"):
                state = dict(state, cities=sight.since(self.known))
                self.known = sight
            self.write({"fn": fn, "state": state})
        except (OSError, LoadError):
            self.close()

    def collect(self):
        """取回 send() 的結果，回傳（結果, 錯誤訊息）。"""
        phase = self.phase(self.calling)
        reply = self.receive() if self.process else None
        self.latest[self.calling] = used = self.settle(reply and reply["cpu"])
        self.spent[phase] += used
        after = "之後會戰一律改用預設行為" if phase == "戰場" else "之後不再呼叫 command()"
        if reply is None:
            self.failures[phase] += 1
            self.close()
            text = f"逾時（上限 {self.timeout} 秒）或行程異常結束，已重新啟動，全域變數會遺失"
            if self.failures[phase] >= MAX_CRASHES:
                text += f"；{phase}累計 {MAX_CRASHES} 次，{after}"
            return None, text
        if self.spent[phase] >= MAX_THINKING:
            return None, f"{phase}累計運算時間超過 {MAX_THINKING:.0f} 秒，{after}"
        return (reply["result"], None) if reply["ok"] else (None, reply["error"])

    def call(self, fn, state):
        self.send(fn, state)
        return self.collect()

    def close(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.channel.close()
            for pipe in (self.process.stdin, self.process.stdout):
                try:
                    pipe.close()
                except OSError:             # 還有沒送完的資料
                    pass
            self.process = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def call_many(jobs, width=max(1, (os.cpu_count() or 2))):
    """jobs：[（玩家, 函式名, 產生 state 的函式）]，結果依序回傳。

    獨立行程的玩家同時運算，最多 width 位；有人算完就立刻補上下一位，準備 state 時前面的玩家也不必等。
    上次算得久的先開始，免得最後只剩他一個人在算；所以各國 state 的準備順序不固定，不可以影響比賽結果。
    """
    results, running = [None] * len(jobs), {}

    def finish():
        """收下至少一位已完成、逾時或沒能啟動的玩家。"""
        ready = [p for p in running if not p.process]
        if not ready:
            done = Channel.wait([p.channel for p in running], min([p.patience() for p in running]))
            ready = [p for p in running if p.channel in done or p.patience() <= 0]
        for player in ready:
            results[running.pop(player)] = player.collect()

    for index in sorted(range(len(jobs)), key=lambda i: -getattr(jobs[i][0], "latest", {}).get(jobs[i][1], 0.0)):
        player, fn, make = jobs[index]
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
