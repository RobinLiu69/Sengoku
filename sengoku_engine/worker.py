"""玩家程式的執行行程（子行程）。由 sandbox.py 啟動。

收：4 位元組長度＋marshal（只有主程式會寫入，內容可信）；送：每行一個 JSON（來自玩家，不可信，所以不用 marshal）。

防護分四層：檢查語法樹 → 只給安全的內建函式與模組 → 作業系統鎖住整個行程（lockdown.py）→ 主程式不相信這裡回報的任何內容（sandbox.py）。
前兩層防止作弊與意外；真正擋住惡意程式的是第三層。
"""
import _string
import ast
import builtins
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
# 會執行字串、讀寫檔案，或能用名稱取得任意屬性的功能
HIDDEN = {"typing": {"get_type_hints", "ForwardRef", "evaluate_forward_ref"}, "dataclasses": {"make_dataclass"},
          "json": {"load", "dump", "JSONEncoder", "JSONDecoder"}, "random": {"SystemRandom"}, "string": {"Formatter"},
          "functools": {"singledispatch", "singledispatchmethod"}, "collections": {"UserString"},
          "enum": {"global_enum", "global_enum_repr", "global_flag_repr", "global_str", "pickle_by_global_name", "pickle_by_enum_name"}}
BUILTINS = """abs aiter all anext any ascii bin bool bytearray bytes callable chr classmethod complex dict dir divmod enumerate filter float
format frozenset hash hex id int isinstance issubclass iter len list map max min next object oct ord pow print property range repr reversed
round set slice sorted staticmethod str sum super tuple type zip Ellipsis NotImplemented __build_class__ __debug__""".split()
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "input", "breakpoint", "globals", "locals", "vars",
                   "help", "exit", "quit", "memoryview", "__import__", "__builtins__", "__loader__", "__spec__"}
FORBIDDEN_ATTRS = {"gi_frame", "gi_code", "cr_frame", "cr_code", "ag_frame", "ag_code", "tb_frame", "tb_next",
                   "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "func_globals", "mro", "_convert_", "_evaluate"}
# 能從任何物件一路走到系統模組的屬性
SYSTEM_ATTRS = {"__class__", "__base__", "__bases__", "__mro__", "__subclasses__", "__globals__", "__code__", "__closure__", "__func__",
                "__self__", "__builtins__", "__getattribute__", "__reduce__", "__reduce_ex__", "__traceback__", "__wrapped__", "__dict__"}
ALLOWED_DUNDER_ATTRS = {"__init__", "__name__", "__post_init__"}
FORMATTERS = {"format", "format_map"}       # 範本裡的 {0.x} 會讀取屬性，要另外檢查
HOOKS = ("build", "command", "engage", "battle")
MAX_SOURCE = 1 << 20            # 策略檔大小上限
MAX_LOG = 20000
MAX_REPLY = 1000000


class Forbidden(Exception):
    pass


def forbidden_attr(name):
    return name.startswith("__") and name not in ALLOWED_DUNDER_ATTRS or name in FORBIDDEN_ATTRS


def risky_attr(name):
    """函式庫產生的程式碼會用到 __class__ 之類的屬性，只擋能通往系統的。"""
    return name in SYSTEM_ATTRS and name != "__class__" or name in FORBIDDEN_ATTRS


def check_source(tree, forbidden=forbidden_attr):
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or "."]
            if isinstance(node, ast.ImportFrom) and node.level:
                raise Forbidden(f"第 {line} 行：不可使用相對 import")
            for name in names:
                if name not in ALLOWED_MODULES and name != "collections.abc":
                    raise Forbidden(f"第 {line} 行：不可 import {name}。可用模組：{', '.join(ALLOWED_MODULES)}")
            for name in [a.name for a in node.names if isinstance(node, ast.ImportFrom)]:
                if forbidden(name):
                    raise Forbidden(f"第 {line} 行：不可存取屬性 {name}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            raise Forbidden(f"第 {line} 行：不可使用 {node.id}")
        elif isinstance(node, ast.Attribute):
            if forbidden(node.attr):
                raise Forbidden(f"第 {line} 行：不可存取屬性 {node.attr}")
        elif type(node).__name__ == "MatchClass":       # case 物件(屬性=變數) 也是存取屬性
            if node.patterns:                           # 位置參數讀哪個屬性由 __match_args__ 決定，這裡看不出來
                raise Forbidden(f"第 {line} 行：case 的類別樣式不可用位置參數，請改寫成 int() as x 或 類別(屬性=x)")
            for name in node.kwd_attrs:
                if forbidden(name) or name in FORMATTERS:
                    raise Forbidden(f"第 {line} 行：不可存取屬性 {name}")


class GuardFormat(ast.NodeTransformer):
    """把 x.format 改寫成 __format_guard__(x, "format")，由 format_guard() 檢查範本。"""

    def visit_Attribute(self, node):
        self.generic_visit(node)
        if node.attr not in FORMATTERS or not isinstance(node.ctx, ast.Load):
            return node
        call = ast.Call(ast.Name("__format_guard__", ast.Load()), [node.value, ast.Constant(node.attr)], [])
        return ast.fix_missing_locations(ast.copy_location(call, node))


def check_template(text):
    """格式範本裡的欄位也要遵守屬性的限制，例如 "{0.__class__}"。"""
    for _, field, spec, _ in _string.formatter_parser(text):
        if field:
            for is_attr, name in _string.formatter_field_name_split(field)[1]:
                if is_attr:
                    safe_attr_name(name)
        if spec:
            check_template(spec)


def format_guard(obj, name):
    """取得 obj.format；若是字串的格式化方法，先檢查範本再執行。"""
    value = getattr(obj, name)
    plain = getattr(str, name)
    if value is plain or type(value) is type(plain) and value == plain:
        def unbound(text, *args, **kwargs):
            check_template(text)
            return plain(text, *args, **kwargs)
        return unbound
    text = getattr(value, "__self__", None)
    if type(value) is types.BuiltinMethodType and isinstance(text, str):
        def bound(*args, **kwargs):
            check_template(text)
            return plain(text, *args, **kwargs)
        return bound
    return value


def is_main_guard(node):
    """`if __name__ == "__main__":` 區塊是玩家的自我檢查，比賽時整段移除。"""
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__")


def safe_attr_name(name):
    if not isinstance(name, str) or name.startswith("_") or name in FORBIDDEN_ATTRS:
        raise AttributeError(f"不可存取屬性 {name!r}")
    return name


def update_wrapper(wrapper, wrapped, assigned=None, updated=None):
    """functools.update_wrapper 的替身：只抄名稱與說明，不接受自訂的屬性清單。"""
    if type(wrapped) is types.FunctionType and type(wrapper) is types.FunctionType:
        wrapper.__name__, wrapper.__qualname__, wrapper.__doc__ = wrapped.__name__, wrapped.__qualname__, wrapped.__doc__
        wrapper.__dict__.update(wrapped.__dict__)
    return wrapper


def wraps(wrapped, assigned=None, updated=None):
    return lambda wrapper: update_wrapper(wrapper, wrapped)


REPLACED = {"functools": {"update_wrapper": update_wrapper, "wraps": wraps}}


def public_module(name):
    """只含公開、非模組成員的模組替身，避免透過 dataclasses.sys 之類的途徑取得系統模組。"""
    real = importlib.import_module(name)
    proxy = types.ModuleType(name)
    for key in getattr(real, "__all__", None) or dir(real):
        value = getattr(real, key, None)
        if key.startswith("_") or isinstance(value, types.ModuleType) or key in HIDDEN.get(name, ()):
            continue
        setattr(proxy, key, REPLACED.get(name, {}).get(key, value))
    if name == "__future__":
        proxy.annotations = real.annotations
    return proxy


def preload():
    """先載入所有用得到的模組；鎖住行程之後就不能再從磁碟載入。"""
    for name in (*ALLOWED_MODULES, "collections.abc", "decimal", "fractions", "encodings.ascii", "encodings.latin_1", "encodings.utf_8_sig",
                 "encodings.unicode_escape", "encodings.raw_unicode_escape", "lockdown"):
        module = importlib.import_module(name)
        for key in getattr(module, "__all__", ()):
            getattr(module, key, None)          # 有些成員用到時才載入（例如 typing）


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

    def safe_getattr(obj, name, *default):
        name = safe_attr_name(name)
        if name in FORMATTERS:
            return format_guard(obj, name) if not default or hasattr(obj, name) else default[0]
        return getattr(obj, name, *default)

    safe = {name: value for name, value in vars(builtins).items()
            if name in BUILTINS or isinstance(value, type) and issubclass(value, BaseException)}
    safe["__import__"] = guarded_import
    safe["__format_guard__"] = format_guard
    safe["getattr"] = safe_getattr
    safe["setattr"] = lambda obj, name, value: setattr(obj, safe_attr_name(name), value)
    safe["delattr"] = lambda obj, name: delattr(obj, safe_attr_name(name))
    safe["hasattr"] = lambda obj, name: isinstance(name, str) and not name.startswith("_") and hasattr(obj, name)
    return safe


def harden(home, safe):
    """標準函式庫自己也會執行字串（dataclass、namedtuple、型別註記）或用名稱存取屬性，一樣要受限制。

    home 是玩家模組的命名空間；safe 是玩家可用的內建函式。
    """
    import copy
    import dataclasses
    import enum
    real_compile, real_exec, real_eval = builtins.compile, builtins.exec, builtins.eval

    def guarded_compile(source, filename, mode, flags=0, dont_inherit=True, optimize=-1, **_):
        tree = source if isinstance(source, ast.AST) else real_compile(source, filename, mode, flags | ast.PyCF_ONLY_AST, True, optimize)
        check_source(tree, risky_attr)
        return real_compile(tree, filename, mode, flags, True, optimize)

    def scope(names):
        """執行字串時的全域變數：不可以是別的模組，內建函式也只給安全的。"""
        if names is home:
            return names
        if type(names) is not dict or any([names is vars(m) for m in list(sys.modules.values()) if type(m) is types.ModuleType]):
            names = {}
        names["__builtins__"] = safe
        return names

    def run(real, mode):
        def guarded(source, names=None, local=None, **_):
            if not isinstance(source, types.CodeType):
                source = guarded_compile(source, "<string>", mode)
            names = scope(names)
            return real(source, names, names if local is None else local)
        return guarded

    def named(real):
        """函式庫依名稱存取屬性時，不可以是能通往系統的特殊屬性。"""
        def guarded(obj, name, *rest):
            if name in SYSTEM_ATTRS or name in FORBIDDEN_ATTRS:
                raise AttributeError(f"不可存取屬性 {name!r}")
            return real(obj, name, *rest)
        return guarded

    builtins.compile, builtins.exec, builtins.eval = guarded_compile, run(real_exec, "exec"), run(real_eval, "eval")
    copy.setattr = named(setattr)
    dataclasses.getattr = named(getattr)
    for holder in (enum.EnumMeta, enum.Enum):
        if "_convert_" in vars(holder):             # 能把任何模組的內容讀成列舉
            type.__delattr__(holder, "_convert_")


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
        state["cities"] = {cid: {**city, "buildings": city["buildings"] and city["buildings"][:]} for cid, city in self.cities.items()}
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


def describe_error(filename):
    """錯誤訊息只保留玩家檔案內的行號。"""
    kind, value, trace = sys.exc_info()
    line = value.lineno if isinstance(value, SyntaxError) else None
    while trace:
        if trace.tb_frame.f_code.co_filename == filename:
            line = trace.tb_lineno
        trace = trace.tb_next
    return f"{kind.__name__}: {str(value)[:300]}" + (f"（第 {line} 行）" if line else "")


def main(path, seed):
    channel = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    requests = os.fdopen(os.dup(sys.stdin.fileno()), "rb", 1 << 16)
    sys.stdin = io.StringIO()
    preload()
    from lockdown import lockdown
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
        with open(path, "rb") as file:
            source = file.read(MAX_SOURCE + 1)
        guard = lockdown()                      # 從這裡開始，這個行程只能計算與收發資料
        if len(source) > MAX_SOURCE:
            raise Forbidden(f"檔案太大（上限 {MAX_SOURCE >> 20} MB）")
        tree = ast.parse(source.decode("utf-8-sig"), filename)
        tree.body = [node for node in tree.body if not is_main_guard(node)]
        check_source(tree)
        code = compile(GuardFormat().visit(tree), filename, "exec")
        random.seed(seed)
        module.__dict__["__builtins__"] = safe = make_builtins()
        execute = exec
        harden(module.__dict__, safe)
        execute(code, module.__dict__)
    except BaseException:
        reply({"ok": False, "error": describe_error(filename)})
        return
    hooks = [h for h in HOOKS if callable(module.__dict__.get(h))]
    reply({"ok": True, "guard": guard, "cpu": time.process_time(), "hooks": hooks, "name": str(module.__dict__.get("NAME", ""))[:100],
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
        try:
            state = request["state"]
            result = json.dumps(module.__dict__[request["fn"]](atlas.assemble(state) if atlas else state))
            if len(result) > MAX_REPLY:
                raise ValueError("回傳內容過大")
            reply({"ok": True, "cpu": time.process_time()}, result)
        except BaseException:
            reply({"ok": False, "error": describe_error(filename), "cpu": time.process_time()})


def nursery():
    """育成行程：先載入好所有模組，每收到一個請求就分身出一個玩家行程，省去重新啟動 Python 的時間。

    標準輸入是與主程式相連的 socket。收 {"path", "seed"}＋兩個管線，回覆行程編號；收 {"kill": 編號} 則終止該玩家。
    玩家行程由這裡回收，所以編號不會被系統挪作他用；主程式結束時，殘留的玩家也一併終止。
    """
    import signal
    import socket
    preload()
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
