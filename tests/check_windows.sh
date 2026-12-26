#!/usr/bin/env bash
# batmonitor - every check of the Windows program, in one go: check.sh's twin, in
# MSYS2's UCRT64 terminal.
#
#   bash tests/check_windows.sh
#
# It builds the program first (src/windows/build.sh says what that takes), while
# the bench runs on the sources, then opens and closes the program itself. Every
# window opens on a desktop nobody sees (hidden.py), nothing is asked of /usage,
# and no state but the benches' own is read or written.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
export PYTHONDONTWRITEBYTECODE=1
TMP="$(mktemp -d)" || exit 1
trap 'rm -rf "$TMP"' EXIT
failed=0

# The bench wants the font the build carries, and not to wait for the build.
mkdir "$TMP/fonts"
cp /ucrt64/share/fonts/TTF/AdwaitaMonoNerdFontMono-{Regular,Bold}.ttf "$TMP/fonts/"

report() {                                       # name, status, output
    local n; n="$(grep -c '^ok' "$3")"
    grep '^skip' "$3"
    if [ "$2" -eq 0 ] && ! grep -q '^FAIL' "$3"; then
        printf 'ok    %s (%s)\n' "$1" "$n"
        return
    fi
    printf 'FAIL  %s (exit %s)\n' "$1" "$2"; failed=1
    grep -E '^FAIL|Error' "$3" || tail -n 12 "$3"
}

bash src/windows/build.sh >"$TMP/build" 2>&1 & build=$!
BATMONITOR_FONTS="$(cygpath -m "$TMP/fonts")" timeout 120 \
    python tests/hidden.py python tests/window_harness.py >"$TMP/window" 2>&1 & window=$!
wait "$window"; report "window harness" $? "$TMP/window"
wait "$build"; status=$?
if [ "$status" -eq 0 ]; then
    grep '^build: .*/' "$TMP/build" | sed 's/^build:/ok    build:/'
    BATMONITOR_EXE=build/out/batmonitor/batmonitor.exe timeout 200 \
        python tests/hidden.py python tests/windows_harness.py >"$TMP/windows" 2>&1
    report "windows harness, the program included" $? "$TMP/windows"
else
    printf 'FAIL  build (exit %s)\n' "$status"; failed=1
    tail -n 20 "$TMP/build"
fi
if [ -n "${BENCH_OUT:-}" ]; then
    cat "$TMP/window" "$TMP/windows" "$TMP/build" >"$BENCH_OUT" 2>/dev/null
fi
exit "$failed"
