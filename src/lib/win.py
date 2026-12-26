"""The machine as Windows tells it: what frame.py and claude_usage.py read out of
/proc and /sys on Linux, by ctypes on Windows (2.10.0).

Imported on Windows only. Each function returns what its Linux twin returns, in
the same units, so nothing past the readings knows which system it is on. Like
them it starts no subprocess to draw and asks for no administrator's right:
what Windows keeps to administrators - the cpu's temperature, which takes a
kernel driver - is simply not there, and its column stays empty.
"""
import ctypes as C
import os
import subprocess
import time
from ctypes import wintypes as W

kernel32 = C.WinDLL("kernel32", use_last_error=True)
ntdll = C.WinDLL("ntdll")
gdi32 = C.WinDLL("gdi32")
pdh = C.WinDLL("pdh")
iphlpapi = C.WinDLL("iphlpapi")
shell32 = C.WinDLL("shell32", use_last_error=True)
user32 = C.WinDLL("user32", use_last_error=True)

# A handle is a pointer: left to ctypes' default it is cut to 32 bits.
kernel32.CreateFileW.restype = W.HANDLE
kernel32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD,
                                 W.HANDLE]
kernel32.OpenProcess.restype = W.HANDLE
kernel32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = W.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [W.HANDLE, C.c_void_p]
kernel32.GetProcessTimes.argtypes = [W.HANDLE] + [C.c_void_p] * 4
kernel32.CloseHandle.argtypes = [W.HANDLE]
kernel32.GetTickCount64.restype = C.c_ulonglong
kernel32.CreateMutexW.restype = W.HANDLE
kernel32.CreateMutexW.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
kernel32.GetDiskFreeSpaceExW.argtypes = [W.LPCWSTR] + [C.c_void_p] * 3
kernel32.LocalFree.argtypes = [C.c_void_p]
ntdll.NtQueryInformationProcess.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.ULONG, C.c_void_p]
shell32.CommandLineToArgvW.restype = C.POINTER(W.LPWSTR)
shell32.CommandLineToArgvW.argtypes = [W.LPCWSTR, C.POINTER(C.c_int)]
shell32.Shell_NotifyIconW.argtypes = [W.DWORD, C.c_void_p]
user32.CreateWindowExW.restype = W.HWND
user32.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD] + [C.c_int] * 4 + [
    W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p]
user32.LoadImageW.restype = W.HANDLE
user32.LoadImageW.argtypes = [W.HINSTANCE, C.c_void_p, W.UINT, C.c_int, C.c_int, W.UINT]
user32.FindWindowW.restype = W.HWND
user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user32.FindWindowExW.restype = W.HWND
user32.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
user32.GetWindowThreadProcessId.argtypes = [W.HWND, C.c_void_p]
user32.SetWindowPos.argtypes = [W.HWND, W.HWND] + [C.c_int] * 4 + [W.UINT]
user32.ShowWindow.argtypes = [W.HWND, C.c_int]
user32.SetForegroundWindow.argtypes = user32.IsIconic.argtypes = [W.HWND]
kernel32.GetModuleHandleW.restype = W.HMODULE
kernel32.GetModuleHandleW.argtypes = [W.LPCWSTR]

INVALID_HANDLE = W.HANDLE(-1).value
# No "insert a disk" box in front of the desktop for an empty card reader.
kernel32.SetErrorMode(kernel32.SetErrorMode(0) | 1)


# --- files -----------------------------------------------------------------

def shared(path, _flags):
    """An `opener` for open(): read a file without holding its owner up.

    Python opens a file so that nobody can replace it meanwhile, and Claude
    Code writes its own by replacing them. Its rename is the POSIX one (it runs
    on Bun), which goes through under a reader that opened the file this way and
    fails under one that did not."""
    import msvcrt
    handle = kernel32.CreateFileW(path, 0x80000000, 7, None, 3, 0x80, None)
    if handle in (None, INVALID_HANDLE):
        raise C.WinError(C.get_last_error())
    return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)


def replace(tmp, path):
    """os.replace, tried for a fifth of a second. Windows refuses it while
    anybody has `path` open, and the window and its refresher read each other's
    files: a quota fetched and then lost to that is a request spent for nothing."""
    for _ in range(20):
        try:
            return os.replace(tmp, path)
        except PermissionError:
            time.sleep(0.01)
    return os.replace(tmp, path)


# --- the machine -----------------------------------------------------------

def _filetime(ft):
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime          # in 100 ns


def cpu_jiffies():
    """[(busy, total)] for the whole package. What the kernel calls kernel time
    here includes the idle time."""
    idle, kernel, user = W.FILETIME(), W.FILETIME(), W.FILETIME()
    if not kernel32.GetSystemTimes(C.byref(idle), C.byref(kernel), C.byref(user)):
        return []
    total = _filetime(kernel) + _filetime(user)
    return [(total - _filetime(idle), total)]


class _Value(C.Structure):
    _fields_ = [("status", W.DWORD), ("value", C.c_double)]


class _Item(C.Structure):
    _fields_ = [("name", W.LPWSTR), ("value", _Value)]


class Counters:
    """A few performance counters read together, by their English names: the
    ones Windows shows are translated. One this Windows has not got - a PC whose
    graphics driver publishes none - reads as nothing."""

    def __init__(self, *paths):
        self.query = W.HANDLE()
        if pdh.PdhOpenQueryW(None, 0, C.byref(self.query)):
            raise OSError("performance counters unavailable")
        self.counters = []
        for path in paths:
            counter = W.HANDLE()
            failed = pdh.PdhAddEnglishCounterW(self.query, path, 0, C.byref(counter))
            self.counters.append(None if failed else counter)
        pdh.PdhCollectQueryData(self.query)     # a rate needs two readings

    def read(self):
        """A {instance: value} per counter, over the time since the last read."""
        pdh.PdhCollectQueryData(self.query)
        return [self._values(c) if c else {} for c in self.counters]

    @staticmethod
    def _values(counter):
        size, count = W.DWORD(0), W.DWORD(0)
        fmt = 0x200 | 0x8000                    # a double, not capped at 100
        pdh.PdhGetFormattedCounterArrayW(counter, fmt, C.byref(size), C.byref(count), None)
        if not size.value:
            return {}
        room = (C.c_byte * size.value)()
        if pdh.PdhGetFormattedCounterArrayW(counter, fmt, C.byref(size), C.byref(count), room):
            return {}
        items = C.cast(room, C.POINTER(_Item))
        return {items[i].name: items[i].value.value for i in range(count.value)
                if items[i].value.status in (0, 1)}


_CPU = None


def cpu_info():
    """The clock, as the base clock times how fast the cores run against it -
    what the Task Manager shows. No temperature: see the top. No maximum: what
    Windows gives as one is the base clock, which a boost goes past."""
    global _CPU
    if _CPU is None:
        _CPU = Counters(r"\Processor Information(_Total)\% Processor Performance",
                        r"\Processor Information(_Total)\Processor Frequency")
    speed, base = (values.get("_Total") for values in _CPU.read())
    return {"temp": None, "freq": base * speed / 100.0 if speed and base else base or None,
            "freq_max": None, "uptime": uptime()}


class _MemoryStatus(C.Structure):
    _fields_ = [("length", W.DWORD), ("load", W.DWORD)] + [
        (n, C.c_ulonglong) for n in ("total", "available", "total_page", "available_page",
                                     "total_virtual", "available_virtual", "extended")]


def meminfo():
    m = _MemoryStatus()
    m.length = C.sizeof(m)
    if not kernel32.GlobalMemoryStatusEx(C.byref(m)):
        return None
    swap = max(0, m.total_page - m.total)       # the page file's own share
    return {"total": m.total, "used": m.total - m.available, "available": m.available,
            "swap_total": swap,
            "swap_used": min(swap, max(0, m.total_page - m.available_page
                                       - (m.total - m.available)))}


def uptime():
    return kernel32.GetTickCount64() / 1000.0


# --- the graphics card -----------------------------------------------------
# What the Task Manager reads: the load and the memory from the performance
# counters, the rest from the driver by D3DKMT. Any maker's card, where Linux
# reads amdgpu alone.

class _Adapter(C.Structure):
    _fields_ = [("handle", W.UINT), ("luid_low", W.DWORD), ("luid_high", W.LONG),
                ("sources", W.ULONG), ("present", W.BOOL)]


class _Adapters(C.Structure):
    _fields_ = [("count", W.ULONG), ("adapters", C.POINTER(_Adapter))]


class _AdapterQuery(C.Structure):
    _fields_ = [("handle", W.UINT), ("kind", W.UINT), ("data", C.c_void_p), ("size", W.UINT)]


class _Segments(C.Structure):
    _fields_ = [("dedicated", C.c_uint64), ("reserved", C.c_uint64), ("shared", C.c_uint64)]


class _Perf(C.Structure):
    _fields_ = [("index", C.c_uint32)] + [
        (n, C.c_uint64) for n in ("clock", "clock_max", "clock_max_oc", "bandwidth", "pcie")] + [
        ("fan", W.ULONG), ("power", W.ULONG), ("tenths", W.ULONG), ("override", C.c_ubyte)]


def _ask(handle, kind, answer):
    query = _AdapterQuery(handle, kind, C.addressof(answer), C.sizeof(answer))
    return gdi32.D3DKMTQueryAdapterInfo(C.byref(query)) == 0


def _find_gpu():
    """(adapter handle, its name in the counters, its memory) for the card with
    the most memory of its own, or None."""
    room = (_Adapter * 16)()
    found = _Adapters(16, room)
    if gdi32.D3DKMTEnumAdapters2(C.byref(found)) != 0:
        return None
    best = None
    for adapter in room[:found.count]:
        kind, memory = W.UINT(), _Segments()
        # Bit 0: it renders. Bit 2: in software, on the cpu.
        real = _ask(adapter.handle, 15, kind) and kind.value & 1 and not kind.value & 4
        if real and _ask(adapter.handle, 3, memory) and (
                best is None or memory.dedicated > best[2]):
            best = (adapter.handle, "luid_0x%08X_0x%08X" % (
                adapter.luid_high & 0xFFFFFFFF, adapter.luid_low), memory.dedicated)
    for adapter in room[:found.count]:
        if best is None or adapter.handle != best[0]:
            gdi32.D3DKMTCloseAdapter(C.byref(W.UINT(adapter.handle)))
    return best


GPU_REDISCOVER = 60.0
_GPU = None                      # (monotonic time, handle, luid, memory)
_GPU_COUNTERS = None


def engine_load(engines, luid):
    """The busiest engine's load, in %, out of {instance: %}: an instance is one
    process on one engine, "pid_4_luid_0x0_0xBDC3_phys_0_eng_0_engtype_3D". The
    busiest and not their sum, as the Task Manager has it: decoding a video at
    40% beside a desktop at 10% is a card at 40%."""
    loads = {}
    for name, value in engines.items():
        if luid.lower() in name.lower():
            engine = name[name.lower().index("_luid_"):]
            loads[engine] = loads.get(engine, 0.0) + value
    return min(100.0, max(loads.values())) if loads else None


def gpu_info():
    global _GPU, _GPU_COUNTERS
    tick = time.monotonic()
    if _GPU is None or tick - _GPU[0] > GPU_REDISCOVER:
        if _GPU is not None:
            gdi32.D3DKMTCloseAdapter(C.byref(W.UINT(_GPU[1])))
        found = _find_gpu()
        _GPU = (tick,) + found if found else None
    if _GPU is None:
        return None
    _, handle, luid, memory = _GPU
    if _GPU_COUNTERS is None:
        _GPU_COUNTERS = Counters(r"\GPU Engine(*)\Utilization Percentage",
                                 r"\GPU Adapter Memory(*)\Dedicated Usage")
    engines, used = _GPU_COUNTERS.read()
    held = [v for name, v in used.items() if luid.lower() in name.lower()]
    perf = _Perf()
    temps = {}
    if _ask(handle, 62, perf) and perf.tenths:       # 0: a driver that does not say
        temps["edge"] = (perf.tenths / 10.0, 100.0)
    return {"busy": engine_load(engines, luid), "temps": temps,
            "vram_used": sum(held) if held else None, "vram_total": memory or None}


# --- the network -----------------------------------------------------------

class _Interface(C.Structure):                   # MIB_IF_ROW2
    _fields_ = [
        ("luid", C.c_uint64), ("index", W.ULONG), ("guid", C.c_byte * 16),
        ("alias", C.c_wchar * 257), ("description", C.c_wchar * 257),
        ("address_length", W.ULONG), ("address", C.c_byte * 32), ("permanent", C.c_byte * 32),
        ("mtu", W.ULONG), ("kind", W.ULONG), ("tunnel", C.c_int), ("media", C.c_int),
        ("medium", C.c_int), ("access", C.c_int), ("direction", C.c_int), ("flags", C.c_ubyte),
        ("oper", C.c_int), ("admin", C.c_int), ("connected", C.c_int), ("network", C.c_byte * 16),
        ("connection", C.c_int), ("sends_at", C.c_uint64), ("receives_at", C.c_uint64),
        ("received", C.c_uint64), ("in_other", C.c_uint64 * 8), ("sent", C.c_uint64),
        ("out_other", C.c_uint64 * 8)]


class _Interfaces(C.Structure):
    _fields_ = [("count", W.ULONG), ("rows", _Interface * 1)]


_LOOPBACK, _TUNNEL = 24, 131
_LINKS = {}                      # interface -> its link's bytes a second


def count_cards(rows):
    """{name: (received, sent)} out of (name, kind, flags, received, sent): the
    machine's own cards - a hardware interface that is no filter's copy of one -
    and, with no card at all, whatever is neither the loopback nor a tunnel. The
    rule frame.read_net follows, for the same reason: a VPN's traffic crosses a
    card as well."""
    rows = [r for r in rows if not r[2] & 2]
    cards = ([r for r in rows if r[2] & 1]
             or [r for r in rows if r[1] not in (_LOOPBACK, _TUNNEL)])
    return {name: (received, sent) for name, _, _, received, sent in cards}


def net():
    table = C.POINTER(_Interfaces)()
    if iphlpapi.GetIfTable2(C.byref(table)):
        return None
    try:
        first = C.addressof(table.contents) + _Interfaces.rows.offset
        rows = (_Interface * table.contents.count).from_address(first)
        found = [(r.alias, r.kind, r.flags, r.received, r.sent) for r in rows]
        # An unplugged card gives no speed, or all ones.
        _LINKS.clear()
        _LINKS.update((r.alias, r.receives_at / 8.0) for r in rows
                      if r.oper == 1 and 0 < r.receives_at < 1 << 63)
        return count_cards(found)
    finally:
        iphlpapi.FreeMibTable(table)


def link_speed(names):
    return max((_LINKS.get(n, 0) for n in names), default=0) or None


# --- the disks -------------------------------------------------------------

def disk_mounts(value):
    """[(letter, root)] of the local drives, "C:" and its "C:\\". `value` is
    btop's disks_filter, which names letters here: "C: D:", "exclude=E:"."""
    value = value.strip()
    exclude = value.startswith("exclude=")
    wanted = {w.rstrip("\\/").upper()
              for w in (value[len("exclude="):] if exclude else value).split()}
    letters = kernel32.GetLogicalDrives()
    chosen = []
    for i in range(26):
        drive = "%s:" % chr(65 + i)
        # Fixed or removable: no network share, whose server may be gone, no cd.
        if (letters >> i & 1 and kernel32.GetDriveTypeW(drive + "\\") in (2, 3)
                and not (wanted and (drive in wanted) == exclude)):
            chosen.append((drive, drive + "\\"))
    return chosen


def disk_row(device, mount):
    free, total, unused = C.c_uint64(), C.c_uint64(), C.c_uint64()
    if not kernel32.GetDiskFreeSpaceExW(mount, C.byref(free), C.byref(total), C.byref(unused)):
        return None                              # a card reader with no card
    if not total.value:
        return None
    return {"label": device, "mount": mount, "free": free.value, "total": total.value,
            "used": total.value - unused.value}


# --- who and where ---------------------------------------------------------

def host_name():
    size = W.DWORD(256)
    name = C.create_unicode_buffer(size.value)
    # 5: the whole name; COMPUTERNAME is cut to fifteen characters.
    if kernel32.GetComputerNameExW(5, name, C.byref(size)):
        return name.value
    return os.environ.get("COMPUTERNAME", "")


def user_name():
    return os.environ.get("USERNAME", "")


# --- processes -------------------------------------------------------------

class _ProcessEntry(C.Structure):
    _fields_ = [("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD),
                ("heap", C.c_size_t), ("module", W.DWORD), ("threads", W.DWORD),
                ("parent", W.DWORD), ("priority", W.LONG), ("flags", W.DWORD),
                ("exe", C.c_wchar * 260)]


def _process(pid):
    handle = kernel32.OpenProcess(0x1000, False, pid)      # QUERY_LIMITED_INFORMATION
    if not handle:
        raise C.WinError(C.get_last_error())
    return handle


def argv(pid):
    """A process's command line, split as it was given it, and its program
    written as on Linux - C:/…/claude for C:\\…\\claude.exe - so that one rule
    names a program on both. Raises OSError for a process that is gone or
    somebody else's."""
    handle = _process(pid)
    try:
        # Still running: a handle opens on one that has ended, too, as long as
        # anybody holds one.
        code = W.DWORD()
        if kernel32.GetExitCodeProcess(W.HANDLE(handle), C.byref(code)) and code.value != 259:
            raise OSError("process %d has ended" % pid)
        size = W.ULONG(0)
        ntdll.NtQueryInformationProcess(handle, 60, None, 0, C.byref(size))
        room = C.create_string_buffer(max(size.value, 16))
        if ntdll.NtQueryInformationProcess(handle, 60, room, len(room), C.byref(size)):
            raise OSError("command line of %d unreadable" % pid)
    finally:
        kernel32.CloseHandle(handle)
    length = C.cast(room, C.POINTER(W.USHORT))[0] // 2     # a UNICODE_STRING
    text = C.c_void_p.from_buffer(room, 8).value
    words = split_command(C.wstring_at(text, length) if text and length else "")
    if words:
        words[0] = words[0].replace("\\", "/")
        if words[0].lower().endswith(".exe"):
            words[0] = words[0][:-4]
    return words


def split_command(line):
    if not line.strip():
        return []                                # which would name this program
    count = C.c_int()
    words = shell32.CommandLineToArgvW(line, C.byref(count))
    if not words:
        return []
    try:
        return [words[i] for i in range(count.value)]
    finally:
        kernel32.LocalFree(words)


def _times(pid):
    """(created, cpu spent) of a process, both in 100 ns."""
    handle = _process(pid)
    try:
        created, ended, kernel, user = (W.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(handle, C.byref(created), C.byref(ended),
                                        C.byref(kernel), C.byref(user)):
            raise C.WinError(C.get_last_error())
        return _filetime(created), _filetime(kernel) + _filetime(user)
    finally:
        kernel32.CloseHandle(handle)


# The whole table in one snapshot, taken again when it is this old: the shell
# rows ask for the children of a dozen processes in a row.
SNAPSHOT_TTL = 0.5
_TREE = (-SNAPSHOT_TTL, {})      # (monotonic time, {parent: [(pid, program)]})


def _tree():
    global _TREE
    tick = time.monotonic()
    if tick - _TREE[0] < SNAPSHOT_TTL:
        return _TREE[1]
    tree = {}
    handle = kernel32.CreateToolhelp32Snapshot(2, 0)
    if handle not in (None, INVALID_HANDLE):
        try:
            entry = _ProcessEntry()
            entry.size = C.sizeof(entry)
            more = kernel32.Process32FirstW(handle, C.byref(entry))
            while more:
                tree.setdefault(entry.parent, []).append((entry.pid, entry.exe))
                more = kernel32.Process32NextW(handle, C.byref(entry))
        finally:
            kernel32.CloseHandle(handle)
    _TREE = (tick, tree)
    return tree


def children(pid):
    """The processes `pid` started. A process keeps its parent's number after
    the parent is gone, and Windows gives that number out again: a child older
    than its parent is another's. Not conhost.exe, which is a console's window."""
    kids = [k for k, exe in _tree().get(pid, []) if exe.lower() != "conhost.exe" and k != pid]
    if not kids:
        return []
    try:
        born = _times(pid)[0]
    except OSError:
        return []
    found = []
    for kid in kids:
        try:
            if _times(kid)[0] >= born:
                found.append(kid)
        except OSError:
            continue
    return found


def ticks(pid):
    """The cpu a process has spent, in hundredths of a second. Of the processes
    it started and that have ended, Windows keeps no count: Linux does."""
    try:
        return _times(pid)[1] / 100000.0
    except OSError:
        return None


def age(pid):
    """Seconds since `pid` started, or None."""
    now = W.FILETIME()
    kernel32.GetSystemTimeAsFileTime(C.byref(now))
    try:
        return (_filetime(now) - _times(pid)[0]) / 1e7
    except OSError:
        return None


def start(command):
    """Start a program of ours with no window and no console, and return it."""
    return subprocess.Popen(command, stdin=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)


# --- the desktop -----------------------------------------------------------

GTK_WINDOW = "gdkSurfaceToplevel"                # the class of GTK 4's windows


def text_scale():
    """What the screen's scale leaves for the program to do: GTK takes the whole
    part of it, 1 for 150%, and draws the rest too small."""
    scale = user32.GetDpiForSystem() / 96.0
    return scale / max(1, int(scale))


def _own_window():
    window, pid = None, W.DWORD()
    while True:
        window = user32.FindWindowExW(None, window, GTK_WINDOW, None)
        if not window:
            return None
        user32.GetWindowThreadProcessId(window, C.byref(pid))
        if pid.value == os.getpid():
            return window


def resize(width, height):
    """This program's window at that size, where it is: in Windows' pixels, the
    shadow round it counted in."""
    window = _own_window()
    if window:
        user32.SetWindowPos(window, None, 0, 0, width, height, 0x2 | 0x4 | 0x10)


_MUTEX = None


def first_instance(name):
    """Whether this is the only one running of what calls itself `name`. Held
    until the process ends, however it ends."""
    global _MUTEX
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\" + name)
    return C.get_last_error() != 183             # ALREADY_EXISTS


def show_window(title):
    """Bring the window of that title in front, back from the taskbar if it was
    minimised. False when there is none."""
    window = user32.FindWindowW(GTK_WINDOW, title)
    if not window:
        return False
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)             # RESTORE
    user32.SetForegroundWindow(window)
    return True


class _NotifyIcon(C.Structure):                  # NOTIFYICONDATAW
    _fields_ = [("size", W.DWORD), ("window", W.HWND), ("id", W.UINT), ("flags", W.UINT),
                ("message", W.UINT), ("icon", W.HICON), ("tip", C.c_wchar * 128),
                ("state", W.DWORD), ("state_mask", W.DWORD), ("info", C.c_wchar * 256),
                ("version", W.UINT), ("title", C.c_wchar * 64), ("info_flags", W.DWORD),
                ("guid", C.c_byte * 16), ("balloon_icon", W.HICON)]


_NOTIFY_WINDOW = None


def notify(title, body):
    """A desktop notification, through an icon by the clock that is there for as
    long as the notification: see end_notice. True when Windows took it."""
    global _NOTIFY_WINDOW
    end_notice()
    if _NOTIFY_WINDOW is None:
        # The icon wants a window; one nobody sees (-3: a message-only one).
        _NOTIFY_WINDOW = user32.CreateWindowExW(0, "STATIC", "batmonitor notices", 0, 0, 0, 0, 0,
                                                W.HWND(-3), None, None, None)
    icon = _notice()
    icon.flags = 0x2 | 0x4 | 0x10                # ICON, TIP, INFO
    icon.tip, icon.title, icon.info = "batmonitor", title[:63], body[:255]
    icon.icon = _program_icon()
    icon.info_flags = 0x4 | 0x20                 # USER, LARGE_ICON: this very icon
    icon.balloon_icon = icon.icon
    return bool(shell32.Shell_NotifyIconW(0, C.byref(icon)))


def _notice():
    icon = _NotifyIcon()
    icon.size, icon.window, icon.id = C.sizeof(icon), _NOTIFY_WINDOW, 1
    return icon


def _program_icon():
    """The bat this program is compiled with, or Windows' own plain icon when it
    runs from its sources."""
    return (user32.LoadImageW(kernel32.GetModuleHandleW(None), C.c_void_p(1), 1, 0, 0, 0x8040)
            or user32.LoadImageW(None, C.c_void_p(32512), 1, 0, 0, 0x8040))


def end_notice():
    """Take the icon away. A process that ends without this leaves it there
    until the pointer goes over it."""
    if _NOTIFY_WINDOW:
        shell32.Shell_NotifyIconW(2, C.byref(_notice()))
