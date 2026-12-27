"""What batmonitor draws, and what it draws it with.

The drawing lives in `frame.py` and `render.py` next to this file - this
project's own copies, which is what it has instead of a dependency on an
installed wallpaper. What lives *here* is the part that is about this window
and nothing else: one line having to carry the whole machine, so the cards
lose their names, the temperatures ride next to the percentages they belong
to, and the extra-usage balance waits for a window to be full rather than four
fifths of one.

The frame code was written for a wallpaper, where a process draws one frame and
exits. This window is resident, so every reading it caches "for the life of
the process" would otherwise be answered once and then repeated all session.
`build()` calls `frame.reset_frame_caches()` for exactly that.
"""
import json
import math
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import claude_usage                              # noqa: E402
import frame                                     # noqa: E402
import render                                    # noqa: E402

# Narrower than this and the meter rows stop laying out; wider and the window
# stops being a window. Both are what the box asks for, not what it is given:
# the cell is scaled to whatever room there is (see batmonitor).
#
# Since 2026-10-16 (2.4.0, asked for: "the information always fits the
# window") a caller can hand build() more than this - the columns and rows the
# window has room for at its cell - and the drawing spreads over them: wider
# boxes, longer meters, more graph. MAX_COLS still caps what the box asks for
# on its own account; it no longer caps what it is given.
MIN_COLS = 74
MAX_COLS = 120
# The least (columns, rows) the last build() needed, whatever it was handed:
# what the window fits its cell to (bin/batmonitor, _fit).
LAST_NATURAL = None

# How long each machine reading is kept before it is taken again. The window
# draws ten times a second because the graph and the two rate figures change
# that fast; nothing else on screen does. Measured 2026-09-22 over 30s,
# counting changes in the text actually displayed:
#
#   gpu load        every 0.2s        cpu frequency   every 0.1s
#   gpu temp        every 7.5s        cpu temp        every 10.0s
#   VRAM            never             RAM             never
#
# So each group is re-read at the pace of its fastest member and no faster.
# The cpu sits at half a second rather than a tenth on purpose: its frequency
# does change ten times a second, and watching it do so is watching noise.
#
# This is a cache with a clock, not one of the per-process caches README.md
# warns about: every entry has an age and is thrown away on it.
GPU_TTL = 0.2
CPU_TTL = 0.5
MEM_TTL = 1.0

_READINGS = {}


def _every(key, ttl, read, now):
    """`read()` at most once per `ttl`, its answer held in between.

    `now` is time.monotonic(), like every interval this module keeps for
    itself: a wall clock stepped back would hold the readings still for as
    long as the step."""
    held = _READINGS.get(key)
    if held is not None and now - held[0] < ttl:
        return held[1]
    value = read()
    _READINGS[key] = (now, value)
    return value
# Columns of border left free on either side of a centred header's groups.
# Not decoration: without it a header exactly as wide as the window draws its
# first group hard against the corner, and the two borders of one window stop
# looking like a pair. Three is the smallest run of "─" that still reads as a
# margin rather than as a gap between groups.
BORDER_MARGIN = 3


# Every number on the machine line is written to a fixed width, padded on the
# left. Not decoration: the line is centred in the border, so one character
# more anywhere in it shifts every group sideways - measured, "ram 9.7" going
# to "ram 10.2" moved the whole line from column 2 onward, several times a
# second as the readings changed. Padded, the line only ever changes its
# digits.
#
# The widths are what each reading can actually reach: "100%" and "9.7"/"31.2"
# at three and four, a temperature at four ("56°C"), five if the config asks
# for fahrenheit.
def _num(text, width=0):
    """A number, unpadded.

    It was right-justified to a fixed width from 00:15 to 00:40 on
    2026-09-22, to stop a centred line sliding every time a digit was gained.
    It worked and it cost: "gpu  1.0" and "-   4%" carried two and three
    spaces of nothing, which is a lot of hole in a line that is eighty columns
    of readings. The line is no longer centred - see build() - so the border's
    own dashes take up the slack instead, and the numbers are written plainly.
    `width` is kept so the call sites still say what they expect.
    """
    return str(text)


def _pct(value, width=4):
    """A percentage at a fixed width, or the same width of "not yet".

    The cpu load is None for the first second after the window opens - two
    samples of /proc/stat 0.8s apart are needed - so the placeholder holds the
    column rather than letting four of them appear a second in and shove the
    centred line sideways. "--%" says which figure is missing instead of
    passing the wait off as a zero.
    """
    return "--%" if value is None else "%.0f%%" % value


def _labelled(label, readings):
    """One group per piece of hardware: `label first - second - third`.

    Everything one component has to say is a single ┐…┌ group, because three
    columns of border per group is what they cost and a component is one
    thing. The readings inside are joined by " - " and keep their own order.

    The units the label already implies are left off the numbers - "gpu
    1.0/8.0" and not "1.0/8.0 Go", "cpu 3.3/5.2" and not "3.3/5.2 GHz".
    A line that has to fit in 74 columns spends them on readings, and the one
    thing lost is the distinction between a machine measured in gigabytes and
    one measured in gigahertz - which the words gpu, cpu and ram already make.
    """
    if not readings:
        return [label]
    # A space and not a colon: the label opens the group the way every other
    # group on this border opens, and three colons across the line were three
    # columns spent saying what the layout already says.
    return ["%s %s" % (label, " - ".join(readings))]


def gpu_groups(info):
    """The card as one reading, not as an inventory."""
    if info is None:
        return []
    temps = info["temps"]
    edge = temps.get("edge") or next(iter(temps.values()), None)
    readings = []
    if info["vram_used"] is not None:
        total = f"/{render.human_gigs(info['vram_total'])}" if info["vram_total"] else ""
        readings.append(_num(render.human_gigs(info["vram_used"]), 4) + total)
    # Load last, after the temperature: what the machine holds and how hot it
    # runs are the steady readings, and the one that swings between two looks
    # at the same second sits better at the end of the group than wedged
    # between them.
    if edge is not None:
        readings.append(_num(frame.format_temp(edge[0]), 4))
    readings.append(_pct(info["busy"]))
    return _labelled("gpu", readings)


# How long a stretch of /proc/stat the cpu figure is differenced over. At the
# window's own 200ms the number is a reading of the last fifth of a second and
# jumps about accordingly; near a second it is the same kind of figure btop
# prints.
CPU_WINDOW = 0.8
# A sample older than this is not differenced against. A hidden window takes
# no sample (its frames stop), so the first one back was set against the last
# one before it, and the line said the mean of the whole time hidden - minutes
# of it - as the load of now. "--%" for the next CPU_WINDOW instead, as when
# the window opens (2026-10-03).
CPU_STALE = 5.0

_JIFFIES = None
_JIFFIES_AT = 0.0
_LOAD = None


def cpu_load(now):
    """This window's own cpu reading, or None until it has two samples.

    Measured here and not read out of a file some other program keeps up to
    date: until 2026-09-21 this came from a `history` file written by the
    wallpaper this code comes from - so with no wallpaper running
    the figure sat at whatever had last been written and read as a current one.
    Measured over three passes it never moved while the graphs beside it did.

    Removed on 2026-09-22 with the percentages, and back the same evening when
    they came back: it is the only thing on the machine line that has to be
    sampled rather than read, so deleting it deletes the reading itself.
    """
    global _JIFFIES, _JIFFIES_AT, _LOAD
    if _JIFFIES is not None and now - _JIFFIES_AT < CPU_WINDOW:
        return _LOAD
    sample = frame.read_cpu_jiffies()
    if not sample:
        return _LOAD
    previous, previous_at = _JIFFIES, _JIFFIES_AT
    _JIFFIES, _JIFFIES_AT = sample, now
    if previous and now - previous_at > CPU_STALE:
        _LOAD = None
        return _LOAD
    if previous and len(previous) == len(sample):
        busy = sample[0][0] - previous[0][0]
        total = sample[0][1] - previous[0][1]
        if total > 0:
            _LOAD = render.clamp(100.0 * busy / total, 0.0, 100.0)
    return _LOAD


def cpu_groups(info, load):
    readings = []
    if info["freq"] is not None and frame.SHOW_CPU_FREQ:
        # Without its unit, like every other number on this line - see
        # _labelled. freq_text writes "3.3/5.2 GHz"; the tail goes.
        readings.append(render.freq_text(info["freq"], info["freq_max"]).split(" ")[0])
    if info["temp"] is not None and frame.CHECK_TEMP:
        readings.append(_num(frame.format_temp(info["temp"]), 4))
    readings.append(_pct(load))           # last, as on the gpu
    return _labelled("cpu", readings)


def mem_groups():
    """What is in use, named for what it is.

    btop's own row calls it "used", which reads as a figure about the box it
    sits in; on one shared line the label has to say which reading it is. No
    swap: on this machine it is zram, and a row that never moves is not a
    reading.
    """
    mem = frame.read_meminfo()
    if not mem:
        return []
    return _labelled("ram", [_num(render.human_gigs(mem["used"]), 4)
                             + "/" + render.human_gigs(mem["total"])])


# How stale the two published percentages may get *while there is work going
# on*. They are the one thing in this box that cannot simply be read faster:
# they come off the endpoint `/usage` reads, and that endpoint rate-limits.
#
# So the question is not how often to ask but when. A tick asks at the same
# rate all day and is wrong at both ends: it spends requests on an idle
# desktop, and on a busy one it leaves the figures minutes behind the work
# that is moving them. Asking when a transcript moves spends nothing at rest
# and is a minute behind while you type.
#
# A minute, and it has now been established twice over.
#
# The note this constant used to carry read "thirty seconds was answered
# eleven times out of eleven", and on 2026-09-22 that line was taken as
# licence to lower the floor to 30s. It was not: eleven answers in a row say
# what one burst tolerated, not what the endpoint allows all day. Measured
# within the hour - a request 37 seconds after an accepted one was refused, so
# that gap was already too short - and a single 429 costs
# `wait = max(QUOTA_TTL, previous*2)`, which is four minutes of back-off
# during which nothing on this machine can refresh anything at all. The two
# measurement runs that found the figures aged to 244s and 276s were not
# finding a bug in the pacing; they were watching that back-off.
#
# So: never twice inside this interval, whatever else the code knows.
#
# Ninety seconds since 2026-09-28, on the first two dated refusals the log
# ever held - both the request exactly one minute after an accepted one, with
# a session busy. The minute that held all day on 2026-09-22 did not hold any
# more.
# The price is a figure up to half a minute older while work is running; the
# reading `window.log` gives from now on is whether the refusals stop.
#
# Back to sixty seconds on 2026-09-30, asked for: a refresh every minute,
# with the refusals above known. What `window.log` says next is what that
# minute costs, with another program asking the same endpoint beside it.
ACTIVE_QUOTA_TTL = 60.0
# What a figure nobody is spending against may reach before it is asked for
# again. Was the wallpaper's tick, 240s, until 2026-09-30: every minute was
# asked for, at rest too.
IDLE_QUOTA_TTL = 60.0

_PULSE = None
_ASKED = -ACTIVE_QUOTA_TTL         # time.monotonic() of the last request


def nudge_quota(usage, now):
    """Ask for the published figures again when there is work to justify it.

    "Work" is two things, and it took measuring to find the second.

    The first is the transcripts moving: a message counted, tokens spent, a
    cache read - the same numbers that move SESSION and WEEK.

    The second is a session simply being busy. A transcript is written per
    turn, not while a turn runs, so through a long answer the counters sit
    perfectly still while the percentage behind them climbs. Measured
    2026-09-21 over a seven-minute turn: two refreshes 71s and 66s apart while
    messages were landing, then a 240s gap - which is to say this asked for
    nothing at all during the stretch where it mattered most.

    Everything that makes this safe is already in claude_usage: the request
    goes out in a detached child, behind a lock, and refresh_quota_async
    honours the back-off a 429 asked for. The floor here is what keeps it from
    reaching that back-off in the first place.
    """
    global _PULSE, _ASKED
    if not usage:
        return
    pulse = (usage["messages"], usage["tokens"], usage["cache_read"])
    # The first pass counts as movement: the window has just opened, which is
    # the moment someone wants the figure, and it is also when the cache is
    # most likely to be the one a closed session left behind.
    moved = _PULSE is None or pulse != _PULSE
    _PULSE = pulse
    # Anything that is not plainly at rest counts as work. The status is not
    # the two words it was taken for: measured 2026-09-21 over seven minutes,
    # a session spent 277s reading "shell" - Claude Code running a tool - and
    # 149s reading "busy". Testing for "busy" alone put every tool call into
    # the idle regime, and the figures aged to 244s while a turn was running.
    # Written as "not resting" rather than as a list of the statuses seen, so
    # a word this was never told about is treated as work rather than as
    # silence.
    # A running subagent is work too, and the one kind the first test cannot
    # see: a background agent spends tokens while its session reads "idle".
    # Its transcript is counted, so the counters above move when it lands a
    # reply - but like a session's, it is written per turn, and a long think
    # moves nothing. Shells are not here - they spend no tokens.
    active = any(s["status"] not in ("", "idle") or s.get("agents")
                 for s in usage["sessions"])
    # Work is work, whether a turn has just landed or is still running: both
    # get the minute the endpoint tolerates. Splitting them to ask faster on a
    # landing was tried on 2026-09-22 and answered with a 429 - see
    # ACTIVE_QUOTA_TTL. What is left of that attempt, and what was worth
    # keeping, is `active` above: a tool call is work too.
    ttl = ACTIVE_QUOTA_TTL if (moved or active) else IDLE_QUOTA_TTL
    quota = usage.get("quota") or {}
    if now - (quota.get("at") or 0) < ttl:
        return                                   # what is in hand is fresh
    # Also the only thing standing between this and the back-off: the child
    # writes the file when it answers, so until then the quota's own timestamp
    # is still the old one and the test above would let a second request go.
    tick = time.monotonic()
    if tick - _ASKED < ACTIVE_QUOTA_TTL:
        return
    # Marked only when a request actually went out. A refresh declined - one
    # already in flight, a pause a refusal asked for - used to count as asked
    # too, so a server's "come back in 45s" was followed by up to a whole
    # interval more of waiting.
    if claude_usage.refresh_quota_async():
        _ASKED = tick


# --- desktop notifications ------------------------------------------------
# At the wall the one question is when work can go on, and until 2026-09-28
# the only way to know was to look at this window. So the desktop is told
# three things about the five-hour session, each once per window:
#
#   near   - it crosses NOTIFY_AT (the threshold `extra` already uses)
#   wall   - it is full (frame.EXTRA_AT), and whether credits will pay
#   reset  - the window it was near or at has rolled over: go on
#
# A window is known by its `resets_at`, which the endpoint publishes and
# which changes exactly when the window does. What has been said is kept in
# a file, so a window restarted at 95% does not say "95%" a second time.
# Only the session: a full week with a quiet session is not news in the
# moment, and the header already says it.
NOTIFY_AT = frame.CREDITS_AT
# A reset is only news for a while. A window that was closed through it and
# opens hours later has nothing to announce - the figure on screen says it.
RESET_NEWS_SECONDS = 900.0
NOTICES_PATH = os.path.join(frame.STATE_DIR, "notices.json")
_NOTICES = None                  # {(kind, resets_at)} already said
LAST_USAGE = None                # what build() last drew, for session_notice


def _window_key(resets_at):
    """A five-hour window's name: its reset, to the minute.

    Not int(resets_at): the endpoint publishes it with a fraction of a
    second that varies from one answer to the next - 11:40:00.07, then
    11:39:59.9 - and on 2026-09-28 the whole-second key read those as two
    windows and said "near" twice, at 90% and again at 93%. Resets fall on
    the hour; a minute is far finer than any two windows are apart.
    """
    try:
        return int(round(float(resets_at or 0) / 60.0)) * 60
    except (TypeError, ValueError):
        return 0


def _notices():
    global _NOTICES
    if _NOTICES is None:
        try:
            with open(NOTICES_PATH) as fh:
                # Normalised on the way in, which also merges the pairs a
                # file written by the whole-second key can hold.
                _NOTICES = {(k, _window_key(r)) for k, r in json.load(fh)["sent"]}
        except (OSError, ValueError, KeyError, TypeError):
            _NOTICES = set()
    return _NOTICES


def _remember(keys, now):
    sent = _notices()
    sent.update(keys)
    # A day is more than any window this could still be asked about.
    for key in [k for k in sent if k[1] < now - 86400]:
        sent.discard(key)
    tmp = "%s.%d.tmp" % (NOTICES_PATH, os.getpid())
    try:
        os.makedirs(os.path.dirname(NOTICES_PATH), exist_ok=True)
        with open(tmp, "w") as fh:
            json.dump({"sent": sorted(sent)}, fh)
        claude_usage._replace(tmp, NOTICES_PATH)
    except OSError:
        pass


def _when(resets, now):
    return "%s, in %s" % (time.strftime("%H:%M", time.localtime(resets)),
                          frame.compact_duration(resets - now))


def _wall_money(quota):
    """What happens to the next request at the wall - the money half of it."""
    credits = quota.get("credits") or {}
    if credits.get("enabled") is False:
        return "Extra usage is off: requests wait for the reset."
    try:
        used = float(credits["used"])
    except (KeyError, TypeError, ValueError):
        return ""
    limit = credits.get("limit")
    currency = credits.get("currency")
    if limit:
        return "Extra usage is billed: %s of %s." % (
            frame.money_text(used, currency), frame.money_text(float(limit), currency))
    return "Extra usage is billed: %s so far." % frame.money_text(used, currency)


def quiet_tick(now=None):
    """What a hidden window still does: keep the published figures moving at
    the resting pace and say what the desktop should be told. No scan, no
    drawing - the notifications are for exactly the moments nobody is looking
    at the window, and until 2026-09-28 they stopped along with the drawing.
    """
    now = now or time.time()
    claude_usage.reap_children()
    quota = claude_usage.current_quota(now)
    return session_notice(now, {"quota": quota})


def session_notice(now=None, usage=None):
    """(title, body) the desktop should be told now, or None.

    At most one per call, the most urgent first; each (kind, window) once.
    """
    now = now or time.time()
    usage = usage if usage is not None else LAST_USAGE
    quota = (usage or {}).get("quota") or {}
    five = quota.get("five_hour") or {}
    resets = _window_key(five.get("resets_at"))
    percent = five.get("percent")
    sent = _notices()

    # The reset first: it is about a window that is over, which the figures
    # in hand may still describe for a minute until the next refresh.
    for kind, window in sorted(sent):
        if kind in ("near", "wall") and window <= now and ("reset", window) not in sent:
            news = now - window < RESET_NEWS_SECONDS
            _remember({("reset", window)}, now)
            if news:
                return ("Claude session reset",
                        "The five-hour window is fresh again - work can go on.")
    if percent is None or not resets or resets <= now:
        return None                  # no figure, or one about a finished window
    try:
        percent = float(percent)
    except (TypeError, ValueError):
        return None
    if percent >= frame.EXTRA_AT and ("wall", resets) not in sent:
        # "near" goes with it: a window that went straight to full has
        # nothing left to warn about.
        _remember({("wall", resets), ("near", resets)}, now)
        body = "Resets at %s." % _when(resets, now)
        money = _wall_money(quota)
        return ("Claude session is full", body + (" " + money if money else ""))
    if percent >= NOTIFY_AT and ("near", resets) not in sent:
        _remember({("near", resets)}, now)
        # Rounded the way the Session bar rounds its figure: since 2026-09-30
        # it can come from the status line with a decimal (91.6), and "%d"
        # cut that to 91 while the bar beside it said 92.
        shown = int("%.0f" % percent)
        return ("Claude session at %d%%" % shown,
                "%d%% left, resets at %s." % (max(0, 100 - shown), _when(resets, now)))
    return None


_WARNED = set()


def _safely(what, read, default):
    """A reading that fails costs its own line and not the window.

    The wallpaper's rule, and its notes were explicit about the case that
    matters: a desktop with no AMD card must get one without a gpu box, not a
    broken one. The same holds here, where the whole machine is one line - a
    sysfs read that throws would otherwise replace the drawing with the text
    of an exception, five times a second.

    Said once per kind of failure, on stderr, which the launcher keeps in
    ~/.local/state/batmonitor/window.log.
    """
    try:
        return read()
    except Exception as exc:                     # any reading, any fault
        if what not in _WARNED:
            _WARNED.add(what)
            frame.log("%s unreadable: %r" % (what, exc))
        return default


def clock(cpu):
    """user@host and the time, as btop's clock_format writes them.

    No uptime: it is the one figure here that nothing is ever decided on, and
    this window has one header line at each end.
    """
    return frame.clock_text(cpu["uptime"] if cpu else None) or None


# Whether the window's font draws braille a cell wide, which the window measures
# (bin/batmonitor, _fits). DejaVu Sans Mono, the one Ubuntu always has, holds
# no braille: a proportional face stood in for it, a fifth wider, and every row
# with a graph in it ran past the others and out of the window (2.9.9, found by
# the first CI run). Blocks then, unless box.conf asks for braille by name.
BRAILLE_FITS = True


def apply_settings():
    """The settings the drawing reads out of module globals, per frame.

    They are globals because that is how btop's own config reaches the code
    that draws with it. They are re-read every frame because box.conf is a
    file a person edits, and this window is open for days.
    """
    frame.TEMP_SCALE = (frame.btop_option("temp_scale", "celsius").strip().lower()
                        or "celsius")
    frame.CHECK_TEMP = frame.btop_flag("check_temp")
    frame.SHOW_CPU_FREQ = frame.btop_flag("show_cpu_freq")
    render.SIZE_BASE = frame.size_base()
    symbol = frame.btop_option("graph_symbol", "").strip().lower()
    render.GRAPH_SYMBOL = ("block" if symbol == "block"
                           or (symbol != "braille" and not BRAILLE_FITS) else "braille")


# --- the boxes view --------------------------------------------------------
# A second way of drawing the same window, asked for on 2026-09-30: no graph
# behind everything, but two boxes side by side under a header that says only
# who, where and when - the machine on the left, Claude on the right, each
# with small graphs of its own - and the uptime in the bottom right-hand
# corner. The window switches between them with "v" (bin/batmonitor), and
# opens in DEFAULT_VIEW. "graph" is the view this window always had.
# "system" (the same day, asked for) is the machine box alone, with the bat
# and user@host at the header's left-hand end rather than centred.
VIEWS = ("graph", "boxes", "system")
# The view every launch opens in: the two boxes, since 2026-09-30, asked for.
# Not the last one shown - that was kept in window.json for the first hours
# of the views, and a window left on "system" came back on it.
DEFAULT_VIEW = "boxes"

# The free space on a disk moves by the megabyte, not by the tenth of a second.
DISK_TTL = 5.0
# The disks are stat'ed on threads of their own, one a disk (2.9.3). statvfs
# is the one reading here that waits on a device: a FUSE filesystem - an
# NTFS USB disk through ntfs-3g, which works its free space out of the
# volume's bitmap, and serves one request at a time behind a long copy - or a
# disk that has stopped answering holds it in the kernel, and on the GTK main
# loop that froze the whole window. Measured 2026-11-28: a USB SSD's fuseblk
# mount held statvfs past ten seconds, then past thirty three times running,
# and the window harness, building one frame, sat in uninterruptible sleep
# until check.sh's two-minute timeout. The threads are waited for DISK_WAIT
# together: what answers in time - all of it, ordinarily, in microseconds -
# is drawn at once; a disk that does not keeps its last figures (or no row,
# if it never answered) and the others go on; and no second thread is
# started for a disk while its first one is still waiting.
DISK_WAIT = 0.25
_DISK_JOBS = {}                  # (device, mount) -> (thread, what it hands back)
_DISK_LAST = {}                  # (device, mount) -> the last row it gave
_DISK_SLOW = set()               # the mounts said not to answer


def _take_disk(key, holder, faults):
    """What a finished stat handed back: its row kept, or its fault noted."""
    if "error" in holder:
        faults.append(holder.pop("error"))
    elif "row" in holder:
        row = holder.pop("row")
        if row:
            _DISK_LAST[key] = row
        else:
            _DISK_LAST.pop(key, None)
        if key in _DISK_SLOW:
            _DISK_SLOW.discard(key)
            frame.log("disk %s answering again" % key[1])


def _disk_rows():
    """The boxes view's disks, each stat'ed off the main loop: see DISK_WAIT.
    A fault in a stat is raised once the others are in, for _safely to say."""
    wanted = frame.disk_mounts(frame.btop_option("disks_filter",
                                                 frame.DISKS_FILTER_DEFAULT))
    faults, started = [], []
    for key in wanted:
        job = _DISK_JOBS.get(key)
        if job is not None:
            if job[0].is_alive():
                if key not in _DISK_SLOW:
                    _DISK_SLOW.add(key)
                    frame.log("disk %s not answering - its row keeps its last figures"
                              % key[1])
                continue
            del _DISK_JOBS[key]
            _take_disk(key, job[1], faults)       # an answer that came late
        holder = {}

        def work(key=key, holder=holder):
            try:
                holder["row"] = frame.disk_row(*key)
            except Exception as exc:            # raised on the main loop
                holder["error"] = exc

        thread = threading.Thread(target=work, name="batmonitor-disk", daemon=True)
        _DISK_JOBS[key] = (thread, holder)
        thread.start()
        started.append(key)
    deadline = time.monotonic() + DISK_WAIT
    for key in started:
        thread, holder = _DISK_JOBS[key]
        thread.join(max(0.0, deadline - time.monotonic()))
        if not thread.is_alive():
            del _DISK_JOBS[key]
            _take_disk(key, holder, faults)
    # A disk unmounted takes its row with it; a thread still waiting on it is
    # kept, so that it is not started twice if the disk comes back.
    for key in [k for k in _DISK_LAST if k not in wanted]:
        del _DISK_LAST[key]
    if faults:
        raise faults[0]
    return sorted((_DISK_LAST[k] for k in wanted if k in _DISK_LAST),
                  key=lambda d: d["mount"])


# rtk writes a row per command Claude Code runs through it; a figure two
# seconds behind the last one is as current as anyone reads it. Between two
# looks the file is only stat'ed, and queried when it has moved.
RTK_TTL = 2.0
# One point of a machine graph per drawn frame, and as many kept as the widest
# square could want - a square is a handful of columns, two points each.
# One a second until 2026-10-01, when "more animated" was asked for: an
# eight-column square then held sixteen seconds and moved by one dot a second,
# which read as a still picture. Nine tenths of the boxes views' 200ms
# cadence: a frame arriving a hair early would otherwise skip its point and
# the next one take two.
HISTORY_STEP = 0.18
HISTORY_KEEP = 240
_HISTORY = {}
_HISTORY_AT = None
# The cpu graph's own /proc/stat sample. The load the machine line prints is
# held CPU_WINDOW (0.8s), so a graph fed from it would draw each value four
# times over, a staircase; the graph measures over its own step instead, the
# spikes a 0.8s mean irons out included. 100Hz jiffies over sixteen threads
# still resolve 0.2s to about a third of a percent.
_GRAPH_JIFFIES = None
# The view the history was taken for. The graph view samples nothing, so a
# history kept across a switch came back with the points from before it glued
# to the new ones, the time in between missing from the drawing. Emptied on
# every switch instead, as README.md always said it was (made so 2026-10-01,
# asked for).
_HISTORY_VIEW = None
# A gap this long between two points starts the history again, as a switch
# does. A hidden window - minimised, covered, on another desktop - draws no
# frame and takes no point, so the first frame back found the points from
# before glued to the new ones, the time in between missing, and its first
# point was worse than glued: the net rate and the cpu load averaged over the
# whole time hidden (2026-10-03). Far above a frame's 0.2s, and above what a
# busy main loop holds one back.
HISTORY_GAP = 5.0
# The net square's counters at its last point, (tick, frame.read_net()).
_NET_BYTES = None

# The net square's scale (2026-10-01). A rate runs from a few hundred bytes a
# second to the link's whole width, and a square has four to eight dots each
# way, so a linear scale draws one of two things. Fixed to the link, nothing:
# on a gigabit line the first of four dots would need 16 MB/s. Fitted to the
# series' own peak, as btop's `net_auto` does, noise: a trickle fills the
# box. Logarithmic, then, and fixed like the
# other squares' root scale - a height always means the same rate - from
# btop's own floor for that auto scale, 10 KiB/s, to the link's speed.
# Measured on this machine at rest, Claude Code running, in 0.2s steps: 0 to
# 40 KB/s, a few spikes to 600 KB/s. Two rows of graph - four dots each way,
# the boxes view beside few sessions - draw the carpet alone up to about
# 350 KB/s, a second dot from there, a third from 3.7 MB/s, all four from
# 39 MB/s.
NET_FLOOR = 10240.0
# What full is when no card says how fast its link is: a gigabit.
NET_LINK_DEFAULT = 125e6
# A link's speed changes when a cable is swapped or Wi-Fi renegotiates.
LINK_TTL = 10.0

# The squares' least size: "╭─ cpu ╮" is eight columns, and two rows of graph
# are the least that still show a shape. They grow to fill whatever the box
# has left over.
SQUARE_MIN_W = 8
SQUARE_MIN_H = 4
# In the system view the squares are the box's only graphs, and nothing
# beside it sets the height: four rows of graph rather than two.
SYSTEM_SQUARE_H = 6
# The claude box's least width: a meter row is 27 columns before its meter
# (label, percentage, value), and a meter under fifteen stops reading.
CLAUDE_MIN_W = 44
# The machine rows' label column, at most. A disk is named by its partition
# (nvme0n1p2), which fits; a longer name is cut rather than let widen the box.
LABEL_MAX = 10


def net_rates(before, after, seconds):
    """(received, sent) in bytes a second between two frame.read_net()s.

    Over the interfaces both readings have, and never below zero: a card
    unplugged, or a driver reloaded with its counters back at nought, is a
    point of nothing rather than a vast negative one."""
    common = before.keys() & after.keys()
    return tuple(sum(max(0, after[n][i] - before[n][i]) for n in common) / seconds
                 for i in (0, 1))


def _log_rate(series, top):
    """Rates in bytes a second as percentages of the net square: see
    NET_FLOOR. Nothing at or under the floor, 100 at `top`."""
    span = math.log(max(top, NET_FLOOR * 10) / NET_FLOOR)
    return [100.0 * math.log(v / NET_FLOOR) / span if v > NET_FLOOR else 0.0
            for v in series]


def _sample(tick, load, gpu, mem, view, net=None):
    """The machine graphs' history, one point a frame, for `view` alone.

    `load` is the machine line's figure, used only for as long as the graph
    has no /proc/stat sample of its own to measure from. `net` is this
    frame's frame.read_net(), differenced against the last point's."""
    global _HISTORY_AT, _HISTORY_VIEW, _GRAPH_JIFFIES, _NET_BYTES
    if view != _HISTORY_VIEW or (_HISTORY_AT is not None
                                 and tick - _HISTORY_AT > HISTORY_GAP):
        _HISTORY.clear()
        _HISTORY_AT = None
        _HISTORY_VIEW = view
        _NET_BYTES = None
        # The cpu square's own sample goes too: kept, its first point after
        # a long switch or a hidden spell was the load over all of it.
        _GRAPH_JIFFIES = None
    if _HISTORY_AT is not None and tick - _HISTORY_AT < HISTORY_STEP:
        return
    _HISTORY_AT = tick
    if net is not None:
        if _NET_BYTES is not None and tick > _NET_BYTES[0]:
            down, up = net_rates(_NET_BYTES[1], net, tick - _NET_BYTES[0])
            for key, value in (("down", down), ("up", up)):
                series = _HISTORY.setdefault(key, [])
                series.append(value)
                del series[:-HISTORY_KEEP]
        _NET_BYTES = (tick, net)
    if load is not None:
        sample = _safely("cpu", frame.read_cpu_jiffies, None)
        previous, _GRAPH_JIFFIES = _GRAPH_JIFFIES, sample or _GRAPH_JIFFIES
        if sample and previous and len(previous) == len(sample):
            total = sample[0][1] - previous[0][1]
            if total > 0:
                load = render.clamp(100.0 * (sample[0][0] - previous[0][0])
                                    / total, 0.0, 100.0)
    for key, value in (("cpu", load),
                       ("gpu", gpu.get("busy") if gpu else None),
                       ("ram", mem["used"] * 100.0 / mem["total"] if mem else None)):
        if value is not None:
            series = _HISTORY.setdefault(key, [])
            series.append(value)
            del series[:-HISTORY_KEEP]


def machine_lines(cpu, load, gpu, mem, disks):
    """(label, number, unit, (middle, unit), tail) per row of the machine box.

    What the machine line says, in the units it leaves off there: the cpu's
    clock in GHz, the VRAM and the RAM in use in Go (the RAM read free until
    2026-10-01, asked for: used, like the VRAM above it), and what is free -
    not used - of each disk, since that is the figure a person about to fill
    one is asking for. Temperature and load stay beside the cpu and the gpu;
    the RAM and the disks put their total and the share *used* in those two
    columns (asked for, 2026-09-30: it read "55.2 Go free" before, then the
    share free for an afternoon) - so the last column is a load on every row,
    the higher the fuller.
    """
    lines = []
    if cpu:
        freq = ("%.1f" % (cpu["freq"] / 1000.0)
                if cpu["freq"] is not None and frame.SHOW_CPU_FREQ else "")
        temp = (frame.format_temp(cpu["temp"])
                if cpu["temp"] is not None and frame.CHECK_TEMP else "")
        lines.append(("cpu", freq, "GHz" if freq else "", (temp, ""), _pct(load)))
    if gpu:
        used = (render.human_gigs(gpu["vram_used"])
                if gpu["vram_used"] is not None else "")
        edge = gpu["temps"].get("edge") or next(iter(gpu["temps"].values()), None)
        temp = frame.format_temp(edge[0]) if edge is not None and frame.CHECK_TEMP else ""
        lines.append(("gpu", used, "Go" if used else "", (temp, ""), _pct(gpu["busy"])))
    if mem:
        lines.append(("ram", render.human_gigs(mem["used"]), "Go",
                      (render.human_gigs(mem["total"]), "Go"),
                      _pct(mem["used"] * 100.0 / mem["total"])))
    for disk in disks or []:
        label = disk["label"]
        if len(label) > LABEL_MAX:
            label = label[:LABEL_MAX - 1] + "…"
        room = disk["used"] + disk["free"]
        lines.append((label, render.human_gigs(disk["free"]), "Go",
                      (render.human_gigs(disk["total"]), "Go"),
                      _pct(disk["used"] * 100.0 / room if room > 0 else None)))
    return lines


# The middle column: a temperature ("100°C", five) or a total with its unit
# ("1833 Go", seven).
MIDDLE_W = 7


def _line_cells(line, label_w):
    """One machine row at a fixed width, so the columns line up and a figure
    gaining a digit moves nothing: label, number, unit, then the middle
    column (temperature, or total) and the last (load, or share free)."""
    label, number, unit, (middle, middle_unit), tail = line
    c = render.Cells()
    c.add(label.ljust(label_w), render.MAIN_FG)
    c.add(" " + number.rjust(5), render.MAIN_FG)
    c.add(" " + unit.ljust(3), render.TITLE_COLOR)
    if middle_unit:
        c.add(" " + middle.rjust(MIDDLE_W - len(middle_unit) - 1), render.MAIN_FG)
        c.add(" " + middle_unit, render.TITLE_COLOR)
    else:
        c.add(" " + middle.rjust(MIDDLE_W), render.MAIN_FG)
    c.add(" " + tail.rjust(4), render.MAIN_FG)
    return c


# A column of space inside each box, on both sides, between its border and
# what it holds. Without it the rows ran from border to border and read as
# pushed against one side or the other (2026-09-30, "they are not centred").
BOX_PAD = 1


def _framed(width, height, title, body, bottom=None):
    """A box as rows of Cells: its title centred in the top border, `body`
    (rows of Cells, `width` - 2 - 2 * BOX_PAD wide) inside, BOX_PAD columns
    in from either border, and `bottom` centred in the closing border."""
    inner = width - 2
    rows = [render.box_top(width, title, center=True)]
    for i in range(height - 2):
        row = render.Cells().add("│", render.BOX_COLOR, True)
        row.add(" " * BOX_PAD)
        if i < len(body):
            row.extend(body[i])
        row.pad_to(1 + inner).truncate(1 + inner)
        rows.append(row.add("│", render.BOX_COLOR, True))
    rows.append(render.box_top(width, bottom, center=True, bottom=True) if bottom
                else render.box_bottom(width))
    return rows


def _curve(series):
    """A machine graph's points on a square-root scale.

    Asked for on 2026-10-01 ("more animated"): a square is two to four rows,
    eight to sixteen dots, so on a linear scale a machine at rest - cpu
    10-12%, gpu 0-10% - is one dot high whatever it does, and the graph is a
    flat line scrolling. The same load is seen moving on a graph twelve rows
    tall, which a square is not. The root keeps 0 and 100 where
    they are and a height always means the same load (25% is half-way, 4% a
    fifth), but gives the bottom of the range the room: 10% is a third of the
    square, and 10 against 12% is a dot apart. Fixed, not scaled to the
    series' own peak like the burn graph - that would make noise look like
    work."""
    return [10.0 * math.sqrt(render.clamp(v, 0.0, 100.0)) for v in series]


def _gauge(title, series):
    """A machine square drawn at the width it is given: cpu, gpu, ram."""
    return lambda w, h: render.graph_box(w, h, title,
                                         _curve((series or [])[-(w * 2):]),
                                         render.CPU_GRAD, floor=True)


def _net_square(link):
    """The net square, right of ram (2026-10-01, asked for):
    btop's net graph - download growing up from the middle, upload down from
    it - on the scale NET_FLOOR describes, full at the link's speed."""
    top = link or NET_LINK_DEFAULT
    return lambda w, h: render.mirror_box(
        w, h, "net", _log_rate((_HISTORY.get("down") or [])[-(w * 2):], top),
        _log_rate((_HISTORY.get("up") or [])[-(w * 2):], top),
        render.NET_DOWN_GRAD, render.NET_UP_GRAD)


def _squares(width, height, graphs):
    """Graphs side by side, one column apart, filling `width` exactly. Each
    is a function of the width and height it gets: _gauge, _net_square.

    Tried for a quarter of an hour on 2026-09-30 and undone, asked for: one
    width for all, of the parity that centres a three-letter title exactly,
    the rest in the gaps. The squares came out two columns narrower with
    three-column gaps; filling the width reads better than a title centred
    to the half-column.
    """
    n = len(graphs)
    if not n or height < 3:
        return []
    base, spare = divmod(width - (n - 1), n)
    boxes = []
    for i, draw in enumerate(graphs):
        boxes.append(draw(base + (1 if i < spare else 0), height))
    rows = []
    for r in range(height):
        row = render.Cells()
        for i, b in enumerate(boxes):
            if i:
                row.add(" ")
            row.extend(b[r])
        rows.append(row)
    return rows


def build_boxes(cols, usage, cpu, load, gpu, mem, disks, uptime, when,
                claude=True, net=None, link=None, rows=0, rtk=None):
    """(html rows, columns, rows) for the boxes view, or with `claude` False
    for the system view: the machine box alone, as wide as the frame. `net`
    is this frame's frame.read_net(), None for no net square; `link` its
    speed, frame.read_link_speed(). `rtk` is frame.read_rtk_gain(), None for
    none. `cols` and `rows` are the size wanted, honoured wherever it is
    more than the boxes need: see LAST_NATURAL."""
    global LAST_NATURAL
    note = frame.marked_note()
    # Who and where - the bat and user@host as one piece - at the header's
    # left-hand end, and the clock at its right-hand end, each BORDER_MARGIN
    # in from its corner: in the same columns in all three views (asked for,
    # 2026-09-30; the note was centred here for an hour). The Claude groups
    # are in their own box in this view.
    top = [note] if note else []
    clock_groups = frame.clock_groups(when) if frame.SHOW_CLOCK else []
    # The machine box's name, and the uptime after it, in its bottom border.
    up = uptime_text(uptime)
    foot = ["system"] + ([up] if up else [])

    lines = machine_lines(cpu, load, gpu, mem, disks)
    label_w = max([len(line[0]) for line in lines] + [3])
    line_w = label_w + 16 + MIDDLE_W
    graphs = []
    if cpu:
        graphs.append(_gauge("cpu", _HISTORY.get("cpu")))
    if gpu:
        graphs.append(_gauge("gpu", _HISTORY.get("gpu")))
    if mem:
        graphs.append(_gauge("ram", _HISTORY.get("ram")))
    if net is not None:
        graphs.append(_net_square(link))
    left_inner = max(line_w, len(graphs) * SQUARE_MIN_W + max(0, len(graphs) - 1))
    left_w = max(left_inner + 2 + 2 * BOX_PAD, render.header_width(foot) + 2)
    clock_w = _tail_width(clock_groups)
    if not claude:
        return _build_system(cols, lines, label_w, graphs, left_w, top,
                             clock_groups, clock_w, foot, rows)

    # What rtk has saved, after the model and the effort (2026-10-25, asked
    # for). Counted in the box's least width like the rest of the title, so
    # the window makes room for it rather than box_top dropping it.
    saved = frame.rtk_text(rtk)
    title = frame.claude_title(usage) + ([saved] if saved else [])
    extra = frame.extra_text(usage)
    specs = frame.extra_stats(usage) if usage else []
    # The title with BORDER_MARGIN on either side, as every centred border
    # keeps: it never mattered while the title was shorter than the box's
    # least width, and the rtk group made it the longest thing there.
    right_min = max(CLAUDE_MIN_W, render.header_width(title) + 2 * BORDER_MARGIN,
                    render.header_width([extra]) if extra else 0)
    # Two columns of margin inside the outer frame and one between the boxes.
    need = min(max(MIN_COLS, left_w + right_min + 5, _head_width(top, clock_w),
                   _foot_width(open_toggle())), MAX_COLS)
    cols = max(cols, need)
    # Room the window gives past what the boxes need is shared between them:
    # the machine box's squares widen with it as the claude box's meters do.
    # Given all to the claude box, a wide window drew meters a hundred columns
    # long beside squares eight wide.
    left_w += (cols - need) // 2
    left_inner = left_w - 2 - 2 * BOX_PAD
    right_w = cols - 5 - left_w

    box_least = max(2 + len(lines) + (SQUARE_MIN_H if graphs else 0),
                    2 + len(specs) + SQUARE_MIN_H)
    LAST_NATURAL = (need, box_least + 2)
    # Rows past that go to the graphs: the squares on the left, burn on the
    # right, both under their rows of text.
    box_h = max(box_least, rows - 2)
    height = box_h + 2

    # Centred as a block over the squares, as in the system view: four of
    # them (with net, 2026-10-01) are wider than the table.
    lead = " " * max(0, (left_inner - line_w) // 2)
    left_body = [render.Cells().add(lead).extend(_line_cells(line, label_w))
                 for line in lines]
    left_body += _squares(left_inner, box_h - 2 - len(lines), graphs)

    right_inner = right_w - 2 - 2 * BOX_PAD
    layout = render.stats_layout(specs, right_inner, render.STAT_RIGHT_W)
    right_body = [render.stat_row(spec, right_inner, layout) for spec in specs]
    # The burn graph: the rate series scaled to its own peak, as the graph
    # view scales the one behind everything. After "burn" in its border,
    # what every session has spent in the block: the tokens in thousands, as
    # on the Burn row, and what they come to at API prices (2026-10-26, asked
    # for - "put the money back"; the border carried the rate, "129k/m",
    # until then). Dollars, because claude_usage.PRICING is.
    whole = (usage or {}).get("series") or []
    peak = max(whole or [0.0])
    series = ([render.clamp(v * 100.0 / peak, 0.0, 100.0)
               for v in whole[-(right_inner * 2):]] if peak > 0 else [])
    spent = ([frame.kilo_tokens(usage.get("tokens") or 0),
              frame.money_text(usage.get("cost") or 0.0, "USD")]
             if usage and usage.get("block_start") else None)
    graph_h = box_h - 2 - len(specs)
    if graph_h >= 3:
        right_body += render.graph_box(right_inner, graph_h, "burn", series,
                                       render.TEMP_GRAD, spent)

    grid = _outer(cols, height, render.box_top(cols, top, indent=BORDER_MARGIN,
                                               corners=render.OUTER_FRAME),
                  clock_groups)
    # The two boxes are named in their bottom borders, not their top ones
    # (2026-09-30, asked for, "to give it some air"): the top row of the
    # window is the header's, and two more titled rules right under it read
    # as three headers stacked. The credits, when there are any, take the
    # claude box's top border instead.
    for i, row in enumerate(_framed(left_w, box_h, None, left_body, foot)):
        render.put_row(grid, 1 + i, 2, row)
    for i, row in enumerate(_framed(right_w, box_h, extra, right_body, title)):
        render.put_row(grid, 1 + i, 3 + left_w, row)
    return [render.grid_row_html(row) for row in grid], cols, height


def _build_system(cols, lines, label_w, graphs, left_w, top, clock_groups,
                  clock_w, foot, rows=0):
    """The system view: the machine box alone, filling the frame, under a
    header with the bat and user@host at its left-hand end - BORDER_MARGIN
    in from the corner, like the graph view's - and the clock at its right.
    No floor at MIN_COLS: that is the width two boxes need, and one box
    drawn that wide would be mostly empty rows. Wider or taller when the
    window has the room, the squares taking it."""
    global LAST_NATURAL
    need = min(max(left_w + 4, _head_width(top, clock_w),
                   _foot_width(open_toggle())), MAX_COLS)
    cols = max(cols, need)
    box_w = cols - 4
    inner = box_w - 2 - 2 * BOX_PAD
    box_least = 2 + len(lines) + (SYSTEM_SQUARE_H if graphs else 0)
    LAST_NATURAL = (need, box_least + 2)
    box_h = max(box_least, rows - 2)
    height = box_h + 2
    # The rows of text are a table narrower than the box: centred as a block,
    # so it sits over the squares rather than against the left border.
    lead = max(0, (inner - (label_w + 16 + MIDDLE_W)) // 2)
    body = [render.Cells().add(" " * lead).extend(_line_cells(line, label_w))
            for line in lines]
    body += _squares(inner, box_h - 2 - len(lines), graphs)
    grid = _outer(cols, height,
                  render.box_top(cols, top, indent=BORDER_MARGIN,
                                 corners=render.OUTER_FRAME),
                  clock_groups)
    for i, row in enumerate(_framed(box_w, box_h, None, body, foot)):
        render.put_row(grid, 1 + i, 2, row)
    return [render.grid_row_html(row) for row in grid], cols, height


# --- opening with every Claude session --------------------------------------
# The SessionStart hook opens this window whenever a claude starts in a
# konsole. Since 2.9.0 (2026-11-10, asked for: "make the window's opening
# optional, add a tick somewhere on the interface") that is a choice, made
# with a tick at the right-hand end of the window's bottom border - in the
# column the clock ends in at the top - clicked to turn it over
# (bin/batmonitor), kept in window.json as `open_with_claude`, and read by
# batmonitor-open. The menu entry opens the window either way.
#
# None draws no tick: the window says which, and a text render of the box,
# which has no window to click, says nothing.
OPEN_WITH_CLAUDE = None
OPEN_TEXT = "open with claude"
# Ticked, and not. ASCII unless the window has measured ☑ and ☐ a cell wide
# in its own font, as "M" is (bin/batmonitor, _tick_marks): Noto Sans Mono
# has neither, and a fallback face draws them wider - the corner after them
# would stand out of line with every other row's.
TICK_MARKS = ("[x]", "[ ]")


def open_toggle():
    """The tick and its words, "☑ open with claude", or None."""
    if OPEN_WITH_CLAUDE is None:
        return None
    return "%s %s" % (TICK_MARKS[0 if OPEN_WITH_CLAUDE else 1], OPEN_TEXT)


def _foot_width(toggle):
    """The columns a bottom border carrying the tick needs: the tick's group,
    BORDER_MARGIN at either corner and as much again between."""
    return render.header_width([toggle]) + 3 * BORDER_MARGIN if toggle else 0


def _foot(cols, left=None, room=True):
    """The outer frame's bottom border: `left` - the graph view's machine
    line - anchored at its left-hand end, and the tick at its right-hand end
    where `room` says it fits."""
    toggle = open_toggle() if room else None
    if not left and not toggle:
        return render.box_bottom(cols, render.OUTER_FRAME)
    return render.box_top(cols, left or None, [toggle] if toggle else None, False,
                          bottom=True, indent=BORDER_MARGIN,
                          corners=render.OUTER_FRAME)


def uptime_text(uptime):
    """"uptime : 03:48:45", "uptime : 1d 03:48:45" past a day - btop's
    format_uptime, written after "system" in that box's bottom border: the
    machine's age belongs with the machine. Asked for on 2026-09-30, after
    "3h48m45s" for a minute; before that it went through the window's bottom
    right-hand corner ("up 03:44:03", then "up 3h44m") and beside the clock."""
    return None if uptime is None else "uptime : " + render.format_uptime(uptime)


def _tail(groups, corner):
    """The clock as the right-hand end of a border: "─ 12:46:43 ", the
    margin, the corner - box_top's own pieces, so it reads as part of the
    rule it is laid over."""
    tail = render.Cells()
    for i, text in enumerate(groups):
        tail.add("─ " if i == 0 else " ─ ", render.BOX_COLOR, True)
        tail.add(text, render.TITLE_COLOR, False)
    tail.add(" " + "─" * BORDER_MARGIN, render.BOX_COLOR, True)
    return tail.add(corner if render.OUTER_FRAME else " ", render.BOX_COLOR, True)


def _tail_width(groups):
    """Columns _tail takes, corner included; nothing without groups."""
    return (render.header_width(groups) - 1 + BORDER_MARGIN) if groups else 0


def _head_width(top, clock_w):
    """A header with `top` BORDER_MARGIN in from the left-hand corner and the
    clock's tail at the right: the corner, the margin, the groups, at least
    three columns of rule between, the tail."""
    return 1 + BORDER_MARGIN + render.header_width(top) - 2 + 3 + max(clock_w, 1)


def _header_html(cols, top_row, clock_groups):
    """`top_row` with the clock laid over its right-hand end, as markup."""
    row = [(" ", None, False)] * cols
    render.put_row([row], 0, 0, top_row)
    if clock_groups:
        tail = _tail(clock_groups, "╮")
        render.put_row([row], 0, cols - tail.width, tail)
    return render.grid_row_html(row)


def _outer(cols, height, top_row, clock_groups):
    """The grid of a boxes or system view, with its outer frame drawn: the
    header row given, the uptime and the clock laid over its right-hand end,
    a plain bottom border, and the sides."""
    grid = [[(" ", None, False)] * cols for _ in range(height)]
    render.put_row(grid, 0, 0, top_row)
    if clock_groups:
        tail = _tail(clock_groups, "╮")
        render.put_row(grid, 0, cols - tail.width, tail)
    render.put_row(grid, height - 1, 0, _foot(cols))
    if render.OUTER_FRAME:
        for r in range(1, height - 1):
            grid[r][0] = ("│", render.BOX_COLOR, True)
            grid[r][cols - 1] = ("│", render.BOX_COLOR, True)
    return grid


def build(cols=0, view="graph", rows=0):
    """(html rows, columns, rows): the claude box, with the machine underneath.

    `cols` and `rows` are the size wanted. Less than the drawing needs is
    never honoured - it comes out at what it needs, which LAST_NATURAL then
    says - and more is spread over the drawing: the window hands in the grid
    its whole area holds at its cell, so nothing is left empty around it.
    Until 2026-10-16 `cols` was only the width already in hand, and the grid
    was otherwise exactly what there was to say.

    `view` is "graph" - this - or "boxes" or "system", drawn by build_boxes
    from the same readings.
    """
    global LAST_NATURAL
    # Everything the frame code caches for the life of a process - the
    # /proc/stat counters and box.conf. That process is one frame in the
    # project this came from and the whole session here.
    frame.reset_frame_caches()
    apply_settings()
    now = time.time()
    usage = frame.claude_state()
    global LAST_USAGE
    LAST_USAGE = usage
    nudge_quota(usage, now)
    tick = time.monotonic()
    cpu = _every("cpu", CPU_TTL, lambda: _safely("cpu", frame.read_cpu_info, None), tick)
    gpu = _every("gpu", GPU_TTL, lambda: _safely("gpu", frame.read_gpu_info, None), tick)
    when = clock(cpu)

    if view in ("boxes", "system"):
        load = _safely("cpu", lambda: cpu_load(tick), None) if cpu else None
        mem = _every("meminfo", MEM_TTL,
                     lambda: _safely("memory", frame.read_meminfo, None), tick)
        disks = _every("disks", DISK_TTL,
                       lambda: _safely("disks", _disk_rows, []), tick)
        uptime = _safely("uptime", frame.read_uptime, None)
        net = _safely("network", frame.read_net, None)
        link = (_every("link", LINK_TTL, lambda: _safely(
            "link speed", lambda: frame.read_link_speed(net), None), tick)
            if net else None)
        _sample(tick, load, gpu, mem, view, net)
        rtk = (_every("rtk", RTK_TTL, lambda: _safely("rtk", frame.read_rtk_gain, None),
                      tick) if view == "boxes" else None)
        return build_boxes(cols, usage, cpu, load, gpu, mem, disks, uptime, when,
                           claude=view == "boxes", net=net, link=link, rows=rows,
                           rtk=rtk)

    # cpu, then gpu, then ram - swapped 2026-09-22. The order is also the
    # order they are dropped in when the line will not fit: build() trims from
    # the right, so ram goes first and the cpu group is the last one standing.
    machine = ((_safely("cpu", lambda: cpu_groups(cpu, cpu_load(tick)), [])
                if cpu else [])
               + _safely("gpu", lambda: gpu_groups(gpu), [])
               + _every("mem", MEM_TTL, lambda: _safely("memory", mem_groups, []), tick))
    # The clock at the header's right-hand end, BORDER_MARGIN in from the
    # corner, as in the boxes and system views (2026-09-30, "align the three
    # views"): the Claude groups follow user@host, the clock is apart.
    clock_groups = frame.clock_groups(when) if frame.SHOW_CLOCK else []
    groups = frame.claude_header(usage, None)
    # user@host, with the bat's columns in front, at the header's left-hand
    # end; the Claude groups at the right-hand end. Measured with them, plus a
    # third margin for the run of "─" between the two ends, so they never
    # butt against each other into what reads as one run of words.
    note = frame.marked_note()
    # Both borders are centred, so each wants room on either side of its
    # groups. Sized to the readings alone, the machine line came out exactly
    # as wide as the window and sat edge to edge - no fill at all - while the
    # header above it had eighteen columns to share. Two borders of the same
    # window reading as two different objects. This asks for a margin on each
    # side, and the window widens to give it rather than the line being
    # squeezed.
    # The window may hand in more than MAX_COLS; then that is the limit, and
    # the note and the machine line are dropped only for want of the room
    # actually there.
    limit = max(MAX_COLS, cols)
    top = (render.header_width(([note] if note else []) + groups)
           + 2 * BORDER_MARGIN + 1 + _tail_width(clock_groups))
    if note and top > limit:
        # A header that would not fit loses the note whole rather than having
        # box_top cut it a character at a time - a hostname cut short is a
        # different machine - and goes back to being centred.
        note = None
    # The centred header, clock included, only where it is the one drawn:
    # built every frame beside `groups` until 2026-10-01, for nothing.
    head = groups if note else frame.claude_header(usage, when)
    if not note:
        top = render.header_width(head) + 2 * BORDER_MARGIN
    need = max(MIN_COLS, top, render.header_width(machine) + 2 * BORDER_MARGIN)
    # The machine line is trimmed from the right rather than widening the
    # window past what a window should be: its last groups are the ones this
    # box can most afford to lose.
    while need > limit and machine:
        machine.pop()
        need = max(MIN_COLS, top,
                   (render.header_width(machine) + 2 * BORDER_MARGIN)
                   if machine else 0)
    need = min(need, limit)
    cols = max(cols, need)

    specs = frame.extra_stats(usage) if usage else []
    # Rows past these go to the graph behind everything; the meters stay
    # centred on it.
    least = len(specs) + 8
    LAST_NATURAL = (min(need, MAX_COLS), least)
    rows = list(frame.render_extra_box(usage, cols, max(least, rows), clock=when,
                                       specs=specs,
                                       header=groups if note else head,
                                       note=note, indent=BORDER_MARGIN))
    if note:
        # The header row again, as render_stats_box drew it, with the clock
        # laid over its right-hand end.
        rows[0] = _header_html(cols, render.box_top(
            cols, [note], groups, indent=BORDER_MARGIN,
            corners=render.OUTER_FRAME, gap=BORDER_MARGIN), clock_groups)
    # The tick after the machine line, at the right-hand end as in the other
    # two views - but only in the room the window already has: the machine
    # line sets this view's width, and widening it by a third for a setting
    # changed once in a while would shrink every glyph under a konsole.
    toggle = open_toggle()
    room = bool(toggle) and (render.header_width(machine + [toggle])
                             + 3 * BORDER_MARGIN <= cols)
    if machine or room:
        # The machine readings *are* the box's bottom border, replacing the
        # plain one the box drew. Until 2026-09-21 they were a box_top added
        # underneath, which opened a second frame and never closed it - two
        # cadres for one window, and a row taller than it had to be.
        #
        # Passed as the *left* title and not centred: a centred line has to be
        # re-divided every time a reading gains a digit, so every group shifts
        # at once. Anchored left, the groups keep their column and the run of
        # "─" before the corner grows or shrinks by the one character that
        # changed - the border absorbing what the numbers used to absorb as
        # padding.
        rows[-1] = _foot(cols, machine, room).truncate(cols).html()
    return rows, cols, len(rows)
