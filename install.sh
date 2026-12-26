#!/usr/bin/env bash
# batmonitor - install into ~/.local, wire up the KWin script where there is
# a Plasma 6 to run it, and (unless --no-hook) ask Claude Code to open a window
# whenever a session starts in a konsole - and to hand its status line the
# session and week figures after every reply, where no status line of the
# user's own is already set (see src/bin/batmonitor-statusline).
#
# This is the only installer there is. The window carries its own drawing
# code (src/lib), so nothing else has to be installed first and nothing it
# draws can be changed out from under it by another project's upgrade.
#
# Written for two machines as of 2026-09-22: Bazzite (Fedora atomic, Plasma 6)
# and Ubuntu 24.04 or later. On Ubuntu's own GNOME desktop there is no KWin,
# so the window installs without the anchoring and opens from the menu.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin"
# Written once, in the window itself; read here as it stands.
VERSION="$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' "$SRC/src/bin/batmonitor" | head -1)"
SHARE="$HOME/.local/share/batmonitor"
KWIN="$HOME/.local/share/kwin/scripts/batmonitor"
APPS="$HOME/.local/share/applications"
# Named after the GTK application id: that name is how KWin finds the entry,
# and with it the icon, for the window. See the comment in the file itself.
DESKTOP_FILE="$APPS/org.totorock.batmonitor.desktop"
ICONS="$HOME/.local/share/icons/hicolor"
# Where Claude Code itself looks, which is also where claude_usage.py reads
# the transcripts from: CLAUDE_CONFIG_DIR moves the whole of ~/.claude.
SETTINGS="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"
HOOK=1
APPLY=1
DESKTOP_ICON=0

for arg in "$@"; do
    case "$arg" in
        --no-hook) HOOK=0 ;;
        --no-apply) APPLY=0 ;;
        # Off by default: the application menu is where a launcher belongs,
        # and writing a file onto somebody's desktop is not something an
        # installer should decide for them.
        --desktop-icon) DESKTOP_ICON=1 ;;
        *) echo "usage: $0 [--no-hook] [--no-apply] [--desktop-icon]" >&2; exit 2 ;;
    esac
done

fail() { echo "batmonitor: $*" >&2; exit 1; }
# Defined here and not further down with the other notes: the Plasma version
# check below calls it, and under `set -e` an undefined function is exit 127 -
# an installer that refuses with "warn: command not found" on the one machine
# whose plasmashell prints an unexpected banner. Latent since it was written;
# found on 2026-09-22 while reading the file for something else.
warn() { echo "batmonitor: note: $*" >&2; }

# The one line that says what to install, in the words of the machine it is
# running on. It said "dnf install" everywhere until 2026-09-22, which is the
# wrong command on Ubuntu and the wrong command on an atomic Fedora too.
packages_hint() {
    local id=""
    if [ -r /etc/os-release ]; then
        id="$(. /etc/os-release; echo " ${ID:-} ${ID_LIKE:-} ")"
    fi
    if [ -e /run/ostree-booted ]; then
        echo "rpm-ostree install python3-gobject gtk4, then reboot"
    else
        case "$id" in
            *" ubuntu "*|*" debian "*) echo "sudo apt install python3-gi gir1.2-gtk-4.0" ;;
            *" fedora "*|*" rhel "*)   echo "sudo dnf install python3-gobject gtk4" ;;
            *" arch "*)                echo "sudo pacman -S python-gobject gtk4" ;;
            *" suse "*|*" opensuse "*) echo "sudo zypper install python3-gobject typelib-1_0-Gtk-4_0" ;;
            *)                         echo "PyGObject and GTK 4, from your distribution" ;;
        esac
    fi
}

# --- the interpreter --------------------------------------------------------
# The python3 that can draw, found once and written into the installed
# scripts' first line - not `#!/usr/bin/env python3`, which is whichever
# python3 comes first on the PATH of whoever starts the window. On Bazzite
# that is Homebrew's as soon as anything pulls it in, and in a shell with a
# virtualenv active it is the venv's: neither has the system's PyGObject, and
# the window died on `import gi` with nothing on screen. The system one first
# for the same reason; a PATH one only if it is the one that has GTK.
PY=""
for cand in /usr/bin/python3 "$(command -v python3 || true)"; do
    [ -n "$cand" ] && [ -x "$cand" ] || continue
    if "$cand" - >/dev/null 2>&1 <<'EOF'
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
EOF
    then
        PY="$cand"
        break
    fi
done
[ -n "$PY" ] || fail "no python3 with PyGObject and GTK 4 found.
    Install them with: $(packages_hint)"

# Measured on 2026-09-22 under GTK 4.14 (Ubuntu 24.04), 4.20 (Ubuntu 25.10)
# and 4.22 (Bazzite): the window harness passes on all three. Older than 4.12
# the window loses the one thing that keeps it cheap - it cannot tell it is
# hidden - and nothing older has been tried.
gtk_minor="$("$PY" -c 'import gi; gi.require_version("Gtk", "4.0")
from gi.repository import Gtk; print(Gtk.get_minor_version())' 2>/dev/null || echo 0)"
[ "$gtk_minor" -ge 12 ] 2>/dev/null || warn "GTK 4.$gtk_minor is older than anything
    this was tested on (4.14 and later). It may draw; it will not stop drawing
    when hidden."

# --- the KWin half, where there is a KWin to hold it -----------------------
# The anchoring under the konsole is a KWin script, so it needs Plasma 6: the
# script API is not Plasma 5's, and a script that loads but draws nothing is
# worse than none. Without it the window is still the whole window - it just
# opens where the compositor puts it, as it does from the menu anywhere.
#
# This refused to install at all until 2026-09-22, which on Ubuntu meant
# refusing everywhere: its desktop is GNOME, and Kubuntu 24.04 LTS is still
# Plasma 5.27.
KWIN_SCRIPT=1
if ! command -v kpackagetool6 >/dev/null; then
    KWIN_SCRIPT=0
    warn "no Plasma 6 here (kpackagetool6 not found). The window installs and
    opens from the application menu, but it will not be anchored under the
    konsole - that part is a KWin script."
elif ! command -v plasmashell >/dev/null; then
    :   # nothing to ask; kpackagetool6 is here, the script goes in
elif [ -z "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then
    # No display, nothing to ask. plasmashell is a Qt GUI program and aborts
    # at startup without one, --version included: a core dump per install.
    # Counted on 2026-10-16, 356 since 2026-09-22 - four per run of
    # tests/install_test.sh, whose env -i leaves no display. Not a fix to
    # reach for: QT_QPA_PLATFORM=offscreen segfaults instead. Unknown is
    # what the crash left the version as anyway.
    warn "no display to ask plasmashell for its version - installing the
    KWin script anyway, but it needs Plasma 6"
else
    # Same pipefail trap as the font check below, one step from biting: a
    # longer --version banner would let `head -1` close the pipe under grep,
    # and the whole thing would read as "no version" and refuse to install on
    # a perfectly good Plasma 6. Take the text, then cut it up.
    banner="$(plasmashell --version 2>/dev/null || true)"
    ver="${banner##*[!0-9.]}"            # trailing "6.4.5", or empty
    ver="${ver%%.*}"                     # its first number
    case "$ver" in
        ''|*[!0-9]*) warn "could not read plasmashell's version from
    \"$banner\" - installing the KWin script anyway, but it needs Plasma 6" ;;
        *) if [ "$ver" -lt 6 ]; then
               KWIN_SCRIPT=0
               warn "Plasma $ver found and the KWin script needs 6. The window
    installs without the anchoring."
           fi ;;
    esac
fi

# A call into the running KWin, over whichever D-Bus tool this machine has.
# gdbus first: it ships with GLib, which GTK already requires, so it is there
# wherever the window can run. qdbus is Qt's and goes by three names - qdbus
# on Fedora, qdbus6 or /usr/lib/qt6/bin/qdbus on Debian and Ubuntu - which is
# why an installer that asked for it by one name failed on the other.
kwin_call() {
    local path="$1" method="$2" q
    shift 2
    if command -v gdbus >/dev/null; then
        gdbus call --session --dest org.kde.KWin --object-path "$path" \
            --method "$method" "$@"
        return
    fi
    for q in "$(command -v qdbus6 || true)" "$(command -v qdbus || true)" \
             /usr/lib/qt6/bin/qdbus /usr/lib64/qt6/bin/qdbus \
             /usr/lib/x86_64-linux-gnu/qt6/bin/qdbus; do
        if [ -n "$q" ] && [ -x "$q" ]; then
            "$q" org.kde.KWin "$path" "$method" "$@"
            return
        fi
    done
    return 1
}

# Is the window of pid $1 still anchored? Its keepAbove, as KWin has it: the
# script sets it when it anchors the box and drops it when the box is pulled
# away. 0 yes, 1 no, 2 cannot tell - no gdbus, no KWin to ask, no such window
# - which the caller reads as before 2026-10-16, from the command line alone.
# Found by KWin's window runner, the one D-Bus way to a window's details; it
# matches on the caption, and every box caption starts with "batmonitor".
box_anchored() {
    local pid="$1" ids id info
    command -v gdbus >/dev/null || return 2
    ids="$(gdbus call --session --dest org.kde.KWin --object-path /WindowsRunner \
           --method org.kde.krunner1.Match batmonitor 2>/dev/null \
           | grep -o "'[0-9]*_{[0-9a-f-]*}'" | sed "s/^'[0-9]*_//; s/'\$//" \
           | sort -u)" || return 2
    for id in $ids; do
        info="$(gdbus call --session --dest org.kde.KWin --object-path /KWin \
                --method org.kde.KWin.getWindowInfo "$id" 2>/dev/null)" || continue
        case "$info" in
            *"'pid': <$pid>"*) ;;
            *) continue ;;
        esac
        case "$info" in
            *"'keepAbove': <true>"*) return 0 ;;
            *"'keepAbove': <false>"*) return 1 ;;
        esac
    done
    return 2
}

# --- what will be missing, said rather than drawn wrong --------------------
# None of these stops an install. They are the things that are fine on the
# machine this was written on and are not a given anywhere else, and each one
# is better read here than guessed at from a window that looks broken. `warn`
# itself is defined at the top, beside `fail`.

command -v konsole >/dev/null || warn \
    "konsole not found. The window is opened by a Claude Code hook that only
    fires inside a konsole (it looks for KONSOLE_DBUS_*), so nothing will open
    by itself here - start 'batmonitor' from the application menu instead."

# The drawing is box-drawing glyphs on a fixed grid, so a proportional font
# is not a lesser rendering, it is rubble. The window asks for a list of
# families and this only has to find one of them.
if command -v fc-list >/dev/null; then
    # Read once into a variable rather than piping into grep -q: with
    # `set -o pipefail`, grep -q closes the pipe as soon as it matches, fc-list
    # dies of SIGPIPE, and the pipeline reports 141 - a *successful* match
    # read as a failure. It said this machine had no Adwaita Mono while four
    # of them were installed.
    families="$(fc-list : family 2>/dev/null || true)"
    case "$families" in
        *"Adwaita Mono"*|*"Noto Sans Mono"*|*"DejaVu Sans Mono"*) ;;
        *) warn "none of Adwaita Mono / Noto Sans Mono / DejaVu Sans Mono is
    installed. The box falls back to whatever fontconfig calls 'monospace'; if
    that is not a fixed-pitch face, the borders and meters will not line up." ;;
    esac
fi

# amdgpu publishes the one file the gpu reading is built on. No card, or an
# Intel/NVIDIA one, and the gpu groups are left off the machine line - by
# design, and worth knowing before it looks like a fault.
ls /sys/class/drm/card*/device/gpu_busy_percent >/dev/null 2>&1 || warn \
    "no amdgpu gpu_busy_percent found. The gpu part of the machine line will
    be left out; cpu, ram and the whole claude box are unaffected."

case ":$PATH:" in
    *":$BIN:"*) ;;
    *) warn "$BIN is not on your PATH. The hook calls batmonitor-open by its
    full path, so the window still opens; this is only about typing
    'batmonitor' yourself." ;;
esac

# --- files ----------------------------------------------------------------
mkdir -p "$BIN" "$SHARE"
# Each script with the interpreter found above as its first line, through a
# temporary file so that a window running the old one keeps its inode.
for prog in batmonitor batmonitor-open batmonitor-statusline; do
    { printf '#!%s\n' "$PY"; tail -n +2 "$SRC/src/bin/$prog"; } > "$BIN/$prog.tmp"
    chmod 755 "$BIN/$prog.tmp"
    mv -f "$BIN/$prog.tmp" "$BIN/$prog"
done
# The whole drawing, not just the part that is about this window: box.py
# draws with frame.py and render.py, and reads the figures through
# claude_usage.py. A missing one is a window that opens on a traceback.
for module in box.py frame.py render.py claude_usage.py; do
    install -m 644 "$SRC/src/lib/$module" "$SHARE/$module"
done
# The white bat the window paints left of user@host. Without it the columns
# kept for it stay blank and the log says why once.
install -m 644 "$SRC/src/icons/bat.png" "$SHARE/bat.png"
# A stale .pyc from a previous layout would be imported in preference to the
# file beside it.
rm -rf "$SHARE/__pycache__"

# The KWin script goes in through kpackagetool6 and not through cp: KWin
# finds its scripts in a KPackage index, so a directory copied into place is
# a directory it never looks at - it stays "not loaded" however often kwinrc
# says it is enabled. (And the metadata needs "KPackageStructure":
# "KWin/Script" to be indexed at all.)
if [ "$KWIN_SCRIPT" = 1 ]; then
    if ! kpackagetool6 --type=KWin/Script --upgrade "$SRC/src/kwin" >/dev/null 2>&1; then
        rm -rf "$KWIN"
        kpackagetool6 --type=KWin/Script --install "$SRC/src/kwin" >/dev/null \
            || fail "could not install the KWin script"
    fi
fi

# --- the application-menu entry -------------------------------------------
# So the box can be opened *before* the first claude, rather than arriving
# with it. It runs batmonitor-open --free, which takes the same claim the
# hook takes: open it from the menu and the claude that starts ten minutes
# later finds one already up and adds nothing.
#
# The Exec path is absolute. A launcher is not a login shell and has no reason
# to carry ~/.local/bin on PATH.
#
# The icon goes first, so that the entry never names one that is not there.
# One PNG per size into the user's hicolor theme, which every desktop
# searches. A theme cache in that directory would hide a new file from GTK
# until rebuilt, so it is rebuilt when there is one - there usually is not.
for png in "$SRC"/src/icons/hicolor/*/apps/org.totorock.batmonitor.png; do
    size="$(basename "$(dirname "$(dirname "$png")")")"
    install -D -m 644 "$png" "$ICONS/$size/apps/org.totorock.batmonitor.png"
done
if [ -f "$ICONS/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null; then
    gtk-update-icon-cache -q -f -t "$ICONS" || true
fi
# Plasma keeps icons in memory, by name, in plasmashell and KWin alike, and
# the name has not changed - so a new picture under it would only show after
# the next login. This is the signal KDE's own icon settings send to have
# them read again. Nobody listens for it outside KDE, which costs nothing.
if [ "$APPLY" = 1 ] && command -v gdbus >/dev/null; then
    gdbus emit --session --object-path /KIconLoader \
        --signal org.kde.KIconLoader.iconChanged 0 >/dev/null 2>&1 || true
fi
mkdir -p "$APPS"
# The entry's name before 2026-09-28. Left in place it would be a second menu
# item, with the old icon.
rm -f "$APPS/batmonitor.desktop"
sed "/^Exec=/s|@BIN@|$BIN|" "$SRC/src/desktop/org.totorock.batmonitor.desktop" > "$DESKTOP_FILE"
chmod 644 "$DESKTOP_FILE"
if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$DESKTOP_FILE" || warn "the .desktop file did not validate
    (installed anyway - the menu may or may not show it)"
fi
# Plasma reads the menu from this index. Without it the entry shows up on the
# next login rather than now.
command -v update-desktop-database >/dev/null \
    && update-desktop-database "$APPS" >/dev/null 2>&1 || true

if [ "$DESKTOP_ICON" = 1 ]; then
    desk="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
    [ -n "$desk" ] || desk="$HOME/Desktop"
    if [ -d "$desk" ]; then
        install -m 755 "$DESKTOP_FILE" "$desk/batmonitor.desktop"
        # Plasma 6 will not run a .desktop on the desktop unless it is both
        # executable and marked trusted; the mode covers the first, and KDE
        # asks about the second the first time it is opened. GNOME's desktop
        # has no icons at all without an extension.
        echo "desktop icon: $desk/batmonitor.desktop"
    else
        warn "no desktop directory found ($desk) - menu entry only"
    fi
fi

echo "batmonitor ${VERSION:-?} installed: $BIN/batmonitor, $BIN/batmonitor-open, $BIN/batmonitor-statusline, $SHARE,
    $DESKTOP_FILE$([ "$KWIN_SCRIPT" = 1 ] && echo ", $KWIN")
    python: $PY (GTK 4.$gtk_minor)"

# --- a window already open -------------------------------------------------
# Closed before the KWin script is reloaded, and opened again at the end. The
# order is the point: it is the script that gives the konsole back the lines
# it lent, when it sees the window go, and a reload kills the old script
# first - so a window still up across the reload kept its konsole short and
# stayed pinned above with nothing left managing it. README.md said "close it
# first"; since 2026-09-28 this does it. SIGTERM closes a window cleanly
# (it writes "stopped" and saves its state), in a fraction of a second.
#
# Anchored is what the window is now, not what it was started as: until
# 2026-10-16 an --anchor= on the command line was enough, so a box pulled
# away by hand and tiled somewhere else came back pinned under this konsole.
REOPEN=""
if [ "$APPLY" = 1 ]; then
    for p in $(pgrep -f "^[^ ]*python[^ ]* $BIN/batmonitor($| )" 2>/dev/null || true); do
        case "$(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null)" in
            *--anchor=*)
                held=0
                box_anchored "$p" || held=$?
                if [ "$held" = 1 ]; then
                    [ -n "$REOPEN" ] || REOPEN=free
                else
                    REOPEN=anchored
                fi ;;
            *) [ -n "$REOPEN" ] || REOPEN=free ;;
        esac
        kill "$p" 2>/dev/null || true
        for _ in $(seq 30); do kill -0 "$p" 2>/dev/null || break; sleep 0.1; done
    done
fi

# --- the KWin script ------------------------------------------------------
# Enabled in kwinrc and then reconfigured: KWin reads its plugin list once.
if [ "$KWIN_SCRIPT" = 1 ]; then
    kw="$(command -v kwriteconfig6 || true)"
    if [ -n "$kw" ]; then
        "$kw" --file kwinrc --group Plugins --key batmonitorEnabled true
    else
        echo "kwriteconfig6 not found - enable 'batmonitor' by hand in System Settings > Window Management > KWin Scripts" >&2
    fi
    if [ "$APPLY" = 1 ]; then
        # Off, then on. A plain reconfigure loads a script KWin does not have
        # yet, but it does not re-read one it already holds - so upgrading in
        # place leaves the old javascript running, with nothing anywhere
        # saying so.
        [ -n "$kw" ] && "$kw" --file kwinrc --group Plugins --key batmonitorEnabled false
        kwin_call /KWin org.kde.KWin.reconfigure >/dev/null 2>&1 || true
        sleep 1
        [ -n "$kw" ] && "$kw" --file kwinrc --group Plugins --key batmonitorEnabled true
        kwin_call /KWin org.kde.KWin.reconfigure >/dev/null 2>&1 || true
        sleep 1
        # "(true,)" from gdbus, "true" from qdbus.
        loaded="$(kwin_call /Scripting org.kde.kwin.Scripting.isScriptLoaded \
                  batmonitor 2>/dev/null || true)"
        case "$loaded" in
            *true*) echo "KWin script loaded" ;;
            *) echo "KWin script is installed but not loaded - log out and back in" >&2 ;;
        esac
    fi
fi

# --- the Claude Code hook and status line --------------------------------
# SessionStart fires for every session, not only the ones in a terminal;
# batmonitor-open finds no KONSOLE_DBUS_* elsewhere and returns without doing
# anything, so this is safe to have on always.
#
# A settings.json it cannot read or write is left alone, and said at the end
# rather than here (2.9.9): the script stopped on it, and the window closed
# above was not opened again.
HOOK_FAILED=0
if [ "$HOOK" = 1 ]; then
    "$PY" - "$SETTINGS" "$BIN/batmonitor-open" "$BIN/batmonitor-statusline" <<'PY' || HOOK_FAILED=1
import json, os, sys

path, command, statusline = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    with open(path, encoding="utf-8") as fh:
        settings = json.load(fh)
except FileNotFoundError:
    settings = {}
except ValueError:
    sys.exit("batmonitor: %s is not valid JSON - left alone" % path)
if not isinstance(settings, dict):
    sys.exit("batmonitor: %s is not a JSON object - left alone" % path)


def ours(hook):
    """This hook, wherever it was installed from. Matched on the name and not
    the whole path: a HOME that moved, or one reached through /var/home on an
    atomic Fedora, must not leave a second copy beside the first."""
    cmd = hook.get("command") if isinstance(hook, dict) else None
    return isinstance(cmd, str) and os.path.basename(cmd) == "batmonitor-open"


# Valid JSON of an unexpected shape is left alone like invalid JSON: until
# 2026-09-28 `{"hooks": null}` raised here, after everything else was in.
hooks = settings.get("hooks")
if hooks is None:
    hooks = settings["hooks"] = {}
if not isinstance(hooks, dict):
    sys.exit("batmonitor: \"hooks\" in %s is not an object - left alone" % path)
starts = hooks.get("SessionStart")
if starts is None:
    starts = hooks["SessionStart"] = []
if not isinstance(starts, list):
    sys.exit("batmonitor: \"SessionStart\" in %s is not a list - left alone" % path)
found = [h for entry in starts
         if isinstance(entry, dict) and isinstance(entry.get("hooks"), list)
         for h in entry["hooks"] if ours(h)]
# Idempotent: a second install must not add a second copy of the hook.
said = []
if found and all(h["command"] == command for h in found):
    print("hook already in %s" % path)
elif found:
    for h in found:
        h["command"] = command
    said.append("hook updated in")
else:
    starts.append({"hooks": [{"type": "command", "command": command}]})
    said.append("hook added to")

# The status line is what keeps the Session bar level with /usage: Claude
# Code hands it the percentages from every response's headers (see
# batmonitor-statusline). There is one status line per user, so one that is
# somebody else's is left alone - the window then asks the endpoint as before.
line = settings.get("statusLine")
line_cmd = line.get("command") if isinstance(line, dict) else None
if line is None:
    settings["statusLine"] = {"type": "command", "command": statusline}
    said.append("status line added to")
elif not (isinstance(line_cmd, str)
          and os.path.basename(line_cmd) == "batmonitor-statusline"):
    print("batmonitor: %s already has a status line - left alone, the "
          "Session bar will follow /usage requests only" % path)
elif line_cmd != statusline:
    line["command"] = statusline
    said.append("status line updated in")
else:
    print("status line already in %s" % path)
if not said:
    sys.exit(0)
# Through a symlink to what it points at: a settings.json kept in a dotfiles
# repository and linked here stays a link, and the edit lands in the repo.
path = os.path.realpath(path)
os.makedirs(os.path.dirname(path), exist_ok=True)
tmp = path + ".batmonitor.tmp"
try:
    mode = os.stat(path).st_mode & 0o7777
except OSError:
    mode = 0o644
# Created with the file's own permissions rather than chmod'ed after: a
# private settings file (it can carry tokens under "env") is never readable
# by others, not even for the moment between the two calls.
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
os.fchmod(fd, mode)
with os.fdopen(fd, "w", encoding="utf-8") as fh:
    # ensure_ascii off: the rest of the file is the user's, and an accent in
    # it should come back as the accent and not as é.
    json.dump(settings, fh, indent=2, ensure_ascii=False)
    fh.write("\n")
os.replace(tmp, path)
for verb in said:
    print("%s %s" % (verb, path))
PY
fi

# The window closed above, back on the new code. Anchored again if it was
# anchored and this runs in a konsole - under *this* konsole, which is where
# the opener looks - and free otherwise.
if [ -n "$REOPEN" ]; then
    if [ "$REOPEN" = anchored ] && [ -n "${KONSOLE_DBUS_SERVICE:-}" ]; then
        # --always: put back what was open, whatever its tick says about
        # the next claude session.
        "$BIN/batmonitor-open" --always && echo "window reopened under this konsole"
    else
        "$BIN/batmonitor-open" --free && echo "window reopened"
    fi
elif [ "$APPLY" = 0 ] && pgrep -f "^[^ ]*python[^ ]* $BIN/batmonitor($| )" >/dev/null 2>&1; then
    # --no-apply touches nothing that is running: the window keeps the code it
    # started with until it is closed and reopened.
    warn "a batmonitor window is already open and keeps running the previous
    version until it is closed and reopened."
fi

if [ "$HOOK_FAILED" = 1 ]; then
    fail "installed, but not the Claude Code hook: see $SETTINGS above. The
    window opens from the application menu; run this again once it is fixed."
elif [ "$KWIN_SCRIPT" = 1 ]; then
    echo "done - open claude in a konsole and the window follows it,
     or start 'batmonitor' from the application menu to have it up first"
else
    echo "done - start 'batmonitor' from the application menu"
fi
