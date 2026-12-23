#!/usr/bin/env bash
# batmonitor - remove everything install.sh put down, including the hook and
# the status line (only if it is still ours).
set -euo pipefail

BIN="$HOME/.local/bin"
SHARE="$HOME/.local/share/batmonitor"
KWIN="$HOME/.local/share/kwin/scripts/batmonitor"
APPS="$HOME/.local/share/applications"
SETTINGS="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/batmonitor"

# The window, before its files go: it runs as `python3 .../batmonitor
# --anchor=<pid>`, so the pattern has to allow for that argument. It ended at
# "batmonitor$" until 2026-09-22 and therefore matched nothing at all - every
# uninstall left the old window drawing from the modules it had already
# imported, with nothing anywhere saying so. The same failure the KWin script
# had, in the other half of the install.
#
# `($| )` and not a bare prefix: batmonitor-open must not be caught by it.
# And a python in front: a shell whose command line merely mentions the path
# - `bash -c "... $BIN/batmonitor ..."` - matched the bare pattern too, and
# would have been killed with the window.
for p in $(pgrep -f "^[^ ]*python[^ ]* $BIN/batmonitor($| )" 2>/dev/null || true); do
    kill "$p" || true
    # Gone before the KWin script is unloaded below: it is the script that
    # gives the konsole back the lines it lent, and it does so when it sees
    # the window go. Three seconds at most; a SIGTERM closes it in a fraction.
    for _ in $(seq 30); do kill -0 "$p" 2>/dev/null || break; sleep 0.1; done
done
rm -f "$BIN/batmonitor" "$BIN/batmonitor-open" "$BIN/batmonitor-statusline"
if command -v kpackagetool6 >/dev/null; then
    kpackagetool6 --type=KWin/Script --remove batmonitor >/dev/null 2>&1 || true
fi
rm -rf "$SHARE" "$KWIN"
# The claims, from wherever batmonitor-open keeps them. Only the claims:
# without XDG_RUNTIME_DIR this line used to name the state directory itself,
# and so deleted the very cache the paragraph below goes out of its way to
# keep.
if [ -n "${XDG_RUNTIME_DIR:-}" ]; then
    rm -rf "$XDG_RUNTIME_DIR/batmonitor"
fi
# ${STATE:?} and not $STATE: never empty here, but shellcheck 0.12 asks
# (SC2115), and an rm -rf is where the guard costs nothing.
rm -rf "${STATE:?}/run"

# The menu entry, and the copy on the desktop if --desktop-icon put one there.
# Both names: org.totorock.batmonitor.desktop since 2026-09-28, and the one
# before it, which an install older than that left behind.
rm -f "$APPS/org.totorock.batmonitor.desktop" "$APPS/batmonitor.desktop"
desk="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
[ -n "$desk" ] || desk="$HOME/Desktop"
rm -f "$desk/batmonitor.desktop"
command -v update-desktop-database >/dev/null \
    && update-desktop-database "$APPS" >/dev/null 2>&1 || true

# The icon, one file per size, and nothing else of that theme directory:
# other applications keep theirs there too.
ICONS="$HOME/.local/share/icons/hicolor"
rm -f "$ICONS"/*/apps/org.totorock.batmonitor.png
if [ -f "$ICONS/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null; then
    gtk-update-icon-cache -q -f -t "$ICONS" || true
fi

# Not removed: ~/.local/state/batmonitor. It holds the quota cache, the zoom
# and the log, and throwing the cache away makes the next install pay a
# /usage request - the scarcest thing this project spends. `rm -rf
# ~/.local/state/batmonitor` by hand if a clean slate is wanted.

kw="$(command -v kwriteconfig6 || true)"
if [ -n "$kw" ]; then
    "$kw" --file kwinrc --group Plugins --key batmonitorEnabled false
    # gdbus first, as in install.sh: it comes with GLib, and qdbus goes by a
    # different name on every distribution.
    if command -v gdbus >/dev/null; then
        gdbus call --session --dest org.kde.KWin --object-path /KWin \
            --method org.kde.KWin.reconfigure >/dev/null 2>&1 || true
        # And out of KWin's memory: reconfigure does not drop a script that
        # is already loaded, and its files being gone changes nothing. Found
        # on 2026-09-30, after the rename: isScriptLoaded still said true for
        # the old name, with nothing left on disk.
        gdbus call --session --dest org.kde.KWin --object-path /Scripting \
            --method org.kde.kwin.Scripting.unloadScript batmonitor \
            >/dev/null 2>&1 || true
    else
        # The same three names install.sh knows.
        q="$(command -v qdbus6 || command -v qdbus || true)"
        for alt in /usr/lib/qt6/bin/qdbus /usr/lib64/qt6/bin/qdbus \
                   /usr/lib/x86_64-linux-gnu/qt6/bin/qdbus; do
            [ -n "$q" ] || { [ -x "$alt" ] && q="$alt"; }
        done
        [ -n "$q" ] && "$q" org.kde.KWin /KWin reconfigure >/dev/null 2>&1 || true
    fi
    # The key itself, now that KWin has read it as off: left behind, it was a
    # line in kwinrc about a script that no longer exists.
    "$kw" --file kwinrc --group Plugins --key batmonitorEnabled --delete
fi

py="$(command -v python3 || true)"
[ -x /usr/bin/python3 ] && py=/usr/bin/python3
[ -n "$py" ] || { echo "python3 not found - remove the SessionStart hook from $SETTINGS by hand" >&2; exit 1; }
"$py" - "$SETTINGS" <<'PY'
import json, os, sys

path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as fh:
        settings = json.load(fh)
except (OSError, ValueError):
    sys.exit(0)
if not isinstance(settings, dict):
    sys.exit(0)


def ours(hook):
    # By name, as install.sh matches it: whatever path it was installed under.
    cmd = hook.get("command") if isinstance(hook, dict) else None
    return isinstance(cmd, str) and os.path.basename(cmd) == "batmonitor-open"


# The status line, if it is ours; somebody else's is left where it is.
line = settings.get("statusLine")
line_cmd = line.get("command") if isinstance(line, dict) else None
removed = 0
gone = []                           # what to say was removed, and only that
if isinstance(line_cmd, str) and os.path.basename(line_cmd) == "batmonitor-statusline":
    del settings["statusLine"]
    removed += 1
    gone.append("status line")

hooks_block = settings.get("hooks")
starts = (hooks_block or {}).get("SessionStart") if isinstance(hooks_block, dict) else None
hook_list = isinstance(starts, list)
kept = []
for entry in (starts if hook_list else []):
    if not isinstance(entry, dict):
        kept.append(entry)
        continue
    hooks = entry.get("hooks", [])
    if not isinstance(hooks, list):
        kept.append(entry)          # not a shape this wrote: left as it is
        continue
    mine = [h for h in hooks if ours(h)]
    removed += len(mine)
    if mine and "hook" not in gone:
        gone.insert(0, "hook")
    rest = [h for h in hooks if not ours(h)]
    if rest or not hooks:
        entry["hooks"] = rest
        kept.append(entry)
if not removed:
    sys.exit(0)                     # nothing of ours: the file is left as it was
if not hook_list:
    pass                            # no hook list of a shape this wrote
elif kept:
    hooks_block["SessionStart"] = kept
else:
    hooks_block.pop("SessionStart", None)
    if not hooks_block:
        settings.pop("hooks", None)
# As install.sh writes it: through a symlink, with the file's own mode
# from the start.
path = os.path.realpath(path)
tmp = path + ".batmonitor.tmp"
mode = os.stat(path).st_mode & 0o7777
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
os.fchmod(fd, mode)
with os.fdopen(fd, "w", encoding="utf-8") as fh:
    json.dump(settings, fh, indent=2, ensure_ascii=False)
    fh.write("\n")
os.replace(tmp, path)
# What was taken out, and nothing else. It said "hook and status line"
# whatever was found: on 2026-11-21 it said so beside another project's
# status line, which it had rightly left in place.
print("%s removed from %s" % (" and ".join(gone), path))
PY

echo "batmonitor removed"
