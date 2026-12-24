"""玩家程式的執行行程（子行程）。由 sandbox.py 啟動。

收：4 位元組長度＋marshal（只有主程式會寫入，內容可信）；送：每行一個 JSON（來自玩家，不可信，所以不用 marshal）。

防護分四層：AST 檢查 → 受限的內建函式與模組 → 交出開檔與操作其他行程的能力 → 獨立行程（逾時即終止、記憶體上限）。
目的是防止作弊與意外，並非能抵擋惡意攻擊者的安全沙箱。
"""
import ast
import builtins
import dataclasses
import functools
import gc
import importlib
import io
import json
import marshal
import operator
import os
import random
import sys
import time
import types

ALLOWED_MODULES = ("math", "random", "collections", "itertools", "functools", "heapq", "bisect",
                   "statistics", "dataclasses", "enum", "typing", "json", "copy", "string", "re", "__future__")
HIDDEN = {"typing": {"get_type_hints", "ForwardRef", "evaluate_forward_ref"}, "dataclasses": {"make_dataclass"},
          "json": {"load", "dump"}, "random": {"SystemRandom"}, "string": {"Formatter"}, "enum": {"global_enum"}}
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "input", "breakpoint", "globals", "locals", "vars",
                   "help", "exit", "quit", "memoryview", "__import__", "__builtins__", "__loader__", "__spec__"}
FORBIDDEN_ATTRS = {"gi_frame", "gi_code", "cr_frame", "cr_code", "ag_frame", "ag_code", "tb_frame", "tb_next",
                   "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "func_globals", "mro", "_convert_"}
ALLOWED_DUNDER_ATTRS = {"__init__", "__name__", "__post_init__"}
OFF_LIMITS = {"open", "os", "subprocess", "_posixsubprocess", "socket", "signal", "resource", "ctypes", "mmap", "shutil", "tempfile",
              "glob", "pathlib", "fcntl", "pty", "syslog", "sqlite3", "winreg", "_winapi", "msvcrt", "webbrowser", "urllib", "http"}
HOOKS = ("build", "command", "engage", "battle")
MAX_LOG = 20000
MAX_REPLY = 1000000


class Forbidden(Exception):
    pass


def check_attr(name, line):
    if name.startswith("__") and name not in ALLOWED_DUNDER_ATTRS or name in FORBIDDEN_ATTRS:
        raise Forbidden(f"第 {line} 行：不可存取屬性 {name}")


def check_source(tree):
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or "."]
            if isinstance(node, ast.ImportFrom) and node.level:
                raise Forbidden(f"第 {line} 行：不可使用相對 import")
            for name in names:
                if name not in ALLOWED_MODULES and name != "collections.abc":
                    raise Forbidden(f"第 {line} 行：不可 import {name}。可用模組：{', '.join(ALLOWED_MODULES)}")
            for alias in node.names if isinstance(node, ast.ImportFrom) else ():
                check_attr(alias.name, line)
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            raise Forbidden(f"第 {line} 行：不可使用 {node.id}")
        elif isinstance(node, ast.Attribute):
            check_attr(node.attr, line)
        elif isinstance(node, ast.MatchClass):          # case 類別(屬性=...) 也會讀取屬性
            if node.patterns:
                raise Forbidden(f"第 {line} 行：case 的類別樣式不可用位置參數，請改寫成 int() as x 或 類別(屬性=x)")
            for name in node.kwd_attrs:
                check_attr(name, line)


def is_main_guard(node):
    """`if __name__ == "__main__":` 區塊是玩家的自我檢查，比賽時整段移除。"""
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__")


def safe_attr_name(name):
    if not isinstance(name, str) or name.startswith("_") or name in FORBIDDEN_ATTRS:
        raise AttributeError(f"不可存取屬性 {name!r}")
    return name


def wraps(wrapped):
    """functools.wraps，但不能指定要複製哪些屬性。"""
    return functools.wraps(wrapped)


def update_wrapper(wrapper, wrapped):
    return functools.update_wrapper(wrapper, wrapped)


def dataclass(cls=None, /, **options):
    """dataclasses.dataclass 會把欄位名稱拼進程式碼執行，所以只接受正常的名稱。"""
    def build(cls):
        fields = type.__getattribute__(cls, "__dict__").get("__annotations__")
        if fields is not None:
            fields = dict(fields)
            for name in fields:
                if type(name) is not str or not name.isidentifier() or name.startswith("__"):
                    raise TypeError(f"dataclass 的欄位名稱不可以是 {name!r}")
            type.__setattr__(cls, "__annotations__", fields)
        return dataclasses.dataclass(cls, **options)
    return build if cls is None else build(cls)


SAFER = {"functools": {"wraps": wraps, "update_wrapper": update_wrapper}, "dataclasses": {"dataclass": dataclass}}


def public_module(name):
    """只含公開、非模組成員的模組替身，避免透過 dataclasses.sys 之類的途徑取得系統模組。"""
    real = importlib.import_module(name)
    proxy = types.ModuleType(name)
    for key in getattr(real, "__all__", None) or dir(real):
        value = getattr(real, key, None)
        if key.startswith("_") or isinstance(value, types.ModuleType) or key in HIDDEN.get(name, ()):
            continue
        setattr(proxy, key, value)
    if name == "__future__":
        proxy.annotations = real.annotations
    for key, value in SAFER.get(name, {}).items():
        setattr(proxy, key, value)
    return proxy


def make_builtins():
    modules = {}

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "collections.abc":
            top = guarded_import("collections")
            if not hasattr(top, "abc"):
                top.abc = public_module("collections.abc")
            return top.abc if fromlist else top
        if level or name not in ALLOWED_MODULES:
            raise ImportError(f"不可 import {name}")
        if name not in modules:
            modules[name] = public_module(name)
        return modules[name]

    safe = {k: v for k, v in vars(builtins).items() if k not in FORBIDDEN_NAMES}
    safe["__import__"] = guarded_import
    safe["__build_class__"] = builtins.__build_class__
    safe["getattr"] = lambda obj, name, *default: getattr(obj, safe_attr_name(name), *default)
    safe["setattr"] = lambda obj, name, value: setattr(obj, safe_attr_name(name), value)
    safe["delattr"] = lambda obj, name: delattr(obj, safe_attr_name(name))
    safe["hasattr"] = lambda obj, name: isinstance(name, str) and not name.startswith("_") and hasattr(obj, name)
    return safe


def expand(world, order):
    """由各國共用的地圖資料，展開成某國的版本：城池一律依 order（離該國居城由近到遠）排列。"""
    place = {cid: i for i, cid in enumerate(order)}
    column = {cid: i for i, cid in enumerate(world["names"])}
    pick = operator.itemgetter(*[column[cid] for cid in order])
    cities = {}
    for cid in order:
        city = world["cities"][cid]
        near = sorted(city["neighbors"], key=place.get)
        cities[cid] = dict(city, neighbors={n: city["neighbors"][n] for n in near}, roads={n: city["roads"][n] for n in near})
    rows = world["distance"]
    return {"live": world["live"], "cities": cities, "distance": {a: dict(zip(order, pick(rows[column[a]]))) for a in order}}


def assemble(static, state):
    """把開局時收到的地圖資料併入每次的 state，省去每天重複傳送。"""
    if static and "cities" in state:
        state["cities"] = {cid: {**static["cities"][cid], **now} for cid, now in state["cities"].items()}
        state["distance"] = static["distance"]
    return state


class Atlas:
    """還原主程式的精簡格式：地圖記在這裡，每天只會收到有變動的城池，更新後交給玩家一份完整的複本。"""

    def __init__(self, static):
        self.static = static
        self.columns = static["live"]                   # 每日變動的欄位
        self.cities = {cid: {**city, **dict.fromkeys(self.columns)} for cid, city in static["cities"].items()}

    def assemble(self, state):
        changes = state.get("cities")
        if not isinstance(changes, list):
            return assemble(self.static, state)
        for cid, *now in changes:
            self.cities[cid].update(zip(self.columns, now))
        state["cities"] = {cid: {**city, "buildings": city["buildings"][:]} for cid, city in self.cities.items()}
        state["distance"] = self.static["distance"]
        if "my_armies" in state:        # command()：部隊與各國資料是序列化好的位元組，由各國共用
            load = marshal.loads
            public, known = load(state["factions"]), state.pop("known")
            state["factions"] = {f: {**public[f], **known[f]} for f in known}
            state["my_armies"] = [{**load(army), "seen": day} for army, day in state["my_armies"]]
            foes = []
            for side, army, day, guess in state["enemy_armies"]:
                view = load(army)
                view["faction"], view["seen"] = side, day
                if guess:                   # 遠望的概數
                    view["soldiers"], view["power"] = guess
                foes.append(view)
            state["enemy_armies"] = foes
        return state


def disarm():
    """執行玩家程式之前，限制記憶體，並交出開檔、啟動程式與操作其他行程的能力。

    這樣就算有人繞過前兩層檢查，也碰不到別人的檔案與行程。之後無法再載入新模組，所以先把可用的都載入。
    """
    for name in (*ALLOWED_MODULES, "collections.abc"):
        importlib.import_module(name)
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_NOFILE, (0, 0))      # 已開啟的管線不受影響
    except Exception:       # Windows 沒有 resource 模組
        pass
    for name in ("resource", "_posixsubprocess", "_ctypes"):
        sys.modules.pop(name, None)

    def audit(event, args, banned=frozenset(OFF_LIMITS)):      # 直譯器層級的檢查，裝上之後無法移除
        if event.partition(".")[0] in banned:
            raise PermissionError(f"不可使用 {event}")
    sys.addaudithook(audit)


def describe_error(filename):
    """錯誤訊息只保留玩家檔案內的行號。"""
    kind, value, trace = sys.exc_info()
    lines = []
    while trace:
        if trace.tb_frame.f_code.co_filename == filename:
            lines.append(trace.tb_lineno)
        trace = trace.tb_next
    if isinstance(value, SyntaxError):
        lines = [value.lineno]
    where = f"（第 {lines[-1]} 行）" if lines else ""
    return f"{kind.__name__}: {str(value)[:300]}{where}"


def main(path, seed):
    channel = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    requests = os.fdopen(os.dup(sys.stdin.fileno()), "rb", 1 << 16)
    sys.stdin = io.StringIO()
    sys.path[:] = [p for p in sys.path if os.path.abspath(p) != os.path.dirname(os.path.abspath(__file__))]
    spent = 0

    def reply(data, result=None):
        """result 是已經轉成 JSON 的回傳值，直接接進回覆，不必再轉一次。"""
        nonlocal spent
        printed = sys.stdout.getvalue()
        if printed:
            data["log"] = printed[:max(0, MAX_LOG - spent)]
            spent += len(printed)
            sys.stdout = io.StringIO()
        text = json.dumps(data)
        if result is not None:
            text = f'{{"result": {result}, {text[1:]}'
        channel.write(text.encode("ascii") + b"\n")
        channel.flush()

    sys.stdout = sys.stderr = io.StringIO()
    filename = "strategy.py"
    module = types.ModuleType("strategy")
    sys.modules["strategy"] = module
    try:
        with open(path, encoding="utf-8-sig") as file:
            source = file.read()
        tree = ast.parse(source, filename)
        tree.body = [node for node in tree.body if not is_main_guard(node)]
        check_source(tree)
        disarm()
        random.seed(seed)
        module.__dict__["__builtins__"] = make_builtins()
        exec(compile(tree, filename, "exec"), module.__dict__)
    except BaseException:
        reply({"ok": False, "error": describe_error(filename)})
        return
    hooks = [h for h in HOOKS if callable(module.__dict__.get(h))]
    reply({"ok": True, "hooks": hooks, "name": str(module.__dict__.get("NAME", ""))[:100],
           "author": str(module.__dict__.get("AUTHOR", ""))[:100]})

    atlas = None
    gc.set_threshold(20000, 20, 20)         # state 都是短命的資料，少做幾次全面掃描
    while True:
        size = requests.read(4)
        if len(size) < 4:
            return
        request = marshal.loads(requests.read(int.from_bytes(size, "little")))
        if "fn" not in request:
            atlas = Atlas(request["static"] if "static" in request
                          else expand(marshal.loads(request["world"]), request["order"]))
            gc.collect()
            gc.freeze()                     # 地圖整場不變，之後的垃圾回收不必再掃描
            continue
        began = time.process_time()
        try:
            state = request["state"]
            result = json.dumps(module.__dict__[request["fn"]](atlas.assemble(state) if atlas else state))
            if len(result) > MAX_REPLY:
                raise ValueError("回傳內容過大")
            reply({"ok": True, "cpu": time.process_time() - began}, result)
        except BaseException:
            reply({"ok": False, "error": describe_error(filename), "cpu": time.process_time() - began})


def nursery():
    """育成行程：先載入好所有模組，每收到一個請求就分身出一個玩家行程，省去重新啟動 Python 的時間。

    標準輸入是與主程式相連的 socket。收 {"path", "seed"}＋兩個管線，回覆行程編號；收 {"kill": 編號} 則終止該玩家。
    玩家行程由這裡回收，所以編號不會被系統挪作他用；主程式結束時，殘留的玩家也一併終止。
    """
    import signal
    import socket
    for name in (*ALLOWED_MODULES, "collections.abc"):
        importlib.import_module(name)
    control = socket.socket(fileno=os.dup(0))
    alive = set()
    gc.collect()
    gc.freeze()

    def end(pid):
        alive.discard(pid)
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)

    while True:
        data, pipes, _, _ = socket.recv_fds(control, 1 << 16, 2)
        if not data:
            for pid in list(alive):
                end(pid)
            return
        request = json.loads(data)
        if "kill" in request:
            end(request["kill"])
            control.sendall(b"ok")
            continue
        pid = os.fork()
        if pid == 0:
            try:
                control.close()
                for target, pipe in enumerate(pipes):
                    os.dup2(pipe, target)
                    os.close(pipe)
                main(request["path"], request["seed"])
            finally:
                os._exit(0)
        for pipe in pipes:
            os.close(pipe)
        alive.add(pid)
        control.sendall(str(pid).encode())


if __name__ == "__main__":
    if sys.argv[1] == "--nursery":
        nursery()
    else:
        main(sys.argv[1], int(sys.argv[2]))
