"""The readings the box is drawn from, and the box itself.

This is a wallpaper's frame code, cut down to what one window needs and made to
stand on its own: no import of an installed wallpaper, no second copy of
anything to keep in step. What was dropped is everything a *wallpaper* wanted
and a window does not - the disks, the network, the process list, the tmux
panes, the hardware names. Two came back for the boxes view, cut down again:
the local disks (2026-09-30, read_disks) and the cards' byte counters
(2026-10-01, read_net).

The names went for a reason beyond size. A wallpaper has a box per card and
room to say which; this window has one line for the whole machine, so it says
`gpu` / `cpu` / `ram` and spends its columns on the readings. Dropping them
took `lspci` with it, and with `lspci` the little posix_spawn runner and the
on-disk name caches: the window now runs no subprocess at all.

What is still shaped by its origin, and deliberately so, is `hw_fixed`: a
sysfs value that cannot change while the card is in the machine is read once
and remembered, which is worth as much to a resident window as it was to a
helper re-run for every frame.
"""
import math
import os
import re
import sys
import time

import claude_usage
from render import (TEMP_GRAD, clamp, format_uptime, render_stats_box,
                    stats_capacity)


def xdg_dir(env_var, fallback):
    root = os.environ.get(env_var)
    return root if root else os.path.join(os.path.expanduser("~"), fallback)


CONFIG_HOME = xdg_dir("XDG_CONFIG_HOME", ".config")
STATE_HOME = xdg_dir("XDG_STATE_HOME", ".local/state")
# The window's own settings, in btop.conf's `key = value` syntax because that
# is what these option names are. Absent is the normal case and every lookup
# below carries the default it wants, so a machine with no config file draws
# exactly what this one does.
BTOP_CONFIG = os.path.join(CONFIG_HOME, "batmonitor", "box.conf")
STATE_DIR = os.path.join(STATE_HOME, "batmonitor")
# Sysfs answers that outlive a frame - a sensor's label, a critical point, the
# GTT size. See hw_fixed.
HW_CACHE = os.path.join(STATE_DIR, "hardware.cache")


def log(msg):
    """Say something once, on stderr.

    The launcher keeps stderr in ~/.local/state/batmonitor/window.log, which
    is the only place a window that starts badly leaves a trace. A file of its
    own here would be a second log to go and look in.

    Dated since 2026-09-28: the log held 43 refused refreshes and nothing to
    say whether they came over six days or in one bad hour, which is the
    whole question about a rate limit.
    """
    print("%s batmonitor: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg),
          file=sys.stderr, flush=True)



# What the box draws. These were fifteen bits of a mask on a helper's command
# line, because eleven checkboxes in a settings dialog had to reach a helper
# re-run for every frame as one short argument. Nothing crosses a command line
# here - the window imports this module - so they are what they always meant.
#
# All on is what this window is for: it exists to show the claude figures, and
# the machine line under them is one line. They stay named rather than being
# folded into the code that tests them, so that hiding one is an edit in a
# single obvious place.
SHOW_GPU = True                                  # the gpu groups on the machine line
SHOW_CLOCK = True                                # user@host and the time
SHOW_MODEL = True                                # "opus-5" in the header
SHOW_EFFORT = True                               # "xhigh" in the header
SHOW_USAGE = True                                # the credits group (`extra`) in the header


# glob's own work for the handful of simple patterns this uses, without the
# import: glob pulls in fnmatch, contextlib and the rest for 6ms, a quarter of
# what a whole frame is allowed. Hidden names are skipped the way glob skips
# them when a pattern doesn't start with a dot. claude_usage.py carries the
# same few lines, so that it stays importable on its own.
def listdir_matching(directory, prefix="", suffix=""):
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return [os.path.join(directory, n) for n in names
            if not n.startswith(".") and n.startswith(prefix) and n.endswith(suffix)]


_HW = None

def hw_cache():
    global _HW
    if _HW is None:
        _HW = {}
        try:
            with open(HW_CACHE) as f:
                for line in f:
                    key, _, value = line.rstrip("\n").partition("\t")
                    if key:
                        _HW[key] = value
        except OSError:
            pass
    return _HW

def hw_remember(key, value):
    hw_cache()[key] = value

def hw_fixed(key, read):
    """A sysfs reading that cannot change while the card is in the machine,
    read once instead of twice a second.

    `read` is called on a miss and its answer kept - absence included, as an
    empty entry, so a sensor a card does not have costs one open() per boot
    rather than one per frame. A label, a critical point, a fan's top speed:
    not the readings beside them, which is the whole point of telling the two
    apart. Measured over the gpu box, twelve of its twenty-five reads a frame
    are of this kind, 0.17ms of a 7.6ms frame.

    The key names the part, as every hw_cache key does, so a card swapped for
    another misses rather than answering for the one before it.
    """
    cache = hw_cache()
    if key in cache:
        return cache[key] or None
    value = read()
    hw_remember(key, "" if value is None else str(value))
    return None if value is None else str(value)


# What one of these reads asks for at a time. Every file read through them is
# a sysfs or procfs node of a few bytes - a sensor reading, a label, a clock
# table - and sysfs hands back at most a page per read anyway.
SMALL_READ = 4096

def read_int(path):
    """An integer sysfs/procfs node, or None if it can't be read.

    os.open/os.read rather than open(): a frame does about forty of these, and
    building a TextIOWrapper costs 0.017ms more than the two syscalls do - half
    a millisecond a frame spent wrapping files of four bytes. int() takes the
    bytes as they come, whitespace and all.
    """
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    try:
        # One read: these nodes hold an integer, and no integer sysfs publishes
        # runs to a page.
        return int(os.read(fd, SMALL_READ))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)

def read_str(path):
    """A short text sysfs/procfs node, stripped, or None. See read_int."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    chunks = []
    try:
        # Read to the end rather than once: everything asked for here is a
        # label or a short table, but a silent truncation at a page boundary
        # is not the kind of surprise to leave lying about.
        while True:
            chunk = os.read(fd, SMALL_READ)
            if not chunk:
                break
            chunks.append(chunk)
    except OSError:
        return None
    finally:
        os.close(fd)
    return b"".join(chunks).decode("utf-8", "replace").strip()

# Which card, where its sensors are and how big its VRAM is: fixed for as
# long as the card is in the machine, so found once instead of five times a
# second. Found again when a reading fails - a driver reloaded, a card gone -
# and once a minute regardless, which is cheap and covers anything else.
# Measured 2026-09-28: the discovery was 0.4 ms of each read.
GPU_REDISCOVER = 60.0
_GPU_CARD = None                 # (monotonic time, card_dir, bus_id, vram_total, hwmon, temps)


def _find_gpu():
    """(card_dir, bus_id, vram_total, hwmon, temp indices) or None."""
    cards = []
    for card in listdir_matching("/sys/class/drm", "card"):
        busy_path = os.path.join(card, "device", "gpu_busy_percent")
        if os.path.exists(busy_path) and read_int(busy_path) is not None:
            card_dir = os.path.dirname(busy_path)
            cards.append((read_int(os.path.join(card_dir, "mem_info_vram_total")) or 0,
                          card_dir))
    if not cards:
        return None
    # A machine with both an APU and a discrete card exposes two of these; the
    # one with real VRAM of its own is the one worth watching.
    vram_total, card_dir = max(cards, key=lambda card: (card[0], card[1]))
    bus_id = os.path.basename(os.path.realpath(card_dir))
    hwmons = sorted(listdir_matching(os.path.join(card_dir, "hwmon"), "hwmon"))
    hwmon = hwmons[0] if hwmons else None
    # Which sensors exist is decided by reading them, once: a card with three
    # costs three reads a frame, and the fourth that is not there costs none.
    temps = [i for i in (1, 2, 3, 4)
             if hwmon and read_int(os.path.join(hwmon, f"temp{i}_input")) is not None]
    return card_dir, bus_id, vram_total, hwmon, temps


def read_gpu_info():
    """The DRM card exposing amdgpu's busy-percent sysfs file, plus its
    temperatures and VRAM. None if that file isn't there - amdgpu not loaded,
    or the card gone - which is a safety net rather than a configuration this
    targets: the machine line then simply has no gpu group.

    None too when SHOW_GPU is off, answered here rather than where the line
    is built: a screen with no card reads exactly the same, so every path
    that already handles one handles this.
    """
    global _GPU_CARD
    if not SHOW_GPU:
        return None
    tick = time.monotonic()
    busy = None
    for attempt in (0, 1):
        if _GPU_CARD is None or tick - _GPU_CARD[0] > GPU_REDISCOVER or attempt:
            found = _find_gpu()
            _GPU_CARD = (tick,) + found if found else None
        if _GPU_CARD is None:
            return None
        busy = read_int(os.path.join(_GPU_CARD[1], "gpu_busy_percent"))
        if busy is not None:
            break
    if busy is None:
        _GPU_CARD = None
        return None
    _, card_dir, bus_id, vram_total, hwmon, temp_ids = _GPU_CARD

    info = {
        # No name: this window says "gpu" and spends the ten columns a card's
        # model would have cost on the readings. It is also what lets the whole
        # lspci path go - see the note at the top.
        "busy": busy,
        "temps": {},
        "vram_used": read_int(os.path.join(card_dir, "mem_info_vram_used")),
        "vram_total": vram_total or None,
    }
    # GTT, power, the DPM clocks and the fan are not read any more: this
    # window draws one line that says VRAM, temperature and load. Putting a
    # row back means putting its read back with it.
    for i in temp_ids:
        value = read_int(os.path.join(hwmon, f"temp{i}_input"))
        if value is None:
            continue

        def describe(i=i):
            label = read_str(os.path.join(hwmon, f"temp{i}_label")) or f"temp{i}"
            crit = read_int(os.path.join(hwmon, f"temp{i}_crit"))
            return f"{label}:{crit if crit else ''}"

        label, _, crit = hw_fixed(f"temp{i}@{bus_id}", describe).partition(":")
        # `or 100.0` rather than a truth test on the string: this half of
        # the pair is what every temperature row divides by, and the string
        # comes back from a cache file that outlives a boot. describe()
        # writes "" for a card that publishes no critical point, but a "0"
        # in that file - hand-edited, truncated, written by some future
        # version - would read as a number, pass `if crit`, and divide by
        # zero on a row that has nothing wrong with it.
        try:
            limit = int(crit) / 1000.0 or 100.0
        except ValueError:
            limit = 100.0
        info["temps"][label] = (value / 1000.0, limit)

    return info


def read_meminfo():
    """Used and available memory, read the way btop's mem box reads them: used
    is what is not available, not what is not free (cached pages count as
    available, which is why the two figures don't add up to the total)."""
    wanted = ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")
    fields = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, rest = line.partition(":")
                if key in wanted:
                    fields[key] = int(rest.split()[0]) * 1024
                    if len(fields) == len(wanted):
                        break
    except (OSError, ValueError):
        return None
    total = fields.get("MemTotal")
    if not total:
        return None
    available = fields.get("MemAvailable", 0)
    # Used, not free: what has been paged out is SwapTotal less SwapFree, the
    # same shape as the memory row above it.
    swap_total = fields.get("SwapTotal", 0)
    return {"total": total, "used": total - available, "available": available,
            "swap_total": swap_total,
            "swap_used": swap_total - fields.get("SwapFree", 0)}


def read_uptime():
    """Seconds since boot, or None. For the boxes view's bottom border - the
    clock_format route in read_cpu_info only reads it when "/uptime" is asked
    for there."""
    text = read_str("/proc/uptime")
    try:
        return float(text.split()[0]) if text else None
    except ValueError:
        return None


# What the boxes view's net square counts: the bytes through the machine's
# own network cards, not every interface /proc/net/dev lists. lo is the
# machine talking to itself, and a tunnel or a bridge (wg0, docker0, a VPN)
# carries traffic that crosses a card as well, so adding them in would
# count it twice. A card is an interface with a device behind it in sysfs;
# whether a name has one is looked up again whenever the set of names changes.
# A machine with no card at all - a container, whose eth0 is one end of a veth
# pair - counts everything but lo, rather than drawing nothing.
_NET_CARDS = (frozenset(), frozenset())         # (names seen, the cards among them)


def read_net():
    """{interface: (received, sent)}, bytes since boot, for the interfaces
    the net square counts; None if /proc/net/dev cannot be read."""
    global _NET_CARDS
    text = read_str("/proc/net/dev")
    if not text:
        return None
    counters = {}
    for line in text.splitlines()[2:]:
        name, _, rest = line.partition(":")
        fields = rest.split()
        try:
            counters[name.strip()] = (int(fields[0]), int(fields[8]))
        except (IndexError, ValueError):
            continue
    names = frozenset(counters)
    if names != _NET_CARDS[0]:
        _NET_CARDS = (names, frozenset(
            n for n in names if os.path.exists("/sys/class/net/%s/device" % n)))
    return {n: counters[n] for n in (_NET_CARDS[1] or names - {"lo"})}


def read_link_speed(names):
    """The fastest of these interfaces' links in bytes a second, or None.
    A cable unplugged reads -1, and Wi-Fi often has no figure at all."""
    best = max((read_int("/sys/class/net/%s/speed" % n) or 0 for n in names),
               default=0)
    return best * 125000 if best > 0 else None      # Mbit/s


# What rtk has saved, for the claude box's bottom border (2026-10-25, asked
# for: "the rtk gain, understandable by a human, after the model"). rtk is
# the proxy that trims command output before Claude Code reads it, and it
# keeps one row per command in a SQLite file: what the output would have
# cost, what it cost, and the difference. The figure here is the one
# `rtk gain` prints at the top - read from that file rather than by running
# rtk, because this window starts no subprocess.
#
# Where the file is, in rtk's own order: RTK_DB_PATH, then `database_path`
# under [tracking] in its config.toml, then its data directory.
#
# `rtk gain` leaves out the outputs past the agent's own cap - "input past
# the ~30k-char agent cap" - since Claude Code would never have read those
# whole, so trimming them saved nothing real. Its query says
# `input_tokens <= ?` and not the figure; 7500 is that cap at rtk's four
# characters a token, and it gives `rtk gain`'s totals to the token on a real
# history, its two oversized reads left out.
#
# And a command whose output rtk made longer counts as nothing saved, not
# as a loss: `rtk gain` adds up saved_tokens floored at zero. Summed as they
# stand until 2026-10-26, when seven such rows put the box 27 tokens under
# what `rtk gain -f json` says.
RTK_OVERSIZED = 7500
_RTK_CONFIG = (None, None)       # (stat key of config.toml, its database_path)
_RTK_GAIN = (None, None)         # (stat key of the db and its WAL, the answer)
# The sums are kept per slice of RTK_CHUNK rowids, and only the slices that
# moved are summed again (2.8.1). Summed whole, every look read the whole
# table: 0.5 ms over 23 commands on 2026-10-25, 2.4 ms over 9500 on
# 2026-11-09 - on the GTK main loop, every two seconds while Claude works,
# since rtk writes a row per command. rtk keeps 90 days (`history_days`), so
# at some 600 commands a day the table settles near 57 000 rows, about 14 ms
# a look. A command adds to the last slice; rtk's sweep of rows
# past 90 days takes from the first ones, which are dropped whole or summed
# again; anything else - the table emptied, the file replaced - is counted
# from nothing, as it is every RTK_RECOUNT in case something was missed.
RTK_CHUNK = 1024
RTK_RECOUNT = 600.0
# (path, inode, lowest rowid, highest rowid, {slice: (count, input, saved)},
#  monotonic time of the last whole count), or None.
_RTK_SLICES = None
_RTK_SUMS = ("SELECT COUNT(*), COALESCE(SUM(input_tokens), 0),"
             " COALESCE(SUM(MAX(saved_tokens, 0)), 0) FROM commands"
             " WHERE input_tokens <= ?")


def _stat_key(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def rtk_db_path():
    """rtk's history.db, where rtk itself would look for it."""
    global _RTK_CONFIG
    env = os.environ.get("RTK_DB_PATH")
    if env:
        return os.path.expanduser(env)
    config_home, data_home = CONFIG_HOME, xdg_dir("XDG_DATA_HOME", ".local/share")
    if os.name == "nt":              # where a Windows program keeps the two
        config_home = os.environ.get("APPDATA") or config_home
        data_home = os.environ.get("LOCALAPPDATA") or data_home
    config = os.path.join(config_home, "rtk", "config.toml")
    key = _stat_key(config)
    if key != _RTK_CONFIG[0]:
        found = None
        if key is not None:
            try:
                import tomllib       # 3.11; without it, the default path
                with open(config, "rb") as fh:
                    found = (tomllib.load(fh).get("tracking") or {}).get("database_path")
            except (ImportError, OSError, ValueError, AttributeError):
                found = None
        _RTK_CONFIG = (key, found if isinstance(found, str) and found else None)
    if _RTK_CONFIG[1]:
        return os.path.expanduser(_RTK_CONFIG[1])
    return os.path.join(data_home, "rtk", "history.db")


def read_rtk_gain():
    """(tokens saved, tokens that went through rtk) over every command rtk
    has recorded, as `rtk gain` counts them; None without rtk, or before its
    first command.

    Queried again only when the file or its write-ahead log has changed:
    rtk writes a row per command, and the window asks every few seconds.
    Read-only, with a short timeout, so a write in progress costs this a
    frame's figure at worst and never holds the drawing up.
    """
    global _RTK_GAIN
    path = rtk_db_path()
    key = (path, _stat_key(path), _stat_key(path + "-wal"))
    if key == _RTK_GAIN[0]:
        return _RTK_GAIN[1]
    gain = None
    if key[1] is not None:
        import sqlite3
        # "C:/…" takes a slash in front in a URI; an absolute path has its own.
        root = "/" + path.replace("\\", "/") if os.name == "nt" else path
        uri = "file:%s?mode=ro" % (root.replace("%", "%25").replace("?", "%3f")
                                   .replace("#", "%23"))
        db = sqlite3.connect(uri, uri=True, timeout=0.1)
        try:
            count, through, saved = _rtk_sums(db, path, key[1][0])
        finally:
            db.close()
        if count:
            gain = (int(saved), int(through))
    settled = all(k is None or claude_usage._settled(k[1]) for k in key[1:])
    _RTK_GAIN = (key if settled else None, gain)
    return gain


def _rtk_sums(db, path, inode):
    """(commands, input tokens, tokens saved) over the table, as `rtk gain`
    counts them, summed again only where it has moved: see RTK_CHUNK."""
    global _RTK_SLICES
    # Two scalar subqueries and not one SELECT MIN(), MAX(): SQLite reads a
    # lone MIN or MAX off the end of the rowid tree, and both in one select
    # off the whole table (0.31 against 0.74 ms, measured on rtk's own).
    low, high = db.execute("SELECT (SELECT MIN(rowid) FROM commands),"
                           " (SELECT MAX(rowid) FROM commands)").fetchone()
    tick = time.monotonic()
    if high is None:
        _RTK_SLICES = None
        return 0, 0, 0
    held = _RTK_SLICES
    if (held is None or held[:2] != (path, inode) or low < held[2]
            or high < held[3] or tick - held[5] >= RTK_RECOUNT):
        slices = {int(k): (c, t, s) for k, c, t, s in db.execute(
            "SELECT rowid / ?, COUNT(*), SUM(input_tokens), SUM(MAX(saved_tokens, 0))"
            " FROM commands WHERE input_tokens <= ? GROUP BY rowid / ?",
            (RTK_CHUNK, RTK_OVERSIZED, RTK_CHUNK))}
        counted = tick
    else:
        slices, counted = dict(held[4]), held[5]
        moved = set()
        if low > held[2]:                    # rtk's sweep took the oldest rows
            for k in [k for k in slices if k < low // RTK_CHUNK]:
                del slices[k]
            moved.add(low // RTK_CHUNK)
        if high > held[3]:                   # commands recorded since
            moved.update(range(held[3] // RTK_CHUNK, high // RTK_CHUNK + 1))
        for k in moved:
            slices[k] = db.execute(
                _RTK_SUMS + " AND rowid >= ? AND rowid < ?",
                (RTK_OVERSIZED, k * RTK_CHUNK, (k + 1) * RTK_CHUNK)).fetchone()
    _RTK_SLICES = (path, inode, low, high, slices, counted)
    return tuple(sum(v[i] for v in slices.values()) for i in range(3))


def rtk_text(gain):
    """"rtk saved 57.4k tokens (80.2%)": what was saved, and what share of
    everything that went through rtk that is - to the decimal `rtk gain`
    prints it at, so the two read the same side by side. None without a
    figure."""
    if not gain:
        return None
    saved, through = gain
    saved = max(0, saved)
    share = saved * 100.0 / through if through > 0 else 0.0
    return "rtk saved %s tokens (%.1f%%)" % (compact_number(saved), share)


# The disks the boxes view lists, chosen by the rule of the wallpaper this
# code comes from, frozen here on 2026-09-30. One entry per device, under the
# mount point most people would know it by; btop's `disks_filter` honoured,
# with a default of its own, since this window has no btop.conf to carry it.
#
# Local filesystems only, and that is a cut and not an oversight: a network
# share has to be stat'ed in a forked child with a deadline, because a hard
# mount whose server has gone blocks statvfs in the kernel. This window
# launches no subprocess and draws on the GTK main loop, so a dead NFS server
# would freeze it.
MOUNT_PREFERENCE = ("/", "/sysroot", "/home", "/var")
# How /proc/mounts writes a space, a tab, a newline or a backslash in a path:
# "\040", "\011", "\012", "\134". Only the space was read until 2.9.8, and a
# disk whose label holds one of the others had no row.
_OCTAL = re.compile(r"\\([0-7]{3})")
SKIP_FSTYPES = ("squashfs", "devtmpfs", "iso9660", "erofs")
DISKS_FILTER_DEFAULT = "exclude=/boot /boot/efi"


def disk_mounts(value=None):
    """[(device, mount)] for each local filesystem the boxes view lists, out
    of /proc/mounts - nothing here waits on a device; the statvfs that can is
    in disk_row, which the window runs on threads of its own (box._disk_rows,
    2.9.3).

    `value` is btop's `disks_filter`, read from box.conf when None."""
    if value is None:
        value = btop_option("disks_filter", DISKS_FILTER_DEFAULT)
    value = value.strip()
    exclude = value.startswith("exclude=")
    wanted = frozenset((value[len("exclude="):] if exclude else value).split())
    mounts = {}
    try:
        with open("/proc/mounts", errors="surrogateescape") as f:
            for line in f:
                parts = line.split(" ")
                if len(parts) < 3 or parts[2] in SKIP_FSTYPES:
                    continue
                if not parts[0].startswith("/dev/"):
                    continue
                mounts.setdefault(parts[0], []).append(_OCTAL.sub(
                    lambda m: chr(int(m.group(1), 8)), parts[1]))
    except OSError:
        return []
    chosen = []
    for device, paths in mounts.items():
        # Matched against every mount of the device, so a filter naming /var
        # still finds the filesystem shown as /sysroot.
        if wanted and (not wanted.isdisjoint(paths)) == exclude:
            continue
        chosen.append((device, next((p for p in MOUNT_PREFERENCE if p in paths), None)
                       or min(paths, key=len)))
    return chosen


def disk_row(device, mount):
    """{label, mount, free, total, used} for one filesystem, or None. The
    statvfs here waits on the device: a FUSE mount or a disk that stopped
    answering can hold it for as long as it likes."""
    try:
        st = os.statvfs(mount)
    except OSError:
        return None
    total = st.f_blocks * st.f_frsize
    if not total:
        return None
    # f_bavail and not f_bfree: what the user can still fill, the figure
    # df, Dolphin and KDE's System Monitor call free. `used` beside it,
    # so the share free can be worked out the way df does: over what
    # the user can fill, not over a total that counts root's reserve.
    return {"label": device_name(device), "mount": mount,
            "free": st.f_bavail * st.f_frsize, "total": total,
            "used": total - st.f_bfree * st.f_frsize}


def read_disks(value=None):
    """[{label, mount, free, total, used}] for each local filesystem, by
    mount, read in one go - what the window does disk by disk, on threads."""
    disks = [row for row in (disk_row(*m) for m in disk_mounts(value)) if row]
    disks.sort(key=lambda d: d["mount"])
    return disks


_DEVICE_NAMES = {}


def device_name(device):
    """The partition a filesystem lives on, not the device-mapper node in
    front of it: /dev/mapper/luks-<uuid> says nothing about which disk it is.
    Kept in memory and confirmed against sysfs on use: a mapping does not
    change while it is mounted."""
    name = _DEVICE_NAMES.get(device)
    if name and os.path.exists("/sys/class/block/" + name):
        return name
    name = os.path.basename(os.path.realpath(device))
    for _ in range(4):          # LVM inside LUKS stacks one mapper on another
        try:
            parents = os.listdir("/sys/class/block/%s/slaves" % name)
        except OSError:
            break               # a plain partition has no slaves directory
        if len(parents) != 1:
            break               # spanned across disks: no single one to name
        name = parents[0]
    _DEVICE_NAMES[device] = name
    return name

_CONFIG = None                   # this frame's settings, or None: not looked at yet
_CONFIG_FILE = None              # (stat key, settings) of the last read

def btop_config():
    """btop.conf as a dict, read once per frame.

    Every option used to be a regex of its own over the whole file, and a
    frame asks for ten of them - which a fresh process per frame means
    compiling ten patterns as well as running them. Measured at 1.0ms against
    0.03ms for splitting the file into pairs once, on a 33ms frame.
    """
    global _CONFIG, _CONFIG_FILE
    if _CONFIG is None:
        # Still checked every frame, so an edit shows within a tenth of a
        # second - but by a stat(), and read and split again only when the
        # file has changed (or appeared, or gone).
        try:
            st = os.stat(BTOP_CONFIG)
            key = (st.st_ino, st.st_mtime_ns, st.st_size)
        except OSError:
            key = None
        if _CONFIG_FILE is not None and _CONFIG_FILE[0] == key:
            _CONFIG = _CONFIG_FILE[1]
            return _CONFIG
        _CONFIG = {}
        _CONFIG_FILE = ((key, _CONFIG) if key is None or claude_usage._settled(key[1])
                        else None)
        try:
            # utf-8-sig: Notepad may put a mark in front of the first name.
            with open(BTOP_CONFIG, encoding="utf-8-sig", errors="replace") as f:
                text = f.read()
        except OSError:
            text = ""
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, sep, value = line.partition("=")
            if not sep:
                continue
            # btop quotes its strings and leaves its booleans bare, so a pair
            # of quotes is chrome rather than part of the value. First setting
            # wins, as the regex that came before this did - btop writes each
            # option once, but a file edited by hand may not.
            _CONFIG.setdefault(name.rstrip(), value.strip().strip('"'))
    return _CONFIG

# btop settings the boxes drawn here have to follow as well, so that changing
# btop.conf changes the whole wallpaper and not just the panes btop draws.
# Read once per frame in main(); the defaults match btop's own.
TEMP_SCALE = "celsius"
CHECK_TEMP = True

SHOW_CPU_FREQ = True

def btop_flag(name, default=True):
    """A btop boolean, which it writes as True/False."""
    raw = btop_option(name, "True" if default else "False").strip().lower()
    return default if raw not in ("true", "false") else raw == "true"


def btop_number(name, default, low=None, high=None):
    """A setting written as a number, or `default` where it is not one.

    Clamped rather than refused: this file is edited by hand, and a window
    that read `opacity = 4` as an error would have to say so somewhere no one
    is looking. Out of range means the nearest end of the range, which is
    visible immediately and needs no message.
    """
    try:
        value = float(btop_option(name, "").strip().strip('"'))
    except ValueError:
        return default
    if value != value:                           # NaN, which clamps to itself
        return default
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    return value

def format_temp(celsius):
    """A temperature in the scale btop is set to. The colour gradients keep
    working in celsius against the sensor's own limit - only the text here
    changes, exactly as in btop."""
    if TEMP_SCALE == "fahrenheit":
        return f"{celsius * 9.0 / 5.0 + 32:.0f}°F"
    if TEMP_SCALE == "kelvin":
        return f"{celsius + 273.15:.0f}K"
    if TEMP_SCALE == "rankine":
        return f"{(celsius + 273.15) * 9.0 / 5.0:.0f}°R"
    return f"{celsius:.0f}°C"

def btop_option(name, default=""):
    value = btop_config().get(name)
    return default if value is None else value

_CPU_JIFFIES = None

def read_cpu_jiffies():
    """(busy, total) tick counters for the package, then for each core.

    Read once per frame and remembered until reset_frame_caches, which
    box.build calls on its way in. Two callers want it, both in box.py -
    cpu_load for the machine line, _sample for the graph - and each takes the
    difference with a snapshot of its own from an earlier frame, never with a
    second read taken here, so one reading serves both.
    """
    global _CPU_JIFFIES
    if _CPU_JIFFIES is not None:
        return _CPU_JIFFIES
    out = []
    try:
        with open("/proc/stat") as f:
            for line in f:
                if not line.startswith("cpu"):
                    break
                values = [int(v) for v in line.split()[1:]]
                if len(values) < 5:
                    continue
                out.append((sum(values) - values[3] - values[4], sum(values)))
    except (OSError, ValueError):
        return []          # not cached: a failed read is worth retrying
    _CPU_JIFFIES = out
    return out

# The cpufreq policies, found once. How many there are cannot change while
# the machine is up - this is a hw_fixed-shaped fact, like which hwmon carries
# the package temperature - and walking the directory ten times a second to
# rediscover the same sixteen names would undo the saving below. Kept as a
# list rather than through hw_cache because it is a list, and because it must
# not survive a reboot on disk.
_CPU_POLICIES = None

def cpu_policies():
    global _CPU_POLICIES
    if _CPU_POLICIES is None:
        _CPU_POLICIES = sorted(
            os.path.join(d, "scaling_cur_freq")
            for d in listdir_matching("/sys/devices/system/cpu/cpufreq", "policy"))
    return _CPU_POLICIES


def read_cpuinfo():
    """Current MHz per core.

    From the cpufreq policies where the kernel publishes them, and from
    /proc/cpuinfo where it does not - a VM, a kernel built without cpufreq.
    That file exists everywhere, which is why it stays as the fallback.

    Sixteen small sysfs reads beat one 26KB /proc/cpuinfo, and not because of
    the parsing: measured 2026-09-22, reading /proc/cpuinfo without parsing it
    at all already costs 238µs of the 273µs, because the kernel builds the
    whole document on every open. The policies come to 121µs, so this is 151µs
    a frame - 1.5ms a second at ten frames.

    The two sources agree, which is what made the switch possible: over eight
    readings a quarter-second apart they differed by 7.9 MHz on average and
    30 MHz at worst, on a figure drawn in GHz to one decimal - a step of 100.

    The model name is read past rather than kept: the machine line says "cpu".
    """
    clocks = []
    for path in cpu_policies():
        value = read_int(path)
        if value is not None:
            clocks.append(value / 1000.0)
    if clocks:
        return clocks
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("cpu MHz"):
                    try:
                        clocks.append(float(line.split(":", 1)[1]))
                    except ValueError:
                        pass
    except OSError:
        pass
    return clocks

CPU_TEMP_SENSORS = ("k10temp", "coretemp", "zenpower")

def cpu_hwmon():
    """The hwmon directory carrying the package temperature, or None.

    Remembered between frames: which directory it is does not change while the
    machine is up, and walking /sys/class/hwmon to find it again costs five
    times what confirming it does. The name is confirmed rather than assumed,
    because hwmonN is numbered in module load order and can differ across a
    boot while this cache does not.
    """
    cached = hw_cache().get("cpu_hwmon")
    if cached and read_str(os.path.join(cached, "name")) in CPU_TEMP_SENSORS:
        return cached
    for hwmon in sorted(listdir_matching("/sys/class/hwmon", "hwmon")):
        if read_str(os.path.join(hwmon, "name")) in CPU_TEMP_SENSORS:
            hw_remember("cpu_hwmon", hwmon)
            return hwmon
    return None


def read_cpu_info():
    """Everything btop's cpu box shows, straight from procfs/sysfs."""
    clocks = read_cpuinfo()
    info = {
        # No name, for the reason read_gpu_info gives.
        #
        # Three keys went on 2026-09-22, and with them three reads a frame:
        # "cores" (len(read_cpu_jiffies()) - 1, which parsed the whole of
        # /proc/stat to count lines), "load" (/proc/loadavg) and the critical
        # point behind "temp_max" (temp1_crit). Nothing outside this function
        # read any of them - checked across box.py and render.py. The machine
        # line says frequency, temperature and load, and the load it says is
        # box.cpu_load's own differencing of /proc/stat, not this.
        "temp": None,
        "freq": None, "freq_max": None,
        "uptime": None,
    }

    hwmon = cpu_hwmon()
    if hwmon:
        readings = {}
        for path in sorted(listdir_matching(hwmon, "temp", "_input")):
            label = read_str(path.replace("_input", "_label")) or ""
            value = read_int(path)
            if value is not None:
                readings[label] = value / 1000.0
        if readings:
            # Tctl (AMD) / Package (Intel) is what btop reports for the die.
            for key in readings:
                if key.startswith(("Tctl", "Package")):
                    info["temp"] = readings[key]
                    break
            else:
                info["temp"] = next(iter(readings.values()))

    if clocks:
        info["freq"] = sum(clocks) / len(clocks)                 # MHz
        top = read_int("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
        info["freq_max"] = (top / 1000.0) if top else max(clocks)

    # Only when something asks for it. The uptime goes to clock_text, which
    # substitutes it into btop's clock_format - and that format has to carry
    # "/uptime" for the value to appear anywhere. The default is "%X", so on
    # an unconfigured machine this read never happens; on a configured one it
    # costs exactly what it did before.
    if "/uptime" in (btop_option("clock_format", "%X") or ""):
        uptime = read_str("/proc/uptime")
        if uptime:
            info["uptime"] = float(uptime.split()[0])

    return info

def size_base():
    """1000 or 1024 bytes to the kilobyte, per btop's `base_10_sizes`."""
    return 1000.0 if btop_option("base_10_sizes", "False").strip().lower() \
        in ("true", "1", "yes", "on") else 1024.0

def compact_number(value):
    """1_742_933 -> "1.7M". Meter rows have a handful of columns to say a
    figure in, and a token count is six or seven digits."""
    value = float(value)
    for limit, suffix in ((1e9, "G"), (1e6, "M"), (1e3, "k")):
        if abs(value) >= limit:
            scaled = value / limit
            return f"{scaled:.0f}{suffix}" if scaled >= 100 else f"{scaled:.1f}{suffix}"
    return f"{value:.0f}"

def kilo_tokens(value):
    """1_250_600 -> "1251k": a token count in thousands, whatever its size,
    as asked for on 2026-10-26 ("en K") - one unit for the Burn row and the
    burn square's border, never "1.5M" beside a "980k". A tenth under ten
    thousand, so a block just begun reads "3.2k" and not "3k"."""
    value = max(0.0, float(value)) / 1000.0
    return f"{value:.1f}k" if value < 10 else f"{value:.0f}k"


def compact_duration(seconds):
    """4h07m, 51m, or 4d07h once hours stop being a useful unit."""
    seconds = max(0, int(seconds))
    days, hours, minutes = seconds // 86400, (seconds % 86400) // 3600, (seconds % 3600) // 60
    if days:
        return f"{days}d{hours:02d}h"
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m"

def extra_stats(usage):
    """Meter rows for the Claude Code box, in the order they matter.

    Every figure is for the current five-hour block, which is the window
    Claude Code's own limits are measured over - a total since some arbitrary
    midnight would say nothing about whether the next request will be refused.
    """
    rows = []
    quota = usage.get("quota") or {}
    now = time.time()

    # The published figures first, because they are the ones that decide
    # whether the next request is answered - these are what `/usage` shows,
    # not an estimate made from the transcripts.
    # A trailing ~ where the figures have stopped being refreshed - the
    # endpoint rate-limits, and a number that was right ten minutes ago should
    # not be presented as one that is right now.
    mark = "~" if usage.get("quota_stale") else ""
    # Capitalised rather than shouted, and "Sortie" in French: these are the
    # only words in the window a reader reads as words rather than as data,
    # and the machine line under them is already lower case.
    # (Turned over into "Left", what remains, on the evening of 2026-09-28
    # and turned back within the hour, asked for both times.)
    for key, label in (("five_hour", "Session"), ("seven_day", "Week")):
        window = quota.get(key)
        if not window or window.get("percent") is None:
            continue
        resets = window.get("resets_at")
        # A window whose reset has passed - or that has none, which is how
        # the endpoint publishes a window nothing has started yet - is at
        # zero, whatever the last figure in hand says: it said "resets" beside
        # the old bar until the next refresh landed. "Reset" and an empty bar
        # since 2026-09-30, asked for.
        live = bool(resets and resets > now)
        rows.append({
            "label": label + mark, "stops": TEMP_GRAD,
            "pct": clamp(float(window["percent"]), 0.0, 100.0) if live else 0.0,
            "right": compact_duration(resets - now) if live else "Reset",
        })
    if not rows:
        # No published figures yet - the first refresh has not landed, or the
        # endpoint is unreachable. Fall back to the block worked out from the
        # transcripts, which is an estimate and says so by being labelled
        # differently.
        if usage["block_start"]:
            rows.append({
                "label": "Bloc~", "stops": TEMP_GRAD,
                "pct": clamp(usage["block_elapsed"] * 100.0
                             / claude_usage.BLOCK_SECONDS, 0.0, 100.0),
                "right": compact_duration(usage["block_left"]),
            })
    # No third bar here. One was added at 07:20 on 2026-09-22 and taken out
    # again at 08:20 the same day: at the wall the money is what matters, but
    # it wants one group in the header and not a whole row of the box - see
    # claude_corner and credits_title. A bar is for a
    # share of a ceiling you are steering by; this is a balance you glance at.
    # TOKENS is not here, and neither is CACHE below. Both were bars against
    # an invented yardstick - the largest block of the retention window for
    # one, the share of everything read for the other - and both sat at 100%
    # and 99% for hours at a time. A bar that is full whenever you look at it
    # has stopped measuring: it says "a block is running", which the SESSION
    # row already says with a figure that means something. Removed 2026-09-21.
    # The figures themselves go with them; if the block total is wanted back,
    # it belongs in the header as a count, not as a bar.
    # Measured against the tallest point the series carries, which is what the
    # graph behind this box is already scaled to: the meter and the end of
    # that graph are the same number, so they now say the same thing. They did
    # not. The meter used to be paced against the ceiling - half the bar being
    # the rate that would spend a whole ceiling over a whole block - and real
    # work runs well above that pace: measured over a 512-point series, 222
    # points (43%) sat at a full bar, peaking at eight times the pace, while
    # the graph drawn behind them was at a fifth of its height. A bar that is
    # full for half the day is not a reading.
    if usage["block_start"]:
        peak = max(usage["series"] or [0.0])
        rows.append({
            "label": "Burn", "stops": TEMP_GRAD,
            "pct": clamp(usage["burn"] * 100.0 / peak, 0.0, 100.0) if peak > 0 else 0.0,
            # What every session has spent in the block, in thousands - not
            # the rate, which it was until 2026-10-26 ("129k/m"), asked for.
            # The bar beside it is still the rate against its peak.
            "right": kilo_tokens(usage["tokens"]),
        })
    # "Sortie" is not here either, gone 2026-09-22 with the same reasoning as
    # TOKENS and CACHE before it: output over new tokens is a *composition*,
    # not a share of a ceiling, so no value of it is worth acting on. Measured
    # the day it went, on a five-hour block: 369 tokens of plain input,
    # 253,605 generated, 1,048,206 written to cache and 69,787,548 read back
    # from it - the bar said 19% and meant "this session carries a lot of
    # context", which is a fact about the work rather than about the quota.
    # usage["output"] is still collected; nothing draws it.

    # One row per Claude Code running anywhere on this machine - the point of
    # the box being on the wallpaper rather than in the terminal you are in.
    #
    # The bar is that session's share of the work the live sessions have done
    # between them, so it means the same kind of thing as every other bar in
    # the box and the rows add up to the whole. Measured against the other
    # sessions rather than against the block: session totals are kept over the
    # retention window while the block is the last few hours, and dividing one
    # by the other would peg any long-running session at 100%. Whether a
    # session is thinking right now is the word on the right, never the length
    # of the bar.
    # Every one of them since 2026-10-26, asked for. This was [:4], a cut
    # carried over from the wallpaper with no row to say what it had left
    # out - and the list runs oldest first, so the one missing was always
    # the session just opened: six open that night, the last two nowhere, in
    # a tile with sixty rows to spare. The box grows a row per session, as it
    # always did up to four, and the window hands it the room (2.4.0).
    live = usage["sessions"]
    # A session row is about the context it is carrying - everything that goes
    # back into the model on every message it sends - said as a bar, with what
    # the session is doing right now beside it.
    #
    # The bar is measured against the largest context any session has carried
    # in the retention window, which is the only stable yardstick available.
    # Nothing on disk says how big the model's context window is, and measuring
    # against the sessions open right now would peg the only one open at full
    # for ever - a context grows until it is compacted, so it is almost always
    # at its own maximum. The bar used to be the session's share of the tokens
    # the live sessions had spent between them, which had the same flaw; what
    # the sessions are spending is what TOKENS and BURN above are for.
    #
    # The row carried two more things and no longer does: a sparkline of the
    # context's own climb, and the figure in tokens beside the status. The bar
    # already says how full the context is, which is the question a glance at
    # a wallpaper asks; the shape of how it got there, and the exact count,
    # are terminal questions. Dropping the sparkline also hands its six
    # columns back to every meter in this box: the column layout is shared
    # across a box's rows, and these were the only rows here asking for a
    # graph. The gpu and cpu boxes keep theirs.
    #
    # That was the bar until 2026-09-30. Since then it is the share of its
    # context window the conversation fills, the figure Claude Code computes
    # for its own status line - round(context / window * 100) - over the
    # window its status line counts against, per session
    # (claude_usage._window_size). The context is the one already read from
    # the transcript, which is the same sum Claude Code divides. Of the
    # things a row could carry it is the one worth a glance: it says how
    # close the conversation is to being compacted, and how heavy each of its
    # messages is on the quota above. The word on the right says whether it
    # is running, "busy" or "idle".
    #
    # (The same day the bars went out altogether for an hour, asked for, and
    # came back, asked for: a column of "on" with nothing beside it read as
    # an empty box.)
    room = MAX_TASK_ROWS
    for session in live:
        # Running is anything but resting, the test nudge_quota makes: a tool
        # call reads "shell" and is work, and so is an agent running under a
        # session that reads "idle" - it spends while its session waits.
        running = (session["status"] not in ("", "idle")
                   or bool(session.get("agents")))
        # Waiting on you: a permission prompt, a dialog open, a question it
        # asked. Claude Code 2.1.310 writes "waiting" for it, and what for in
        # "waitingFor"; its own status line calls the state "blocked". Under
        # "busy" until 2026-10-26, which said the opposite of the one thing a
        # glance wants - which konsole needs a hand. Ahead of a running agent
        # too: the session itself has stopped.
        waiting = session["status"] == "waiting"
        label = (os.path.basename(session["cwd"].rstrip("/"))
                 or session["name"] or "claude")
        rows.append({
            # The project, not the session. Claude Code derives a name per
            # *conversation* and adds a two-character disambiguator to it -
            # "batmonitor-a3" - which the twelve columns here then cut in the
            # middle, so the row read "batmonitor-". The working directory it
            # also publishes says the same thing without the tail, and says it
            # exactly rather than by stripping a suffix that a project with a
            # hyphen in its own name would lose.
            # Cut to twelve with an ellipsis, as the rows under it are: cut
            # bare, "my-weather-station" read "my-weather-s", a name and not
            # a name cut short (until 2.8.1).
            "label": label if len(label) <= 12 else label[:11] + "…",
            "stops": TEMP_GRAD,
            "pct": context_share(session["context"], session.get("window")) or 0.0,
            # A session whose first message has not landed yet has nothing to
            # be a proportion of, and an empty bar under a "0%" would read as
            # a measurement.
            "pct_text": (None if context_share(session["context"], session.get("window"))
                         is not None else ""),
            # The word, and not the session's token count - which was here for
            # twenty minutes on 2026-09-22 and went back out again, asked for
            # and then unasked once it was on screen. Worth writing down so it
            # is not tried a third time, because the arithmetic behind it is
            # genuinely tidy and will tempt somebody: BURN differences a total
            # that *is* the sum of these counters, 4,532,272 on both sides to
            # the token, so the rows would have been made of the same stuff as
            # the row above them.
            #
            # What it was not, is useful. A cumulative count per conversation
            # answers "which of these has spent the most since it started",
            # which is a question nobody glancing at a wallpaper is asking -
            # and it answers it with a figure that moves only when a turn
            # lands, so the one thing you *do* want to know at a glance, which
            # session is working right now, had no way of being shown at all.
            # The status comes from the file Claude Code keeps per process and
            # is live; that is what earns the column. Two words since
            # 2026-09-30: "busy" for anything running - a turn, a tool (which
            # Claude Code calls "shell"), an agent - and "idle" otherwise.
            # It read "on" / "off" for an hour that day, asked for and then
            # unasked. A third word since 2026-10-26, "waiting" - see above.
            "right": "waiting" if waiting else "busy" if running else "idle",
        })
        tasks = task_rows(session, room)
        rows.extend(tasks)
        room -= len(tasks)
    return rows


# At most this many rows of subagents and shells, all sessions
# together. Each one is a line of the box, and the box is under a terminal it
# has already taken lines from: a fan-out of eight agents should not take
# eight more. What is past the cap is counted on one last row rather than
# dropped in silence - and a session that comes after the cap is spent gets
# that one row of its own (task_rows, 2.9.1).
MAX_TASK_ROWS = 4


def context_share(context, window):
    """The share of its context window a conversation fills, the way Claude
    Code works it out for its status line: rounded half up (Math.round, not
    Python's round-half-even), capped at 100. None when there is nothing to
    divide - no reply yet, or no window size known."""
    if not context or not window:
        return None
    return float(min(100, max(0, math.floor(context * 100.0 / window + 0.5))))

def task_rows(session, room):
    """A row under a session for each subagent it runs, and each shell it has
    had running for claude_usage.SHELL_MIN_AGE or more.

    Indented with "└ " so the row reads as belonging to the session above it,
    and named by what it is: an agent by its type, a shell by the program it
    is running (claude_usage._running_label).
    Only what is running is listed, so the word on the right is always
    "busy", in the column where the session row says whether it is running.

    The two bars are two readings, each the one that says what the thing is
    doing:
      - an agent is a conversation of its own, so its bar is the context it
        carries, as a share of its session's context window - no status line
        is told an agent's own size, and it usually runs on the session's
        model;
      - a shell is a process tree, so its bar is the cpu the tree spends, in %
        of one core - a build crunching reads full, a server waiting on a
        socket reads empty. "--%" for the first second, the same placeholder
        as the machine line's cpu, since a rate needs two samples.
    """
    tasks = ([("agent", a) for a in session.get("agents") or []]
             + [("shell", s) for s in session.get("shells") or []])
    if not tasks:
        return []
    # A session past the cap still gets one row - its one task, or "+N more"
    # - and not none: until 2.9.1 a session reached once the four rows were
    # spent lost its agents and shells unsaid, the very thing the cap's last
    # row is for. One row a session at most past the four.
    room = max(room, 1)
    shown = tasks if len(tasks) <= room else tasks[:room - 1]
    rows = []
    for kind, task in shown:
        if kind == "agent":
            name = task["type"]
            share = context_share(task["context"], session.get("window"))
            pct = share or 0.0
            text = None if share is not None else ""
        else:
            name = task["command"] or "shell"
            load = task["load"]
            pct = clamp(load, 0.0, 100.0) if load is not None else 0.0
            # Past a core the figure is still the truth - a parallel build is
            # 400% - but the column is four wide.
            text = ("--%" if load is None else "%.0f%%" % min(load, 999.0))
        label = "└ " + name
        rows.append({
            # Cut to the session rows' twelve, with an ellipsis: a command is
            # rarely short, and a longer label would widen the label column of
            # every row in the box and narrow every meter with it.
            "label": label if len(label) <= 12 else label[:11] + "…",
            "stops": TEMP_GRAD, "pct": pct, "pct_text": text, "right": "busy",
        })
    if len(shown) < len(tasks):
        rows.append({"label": "└ +%d" % (len(tasks) - len(shown)),
                     "stops": TEMP_GRAD, "pct": 0.0, "pct_text": "",
                     "right": "more"})
    return rows

# The fault claude_state last wrote to the log, or None while all is well.
# A fault that stands is said once, not once a frame: until 2026-10-25 a
# file of the wrong shape wrote the same line five times a second, and
# window.log is only set aside when a window opens.
_FAULT = None


def _say_fault(fault):
    global _FAULT
    if fault == _FAULT:
        return
    if fault:
        log(fault)
    elif _FAULT:
        log("claude usage readable again")
    _FAULT = fault


def claude_state():
    """What Claude Code is doing right now, or None.

    Read once per frame and handed to both the header measurement and the
    drawing. Collecting it twice would be a second scan of ~/.claude for a
    figure already in hand - the one part of a frame that is not cheap.
    """
    try:
        usage = claude_usage.collect()
        fault = None
    except Exception as exc:                  # never take the wallpaper down
        fault = f"claude usage unavailable: {exc}"
        usage = None
    # collect() doesn't raise - it degrades to zeroes and leaves what went
    # wrong here, which is the only way a fault inside it ever reaches a log.
    if claude_usage.LAST_ERROR:
        fault = fault or f"claude usage scan failed: {claude_usage.LAST_ERROR}"
        claude_usage.LAST_ERROR = None
    _say_fault(fault)
    # .get rather than [], because this is read before any box is drawn now:
    # a document of the right version and the wrong shape would take the whole
    # frame down here, where the same expression inside the box only cost the
    # box. _usable() in claude_usage already rejects those, so this is the
    # belt to its braces and costs nothing.
    return usage if usage and usage.get("model") else None

# The sign goes against the figure the way "%" does - "0.37€", not "0.37 EUR" -
# for the same reason every other reading in this strip is written tight: a
# header group is measured in columns and the claude box is the one that is
# always short of them. A currency with no sign here keeps its code.
CURRENCY_SIGNS = {"EUR": "€", "USD": "$", "GBP": "£", "JPY": "¥"}

def money_text(amount, currency):
    """0.37, "EUR" -> "0.37€". An unknown currency keeps its code: "0.37 CHF"."""
    sign = CURRENCY_SIGNS.get((currency or "").upper())
    if sign:
        return f"{amount:.2f}{sign}"
    # `or ""` and not the bare name: a quota file written by another version
    # can carry a null here, and "50.00 None" is worse than "50.00".
    return f"{amount:.2f} {currency or ''}".strip()


def claude_corner(usage):
    """What the claude box says about itself, as one run of words - the shape
    the gpu and cpu boxes beside it took on 2026-09-16.

    The plan used to sit in here and no longer does: it is a fact about the
    account rather than about what is happening, and the session percentage
    right after it already says what the plan is being spent on.
    """
    # The word only while there is something to name. `sessions` is every
    # Claude Code *running right now* - the per-process files under ~/.claude,
    # each checked against its pid's own command line - so the word appearing
    # means one is open on this machine, and its absence is not a gap in the
    # line but the answer. Everything after it is what the transcripts still
    # say about the block, which outlives any session.
    corner = ["claude"] if usage["sessions"] else []
    if usage["model_short"] and SHOW_MODEL:
        corner.append(usage["model_short"])
    if usage["effort"] and SHOW_EFFORT:
        corner.append(usage["effort"])
    # The message count was here until 2026-09-22. It is gone rather than
    # moved: it is a tally of the block, not a reading of now, and the header
    # is the one place in the window where every other word is about this
    # moment. Its SHOW_MSGS switch went with it the same day - it was kept for
    # half a day "so that putting it back is one line", which was true of the
    # switch and not of the count: usage["messages"] is still collected, so
    # putting it back is the one append below, with or without a flag nothing
    # reads.
    # `left <n>%` was here until the evening of 2026-09-28: what remained of
    # the five-hour window, and at the wall the credits took its place. Taken
    # out, asked for, to make room for user@host; the SESSION row below says
    # the same thing spent rather than left. The credits stay, on their own terms
    # (credits_title: from CREDITS_AT, or over their own ceiling).
    # Moved up from the inner frame's corner on 2026-09-22.
    extra = credits_title(usage)
    if extra:
        corner.append(extra)
    # The credits are not here. They were, from 2026-09-19 to 09-20, written
    # "+0.37€" so the run would still fit - and it did not: the long form was
    # four columns over what this desktop's strip has, and even the short one
    # spent columns this header has to take off the clock at its end. They now
    # sit in the inner frame's right-hand corner, which is the corner for a
    # figure that is not about this moment - see credits_title.
    if usage["speed"] == "fast":
        corner.append("fast")               # only worth a word when unusual
    return corner

def claude_header(usage, clock=None):
    """The claude box's header groups: one per reading, then the clock.

    Same shape as the gpu, cpu and net boxes - each thing in its own ┐…┌ group
    rather than run together with dashes, the clock included: see clock_groups
    for why it is no longer the one run of words left in the strip.
    """
    parts = ((claude_corner(usage) if usage else [])
             + (clock_groups(clock) if SHOW_CLOCK else []))
    return [p for p in parts if p]

def render_extra_box(usage, width, height, clock=None, specs=None, header=None,
                     note=None, indent=0):
    """The third box of the top strip: what Claude Code is doing right now.

    Nearly everything in it comes from the files Claude Code writes under
    ~/.claude. The two published percentages are the exception: they are not
    on disk, so claude_usage fetches them with the OAuth token stored there -
    off the frame's path, in a child of its own. See claude_usage.py, which
    carries the detail of what is read and what is sent.

    Carries the user@host clock because it is the rightmost box on screen -
    the corner the clock has always sat in. Before this box existed that was
    the cpu box's corner.

    `note` is who and where - marked_note(), the bat's columns in front of
    user@host - and opens the header at its left-hand end, `indent` columns
    in from the corner; the Claude groups follow it `indent` columns further
    on, and the rest of the border runs to the right-hand corner. None leaves
    the header centred and the note on the graph's top row, as it was before
    the note moved up into the header.
    """
    left = [note] if note else None
    if not usage:
        # Claude Code has never run here, or nothing is readable: an empty
        # frame rather than a box full of zeroes pretending to be data. Whose
        # machine it is still holds.
        return render_stats_box(left, [], None, width, height,
                                inner_title="",
                                outer_right=(header if header is not None
                                             else claude_header(None, clock)),
                                center_header=not left, header_indent=indent,
                                header_gap=indent if left else None)

    # render_stats_box graphs percentages - it clamps whatever it is given to
    # 0-100 - so the series has to be scaled here rather than handed over as
    # raw tokens, which would clamp every point of it to full height.
    #
    # Scaled to the tallest point on screen, the way btop scales its network
    # graph, rather than to the pace the BURN meter is measured against.
    # Against a fixed pace a quiet stretch draws a flat line along the floor
    # and says nothing; against its own maximum the shape of the work is
    # visible whatever the magnitude, and the figure beside BURN is what says
    # how big it actually is.
    # The peak is taken over the whole series - that is the scale, and cutting
    # it would change what the graph says - but only the tail is scaled, since
    # the graph shows two samples per column and cannot draw more than that.
    # `width` is the box, wider than the graph inside it, so this keeps more
    # than enough.
    whole = usage["series"] or []
    peak = max(whole or [0.0])
    series = ([clamp(v * 100.0 / peak, 0.0, 100.0) for v in whole[-(width * 2):]]
              if peak > 0 else [])
    # What the top of the graph is worth. The drawing is scaled to its own
    # maximum, so without this there is no way to tell a quiet minute from a
    # busy one: the same shape fills the box either way. The Burn row already
    # says where the line stands *now*, and it says it in the same unit, so
    # the two read together - "max 18.9k/m" up here against "2.1k/m" down
    # there is a tenth of the peak, and the graph's own height shows it.
    #
    # Labelled, because an unlabelled figure in the same unit as Burn's would
    # be read as another reading of now rather than as the scale.
    # The rate as it stands right now, on the short constant - the figure that
    # moves while you watch. It replaced "max <peak>/m" on 2026-09-22: the
    # scale is a fact about the drawing, and what was wanted in that corner is
    # the work itself. The Burn row keeps the slow average, so the two say the
    # same thing at two speeds.
    graph_label = ("%s/m" % compact_number(usage["burn"])) if usage["burn"] > 0 else None
    # Handed in by the caller, which had to build them anyway to know how tall
    # this box should be. Built here as well until 2026-09-22, which ran the
    # whole of extra_stats twice a frame for one answer.
    specs = (specs if specs is not None else extra_stats(usage))[:stats_capacity(height)]
    return render_stats_box(
        left, specs, series, width, height, graph_stops=TEMP_GRAD,
        # No inner header, like the gpu and cpu boxes beside it. The session
        # count and the message count were here; the session percentage that
        # replaced the API-equivalent cost on 09-15 was on the right of the
        # same line. Both frames titled at once read as two boxes rather than
        # one, so the inner one is a plain frame and the percentage moved into
        # the corner opposite. The message count is not carried anywhere else:
        # it is the one figure this change drops.
        inner_title="",
        # No corner on the inner frame: the credits moved to the outer header
        # on 2026-09-22, where the rest of what this says about the account
        # already sits.
        right_title=None,
        center_header=not left,
        header_indent=indent,
        # The Claude groups follow user@host at a fixed distance - the same
        # run of "─" as the corner's - rather than being pushed to the
        # right-hand corner: pushed, the gap was whatever the machine line
        # left over (eight columns), and read as two headers. Halved on
        # request, 2026-09-28; the right-hand end takes the rest.
        header_gap=indent if left else None,
        graph_label=graph_label,
        # Who, and where: in the header's left-hand end since the evening of
        # 2026-09-28, asked for. It sat under the header, centred on the
        # graph's top row, while the header was centred and short of columns;
        # with `left` gone from the header there is room, and the graph's top
        # row is the graph's again. A caller that hands no note gets it back
        # down there.
        graph_note=None if left else marked_note(),
        # The very groups claude_header measured, so the box cannot be sized
        # for a header it does not draw - handed over by the caller that
        # measured them, rather than built a second time for the same frame.
        outer_right=(header if header is not None else claude_header(usage, clock)))

# Who this is and where, for the header's left-hand end. Its own reading and
# not a slice of `clock_format`: the clock's own placeholders (/user, /host)
# put it *in* the header when they are used, and the point here is to take it
# out of there.
SHOW_HOST = True


def host_name():
    return os.uname().nodename


def host_note():
    """`user@host`, or None where it would say nothing."""
    if not SHOW_HOST:
        return None
    try:
        host = host_name()
    except OSError:
        host = ""
    user = user_name()
    if not user and not host:
        return None
    return "%s@%s" % (user, host) if host else user


# Columns kept blank in front of user@host, plus one to part them from it,
# for the bat the window paints there (MarkedLabel, in bin/batmonitor).
# Kept in the text rather than drawn over it, so that the note is centred
# with the bat as one piece and so that the graph cannot show through: the
# note is written over the graph's cells, blanks included. A frame printed
# without the window shows the blanks and nothing in them. Zero drops the bat.
MARK_COLUMNS = 3


def marked_note():
    """host_note() with the room for the bat in front of it."""
    note = host_note()
    if note and MARK_COLUMNS:
        return " " * (MARK_COLUMNS + 1) + note
    return note


def user_name():
    try:
        return os.environ["USER"]
    except KeyError:
        pass
    try:
        import pwd          # only on the odd desktop session with no $USER
        return pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        return str(os.getuid())

def clock_text(uptime=None):
    """btop's `clock_format`, with the placeholders its config documents:
    /user, /host and /uptime. Substituted after strftime, so a name carrying a
    percent sign can't be read as a date code."""
    fmt = btop_option("clock_format", "%X")
    if not fmt:
        return None
    text = time.strftime(fmt)
    if "/user" in text:
        text = text.replace("/user", user_name())
    if "/host" in text:
        text = text.replace("/host", host_name())
    if "/uptime" in text:
        text = text.replace("/uptime",
                            format_uptime(uptime) if uptime is not None else "")
    return text

def clock_groups(text):
    """The clock as the header groups it is drawn in, rather than one run.

    Every other reading in the top strip took a ┐…┌ group of its own when the
    boxes stopped running their figures together with dashes.
    The clock kept the " - " its `clock_format` carries, so
    "user@host - 00:30:22" sat as one reading beside five that were
    separated. Split on that same " - ", and the user@host and the time each
    get a group - for free: a group boundary spends "┌─┐", the three columns
    " - " spent.

    Only on " - ": a format string is somebody's own, so nothing else in it is
    taken apart, and a `clock_format` without it stays the single group it was.
    """
    return [p for p in (text or "").split(" - ") if p]



def credits_title(usage):
    """The extra-usage balance for the inner box's corner, or None.

    Shown on either of two counts, because the balance becomes worth a corner
    for two unrelated reasons:

    - a published window at nine tenths or more, close enough to the wall that
      the next long answer can cross it and spend credits;
    - the credits already past their own ceiling, whatever the windows say.

    The second is why the first is not enough. Seen 2026-09-21: the credits
    just past their ceiling while both windows sat under a half - every bar in
    the box calm, the one figure that had gone over hidden. A threshold on the
    windows answers "is the next request about to be billed"; it cannot answer
    "has the billing already run past its limit".

    Both thresholds arrived on 2026-09-21. Before that the corner waited for a
    full window, on the reasoning that below the wall nothing is billed against
    credits: true of the flow, silent about the balance.

    Called "extra" and not "bonus": it is the endpoint's own word for it
    (`extra_usage`).
    """
    if not usage or not SHOW_USAGE:
        return None
    quota = usage.get("quota") or {}
    credits = quota.get("credits") or {}
    currency = credits.get("currency")
    # Read as numbers before anything is decided on them: this comes off a
    # file another version may have written. Read before the thresholds too,
    # and not after: whether the credits are over their ceiling is one of the
    # thresholds.
    try:
        used = float(credits["used"])
    except (KeyError, TypeError, ValueError):
        return None
    try:
        limit = float(credits["limit"])
    except (KeyError, TypeError, ValueError):
        limit = None
    near_wall = any(_window_near_full(quota.get(k))
                    for k in ("five_hour", "seven_day"))
    # `limit` of zero is not a ceiling of zero that everything exceeds - it is
    # an endpoint that published no ceiling, and there is nothing to be over.
    over_credits = bool(limit) and used >= limit
    if not (near_wall or over_credits):
        return None
    # `off` and not a balance when the endpoint says the credits cannot cover
    # a send: at the wall that is the whole question, and a figure that will
    # not be spent is the wrong answer to it. Observed together on 2026-09-22
    # - credits short of their ceiling with `enabled` false and
    # "out_of_credits" beside them, a balance that looks spendable and is not.
    if credits.get("enabled") is False:
        return "extra off"
    if not limit:
        return "extra " + money_text(used, currency)
    return "extra %.2f/%s" % (used, money_text(limit, currency))


def claude_title(usage):
    """The boxes view's claude box, as the groups of its top border: the word
    always - it names the box - then the model, the effort, and "fast" when
    it is on. What the big header carries in the graph view."""
    title = ["claude"]
    if usage and usage["model_short"] and SHOW_MODEL:
        title.append(usage["model_short"])
    if usage and usage["effort"] and SHOW_EFFORT:
        title.append(usage["effort"])
    if usage and usage["speed"] == "fast":
        title.append("fast")
    return title


def extra_text(usage):
    """The credits for the boxes view, always rather than near the wall:
    that box has a border to spare for them. None when they cannot pay for a
    send, are not published, or no quota is in hand yet: "extra off" was
    written there for an hour on 2026-09-30 and taken out, asked for - a
    border saying what is not there."""
    if not usage or not SHOW_USAGE:
        return None
    quota = usage.get("quota") or {}
    if not quota:
        return None
    credits = quota.get("credits") or {}
    if not credits or credits.get("enabled") is False:
        return None
    try:
        used = float(credits["used"])
    except (KeyError, TypeError, ValueError):
        return None
    try:
        limit = float(credits.get("limit") or 0)
    except (TypeError, ValueError):
        limit = 0
    currency = credits.get("currency")
    if not limit:
        return "extra " + money_text(used, currency)
    return "extra %.2f/%s" % (used, money_text(limit, currency))


# How full a published window has to be before the credits are worth a
# corner. The wallpaper warned at four fifths of the ceiling; this window sits
# one notch later, near enough the wall to matter and late enough to stay quiet on
# an ordinary day.
CREDITS_AT = 90.0

# And how full one has to be before the extra-usage balance is worth a *bar*:
# the wall itself, not a notch before it. The corner above is a warning and belongs
# early; the bar answers the question you only have once a window is spent -
# what is left to keep working on - so it has no business on a screen where
# the answer is still "the window you are already in".
EXTRA_AT = 100.0


def _window_at(window, threshold):
    """Is this published window at or past `threshold` percent?

    Read off `percent` unclamped on purpose. Claude Code's own SDK notes say
    a window's utilization "values above 1 occur when usage legitimately runs
    past a window's cap, e.g. lower-priority episodes past the 5-hour limit",
    so a figure over a hundred is a reading and not a fault - it is the shape
    a session takes while lower-priority work is running. The bar clamps for
    drawing; this test must not.

    A window whose reset has passed is not at anything, whatever its last
    figure says: extra_stats draws it as "Reset" and an empty bar, and until
    2026-10-01 the header beside that bar still said "extra" off the finished
    window's 95% until the next refresh landed.

    Nor is one with no reset at all, which extra_stats draws the same way -
    the shape the endpoint gives a window nothing has started. Read as live
    here until 2.9.1, so a figure without its reset put "extra" in the
    header beside a bar that said "Reset".
    """
    try:
        if window is None or float(window.get("percent")) < threshold:
            return False
        resets = window.get("resets_at")
        return bool(resets) and float(resets) > time.time()
    except (TypeError, ValueError):
        return False


def _window_near_full(window):
    return _window_at(window, CREDITS_AT)


if os.name == "nt":
    # Windows' own readings under the names box.py asks for: see win.py. In the
    # same shapes, so everything drawn from them is what Linux draws.
    import win

    def read_gpu_info():                                                # noqa: F811
        return win.gpu_info() if SHOW_GPU else None

    def disk_mounts(value=None):                                        # noqa: F811
        return win.disk_mounts(btop_option("disks_filter", DISKS_FILTER_DEFAULT)
                               if value is None else value)

    read_cpu_jiffies, read_cpu_info = win.cpu_jiffies, win.cpu_info
    read_meminfo, read_uptime, disk_row = win.meminfo, win.uptime, win.disk_row
    read_net, read_link_speed = win.net, win.link_speed
    host_name, user_name = win.host_name, win.user_name


def reset_frame_caches():
    """Forget the readings a fresh process would not have had.

    This code was written for one process per frame, so what it calls a
    per-process cache was a per-*frame* cache over there. This window is
    resident: without this call every one of them would hold its first reading
    for the whole session. Measured before it was added - cpu load frozen at
    7% over three passes, and box.conf answering with whatever was on disk when
    the window opened.

    Only two survive the cut: the rest belonged to the disks, the process list
    and the tmux panes, none of which this window draws.
    """
    global _CPU_JIFFIES, _CONFIG
    _CPU_JIFFIES = None
    _CONFIG = None
