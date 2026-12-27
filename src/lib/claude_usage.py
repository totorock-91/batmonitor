"""Claude Code usage, read from the files Claude Code already writes.

Almost everything here comes off the local disk, from two sources:

  ~/.claude/projects/<project>/<session>.jsonl
      One JSON object per line. Assistant lines carry `message.usage` with the
      four token counts, plus the model, the effort and a timestamp.

  ~/.claude/sessions/<pid>.json
      One file per running Claude Code, written by that process: its name, cwd
      and whether it is busy right now. This is what makes a session in
      another terminal visible here.

The exception is the published quota - the percentages `/usage` shows, and
the extra-usage credits a full week is billed against - which is not written
down anywhere on disk. It is fetched from QUOTA_URL with the
OAuth token in ~/.claude/.credentials.json, and that is the only credential
this module reads and the only request it makes. The token is opened in
_read_token, goes into one Authorization header inside fetch_quota, and is
never written to the cache, logged, or returned to a caller. The request is
made by a detached child (refresh_quota_async), never on the path of a frame.
This docstring said "no network, no API key, and the OAuth token is never
opened" for some time after that stopped being true; if the quota code ever
goes away, this paragraph goes with it.

The transcripts are the problem this module exists to solve: ~80MB across
fifty files, and a full parse costs 200ms - five times the whole frame budget
of the wallpaper that calls it. So nothing is parsed twice. Per-minute totals
are accumulated into a state file, each transcript is read only from the byte
offset where the last read stopped, and a frame that arrives within
REFRESH_SECONDS of the last one just reads the (small) state file back.
"""

import json
import os
import re                     # json imports it already: nothing more to load
import time

# Windows has neither /proc nor posix_spawn, and holds a file against its owner
# while somebody reads it: what stands in for them is in win.py (2.10.0). On
# Linux _SHARED is None, which is open()'s own way.
if os.name == "nt":
    import win
    _SHARED, _replace = win.shared, win.replace
else:
    _SHARED, _replace = None, os.replace


# glob's own work for the two simple patterns below, without the import: glob
# pulls in fnmatch, contextlib and the rest for 6ms, which is a quarter of what
# a whole frame is allowed. Hidden names are skipped the way glob skips them
# when a pattern doesn't start with a dot. The frame helper carries the same
# few lines rather than importing them from here, so this module stays the
# standalone reader of Claude Code's files that its docstring describes.
def _listdir(directory, suffix):
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return [os.path.join(directory, n) for n in names
            if not n.startswith(".") and n.endswith(suffix)]


# How old a file's mtime has to be for what was read from it to be held. Two
# writes in one tick of the file system's clock - 15 ms on Windows, 4 on Linux -
# leave the same mtime, and with the same size and no new inode the second is not
# seen until a third. A tenth of a second is past any tick: read again by the
# next frame or the one after, then held (2.10.0, found by the CI on Windows).
SETTLED_AFTER = 0.1


def _settled(mtime_ns):
    return time.time() - mtime_ns / 1e9 > SETTLED_AFTER


# Small JSON files the window reads every frame - the quota cache, Claude
# Code's per-session files, its credentials - parsed again only when the file
# has changed. The key is inode, mtime and size: every writer here replaces
# its file (a new inode) or rewrites it (a new mtime), so a hit is the same
# bytes. What comes back is shared: callers read it, none of them writes to
# it (the one that does, _refresh_main, runs in a process of its own).
_JSON_CACHE = {}


def _json_by_stat(path):
    """json.load(path), from the cache while the file has not changed.
    Raises what open() and json.load() raise."""
    st = os.stat(path)
    key = (st.st_ino, st.st_mtime_ns, st.st_size)
    held = _JSON_CACHE.get(path)
    if held is not None and held[0] == key:
        return held[1]
    with open(path, encoding="utf-8", opener=_SHARED) as fh:
        data = json.load(fh)
    if len(_JSON_CACHE) > 256:           # session files come and go
        _JSON_CACHE.clear()
    if _settled(st.st_mtime_ns):
        _JSON_CACHE[path] = (key, data)
    else:
        _JSON_CACHE.pop(path, None)
    return data


CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
STATE_HOME = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
# This window's own state, not a wallpaper's: its own scan and its own quota
# cache. Another program asking for the same account's figures draws on the
# same rate limit, so see nudge_quota in box.py for how little this one asks
# for.
STATE_PATH = os.path.join(STATE_HOME, "batmonitor", "claude-usage.json")
QUOTA_PATH = os.path.join(STATE_HOME, "batmonitor", "claude-quota.json")
QUOTA_LOCK = QUOTA_PATH + ".lock"
# The figures Claude Code read off its own last response, written by
# batmonitor-statusline - see _adopt_live.
LIVE_PATH = os.path.join(STATE_HOME, "batmonitor", "claude-live.json")
# Each session's context window size, by session id, from the same command -
# see _attribute.
CONTEXT_DIR = os.path.join(STATE_HOME, "batmonitor", "context")

# How far ahead of the clock a stamp written by another process may be and
# still be taken for now. Past it, the clock was set back after the stamp was
# written.
CLOCK_SLACK = 60.0


def _recent(stamp, now, ttl):
    """Whether `stamp`, taken off the same clock as `now`, is under `ttl` old.

    One ahead of `now` is not: the clock was set back since - a machine whose
    hardware clock keeps local time, started after a change of hour, runs an
    hour fast until NTP answers. `now - stamp < ttl` alone held every figure
    where it was until the clock caught up: an hour of frozen box (2.9.6).
    """
    return 0 <= now - stamp < ttl


# The published figures - the same ones `/usage` shows - come from Claude
# Code's own endpoint, authenticated with the OAuth token it already stores.
# Nothing else here touches the network, and the token is read only inside
# fetch_quota(), passed only in the Authorization header, and never written to
# the cache, logged, or returned to the caller.
QUOTA_URL = "https://api.anthropic.com/api/oauth/usage"
QUOTA_BETA = "oauth-2025-04-20"
# How stale the published figures may get, and so how far behind `/usage` the
# box can read. A minute of staleness stays inside the rounding and five
# minutes did not - it showed 71 against 72 - so a minute was what this asked
# for. The endpoint would not give it: measured over five minutes of a live
# desktop, asking every 60s got one answer and four 429s, each refusal
# doubling the pause after it, so the figures on screen were one to four
# minutes old with no pattern to them and the endpoint was being hammered for
# nothing. Asking every four minutes is what it actually allows, and a figure
# that is reliably up to four minutes old beats one that is unpredictably one
# to four. A frame still never waits for a request (see refresh_quota_async).
#
# Sixty since 2026-09-30, asked for, knowing the above: the minute is what was
# wanted, and the back-off below is what answers a refusal.
QUOTA_TTL = 60.0
QUOTA_TIMEOUT = 12.0
# The endpoint rate-limits, and asking once a minute can reach that on its own
# - it answered 429 during testing. A refusal is met with a widening pause
# rather than the same question a minute later: retrying into a 429 is what
# keeps a 429 coming. The pause doubles from QUOTA_BACKOFF_FIRST up to this
# ceiling, and a Retry-After header replaces the ladder outright.
#
# "Replaces" is new on 2026-09-22 and the line above used to say "wins over
# both" while the code did `max(ladder, asked)` - which is the opposite: a
# server saying "twenty seconds" was answered with four minutes of silence,
# because the ladder started at QUOTA_TTL and only ever went up. The header is
# the endpoint telling us exactly when it will take us back; guessing longer
# than that is not caution, it is throwing the answer away.
QUOTA_BACKOFF_MAX = 1800.0
# The first pause when the refusal names none of its own. It used to be
# QUOTA_TTL - four minutes for a single 429, however brief the burst that
# caused it.
#
# The ordinary working rate (ACTIVE_QUOTA_TTL in box.py), because being
# refused once is not evidence that the ordinary rate has become too fast, so
# the first step back is to the ordinary rate. Only a second refusal is
# evidence of anything, and from there it doubles: 60, 120, 240, 480, 960,
# 1800. Was 90 from 2026-09-28 to 2026-09-30, while that rate was 90s; the
# two move together.
QUOTA_BACKOFF_FIRST = 60.0
# The shortest Retry-After worth believing. Below it the header is treated as
# no answer at all and the ladder takes over, which is not a detail: measured
# 2026-09-22, **this endpoint answers 429 with `Retry-After: 0`**. Believed
# literally that is a hot loop; clamped up to this figure it is a pause that
# never widens, so a long refusal would be met with a request every thirty
# seconds for ever. Either way it would not be a back-off, which is why a
# header under this one is ignored rather than clamped.
QUOTA_BACKOFF_MIN = 30.0
# Past this age the published figures stop being described as current. They
# stay on screen - stale numbers beat no numbers - but the row says so, the
# way the local estimate does.
QUOTA_STALE_AFTER = 600.0
# If a refresh dies without clearing its lock, another may start after this.
QUOTA_LOCK_STALE = 120.0

# The rate-limit window Claude Code bills against: five hours from the first
# message of the block, and a new block opens on the first message after the
# previous one has run out.
BLOCK_SECONDS = 5 * 3600
# How often the transcripts are scanned, and with them every figure in the
# claude box and every point of the graph behind it.
#
# The default is nine tenths of a second, which is what it is for a caller
# that says nothing. The window sets 0.05 (src/bin/batmonitor), under its
# shortest interval between two frames, so every frame drawn takes a sample
# and this box moves on the same beat as the machine's beside it.
#
# The tenth taken off is for a caller drawing once a second: a frame arriving
# a hair early is measured against a threshold it has not quite reached, skips
# its sample, and the next frame takes it instead.
#
# Nothing else has to move with it. The smoothing is a time constant, not a
# number of points (see RATE_TAU_SECONDS), so sampling twice as often leaves
# the curve where it was; and the scan itself is ~1ms warm, with a floor of
# its own under the writing (SAVE_SECONDS), so this costs frames rather than
# disk.
REFRESH_SECONDS = 0.9
# How often that scan is written down, which is a different question from how
# often it is taken.
#
# The document is rewritten whole. At every REFRESH_SECONDS that came to 5.5GiB
# a day for 58KB of it - measured on /proc/<renderer>/io - through btrfs and
# LUKS, for a file whose only reader is the next frame. The daemon is resident
# and holds the parsed state behind the file's own identity (see _load_state),
# so between two saves it reads back what it has in hand and nothing is lost.
#
# What a skipped save costs, if this process dies or another one writes first:
# the buckets are rebuilt by the next scan from the per-file offsets, so no
# counted token is ever lost; what can be is the burn curve since the last
# save. A window that is closed saves first (see flush).
#
# The one-shot helper saves on every run whatever this says - it has no memory
# to hold anything in, and it is what publishes the scan when no daemon is up.
#
# Thirty seconds since 2026-09-22, five before. Eight busy days are 120KB
# (2.9.8), so a window left open writes 4KB/s, a third of a gigabyte a day:
# nothing a modern SSD minds.
SAVE_SECONDS = 30.0
# Set by the window on its way in (src/bin/batmonitor). False here
# because that is what every other caller is: a process that will be gone
# before the next frame, and whose scan reaches the box only by being written.
DAEMON = False
# What the last `collect()` swallowed, for the caller to log. See collect().
LAST_ERROR = None


def log(msg):
    """Say something once, on stderr - frame.log's twin.

    Its own copy and not an import: frame imports this module, so importing
    frame back would be a cycle. A few lines are cheaper than the alternative.

    Worth having here because the one thing in this file that a person ever
    needs told is what happens in the detached child, which has no other
    voice. `refresh_quota_async` spawns it with no file actions, so it
    inherits the window's stderr and lands in ~/.local/state/batmonitor/
    window.log with everything else. Dated the same way, and for the same
    reason: a refusal is only readable next to when it happened.
    """
    import sys
    print("%s batmonitor: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg),
          file=sys.stderr, flush=True)
# Kept for the weekly figure and for calibrating the token meter.
KEEP_DAYS = 8
# 6: one assistant message is logged once per content block - text, thinking,
# tool call - and every one of those lines carries the same usage block. They
# used to be added up one by one, which counted a reply two or three times:
# measured over eight days of transcripts, output was 139% too high, cache
# write 150%, and the cost more than double. Bumping the version throws the
# miscounted buckets away and rescans.
# 7: the cost of a block used to be worked out from its totals at whichever
# model spoke last, and a block mixes models - sonnet-5 at $2/$10 against
# opus's $5/$25. It is now accumulated per line, where the model and the speed
# are known.
# 8: a session kept its last 64 context readings, to draw a sparkline with.
# With the sparkline gone, two numbers are read - the latest reading, which is
# the session's own bar, and the largest, which is the yardstick every bar is
# measured against - so two numbers are what is stored. The largest is now the
# session's true maximum rather than the maximum of its last 64 readings,
# which is what the yardstick always claimed to be.
# 9: subagent transcripts are counted. They live one level down, in
# projects/<project>/<session>/subagents/, and the scan only ever listed
# projects/*/*.jsonl - so every token an agent spent was missing from Burn, the
# block and the graph, while the published SESSION figure beside them counted
# it. Bumping the version rescans from nothing, which is also what keeps the
# graph honest: folded into the old state, eight days of agent work would have
# landed as one sample's worth of new tokens - a spike to the top of the graph
# that the next eight minutes would be scaled against.
# 10: the 5.5 models priced (see PRICING). A line's cost is worked out once,
# as it is read, so the buckets already counted held every claude-opus-5-5
# reply at the default rate - and the block's cost is now on screen, in the
# burn square's border. Bumping the version recosts eight days from the
# transcripts.
# 11: priced as Claude Code prices a reply (2.9.2) - its one-hour cache writes
# at twice the input rate, the advisor's own call counted and costed, its
# rates table - and the context read off the reply's last turn. The same
# eight days of transcripts came to 30% more after than before.
# 12: the 5.6 models priced (2.9.6). Opus 5.6 went at the default rate: its
# replies read half as much again as they cost.
# 13: a reply found in several transcripts is counted once (2.9.8). Branching
# a conversation copies its history to a new transcript, replies and their
# hours included, and every copy was added up: one reply in fifteen over eight
# days, but whole blocks at twice what they had spent - and in the graph a
# spike the moment the copy landed. A bucket now keeps which replies it has
# counted (see IDS).
STATE_VERSION = 13

# What a reply costs at API prices, priced the way Claude Code prices its own
# (2.9.2): $ per million tokens - input, output, cache write at the
# five-minute TTL, cache write at the one-hour TTL, cache read - copied from
# the model catalog in the Claude Code 2.1.330 binary (2026-11-22), and in
# agreement with the claude-api skill's table (cached 2026-11-03). Edit here
# if a rate changes - nothing else reads these numbers. A new model is paid
# here too, with STATE_VERSION raised so the history is costed again.
#
# The 5.6 rows are the pricing page's (2026-12-23). The other rows agree with
# it too, bar those it no longer lists: Claude 3, and fast mode on Opus 4.6 to
# 4.8. What Claude Code 2.1.357 says a session on Opus 5.6 cost
# (lastModelUsage in ~/.claude.json) is what this table makes it. Every row
# read against the page again on 2026-12-25: no change.
#
# Until 2.9.2 this was input and output only, the writes at 1.25 times the
# input and the reads at a tenth, with exceptions. Three things were wrong
# with that, measured over eight days of transcripts: Claude Code writes its
# cache at the one-hour TTL (99% of the tokens written), which costs twice the
# input and not 1.25 times; Sonnet 5.5 reads at $0.10, not a tenth of $2; and
# Opus 5.5 in fast mode reads at $0.40, not $0.20.
PRICING = {
    "claude-3-5-haiku":  (0.8,   4.0,   1.0,    1.6,  0.08),
    "claude-haiku-4-5":  (1.0,   5.0,   1.25,   2.0,  0.1),
    "claude-haiku-5-5":  (0.1,   0.5,   0.125,  0.2,  0.01),
    "claude-3-5-sonnet": (3.0,  15.0,   3.75,   6.0,  0.3),
    "claude-3-7-sonnet": (3.0,  15.0,   3.75,   6.0,  0.3),
    "claude-sonnet-4":   (3.0,  15.0,   3.75,   6.0,  0.3),
    "claude-sonnet-4-0": (3.0,  15.0,   3.75,   6.0,  0.3),
    "claude-sonnet-4-5": (3.0,  15.0,   3.75,   6.0,  0.3),
    "claude-sonnet-4-6": (3.0,  15.0,   3.75,   6.0,  0.3),
    "claude-sonnet-5":   (2.0,  10.0,   2.5,    4.0,  0.2),
    "claude-sonnet-5-5": (2.0,  10.0,   2.5,    4.0,  0.1),
    "claude-sonnet-5-6": (2.0,  10.0,   2.5,    4.0,  0.1),
    "claude-opus-4":     (15.0, 75.0,  18.75,  30.0,  1.5),
    "claude-opus-4-0":   (15.0, 75.0,  18.75,  30.0,  1.5),
    "claude-opus-4-1":   (15.0, 75.0,  18.75,  30.0,  1.5),
    "claude-opus-4-5":   (5.0,  25.0,   6.25,  10.0,  0.5),
    "claude-opus-4-6":   (5.0,  25.0,   6.25,  10.0,  0.5),
    "claude-opus-4-7":   (5.0,  25.0,   6.25,  10.0,  0.5),
    "claude-opus-4-8":   (5.0,  25.0,   6.25,  10.0,  0.5),
    "claude-opus-5":     (5.0,  25.0,   6.25,  10.0,  0.5),
    "claude-opus-5-5":   (4.0,  20.0,   5.0,    8.0,  0.2),
    "claude-opus-5-6":   (4.0,  20.0,   5.0,    8.0,  0.2),
    "claude-fable-5":    (10.0, 50.0,  12.5,   20.0,  1.0),
    "claude-fable-5-1":  (10.0, 50.0,  12.5,   20.0,  0.25),
    "claude-fable-5-2":  (8.0,  40.0,  10.0,   16.0,  0.2),
    "claude-mythos-5":   (10.0, 50.0,  12.5,   20.0,  1.0),
    "claude-mythos-5-1": (10.0, 50.0,  12.5,   20.0,  0.25),
    "claude-mythos-5-2": (8.0,  40.0,  10.0,   16.0,  0.2),
}
# A model the table does not know is priced as Claude Code prices one: at the
# $5 / $25 tier.
DEFAULT_PRICE = PRICING["claude-opus-5"]
# Fast mode runs the same model at premium rates. Claude Code turns it on with
# /fast and writes `speed` into each message's usage block, so it is known per
# line; Claude Code's own fast rates, the cache read included. Any other model
# in fast mode keeps its standard rates.
FAST_PRICING = {
    "claude-opus-4-6":   (30.0, 150.0, 37.5,  60.0,  3.0),
    "claude-opus-4-7":   (30.0, 150.0, 37.5,  60.0,  3.0),
    "claude-opus-4-8":   (10.0,  50.0, 12.5,  20.0,  1.0),
    "claude-opus-5":     (10.0,  50.0, 12.5,  20.0,  1.0),
    "claude-opus-5-5":   (8.0,   40.0, 10.0,  16.0,  0.4),
    "claude-opus-5-6":   (8.0,   40.0, 10.0,  16.0,  0.4),
    "claude-fable-5-2":  (16.0,  80.0, 20.0,  32.0,  0.4),
    "claude-mythos-5-2": (16.0,  80.0, 20.0,  32.0,  0.4),
}
# Haiku 5.5 past 100K tokens of prompt - input, cache read and cache writes
# of the reply together, as Claude Code counts it.
LONG_PROMPT = {"claude-haiku-5-5": (100000, (0.5, 2.5, 0.625, 1.0, 0.05))}
# US-only inference (`inference_geo` "us") costs a tenth more, every token;
# a web search a cent a request, beside the tokens.
US_ONLY = 1.1
WEB_SEARCH = 0.01
# A model id with its date: claude-sonnet-4-5-20250929 is priced as
# claude-sonnet-4-5, and claude-opus-4-20250514 as claude-opus-4.
_DATED = re.compile(r"-\d{8}$")

# Bucket fields, in the order they are stored. A list rather than a dict per
# minute: there are thousands of them and the state file is rewritten often.
#
# COST is in micro-dollars, worked out line by line as the transcripts are
# read. It has to be, because a five-hour block is not one model: these
# transcripts mix opus-5, opus-4-8 and sonnet-5, and sonnet-5 costs $2/$10
# against opus's $5/$25. Costing the whole block at whichever model spoke last
# - which is what this did - was wrong by up to 2.5x whenever a block mixed
# them. At the line, the model and the speed are both known.
IN, OUT, CREAD, CWRITE, MSGS, COST = range(6)
FIELDS = 6
# After those numbers, which replies they are made of: the last ID_TAIL
# characters of each one's id, run together (2.9.8, see STATE_VERSION 13).
# A copied reply keeps the hour it was made at - 466 out of 466 - so it is
# looked for in its own minute, among a handful, and forgotten with it; the
# end of an id is its random part, the start is a date. One string and not a
# list: the file is rewritten every SAVE_SECONDS, and a list took twice the
# room.
IDS = FIELDS
ID_TAIL = 6

# A session's own row: new tokens, when it was last seen, its latest context
# reading, and the largest that reading has been. Read by position like the
# buckets, so its length is checked in _usable.
SESSION_FIELDS = 4


def _short_model(name):
    """"claude-opus-5" -> "opus-5". The vendor prefix is not news here."""
    if not name:
        return ""
    for prefix in ("claude-", "anthropic."):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name


# The state as it was last read, behind the identity of the file it came
# from: (st_ino, st_mtime_ns, st_size), state.
#
# The document runs to fifty kilobytes and a scan only rewrites it every
# REFRESH_SECONDS, while the daemon draws a frame several times a second -
# so parsing it again per frame spent 0.51ms of a 7.6ms frame arriving at the
# object already in hand. Held behind the file's own identity rather than a
# timer of its own: a state written by another process - the one-shot helper
# the wallpaper falls back to, or a second daemon during an install - is a
# different (inode, mtime, size) and is read on the very next frame. The stat
# is taken from the open descriptor, so what it describes is exactly what is
# about to be parsed, whatever lands in between.
#
# An identity of None is a state no file holds, because it could not be
# written (2.9.9): kept in hand until a save goes through. Dropped until then,
# it left every frame to start from nothing where no older file was there to
# read - a first start or a new STATE_VERSION, on a full disk or a directory
# that takes no writing - and to read every transcript whole, five times a
# second.
_CACHED_STATE = None


def _usable(state):
    """Whether a parsed document is this module's state and not merely valid
    JSON.

    The version stamp is not enough on its own. Everything downstream indexes
    into these parts without looking - `int(key)` over the bucket names in two
    places, `row[3]` over a session's list - so a document of the right version
    and the wrong shape does not degrade, it raises: collect() swallows it into
    an empty box and a line in frame.log per frame, and window_totals() on the
    command line simply fails. Checked here, once, where an unusable document
    becomes an empty one instead.

    Nothing this module writes can fail these tests; what can is a file that
    was truncated, hand-edited, or written by a version that is not this one.
    """
    if not isinstance(state, dict) or state.get("v") != STATE_VERSION:
        return False
    for name in ("files", "buckets", "meta", "sessions", "rate"):
        if not isinstance(state.get(name, {}), dict):
            return False
    buckets = state.get("buckets") or {}
    # The keys are minute numbers and are read back as integers; the rows are
    # FIELDS numbers and the ids, and are read by position.
    for key, row in buckets.items():
        if not key.lstrip("-").isdigit():
            return False
        if not isinstance(row, list) or len(row) <= IDS or not isinstance(row[IDS], str):
            return False
    # A session's row is four fields and is also read by position - _scan
    # assigns row[2] and row[3] on a session it has seen before, so a short
    # row raises there rather than here.
    for row in (state.get("sessions") or {}).values():
        if not isinstance(row, list) or len(row) < SESSION_FIELDS:
            return False
    return True


def _load_state():
    global _CACHED_STATE
    if _CACHED_STATE is not None and _CACHED_STATE[0] is None:
        return _CACHED_STATE[1]
    try:
        with open(STATE_PATH) as fh:
            st = os.fstat(fh.fileno())
            key = (st.st_ino, st.st_mtime_ns, st.st_size)
            if _CACHED_STATE is not None and _CACHED_STATE[0] == key:
                return _CACHED_STATE[1]
            state = json.load(fh)
        if _usable(state):
            _CACHED_STATE = (key, state)
            return state
    except (OSError, ValueError):
        pass
    _CACHED_STATE = None
    return {"v": STATE_VERSION, "updated": 0.0, "files": {}, "buckets": {},
            "meta": {}, "sessions": {}, "rate": {}}


def _save_state(state):
    # The temporary file carries the pid. A single shared name is not atomic
    # at all when several processes save at
    # once: both open it, their output interleaves, and os.replace publishes
    # the mixture - which fails to parse on the next read, so the state is
    # thrown away and every transcript is scanned again from the beginning.
    # dumps() then one write(), rather than dump() straight to the file:
    # json.dump feeds the encoder a file object, which takes it off the C
    # encoder and onto the Python one - it then writes the document a fragment
    # at a time, ten thousand write() calls for this state. Measured at 12.6ms
    # against 0.4ms, on a file rewritten every second.
    global _CACHED_STATE
    tmp = "%s.%d.tmp" % (STATE_PATH, os.getpid())
    try:
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        with open(tmp, "w") as fh:
            fh.write(json.dumps(state, separators=(",", ":")))
        _replace(tmp, STATE_PATH)
        # What was just written is what is in hand, so the next frame reads it
        # off this rather than parsing back the document this process produced.
        st = os.stat(STATE_PATH)
        _CACHED_STATE = ((st.st_ino, st.st_mtime_ns, st.st_size), state)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        # Said when it starts, not at every try.
        if _CACHED_STATE is None or _CACHED_STATE[0] is not None:
            log("the scan could not be saved, kept in memory: %r" % exc)
        _CACHED_STATE = (None, state)


def flush():
    """Write the state a resident caller holds and has not saved yet.

    The window saves every SAVE_SECONDS rather than every frame, so closing it
    used to drop up to that much counting - reconstructible from the
    transcripts, and accepted as the price of the interval, but a close is the
    one moment the loss is certain and entirely avoidable. Called once, on the
    way out; nothing is written if nothing moved since the last save.
    """
    if _CACHED_STATE is None:
        return
    state = _CACHED_STATE[1]
    if state.get("updated", 0) > state.get("saved", 0):
        state["saved"] = time.time()
        _save_state(state)


def _parse_timestamp(text):
    """The ISO-8601 UTC stamp Claude Code writes, as a unix time."""
    if not text or not isinstance(text, str):
        return None
    try:
        # "2026-09-09T03:13:43.829Z" - fromisoformat wants +00:00 for the Z.
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        import datetime
        return datetime.datetime.fromisoformat(text).timestamp()
    except (ValueError, TypeError):
        return None


# How much of a transcript is held in memory at once. The whole remainder of
# the file used to be read in one go and decoded to text before a single line
# was looked at: measured 2026-09-22 on 28MB of transcripts, a first scan took
# 117ms and 42.3MB of peak memory, which a resident window keeps as heap for
# the rest of its life. A megabyte at a time, lines filtered as bytes: 76ms
# and 4.7MB, the same buckets to the token (checked at 64KB, 256KB, 1MB, 4MB).
# Nothing that carries a usage block comes near this size - a reply is capped
# far below it - so a line longer than a whole chunk is a tool result or a
# pasted image, and is stepped over rather than held.
SCAN_CHUNK = 1 << 20


def _usage_lines(fh, pos, skipping, where):
    """The complete lines from `pos` on that mention "usage", as bytes.

    Read a chunk at a time and filtered before anything is decoded. A line
    still being written has no newline yet: it is left for the next scan,
    exactly as before. `skipping` says the read starts inside a line longer
    than a chunk, which is dropped up to its newline.

    Where the next read should start is left in `where` as [offset, skipping]
    once the generator is exhausted.
    """
    fh.seek(pos)
    while True:
        raw = fh.read(SCAN_CHUNK)
        if not raw:
            break
        start = 0
        if skipping:
            newline = raw.find(b"\n")
            if newline < 0:
                if len(raw) < SCAN_CHUNK:
                    break                        # the long line is still growing
                pos += len(raw)
                continue
            start, skipping = newline + 1, False
        cut = raw.rfind(b"\n")
        if cut >= start:
            for line in raw[start:cut].split(b"\n"):
                if b'"usage"' in line:
                    yield line
            pos += cut + 1
        elif start == 0 and len(raw) == SCAN_CHUNK:
            pos += len(raw)                      # one line longer than a chunk
            skipping = True
        else:
            pos += start
        if len(raw) < SCAN_CHUNK:
            break
        fh.seek(pos)
    where[:] = [pos, skipping]


# Which transcripts exist is re-listed once a second, not every frame: the
# listing is some thirty listdir() calls over the project tree, half of what a
# scan cost, and it only changes when a session or a subagent starts. What
# is *in* the files known already is still checked every scan (a stat each),
# so a reply lands in Burn as fast as before; only the first line of a new
# transcript can be up to this late. Measured 2026-09-28: 0.2 ms a frame.
LIST_TTL = 1.0
_LISTED = (-LIST_TTL, [])            # (monotonic time, paths)
# A transcript not written to for DORMANT_AFTER is looked at every
# DORMANT_EVERY rather than every frame. Measured 2026-10-16 with five
# sessions open: 140 transcripts listed, 5 of them written to in the last two
# minutes, and a stat of all 140 at 0.76 ms - half of what the scan cost a
# frame, spent finding, again, that last week's conversations had not moved.
# The price is a conversation taken up again after a pause: its first reply
# lands in Burn up to DORMANT_EVERY late, as a new transcript's first line is
# up to LIST_TTL late. A file being written to is still read every frame.
DORMANT_AFTER = 120.0
DORMANT_EVERY = 2.0
_DORMANT = {}                        # path -> monotonic time of its next look


def _transcripts():
    global _LISTED
    now = time.monotonic()
    if now - _LISTED[0] < LIST_TTL:
        return _LISTED[1]
    projects = os.path.join(CLAUDE_DIR, "projects")
    transcripts = []
    for project in _listdir(projects, ""):
        for entry in _listdir(project, ""):
            if entry.endswith(".jsonl"):
                transcripts.append(entry)
            else:
                # A session's own directory, where its subagents keep their
                # transcripts. Only directories that have one are listed a
                # second time; tool-results/ and memory/ are not transcripts.
                transcripts.extend(_listdir(os.path.join(entry, "subagents"),
                                            ".jsonl"))
    _LISTED = (now, transcripts)
    return transcripts


# Bumped whenever a scan changes the buckets - a line counted, a minute
# pruned - which is what _blocks_for keys on.
_BUCKETS_GEN = 0


# The model on a line Claude Code writes itself, in a reply's place: an API
# error, a limit reached. Every count on it is zero. Taken for the latest
# reply until 2.9.9, it put "<synthetic>" where the model goes until the next
# one, which a limit reached puts hours away.
SYNTHETIC = "<synthetic>"


def _count(usage, key):
    """A token count as a non-negative int, whatever the line says."""
    value = usage.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def _id_tail(message_id):
    """What a bucket keeps of a reply's id: see IDS. "" for a line without
    one, which is always counted."""
    if not isinstance(message_id, str) or not message_id:
        return ""
    return message_id[-ID_TAIL:].rjust(ID_TAIL)


def _counted(held, tail):
    """Whether a bucket's ids already hold this one: see IDS."""
    return any(held.startswith(tail, i) for i in range(0, len(held), ID_TAIL))


def _scan(state, now):
    """Fold whatever is new in the transcripts into the per-minute buckets.

    Only the bytes past each file's stored offset are read, so the cost is set
    by how much has been written since the last scan rather than by how much
    history is on disk. A file that shrank or changed inode was rotated or
    replaced, and is read from the beginning again.
    """
    global _BUCKETS_GEN
    buckets = state["buckets"]
    files = state["files"]
    meta = state.get("meta") or {}
    cutoff = now - KEEP_DAYS * 86400
    seen = set()
    tick = time.monotonic()

    for path in _transcripts():
        if tick < _DORMANT.get(path, 0.0):
            seen.add(path)                # still listed: still there
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        seen.add(path)
        if now - st.st_mtime > DORMANT_AFTER:
            _DORMANT[path] = tick + DORMANT_EVERY
        else:
            _DORMANT.pop(path, None)
        # Nothing here can be inside the retention window, and nothing new has
        # been appended: skip without opening it.
        record = files.get(path)
        if st.st_mtime < cutoff and not record:
            continue
        offset = 0
        # The id of the last message counted in this file, carried across
        # reads: a message's lines are always consecutive, but a read stops at
        # the last complete line, which can fall in the middle of one - and
        # the rest of it arrives next time.
        last_id = None
        skipping = False
        if record and record.get("ino") == st.st_ino and record.get("size", 0) <= st.st_size:
            offset = record.get("offset", 0)
            last_id = record.get("last")
            skipping = bool(record.get("skip"))
            if offset == st.st_size:
                continue
        # Binary, so the stored offset means what it says. A text-mode file
        # only accepts seek() values that came from its own tell(), and a byte
        # count is not one of those - these transcripts are full of multi-byte
        # characters, and a seek landing inside one would corrupt the decode.
        where = [offset, skipping]
        try:
            fh = open(path, "rb", opener=_SHARED)
        except OSError:
            continue
        with fh:
            for line in _usage_lines(fh, offset, skipping, where):
                # Decoded one line at a time, and only the lines that can
                # count: the rest of the file never becomes text at all.
                try:
                    entry = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    continue
                # Everything a line contributes is worked out before anything
                # is added: until 2026-09-28 a line of an unexpected shape
                # ("input_tokens": "7", a timestamp that is not a string)
                # raised half-way, after its bucket had been added to and
                # before the file's offset was stored - so the same line was
                # counted again on every frame, for ever.
                if not isinstance(entry, dict):
                    continue
                message = entry.get("message")
                if not isinstance(message, dict):
                    continue
                usage = message.get("usage")
                if not isinstance(usage, dict):
                    continue
                # One reply, counted once. Claude Code writes a line per content
                # block and repeats the whole usage block on each, so adding them
                # up charges a reply as many times as it had blocks. The lines of
                # a message are consecutive and carry identical figures, so the
                # previous id is all that has to be remembered. A line with no id
                # is always counted - two of those in a row are two messages, not
                # one repeated.
                message_id = message.get("id")
                if message_id is not None and message_id == last_id:
                    continue
                last_id = message_id
                stamp = _parse_timestamp(entry.get("timestamp"))
                if stamp is None or stamp < cutoff:
                    continue
                key = str(int(stamp // 60))
                model = message.get("model")
                model = model if isinstance(model, str) else ""
                speed = usage.get("speed")
                speed = speed if isinstance(speed, str) else ""
                # The advisor's tokens included, and the context the reply
                # ended on: see _reading.
                counts, cost, context = _reading(usage, model, speed)
                # Read here for the same reason: a sessionId that is a list
                # raised below, as a key, once the bucket was added to (2.9.6).
                sid = _text(entry.get("sessionId"))
                # The same reply in another transcript: a conversation that was
                # branched, a project's folder that was renamed, a transcript
                # written anew. Spent once, so counted once (2.9.8); what it
                # says of the conversation it is in - the context, the model -
                # is still read below.
                slot = buckets.get(key)
                if slot is None:
                    slot = buckets[key] = [0] * FIELDS + [""]
                tail = _id_tail(message_id)
                spent = not (tail and _counted(slot[IDS], tail))
                if spent:
                    slot[IDS] += tail
                    _BUCKETS_GEN += 1
                    slot[IN] += counts[IN]
                    slot[OUT] += counts[OUT]
                    slot[CREAD] += counts[CREAD]
                    slot[CWRITE] += counts[CWRITE]
                    slot[MSGS] += 1
                    slot[COST] += cost
                # Per-session totals for the block, so a session's row can show
                # how much of the work is actually its own.
                # A subagent's lines carry its parent's sessionId. Its tokens
                # are that session's spend and are added to it; its context and
                # its model are not the session's, and taken as such they would
                # swap the session's bar for the agent's context and the header's
                # model for whatever the agent runs on.
                sidechain = bool(entry.get("isSidechain"))
                if sid:
                    by_session = state.setdefault("sessions", {})
                    row = by_session.get(sid)
                    if not row or len(row) != 4:
                        row = [0, 0.0, 0, 0]
                        by_session[sid] = row
                    if spent:
                        row[0] += _new([counts[IN], counts[OUT], 0, counts[CWRITE], 0])
                    row[1] = max(row[1], stamp)
                    # How much the session was carrying when this message went
                    # out: everything that entered the model, whether it was sent
                    # again or read back from cache. That is the context, and
                    # watching it is watching it fill up and drop at a compaction.
                    #
                    # A zero is not a measurement: it comes from a synthetic
                    # entry - a limit notice, an API error - whose usage block is
                    # all zeroes, and it would read as a conversation that had
                    # just been compacted away to nothing.
                    if context and not sidechain:
                        row[2] = context
                        row[3] = max(row[3], context)
                # The most recent line wins: this is "what am I running right now".
                # Of the replies a model made: see SYNTHETIC.
                if (stamp >= meta.get("at", 0) and not sidechain
                        and model != SYNTHETIC):
                    meta = {
                        "at": stamp,
                        "model": model,
                        "effort": _text(entry.get("effort")),
                        "speed": speed,
                        "version": _text(entry.get("version")),
                    }
        files[path] = {"ino": st.st_ino, "size": st.st_size,
                       "offset": where[0], "last": last_id}
        if where[1]:
            files[path]["skip"] = True

    for path in [p for p in files if p not in seen]:
        del files[path]
    for path in [p for p in _DORMANT if p not in seen]:
        del _DORMANT[path]
    old = [k for k in buckets if int(k) * 60 < cutoff]
    for key in old:
        del buckets[key]
    if old:
        _BUCKETS_GEN += 1
    by_session = state.get("sessions") or {}
    for sid in [k for k, v in by_session.items() if v[1] < cutoff]:
        del by_session[sid]
    state["meta"] = meta


def _sample_rate(state, buckets, now):
    """Append one point to the rate graph, and return the whole series.

    The rate is the change in the running token total since the last sample,
    divided by the time between them - the same way a network graph is built -
    then smoothed. Called once per scan (see REFRESH_SECONDS).
    """
    import math
    rate = state.get("rate")
    if not isinstance(rate, dict):
        rate = {}
        state["rate"] = rate
    total = sum(_new(slot) for slot in buckets.values())
    last_at = rate.get("at") or 0.0
    last_total = rate.get("total")
    series = rate.get("series") or []

    dt = now - last_at
    if last_total is None or dt <= 0 or dt > 300:
        # First run, or a gap long enough that a rate across it would be
        # meaningless (the machine was asleep, or the wallpaper was not
        # drawing). Start again from here rather than draw one huge spike.
        rate.update({"at": now, "total": total, "ema": 0.0, "series": series})
        return series
    instant = max(0.0, (total - last_total)) / dt * 60.0
    ema = float(rate.get("ema") or 0.0)
    alpha = 1.0 - math.exp(-dt / RATE_TAU_SECONDS)
    ema += alpha * (instant - ema)
    if ema < RATE_FLOOR:
        ema = 0.0                    # see RATE_FLOOR: silence has to be reachable
    series = (series + [round(ema, 1)])[-RATE_SAMPLES:]
    rate.update({"at": now, "total": total, "ema": ema, "series": series})
    return series


def _blocks(buckets):
    """The five-hour windows, oldest first, as (start, end_of_activity, totals).

    A block opens on a message and runs five hours; the first message after it
    expires opens the next one. That is the window Claude Code's own limits are
    measured over.
    """
    if not buckets:
        return []
    out = []
    start = None
    totals = None
    last = None
    for key in sorted(buckets, key=int):
        stamp = int(key) * 60
        slot = buckets[key]
        if start is None or stamp >= start + BLOCK_SECONDS:
            if start is not None:
                out.append((start, last, totals))
            start = stamp
            totals = [0] * FIELDS
        for i in range(FIELDS):
            totals[i] += slot[i]
        last = stamp
    if start is not None:
        out.append((start, last, totals))
    return out


# The last answer _blocks gave, with the state it was worked out from:
# (state, _BUCKETS_GEN at the time, blocks).
_CACHED_BLOCKS = None


def _blocks_for(state):
    """_blocks() over a state's buckets, folded again only once a scan has
    changed one.

    Walking a retention window of buckets costs 0.37ms, and between two scans
    it walks the same buckets to the same answer - the second-largest thing a
    frame spent on this box after parsing the document itself. Keyed on the
    state object *and* _BUCKETS_GEN. Not on how many buckets there are: a scan
    adds to the minute already there as often as it opens a new one, so a
    block's totals would hold still for up to a minute. Nor on the state's
    "updated", which was the key until 2026-09-28: it moves on every scan and
    the window scans every frame, so the cache never hit.
    """
    global _CACHED_BLOCKS
    if (_CACHED_BLOCKS is not None and _CACHED_BLOCKS[0] is state
            and _CACHED_BLOCKS[1] == _BUCKETS_GEN):
        return _CACHED_BLOCKS[2]
    out = _blocks(state.get("buckets") or {})
    _CACHED_BLOCKS = (state, _BUCKETS_GEN, out)
    return out


def _new(totals):
    """Tokens sent and generated, excluding cache reads."""
    return totals[IN] + totals[OUT] + totals[CWRITE]


def _rates(model, speed, prompt=0):
    """(input, output, five-minute write, one-hour write, cache read), in $
    per million tokens, for `model` at `speed` and a prompt of `prompt`
    tokens - see PRICING."""
    key = model if model in PRICING else _DATED.sub("", model)
    if speed == "fast" and key in FAST_PRICING:
        return FAST_PRICING[key]
    long = LONG_PROMPT.get(key)
    if long and prompt > long[0]:
        return long[1]
    return PRICING.get(key, DEFAULT_PRICE)


def _tokens(block):
    """A usage block's - or one of its iterations' - four counts, in the
    order of the bucket fields, each a non-negative int whatever it says."""
    return [_count(block, "input_tokens"), _count(block, "output_tokens"),
            _count(block, "cache_read_input_tokens"),
            _count(block, "cache_creation_input_tokens")]


def _block_cost(block, counts, model, speed, geo):
    """What one block of `counts` cost, in micro-dollars (tokens times $ per
    million): Claude Code's own sum. The writes it says were made at the
    one-hour TTL - no more than it wrote - at that rate, every other write at
    the five-minute one, and the whole a tenth dearer for US-only inference."""
    tokens_in, tokens_out, read, written = counts
    created = block.get("cache_creation")
    hour = min(_count(created, "ephemeral_1h_input_tokens"), written) \
        if isinstance(created, dict) else 0
    rates = _rates(model, speed, tokens_in + read + written)
    cost = (tokens_in * rates[0] + tokens_out * rates[1]
            + (written - hour) * rates[2] + hour * rates[3] + read * rates[4])
    return cost * US_ONLY if geo == "us" else cost


def _is_count(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and value >= 0


# Iterations that are not the conversation's own turn: the advisor's, and a
# server-side compaction. What Claude Code leaves out when it finds the
# context a reply ended on (2.1.330).
_ASIDE = ("advisor_message", "compaction")


def _reading(usage, model, speed):
    """(counts, cost in micro-dollars, context) of one reply's usage block.

    A reply that consulted the advisor (Claude Code's server-side advisor
    tool) itemizes it under `usage.iterations`: the turn before the advice
    and the turn after are `message` entries, summed at the top level, and
    the advisor's own call is an `advisor_message` entry with its own model -
    which the top level leaves out. A consultation sends the advisor hundreds
    of thousands of tokens, and none of them were counted here until 2.9.2.
    They are now added to the counts and costed at the advisor model's
    rates, as Claude Code adds them to its own cost.

    The context is the window the reply ended on, which Claude Code takes
    from the last iteration that is the conversation's own (a `message` or a
    `fallback_message` with four counts and something in them) and from the
    top level otherwise. Summed over both turns, the top level read twice the
    context after every consultation: 295K tokens too many on average.
    """
    counts = _tokens(usage)
    geo = usage.get("inference_geo")
    cost = _block_cost(usage, counts, model, speed, geo)
    server = usage.get("server_tool_use")
    if isinstance(server, dict):
        cost += _count(server, "web_search_requests") * WEB_SEARCH * 1e6
    context = counts[IN] + counts[CREAD] + counts[CWRITE]
    steps = usage.get("iterations")
    if isinstance(steps, list) and steps:
        last = None
        for step in steps:
            kind = step.get("type") if isinstance(step, dict) else None
            if kind == "advisor_message":
                extra = _tokens(step)
                adviser = step.get("model")
                cost += _block_cost(step, extra,
                                    adviser if isinstance(adviser, str) else model, "", geo)
                counts = [a + b for a, b in zip(counts, extra)]
            if kind not in _ASIDE:
                last = step
        keys = ("input_tokens", "output_tokens", "cache_read_input_tokens",
                "cache_creation_input_tokens")
        if (context and isinstance(last, dict)
                and last.get("type") in ("message", "fallback_message")
                and all(_is_count(last.get(k)) for k in keys)):
            window = int(last["input_tokens"] + last["cache_read_input_tokens"]
                         + last["cache_creation_input_tokens"])
            if window > 0:
                context = window
    return counts, round(cost), context


def _cost(totals):
    """Micro-dollars back to dollars."""
    return totals[COST] / 1e6


class _QuotaUnavailable(Exception):
    """The endpoint declined. Carries its Retry-After, when it sent one."""

    def __init__(self, retry_after=None, status=None):
        Exception.__init__(self)
        self.retry_after = retry_after
        # Only so the log can say which refusal it was. A 429 and a 401 want
        # very different things done about them, and until 2026-09-22 nothing
        # anywhere wrote down which one had happened.
        self.status = status


def _retry_after_seconds(header):
    """`Retry-After` as a number of seconds, or None.

    The RFC allows two forms and the endpoint may send either: a count of
    seconds, or an HTTP date. Only the first was read until 2026-09-22, so a
    date - the form a proxy in front of the endpoint is most likely to add -
    was discarded and the blind ladder used instead.
    """
    if not header:
        return None
    header = header.strip()
    try:
        return max(0.0, float(header))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime
        when = parsedate_to_datetime(header)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:
        return None
    try:
        return max(0.0, when.timestamp() - time.time())
    except (OverflowError, OSError, ValueError):
        return None


def _token_expires_at():
    """When Claude Code's access token stops being accepted, as a unix time,
    or None if that cannot be read.

    Only the expiry is read here - never the token, which is opened in one
    place (fetch_quota) and goes to one place (an Authorization header).

    It matters because nothing renews that token unless Claude Code is
    running: its supervisor schedules a proactive refresh every eight hours
    and exits five seconds after the last session closes ("idle 5s with no
    clients - exiting"). So a desktop left alone overnight wakes up with a
    token the endpoint will refuse, and the published figures stop being
    refreshable rather than merely late.
    """
    try:
        doc = _json_by_stat(os.path.join(CLAUDE_DIR, ".credentials.json"))
        oauth = (doc or {}).get("claudeAiOauth") or {}
        stamp = float(oauth.get("expiresAt") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if not stamp:
        return None
    # Written in milliseconds, like every other timestamp Claude Code stores.
    return stamp / 1000.0 if stamp > 1e12 else stamp


def _read_token():
    """(access token, plan) from Claude Code's own credential store.

    Returned to the one caller that needs it and never stored anywhere else.
    """
    doc = _json_by_stat(os.path.join(CLAUDE_DIR, ".credentials.json"))
    oauth = (doc if isinstance(doc, dict) else {}).get("claudeAiOauth") or {}
    return oauth.get("accessToken"), oauth.get("subscriptionType") or ""


def _money(block):
    """`{"amount_minor": 37, "currency": "EUR", "exponent": 2}` -> (0.37, "EUR").

    The endpoint states money in minor units with the exponent beside it, so
    the division is the payload's own and not a guess about the currency:
    a yen amount comes with exponent 0 and must not be divided by a hundred.
    """
    try:
        minor = float(block["amount_minor"])
        exponent = int(block.get("exponent") or 0)
    except (KeyError, TypeError, ValueError):
        return None, ""
    return minor / (10.0 ** exponent), block.get("currency") or ""


def _credits(payload):
    """What the extra-usage credits have cost so far, or None.

    Credits are what a full weekly limit spends instead of refusing the
    request, so this figure is the only one in the box that says what the
    week has actually cost in money rather than in percent - and the one
    nothing on disk knows, since Claude Code never writes it down.

    The payload says it twice, like the windows above: `spend` carries the
    money with its currency and its exponent, and `extra_usage` says the same
    amount in minor units with `decimal_places` beside it. Observed agreeing
    (both in hundredths of a euro); `spend` is read first
    because it is the block the endpoint's own dialog reads, and the other is
    the fallback for a version that sends only that one.

    `enabled` and `reason` come with them, and they are not decoration: at the
    wall the question is not only how much of the balance is left but whether it
    can still be spent. Observed 2026-09-22 with credits short of their ceiling
    and `enabled` false beside them, `disabled_reason` "out_of_credits" - a
    balance that looks spendable and is not. Read by credits_title and
    extra_text in frame.py, and by the notifications in box.py.
    """
    spend = payload.get("spend")
    if isinstance(spend, dict) and isinstance(spend.get("used"), dict):
        used, currency = _money(spend["used"])
        if used is not None:
            limit, _ = _money(spend.get("limit") or {})
            return {"used": used, "limit": limit, "currency": currency,
                    "enabled": _enabled(spend.get("enabled")),
                    "reason": spend.get("disabled_reason") or ""}
    extra = payload.get("extra_usage")
    if isinstance(extra, dict) and extra.get("used_credits") is not None:
        try:
            scale = 10.0 ** int(extra.get("decimal_places") or 0)
            used = float(extra["used_credits"]) / scale
            limit = extra.get("monthly_limit")
            limit = float(limit) / scale if limit is not None else None
        except (TypeError, ValueError):
            return None
        return {"used": used, "limit": limit,
                "currency": extra.get("currency") or "",
                "enabled": _enabled(extra.get("is_enabled")),
                "reason": extra.get("disabled_reason") or ""}
    return None


def _enabled(value):
    """A published on/off, or None where the payload did not say.

    Three-valued on purpose. The Extra meter writes "off" on a false and
    the balance on a true, and a version of the payload that carries neither
    `enabled` nor `is_enabled` must not be read as "off" - that would put the
    word on the one screen where it is a decision, at the wall, on no evidence
    at all.
    """
    return None if value is None else bool(value)


def fetch_quota():
    """The published quota, straight from the endpoint. Blocks on the network.

    Only ever called from refresh_quota_async's detached child - a frame that
    waited on this would freeze the wallpaper for as long as the request took.
    """
    import urllib.error
    import urllib.request

    token, plan = _read_token()
    if not token:
        return None
    request = urllib.request.Request(QUOTA_URL, headers={
        "Content-Type": "application/json",
        "User-Agent": "batmonitor (claude-code usage box)",
        "anthropic-beta": QUOTA_BETA,
    })
    # The token is for this host and no other: urllib carries `headers` along
    # a redirect, wherever it leads, and leaves this one behind (2.9.6).
    request.add_unredirected_header("Authorization", "Bearer %s" % token)
    try:
        with urllib.request.urlopen(request, timeout=QUOTA_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        # 429 usually carries how long to wait; anything else backs off too,
        # since a failing endpoint is not helped by being asked again sooner.
        header = exc.headers.get("Retry-After") if exc.headers else None
        raise _QuotaUnavailable(_retry_after_seconds(header), exc.code)
    return _quota_from_payload(payload, plan, time.time())


def _quota_from_payload(payload, plan, at):
    """The endpoint's answer as this module keeps it - from the endpoint
    itself, or from the copy Claude Code leaves in ~/.claude.json."""
    # The payload says the same thing twice: a block per window carrying
    # `utilization`, and a `limits` list carrying `percent` per kind. The list
    # is what `/usage` reads - it is the one that also says which limit is
    # active and how severe it is - so it wins, and the blocks are the
    # fallback for an account or a version that sends only those. Observed
    # agreeing to the point (43.0 against 43); they are read in this order so
    # that if they ever diverge, the box shows what `/usage` shows.
    limits = {}
    for entry in payload.get("limits") or []:
        if isinstance(entry, dict) and entry.get("kind"):
            limits[entry["kind"]] = entry

    def window(name, kind):
        entry = limits.get(kind)
        if isinstance(entry, dict) and entry.get("percent") is not None:
            return {"percent": entry["percent"],
                    "resets_at": _parse_timestamp(entry.get("resets_at")),
                    "severity": entry.get("severity") or "",
                    "active": bool(entry.get("is_active"))}
        block = payload.get(name)
        if not isinstance(block, dict) or block.get("utilization") is None:
            return None
        return {"percent": block.get("utilization"),
                "resets_at": _parse_timestamp(block.get("resets_at")),
                "severity": "", "active": False}

    return {"at": at, "plan": plan, "wait": 0, "retry_at": 0,
            "credits": _credits(payload),
            "five_hour": window("five_hour", "session"),
            "seven_day": window("seven_day", "weekly_all"),
            "opus": window("seven_day_opus", "weekly_opus"),
            "sonnet": window("seven_day_sonnet", "weekly_sonnet")}


# The refreshers this process has started and not yet reaped. A one-shot
# caller exits long before its child does, and the orphan is reaped by init;
# the resident window never exits, so every child it spawns stays a zombie
# until it is waited for. Measured 2026-09-22 on the running window: twelve
# `<defunct>` children after twelve minutes, one per refresh, for ever.
_CHILDREN = set()
# Whether the missing login has been mentioned. Once per process.
_NO_LOGIN_SAID = False
# The expiry of the last token said to have run out, so that one is said
# once and the next one - renewed, then run out again - is said too.
_EXPIRED_SAID = None


def reap_children():
    """Wait for whichever refreshers have finished, without blocking.

    Only the pids this module started: a waitpid(-1) here would also take the
    exit status of any child GLib or GTK is watching for itself.
    """
    for pid in list(_CHILDREN):
        if _finished(pid):
            _CHILDREN.discard(pid)


def _finished(pid):
    try:
        return os.waitpid(pid, os.WNOHANG)[0] != 0
    except ChildProcessError:
        return True                      # already reaped, or never ours


def _spawn_refresher():
    """The child that asks for the quota, as reap_children waits for it."""
    import sys
    return os.posix_spawnp(sys.executable, [sys.executable, __file__, "--refresh-quota"],
                           os.environ)


def refresh_quota_async():
    """Start a refresh in a process of its own and return immediately.

    The frame helper is a fresh process per frame with tens of milliseconds to
    live, so the request cannot happen inside it. A detached child does it and
    writes the cache; this frame draws the figures it already had, and the
    next frame after the child finishes picks up the new ones. The lock stops
    eight frames a second from starting eight requests.

    True when a request was started, False when there was a reason not to.
    """
    reap_children()
    try:
        age = time.time() - os.path.getmtime(QUOTA_LOCK)
        if -CLOCK_SLACK < age < QUOTA_LOCK_STALE:
            return False                 # a refresh is already running
    except OSError:
        pass
    # Still inside the pause a previous refusal asked for. No pause is longer
    # than QUOTA_BACKOFF_MAX: one that seems to be was set before the clock
    # went back.
    cached = _load_quota()
    pause = ((cached or {}).get("retry_at") or 0) - time.time()
    if 0 < pause <= QUOTA_BACKOFF_MAX:
        return False
    # The token has run out and nothing is renewing it, so the request would
    # be refused. Asking anyway would spend a process and a round trip per
    # interval to collect 401s; the figures are marked stale instead. This
    # rights itself on its own - the next Claude Code session renews the
    # token, the expiry moves into the future, and refreshes resume.
    #
    # Said once per token (2.9.5). It was the one reason not to ask that the
    # log never gave: a quota cache could be days old after a window had been
    # open, with no refusal logged, and nothing said whether a request had
    # gone out or why not.
    global _EXPIRED_SAID
    expires = _token_expires_at()
    if expires and time.time() >= expires:
        if _EXPIRED_SAID != expires:
            _EXPIRED_SAID = expires
            log("Claude login expired at %s - Session and Week wait for a "
                "Claude Code session to renew it"
                % time.strftime("%Y-%m-%d %H:%M", time.localtime(expires)))
        return False
    # No subscription login on this machine at all - Claude Code run with an
    # API key, or never logged in. There is nothing to ask with, so no child
    # and no request; until 2026-09-22 each attempt spawned one anyway, failed
    # on the missing file, and wrote a "refused" line to the log every time
    # the ladder came round. Said once instead; the box falls back to the
    # block worked out from the transcripts.
    global _NO_LOGIN_SAID
    if not os.path.exists(os.path.join(CLAUDE_DIR, ".credentials.json")):
        if not _NO_LOGIN_SAID:
            _NO_LOGIN_SAID = True
            log("no Claude login in %s - Session and Week are not published "
                "without one" % CLAUDE_DIR)
        return False
    # A credentials file with no subscription token in it - logged out, or one
    # holding only an MCP server's OAuth. The child would find nothing to ask
    # with and write nothing, no pause included, so the next frame would
    # start another: one Python process a frame (found in review, 2026-09-28).
    try:
        token = _read_token()[0]
    except (OSError, ValueError, AttributeError):
        token = None
    if not token:
        if not _NO_LOGIN_SAID:
            _NO_LOGIN_SAID = True
            log("no Claude subscription token in %s - Session and Week are "
                "not published without one" % CLAUDE_DIR)
        return False
    locked = False
    try:
        os.makedirs(os.path.dirname(QUOTA_PATH), exist_ok=True)
        with open(QUOTA_LOCK, "w") as fh:
            fh.write(str(os.getpid()))
        locked = True
        _CHILDREN.add(_spawn_refresher())
        return True
    except Exception:
        # The lock is the child's to clear, and there is no child: left in
        # place it held every refresh off for QUOTA_LOCK_STALE (2026-10-25).
        if locked:
            try:
                os.unlink(QUOTA_LOCK)
            except OSError:
                pass
        return False


def _write_quota(quota):
    tmp = "%s.%d.tmp" % (QUOTA_PATH, os.getpid())
    try:
        os.makedirs(os.path.dirname(QUOTA_PATH), exist_ok=True)
        with open(tmp, "w") as fh:
            fh.write(json.dumps(quota, separators=(",", ":")))    # see _save_state
        _replace(tmp, QUOTA_PATH)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# Where Claude Code keeps the last /usage answer it got for itself - the
# whole payload, as the endpoint sent it, under `cachedUsageUtilization`, with
# the moment it was fetched. It writes it only when someone types /usage
# (measured 2026-09-28: five days old on a machine used every day), so this is
# no substitute for asking. But when it is newer than what is in hand, it is a
# refresh that costs no request at all - the scarcest thing this project
# spends. Beside the rest of Claude Code's files when CLAUDE_CONFIG_DIR moves
# them, in $HOME otherwise.
CLAUDE_JSON = (os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".claude.json")
               if os.environ.get("CLAUDE_CONFIG_DIR")
               else os.path.expanduser("~/.claude.json"))
# The file is 75KB and Claude Code rewrites it for its own reasons all the
# time, so it is parsed only when it has changed, and not more often than
# this: about a millisecond, every ten seconds at worst.
ADOPT_TTL = 10.0
_ADOPT_SEEN = None                       # (mtime_ns, size) of the last read
_ADOPT_CHECKED = 0.0


def _adopt_cached_usage(quota, now):
    """The figures Claude Code fetched, if newer than `quota`; else None.
    Never raises: it runs outside collect()'s guard."""
    try:
        return _adopt(quota, now)
    except Exception:
        return None


def _adopt(quota, now):
    """_adopt_cached_usage's body.

    Written to the quota file like a refresh of our own, so that everything
    downstream - the age nudge_quota reads, the staleness mark - sees it as
    one. The pause a refusal asked for is kept: it is this module's standing
    with the endpoint, and Claude Code getting an answer says nothing about it.
    """
    global _ADOPT_SEEN, _ADOPT_CHECKED
    if _recent(_ADOPT_CHECKED, now, ADOPT_TTL):
        return None
    _ADOPT_CHECKED = now
    try:
        st = os.stat(CLAUDE_JSON)
    except OSError:
        return None
    seen = (st.st_mtime_ns, st.st_size)
    if seen == _ADOPT_SEEN:
        return None
    _ADOPT_SEEN = seen
    try:
        with open(CLAUDE_JSON, encoding="utf-8", opener=_SHARED) as fh:
            doc = json.load(fh)
        cached = doc["cachedUsageUtilization"]
        fetched = float(cached["fetchedAtMs"]) / 1000.0
        payload = cached["utilization"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    quota = quota or {}
    # Newer than ours, and not from the future: a clock that jumped would
    # otherwise pin a figure as fresh for as long as the jump. And recent:
    # "newer than ours" alone let a fresh state - a first run, or a record
    # holding nothing but a refusal's pause, whose `at` is 0 - adopt a figure
    # Claude Code fetched five days before and draw it as today's (found in
    # review, 2026-09-28).
    if (fetched <= (quota.get("at") or 0) or fetched > now + 60
            or now - fetched > QUOTA_STALE_AFTER):
        return None
    # The same account. One login per machine is the rule, but a switch of
    # account leaves the other one's figures in this file until the next
    # /usage, and they would be read as this one's.
    ours = (doc.get("oauthAccount") or {}).get("accountUuid")
    if ours and cached.get("accountUuid") and cached["accountUuid"] != ours:
        return None
    # The plan is only a label; with no credentials file to read it from -
    # none on this machine, or a logged-out one - the figures are still
    # worth taking. It raised here until 2026-09-28, which the guard around
    # this turned into never adopting (found in an ubuntu:24.04 container).
    plan = quota.get("plan")
    if not plan:
        try:
            plan = _read_token()[1]
        except (OSError, ValueError, AttributeError):
            plan = ""
    adopted = _quota_from_payload(payload, plan, fetched)
    adopted["wait"] = quota.get("wait") or 0
    adopted["retry_at"] = quota.get("retry_at") or 0
    _write_quota(adopted)
    log("quota taken from %s - Claude Code fetched it %ds ago, no request spent"
        % (CLAUDE_JSON, max(0, now - fetched)))
    return adopted


# Said once per process, not once per adoption: while a session works the
# figures arrive after every reply, and a line each would bury the refusals
# this log is kept for.
_LIVE_SAID = False


def _adopt_live(quota, now):
    """The session and week figures from Claude Code's status line, if newer
    than `quota`; else None. Never raises: it runs outside collect()'s guard."""
    try:
        return _live(quota, now)
    except Exception:
        return None


def _outdated(live, quota, now):
    """Whether the status line's reading was taken before the figures in hand,
    whatever its stamp says.

    Claude Code runs its status line on more than replies - a change of
    permission mode, a window reaching its reset - and hands it the figures
    of that session's own last reply. The stamp is the moment it ran: a
    session at rest since this morning, one shift+tab, and this morning's
    percentages came in as the newest (2.9.9; played with 2.1.358, 40% taken
    over the 80% another session had just been told).

    Within one window a percentage only climbs, and the next window resets
    later. So a lower one, or an earlier reset, is an older reading. A point
    of slack: the endpoint publishes whole numbers and the status line may
    not. Only against figures still current: past QUOTA_STALE_AFTER they
    outrank nothing, and an account whose limits were raised is not held to
    the old figure. batmonitor-statusline asks the same before it writes.
    """
    if not _recent(quota.get("at") or 0, now, QUOTA_STALE_AFTER):
        return False
    for key in ("five_hour", "seven_day"):
        new, held = live.get(key) or {}, quota.get(key) or {}
        if new.get("percent") is None or held.get("percent") is None:
            continue
        reset = held.get("resets_at") or 0
        later = (new.get("resets_at") or reset) - reset
        if later < -60 or (later <= 60 and new["percent"] < held["percent"] - 1):
            return True
    return False


def _live(quota, now):
    """_adopt_live's body.

    This is what keeps the Session bar level with /usage. Claude Code reads
    both percentages off the rate-limit headers of every response it gets and
    hands them to its status line command, which batmonitor-statusline
    writes to LIVE_PATH - so while a session works, the figure is as fresh as
    the last reply and not one request is spent on it. The endpoint is left
    for what this cannot see: the credits, and an account spending from
    somewhere else while every session here is quiet.

    Only the two windows are taken; the credits, the plan and a refusal's
    pause are kept from `quota`, as _adopt keeps the pause. Read by stat, so
    an unchanged file costs one stat a frame.
    """
    global _LIVE_SAID
    try:
        live = _json_by_stat(LIVE_PATH)
        at = float(live["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    quota = quota or {}
    # The same three tests as _adopt: newer, not from the future, not old.
    if (at <= (quota.get("at") or 0) or at > now + 60
            or now - at > QUOTA_STALE_AFTER or _outdated(live, quota, now)):
        return None
    adopted = dict(quota)
    for key in ("five_hour", "seven_day"):
        fresh = live.get(key)
        if not isinstance(fresh, dict) or fresh.get("percent") is None:
            # Claude Code leaves a window out once its reset has passed, until
            # a reply brings the next one. Taking the rest of the reading then
            # would stamp the finished window's figure as fresh, and
            # _quota_due - which asks again precisely when a reset falls
            # after the figures were taken - would never see it. So nothing
            # is taken, and the endpoint is asked as it was before.
            held = (quota.get(key) or {}).get("resets_at") or 0
            if held and held <= now:
                return None
            continue
        window = dict(quota.get(key) or {"severity": "", "active": False})
        window["percent"] = fresh["percent"]
        if fresh.get("resets_at"):
            window["resets_at"] = fresh["resets_at"]
        adopted[key] = window
    adopted["at"] = at
    adopted.setdefault("wait", 0)
    adopted.setdefault("retry_at", 0)
    _write_quota(adopted)
    if not _LIVE_SAID:
        _LIVE_SAID = True
        log("quota now follows Claude Code's status line (%s), no request spent"
            % LIVE_PATH)
    return adopted


def _load_quota():
    try:
        quota = _json_by_stat(QUOTA_PATH)
    except (OSError, ValueError):
        return None
    return quota if isinstance(quota, dict) else None


def _quota_due(quota, now):
    """Whether the published figures are worth asking the endpoint for again.

    Age first, and that is nearly always the whole answer: QUOTA_TTL is what
    the endpoint actually allows, and asking faster was measured to make the
    figures *less* fresh rather than more (see the constant).

    The exception is a window that has rolled over since the figures were
    taken, which is the one moment they are wrong rather than merely old. A
    five-hour block resetting takes its percentage from seventy-something to
    nearly nothing; by age alone the box would go on showing the finished
    block's figure for up to four more minutes - at exactly the moment someone
    looks at it to find out whether they can start again. `resets_at` comes
    published alongside the figures, so this is read and not guessed, and it
    costs one extra request per window rather than a faster interval for ever.

    Anything this asks for still goes through refresh_quota_async, which holds
    a lock and honours a 429's back-off, so a refresh that keeps failing after
    a reset is paced by those and not by this.
    """
    if not quota:
        return True
    at = quota.get("at") or 0
    if now - at >= QUOTA_TTL:
        return True
    for key in ("five_hour", "seven_day"):
        window = quota.get(key)
        resets = (window or {}).get("resets_at") or 0
        # Strictly after the reading and not after now: a reset still ahead of
        # us says nothing, and one already past when the figures were taken is
        # the window they describe.
        if at < resets <= now:
            return True
    return False


def _text(value):
    """A string field of a file Claude Code writes, or "" for anything else."""
    return value if isinstance(value, str) else ""


def _millis(value):
    """A millisecond stamp as unix seconds, or 0 for anything not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return value / 1000.0


def _cmdline(pid):
    """A process's arguments, as bytes. Raises OSError once it is gone."""
    with open("/proc/%d/cmdline" % pid, "rb") as fh:
        return fh.read().split(b"\0")


def _is_claude(argv):
    """Whether a command line is a Claude Code's, by the program it runs.

    The native install runs as `~/.local/bin/claude`, a link into
    ~/.local/share/claude/versions/<version>, which is what argv[0] says
    when it was started by its resolved path; the npm one as `node
    .../@anthropic-ai/claude-code/cli.js`. So the first two arguments, by
    name. Until 2026-10-25 the word anywhere on the line was enough - the
    rule batmonitor-open left behind on 2026-10-01 - and a reused pid whose
    arguments mentioned a path under ~/.claude, or a project called
    something-claude, came back as a session.
    """
    for arg in argv[:2]:
        arg = arg.decode("utf-8", "replace")
        if (os.path.basename(arg) == "claude" or "/claude/versions/" in arg
                or "/claude-code/" in arg):
            return True
    return False


def _sessions(now):
    """Every Claude Code running right now, oldest first (see the sort).

    Read straight from the per-process files rather than from `ps`: they carry
    the session's name, its directory and whether it is busy.

    Liveness is the process itself, not the file's age: these files are
    rewritten when the session changes state, not on a heartbeat, so a session
    that has been thinking for ten minutes has a ten-minute-old file and is
    very much alive. The command line is checked too, because a pid outlives
    nothing but is reused by everything.
    """
    found = []
    for path in _listdir(os.path.join(CLAUDE_DIR, "sessions"), ".json"):
        try:
            data = _json_by_stat(path)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        # Every field read as the type it has to be, and a file of another
        # shape skipped or read as empty: until 2026-10-25 a "startedAt"
        # written as text raised here, outside collect()'s guard, and the
        # whole claude box went blank for one session's file.
        pid = data.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            continue
        try:
            argv = _cmdline(pid)
        except OSError:
            continue                      # the process is gone
        if not _is_claude(argv):
            continue                      # the pid was reused by something else
        cwd = _text(data.get("cwd"))
        found.append({
            "pid": pid,
            "id": _text(data.get("sessionId")),
            "name": _text(data.get("name")) or os.path.basename(cwd or "?"),
            "cwd": cwd,
            "status": _text(data.get("status")).lower(),
            "started": _millis(data.get("startedAt")),
            "updated": _millis(data.get("updatedAt")),
        })
    # Oldest first, so a session keeps its line for as long as it is open and
    # a new one appears underneath the ones already there. Sorting by most
    # recent activity instead would be a livelier list and a worse one: the
    # rows would swap places every time you typed in a different window, on a
    # wallpaper you read out of the corner of your eye.
    found.sort(key=lambda s: (s["started"] or s["updated"], s["pid"]))
    for session in found:
        session["agents"], session["shells"] = _tasks(session, now)
    return found


# What a session has running beside its own turn: the subagents it spawned
# and the shells it keeps running. Neither is in the per-process
# file above, so each is read from where Claude Code leaves its trace:
#
#   agents   ~/.claude/projects/<project>/<session>/subagents/agent-<id>.jsonl,
#            a transcript of its own, with a .meta.json beside it naming the
#            agent type. Running until its last assistant line ends the turn,
#            or its meta says it finished or was stopped (_AGENT_DONE).
#   shells   children of the session's process running Claude Code's shell
#            wrapper (`eval '<command>'`, see _is_tool_shell), which leaves
#            out MCP servers and hooks, alive for SHELL_MIN_AGE or more.
#
# A shell is shown whether it runs in the background or in the foreground.
# Telling the two apart was the first plan and nothing on the process tells
# them apart: stdin looked like the marker - /dev/null for a background shell,
# a socket for the foreground one - until a foreground command that reads
# nothing was found with /dev/null too (2026-09-23). Both have an output file
# under tasks/, both are their own process group. What does separate the
# shells worth a row from the rest is how long they live: a foreground `ls`
# lasts a tenth of a second, and a row for it would blink on and off with
# every tool call. A build, a test run or a server outlives any threshold.
#
# Both are read at most once a second (TASK_TTL): the window draws ten times a
# second and nothing here changes faster than a person can read it.
TASK_TTL = 1.0
# A subagent whose transcript has not been written for this long is taken for
# one that is gone rather than one still thinking. The fallback: a stop is
# said in the agent's meta file (_AGENT_DONE) or at the end of its transcript
# (_INTERRUPTED), and one that left neither would keep its row until its
# session closed. A transcript is written per content block and a thinking
# block lands whole, so a long think can be minutes of silence: ten is well
# past any seen.
AGENT_STALE_SECONDS = 600.0
# How much of the end of an agent's transcript is read for its last assistant
# line. One line is a reply's content block, well under this; a tool result
# can be longer, and then the row simply has no context figure until the next
# assistant line lands.
AGENT_TAIL = 64 * 1024
# How long a shell has to have been running before it gets a row - see above.
# Its cpu is sampled from the first sighting, so the figure is ready when the
# row appears instead of reading "--%" for its first second on screen.
SHELL_MIN_AGE = 3.0

_TASKS = {}                  # session pid -> (when, agents, shells)
_AGENT_READS = {}            # transcript path -> ((size, mtime), reading)
_SHELL_TICKS = {}            # shell pid -> (when, cpu ticks of its whole tree)
_CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def _tasks(session, now):
    held = _TASKS.get(session["pid"])
    if held and _recent(held[0], now, TASK_TTL):
        return held[1], held[2]
    try:
        agents = _agents(session["id"], now)
    except OSError:
        agents = []
    try:
        shells = _shells(session["pid"], now)
    except OSError:
        shells = []
    _TASKS[session["pid"]] = (now, agents, shells)
    # Sessions that have closed take their entries with them.
    for pid in [p for p, v in _TASKS.items() if now - v[0] > 60]:
        del _TASKS[pid]
    # And the agent readings of sessions that closed before their agents went
    # quiet, which nothing else visits again. It is only a cache; emptied
    # rather than tracked once it outgrows anything a desktop runs at once.
    if len(_AGENT_READS) > 64:
        _AGENT_READS.clear()
    return agents, shells


def _agents(session_id, now):
    """The subagents of one session that are still running, oldest first."""
    if not session_id:
        return []
    found = []
    for project in _listdir(os.path.join(CLAUDE_DIR, "projects"), ""):
        for path in _listdir(os.path.join(project, session_id, "subagents"), ".jsonl"):
            try:
                st = os.stat(path)
            except OSError:
                continue
            if now - st.st_mtime > AGENT_STALE_SECONDS:
                _AGENT_READS.pop(path, None)
                continue
            # The meta file's identity as well as the transcript's: a stop is
            # written there and not in the transcript (see _AGENT_DONE), and a
            # reading held on the transcript alone would stay "running" until
            # the transcript moved again - which a stopped agent's never does.
            meta = path[:-len(".jsonl")] + ".meta.json"
            try:
                mst = os.stat(meta)
                meta_key = (mst.st_ino, mst.st_size, mst.st_mtime_ns)
            except OSError:
                mst, meta_key = None, None
            key = (st.st_size, st.st_mtime, meta_key)
            held = _AGENT_READS.get(path)
            if held and held[0] == key:
                reading = held[1]
            else:
                reading = _agent_reading(path, st.st_size, meta,
                                         mst.st_mtime if mst else 0.0)
                _AGENT_READS[path] = (key, reading)
            if reading is not None:
                found.append(reading)
    found.sort(key=lambda a: a["started"])
    return found


# What the agent's .meta.json says about an agent that is no longer running,
# read in the Claude Code 2.1.330 binary (2026-11-21):
#   finished       set when its task goes from running to anything else
#   stoppedByUser  set when the user stops it
#   sweptByStop    set beside it when a stop took it with its session
# On live agents with 2.1.358 (2026-12-25), one that ends has `finished` set
# to true, and one woken again by SendMessage has it taken off before it runs.
# The binary also writes `stoppedByUser` false on a revival, so only a true
# counts. Until 2.9.1 a stopped agent kept its row for AGENT_STALE_SECONDS,
# which is still the fallback, for a Claude Code that writes none of these.
_AGENT_DONE = ("finished", "stoppedByUser", "sweptByStop")
# How Claude Code closes a turn cut short, on a line of the user's: this and
# "]", or " for tool use]" in the middle of a tool call. It is all there is to
# see of an agent that Claude stopped itself (TaskStop): the meta file says
# nothing of it, so the row read "busy", and its session with it, for
# AGENT_STALE_SECONDS (2.9.8, on a live agent with 2.1.358).
_INTERRUPTED = "[Request interrupted by user"


def _interrupted(message):
    """Whether a user's line is the one that closes an interrupted turn."""
    said = message.get("content") if isinstance(message, dict) else None
    if isinstance(said, list) and said and isinstance(said[0], dict):
        said = said[0].get("text")
    return isinstance(said, str) and said.startswith(_INTERRUPTED)


def _agent_reading(path, size, meta_path=None, meta_mtime=0.0):
    """{type, started, context} for a running agent, None for a finished one."""
    meta_path = meta_path or path[:-len(".jsonl")] + ".meta.json"
    try:
        with open(meta_path, encoding="utf-8", opener=_SHARED) as fh:
            meta = json.load(fh)
    except (OSError, ValueError):
        meta = None
    if not isinstance(meta, dict):
        meta = {}
    if any(meta.get(flag) is True for flag in _AGENT_DONE):
        return None
    with open(path, "rb", opener=_SHARED) as fh:
        start = max(0, size - AGENT_TAIL)
        fh.seek(start)
        lines = fh.read().split(b"\n")
    if start:
        lines = lines[1:]                        # the first is cut in the middle
    context = 0
    ended = None
    for line in reversed(lines):
        if b'"assistant"' not in line and (ended is not None or b'"user"' not in line):
            continue
        try:
            entry = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue                             # still being written
        # Shapes checked as _scan checks them: a line that is not an object,
        # or a message that is not one, raised here until 2026-10-25 - out
        # of collect()'s guard, taking the whole claude box with it.
        if not isinstance(entry, dict):
            continue
        if ended is None and entry.get("type") == "user":
            if _interrupted(entry.get("message")):
                return None
            # Handed something since its last reply - a tool's result, or a
            # SendMessage that woke it - so at work, whatever that reply said.
            # Until 2.9.8 the reply alone decided, and a woken agent had no
            # row until its next one, minutes away for a long think.
            ended = False
        if entry.get("type") != "assistant":
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            continue
        if ended is None:
            # Only the last word decides. Every line of a turn in progress
            # carries a null stop_reason; the one that closes it says end_turn.
            ended = message.get("stop_reason") == "end_turn"
            if ended:
                return None
        usage = message.get("usage")
        if isinstance(usage, dict):
            # The window the reply ended on, an advisor consultation's twice
            # over left out (2.9.2): see _reading.
            context = _reading(usage, "", "")[2]
            if context:
                break
    # Started when the meta file was last written: at the spawn, or at a
    # revival, which puts a woken agent after the ones that kept running.
    if not meta_mtime:
        try:
            meta_mtime = os.stat(meta_path).st_mtime
        except OSError:
            meta_mtime = 0.0
    return {"type": _text(meta.get("agentType")) or "agent",
            "started": meta_mtime, "context": context}


def _children(pid):
    kids = []
    for task in _listdir("/proc/%s/task" % pid, ""):
        try:
            with open(task + "/children") as fh:
                kids.extend(int(k) for k in fh.read().split())
        except (OSError, ValueError):
            continue
    return kids


def _ticks(pid):
    """utime + stime + cutime + cstime, in clock ticks, or None if gone.

    The two children's fields hold what descendants that have already exited
    spent, so the tree's total is this summed over the processes still alive -
    a short command that ran and finished between two samples is counted too.
    """
    try:
        with open("/proc/%s/stat" % pid) as fh:
            raw = fh.read()
    except OSError:
        return None
    fields = raw[raw.rfind(")") + 2:].split()    # the name may hold spaces
    try:
        return sum(int(f) for f in fields[11:15])
    except (ValueError, IndexError):
        return None


def _tree_ticks(pid, depth=0):
    total = _ticks(pid)
    if total is None:
        return None
    if depth < 16:
        for kid in _children(pid):
            ticks = _tree_ticks(kid, depth + 1)
            if ticks is not None:
                total += ticks
    return total


# A command of one word - `make`, `./build.sh` - has nothing in it to quote, and
# the wrapper leaves it bare: `eval ./build.sh < /dev/null && pwd -P >| …`
# (2.9.9; seen with 2.1.358). What follows it tells it from a hook, which is an
# `eval` too, and from a server.
_BARE_EVAL = re.compile(r"\beval ([^\s'\"]+)(?: < /dev/null)? && pwd -P >\|")


def _is_tool_shell(argv):
    """Whether a command line is that of a shell of Claude Code's Bash tool."""
    return (len(argv) > 2 and argv[1] == "-c"
            and os.path.basename(argv[0]).endswith("sh")
            and ("eval '" in argv[2] or bool(_BARE_EVAL.search(argv[2]))))


def _shell_command(argv):
    """What the shell was asked to run, out of Claude Code's wrapper.

    The wrapper sources a snapshot of the user's shell and then runs the
    command as `eval '<command>'`, with every quote inside it written as
    '"'"' - or bare, see _BARE_EVAL. Without that shape the script itself is
    all there is to show.
    """
    script = argv[2] if len(argv) > 2 and argv[1] == "-c" else " ".join(argv)
    marker = script.find("eval '")
    bare = _BARE_EVAL.search(script) if marker < 0 else None
    if bare:
        return re.sub(r"\\(.)", r"\1", bare.group(1))
    if marker >= 0:
        body, i = [], marker + len("eval '")
        while i < len(script):
            if script.startswith("'\"'\"'", i):
                body.append("'")
                i += 5
            elif script[i] == "'":
                break
            else:
                body.append(script[i])
                i += 1
        script = "".join(body)
    # A line continuation is no character at all, not a "\" and a space.
    return " ".join(script.replace("\\\n", "").split())


# What a shell row is named by (2.8.1): the program the shell is running.
# It was the command's own text, and that nearly always opens on what sets
# the work up rather than on the work - of 20 000 Bash commands, two in three
# began "cd <project> &&", others "S=/tmp/... &&" or rtk's absolute path -
# so ten columns read
# "└ cd "/var/…" or "└ S=/tmp/cl…" while a test run went on under it. The
# process tree says what is running: "└ lancer.sh", "└ headless.…".
#
# Interpreters are named by the script they run; wrappers by what they start.
_SHELLS = frozenset(("sh", "bash", "dash", "zsh", "ksh", "fish"))
_INTERPRETERS = _SHELLS | frozenset(("node", "perl", "ruby"))
_WRAPPERS = frozenset(("timeout", "nice", "nohup", "env", "stdbuf", "ionice",
                       "setsid", "taskset", "time", "rtk"))
# What a command's text opens on before its work, for a shell between two
# programs: `cd <dir> &&`, `NAME=value &&` (or `;`), and an absolute path
# where a name would do.
_SETUP = re.compile(r"""\s*(?:cd|pushd)\s+(?:"[^"]*"|'[^']*'|[^\s;&|]+)\s*(?:&&|;)\s*""")
_ASSIGN = re.compile(r"""\s*(?:export\s+)?[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|[^\s;&|]*)"""
                     r"""\s*(?:&&|;)\s*""")
_ABSOLUTE = re.compile(r"""/[^\s;&|'"]*/([^\s/;&|'"]+)""")


def _script_label(script):
    """A command's text without what only sets it up: see _SETUP."""
    for _ in range(8):
        found = _SETUP.match(script) or _ASSIGN.match(script)
        if not found or found.end() >= len(script):
            break
        script = script[found.end():]
    found = _ABSOLUTE.match(script)
    return found.group(1) + script[found.end():] if found else script


def _is_interpreter(prog):
    return prog in _INTERPRETERS or (prog.startswith("python")
                                     and not prog[6:].strip("0123456789."))


def _inline_code(argv):
    """The code a shell was handed on its command line (`bash -c '<code>'`,
    `bash -eo pipefail -c '<code>'`), or None for anything else."""
    if os.path.basename(argv[0]) not in _SHELLS:
        return None
    i = 1
    while i < len(argv) - 1 and argv[i].startswith("-"):
        short = not argv[i].startswith("--")
        if short and argv[i].endswith("c"):
            return argv[i + 1]
        i += 2 if short and argv[i][-1] in "oO" else 1
    return None


def _program_label(argv):
    """A running program as a shell row names it: "lancer.sh" for `bash
    tests/lancer.sh`, "pytest -q" for `python3 -m pytest -q`, "python3 -" for
    code on its stdin, and anything else by its own name and arguments."""
    prog, args = os.path.basename(argv[0]), argv[1:]
    if _is_interpreter(prog):
        i = 0
        while i < len(args) and args[i].startswith("-") and args[i] not in (
                "-", "-c", "-e", "-m"):
            i += 1                               # -I, -u, --norc...
        if i < len(args):
            if args[i] == "-m" and i + 1 < len(args):
                return " ".join(args[i + 1:])
            if not args[i].startswith("-"):
                return " ".join([os.path.basename(args[i])] + args[i + 1:])
            return " ".join([prog] + args[i:])
    return " ".join([prog] + args)


def _argv(pid):
    try:
        with open("/proc/%s/cmdline" % pid, "rb") as fh:
            return [a for a in fh.read().decode("utf-8", "replace").split("\0") if a]
    except OSError:
        return []


def _running_label(shell, argv):
    """What a Bash tool shell is running, by name - see _INTERPRETERS - or
    its command's text, set-up left off, between two programs (a builtin, a
    loop's own test). A subshell forked for a group or a pipe carries its
    parent's command line and is looked through; so are a wrapper with a
    child and a shell given its code on the command line, which is what the
    tool's own shell is (2.9.8: `timeout 60 bash -c '…'` read "bash -c {…").
    The first child when there are several: the head of a pipe."""
    pid, outer = shell, argv
    for _ in range(6):
        kids = sorted(_children(pid))
        if not kids:
            break
        inner = _argv(kids[0])
        if not inner:
            break                                # gone, or a zombie
        code = _inline_code(inner)
        if inner == outer or ((code or os.path.basename(inner[0]) in _WRAPPERS
                               or _is_tool_shell(inner)) and _children(kids[0])):
            pid, outer = kids[0], inner
            continue
        return " ".join((_script_label(code) if code else _program_label(inner)).split())
    return _script_label(_shell_command(argv))


def _uptime():
    """Seconds since boot, which _started counts from. Raises what a missing or
    odd /proc/uptime raises."""
    with open("/proc/uptime") as fh:
        return float(fh.read().split()[0])


def _started(pid, uptime):
    """Seconds since `pid` started, from its stat's start time, or None."""
    try:
        with open("/proc/%s/stat" % pid) as fh:
            raw = fh.read()
        return uptime - int(raw[raw.rfind(")") + 2:].split()[19]) / _CLK_TCK
    except (OSError, ValueError, IndexError):
        return None


def _shells(pid, now):
    """The shells one session has had running for SHELL_MIN_AGE or more,
    oldest first, each with the cpu its whole process tree has spent since the
    last look, in % of one core."""
    found = []
    seen = set()
    try:
        uptime = _uptime()
    except (OSError, ValueError, IndexError):
        return []
    for kid in _children(pid):
        # Read as _running_label reads the processes under it. Split by hand
        # here until 2.9.8, it kept an empty last argument, so a subshell never
        # had its parent's command line and the row read "bash -c source /…".
        argv = _argv(kid)
        if not _is_tool_shell(argv):
            continue
        ticks = _tree_ticks(kid)
        if ticks is None:
            continue
        seen.add(kid)
        held = _SHELL_TICKS.get(kid)
        age = _started(kid, uptime)
        if age is None or age < SHELL_MIN_AGE:
            _SHELL_TICKS[kid] = (now, ticks)
            continue
        load = None
        if held and now > held[0]:
            load = max(0.0, 100.0 * (ticks - held[1]) / _CLK_TCK / (now - held[0]))
        _SHELL_TICKS[kid] = (now, ticks)
        found.append({"pid": kid, "command": _running_label(kid, argv), "load": load})
    for kid in [k for k, v in _SHELL_TICKS.items()
                if k not in seen and now - v[0] > 60]:
        del _SHELL_TICKS[kid]
    found.sort(key=lambda s: s["pid"])
    return found


if os.name == "nt":
    # The same questions, answered by Windows. Its processes are held as Popen
    # objects and not as pids: a pid nobody holds is given out again at once.
    def _finished(child):                                               # noqa: F811
        return child.poll() is not None

    def _spawn_refresher():                                             # noqa: F811
        import sys
        # Compiled, there is no python to hand this file to: the program calls
        # itself, and src/windows/launch.py sends it here.
        script = [] if getattr(sys, "frozen", False) else [os.path.abspath(__file__)]
        return win.start([sys.executable] + script + ["--refresh-quota"])

    def _argv(pid):                                                     # noqa: F811
        try:
            return win.argv(pid)
        except OSError:
            return []

    def _cmdline(pid):                                                  # noqa: F811
        # Node's own script too is written with "\\" here: see _is_claude.
        return [a.replace("\\", "/").encode("utf-8", "replace") for a in win.argv(pid)[:2]]

    _children, _ticks, _uptime = win.children, win.ticks, win.uptime

    def _started(pid, _uptime):                                         # noqa: F811
        return win.age(pid)

    # Claude Code's PowerShell tool runs `cmd /c "chcp 65001 & powershell
    # -Command …"`, the script itself in a variable of the environment that
    # this name stands for (seen with 2.1.358). Its Bash tool is Git's bash, with
    # the wrapper it has on Linux.
    _POWERSHELL = "__claudeCodeScript"
    _is_bash_shell, _posix_label = _is_tool_shell, _running_label

    def _is_tool_shell(argv):                                           # noqa: F811
        return any(_POWERSHELL in a for a in argv) or _is_bash_shell(argv)

    def _running_label(shell, argv):                                    # noqa: F811
        label = _posix_label(shell, argv)
        # Between two programs, a cmdlet for one: the script is out of reach.
        return "powershell" if _POWERSHELL in label else label


def current_quota(now=None):
    """The published figures as collect() hands them over, without the scan.

    What is on disk, or the newer copy Claude Code left in ~/.claude.json; a
    refresh is started when they go stale, but the caller gets what is
    already there - possibly nothing, the first time. Also what a hidden
    window calls to keep its notifications going without drawing anything.
    """
    now = now or time.time()
    quota = _load_quota()
    if quota and (quota.get("at") or 0) > now + CLOCK_SLACK:
        # Taken before the clock was set back, so of an age nobody knows:
        # drawn as stale, asked for again, and replaced by anything newer.
        quota = dict(quota, at=0)
    quota = _adopt_live(quota, now) or quota
    quota = _adopt_cached_usage(quota, now) or quota
    if _quota_due(quota, now):
        refresh_quota_async()
    return quota


def collect(now=None):
    """Everything the box needs, as plain numbers. Never raises."""
    now = now or time.time()
    if _CHILDREN:
        reap_children()                  # a finished refresher, within a frame
    try:
        state = _load_state()
        if not _recent(state.get("updated", 0), now, REFRESH_SECONDS):
            _scan(state, now)
            _sample_rate(state, state.get("buckets") or {}, now)
            state["updated"] = now
            # DAEMON is false in the one-shot helper, which has nowhere to keep
            # a state between runs and so writes every time.
            if not DAEMON or not _recent(state.get("saved", 0), now, SAVE_SECONDS):
                state["saved"] = now
                _save_state(state)
    except Exception as exc:
        # The box is not worth taking the wallpaper down for, so a fault here
        # degrades to an empty state rather than raising - but it is left
        # where the caller can see it. Swallowed outright, a fault in the scan
        # is indistinguishable from a machine that has never run Claude Code:
        # the box simply reads zero, for ever, and says nothing. One did
        # exactly that (a constant defined below the entry point that used
        # it), and it took reading the code to find.
        global LAST_ERROR
        LAST_ERROR = repr(exc)
        state = {"buckets": {}, "meta": {}}

    quota = current_quota(now)
    token_expiry = _token_expires_at()

    meta = state.get("meta") or {}
    blocks = _blocks_for(state)

    # The live block, or an empty one if the last block has run out.
    if blocks and now < blocks[-1][0] + BLOCK_SECONDS:
        start, _, totals = blocks[-1]
    else:
        start, totals = None, [0] * FIELDS

    # The graph's own last point, rather than the same average worked out a
    # second time: computed separately they drifted apart - a boundary counted
    # one way here and another way there - and the meter disagreed with the
    # end of the graph drawn behind it. One value, drawn twice.
    series = (state.get("rate") or {}).get("series") or []
    burn = series[-1] if series else 0.0

    # "Tokens" means new tokens - what was sent and generated - and leaves
    # cache reads out. They belong on their own line: re-reading a cached
    # prefix every turn runs to a hundred times the rest put together, so
    # counting them here would bury every other figure and make the meter a
    # measure of how long the conversation is rather than of how much work
    # was done. They are still counted in the cost, where they are real.
    total = _new(totals)
    # No published quota is readable from disk, so the meter is calibrated
    # against the user's own history: the largest block in the retention
    # window, the closest thing on disk to "as much as I have ever got
    # through". Never below the current block, so it cannot read over 100%.
    ceiling = max([_new(b[2]) for b in blocks] or [0])
    ceiling = max(ceiling, total, 1)

    # Inside a guard of its own, as the scan is: whatever a file of another
    # shape still finds to raise on costs the session rows, said once in the
    # log, and not the whole box (2026-10-25).
    try:
        sessions = _attribute(_sessions(now), state.get("sessions") or {})
    except Exception as exc:
        LAST_ERROR = repr(exc)
        sessions = []

    model = meta.get("model") or ""
    return {
        "model": model,
        "model_short": _short_model(model),
        "effort": meta.get("effort") or "",
        "speed": meta.get("speed") or "",
        "version": meta.get("version") or "",
        "block_start": start,
        "block_elapsed": (now - start) if start else 0.0,
        "block_left": (start + BLOCK_SECONDS - now) if start else 0.0,
        "tokens": total,
        "ceiling": ceiling,
        "input": totals[IN],
        "output": totals[OUT],
        "cache_read": totals[CREAD],
        "cache_write": totals[CWRITE],
        "messages": totals[MSGS],
        "burn": burn,
        "cost": _cost(totals),
        "cache_hit": (totals[CREAD] / (totals[CREAD] + totals[IN] + totals[CWRITE])
                      if (totals[CREAD] + totals[IN] + totals[CWRITE]) else 0.0),
        "sessions": sessions,
        "series": series,
        "quota": quota,
        # Marked the moment the token expires, not only once the figures have
        # aged past QUOTA_STALE_AFTER: at that moment they are at most one
        # refresh interval old, but nothing can move them again, and a figure
        # that will never be updated should not be shown as a current one.
        "quota_stale": bool(quota and (now - quota.get("at", 0) > QUOTA_STALE_AFTER
                                       or (token_expiry and now >= token_expiry))),
    }


def window_totals(days, now=None):
    """New tokens and cost over the last `days` days, as (tokens, dollars).

    Nothing drawn on the wallpaper asks for these - the box shows the live
    five-hour block, and the weekly figure comes from the published quota -
    so they are worked out when something asks for them rather than by adding
    up every bucket in the retention window on every frame, which was 5300
    additions a frame for two numbers nobody read.
    """
    now = now or time.time()
    floor = int((now - days * 86400) // 60)
    total = [0] * FIELDS
    for key, slot in (_load_state().get("buckets") or {}).items():
        if int(key) >= floor:
            for i in range(FIELDS):
                total[i] += slot[i]
    return _new(total), _cost(total)



def _attribute(sessions, totals):
    """Give each live session the tokens and the context its own transcript
    accounts for.

    Only the latest context reading is handed out, with the context window
    it is a share of. The largest reading is still kept in the state; it was
    every session bar's yardstick until 2026-09-30, and nothing reads it now.
    """
    fallback = None
    for session in sessions:
        row = totals.get(session["id"]) or [0, 0.0, 0, 0]
        session["tokens"] = row[0]
        session["context"] = row[2] if len(row) > 3 else 0
        session["window"] = _window_size(session["id"])
        # A session that has not told its size yet - one started before the
        # status line was installed, or between two replies - borrows the
        # size the last session to reply did: one account, and nearly always
        # one model. An empty bar under a busy session read as broken.
        if not session["window"]:
            if fallback is None:
                fallback = _latest_window_size()
            session["window"] = fallback
    return sessions


_LATEST_SIZE = None                      # (CONTEXT_DIR's mtime_ns, size)


def _latest_window_size():
    """The context window size most recently written by any session, or 0.
    Asked for once per frame, and only when a live session has no size of
    its own.

    Held behind the directory's own mtime since 2026-10-20, which every
    write of batmonitor-statusline moves: it replaces its files, and prunes
    them. Worked out afresh it was a listing and a stat per file - 0.28 ms
    over 44 files, a tenth of what a frame cost in the boxes view - on a
    machine whose status line is somebody else's, where no session ever has
    a size of its own and the directory has not changed in weeks."""
    global _LATEST_SIZE
    try:
        stamp = os.stat(CONTEXT_DIR).st_mtime_ns
    except OSError:
        return 0
    if _LATEST_SIZE is not None and _LATEST_SIZE[0] == stamp:
        return _LATEST_SIZE[1]
    try:
        names = [n for n in os.listdir(CONTEXT_DIR) if n.endswith(".json")]
        newest = max(names, key=lambda n: os.stat(os.path.join(CONTEXT_DIR, n)).st_mtime)
    except (OSError, ValueError):
        return 0
    size = _window_size(newest[:-5])
    _LATEST_SIZE = (stamp, size) if _settled(stamp) else None
    return size


def _window_size(sid):
    """The window Claude Code counts this session's context against, in
    tokens, as it last told its status line, or 0 when it has not (no reply
    since the status line was installed, or somebody else's status line).

    Not the model's: since Claude Code 2.1.336 its percentage is a share of
    the size it compacts at - 400k by default on a model that takes a
    million, more where a conversation starts out heavy, whatever /autocompact
    says otherwise. It gives the share and the tokens but not that size, so
    the size is what the two make (2.9.8): over the model's window, a session
    at 30% of the way to its compaction read 12%.

    The context itself is read from the transcript, which is the same sum
    Claude Code divides - input, cache write and cache read of the last reply -
    so the share drawn is its own figure, and an agent's context can be put
    over the same size.
    """
    if not sid or not all(c.isalnum() or c in "-_" for c in sid):
        return 0
    try:
        said = _json_by_stat(os.path.join(CONTEXT_DIR, sid + ".json"))
        tokens, percent, size = (said.get(k) for k in ("tokens", "pct", "size"))
        if _is_count(tokens) and _is_count(percent) and tokens and percent:
            return tokens * 100.0 / percent
        return size if _is_count(size) else 0
    except (OSError, ValueError, AttributeError):
        return 0


def _refresh_main():
    """`python3 claude_usage.py --refresh-quota` - the detached child."""
    try:
        quota = fetch_quota()
        if quota:
            _write_quota(quota)
    except Exception as exc:
        # Offline, token expired, endpoint moved, or rate-limited. Keep the
        # figures already on disk and note how long to wait before asking
        # again, doubling each time so a persistent refusal is not met with a
        # persistent retry.
        previous = _load_quota() or {}
        asked = getattr(exc, "retry_after", None)
        try:
            asked = None if asked is None else float(asked)
        except (TypeError, ValueError):
            asked = None
        # The endpoint's own answer, taken as the answer - but only where it
        # is one. Measured on this endpoint 2026-09-22, within minutes of this
        # log line being added: it answers 429 with **Retry-After: 0**. Read
        # literally that means "come back at once", which is retrying into a
        # 429; clamped up to the floor it means every refusal costs the same
        # thirty seconds and the pause never widens, however long the endpoint
        # goes on refusing. Neither is a back-off.
        #
        # So a header under the floor is treated as no answer at all, and the
        # ladder takes over. A header above it is believed, which is the case
        # this was written for and the one that makes a refusal cheap.
        if asked is not None and asked >= QUOTA_BACKOFF_MIN:
            wait = min(QUOTA_BACKOFF_MAX, asked)
            why = "Retry-After %gs" % asked
        else:
            doubled = (previous.get("wait") or 0) * 2
            wait = min(QUOTA_BACKOFF_MAX, max(QUOTA_BACKOFF_FIRST, doubled))
            # "doubling" only where it doubled. A refusal straight after an
            # answer starts the ladder at its first step, and until 2.9.1 the
            # log said "doubling" for that too: 90 of the 114 refusals logged
            # from 2026-11-08 to 2026-11-21 were a first step.
            step = "doubling" if doubled >= QUOTA_BACKOFF_FIRST else "first step"
            why = ("no Retry-After, %s" % step if asked is None else
                   "Retry-After %gs is under the %gs floor, %s"
                   % (asked, QUOTA_BACKOFF_MIN, step))
        previous["wait"] = wait
        previous["retry_at"] = time.time() + wait
        # Said out loud, which it never was. A pause is the one thing here
        # that is invisible from the outside - the figures simply stop moving,
        # and on 2026-09-22 the only way to find out why was to read the state
        # file by hand. The launcher keeps stderr in window.log.
        status = getattr(exc, "status", None)
        log("quota refresh refused (%s%s): waiting %ds (%s)"
            % (type(exc).__name__, " %s" % status if status else "", wait, why))
        # Written even when there are no figures to keep - i.e. when the very
        # first refresh is the one that failed. The pause lives in this file
        # and nowhere else, so skipping the write left nothing for
        # refresh_quota_async to honour: `collect()` saw no quota, asked for a
        # refresh, and got another process and another request on every frame
        # for as long as the endpoint went on refusing. A record carrying only
        # the pause draws nothing (extra_stats skips a window with no
        # `percent`), which is what a refusal should look like on screen.
        previous.setdefault("at", 0)
        _write_quota(previous)
    finally:
        try:
            os.unlink(QUOTA_LOCK)
        except OSError:
            pass


# The rate graph: a value appended per sample, the newest kept. What matters
# is not the count but the count times the sampling interval - the stretch of
# time on screen. At the window's 100ms that is 102s, and the figure was
# doubled from 512 on 2026-09-22 when the interval was halved, precisely to
# keep those 102 seconds.
#
# Rather more than the graph draws: it shows two samples per column, so about
# 156 points at this width. The rest is what the peak is taken over, which is
# what the drawing scales itself to.
RATE_SAMPLES = 1024
# Tokens do not arrive continuously: a reply lands as one burst of thousands
# in a single second with nothing either side, so the instantaneous rate is a
# row of spikes on an empty floor. An exponential moving average over this
# time constant turns that into a line.
#
# Three seconds, unified 2026-09-22. It was twenty, on the reasoning that the
# smoothing had to outlast the gap between two turns - and twenty did that so
# well that the graph became a plateau: measured on a burst every twelve
# seconds, the top row was full across almost the whole width and the shape
# said nothing. At three the same series draws each burst falling away, with
# air above it. It also lets one figure serve both places it is shown: the
# Burn row and the graph's corner now read the same number, which is what the
# window says it is showing.
RATE_TAU_SECONDS = 3.0
# Below this, in tokens per minute, the rate is nothing at all and is written
# as zero.
#
# Without it the graph never empties. The EMA is asymptotic, every point of
# the series decays at the same rate, and the drawing divides the series by
# its own maximum - so once work stops, the ratio between the oldest point
# kept (512 samples, 102s) and the newest settles at e^(102/20), a constant
# 0.604%. Measured: the line shrinks from 78 columns to 46 over two minutes
# and then holds 46 for ever, a frozen curve of pure decimal noise that also
# keeps the baseline from ever showing. A floor makes silence reachable.
#
# Sixty a minute is one token a second, which is below anything a model does
# while it is answering; the EMA falls under it about 100s after the last
# burst, which is the depth of the graph itself.
RATE_FLOOR = 60.0


if __name__ == "__main__":
    import sys
    if "--refresh-quota" in sys.argv:
        _refresh_main()
    else:
        data = collect()
        for key in sorted(data):
            if key not in ("series", "sessions", "quota"):
                print("%-14s %s" % (key, data[key]))
        for label, days in (("today", 1), ("week", KEEP_DAYS)):
            tokens, cost = window_totals(days)
            print("%-14s %s tokens, $%.2f" % (label, tokens, cost))
        print("%-14s %s" % ("sessions", len(data["sessions"])))
        print("%-14s %s" % ("quota", data["quota"]))
