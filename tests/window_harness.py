#!/usr/bin/env python3
"""Drive the window itself - zoom, opacity and the fit - on a real display.

The KWin script has a harness because it runs inside a compositor; this one is
here for the opposite reason. Everything it checks is arithmetic over GTK's
own idea of how big the window is, and GTK only has one once the window is
mapped, so there is no honest way to check it without opening one. It opens
for about a second and closes itself.

Nothing of the machine is touched: XDG_STATE_HOME and XDG_CONFIG_HOME are
pointed at temporary directories, so the running window's zoom and the user's
box.conf are neither read nor written, and the quota cache is copied in so
that no frame finds a figure due and spends a request on `/usage`.

    python3 tests/window_harness.py
"""
import json
import locale
import time
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# On Windows too since 2.10.0, less what reads /proc, starts a bash or calls the
# session bus: what stands in for those there is windows_harness.py's to check.
LINUX = os.name != "nt"
if not LINUX:
    sys.stdout.reconfigure(encoding="utf-8")

STATE = tempfile.mkdtemp(prefix="batmonitor-state-")
CONFIG = tempfile.mkdtemp(prefix="batmonitor-config-")
os.environ["XDG_STATE_HOME"] = STATE
os.environ["XDG_CONFIG_HOME"] = CONFIG

# The real quota, so `collect()` finds nothing due. Without it the first frame
# asks the endpoint, and that endpoint's budget is the scarcest thing this
# project has.
os.makedirs(os.path.join(STATE, "batmonitor"), exist_ok=True)
real = os.path.expanduser("~/.local/state/batmonitor/claude-quota.json")
if os.path.exists(real):
    shutil.copy(real, os.path.join(STATE, "batmonitor", "claude-quota.json"))

# The sources under test, ahead of any installed copy: the app puts
# ~/.local/share/batmonitor first on the path, which is right for the
# installed window and wrong for a bench run out of the tree.
sys.path.insert(0, os.path.join(ROOT, "src", "lib"))
import claude_usage                              # noqa: E402
import frame                                     # noqa: E402
import box                                       # noqa: E402
import render                                    # noqa: E402

# Kept for lock_checks, which calls it with the spawn itself made to fail.
REAL_REFRESH = claude_usage.refresh_quota_async
claude_usage.refresh_quota_async = lambda *a, **k: None
if not LINUX:
    # The checks below put their own spawn in place of posix_spawnp, and hand
    # back pids of nobody's, which Linux finds finished.
    os.posix_spawnp = None
    claude_usage._spawn_refresher = lambda: os.posix_spawnp()
    claude_usage._finished = lambda _pid: True

import gi                                        # noqa: E402
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib, Gdk, Gio, Pango  # noqa: E402

# GTK has just taken the language of whoever runs this, and with it their clock:
# "1:15:30 PM" in English. The checks read one of twenty-four hours.
locale.setlocale(locale.LC_TIME, "C")

CONF = os.path.join(CONFIG, "batmonitor", "box.conf")

LOG = []


def check(what, got, want):
    # (want,) and not want: a tuple wanted and not got was a TypeError here,
    # and the whole bench stopped on it instead of saying FAIL (2026-10-26).
    note(("ok   " if str(got) == str(want) else "FAIL ") + what + ": " +
         str(got) + ("" if str(got) == str(want) else " (want %s)" % (want,)))


def note(what):
    # Printed as it comes (2.9.3), not all at the end: a bench that hangs -
    # a disk that stopped answering held it two minutes on 2026-11-28 - has
    # check.sh show its last lines, which then say where it stopped.
    LOG.append(what)
    print(what, flush=True)


def load_app():
    """The app's own source, with its `main()` call taken off the end.

    Imported rather than copied so the bench cannot drift from what ships;
    exec'd rather than imported because the file is a script and would put a
    window on screen on the import line.
    """
    source = open(os.path.join(ROOT, "src", "bin", "batmonitor"), encoding="utf-8").read()
    assert source.rstrip().endswith("main()"), "the app no longer ends in main()"
    source = source.rstrip()[: -len("main()")]
    namespace = {"__name__": "batmonitor_under_test", "__file__":
                 os.path.join(ROOT, "src", "bin", "batmonitor")}
    exec(compile(source, "batmonitor", "exec"), namespace)
    return namespace


def write_conf(text):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    with open(CONF, "w") as fh:
        fh.write(text)


def scan_checks():
    """The transcript scan's dormant rule, on a transcript tree of its own:
    a transcript not written to for DORMANT_AFTER is looked at only every
    DORMANT_EVERY, and what lands in it meanwhile is counted late, never
    lost and never twice."""
    note("-- transcripts: a dormant one is still counted, once --")
    claude = tempfile.mkdtemp(prefix="batmonitor-claude-")
    saved = (claude_usage.CLAUDE_DIR, claude_usage.DORMANT_EVERY)
    project = os.path.join(claude, "projects", "-bench")
    os.makedirs(project)
    path = os.path.join(project, "s1.jsonl")

    def reply(n, stamp):
        return json.dumps({
            "type": "assistant", "sessionId": "s1",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(stamp)),
            "message": {"id": "m%d" % n, "model": "claude-opus-5-5",
                        "usage": {"input_tokens": 10, "output_tokens": 5,
                                  "cache_read_input_tokens": 0,
                                  "cache_creation_input_tokens": 0}}}) + "\n"

    state = {"buckets": {}, "files": {}}

    def messages():
        return sum(slot[claude_usage.MSGS] for slot in state["buckets"].values())

    def relist():
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])

    try:
        claude_usage.CLAUDE_DIR = claude
        claude_usage.DORMANT_EVERY = 0.3
        claude_usage._DORMANT.clear()
        relist()
        old = time.time() - 600                   # last written ten minutes ago
        with open(path, "w") as fh:
            fh.write(reply(1, old))
        os.utime(path, (old, old))
        claude_usage._scan(state, time.time())
        check("an old transcript is read", messages(), 1)
        check("and set aside as dormant", path in claude_usage._DORMANT, True)
        with open(path, "a") as fh:               # the conversation taken up again
            fh.write(reply(2, time.time()))
        claude_usage._scan(state, time.time())
        check("not looked at again before DORMANT_EVERY", messages(), 1)
        check("its offset kept meanwhile", path in state["files"], True)
        time.sleep(0.35)
        claude_usage._scan(state, time.time())
        check("the reply counted after DORMANT_EVERY", messages(), 2)
        check("written to: dormant no more", path in claude_usage._DORMANT, False)
        claude_usage._scan(state, time.time())
        check("and counted once", messages(), 2)
        os.utime(path, (old, old))
        claude_usage._scan(state, time.time())
        os.remove(path)
        relist()
        claude_usage._scan(state, time.time())
        check("a dormant transcript removed is forgotten",
              (path in state["files"], path in claude_usage._DORMANT), (False, False))
        # Fields of another shape (2.9.6). The sessionId was met once the
        # bucket was added to: it raised there, and the line was counted again
        # on every scan.
        def odd(n, **fields):
            with open(os.path.join(project, "odd%d.jsonl" % n), "w") as fh:
                fh.write(json.dumps(dict(json.loads(reply(n, time.time())), **fields))
                         + "\n")
            relist()
        odd(3, effort={"level": 1}, version=5)
        claude_usage._scan(state, time.time())
        check("an effort and a version of another shape read as none",
              (messages(), state["meta"]["effort"], state["meta"]["version"]), (3, "", ""))
        odd(4, sessionId=["x"])
        raised = 0
        for _ in range(3):
            try:
                claude_usage._scan(state, time.time())
            except TypeError:
                raised += 1
        check("a sessionId that is a list: counted once, nothing raised",
              (messages(), raised), (4, 0))
    finally:
        claude_usage.CLAUDE_DIR, claude_usage.DORMANT_EVERY = saved
        claude_usage._DORMANT.clear()
        relist()
        shutil.rmtree(claude, ignore_errors=True)


def copied_reply_checks():
    """A reply is counted once, whichever transcripts carry it (2.9.8): a
    conversation that is branched starts on a copy of the first one's history,
    hours included and under a session id of its own, and a project's folder
    renamed or a transcript written anew are read from their first line."""
    note("-- transcripts: a reply copied to another one is counted once --")
    claude = tempfile.mkdtemp(prefix="batmonitor-claude-")
    saved = (claude_usage.CLAUDE_DIR, claude_usage.STATE_PATH, claude_usage._CACHED_STATE)
    project = os.path.join(claude, "projects", "-bench")
    os.makedirs(project)
    now = time.time()
    state = {"v": claude_usage.STATE_VERSION, "buckets": {}, "files": {}}

    def reply(n, sid, context=1000, **message):
        return json.dumps({
            "type": "assistant", "sessionId": sid,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - 3600)),
            "message": dict({"id": "msg_01bench%06d" % n, "model": "claude-opus-5-5",
                             "usage": {"input_tokens": 10, "output_tokens": 5,
                                       "cache_read_input_tokens": context,
                                       "cache_creation_input_tokens": 0}}, **message)}) + "\n"

    def write(name, *lines):
        # In place of whatever was there, so another file each time.
        path = os.path.join(project, name + ".jsonl")
        with open(path + ".tmp", "w") as fh:
            fh.writelines(lines)
        os.replace(path + ".tmp", path)

    def counted():
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        claude_usage._DORMANT.clear()
        claude_usage._scan(state, time.time())
        slots = state["buckets"].values()
        return (sum(slot[claude_usage.MSGS] for slot in slots),
                sum(slot[claude_usage.CREAD] for slot in slots))

    try:
        claude_usage.CLAUDE_DIR = claude
        write("s1", reply(1, "s1"), reply(2, "s1"))
        check("two replies of one minute are two", counted(), (2, 2000))
        write("s2", reply(1, "s2"), reply(2, "s2", 4000))
        check("branched: the history copied is not spent again", counted(), (2, 2000))
        check("the branch's own context is read off it all the same, and nothing "
              "counted as its own", (state["sessions"]["s2"][2], state["sessions"]["s2"][0]),
              (4010, 0))
        write("s2", reply(1, "s2"), reply(2, "s2", 4000), reply(3, "s2"))
        check("what the branch goes on to say is", counted(), (3, 3000))
        write("s1", reply(1, "s1"), reply(2, "s1"), "\n")
        check("a transcript written anew: counted once", counted(), (3, 3000))
        os.rename(project, project + "-renamed")
        project += "-renamed"
        check("its folder renamed: counted once", counted(), (3, 3000))
        # What was counted is in the file the scan is kept in, or the first
        # window opened after a branch would count the copy.
        claude_usage.STATE_PATH = os.path.join(claude, "state.json")
        claude_usage._save_state(state)
        claude_usage._CACHED_STATE = None
        state = claude_usage._load_state()
        write("s3", reply(3, "s3"), reply(1, "s3"))
        check("known after a restart too", counted(), (3, 3000))
        write("s4", reply(0, "s4", id=None), reply(0, "s4", id=None), reply(0, "s4", id=["x"]))
        check("a reply with no id to know it by is counted as it comes", counted(), (6, 6000))
        row = [0] * claude_usage.FIELDS
        check("a kept scan without the ids is read again from the transcripts",
              [claude_usage._usable({"v": claude_usage.STATE_VERSION, "buckets": {"1": r}})
               for r in (row + [""], row, row + [None])], [True, False, False])
    finally:
        claude_usage.CLAUDE_DIR, claude_usage.STATE_PATH, claude_usage._CACHED_STATE = saved
        claude_usage._DORMANT.clear()
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        shutil.rmtree(claude, ignore_errors=True)


def synthetic_checks():
    """A line Claude Code writes itself - an API error, a limit reached - is
    no reply of a model (2.9.9): its model is "<synthetic>", and the box said
    so in its border until the next reply, for hours at night."""
    note("-- transcripts: a line that is no model's reply names no model --")
    claude = tempfile.mkdtemp(prefix="batmonitor-claude-")
    saved = claude_usage.CLAUDE_DIR
    project = os.path.join(claude, "projects", "-bench")
    os.makedirs(project)
    now = time.time()
    state = {"buckets": {}, "files": {}}

    def line(n, age, model, tokens, **entry):
        return json.dumps(dict({
            "type": "assistant", "sessionId": "s1",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - age)),
            "message": {"id": "m%d" % n, "model": model,
                        "usage": {"input_tokens": tokens, "output_tokens": tokens,
                                  "cache_read_input_tokens": 0,
                                  "cache_creation_input_tokens": 0}}}, **entry)) + "\n"

    def said(*lines):
        with open(os.path.join(project, "s1.jsonl"), "a") as fh:
            fh.writelines(lines)
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        claude_usage._scan(state, now)
        return state["meta"].get("model"), state["meta"].get("effort")

    try:
        claude_usage.CLAUDE_DIR = claude
        check("a reply names its model and effort",
              said(line(1, 60, "claude-opus-5-6", 10, effort="high")),
              ("claude-opus-5-6", "high"))
        check("an API error after it changes neither",
              said(line(2, 30, "<synthetic>", 0, isApiErrorMessage=True)),
              ("claude-opus-5-6", "high"))
        check("nor the context its session carries", state["sessions"]["s1"][2], 10)
        check("the next reply does", said(line(3, 10, "claude-haiku-5-5", 10, effort="low")),
              ("claude-haiku-5-5", "low"))
    finally:
        claude_usage.CLAUDE_DIR = saved
        claude_usage._DORMANT.clear()
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        shutil.rmtree(claude, ignore_errors=True)


def unsaved_checks():
    """A scan that cannot be written is kept in memory (2.9.9): with no file
    to read back, every frame read every transcript again, whole."""
    note("-- transcripts: a scan that cannot be saved is not made again --")
    claude = tempfile.mkdtemp(prefix="batmonitor-claude-")
    names = ("CLAUDE_DIR", "STATE_PATH", "_CACHED_STATE", "_usage_lines", "log",
             "REFRESH_SECONDS", "SAVE_SECONDS")
    saved = [getattr(claude_usage, n) for n in names]
    project = os.path.join(claude, "projects", "-bench")
    os.makedirs(project)
    now = time.time()
    with open(os.path.join(project, "s1.jsonl"), "w") as fh:
        fh.write(json.dumps({
            "type": "assistant", "sessionId": "s1",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - 60)),
            "message": {"id": "m1", "model": "claude-opus-5-6",
                        "usage": {"input_tokens": 10, "output_tokens": 5}}}) + "\n")
    reads, said = [], []

    def counting(*args):
        reads.append(args[1])
        return saved[3](*args)

    try:
        claude_usage.CLAUDE_DIR = claude
        # A file where its directory should be: refused to root as well.
        blocker = os.path.join(claude, "state")
        with open(blocker, "w"):
            pass
        claude_usage.STATE_PATH = os.path.join(blocker, "claude-usage.json")
        claude_usage._CACHED_STATE = None
        claude_usage._usage_lines = counting
        claude_usage.log = said.append
        claude_usage.REFRESH_SECONDS = claude_usage.SAVE_SECONDS = 0.5
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        counts = [claude_usage.collect(now + i)["messages"] for i in range(4)]
        check("four frames: the reply counted, its transcript read once",
              (counts, len(reads)), ([1, 1, 1, 1], 1))
        check("said once", len(said), 1)
        os.remove(blocker)
        claude_usage.collect(now + 5)
        with open(claude_usage.STATE_PATH) as fh:
            kept = json.load(fh)
        check("written as soon as it can be", len(kept["buckets"]), 1)
        os.remove(claude_usage.STATE_PATH)
        claude_usage.collect(now + 6)
        check("and the state thrown away by hand still starts again", len(reads), 2)
    finally:
        for n, v in zip(names, saved):
            setattr(claude_usage, n, v)
        claude_usage._DORMANT.clear()
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        shutil.rmtree(claude, ignore_errors=True)


def context_size_checks():
    """The size a session without one borrows (claude_usage.
    _latest_window_size): the newest file's, and worked out again only when
    the directory moves - batmonitor-statusline replaces its files, so
    every write it makes moves it."""
    note("-- the borrowed context size: read again when the directory moves --")
    ctx = tempfile.mkdtemp(prefix="batmonitor-context-")
    saved = claude_usage.CONTEXT_DIR
    now = time.time()

    def put(sid, size, age):
        path = os.path.join(ctx, sid + ".json")
        with open(path + ".tmp", "w") as fh:
            json.dump({"at": now - age, "size": size}, fh)
        os.utime(path + ".tmp", (now - age, now - age))
        os.replace(path + ".tmp", path)

    try:
        claude_usage.CONTEXT_DIR = ctx
        claude_usage._LATEST_SIZE = None
        check("no file, no size", claude_usage._latest_window_size(), 0)
        put("a", 200000, 60)
        os.utime(ctx, (now - 60, now - 60))      # and nothing written since
        check("the one file's size", claude_usage._latest_window_size(), 200000)
        # Rewritten in place, which moves the file and not the directory:
        # nothing this project writes does that, and the answer in hand
        # standing shows it was not worked out again.
        # Thirty seconds and not sixty: the same mtime and the same length
        # would read as the same file to _json_by_stat, which is not what is
        # being tested here.
        with open(os.path.join(ctx, "a.json"), "w") as fh:
            json.dump({"at": now, "size": 500000}, fh)
        os.utime(os.path.join(ctx, "a.json"), (now - 30, now - 30))
        check("held while the directory stands", claude_usage._latest_window_size(), 200000)
        put("b", 1000000, 0)
        check("a newer file, the newer size", claude_usage._latest_window_size(), 1000000)
        # A second write before the clock has ticked: the directory's mtime is
        # the one it had, which is what Windows gave on the CI (2.10.0).
        moved = os.stat(ctx).st_mtime_ns
        put("b", 1200000, -1)
        os.utime(ctx, ns=(moved, moved))
        check("two writes in one tick of the clock, the second seen too",
              claude_usage._latest_window_size(), 1200000)
        os.remove(os.path.join(ctx, "b.json"))
        check("and back when it goes", claude_usage._latest_window_size(), 500000)
        # As Claude Code 2.1.358 gives them on a model of a million tokens: its
        # percentage is of the 400k it compacts at, and the bar says the same.
        said = ((120000, 30), (121500, 30), (187000, 47), (260000, 65), (450000, 100))
        read = []
        for n, (tokens, percent) in enumerate(said):
            with open(os.path.join(ctx, "c%d.json" % n), "w") as fh:
                json.dump({"at": now, "size": 1000000, "tokens": tokens, "pct": percent}, fh)
            read.append(frame.context_share(tokens, claude_usage._window_size("c%d" % n)))
        check("the bar is the percentage Claude Code gives", read,
              [float(percent) for _, percent in said])
        odd = []
        for n, fields in enumerate(({"tokens": 0, "pct": None}, {"pct": 54}, {"tokens": 900, "pct": 0},
                                    {"tokens": "9", "pct": 5}, {"tokens": 9, "pct": True})):
            with open(os.path.join(ctx, "d%d.json" % n), "w") as fh:
                json.dump(dict(fields, at=now, size=200000), fh)
            odd.append(claude_usage._window_size("d%d" % n))
        check("no percentage to go by: the model's window", odd, [200000] * 5)
    finally:
        claude_usage.CONTEXT_DIR = saved
        claude_usage._LATEST_SIZE = None
        shutil.rmtree(ctx, ignore_errors=True)


def same_tick_checks():
    """A file written twice in one tick of the file system's clock: the same
    mtime and the same size, in place, and still the second is what is read
    (2.10.0). One long settled is not read again."""
    note("-- two writes in one tick: the second is read --")
    path = os.path.join(STATE, "tick.json")

    def write(text, mtime):
        with open(path, "w") as fh:
            fh.write(text)
        os.utime(path, ns=(mtime, mtime))

    fresh, old = time.time_ns(), time.time_ns() - 10 ** 11
    for what, mtime, want in (("just written", fresh, ["busy", "idle"]),
                              ("settled, the answer held", old, ["busy", "busy"])):
        claude_usage._JSON_CACHE.clear()
        read = []
        for word in ("busy", "idle"):
            write(json.dumps({"status": word}), mtime)
            read.append(claude_usage._json_by_stat(path)["status"])
        check("a session's file, " + what, read, want)
    os.remove(path)
    read = []
    for value in (4, 0):
        write_conf("opacity = %d\n" % value)
        os.utime(CONF, ns=(fresh, fresh))
        frame.reset_frame_caches()
        read.append(frame.btop_option("opacity"))
    check("box.conf saved twice", read, ["4", "0"])
    os.remove(CONF)
    frame.reset_frame_caches()


def markup_checks():
    """Blank cells join the run they fall in (render.INKLESS): what Pango
    pays for is a bold run beside a regular one, and a blank draws nothing
    in either. The text itself must come out exactly as the cells say."""
    note("-- markup: blanks join the run beside them --")
    box, fg = render.BOX_COLOR, "#123456"
    html = render._grid_row_html
    check("border, blank, border: one bold run",
          html([("│", box, True), (" ", None, False), ("│", box, True)]),
          render.styled("│ │", box, True))
    check("empty braille between borders: one bold run",
          html([("│", box, True), ("⠀", fg, False), ("⠀", fg, False),
                ("│", box, True)]),
          render.styled("│⠀⠀│", box, True))
    check("leading blanks take the first drawn cell's style",
          html([(" ", None, False), (" ", None, False), ("x", fg, False)]),
          render.styled("  x", fg, False))
    check("trailing blanks stay in the last run",
          html([("x", fg, False), (" ", None, False)]), render.styled("x ", fg, False))
    check("a cell that draws keeps its own style",
          html([("│", box, True), ("⣿", fg, False), ("│", box, True)]),
          render.styled("│", box, True) + render.styled("⣿", fg, False)
          + render.styled("│", box, True))
    check("a blank row is blanks", html([(" ", None, False)] * 3), " " * 3)
    rows = render.graph_box(12, 6, "cpu", [0, 50, 100, 7], render.CPU_GRAD, floor=True)
    grid = [[(" ", None, False)] * 14 for _ in rows]
    for y, row in enumerate(rows):
        render.put_row(grid, y, 1, row)
    texts = [Pango.parse_markup(html(row), -1, "\0")[2] for row in grid]
    check("a square's text is its cells, to the character", texts,
          ["".join(ch for ch, _, _ in row).replace(" ", " ") for row in grid])


def rtk_checks():
    """What rtk has saved (frame.read_rtk_gain), on a history.db of its own:
    `rtk gain`'s sums, the outputs past the agent's cap left out as it
    leaves them out, queried again when a row lands, and nothing at all
    without rtk."""
    import sqlite3
    note("-- rtk: the gain as rtk gain counts it --")
    where = tempfile.mkdtemp(prefix="batmonitor-rtk-")
    path = os.path.join(where, "history.db")
    saved = (os.environ.get("RTK_DB_PATH"), frame._RTK_GAIN)
    os.environ["RTK_DB_PATH"] = path
    frame._RTK_GAIN = (None, None)
    try:
        check("no rtk, no figure", frame.read_rtk_gain(), None)
        check("and no text", frame.rtk_text(frame.read_rtk_gain()), None)
        db = sqlite3.connect(path)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE commands (input_tokens INTEGER, saved_tokens INTEGER)")
        db.commit()
        check("no command yet, no figure", frame.read_rtk_gain(), None)
        db.executemany("INSERT INTO commands VALUES (?, ?)",
                       [(146, 113), (534, 16), (29726, 28285)])
        db.commit()
        check("the oversized output left out", frame.read_rtk_gain(), (129, 680))
        check("said for a human", frame.rtk_text(frame.read_rtk_gain()),
              "rtk saved 129 tokens (19.0%)")
        db.execute("INSERT INTO commands VALUES (?, ?)", (60000 // 8, 7000))
        db.commit()
        check("a row at the cap counts, read when it lands",
              frame.rtk_text(frame.read_rtk_gain()), "rtk saved 7.1k tokens (87.2%)")
        db.close()
        rows, cols, _ = box.build_boxes(0, None, None, None, None, None, [], None,
                                        None, rtk=frame.read_rtk_gain())
        text = Pango.parse_markup(rows[-2], -1, "\0")[2].replace("\u00a0", " ")
        check("in the claude box's bottom border, after the model, with its margins",
              "╰─── claude ─ rtk saved 7.1k tokens (87.2%) ───" in text, True)
        # rtk gain floors each command's saving at zero (2026-10-26: seven
        # such rows on this machine, the box 27 tokens under rtk's figure).
        db = sqlite3.connect(path)
        db.execute("INSERT INTO commands VALUES (?, ?)", (40, -27))
        db.commit()
        db.close()
        check("a command rtk made longer saves nothing, and takes nothing off",
              frame.read_rtk_gain(), (7129, 8220))
        # Summed by slices of rowids since 2.8.1, and only where the table
        # moved: every answer below must be the whole table's sums.
        note("-- rtk: summed again only where the table moved --")
        frame.RTK_CHUNK = 2
        frame._RTK_SLICES = None             # slices of the old size, gone
        db = sqlite3.connect(path)

        def whole():
            n, through, kept = db.execute(frame._RTK_SUMS,
                                          (frame.RTK_OVERSIZED,)).fetchone()
            return (kept, through) if n else None

        def write(sql, rows=()):
            db.executemany(sql, rows) if rows else db.execute(sql)
            db.commit()

        write("INSERT INTO commands VALUES (?, ?)", [(100 + i, i) for i in range(9)])
        check("nine commands more, across slices", frame.read_rtk_gain(), whole())
        check("held by slice", len(frame._RTK_SLICES[4]) > 1, True)
        write("DELETE FROM commands WHERE rowid < 6")
        check("rtk's sweep of the oldest, through a slice", frame.read_rtk_gain(), whole())
        check("the slices under it dropped", min(frame._RTK_SLICES[4]) >= 6 // 2, True)
        write("INSERT INTO commands VALUES (?, ?)", [(7000, 5000)])
        check("one more after the sweep", frame.read_rtk_gain(), whole())
        write("DELETE FROM commands")
        check("the table emptied: no figure", frame.read_rtk_gain(), None)
        write("INSERT INTO commands VALUES (?, ?)", [(10, 4), (20, 6)])
        check("filled again from nothing", frame.read_rtk_gain(), (10, 30))
        db.close()
    finally:
        frame.RTK_CHUNK = 1024
        frame._RTK_SLICES = None
        if saved[0] is None:
            os.environ.pop("RTK_DB_PATH", None)
        else:
            os.environ["RTK_DB_PATH"] = saved[0]
        frame._RTK_GAIN = saved[1]
        shutil.rmtree(where, ignore_errors=True)


def running_shell_checks():
    """The rows of shells really running, found as the window finds them."""
    import subprocess
    age, claude_usage.SHELL_MIN_AGE = claude_usage.SHELL_MIN_AGE, 0.0
    build = os.path.join(STATE, "build.sh")
    with open(build, "w") as fh:
        fh.write("#!/bin/bash\nsleep 3\ntrue\n")
    os.chmod(build, 0o755)
    quoted = [(what, "eval '%s'" % command, want) for what, command, want in (
            ("the program the shell runs", "cd /tmp && sleep 3; true", "sleep 3"),
            ("through a wrapper", "timeout 9 sleep 3; true", "sleep 3"),
            ("through a subshell", "(sleep 3; true) | cat", "sleep 3"),
            ("through a shell given its code", 'timeout 9 bash -c "x=1; sleep 3; true"',
             "sleep 3"),
            ("and that code when it runs nothing", 'bash -c "cd /tmp; read -t 3 x < <(:); '
             'while :; do :; done"', "read -t 3 x < <(:); while :; do :; done"))]
    # A command of one word reaches the shell without quotes (2.9.9).
    for what, script, want in quoted + [
            ("a command of one word, unquoted", "true && eval %s < /dev/null "
             "&& pwd -P >| /dev/null" % build, "build.sh")]:
        shell = subprocess.Popen(["bash", "-c", script], start_new_session=True)
        try:
            got = None
            for _ in range(40):                  # until the child is up
                # As the window asks, from the session's process down: called
                # on a command line written out here, the label passed while
                # every subshell read "bash -c …" on screen (2.9.8).
                got = next((row["command"] for row in claude_usage._shells(
                    os.getpid(), time.time()) if row["pid"] == shell.pid), None)
                if got == want:
                    break
                time.sleep(0.05)
            check(what, got, want)
        finally:
            # The whole tree, not the process group: timeout puts itself in
            # a group of its own, and its sleep outlived the group's kill,
            # holding check.sh's output open for three seconds more.
            tree, todo = [], [shell.pid]
            while todo:
                pid = todo.pop()
                tree.append(pid)
                todo.extend(claude_usage._children(pid))
            for pid in tree:
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass
            shell.wait()
    # Beside them, what a session also starts through a shell: no row.
    others = [subprocess.Popen(argv, env=dict(os.environ, HOOK="sleep 2"))
              for argv in (["bash", "-c", '\\eval "\\builtin unset -v X; ${HOOK?}"; true'],
                           ["sh", "-c", "sleep 2; echo eval && pwd -P"])]
    time.sleep(0.3)
    rows = claude_usage._shells(os.getpid(), time.time())
    check("a hook and a server are no shells of the Bash tool",
          [row["command"] for row in rows], [])
    for other in others:
        other.kill()
        other.wait()
    claude_usage.SHELL_MIN_AGE = age


def shell_label_checks():
    """A shell row is named by the program its shell is running, and by its
    command's text without the set-up when it runs none (2.8.1): until then
    "cd <project> &&" opened nearly every one. And a session's name is cut
    with an ellipsis, as the rows under it are."""
    note("-- shell rows: named by what is running --")
    label = claude_usage._program_label
    check("a script by its name", label(["bash", "tests/lancer.sh"]), "lancer.sh")
    check("python's flags passed over", label(["python3", "-I", "a/b.py", "-q"]), "b.py -q")
    check("a module by its name", label(["python3.12", "-m", "pytest", "-x"]), "pytest -x")
    check("code on stdin says so", label(["python3", "-"]), "python3 -")
    check("a program by its name", label(["/usr/bin/make", "-j8"]), "make -j8")
    text = claude_usage._script_label
    check("cd and an assignment left off",
          text('cd "/var/a b" && S=/tmp/x; npm test'), "npm test")
    check("an absolute path to its name",
          text("cd /x && /home/linuxbrew/.linuxbrew/bin/rtk git status"), "rtk git status")
    check("nothing but set-up stays as written", text("cd /only"), "cd /only")
    check("a line continuation is no character",
          claude_usage._shell_command(["bash", "-c", "eval 'S=\\\n/x && ls'"]),
          "S=/x && ls")
    if LINUX:
        running_shell_checks()
    check("code given to a shell, and what is not",
          [claude_usage._inline_code(argv) for argv in (
              ["bash", "-c", "ls"], ["/bin/sh", "-ec", "ls"], ["bash", "-eo", "pipefail", "-c", "ls"],
              ["bash", "--norc", "-c", "ls"], ["bash", "run.sh", "-c", "x"], ["bash", "-c"],
              ["python3", "-c", "x"], ["bash"])],
          ["ls", "ls", "ls", "ls", None, None, None, None])
    rows = frame.extra_stats({"quota": {}, "block_start": None, "series": [],
                              "burn": 0.0, "sessions": [
        {"cwd": "/a/my-weather-station", "name": "", "status": "idle",
         "context": 0, "window": 0},
        {"cwd": "/a/twelve-chars", "name": "", "status": "idle",
         "context": 0, "window": 0}]})
    check("a long project cut with an ellipsis, a short one whole",
          [r["label"] for r in rows], ["my-weather-…", "twelve-chars"])


def toggle_checks():
    """The "open with claude" tick (2.9.0): drawn at the right-hand end of
    the bottom border, in the clock's column, in all three views - the graph
    view only where the window already has the room - and read by
    batmonitor-open, which opens nothing with it off unless asked by hand."""
    import re as regex
    note("-- the open-with-claude tick: where it is drawn --")

    def plain(row):
        return Pango.parse_markup(row, -1, "\0")[2].replace("\u00a0", " ")

    saved = (box.OPEN_WITH_CLAUDE, box.TICK_MARKS)
    # A machine of our own: how long its line is decides whether the graph view
    # has room for the tick, and a virtual machine has no gpu to put on it
    # (the first CI run, 2.9.9).
    readings = (frame.read_cpu_info, frame.read_gpu_info)
    frame.read_cpu_info = lambda: {"temp": 40.0, "freq": 2900.0, "freq_max": 5200.0,
                                   "uptime": None}
    frame.read_gpu_info = lambda: {"busy": 4, "temps": {"edge": (56.0, 100.0)},
                                   "vram_used": 1 << 30, "vram_total": 8 << 30}
    box._READINGS.clear()
    try:
        box.OPEN_WITH_CLAUDE = None
        rows, _, _ = box.build(0, "boxes")
        check("no word from the window, no tick", "open with" in plain(rows[-1]), False)
        box.TICK_MARKS = ("☑", "☐")
        for view in ("boxes", "system"):
            box.OPEN_WITH_CLAUDE = True
            rows, cols, _ = box.build(0, view)
            top, foot = plain(rows[0]), plain(rows[-1])
            check("%s: ticked, at the bottom border's right-hand end" % view,
                  foot.endswith("─ ☑ open with claude ───╯"), True)
            clock = regex.search(r"\d\d:\d\d:\d\d", top)
            check("%s: ending in the clock's column" % view,
                  clock and foot.index("claude ─") + len("claude") == clock.end(), True)
            check("%s: as wide as the frame" % view, len(foot), cols)
            box.OPEN_WITH_CLAUDE = False
            rows, _, _ = box.build(0, view)
            check("%s: unticked" % view, "─ ☐ open with claude ───╯" in plain(rows[-1]), True)
        box.OPEN_WITH_CLAUDE = True
        rows, cols, _ = box.build(0, "graph")
        foot = plain(rows[-1])
        check("graph at its own width: the machine line, no tick",
              ("open with" in foot, foot.startswith("╰──── cpu")), (False, True))
        frame.read_gpu_info = lambda: None
        box._READINGS.clear()
        rows, cols, _ = box.build(0, "graph")
        check("a machine with no gpu: a shorter line, and room for the tick",
              ("open with" in plain(rows[-1]), "gpu" in plain(rows[-1])), (True, False))
        frame.read_gpu_info = lambda: {"busy": 4, "temps": {}, "vram_used": 1 << 30,
                                       "vram_total": 8 << 30}
        box._READINGS.clear()
        rows, cols, _ = box.build(150, "graph")
        foot = plain(rows[-1])
        check("graph with room: the machine line, then the tick",
              (foot.startswith("╰──── cpu"), foot.endswith("─ ☑ open with claude ───╯"),
               len(foot)), (True, True, 150))
    finally:
        box.OPEN_WITH_CLAUDE, box.TICK_MARKS = saved
        frame.read_cpu_info, frame.read_gpu_info = readings
        box._READINGS.clear()

    if LINUX:
        hook_checks()


def hook_checks():
    """What batmonitor-open, the SessionStart hook, makes of the tick and of
    what Claude Code tells it."""
    note("-- the open-with-claude tick: what the hook makes of it --")
    source = open(os.path.join(ROOT, "src", "bin", "batmonitor-open"),
                  encoding="utf-8").read().rstrip()
    assert source.endswith("main()"), "batmonitor-open no longer ends in main()"
    opener = {"__name__": "batmonitor_open_under_test",
              "__file__": os.path.join(ROOT, "src", "bin", "batmonitor-open")}
    exec(compile(source[:-len("main()")], "batmonitor-open", "exec"), opener)
    where = tempfile.mkdtemp(prefix="batmonitor-open-")
    opener["WINDOW_STATE"] = os.path.join(where, "window.json")
    asked = []
    opener["konsole_pid"] = lambda: asked.append("konsole") or 0
    real_source = opener["hook_source"]
    said = {"source": "startup"}
    # The bench's own stdin is whatever check.sh was run with: never read here.
    opener["hook_source"] = lambda: said["source"]
    saved_env = {k: os.environ.get(k) for k in ("KONSOLE_DBUS_SERVICE", "KONSOLE_DBUS_SESSION")}
    saved_argv = sys.argv
    try:
        check("no window.json: opens, as it always did", opener["opens_with_claude"](), True)
        for text, want in (('{"cell": 14}', True), ('{"open_with_claude": false}', False),
                           ('{"open_with_claude": true}', True), ("{ not json", True)):
            with open(opener["WINDOW_STATE"], "w") as fh:
                fh.write(text)
            check("window.json %s" % text, opener["opens_with_claude"](), want)
        os.environ["KONSOLE_DBUS_SERVICE"] = ":1.1"
        os.environ["KONSOLE_DBUS_SESSION"] = "/Sessions/1"
        for args, tick, want in ((["batmonitor-open"], "false", []),
                                 (["batmonitor-open"], "true", ["konsole"]),
                                 (["batmonitor-open", "--always"], "false", ["konsole"])):
            with open(opener["WINDOW_STATE"], "w") as fh:
                fh.write('{"open_with_claude": %s}' % tick)
            del asked[:]
            sys.argv = args
            opener["main"]()
            check("hook %s with the tick %s: looks for its konsole" % (args[1:] or "", tick),
                  asked, want)

        # 2.9.2: a /clear or a compaction inside a running claude opens nothing.
        note("-- the hook: only a claude that starts opens the window --")
        with open(opener["WINDOW_STATE"], "w") as fh:
            fh.write('{"open_with_claude": true}')
        for args, source, want in ((["batmonitor-open"], "compact", []),
                                   (["batmonitor-open"], "clear", []),
                                   (["batmonitor-open"], "startup", ["konsole"]),
                                   (["batmonitor-open"], "resume", ["konsole"]),
                                   (["batmonitor-open"], "fork", ["konsole"]),
                                   (["batmonitor-open"], "", ["konsole"]),
                                   (["batmonitor-open", "--always"], "compact", ["konsole"])):
            said["source"] = source
            del asked[:]
            sys.argv = args
            opener["main"]()
            check("hook %ssource %r: looks for its konsole" % (
                " ".join(args[1:]) + " " if args[1:] else "", source), asked, want)
        del asked[:]
        said["source"] = "compact"
        sys.argv = ["batmonitor-open", "--free"]
        reads = []
        opener["hook_source"] = lambda: reads.append(1) or "compact"
        opener["live_claims"] = lambda: 1            # one up: nothing opened
        opener["main"]()
        check("--free reads no hook input", reads, [])

        def through(text, wait=0.5):
            r, w = os.pipe()
            if text is not None:
                os.write(w, text.encode())
                os.close(w)
            began = time.monotonic()
            try:
                return real_source(r, wait), time.monotonic() - began
            finally:
                os.close(r)
                if text is None:
                    os.close(w)
        for text, want in (('{"hook_event_name": "SessionStart", "source": "compact"}', "compact"),
                           ('{"source": "startup", "model": "x"}', "startup"),
                           ("{ not json", ""), ('["source"]', ""), ('{"source": 5}', ""), ("", "")):
            check("the hook's stdin %r" % text, through(text)[0], want)
        got, took = through(None, 0.3)
        check("a pipe that says nothing: none, within the wait", (got, took < 1.0), ("", True))
        with open(os.devnull, "rb") as null:
            check("/dev/null: none", real_source(null.fileno()), "")
        import pty
        master, slave = pty.openpty()
        try:
            began = time.monotonic()
            check("a terminal: none, nothing read",
                  (real_source(slave, 5.0), time.monotonic() - began < 1.0), ("", True))
        finally:
            os.close(master)
            os.close(slave)
    finally:
        sys.argv = saved_argv
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(where, ignore_errors=True)


def cost_of(usage, model, speed=""):
    return claude_usage._reading(usage, model, speed)[1]


# A reply that consulted the advisor, as Claude Code 2.1.330 logs it (read
# off a transcript of this machine, 2026-11-11): the turn before the advice
# and the turn after, summed at the top level, and the advisor's own call,
# which the top level leaves out.
ADVISED = {
    "input_tokens": 4, "output_tokens": 1673, "cache_read_input_tokens": 95804,
    "cache_creation_input_tokens": 1900,
    "cache_creation": {"ephemeral_5m_input_tokens": 1486, "ephemeral_1h_input_tokens": 414},
    "iterations": [
        {"input_tokens": 2, "output_tokens": 670, "cache_read_input_tokens": 47695,
         "cache_creation_input_tokens": 414, "type": "message",
         "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 414}},
        {"input_tokens": 48423, "output_tokens": 2402, "cache_read_input_tokens": 0,
         "cache_creation_input_tokens": 0, "type": "advisor_message",
         "model": "claude-opus-5-5"},
        {"input_tokens": 2, "output_tokens": 1003, "cache_read_input_tokens": 48109,
         "cache_creation_input_tokens": 1486, "type": "message",
         "cache_creation": {"ephemeral_5m_input_tokens": 1486, "ephemeral_1h_input_tokens": 0}}]}


def price_checks():
    """A reply priced as Claude Code prices it (2.9.2, its 2.1.330 catalog
    and cost function): one-hour cache writes at twice the input, the rates
    the old table had wrong or lacked, the advisor's call counted and costed,
    and the context taken off the reply's last turn."""
    note("-- prices: as Claude Code works a reply's cost out --")
    write = {"cache_creation_input_tokens": 1000000}
    check("a write with no TTL said: the five-minute rate",
          cost_of(write, "claude-opus-5-5"), 5000000)
    check("a write at the one-hour TTL: twice the input rate",
          cost_of(dict(write, cache_creation={"ephemeral_1h_input_tokens": 1000000}),
                  "claude-opus-5-5"), 8000000)
    check("split between the two TTLs",
          cost_of(dict(write, cache_creation={"ephemeral_1h_input_tokens": 250000,
                                              "ephemeral_5m_input_tokens": 750000}),
                  "claude-opus-5-5"), 2000000 + 3750000)
    check("never more one-hour writes than writes",
          cost_of({"cache_creation_input_tokens": 1000,
                   "cache_creation": {"ephemeral_1h_input_tokens": 5000}}, "claude-opus-5-5"),
          8000)
    read = {"cache_read_input_tokens": 1000000}
    for model, speed, want in (("claude-sonnet-5-5", "", 100000),
                               ("claude-sonnet-5", "", 200000),
                               ("claude-mythos-5-1", "", 250000),
                               ("claude-opus-5-5", "fast", 400000),
                               ("claude-opus-5-6", "", 200000),
                               ("claude-opus-5-6", "fast", 400000),
                               ("claude-sonnet-5-6", "", 100000),
                               ("claude-fable-5-2", "", 200000)):
        check("cache read, %s%s" % (model, " fast" if speed else ""),
              cost_of(read, model, speed), want)
    one = {"input_tokens": 1000000}
    for model, speed, want in (("claude-fable-5-2", "", 8000000),
                               ("claude-fable-5-2", "fast", 16000000),
                               ("claude-opus-4-8", "fast", 10000000),
                               ("claude-opus-5-6", "", 4000000),
                               ("claude-opus-5-6", "fast", 8000000),
                               ("claude-sonnet-5-6", "", 2000000),
                               ("claude-sonnet-4-5-20250929", "", 3000000),
                               ("claude-sonnet-4-20250514", "", 3000000),
                               ("claude-opus-4-20250514", "", 15000000),
                               ("a-model-nobody-priced", "", 5000000)):
        check("input, %s%s" % (model, " fast" if speed else ""), cost_of(one, model, speed), want)
    check("haiku 5.5 up to 100K of prompt", cost_of({"input_tokens": 100000},
                                                    "claude-haiku-5-5"), 10000)
    check("and past it, its long-prompt rate", cost_of({"input_tokens": 200000},
                                                       "claude-haiku-5-5"), 100000)
    check("US-only inference, a tenth more",
          cost_of(dict(one, inference_geo="us"), "claude-opus-5-5"), 4400000)
    check("a web search, a cent",
          cost_of({"server_tool_use": {"web_search_requests": 2}}, "claude-opus-5-5"), 20000)
    counts, cost, context = claude_usage._reading(ADVISED, "claude-opus-5-5", "")
    check("advised: the advisor's tokens counted", counts, [4 + 48423, 1673 + 2402, 95804, 1900])
    check("advised: costed at its model's rates",
          cost, round(4 * 4 + 1673 * 20 + 95804 * 0.2 + 1486 * 5 + 414 * 8
                      + 48423 * 4 + 2402 * 20))
    check("advised: the context the last turn ended on", context, 2 + 48109 + 1486)
    odd = dict(ADVISED, iterations=["junk", None, {"type": "message", "input_tokens": "2"}])
    check("iterations of another shape: the top level, as before",
          claude_usage._reading(odd, "claude-opus-5-5", "")[2], 4 + 95804 + 1900)
    check("an advisor iteration of another shape costs nothing and counts nothing",
          claude_usage._reading(dict(ADVISED, iterations=[
              {"type": "advisor_message", "input_tokens": "lots", "model": 5}]),
              "claude-opus-5-5", "")[0], [4, 1673, 95804, 1900])

    # Through the scan and the agent rows, on transcripts of their own.
    claude = tempfile.mkdtemp(prefix="batmonitor-claude-")
    saved = (claude_usage.CLAUDE_DIR, dict(claude_usage._AGENT_READS))
    try:
        claude_usage.CLAUDE_DIR = claude
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        claude_usage._DORMANT.clear()
        project = os.path.join(claude, "projects", "-bench")
        os.makedirs(os.path.join(project, "s1", "subagents"))
        line = {"type": "assistant", "sessionId": "s1",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                "message": {"id": "m1", "model": "claude-opus-5-5", "stop_reason": None,
                            "usage": ADVISED}}
        with open(os.path.join(project, "s1.jsonl"), "w") as fh:
            fh.write(json.dumps(line) + "\n")
        state = {"buckets": {}, "files": {}}
        claude_usage._scan(state, time.time())
        slot = list(state["buckets"].values())[0]
        check("scanned: the advisor's input in the bucket", slot[claude_usage.IN], 48427)
        check("scanned: the session's context, the last turn's",
              state["sessions"]["s1"][2], 2 + 48109 + 1486)
        agent = os.path.join(project, "s1", "subagents", "agent-a.jsonl")
        with open(agent, "w") as fh:
            fh.write(json.dumps(line) + "\n")
        claude_usage._AGENT_READS.clear()
        check("an agent's context, the last turn's too",
              claude_usage._agent_reading(agent, os.path.getsize(agent))["context"],
              2 + 48109 + 1486)
    finally:
        claude_usage.CLAUDE_DIR = saved[0]
        claude_usage._AGENT_READS.clear()
        claude_usage._AGENT_READS.update(saved[1])
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        claude_usage._DORMANT.clear()
        shutil.rmtree(claude, ignore_errors=True)


def disk_checks():
    """The disks are stat'ed on threads of their own, one a disk (2.9.3,
    box._disk_rows): what answers within DISK_WAIT is drawn at once, a disk
    that does not keeps its last figures while the others go on, and no
    second thread is started for it while the first is still waiting."""
    import threading
    note("-- disks: a disk that does not answer holds no frame up --")
    fast, usb = ("/dev/nvme0n1p2", "/sysroot"), ("/dev/sda1", "/run/media/usb")
    mounts = [fast, usb]
    gate = threading.Event()
    stuck = set()
    calls = []

    def row(device, mount):
        calls.append(mount)
        if (device, mount) in stuck:
            gate.wait(10)
        if mount == "/boom":
            raise ValueError("bench: the stat failed")
        return {"label": device[5:], "mount": mount, "free": len(calls),
                "total": 100, "used": 1}

    def labels(rows):
        return [(r["label"], r["free"]) for r in rows]

    saved = (frame.disk_mounts, frame.disk_row)
    try:
        frame.disk_mounts = lambda value=None: list(mounts)
        frame.disk_row = row
        box._DISK_JOBS.clear(), box._DISK_LAST.clear(), box._DISK_SLOW.clear()
        check("both answer: both drawn, by mount",
              labels(box._disk_rows()), [("sda1", 2), ("nvme0n1p2", 1)])
        stuck.add(usb)
        began = time.monotonic()
        rows = box._disk_rows()
        check("the usb disk does not answer: its last figures, the other fresh, "
              "within the wait", (labels(rows), time.monotonic() - began < 1.0),
              ([("sda1", 2), ("nvme0n1p2", 3)], True))
        began = time.monotonic()
        rows = box._disk_rows()
        check("asked again: no second thread for it, nothing waited for",
              (calls.count("/run/media/usb"), time.monotonic() - began < 0.5), (2, True))
        check("said once in the log", box._DISK_SLOW, {usb})
        stuck.discard(usb)
        gate.set()
        box._DISK_JOBS[usb][0].join(5)
        rows = box._disk_rows()
        check("its late answer taken, then read afresh",
              (labels(rows)[0][0], calls.count("/run/media/usb"), box._DISK_SLOW),
              ("sda1", 3, set()))
        gate.clear()
        new = ("/dev/sdb1", "/run/media/new")
        mounts.append(new)
        stuck.add(new)
        check("a disk that never answered: no row for it, the others drawn",
              sorted(r["label"] for r in box._disk_rows()), ["nvme0n1p2", "sda1"])
        mounts.remove(new)
        mounts.remove(usb)
        check("a disk unmounted: its row gone",
              [r["label"] for r in box._disk_rows()], ["nvme0n1p2"])
        mounts.append(("/dev/sdc1", "/boom"))
        check("a stat that fails: said by _safely",
              box._safely("disks (bench)", box._disk_rows, ["held"]), ["held"])
        mounts.pop()
        check("read_disks: every row in one go, the same way",
              [r["label"] for r in frame.read_disks()], ["nvme0n1p2"])
        stuck.add(fast)
        box._DISK_LAST.clear()
        box._READINGS.pop("disks", None)
        began = time.monotonic()
        box.build(0, "boxes")
        check("a frame drawn while every disk hangs", time.monotonic() - began < 2.0, True)
    finally:
        gate.set()
        frame.disk_mounts, frame.disk_row = saved
        for thread, _ in list(box._DISK_JOBS.values()):
            thread.join(5)
        box._DISK_JOBS.clear(), box._DISK_LAST.clear(), box._DISK_SLOW.clear()
        box._READINGS.pop("disks", None)


def mount_checks():
    """Mount points as the kernel writes them: a space, a tab, a newline and
    a backslash as octal, every other byte as it is (2.9.8)."""
    note("-- disks: a mount point's name, whatever is in it --")
    table = os.path.join(CONFIG, "mounts")
    names = (b"two\\040words", b"a\\011tab", b"a\\012line", b"back\\134slash",
             b"back\\134040", "Disque\u00a0dur".encode(), b"latin-\xe9")
    with open(table, "wb") as fh:
        fh.write(b"proc /proc proc rw 0 0\n/dev/loop0 /snap squashfs ro 0 0\n")
        for n, name in enumerate(names):
            fh.write(b"/dev/sdx%d /media/%s ext4 rw 0 0\n" % (n, name))
    try:
        frame.open = lambda path, *args, **more: open(table, *args, **more)
        got = [os.fsencode(mount)[7:] for _, mount in frame.disk_mounts("")]
    finally:
        del frame.open
    check("each read as it is on disk", got,
          [b"two words", b"a\ttab", b"a\nline", b"back\\slash", b"back\\040",
           "Disque\u00a0dur".encode(), b"latin-\xe9"])


def burn_checks():
    """What every session has spent in the block (2026-10-26): its tokens in
    thousands on the Burn row and after "burn" in the square's border, with
    their cost at API prices beside them there - and that cost at the 5.5
    models' own rates, which the price table did not have."""
    note("-- burn: the block's tokens in thousands, and its cost --")
    check("tokens in thousands", frame.kilo_tokens(1250600), "1251k")
    check("a tenth under ten thousand", frame.kilo_tokens(3210), "3.2k")
    # A five-hour block's worth: no TTL said for its writes, so all of them at
    # the five-minute rate.
    check("opus 5.5 at its own rates, cache read flat at $0.20",
          cost_of({"input_tokens": 1200, "output_tokens": 249400,
                   "cache_read_input_tokens": 40000000,
                   "cache_creation_input_tokens": 1000000}, "claude-opus-5-5"),
          17992800)
    check("and fast mode at twice them",
          cost_of({"input_tokens": 1000, "output_tokens": 1000}, "claude-opus-5-5", "fast"),
          48000)
    now = time.time()
    usage = {"model_short": "opus-5-5", "effort": "xhigh", "speed": "",
             "quota": {}, "block_start": now - 600, "block_elapsed": 600.0,
             "block_left": 17400.0, "burn": 129000.0, "series": [64000.0, 129000.0],
             "sessions": [], "tokens": 1250600, "cost": 17.9928}
    check("the Burn row says the block's tokens, not the rate",
          [r["right"] for r in frame.extra_stats(usage) if r["label"] == "Burn"],
          ["1251k"])
    rows, _, _ = box.build_boxes(0, usage, None, None, None, None, [], None, None)
    text = "\n".join(Pango.parse_markup(r, -1, "\0")[2] for r in rows).replace(" ", " ")
    check("the burn square's border: tokens, then the money",
          "─ burn ─ 1251k ─ 17.99$ ─" in text, True)
    check("and the rate is no longer there", "/m" in text, False)


def shape_checks():
    """Files of a shape Claude Code does not write cost their own rows, and
    are said once in the log - not the whole claude box, five times a
    second (2026-10-25)."""
    note("-- files of another shape: their rows, not the box --")
    claude = tempfile.mkdtemp(prefix="batmonitor-claude-")
    saved = (claude_usage.CLAUDE_DIR, claude_usage._is_claude,
             claude_usage._sessions, frame.log, frame._FAULT)
    # A scan state of its own: collect() below writes one, and the bench
    # window's first frame, coming within REFRESH_SECONDS, would read it
    # back unscanned - no model, a shorter title, a window opened narrower
    # than its grid (found the same day).
    state = (claude_usage.STATE_PATH, claude_usage._CACHED_STATE)
    claude_usage.STATE_PATH = os.path.join(claude, "claude-usage.json")
    claude_usage._CACHED_STATE = None
    said = []
    try:
        check("the native binary is a claude",
              claude_usage._is_claude([b"/home/u/.local/bin/claude", b""]), True)
        check("so is its resolved version",
              claude_usage._is_claude([b"/home/u/.local/share/claude/versions/2.1.310"]),
              True)
        check("and the npm one",
              claude_usage._is_claude([b"node", b"/usr/lib/node_modules/@anthropic-ai/"
                                       b"claude-code/cli.js"]), True)
        check("a shell in a claude project is not",
              claude_usage._is_claude([b"bash", b"-c", b"cd ~/claude-tools"]), False)
        check("nor a path under ~/.claude",
              claude_usage._is_claude([b"python3", b"/home/u/.claude/hooks/x.py"]), False)

        claude_usage.CLAUDE_DIR = claude
        os.makedirs(os.path.join(claude, "sessions"))
        with open(os.path.join(claude, "sessions", "1.json"), "w") as fh:
            json.dump({"pid": os.getpid(), "startedAt": "yesterday", "status": 5,
                       "cwd": None, "sessionId": ["x"]}, fh)
        with open(os.path.join(claude, "sessions", "2.json"), "w") as fh:
            json.dump({"pid": "12"}, fh)
        claude_usage._is_claude = lambda argv: True
        claude_usage._TASKS.clear()
        sessions = claude_usage._sessions(time.time())
        check("a session file of odd fields still reads",
              [(s["started"], s["status"], s["cwd"], s["id"]) for s in sessions],
              [(0.0, "", "", "")])

        agent = os.path.join(claude, "agent.jsonl")
        with open(agent, "w") as fh:
            fh.write("\n".join(json.dumps(line) for line in (
                {"type": "assistant", "message": {"stop_reason": None, "usage": {
                    "input_tokens": "7", "cache_read_input_tokens": 100}}},
                {"type": "assistant", "message": "assistant"},
                ["assistant"])) + "\n")
        check("an agent transcript of odd lines still reads",
              claude_usage._agent_reading(agent, os.path.getsize(agent))["context"], 100)

        frame.log = said.append
        frame._FAULT = None

        def boom(now):
            raise TypeError("a session of another shape")
        claude_usage._sessions = boom
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        usage = claude_usage.collect()
        check("a fault in the sessions costs the session rows, not the box",
              (usage["sessions"], "another shape" in (claude_usage.LAST_ERROR or "")),
              ([], True))
        claude_usage.LAST_ERROR = None
        for _ in range(3):
            frame.claude_state()
        check("and is said once for three frames", len(said), 1)
        claude_usage._sessions = saved[2]
        frame.claude_state()
        check("then once more when it is gone", said[-1:], ["claude usage readable again"])
    finally:
        (claude_usage.CLAUDE_DIR, claude_usage._is_claude, claude_usage._sessions,
         frame.log, frame._FAULT) = saved
        claude_usage.STATE_PATH, claude_usage._CACHED_STATE = state
        claude_usage._TASKS.clear()
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        claude_usage.LAST_ERROR = None
        shutil.rmtree(claude, ignore_errors=True)


def lock_checks():
    """A refresher that cannot be started leaves no lock behind: the lock is
    its to clear, and standing it held every refresh off for two minutes."""
    note("-- quota: a failed start leaves no lock --")
    where = tempfile.mkdtemp(prefix="batmonitor-lock-")
    names = ("CLAUDE_DIR", "QUOTA_PATH", "QUOTA_LOCK")
    saved = [getattr(claude_usage, n) for n in names] + [os.posix_spawnp]
    try:
        claude_usage.CLAUDE_DIR = where
        claude_usage.QUOTA_PATH = os.path.join(where, "quota.json")
        claude_usage.QUOTA_LOCK = claude_usage.QUOTA_PATH + ".lock"
        with open(os.path.join(where, ".credentials.json"), "w") as fh:
            json.dump({"claudeAiOauth": {"accessToken": "bench",
                                         "expiresAt": (time.time() + 3600) * 1000}}, fh)

        def refused(*_args):
            raise OSError("no spawning on the bench")
        os.posix_spawnp = refused
        check("the start fails", REAL_REFRESH(), False)
        check("and the lock goes with it", os.path.exists(claude_usage.QUOTA_LOCK), False)
    finally:
        for n, v in zip(names, saved):
            setattr(claude_usage, n, v)
        os.posix_spawnp = saved[-1]
        shutil.rmtree(where, ignore_errors=True)


def expiry_checks():
    """A login that has run out asks for nothing, and says so once per token
    (2.9.5): it was the one reason not to ask that the log never gave."""
    note("-- quota: an expired login is said once --")
    where = tempfile.mkdtemp(prefix="batmonitor-expiry-")
    names = ("CLAUDE_DIR", "QUOTA_PATH", "QUOTA_LOCK", "log", "_EXPIRED_SAID")
    saved = [getattr(claude_usage, n) for n in names] + [os.posix_spawnp]
    said, spawned = [], []
    try:
        claude_usage.CLAUDE_DIR = where
        claude_usage.QUOTA_PATH = os.path.join(where, "quota.json")
        claude_usage.QUOTA_LOCK = claude_usage.QUOTA_PATH + ".lock"
        claude_usage.log = said.append
        claude_usage._EXPIRED_SAID = None
        os.posix_spawnp = lambda *a: spawned.append(a) or 4242

        def expiring(at):
            with open(os.path.join(where, ".credentials.json"), "w") as fh:
                json.dump({"claudeAiOauth": {"accessToken": "bench",
                                             "expiresAt": at * 1000}}, fh)
            claude_usage._JSON_CACHE.clear()
        expiring(time.time() - 60)
        asked = [REAL_REFRESH(), REAL_REFRESH(), REAL_REFRESH()]
        check("expired: nothing asked, three times", (asked, spawned), ([False] * 3, []))
        check("and said once", len(said), 1)
        check("in words", said[0].startswith("Claude login expired at ")
              and "wait for a Claude Code session" in said[0], True)
        expiring(time.time() - 30)
        REAL_REFRESH()
        check("another token run out: said again", len(said), 2)
        expiring(time.time() + 3600)
        check("renewed: a request goes out", REAL_REFRESH(), True)
        check("and nothing more is said", len(said), 2)
    finally:
        for n, v in zip(names, saved):
            setattr(claude_usage, n, v)
        os.posix_spawnp = saved[-1]
        claude_usage._CHILDREN.discard(4242)
        claude_usage._JSON_CACHE.clear()
        shutil.rmtree(where, ignore_errors=True)


def agent_meta_checks():
    """An agent's .meta.json says when it has stopped (2.9.1, read in the
    Claude Code 2.1.330 binary): finished, stoppedByUser, sweptByStop. Its
    transcript never says so for a stopped one, which kept the row up for
    AGENT_STALE_SECONDS."""
    note("-- agents: a stop is read off the meta file --")
    where = tempfile.mkdtemp(prefix="batmonitor-agents-")
    saved = (claude_usage.CLAUDE_DIR, dict(claude_usage._AGENT_READS))
    try:
        claude_usage.CLAUDE_DIR = where
        claude_usage._AGENT_READS.clear()
        folder = os.path.join(where, "projects", "p", "sid", "subagents")
        os.makedirs(folder)
        agent = os.path.join(folder, "agent-a.jsonl")
        meta = os.path.join(folder, "agent-a.meta.json")
        with open(agent, "w") as fh:            # a turn in progress
            fh.write(json.dumps({"type": "assistant", "message": {
                "stop_reason": None, "usage": {"input_tokens": 10,
                                               "cache_read_input_tokens": 90}}}) + "\n")

        def write_meta(doc, stamp):
            with open(meta, "w") as fh:
                json.dump(doc, fh)
            os.utime(meta, (stamp, stamp))

        def running():
            return [(a["type"], a["context"]) for a in
                    claude_usage._agents("sid", time.time())]
        base = time.time() - 30
        write_meta({"agentType": "Explore"}, base)
        check("no flag: running", running(), [("Explore", 100)])
        for flag in claude_usage._AGENT_DONE:
            write_meta({"agentType": "Explore", flag: True}, base + 1)
            check("%s: gone" % flag, running(), [])
            write_meta({"agentType": "Explore"}, base)
        write_meta({"agentType": "Explore", "stoppedByUser": False,
                    "revivedAt": 1, "finished": None}, base + 2)
        check("woken again (stoppedByUser false, no finished): running",
              running(), [("Explore", 100)])
        # The case the cache key is for: the transcript does not move, the
        # meta does - a reading held on the transcript alone stayed running.
        before = os.stat(agent)
        write_meta({"agentType": "Explore", "stoppedByUser": True}, base + 3)
        check("the transcript untouched", os.stat(agent).st_mtime_ns, before.st_mtime_ns)
        check("a stop written to the meta alone takes the row", running(), [])
        # Woken again after its last word (2.9.8): the message that wakes it
        # is a line of its own, and its next reply may be minutes away. One
        # that only finished has nothing after that word.
        said = {"type": "assistant", "message": {"stop_reason": "end_turn", "usage": {
            "input_tokens": 10, "cache_read_input_tokens": 90}}}
        stopped = [{"type": "user", "message": {"role": "user", "content": [{
            "type": kind, "text": text, "content": text}]}} for kind, text in (
                ("tool_result", "[Tool call not completed: your task was stopped."),
                ("text", "[Request interrupted by user for tool use]"))]
        for what, after, want in (
                ("finished, on a Claude Code that writes no flag: gone", [], []),
                ("woken by a message: running", [{"type": "user", "isMeta": True, "message": {
                    "role": "user", "content": "look again"}}, {"type": "api-request"}],
                 [("Explore", 100)]),
                ("a line that is no message: still gone", [{"type": "api-request"}], []),
                ("stopped by Claude in the middle of a tool call, which its meta file "
                 "does not say: gone", stopped, []),
                ("in the middle of a reply: gone", [{"type": "user", "message": {
                    "role": "user", "content": "[Request interrupted by user]"}}], []),
                ("and woken after that: running", stopped + [{"type": "user", "message": {
                    "role": "user", "content": "go on"}}], [("Explore", 100)])):
            with open(agent, "w") as fh:
                fh.writelines(json.dumps(line) + "\n" for line in [said] + after)
            write_meta({"agentType": "Explore"}, base + 4)
            check(what, running(), want)
        with open(agent, "w") as fh:
            fh.write(json.dumps(dict(said, message=dict(said["message"], stop_reason=None))) + "\n")
        write_meta(["not", "an", "object"], base + 4)
        check("a meta of another shape: running, as before", running(), [("agent", 100)])
    finally:
        claude_usage.CLAUDE_DIR = saved[0]
        claude_usage._AGENT_READS.clear()
        claude_usage._AGENT_READS.update(saved[1])
        shutil.rmtree(where, ignore_errors=True)


def task_cap_checks():
    """Four rows of agents and shells, all sessions together, and a session
    past them still says what it has (2.9.1): its lost rows went unsaid."""
    note("-- task rows: none lost unsaid past the cap --")

    def session(name, shells=0, agents=0):
        return {"cwd": "/a/" + name, "name": "", "status": "busy",
                "context": 0, "window": 0,
                "shells": [{"command": "job%d" % i, "load": 1.0} for i in range(shells)],
                "agents": [{"type": "Plan", "context": 0} for _ in range(agents)]}
    rows = frame.extra_stats({"quota": {}, "block_start": None, "series": [],
                              "burn": 0.0, "sessions": [
        session("a", shells=4), session("b", agents=2), session("c", shells=1),
        session("d")]})
    check("four of a, then one row each for b and c",
          [r["label"] for r in rows],
          ["a", "└ job0", "└ job1", "└ job2", "└ job3",
           "b", "└ +2", "c", "└ job0", "d"])
    rows = frame.extra_stats({"quota": {}, "block_start": None, "series": [],
                              "burn": 0.0, "sessions": [
        session("a", shells=6), session("b", shells=1)]})
    check("past four: three and +3, and b its one",
          [r["label"] for r in rows],
          ["a", "└ job0", "└ job1", "└ job2", "└ +3", "b", "└ job0"])


def window_at_checks():
    """A window with no reset is drawn "Reset", and is not near the wall
    either (2.9.1): the header said "extra" beside that bar."""
    note("-- a window with no reset: at nothing --")
    now = time.time()
    wall = {"used": 5.0, "limit": 10.0, "currency": "EUR", "enabled": True}
    for label, window, want in (
            ("no reset: no extra", {"percent": 95}, None),
            ("null reset: no extra", {"percent": 95, "resets_at": None}, None),
            ("a reset ahead: extra", {"percent": 95, "resets_at": now + 600},
             "extra 5.00/10.00€")):
        check(label, frame.credits_title({"quota": {"five_hour": window,
                                                    "credits": wall}}), want)
    rows = frame.extra_stats({"quota": {"five_hour": {"percent": 95}},
                              "block_start": None, "series": [], "burn": 0.0,
                              "sessions": []})
    check("and the bar beside it says Reset", [(r["pct"], r["right"]) for r in rows],
          [(0.0, "Reset")])


def backoff_log_checks():
    """The refusal's line says "doubling" only where the pause doubled
    (2.9.1): straight after an answer it is the ladder's first step."""
    note("-- quota: the refusal says first step or doubling --")
    where = tempfile.mkdtemp(prefix="batmonitor-backoff-")
    names = ("QUOTA_PATH", "QUOTA_LOCK", "fetch_quota", "log")
    saved = [getattr(claude_usage, n) for n in names]
    said = []
    try:
        claude_usage.QUOTA_PATH = os.path.join(where, "quota.json")
        claude_usage.QUOTA_LOCK = claude_usage.QUOTA_PATH + ".lock"
        claude_usage.log = said.append
        header = {"value": 0.0}

        def refused():
            raise claude_usage._QuotaUnavailable(header["value"], 429)
        claude_usage.fetch_quota = refused
        with open(claude_usage.QUOTA_PATH, "w") as fh:
            json.dump({"at": time.time(), "wait": 0, "retry_at": 0}, fh)
        claude_usage._JSON_CACHE.clear()
        claude_usage._refresh_main()
        claude_usage._JSON_CACHE.clear()
        claude_usage._refresh_main()
        header["value"] = None
        claude_usage._JSON_CACHE.clear()
        claude_usage._refresh_main()
        check("after an answer, a first step; then doubling, twice", said, [
            "quota refresh refused (_QuotaUnavailable 429): waiting 60s "
            "(Retry-After 0s is under the 30s floor, first step)",
            "quota refresh refused (_QuotaUnavailable 429): waiting 120s "
            "(Retry-After 0s is under the 30s floor, doubling)",
            "quota refresh refused (_QuotaUnavailable 429): waiting 240s "
            "(no Retry-After, doubling)"])
    finally:
        for n, v in zip(names, saved):
            setattr(claude_usage, n, v)
        claude_usage._JSON_CACHE.clear()
        shutil.rmtree(where, ignore_errors=True)


def clock_checks():
    """The clock set back while the window is open (2.9.6): what was stamped
    before it lies ahead of it, and the scan, the task rows and the published
    figures all waited for the clock to catch up - an hour of frozen box."""
    note("-- the clock set back an hour: nothing waits for it --")
    where = tempfile.mkdtemp(prefix="batmonitor-clock-")
    names = ("CLAUDE_DIR", "CLAUDE_JSON", "LIVE_PATH", "STATE_PATH", "QUOTA_PATH",
             "QUOTA_LOCK", "refresh_quota_async", "log", "_CACHED_STATE",
             "_ADOPT_CHECKED", "_ADOPT_SEEN", "_LIVE_SAID")
    saved = [getattr(claude_usage, n) for n in names] + [os.posix_spawnp]
    now = time.time()
    ahead = now + 3600
    asked = []

    def relist():
        claude_usage._LISTED = (-claude_usage.LIST_TTL, [])
        claude_usage._DORMANT.clear()

    def reply(n):
        return json.dumps({
            "type": "assistant", "sessionId": "s1",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - 5)),
            "message": {"id": "m%d" % n, "model": "claude-opus-5-6",
                        "usage": {"input_tokens": 10, "output_tokens": 5}}}) + "\n"

    def quota(**fields):
        with open(claude_usage.QUOTA_PATH, "w") as fh:
            json.dump(dict({"at": now, "wait": 0, "retry_at": 0, "five_hour": {
                "percent": 40, "resets_at": now + 9000}}, **fields), fh)
        claude_usage._JSON_CACHE.clear()

    try:
        claude_usage.CLAUDE_DIR = where
        claude_usage.CLAUDE_JSON = os.path.join(where, ".claude.json")
        claude_usage.LIVE_PATH = os.path.join(where, "live.json")
        claude_usage.STATE_PATH = os.path.join(where, "usage.json")
        claude_usage.QUOTA_PATH = os.path.join(where, "quota.json")
        claude_usage.QUOTA_LOCK = claude_usage.QUOTA_PATH + ".lock"
        claude_usage.refresh_quota_async = lambda: asked.append(1)
        claude_usage.log = lambda msg: None
        claude_usage._CACHED_STATE = None
        os.posix_spawnp = lambda *a: 4243
        project = os.path.join(where, "projects", "-bench")
        os.makedirs(project)
        quota()
        path = os.path.join(project, "s1.jsonl")
        with open(path, "w") as fh:
            fh.write(reply(1))
        relist()
        check("before: one reply counted", claude_usage.collect(ahead)["messages"], 1)
        with open(path, "a") as fh:
            fh.write(reply(2))
        relist()
        check("after: the next one is too", claude_usage.collect(now)["messages"], 2)

        claude_usage._TASKS[0] = (ahead, ["held"], ["held"])
        check("the task rows are read again",
              claude_usage._tasks({"pid": 0, "id": ""}, now), ([], []))

        quota(at=ahead)
        del asked[:]
        usage = claude_usage.collect(now)
        check("figures stamped ahead: marked stale, and asked for again",
              (usage["quota_stale"], len(asked), usage["quota"]["five_hour"]["percent"]),
              (True, 1, 40))
        with open(claude_usage.LIVE_PATH, "w") as fh:
            json.dump({"at": now - 5, "five_hour": {
                "percent": 12, "resets_at": now + 9000}}, fh)
        check("and the status line's newer ones taken over them",
              claude_usage.current_quota(now)["five_hour"]["percent"], 12)

        with open(os.path.join(where, ".credentials.json"), "w") as fh:
            json.dump({"claudeAiOauth": {"accessToken": "bench",
                                         "expiresAt": ahead * 1000}}, fh)
        quota()
        with open(claude_usage.QUOTA_LOCK, "w"):
            pass
        check("a lock just taken holds", REAL_REFRESH(), False)
        os.utime(claude_usage.QUOTA_LOCK, (ahead, ahead))
        check("one from before the clock went back does not", REAL_REFRESH(), True)
        os.unlink(claude_usage.QUOTA_LOCK)
        quota(retry_at=time.time() + 60)
        check("a pause holds", REAL_REFRESH(), False)
        quota(retry_at=ahead + 60)
        check("one longer than any pause does not", REAL_REFRESH(), True)
    finally:
        for n, v in zip(names, saved):
            setattr(claude_usage, n, v)
        os.posix_spawnp = saved[-1]
        claude_usage._CHILDREN.discard(4243)
        claude_usage._TASKS.clear()
        claude_usage._JSON_CACHE.clear()
        relist()
        shutil.rmtree(where, ignore_errors=True)


def redirect_checks():
    """The token goes to the endpoint and no further (2.9.6): urllib repeats
    a request's headers to whatever host a redirect names. Two servers of the
    bench's own on the loopback, the first sending on to the second."""
    import http.server
    import threading
    note("-- quota: the token does not follow a redirect --")
    where = tempfile.mkdtemp(prefix="batmonitor-redirect-")
    saved = (claude_usage.CLAUDE_DIR, claude_usage.QUOTA_URL, os.environ.get("no_proxy"))
    got = []

    class Host(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got.append((self.path, self.headers.get("Authorization")))
            if self.path == "/usage":
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:%d/elsewhere" % ports[1])
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

        def log_message(self, *args):
            pass
    servers = [http.server.HTTPServer(("127.0.0.1", 0), Host) for _ in range(2)]
    ports = [s.server_port for s in servers]
    try:
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        os.environ["no_proxy"] = "*"
        claude_usage.CLAUDE_DIR = where
        claude_usage.QUOTA_URL = "http://127.0.0.1:%d/usage" % ports[0]
        with open(os.path.join(where, ".credentials.json"), "w") as fh:
            json.dump({"claudeAiOauth": {"accessToken": "bench"}}, fh)
        claude_usage._JSON_CACHE.clear()
        claude_usage.fetch_quota()
        check("the endpoint gets it, the next host does not", got,
              [("/usage", "Bearer bench"), ("/elsewhere", None)])
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        claude_usage.CLAUDE_DIR, claude_usage.QUOTA_URL = saved[:2]
        if saved[2] is None:
            os.environ.pop("no_proxy", None)
        else:
            os.environ["no_proxy"] = saved[2]
        claude_usage._JSON_CACHE.clear()
        shutil.rmtree(where, ignore_errors=True)


def main():
    app_ns = load_app()
    Window = app_ns["Window"]
    # The font the Windows program carries, which its sources are without:
    # build.sh leaves it in build/fonts, and BATMONITOR_FONTS says where else.
    fonts = os.environ.get("BATMONITOR_FONTS") or os.path.join(ROOT, "build", "fonts")
    if os.path.isdir(fonts):
        app_ns["FONTS"] = fonts
    # Kept here, never sent. The bench starts from an empty state - no
    # notices.json - with the real quota copied in, so at 90% or more its
    # window announced the session again on the desktop at every run of
    # check.sh (found 2026-10-16, the session at 93%).
    sent = []
    Window._notify = lambda self, title, body: sent.append(title)
    MIN_CELL, MAX_CELL = app_ns["MIN_CELL"], app_ns["MAX_CELL"]
    DEFAULT_CELL, ZOOM_STEP = app_ns["DEFAULT_CELL"], app_ns["ZOOM_STEP"]
    PAD, ZOOM_PATH = app_ns["PAD"], app_ns["ZOOM_PATH"]

    note("-- the zoom file, before any window --")
    check("nothing saved reads as no zoom", app_ns["_load_zoom"](), None)
    app_ns["_save_zoom"](999.0)
    check("a silly saved cell is clamped", app_ns["_load_zoom"](), MAX_CELL)
    with open(ZOOM_PATH, "w") as fh:
        fh.write("{ not json")
    check("an unreadable file is no zoom", app_ns["_load_zoom"](), None)
    os.remove(ZOOM_PATH)

    scan_checks()
    copied_reply_checks()
    synthetic_checks()
    unsaved_checks()
    context_size_checks()
    same_tick_checks()
    markup_checks()
    rtk_checks()
    shell_label_checks()
    toggle_checks()
    price_checks()
    disk_checks()
    if LINUX:
        mount_checks()
    burn_checks()
    shape_checks()
    lock_checks()
    expiry_checks()
    agent_meta_checks()
    task_cap_checks()
    window_at_checks()
    backoff_log_checks()
    clock_checks()
    redirect_checks()

    app = Gtk.Application(application_id="org.totorock.batmonitor.bench",
                          flags=0)
    state = {}

    def activate(a):
        css = Gtk.CssProvider()
        app_ns["_load_css"](css, app_ns["CSS"] % 1.0)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        w = Window(a)
        state["w"] = w
        w.present()
        GLib.timeout_add(400, mapped)

    def mapped():
        # An exception in a GLib callback is printed and swallowed, and the
        # app never quits: the bench hung for ten minutes in an ubuntu:24.04
        # container on 2026-09-28. Caught here, it is a FAIL and an exit.
        state["mapped"] = True
        # Up, and at the size it opens at: a slow machine takes more than once.
        w = state["w"]
        state["opening"] = state.get("opening", 0) + 1
        if ((w.get_width(), w.get_height()) != w._size_for(w.zoom or DEFAULT_CELL)
                and state["opening"] < 10):
            return True
        try:
            return checks()
        except Exception:
            import traceback
            LOG.append("FAIL the bench raised: " + traceback.format_exc())
            a = state["w"].get_application()
            state["w"].close()
            a.quit()
            return False

    def checks():
        w = state["w"]
        if not LINUX:
            check("no tick on Windows, where no hook opens the window",
                  box.OPEN_WITH_CLAUDE, None)
            box.OPEN_WITH_CLAUDE = w.open_with_claude    # the rest is the same code
        # One frame drawn now that the window is mapped, as the tick would:
        # the tick stops while the compositor calls the window suspended, and
        # a locked screen is exactly that - on 2026-09-30 the bench, run
        # behind a lock, found the cell never fitted and failed for it.
        w.refresh()
        # The least grid: what the window is sized from. The one drawn fills
        # the window, and is at least this.
        cols, rows = w.min_cols, w.min_rows
        # What the window keeps for a title bar inside it, on Windows alone.
        bar = w._bar
        opened_in = w.view

        note("-- the open-with-claude tick, on the window --")
        lab = w.label
        check("on by default, nothing saved", w.open_with_claude, True)
        check("marks a cell wide, or ASCII",
              box.TICK_MARKS in (("☑", "☐"), ("[x]", "[ ]")), True)
        # Braille too, whose cells every graph is made of: DejaVu Sans Mono
        # has none, and what stood in for it was wider (2.9.9).
        check("a glyph the font has fits, one from a proportional face does not",
              (w._fits("─", "■"), w._fits("ﷺ")), (True, False))
        check("braille measured at the start", box.BRAILLE_FITS, w._fits("⣿", "⠀"))
        fits, symbols = box.BRAILLE_FITS, []
        for measured, conf in ((True, ""), (False, ""), (False, 'graph_symbol = "braille"'),
                               (True, 'graph_symbol = "block"')):
            box.BRAILLE_FITS = measured
            write_conf(conf + "\n")
            frame.reset_frame_caches()
            box.apply_settings()
            symbols.append(render.GRAPH_SYMBOL)
        check("graphs in braille where it fits, in blocks where not, and as "
              "box.conf says when it does", symbols, ["braille", "block", "braille", "block"])
        box.BRAILLE_FITS = fits
        os.remove(CONF)
        frame.reset_frame_caches()
        box.apply_settings()
        rect = lab.toggle_rect()
        check("the tick is somewhere to click", bool(rect and rect[2] > 0 and rect[3] > 0), True)
        if rect:
            mid = (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
            check("on its last row", rect[1] + rect[3] > lab.get_height() * 0.8, True)
            check("the middle of it is on it, a corner is not",
                  (lab.on_toggle(*mid), lab.on_toggle(1, 1)), (True, False))
            gesture = Gtk.GestureClick()
            w._on_press(gesture, 1, 1, 1)
            check("a press elsewhere leaves it be", w.open_with_claude, True)
            w._on_press(gesture, 1, *mid)
            check("a click on it turns it off",
                  (w.open_with_claude, box.OPEN_WITH_CLAUDE), (False, False))
            check("saved for the hook",
                  json.load(open(ZOOM_PATH)).get("open_with_claude"), False)
            check("drawn unticked at once",
                  (box.TICK_MARKS[1] + " open").replace(" ", "\u00a0") in lab.get_layout().get_text(), True)
            w._on_press(gesture, 1, *lab.toggle_rect()[:2])
            check("and on again", (w.open_with_claude,
                                   json.load(open(ZOOM_PATH)).get("open_with_claude")),
                  (True, True))
            # The hand over it, and the cursor given back off it: run on every
            # pointer motion over the label, so a fault here would be one per
            # move in window.log.
            w._point(True)
            hand = lab.get_cursor()
            w._point(False)
            check("a hand over the tick, the cursor back off it",
                  (hand.get_name() if hand else None, lab.get_cursor()), ("pointer", None))

        note("-- it opens at the default cell, not at a pair of pixels --")
        check("box has a shape", bool(cols and rows), True)
        check("the grid drawn is at least the least one",
              w.cols >= cols and w.rows >= rows, True)
        want = (int(round(cols * w.ratio * DEFAULT_CELL)) + 2 * PAD,
                int(round(rows * DEFAULT_CELL)) + 2 * PAD + bar)
        check("opening size is the box at DEFAULT_CELL", w._size_for(DEFAULT_CELL), want)
        check("no zoom in force", w.zoom, None)
        check("cell within a point of the default",
              abs(w.cell - DEFAULT_CELL) < 1.0, True)

        note("-- the window cannot be squeezed past readable --")
        check("minimum width holds MIN_CELL",
              w.get_size_request().width,
              int(cols * w.ratio * MIN_CELL) + 2 * PAD)
        check("minimum height holds MIN_CELL",
              w.get_size_request().height, int(rows * MIN_CELL) + 2 * PAD + bar)

        note("-- and it never clips, anywhere the window can actually go --")
        # The invariant, not a number: at any shape from the minimum size
        # upwards, the drawing is no wider and no taller than the room it is
        # given. The minimum is where it starts because that is where the
        # window stops - below it GTK will not go, and the fit carries a floor
        # of one pixel per cell that would indeed overflow a window 60 wide.
        # Testing under the minimum would be testing a shape nothing can ask
        # for.
        #
        # And since 2026-10-16 the other half: it fills. Each shape is planned
        # as the window would plan it and built at that size, in every view,
        # and what comes back must leave less than a column and less than a
        # row over - unless the plan was held to FILL_MAX_CELLS, the one place
        # room is left on purpose.
        low_w = w.get_size_request().width
        low_h = w.get_size_request().height
        clipped, unfilled, over = [], [], []
        budget = app_ns["FILL_MAX_CELLS"]
        held_view, held_least = w.view, (w.min_cols, w.min_rows)
        for view in box.VIEWS:
            w.view = view
            box.build(0, view)
            w.min_cols, w.min_rows = box.LAST_NATURAL
            for width, height in ((w.min_cols * w.ratio * MIN_CELL + 2 * PAD + 1,
                                   w.min_rows * MIN_CELL + 2 * PAD + bar + 1),
                                  (low_w, 1400), (2000, low_h),
                                  (300 + low_w, 120 + low_h), (2000, 200),
                                  (1382, 202), (400, 1400), (2560, 1440),
                                  (5000, 5000)):
                cell, want_c, want_r = w._plan((width, height))
                _, got_c, got_r = box.build(want_c, view, want_r)
                room_w, room_h = width - 2 * PAD, height - 2 * PAD - bar
                drawn_w, drawn_h = got_c * w.ratio * cell, got_r * cell
                shape = (view, int(width), int(height))
                if (got_c, got_r) != (want_c, want_r):
                    clipped.append(shape + ("built %dx%d" % (got_c, got_r),))
                if drawn_w > room_w + 0.5 or drawn_h > room_h + 0.5:
                    clipped.append(shape)
                if want_c * want_r > budget:
                    over.append(shape)
                if want_c * want_r < budget - max(want_c, want_r) and (
                        room_w - drawn_w >= w.ratio * cell + 0.5
                        or room_h - drawn_h >= cell + 0.5):
                    unfilled.append(shape + (round(room_w - drawn_w),
                                             round(room_h - drawn_h)))
        w.view = held_view
        w.min_cols, w.min_rows = held_least
        check("no shape overflows its window", clipped, [])
        check("every shape is filled to the cell", unfilled, [])
        check("no shape past the cell budget", over, [])

        note("-- ctrl and the wheel --")
        # A high-resolution wheel sends one notch as eight events and a
        # touchpad sends sixty a second: GTK adds them up into whole notches
        # when it is asked to (2.9.8). Until then each event was a step, and
        # one notch took the text from 14 to 30.
        flags = [c.get_flags() for c in w.observe_controllers()
                 if isinstance(c, Gtk.EventControllerScroll)]
        check("whole notches asked for", flags, [Gtk.EventControllerScrollFlags.VERTICAL
                                                 | Gtk.EventControllerScrollFlags.DISCRETE])

        class Wheel:
            held = Gdk.ModifierType.CONTROL_MASK

            def get_current_event_state(self):
                return self.held

        wheel, steps = Wheel(), []
        zoomed, w._zoom_by = w._zoom_by, steps.append
        try:
            taken = [w._on_scroll(wheel, 0, dy) for dy in (-1, 1, -2, 0)]
            wheel.held = Gdk.ModifierType(0)
            taken.append(w._on_scroll(wheel, 0, -1))
        finally:
            w._zoom_by = zoomed
        check("up is in, down is out, two at once are two, none is none",
              [round(step, 4) for step in steps],
              [round(step, 4) for step in (ZOOM_STEP, 1 / ZOOM_STEP, ZOOM_STEP ** 2)])
        check("without ctrl the wheel is nobody's", taken, [True] * 4 + [False])

        note("-- zoom in, as ctrl-+ does it --")
        before = w.cell
        w._zoom_by(ZOOM_STEP)
        check("a notch is a tenth", round(w.zoom / before, 3), round(ZOOM_STEP, 3))
        check("the window asks for the room",
              w._size_for(w.zoom)[1] > w._size_for(before)[1], True)
        check("saved to disk", json.load(open(ZOOM_PATH))["cell"], w.zoom)

        note("-- and it stops at the ends rather than running away --")
        for _ in range(40):
            w._zoom_by(ZOOM_STEP)
        check("zoom in stops at MAX_CELL", w.zoom, MAX_CELL)
        for _ in range(80):
            w._zoom_by(1.0 / ZOOM_STEP)
        check("zoom out stops at MIN_CELL", w.zoom, MIN_CELL)

        note("-- a notch starts from what is drawn, not from a zoom above it --")
        # Nothing here runs the main loop, so the window keeps its size
        # whatever it is asked: a window pulled in by hand, or refused the
        # room, is exactly that (2.9.7). `_zoomed_at` at nought is a last
        # notch long gone.
        w.zoom, w._zoomed_at = MAX_CELL, 0.0
        drawn = w._fit()
        w._zoom_by(1.0 / ZOOM_STEP)
        check("zoom out makes the text smaller", (w.zoom < drawn, w.cell < drawn),
              (True, True))
        w.zoom, w._zoomed_at = MAX_CELL, 0.0
        w._zoom_by(ZOOM_STEP)
        check("zoom in is a tenth over it", round(w.zoom / drawn, 3), round(ZOOM_STEP, 3))
        w._zoom_by(ZOOM_STEP)
        check("two notches in a row add up", round(w.zoom / drawn, 3),
              round(ZOOM_STEP ** 2, 3))
        held = round(drawn * 1.005, 3)
        w.zoom, w._zoomed_at = held, 0.0
        w._zoom_by(ZOOM_STEP)
        check("a zoom held to the pixel counts from itself", w.zoom,
              round(held * ZOOM_STEP, 3))

        note("-- ctrl-0 gives it back to the window --")
        w._zoom_to(None)
        check("no zoom", w.zoom, None)
        check("nothing left on disk", json.load(open(ZOOM_PATH))["cell"], None)
        check("read back as no zoom", app_ns["_load_zoom"](), None)

        note("-- a zoom is a ceiling, never a floor --")
        w.zoom = MAX_CELL
        tall = w._fit()
        w.zoom = MIN_CELL
        small = w._fit()
        check("asking for more than fits changes nothing", tall <= w.cell + 0.01, True)
        check("asking for less is obeyed", small, MIN_CELL)
        w.zoom = None

        note("-- opacity comes from box.conf, and follows an edit --")
        write_conf("opacity = 0.5\n")
        w.refresh()
        check("read from the file", w._opacity, 0.5)
        write_conf("opacity = 4\n")
        w.refresh()
        check("clamped at the top", w._opacity, 1.0)
        write_conf("opacity = 0\n")
        w.refresh()
        check("clamped at the bottom", w._opacity, 0.1)
        write_conf("opacity = perhaps\n")
        w.refresh()
        check("nonsense reads as opaque", w._opacity, 1.0)
        write_conf("")
        w.refresh()
        check("no setting reads as opaque", w._opacity, 1.0)

        note("-- notifications: each said once per five-hour window --")
        if os.path.exists(box.NOTICES_PATH):
            os.remove(box.NOTICES_PATH)
        box._NOTICES = None
        t0 = 1_800_000_000.0
        reset_at = t0 + 3600

        def at(percent, credits=None):
            return {"quota": {"five_hour": {"percent": percent, "resets_at": reset_at},
                              "credits": credits or {"used": 0.0, "limit": None,
                                                     "currency": "USD", "enabled": False}}}

        check("50%: nothing", box.session_notice(t0, at(50)), None)
        near = box.session_notice(t0, at(92))
        check("92%: near", near and near[0], "Claude session at 92%")
        check("said once", box.session_notice(t0 + 60, at(93)), None)
        jitter = at(94)
        jitter["quota"]["five_hour"]["resets_at"] = reset_at - 0.1
        check("a reset a tenth of a second off is the same window",
              box.session_notice(t0 + 90, jitter), None)
        wall = box.session_notice(t0 + 120, at(100))
        check("100%: full", wall and wall[0], "Claude session is full")
        check("the wall says what pays",
              "Extra usage is off" in (wall or ("", ""))[1], True)
        box._NOTICES = None                      # a restarted window
        check("a restart does not repeat it", box.session_notice(t0 + 180, at(100)), None)
        reset = box.session_notice(reset_at + 30, at(100))
        check("after resets_at: reset", reset and reset[0], "Claude session reset")
        check("reset said once", box.session_notice(reset_at + 90, at(3)), None)
        box._NOTICES = set()
        box._remember({("near", int(reset_at))}, t0)
        check("a reset long past is not news",
              box.session_notice(reset_at + 3 * 3600, at(3)), None)
        box._NOTICES = set()
        direct = box.session_notice(t0, at(104))
        check("straight to full: one notice", direct and direct[0], "Claude session is full")
        check("and no 'near' after it", box.session_notice(t0 + 60, at(104)), None)
        box._NOTICES = set()
        decimal = box.session_notice(t0, at(91.6))
        check("a status line decimal rounds as the bar does",
              decimal, ("Claude session at 92%", "8%% left, resets at %s."
                        % box._when(reset_at, t0)))
        os.remove(box.NOTICES_PATH)
        box._NOTICES = None

        note("-- a hidden window still notifies, from the quota file alone --")
        quota_path = claude_usage.QUOTA_PATH
        saved = open(quota_path).read() if os.path.exists(quota_path) else None
        now = time.time()
        with open(quota_path, "w") as fh:
            json.dump({"at": now, "wait": 0, "retry_at": 0, "credits": {},
                       "five_hour": {"percent": 93, "resets_at": now + 3600}}, fh)
        quiet = box.quiet_tick(now)
        check("quiet tick: near", quiet and quiet[0], "Claude session at 93%")
        if saved is None:
            os.remove(quota_path)
        else:
            with open(quota_path, "w") as fh:
                fh.write(saved)
        os.remove(box.NOTICES_PATH)
        box._NOTICES = None

        note("-- ~/.claude.json: only a recent copy is taken --")
        cfg = tempfile.mkdtemp(prefix="batmonitor-cfg-")
        old_json = claude_usage.CLAUDE_JSON
        claude_usage.CLAUDE_JSON = os.path.join(cfg, ".claude.json")
        for age, want in ((5 * 86400, None), (30, 42)):
            with open(claude_usage.CLAUDE_JSON, "w") as fh:
                json.dump({"cachedUsageUtilization": {
                    "fetchedAtMs": (now - age) * 1000, "utilization": {
                        "five_hour": {"utilization": 42, "resets_at": None}}}}, fh)
            claude_usage._ADOPT_CHECKED = 0.0
            claude_usage._ADOPT_SEEN = None
            got = claude_usage._adopt(({"at": 0}), now)
            check("copy %ds old" % age, got and got["five_hour"]["percent"], want)
        claude_usage.CLAUDE_JSON = old_json
        shutil.rmtree(cfg, ignore_errors=True)

        note("-- project, agent and shell rows: a bar, and busy / idle --")
        srows = frame.extra_stats({"quota": {}, "block_start": None, "series": [],
                                   "burn": 0.0, "sessions": [
            {"cwd": "/a/busy", "name": "", "status": "busy",
             "context": 536688, "window": 1000000},
            {"cwd": "/a/tool", "name": "", "status": "shell",
             "context": 0, "window": 1000000,
             "shells": [{"command": "npm test", "load": 250.0}]},
            {"cwd": "/a/agent", "name": "", "status": "idle",
             "context": 5, "window": 200,
             "agents": [{"type": "Explore", "context": 100}]},
            {"cwd": "/a/rest", "name": "", "status": "idle",
             "context": 1000, "window": 0}]})
        check("rows: label, bar, text, word",
              [(r["label"], r["pct"], r.get("pct_text"), r["right"]) for r in srows],
              [("busy", 54.0, None, "busy"), ("tool", 0.0, "", "busy"),
               ("└ npm test", 100.0, "250%", "busy"), ("agent", 3.0, None, "busy"),
               ("└ Explore", 50.0, None, "busy"), ("rest", 0.0, "", "idle")])
        note("-- every session has its row, and one waiting on you says so --")
        many = frame.extra_stats({"quota": {}, "block_start": None, "series": [],
                                  "burn": 0.0, "sessions": [
            {"cwd": "/a/s%d" % i, "name": "", "status": "idle",
             "context": 0, "window": 0} for i in range(6)] + [
            {"cwd": "/a/asks", "name": "", "status": "waiting",
             "context": 0, "window": 0,
             "agents": [{"type": "Explore", "context": 0}]}]})
        # Cut to four until 2026-10-26, the newest sessions dropped unsaid.
        check("seven sessions, seven rows, the newest last",
              [r["label"] for r in many if not r["label"].startswith("└")],
              ["s0", "s1", "s2", "s3", "s4", "s5", "asks"])
        check("waiting is said, ahead of a running agent",
              [r["right"] for r in many if r["label"] in ("asks", "└ Explore")],
              ["waiting", "busy"])
        alone = frame.extra_stats({"quota": {}, "block_start": None, "series": [],
                                   "burn": 0.0, "sessions": [
            {"cwd": "/a/asks", "name": "", "status": "waiting",
             "context": 0, "window": 0}]})
        check("a session waiting on its own: waiting, not busy",
              [r["right"] for r in alone], ["waiting"])
        check("context 5 of 200 is 3, not 2 (half up)", frame.context_share(5, 200), 3.0)
        check("context over the window caps", frame.context_share(250000, 200000), 100.0)
        check("no window size, no share", frame.context_share(5000, 0), None)

        note("-- the status line's figures: taken, and nothing else touched --")
        old_live = claude_usage.LIVE_PATH
        claude_usage.LIVE_PATH = os.path.join(STATE, "claude-live-test.json")
        held = {"at": now - 300, "plan": "pro", "wait": 360, "retry_at": now + 200,
                "credits": {"used": 0.0, "enabled": False},
                "five_hour": {"percent": 37, "resets_at": now + 3600,
                              "severity": "normal", "active": False},
                "seven_day": {"percent": 49, "resets_at": now + 86400}}
        for label, live, want in (
                ("newer", {"at": now - 2, "five_hour": {"percent": 40,
                                                      "resets_at": now + 3600}}, 40),
                ("older than ours", {"at": now - 400, "five_hour": {"percent": 40}}, None),
                ("from yesterday", {"at": now - 86400, "five_hour": {"percent": 40}}, None)):
            with open(claude_usage.LIVE_PATH, "w") as fh:
                json.dump(live, fh)
            got = claude_usage._adopt_live(dict(held), now)
            check("live %s" % label, got and got["five_hour"]["percent"], want)
        with open(claude_usage.LIVE_PATH, "w") as fh:
            json.dump({"at": now - 1, "five_hour": {"percent": 41}}, fh)
        got = claude_usage._adopt_live(dict(held), now) or {}
        check("live keeps week, credits, pause",
              (got.get("seven_day", {}).get("percent"), got.get("credits"),
               got.get("wait"), got.get("retry_at")),
              (49, held["credits"], 360, held["retry_at"]))
        check("live is not due for a request", claude_usage._quota_due(got, now), False)
        # Past the reset, a reading without the session window takes nothing.
        with open(claude_usage.LIVE_PATH, "w") as fh:
            json.dump({"at": now - 1, "seven_day": {"percent": 50}}, fh)
        ended = dict(held, five_hour={"percent": 97, "resets_at": now - 30})
        check("live without the window that reset: not taken",
              claude_usage._adopt_live(ended, now), None)
        # A session at rest has its status line run too, and hands over the
        # figures of its own last reply under the stamp of now (2.9.9).
        for label, age, five, seven, want in (
                ("a lower figure of the same window is an older one: not taken",
                 30, {"percent": 20, "resets_at": now + 3600}, None, None),
                ("a week's lower figure says so as well",
                 30, {"percent": 38, "resets_at": now + 3600},
                 {"percent": 30, "resets_at": now + 86400}, None),
                ("nor one of the window before",
                 30, {"percent": 90, "resets_at": now + 3600 - 18000}, None, None),
                ("under by a rounding: taken",
                 30, {"percent": 36.4, "resets_at": now + 3600.4}, None, 36.4),
                ("lower in the window after: taken",
                 30, {"percent": 2, "resets_at": now + 3600 + 18000}, None, 2),
                ("lower than figures no longer current: taken",
                 700, {"percent": 20, "resets_at": now + 3600}, None, 20)):
            with open(claude_usage.LIVE_PATH, "w") as fh:
                json.dump({"at": now - 1, "five_hour": five, "seven_day": seven}, fh)
            got = claude_usage._adopt_live(dict(held, at=now - age), now)
            check("live " + label, got and got["five_hour"]["percent"], want)
        os.remove(claude_usage.LIVE_PATH)
        claude_usage.LIVE_PATH = old_live
        if saved is None and os.path.exists(quota_path):
            os.remove(quota_path)
        elif saved is not None:
            with open(quota_path, "w") as fh:
                fh.write(saved)

        note("-- the bat, in the columns kept for it left of user@host --")
        lab = w.label
        rect = lab.mark_rect()
        check("bat.png found", lab.mark is not None, True)
        # user@host was only drawn in the box the Claude figures make, so a
        # machine with no Claude data (a bare container) had no such row
        # (measured on ubuntu:24.04, 2026-09-28). It is in the header now,
        # drawn either way; the skip stays for a header too narrow to hold it.
        if lab.mark_note not in lab.get_layout().get_text():
            note("skip  no user@host on screen here (no Claude data?)")
        else:
            check("the bat has a place", rect is not None, True)
        if rect is not None:
            layout = lab.get_layout()
            text = layout.get_text()
            at = text.find(lab.mark_note)
            start = layout.index_to_pos(len(text[:at].encode())).x / Pango.SCALE
            check("it ends before user@host begins",
                  rect.get_x() + rect.get_width() <= lab.get_layout_offsets()[0] + start,
                  True)
            check("it is no taller than a row", rect.get_height() <= w.cell, True)
            # In the header since 2026-09-28 evening, not on the graph's row.
            check("it sits on the header row",
                  rect.get_y() < lab.get_layout_offsets()[1] + w.cell, True)
        lab.mark_note = "not on screen"
        check("no note on screen, no bat", lab.mark_rect(), None)
        w.refresh()

        note("-- a window past its reset: Reset, and an empty bar --")
        past = frame.extra_stats({"quota": {
            "five_hour": {"percent": 97, "resets_at": now - 30},
            "seven_day": {"percent": 60, "resets_at": now + 86400}},
            "block_start": None, "series": [], "burn": 0.0, "sessions": []})
        check("session past its reset",
              [(r["label"], r["pct"], r["right"]) for r in past][:1],
              [("Session", 0.0, "Reset")])
        check("the week beside it untouched", past[1]["pct"], 60.0)
        # The graph view's header followed the finished window's 97% until
        # 2026-10-01, and said "extra off" beside the "Reset" above.
        wall = {"used": 1.0, "enabled": False}
        check("no extra off a finished window", frame.credits_title({"quota": {
            "five_hour": {"percent": 97, "resets_at": now - 30}, "credits": wall}}),
            None)
        check("extra off a running one", frame.credits_title({"quota": {
            "five_hour": {"percent": 97, "resets_at": now + 600}, "credits": wall}}),
            "extra off")

        note("-- extra, always, in the boxes view --")
        check("no quota yet: nothing", frame.extra_text({"quota": {}}), None)
        check("credits disabled: nothing",
              frame.extra_text({"quota": {"credits": {"used": 3.0, "enabled": False}}}),
              None)
        check("no credits published: nothing",
              frame.extra_text({"quota": {"five_hour": {"percent": 3}}}), None)
        check("credits on: the balance",
              frame.extra_text({"quota": {"credits": {"used": 12.5, "limit": 50,
                                                      "currency": "EUR"}}}),
              "extra 12.50/50.00€")

        note("-- it opens in the boxes view; v goes round the three --")
        check("opens in the boxes view", opened_in, "boxes")
        w.view = "graph"
        w.min_cols = w.min_rows = 0
        w.refresh()
        graph_lines = w.label.get_layout().get_text().replace("\u00a0", " ").split("\n")
        graph_note_at = graph_lines[0].find(frame.host_note())
        check("graph: the clock at the right-hand end",
              graph_lines[0].rstrip("─╮ ")[-1:].isdigit(), True)
        cell_before = json.load(open(ZOOM_PATH)).get("cell") if os.path.exists(ZOOM_PATH) else None
        w._switch_view()
        check("the boxes view", w.view, "boxes")
        # The pace follows the view (2026-10-01): the graph view's big graph
        # wants 100ms, nothing in the other two moves that fast. A hidden
        # window has no timer, hence the None.
        paced = lambda: w._interval if w._tick is not None else None
        check("boxes: a frame every 200ms", paced() in (200, None), True)
        # Points of the machine squares from before a switch are not kept.
        box._HISTORY["cpu"] = [50.0] * 30
        check("not written down",
              "view" in (json.load(open(ZOOM_PATH)) if os.path.exists(ZOOM_PATH) else {}),
              False)
        check("the zoom untouched",
              (json.load(open(ZOOM_PATH)) if os.path.exists(ZOOM_PATH) else {}).get("cell"),
              cell_before)
        # render.escape writes spaces as no-break spaces, which Pango keeps.
        lines = w.label.get_layout().get_text().replace("\u00a0", " ").split("\n")
        check("every row the box's width",
              sorted({len(l) for l in lines}), [w.cols])
        check("rows as counted", len(lines), w.rows)
        check("claude has left the big header", "claude" in lines[0], False)
        check("the clock at its right-hand end",
              lines[0].rstrip("─╮ ")[-1:].isdigit(), True)
        check("no extra off", "extra off" in "".join(lines), False)
        # Just left of the clock since 2026-09-30, not in the bottom corner.
        # After "system", in that box's bottom border, since 2026-09-30.
        check("the uptime after system", "─ system ─ uptime : " in lines[-2], True)
        check("the header: the clock alone at its end",
              "uptime" in lines[0], False)
        # Nothing on it but the open-with-claude tick, since 2.9.0.
        check("a plain bottom border, but for the tick",
              set(lines[-1].replace(" %s " % box.open_toggle(), "")) <= set("─╰╯"),
              True)
        check("user@host at the left-hand end, as in every view",
              lines[0].find(frame.host_note()), graph_note_at)
        # In its bottom border since 2026-09-30, not its top one.
        check("the claude box names itself at its foot", "─ claude " in lines[-2], True)
        check("and not at its head", "─ claude " in lines[1], False)
        check("the machine box has its graphs", "─ cpu " in "".join(lines), True)
        # A fourth square, right of ram (2026-10-01, asked for).
        check("boxes: the net square after ram",
              0 < "".join(lines).find("─ ram ") < "".join(lines).find("─ net "), True)
        if lab.mark_note in w.label.get_layout().get_text():
            lab.mark_note = frame.host_note()
            check("the bat follows the centred note", lab.mark_rect() is not None, True)
        w._switch_view()
        check("then the system view", w.view, "system")
        check("system: the history started again",
              len(box._HISTORY.get("cpu") or []) <= 1, True)
        check("system: a frame every 200ms", paced() in (200, None), True)
        # A point a frame, not a second (2026-10-01, "more animated").
        check("a machine point per 200ms frame", box.HISTORY_STEP < 0.2, True)
        # A hidden window takes no point. Back after more than HISTORY_GAP,
        # the squares start again instead of gluing before to after, and the
        # cpu figure is not the mean of the time hidden (2026-10-03).
        t0 = time.monotonic()
        gpu_busy = {"busy": 5}
        box._sample(t0, 10.0, gpu_busy, None, "gap test")
        box._sample(t0 + 0.2, 10.0, gpu_busy, None, "gap test")
        kept = len(box._HISTORY.get("gpu") or [])
        box._sample(t0 + 0.2 + box.HISTORY_GAP + 1, 10.0, gpu_busy, None, "gap test")
        check("a long gap starts the squares again",
              (kept, len(box._HISTORY.get("gpu") or [])), (2, 1))
        held = (box._JIFFIES, box._JIFFIES_AT, box._LOAD)
        box._JIFFIES = None
        frame.reset_frame_caches()
        box.cpu_load(t0)
        time.sleep(0.05)
        frame.reset_frame_caches()
        check("cpu: two samples close together give a load",
              box.cpu_load(t0 + box.CPU_WINDOW + 0.01) is not None, True)
        time.sleep(0.05)
        frame.reset_frame_caches()
        check("cpu: two across a hidden spell give none",
              box.cpu_load(t0 + box.CPU_WINDOW + box.CPU_STALE + 1), None)
        box._JIFFIES, box._JIFFIES_AT, box._LOAD = held
        # The carpet: one dot under every point taken, none under the
        # padding before the first one - and none in the burn graph. Drawn in
        # braille whatever this machine's font: every frame sets it again.
        render.GRAPH_SYMBOL = "braille"
        quiet = render.graph_rows([0.0, 0.0], 4, 2, render.CPU_GRAD, floor=True)
        check("floor: a dot under the points taken, none before",
              "".join(c[0] for c in quiet[-1]), "⠀⠀⠀⣀")
        check("floor: without it, silence is the baseline alone",
              "".join(c[0] for c in render.graph_rows([0.0, 0.0], 4, 2,
                                                      render.CPU_GRAD)[-1]),
              "⣀⣀⣀⣀")
        check("the squares' root scale keeps its ends, 25% half-way",
              box._curve([0.0, 25.0, 100.0]), [0.0, 50.0, 100.0])
        lines = w.label.get_layout().get_text().replace("\u00a0", " ").split("\n")
        check("system: every row the box's width",
              sorted({len(l) for l in lines}), [w.cols])
        check("system: no claude anywhere, but for the tick's words",
              "claude" in "".join(lines).replace(box.open_toggle() or "", ""), False)
        check("system: user@host in the graph view's column",
              lines[0].find(frame.host_note()), graph_note_at)
        check("system: the clock at the right-hand end",
              lines[0].rstrip("─╮ ")[-1:].isdigit(), True)
        check("system: the squares", "─ ram " in "".join(lines), True)
        check("system: the net square too", "─ net " in "".join(lines), True)

        note("-- the net square: download up, upload down --")
        render.GRAPH_SYMBOL = "braille"
        D, U = render.NET_DOWN_GRAD, render.NET_UP_GRAD
        text = lambda rows: ["".join(c[0] for c in r) for r in rows]
        check("net: nothing taken yet, a dim line across the middle",
              text(render.mirror_rows([], [], 2, 2, D, U)), ["⣀⣀", "⠉⠉"])
        check("net: the dim line is the baseline's colour",
              render.mirror_rows([], [], 1, 2, D, U)[0][0][1], render.dim(D[0]))
        check("net: download full goes up, nothing taken below",
              text(render.mirror_rows([100.0, 100.0], [], 1, 2, D, U)), ["⣿", "⠀"])
        check("net: upload grows down from the middle",
              text(render.mirror_rows([], [100.0, 0.0], 1, 2, D, U)), ["⠀", "⡏"])
        three = render.mirror_rows([100.0, 100.0], [0.0, 0.0], 1, 3, D, U)
        check("net: odd rows share the middle one",
              text(three), ["⣿", "⠿", "⠀"])
        check("net: a shared cell takes the half lighting more of it",
              three[1][0][1], render.gradient(D)[0])
        render.GRAPH_SYMBOL = "block"
        check("net: blocks by halves",
              text(render.mirror_rows([100.0], [100.0], 1, 2, D, U))
              + text(render.mirror_rows([], [], 1, 2, D, U)), ["█", "█", "▄", "▀"])
        render.GRAPH_SYMBOL = "braille"
        check("net: the log scale, nothing at the floor, full at the link",
              [round(v, 6) for v in box._log_rate([box.NET_FLOOR, 125e6], 125e6)],
              [0.0, 100.0])
        check("net: counters that went back are a zero, not a negative",
              box.net_rates({"a": (500, 900), "b": (10, 10)},
                            {"a": (100, 1900), "c": (5, 5)}, 2.0), (0.0, 500.0))
        net = frame.read_net()
        check("net: lo is never counted", net is not None and "lo" not in net, True)
        # The RAM row reads what is used, like the VRAM (2026-10-01, asked for).
        gib = render.SIZE_BASE ** 3
        mem = {"total": 64 * gib, "used": 20 * gib, "available": 44 * gib}
        check("system: ram row is the RAM used",
              box.machine_lines(None, None, None, mem, [])[0][1], "20.0")
        check("system: named at its foot, uptime after it",
              "─ system ─ uptime : " in lines[-2], True)
        if lab.mark_note in w.label.get_layout().get_text():
            check("system: the bat has a place", lab.mark_rect() is not None, True)
        w._switch_view()
        check("back to the graph view", w.view, "graph")
        check("graph: a frame every 100ms", paced() in (100, None), True)
        # A key left by the first hours of 1.1.0 goes on the next save.
        with open(ZOOM_PATH, "w") as fh:
            json.dump({"cell": None, "view": "system"}, fh)
        app_ns["_save_zoom"](None)
        check("an old view key is dropped", "view" in json.load(open(ZOOM_PATH)), False)

        note("-- covered, by the KWin script's word: slower, never stopped --")
        covered_ms = app_ns["COVERED_INTERVAL_MS"]
        check("not covered to begin with", w._covered, False)
        w._set_covered(True)
        check("covered: a frame every %dms" % covered_ms, paced() in (covered_ms, None), True)
        check("slower than any view",
              covered_ms > max(app_ns["VIEW_INTERVAL_MS"].values()), True)
        w._set_covered(False)
        check("uncovered: the graph view's pace again", paced() in (100, None), True)
        if w.is_active():
            w._set_covered(True)
            w._on_active()
            check("the focus undoes a covered left standing", w._covered, False)
        else:
            note("skip  the bench window has not got the focus")
        # The call itself, as the KWin script makes it, to this process's own
        # bus name; its answer is read in resized(), half a second on.
        state["dbus"] = None
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None) if LINUX else None
        except GLib.Error:
            bus = None
        state["bus"] = bus is not None
        if bus is not None:
            def answered(conn, result):
                try:
                    conn.call_finish(result)
                    state["dbus"] = "answered"
                except GLib.Error as exc:
                    state["dbus"] = exc.message
            bus.call("%s.w%d" % (app_ns["APP_ID"], os.getpid()), app_ns["COVER_PATH"],
                     "org.totorock.batmonitor.Window", "SetCovered",
                     GLib.Variant("(b)", (True,)), None, Gio.DBusCallFlags.NONE,
                     2000, None, answered)

        note("-- the box gaining a row moves the minimum with it --")
        w.min_rows = rows + 1
        w._hold_shape()
        check("minimum height followed",
              w.get_size_request().height, int((rows + 1) * MIN_CELL) + 2 * PAD + bar)

        # The shape the window has anchored under this konsole, for real:
        # what Pango lays out, not what the arithmetic says it will.
        w._switch_view()                         # graph -> boxes
        # As high as the sessions open here make it at least: a row each, and at
        # 150% on Windows a few of them ask for more than 202. No wider than the
        # screen: GitHub's Windows has one of 1024.
        area = w._monitor_area()
        state["asked"] = (min(1382, area.width if area else 1382),
                          max(202, w.get_size_request().height))
        w._ask_size(*state["asked"])
        GLib.timeout_add(500, resized)
        return False

    def resized():
        try:
            w = state["w"]
            # The size asked for, given time to come: a machine without a GPU
            # draws in software, and half a second was not enough (2.9.9).
            state["waited"] = state.get("waited", 0) + 1
            if (w.get_width(), w.get_height()) != state["asked"] and state["waited"] < 10:
                return True
            note("-- SetCovered over D-Bus, as the KWin script sends it --")
            if not state.get("bus"):
                note("skip  no session bus")
            else:
                check("the call answered", state.get("dbus"), "answered")
                check("and the window covered", w._covered, True)
                w._set_covered(False)
            w.refresh()
            # What is on the screen, whatever the arithmetic took for it, and at
            # whatever size the screen allowed: a title bar inside the window
            # cut the bottom border off, every check below passing (2.10.0).
            shown = w.get_child().get_height()
            tall = w.label.get_layout().get_pixel_size()[1]
            planned = w.get_height() - w._bar
            check("the whole drawing is in what the window shows (%d in %d, title bar %d)"
                  % (tall, shown, w._bar), abs(shown - planned) <= 1 and tall <= shown, True)
            note("-- anchored width: the grid fills it, Pango agrees --")
            if (w.get_width(), w.get_height()) != state["asked"]:
                note("skip  the compositor kept %dx%d" % (w.get_width(), w.get_height()))
            else:
                check("wider than the least grid", w.cols > w.min_cols, True)
                room_w = w.get_width() - 2 * PAD
                room_h = w.get_height() - 2 * PAD - w._bar
                lw, lh = w.label.get_layout().get_pixel_size()
                check("laid out no wider than the room (%d in %d, %d columns, cell %.2f)"
                      % (lw, room_w, w.cols, w.cell), lw <= room_w + 1, True)
                check("and less than a column short of it",
                      room_w - lw < w.ratio * w.cell + 1, True)
                check("no taller than the room", lh <= room_h + 1, True)
                check("and less than a row short of it", room_h - lh < w.cell + 1, True)
                lines = w.label.get_layout().get_text().split("\n")
                check("every row the grid's width",
                      sorted({len(l) for l in lines}), [w.cols])
                # And to the pixel, the tick's row too: a mark drawn from a
                # fallback face would push its corner out of line.
                laid = w.label.get_layout().get_lines_readonly()
                ends = {line.get_pixel_extents()[1].width for line in laid}
                check("the tick's row as wide as the others, to the pixel",
                      max(ends) - min(ends) <= 1, True)
        except Exception:
            import traceback
            LOG.append("FAIL the bench raised: " + traceback.format_exc())
        a = state["w"].get_application()
        state["w"].close()
        a.quit()
        return False

    app.connect("activate", activate)
    app.run([])
    # A window that never came up - no display it could reach - used to leave
    # the handful of checks above and exit 0, and check.sh reported the bench
    # as passed (found 2026-09-28 with WAYLAND_DISPLAY pointing at nothing).
    if not state.get("mapped"):
        LOG.append("FAIL the window never came up: nothing below was tested")
    # What the "stopped" line says (2026-10-20). The bench closed its window
    # the way the compositor asks a window to close; a SIGTERM is said as
    # such, and whichever came first is the one kept.
    note("-- the stopped line says what stopped it --")
    check("a close is said as one", app_ns["_STOPPED_BY"], "window closed")
    app_ns["_STOPPED_BY"] = None
    app_ns["_quit_on_signal"](type("App", (), {"quit": lambda self: None})())
    check("and a SIGTERM as one", app_ns["_STOPPED_BY"], "SIGTERM")
    app_ns["_stopped_by"]("window closed")
    check("the first one kept", app_ns["_STOPPED_BY"], "SIGTERM")
    # The first step back after a refusal is the ordinary working rate, by
    # rule (README.md): the two constants move together.
    check("first back-off is the working rate",
          claude_usage.QUOTA_BACKOFF_FIRST, box.ACTIVE_QUOTA_TTL)
    note("-- notifications the bench window would have sent: %d (%s), none sent --"
         % (len(sent), ", ".join(sent) or "-"))
    shutil.rmtree(STATE, ignore_errors=True)
    shutil.rmtree(CONFIG, ignore_errors=True)
    return 1 if any(line.startswith("FAIL") for line in LOG) else 0


if __name__ == "__main__":
    sys.exit(main())
