#!/usr/bin/env bash
# batmonitor - every check this project has, in one go.
#
#   tests/check.sh
#
# Nothing here touches an installed window, the user's box.conf or the /usage
# budget: both harnesses divert XDG_STATE_HOME and XDG_CONFIG_HOME, and no
# check asks the endpoint for anything. A check whose tool is missing is
# reported as skipped rather than passed - PySide6 for the KWin harness, a
# display for the window one, shellcheck for the scripts.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
# No __pycache__ left in the source tree by the imports below: package.sh
# strips them, but a tree that is never dirtied needs nothing stripped.
export PYTHONDONTWRITEBYTECODE=1

PY=/usr/bin/python3
[ -x "$PY" ] || PY="$(command -v python3)"
failed=0
pass() { printf 'ok    %s\n' "$*"; }
skip() { printf 'skip  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }

# Syntax. compile() rather than py_compile, which writes a .pyc beside the
# file whatever PYTHONDONTWRITEBYTECODE says.
if "$PY" - <<'EOF'
import sys
for path in ("src/bin/batmonitor", "src/bin/batmonitor-open",
             "src/bin/batmonitor-statusline", "src/lib/box.py",
             "src/lib/frame.py", "src/lib/render.py", "src/lib/claude_usage.py",
             "tests/kwin_harness.py", "tests/window_harness.py",
             "src/icons/make_icons.py"):
    with open(path) as fh:
        compile(fh.read(), path, "exec")
EOF
then pass "python syntax"; else fail "python syntax"; fi

if bash -n install.sh && bash -n uninstall.sh && bash -n package.sh \
        && bash -n tests/check.sh && bash -n tests/install_test.sh; then
    pass "shell syntax"
else
    fail "shell syntax"
fi

if command -v node >/dev/null; then
    if node --check src/kwin/contents/code/main.js; then pass "kwin script syntax"
    else fail "kwin script syntax"; fi
else
    skip "kwin script syntax (no node - the harness below still runs it)"
fi

# KWin indexes the script through this file, and without KPackageStructure it
# is never loaded while kwinrc says it is enabled (see CLAUDE.md).
if "$PY" -c '
import json, sys
m = json.load(open("src/kwin/metadata.json"))
sys.exit(0 if m.get("KPackageStructure") == "KWin/Script"
         and m.get("KPlugin", {}).get("Id") == "batmonitor" else 1)'; then
    pass "kwin metadata"
else
    fail "kwin metadata"
fi

if out="$(bash tests/install_test.sh 2>&1)"; then
    pass "install/uninstall ($(grep -c '^ok' <<<"$out"))"
else
    fail "install/uninstall"; grep -E '^FAIL' <<<"$out"
fi

if "$PY" -c 'import PySide6.QtQml' 2>/dev/null; then
    out="$(QT_QPA_PLATFORM=offscreen "$PY" tests/kwin_harness.py \
           src/kwin/contents/code/main.js 2>&1)"
    status=$?
    n="$(grep -c '^ok' <<<"$out")"
    if [ "$status" -eq 0 ] && ! grep -q '^FAIL' <<<"$out"; then pass "kwin harness ($n)"
    else fail "kwin harness"; grep '^FAIL' <<<"$out"; fi
else
    skip "kwin harness (no PySide6)"
fi

# The window harness opens a real window for a second or two, and until
# 2026-10-20 it did so on the desktop this was run from: over whatever was
# there, resized to 1382x202 under the hand of whoever was using it - test
# windows were closed by hand, taken for strays, on 2026-10-19. Where KWin
# can run a screen of its own, the bench goes there: a nested `kwin_wayland
# --virtual`, nothing on any monitor, the same checks, under three seconds.
# On a D-Bus of its own that activates nothing - one with the usual service
# directories starts the desktop portals for GTK, and they outlive the bus
# (two were left running the day this was written) - and with a config
# directory of its own, since KWin writes kwinoutputconfig.json for its
# virtual output. 3 when there is no such KWin, or it would not start; the
# display this runs on is then the fallback, as before.
nested_bench() {
    local tmp status
    command -v kwin_wayland >/dev/null && command -v dbus-run-session >/dev/null \
        && [ -n "${XDG_RUNTIME_DIR:-}" ] || return 3
    tmp="$(mktemp -d)" || return 3
    cat > "$tmp/bus.conf" <<'EOF'
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <keep_umask/>
  <listen>unix:tmpdir=/tmp</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
EOF
    # Nothing of the desktop's own display reaches in, so nothing started in
    # there can open a window on it.
    env -u WAYLAND_DISPLAY -u DISPLAY XDG_CONFIG_HOME="$tmp/config" GTK_A11Y=none \
        timeout 120 dbus-run-session --config-file="$tmp/bus.conf" -- bash -c '
            kwin_wayland --virtual --socket "$1" --width 2560 --height 1440 \
                >"$2/kwin.log" 2>&1 &
            k=$!
            for _ in $(seq 100); do
                [ -S "$XDG_RUNTIME_DIR/$1" ] && break
                kill -0 "$k" 2>/dev/null || break
                sleep 0.1
            done
            if [ ! -S "$XDG_RUNTIME_DIR/$1" ]; then kill "$k" 2>/dev/null; exit 3; fi
            WAYLAND_DISPLAY="$1" "$3" tests/window_harness.py
            status=$?
            kill "$k" 2>/dev/null
            wait "$k" 2>/dev/null
            exit "$status"' bench "batmonitor-bench-$$" "$tmp" "$PY"
    status=$?
    rm -rf "$tmp"
    return "$status"
}

out="$(nested_bench 2>&1)"
status=$?
# BENCH_OUT=<file> keeps the bench's own lines, every "ok" with what it read:
# this script prints only its verdict. After `status=$?`, never between:
# put there on 2.9.0's first day, the test of BENCH_OUT was the status read -
# every bench run without it a FAIL, every run with it a pass.
if [ -n "${BENCH_OUT:-}" ]; then printf '%s\n' "$out" > "$BENCH_OUT"; fi
where="virtual screen"
if [ "$status" -eq 3 ]; then
    where="this display"
    if [ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then
        out="$("$PY" tests/window_harness.py 2>&1)"
        status=$?
    else
        where=""
    fi
fi
if [ -z "$where" ]; then
    skip "window harness (no display, no kwin_wayland --virtual)"
else
    n="$(grep -c '^ok' <<<"$out")"
    if [ "$status" -eq 0 ]; then pass "window harness ($n, $where)"
    else
        fail "window harness ($where)"
        # A bench that died before its report - a signal, a timeout - has no
        # FAIL line to show: its exit status and its last words instead.
        grep -E '^FAIL|Error' <<<"$out" \
            || { echo "      exit $status, no FAIL line; the bench's last lines:"
                 tail -n 8 <<<"$out" | sed 's/^/      /'; }
    fi
fi

# Homebrew's own directory as well as PATH: brew puts itself on PATH from a
# login shell's profile, so a script run from anything else - an editor, a
# hook, Claude Code's own shell - does not see what brew installed. Found on
# 2026-09-28: shellcheck had been installed since the 21st and this reported
# it missing the whole time.
SHELLCHECK="$(command -v shellcheck || true)"
for brew_bin in /home/linuxbrew/.linuxbrew/bin "$HOME/.linuxbrew/bin"; do
    [ -n "$SHELLCHECK" ] || { [ -x "$brew_bin/shellcheck" ] && SHELLCHECK="$brew_bin/shellcheck"; }
done
if [ -n "$SHELLCHECK" ]; then
    if "$SHELLCHECK" -S warning install.sh uninstall.sh package.sh tests/check.sh \
            tests/install_test.sh
    then pass "shellcheck"; else fail "shellcheck"; fi
else
    skip "shellcheck (not installed)"
fi

exit "$failed"
