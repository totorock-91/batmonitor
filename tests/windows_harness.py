#!/usr/bin/env python3
"""What is Windows' own: the readings of win.py, the processes under a session,
the files two programs share, the folder the program writes in - and, with
BATMONITOR_EXE naming it, the compiled program itself, opened and closed.

    python tests/hidden.py python tests/windows_harness.py

Run through hidden.py it shows nothing on the screen. It asks nothing of the
/usage endpoint and touches neither ~/.claude nor an installed window.
"""
import ctypes as C
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes as W

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
STATE = tempfile.mkdtemp(prefix="batmonitor-state-")
os.environ["XDG_STATE_HOME"] = os.environ["XDG_CONFIG_HOME"] = STATE
sys.path[:0] = [os.path.join(SRC, "lib"), os.path.join(SRC, "windows")]
sys.stdout.reconfigure(encoding="utf-8")
import claude_usage                              # noqa: E402
import frame                                     # noqa: E402
import portable                                  # noqa: E402
import win                                       # noqa: E402

FAILED = []


def check(what, got, want):
    same = str(got) == str(want)
    print(("ok   " if same else "FAIL ") + what + ": " + str(got)
          + ("" if same else " (want %s)" % (want,)), flush=True)
    if not same:
        FAILED.append(what)


def layout_checks():
    """The sizes Windows gives these structures on 64 bits: one field wrong, and
    every figure after it is read from the wrong place."""
    print("-- structures as Windows lays them out --")
    check("MIB_IF_ROW2", C.sizeof(win._Interface), 1352)
    check("PROCESSENTRY32W", C.sizeof(win._ProcessEntry), 568)
    check("NOTIFYICONDATAW", C.sizeof(win._NotifyIcon), 976)
    check("MEMORYSTATUSEX", C.sizeof(win._MemoryStatus), 64)


def reading_checks():
    print("-- this machine's readings, in the shapes frame.py draws --")
    first = win.cpu_jiffies()
    win.cpu_info()
    time.sleep(0.3)
    after = win.cpu_jiffies()
    busy, total = (after[0][i] - first[0][i] for i in (0, 1))
    check("a cpu load between nothing and all", 0 <= busy <= total and total > 0, True)
    cpu = frame.read_cpu_info()
    check("a clock in MHz", 100 < cpu["freq"] < 10000, True)
    check("no temperature, no maximum: Windows does not say", (cpu["temp"], cpu["freq_max"]),
          (None, None))
    mem = frame.read_meminfo()
    check("memory in use, of a total", 0 < mem["used"] < mem["total"], True)
    disks = frame.read_disks()
    check("the system's disk is there", os.environ["SystemDrive"] in [d["label"] for d in disks],
          True)
    check("free and used make a disk", all(d["free"] + d["used"] <= d["total"] for d in disks), True)
    net = frame.read_net()
    check("a network card, and never the loopback",
          bool(net) and not any("Loopback" in name for name in net), True)
    gpu = frame.read_gpu_info()
    if gpu is None:
        print("skip  no graphics card here (a virtual machine)")
    else:
        time.sleep(0.2)
        gpu = frame.read_gpu_info()
        check("a gpu load in %", gpu["busy"] is None or 0 <= gpu["busy"] <= 100, True)
        frame.SHOW_GPU = False
        check("SHOW_GPU off: no gpu", frame.read_gpu_info(), None)
        frame.SHOW_GPU = True
    check("user@host", frame.host_note(), "%s@%s" % (os.environ["USERNAME"], win.host_name()))
    check("this process's age", 0 <= win.age(os.getpid()) < 120, True)


def choice_checks():
    print("-- what is counted, on made-up machines --")
    name = "pid_%d_luid_0x00000000_0x%s_phys_0_eng_%d_engtype_%s"
    engines = {name % (4, "0000BDC3", 0, "3D"): 10.0, name % (9, "0000BDC3", 0, "3D"): 5.5,
               name % (9, "0000BDC3", 4, "VideoDecode"): 40.0,
               name % (9, "0000C99D", 0, "3D"): 99.0}
    check("the busiest engine, each summed over its processes, on this card alone",
          win.engine_load(engines, "luid_0x00000000_0x0000bdc3"), 40.0)
    check("none of this card's: no figure", win.engine_load(engines, "luid_0x1_0x2"), None)
    card, loop, tunnel, copy = ("Wi-Fi", 71, 0x1), ("lo", 24, 0), ("vpn", 131, 0), ("f", 71, 0x3)
    rows = [r + (n * 10, n) for n, r in enumerate((card, loop, tunnel, copy), 1)]
    check("the card, not its filters' copies nor a tunnel", win.count_cards(rows), {"Wi-Fi": (10, 1)})
    check("no card at all: what is neither loopback nor tunnel",
          win.count_cards([("vEthernet", 6, 0, 7, 8)] + rows[1:]), {"vEthernet": (7, 8)})
    system = os.environ["SystemDrive"]
    for value, there in (("exclude=/boot /boot/efi", True), (system, True), (system + "\\", True),
                         ("exclude=" + system.lower(), False), ("Q:", False)):
        check("disks_filter %r shows %s" % (value, system),
              system in [d for d, _ in frame.disk_mounts(value)], there)
    check("a drive with nothing in it: no row", win.disk_row("?:", "?:\\"), None)


def file_checks():
    print("-- files read while their owner writes them --")
    path, tmp = os.path.join(STATE, "s.json"), os.path.join(STATE, "s.tmp")

    def write(where, doc):
        with open(where, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)

    for word in ("Été", "Projet Í"):             # one garbles in cp1252, one has no letter there
        write(path, {"cwd": word})
        claude_usage._JSON_CACHE.clear()
        check("accents as Claude Code wrote them", claude_usage._json_by_stat(path)["cwd"], word)
    os.makedirs(os.path.dirname(frame.BTOP_CONFIG), exist_ok=True)
    with open(frame.BTOP_CONFIG, "w", encoding="utf-8-sig") as fh:
        fh.write("opacity = 0.5\n")
    frame.reset_frame_caches()
    check("box.conf saved by Notepad: its first setting too", frame.btop_number("opacity", 1.0), 0.5)
    os.unlink(frame.BTOP_CONFIG)
    frame.reset_frame_caches()

    for how, opener, want in (("ours", win.shared, True), ("Python's own", None, False)):
        write(tmp, {})
        with open(path, opener=opener):
            check("%s way of reading lets Claude Code replace the file" % how,
                  posix_rename(tmp, path), want)
    write(tmp, {"n": 2})
    held = open(path)
    threading.Timer(0.05, held.close).start()
    win.replace(tmp, path)
    check("a file held for a moment is replaced all the same", json.load(open(path)), {"n": 2})
    try:
        open(os.path.join(STATE, "none"), opener=win.shared)
        got = "opened"
    except FileNotFoundError:
        got = "FileNotFoundError"
    check("a missing file says so", got, "FileNotFoundError")


def posix_rename(tmp, path):
    """The rename Bun does, which Claude Code runs on."""
    win.kernel32.SetFileInformationByHandle.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
    handle = win.kernel32.CreateFileW(tmp, 0x110000, 7, None, 3, 0x80, None)
    name = path.encode("utf-16-le")
    info = (3).to_bytes(4, "little") + bytes(12) + len(name).to_bytes(4, "little") + name + bytes(2)
    done = win.kernel32.SetFileInformationByHandle(handle, 22, info, len(info))
    win.kernel32.CloseHandle(handle)
    return bool(done)


def process_checks():
    print("-- the processes under a session --")
    check("a command line split as Windows splits it",
          win.split_command('"C:\\a b\\claude.exe" -p "x \\"y\\"" z'),
          ["C:\\a b\\claude.exe", "-p", 'x "y"', "z"])
    check("nothing is nothing, and not this program", win.split_command("  "), [])
    child = subprocess.Popen([os.environ["ComSpec"], "/c", "pause"], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL)
    check("a process's program, as on Linux", win.argv(child.pid),
          [os.environ["ComSpec"].replace("\\", "/")[:-4], "/c", "pause"])
    child.communicate(b"\n")
    real, win.argv = win.argv, lambda pid: {
        1: ["C:/Users/u/.local/bin/claude", "--resume"],
        2: ["C:/Program Files/nodejs/node", "C:\\npm\\@anthropic-ai\\claude-code\\cli.js"],
        3: ["C:/Users/u/AppData/x/claude-code/2.1.358/claude"],
        4: ["C:/Program Files/WindowsApps/Claude_1/app/Claude"]}[pid]
    check("claude, by npm, by the desktop app; and that app itself, which is none",
          [claude_usage._is_claude(claude_usage._cmdline(n)) for n in (1, 2, 3, 4)],
          [True, True, True, False])
    win.argv = real
    try:
        win.argv(2 ** 31 - 4)
        got = "found"
    except OSError:
        got = "OSError"
    check("a process that is gone", got, "OSError")

    # Claude Code's PowerShell tool, down to the program it runs. The marker is
    # its launcher's own variable, in a comment here.
    script = os.path.join(STATE, "long build.py")
    with open(script, "w") as fh:
        fh.write("import time\ntime.sleep(20)\n")
    age, claude_usage.SHELL_MIN_AGE = claude_usage.SHELL_MIN_AGE, 0.0
    shell = 'powershell -NoProfile -NonInteractive -Command "%s # $__claudeCodeScript"'
    for what, command, want in (
            ("a shell row by the program it runs", "& '%s' -I '%s' -q" % (sys.executable, script),
             "long build.py -q"),
            ("a cmdlet, which is no program", "Start-Sleep 20", "powershell")):
        # As the tool starts it: cmd, which sets the code page and starts the rest.
        child = subprocess.Popen('cmd /d /s /c "chcp 65001 >nul & %s"' % (shell % command),
                                 stdout=subprocess.DEVNULL)
        other = subprocess.Popen(["cmd", "/c", "pause"], stdin=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL)
        got, deadline = None, time.monotonic() + 15
        while time.monotonic() < deadline:
            rows = claude_usage._shells(os.getpid(), time.time())
            got = [r["command"] for r in rows]
            # The label is powershell's until what it runs is up.
            if got == [want] and (want != "powershell" or claude_usage._children(child.pid)):
                break
            time.sleep(0.2)
        check(what + ", and no row for another cmd", got, [want])
        win._TREE = (-1.0, {})
        time.sleep(0.2)
        load = claude_usage._shells(os.getpid(), time.time())[0]["load"]
        check("with the cpu of its tree", load is not None and load >= 0, True)
        tree, todo = [], [child.pid]
        while todo:
            tree.append(todo.pop())
            todo += claude_usage._children(tree[-1])
        for pid in reversed(tree):
            os.kill(pid, 9)
        other.communicate(b"\n")
        child.wait()
        win._TREE = (-1.0, {})
    claude_usage.SHELL_MIN_AGE = age

    child = win.start([sys.executable, "-c", "import time; time.sleep(0.3)"])
    claude_usage._CHILDREN.add(child)
    claude_usage.reap_children()
    check("a refresher still at work is kept", child in claude_usage._CHILDREN, True)
    child.wait()
    claude_usage.reap_children()
    check("and forgotten once done", child in claude_usage._CHILDREN, False)


def portable_checks():
    print("-- the folder the program writes in --")
    names = ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "LOCALAPPDATA")
    saved, where = {n: os.environ.pop(n, None) for n in names}, portable.program_dir
    try:
        portable.program_dir = lambda: STATE
        check("data/ beside it", portable.settle(), os.path.join(STATE, "data"))
        check("for the settings and the caches too", {os.environ[n] for n in names[:3]},
              {os.path.join(STATE, "data")})
        check("and nothing left of the trial", os.listdir(os.path.join(STATE, "data")), [])
        # A file where the folder should be: a program that cannot write there.
        blocked = os.path.join(STATE, "blocked")
        with open(blocked, "w"):
            pass
        portable.program_dir = lambda: blocked
        for n in names[:3]:
            os.environ.pop(n, None)
        os.environ["LOCALAPPDATA"] = STATE
        check("the user's own where it cannot", portable.settle(), os.path.join(STATE, "batmonitor"))
    finally:
        portable.program_dir = where
        for n, v in saved.items():
            os.environ.pop(n, None)
            if v is not None:
                os.environ[n] = v


def program_checks(exe):
    """The compiled program, copied where nothing of the build is, with a PATH
    that holds Windows alone and a ~/.claude of its own."""
    print("-- the program itself: %s --" % exe)
    win.user32.SetProcessDPIAware()              # or Windows gives it scaled sizes
    home = os.path.join(STATE, "a folder é")
    shutil.copytree(os.path.dirname(exe), home)
    exe = os.path.join(home, os.path.basename(exe))
    claude = os.path.join(STATE, "claude")
    os.makedirs(os.path.join(claude, "sessions"))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "MSYS", "PYTHON", "G"))}
    system = os.environ["SystemRoot"]
    env.update(PATH=system + "\\System32;" + system, CLAUDE_CONFIG_DIR=claude)
    log = os.path.join(home, "data", "batmonitor", "window.log")

    def logged():
        try:
            with open(log, encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return ""

    def until(done, seconds=30):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            time.sleep(0.1)
        return bool(done())

    with open(os.path.join(SRC, "bin", "batmonitor"), encoding="utf-8") as fh:
        version = fh.read().split('\nVERSION = "')[1].split('"')[0]
    got = subprocess.run([exe, "--version"], env=env, capture_output=True, timeout=60)
    check("--version", got.stdout.decode().strip(), "batmonitor " + version)

    # Refused for want of a login, before any request: the log says it.
    subprocess.run([exe, "--refresh-quota"], env=env, timeout=60)
    check("its own refresher runs, and says what stopped it",
          "quota refresh refused (FileNotFoundError)" in logged(), True)
    os.unlink(os.path.join(home, "data", "batmonitor", "claude-quota.json"))

    doc = {"session_id": "s-1", "model": {"display_name": "Été"}, "context_window": {
        "used_percentage": 9, "context_window_size": 200000, "current_usage": {"input_tokens": 18000}},
        "rate_limits": {"five_hour": {"used_percentage": 40, "resets_at": int(time.time()) + 9000}}}
    status = os.path.join(home, "batmonitor-statusline.exe")
    got = subprocess.run([status], env=env, input=json.dumps(doc, ensure_ascii=False).encode(),
                         capture_output=True, timeout=60)
    check("the status line prints the context", got.stdout.decode().strip(), "context 9%")
    with open(os.path.join(home, "data", "batmonitor", "claude-live.json")) as fh:
        check("and leaves the session's figure for the window", json.load(fh)["five_hour"]["percent"], 40)

    def window():
        return win.user32.FindWindowW("gdkSurfaceToplevel", "batmonitor")

    if win.kernel32.OpenMutexW(0x100000, False, "Local\\org.totorock.batmonitor"):
        print("skip  the program's window: a batmonitor is open, and there is one a machine")
        return
    first = subprocess.Popen([exe], env=env)
    try:
        check("the window opens", until(window), True)
        check("and says so in its log", until(lambda: "started (%s)" % version in logged()), True)
        check("taking the status line's figures",
              until(lambda: "quota now follows Claude Code's status line" in logged()), True)
        # At the screen's own scale, which GTK leaves half done: see text_scale.
        # Between the least grid, on a machine with no gpu, and the usual one.
        time.sleep(1)
        box, dpi = W.RECT(), win.user32.GetDpiForWindow(W.HWND(window()))
        win.user32.GetWindowRect(W.HWND(window()), C.byref(box))
        width = (box.right - box.left) * 96.0 / dpi
        check("as wide as its text asks on a screen at %d dpi (%d)" % (dpi, width),
              640 < width < 840, True)

        def spent(seconds=2.0):
            before = win.ticks(first.pid)
            time.sleep(seconds)
            return (win.ticks(first.pid) - before) / seconds           # % of a core
        shown = spent()
        win._TREE = (-1.0, {})
        check("it starts no process to draw", win.children(first.pid), [])
        win.user32.ShowWindow(W.HWND(window()), 6)                     # MINIMIZE
        time.sleep(0.5)
        hidden = spent()
        check("minimised it stops drawing (%.1f%% of a core, %.1f%% shown)" % (hidden, shown),
              hidden < shown / 3, True)
        second = subprocess.Popen([exe], env=env)
        check("a second start leaves it at one window", second.wait(30), 0)
        check("the first one still there", first.poll(), None)
        check("and brought back from the taskbar",
              until(lambda: not win.user32.IsIconic(window()), 5), True)
        win.user32.PostMessageW(W.HWND(window()), 0x10, 0, 0)          # WM_CLOSE
        check("closed as the taskbar closes it", first.wait(30), 0)
    finally:
        if first.poll() is None:
            first.kill()
    text = logged()
    check("the log says what stopped it", "stopped (0): window closed" in text, True)
    check("no frame failed, nothing was missing",
          [line for line in text.splitlines() if any(w in line for w in (
              "failed", "unreadable", "not loaded", "not found", "CRITICAL", "WARNING", "Traceback"))],
          [])
    check("all it wrote is in data/", sorted(set(os.listdir(home)) - {"_internal", "licenses"}),
          ["batmonitor-statusline.exe", "batmonitor.exe", "data"])


def main():
    try:
        for checks in (layout_checks, reading_checks, choice_checks, file_checks, process_checks,
                       portable_checks):
            checks()
        if os.environ.get("BATMONITOR_EXE"):
            program_checks(os.path.abspath(os.environ["BATMONITOR_EXE"]))
        else:
            print("skip  the program itself (no BATMONITOR_EXE)")
    finally:
        shutil.rmtree(STATE, ignore_errors=True)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
