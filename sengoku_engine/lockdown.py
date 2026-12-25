"""作業系統層的隔離：玩家行程讀完策略檔之後，不能再開檔、連網、產生行程，也碰不到別的行程。

語言層的檢查（worker.py）就算被繞過，仍然跨不出這一層。Linux 用 seccomp 只放行計算與收發資料需要的系統呼叫；
其他系統只有資源上限，或完全沒有（Windows）。
"""
import os
import sys

try:
    import ctypes
except ImportError:             # 精簡版的 Python 可能沒有
    ctypes = None
try:
    import resource
except ImportError:             # Windows
    resource = None

MEMORY = 1 << 29                # 每位玩家的記憶體上限
# 架構: (稽核代碼, 放行的系統呼叫)，依序為 read write close fstat lseek mmap mprotect munmap brk rt_sigaction rt_sigprocmask
# rt_sigreturn sched_yield mremap madvise getpid exit gettimeofday sigaltstack gettid futex clock_gettime clock_getres
# exit_group getrandom restart_syscall
CALLS = {
    "x86_64": (0xC000003E, (0, 1, 3, 5, 8, 9, 10, 11, 12, 13, 14, 15, 24, 25, 28, 39, 60, 96, 131, 186, 202, 228, 229, 231, 318, 219)),
    "aarch64": (0xC00000B7, (63, 64, 57, 80, 62, 222, 226, 215, 214, 134, 135, 139, 124, 216, 233, 172, 93, 169, 132, 178, 98, 113, 114,
                             94, 278, 128)),
}
LOAD, EQUAL, GIVE = 0x20, 0x15, 0x06            # BPF 指令：讀取、相等則跳躍、回傳
ALLOW, DENY, KILL = 0x7FFF0000, 0x00050001, 0x80000000      # DENY：該呼叫失敗並回報 EPERM
NO_NEW_PRIVS, SET_SECCOMP, FILTER = 38, 22, 2


def program(audit, calls):
    """BPF 規則：架構不符就終止，名單上的放行，其餘一律拒絕。"""
    rules = [(LOAD, 0, 0, 4), (EQUAL, 1, 0, audit), (GIVE, 0, 0, KILL), (LOAD, 0, 0, 0)]
    for left, number in zip(range(len(calls), 0, -1), calls):
        rules.append((EQUAL, left, 0, number))          # 跳到最後一條 ALLOW
    return [*rules, (GIVE, 0, 0, DENY), (GIVE, 0, 0, ALLOW)]


def prepare_filter():
    """備妥 seccomp 規則，回傳啟用它的函式；系統不支援時回傳 None。要在設定資源上限之前呼叫，之後就不能再載入模組。"""
    machine = os.uname().machine if sys.platform.startswith("linux") else None
    if ctypes is None or machine not in CALLS or sys.maxsize < 1 << 32:
        return None

    class Rule(ctypes.Structure):
        _fields_ = [("code", ctypes.c_uint16), ("yes", ctypes.c_uint8), ("no", ctypes.c_uint8), ("value", ctypes.c_uint32)]

    class Program(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint16), ("rules", ctypes.POINTER(Rule))]

    rules = program(*CALLS[machine])
    table = Program(len(rules), (Rule * len(rules))(*rules))
    prctl = ctypes.CDLL(None).prctl
    prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    return lambda: prctl(NO_NEW_PRIVS, 1, None, 0, 0) == 0 and prctl(SET_SECCOMP, FILTER, ctypes.byref(table), 0, 0) == 0


def limit(name, amount):
    try:
        resource.setrlimit(getattr(resource, name), (amount, amount))
        return True
    except (AttributeError, ValueError, OSError):       # 此系統沒有這一項
        return False


def lockdown():
    """鎖住目前的行程，回傳隔離等級：kernel（核心把關）、limits（只有資源上限）、none。之後無法解除，也不能再載入模組。"""
    try:
        enable = prepare_filter()
    except (OSError, AttributeError, ValueError):
        enable = None
    limited = [limit(name, amount) for name, amount in (
        ("RLIMIT_AS", MEMORY), ("RLIMIT_CORE", 0), ("RLIMIT_FSIZE", 0), ("RLIMIT_NOFILE", 0), ("RLIMIT_NPROC", 0))]
    if enable and enable():
        return "kernel"
    return "limits" if limited[3] else "none"
