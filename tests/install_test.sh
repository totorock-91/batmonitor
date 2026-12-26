#!/usr/bin/env bash
# install.sh and uninstall.sh, run for real against a HOME made for the
# occasion - the code that touches the user's files, which nothing else
# tested until 2026-09-28.
#
# Nothing of the machine is touched: `env -i` leaves no XDG_* variable to
# point back at the real home, D-Bus points at nothing, and --no-apply keeps
# the installer away from KWin and from any running window. About a second.
#
# The settings.json it starts from is the awkward kind: somebody else's hook
# already there, an accent, private permissions, and a symlink into a
# "dotfiles" directory. All four must survive an install and an uninstall.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
SRC="$PWD"
H="$(mktemp -d -t batmonitor-home-XXXX)"
trap 'rm -rf "$H"' EXIT
failed=0
check() {   # what, command...
    local what="$1"; shift
    if "$@" >/dev/null 2>&1; then echo "ok    $what"; else echo "FAIL  $what"; failed=1; fi
}
run() {     # script, args...
    env -i HOME="$H" PATH=/usr/bin:/bin USER="${USER:-user}" \
        DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
        bash "$SRC/$1" "${@:2}"
}

mkdir -p "$H/dotfiles" "$H/.claude" "$H/.local/share/applications"
cat > "$H/dotfiles/settings.json" <<'EOF'
{"note": "réglages", "hooks": {"SessionStart": [
  {"hooks": [{"type": "command", "command": "echo someone-else"}]}]}}
EOF
chmod 600 "$H/dotfiles/settings.json"
ln -s "$H/dotfiles/settings.json" "$H/.claude/settings.json"
# What an install older than 2026-09-28 left: the menu entry's former name.
echo "[Desktop Entry]" > "$H/.local/share/applications/batmonitor.desktop"
S="$H/.claude/settings.json"
hooks() { python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
print(" ".join(h["command"].rsplit("/", 1)[-1]
      for e in d.get("hooks", {}).get("SessionStart", []) for h in e["hooks"]))' "$S"; }

out="$(run install.sh --no-apply 2>"$H/install.err")"; status=$?
check "install exits 0" test "$status" -eq 0
if command -v kpackagetool6 >/dev/null && command -v plasmashell >/dev/null; then
    # env -i leaves no display, and plasmashell aborts at startup without
    # one: a core dump per install until 2026-10-16. Not started at all now.
    check "plasmashell not started without a display" \
        grep -qF "no display to ask plasmashell" "$H/install.err"
fi
check "hook added beside the other one" test "$(hooks)" = "echo someone-else batmonitor-open"
check "settings.json still a symlink" test -L "$S"
check "settings.json still private (600)" test "$(stat -c %a "$H/dotfiles/settings.json")" = 600
check "accent kept as written" grep -q 'réglages' "$H/dotfiles/settings.json"
check "old menu entry removed" test ! -e "$H/.local/share/applications/batmonitor.desktop"
D="$H/.local/share/applications/org.totorock.batmonitor.desktop"
check "menu entry installed" test -f "$D"
check "no @BIN@ left in Exec" grep -q "^Exec=$H/.local/bin/batmonitor-open --free$" "$D"
if command -v desktop-file-validate >/dev/null; then
    check "menu entry validates" desktop-file-validate "$D"
fi
check "nine icon sizes" test "$(ls "$H"/.local/share/icons/hicolor/*/apps/org.totorock.batmonitor.png | wc -l)" = 9
check "bat.png beside the modules" test -f "$H/.local/share/batmonitor/bat.png"
check "scripts start with an absolute python" grep -q '^#!/' "$H/.local/bin/batmonitor"
want="batmonitor $(sed -n 's/^VERSION = "\(.*\)"$/\1/p' "$SRC/src/bin/batmonitor")"
check "installer says the version" grep -qF "$want installed" <<<"$out"
check "--version says it too" test "$(env -i HOME="$H" "$H/.local/bin/batmonitor" --version 2>/dev/null)" = "$want"
statusline() { python3 -c 'import json,sys
print(((json.load(open(sys.argv[1])).get("statusLine") or {}).get("command") or "").rsplit("/", 1)[-1])' "$S"; }
check "status line added" test "$(statusline)" = batmonitor-statusline
# What Claude Code hands its status line, trimmed to what is read: the
# figures land beside the quota cache and the status line says the context.
L="$H/.local/state/batmonitor/claude-live.json"
said="$(echo '{"session_id": "abc-123", "context_window": {"context_window_size": 1000000, "used_percentage": 54},
  "rate_limits": {"five_hour": {"used_percentage": 40, "resets_at": 1790764800},
  "seven_day": {"used_percentage": 49.5, "resets_at": 1791111600}}}' \
  | env -i HOME="$H" "$H/.local/bin/batmonitor-statusline")"
check "status line prints the context" test "$said" = "context 54%"
check "status line writes the session figure" python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
assert d["five_hour"]["percent"] == 40 and d["seven_day"]["percent"] == 49.5 and d["at"] > 0' "$L"
# The status line also runs without a reply, for a session at rest, with the
# figures of its own last one: older than what another session wrote since,
# they are left out (2.9.9). The next reply, or the next window, is not.
for case in "20 1790764800 40 older, same window: left out" \
            "90 1790746800 40 of the window before: left out" \
            "41 1790764800 41 the next reply: written" \
            "3 1790782800 3 lower, but the window after: written"; do
    read -r percent resets want what <<<"$case"
    echo '{"rate_limits": {"five_hour": {"used_percentage": '"$percent"', "resets_at": '"$resets"'}}}' \
      | env -i HOME="$H" "$H/.local/bin/batmonitor-statusline"
    check "status line, $what" python3 -c 'import json,sys
assert json.load(open(sys.argv[1]))["five_hour"]["percent"] == float(sys.argv[2])' "$L" "$want"
done
echo '["not ours"]' > "$L"
echo '{"rate_limits": {"five_hour": {"used_percentage": 7, "resets_at": 1790764800}}}' \
  | env -i HOME="$H" "$H/.local/bin/batmonitor-statusline"
check "status line, over a file of another shape: written" grep -q '"percent":7' "$L"
check "status line writes the session's window size" python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
assert d["size"] == 1000000 and d["pct"] == 54' "$H/.local/state/batmonitor/context/abc-123.json"
# The tokens its percentage is made from, which the window needs beside it;
# and none given - after a /compact, before the next reply - leaves them be.
for usage in '{"input_tokens": 5, "output_tokens": 90, "cache_creation_input_tokens": 995, "cache_read_input_tokens": 119000}, "used_percentage": 30' \
             'null, "used_percentage": 0'; do
    echo '{"session_id": "abc-124", "context_window": {"context_window_size": 1000000, "current_usage": '"$usage"'}}' \
      | env -i HOME="$H" "$H/.local/bin/batmonitor-statusline" >/dev/null
    check "status line writes the tokens counted, and keeps them over none" python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
assert d["tokens"] == 120000 and d["pct"] == 30' "$H/.local/state/batmonitor/context/abc-124.json"
done
echo '{"session_id": "../../evil", "context_window": {"context_window_size": 5}}' \
  | env -i HOME="$H" "$H/.local/bin/batmonitor-statusline"
check "a session id that is not a name writes nothing" test ! -e "$H/.local/state/evil.json"
rm -f "$L"
said="$(echo '{"model": {"id": "x"}}' | env -i HOME="$H" "$H/.local/bin/batmonitor-statusline")"
check "no rate_limits, nothing written" test ! -e "$L"
check "no context_window, nothing printed" test -z "$said"
said="$(echo '{"context_window": {"context_window_size": 200000, "used_percentage": null}}' \
  | env -i HOME="$H" "$H/.local/bin/batmonitor-statusline")"
check "before the first reply, context 0%" test "$said" = "context 0%"

out="$(run install.sh --no-apply)"
check "second install: hook already there" grep -q "hook already in" <<<"$out"
check "second install: still one copy" test "$(hooks)" = "echo someone-else batmonitor-open"
check "second install: status line already there" grep -q "status line already in" <<<"$out"

# Somebody else's status line is theirs: left as it was, and said.
mkdir -p "$H/linecfg"
printf '{"statusLine": {"type": "command", "command": "my-line"}}\n' > "$H/linecfg/settings.json"
out="$(env -i HOME="$H" PATH=/usr/bin:/bin CLAUDE_CONFIG_DIR="$H/linecfg" \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
    bash "$SRC/install.sh" --no-apply 2>&1)"
check "someone else's status line kept" grep -q '"command": "my-line"' "$H/linecfg/settings.json"
check "someone else's status line: said so" grep -q "already has a status line" <<<"$out"

# A settings.json of a shape nobody expects must be left alone, not crash.
printf '{"hooks": 5}\n' > "$H/odd.json"
cp "$H/odd.json" "$H/odd.before"
mkdir -p "$H/oddcfg" && cp "$H/odd.json" "$H/oddcfg/settings.json"
env -i HOME="$H" PATH=/usr/bin:/bin CLAUDE_CONFIG_DIR="$H/oddcfg" \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
    bash "$SRC/install.sh" --no-apply >"$H/odd.out" 2>&1
status=$?
check "odd settings.json left as it was" cmp -s "$H/oddcfg/settings.json" "$H/odd.before"
# To its end all the same: a window it closed has to be opened again (2.9.9).
check "odd settings.json: install goes on, and says so at the end" \
    grep -q "installed, but not the Claude Code hook" "$H/odd.out"
check "odd settings.json: still an error" test "$status" -eq 1

# The uninstall says what it took out, and only that: beside somebody else's
# status line it takes the hook alone, and said "hook and status line" until
# 2.9.1 (seen on this machine on 2026-11-21).
out="$(env -i HOME="$H" PATH=/usr/bin:/bin CLAUDE_CONFIG_DIR="$H/linecfg" \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
    bash "$SRC/uninstall.sh" 2>&1)"
check "beside another status line: says the hook was removed" \
    grep -q "^hook removed from $H/linecfg/settings.json" <<<"$out"
check "beside another status line: says nothing of a status line" \
    test -z "$(grep 'status line' <<<"$out")"
check "beside another status line: that line kept" \
    grep -q '"command": "my-line"' "$H/linecfg/settings.json"
check "beside another status line: our hook gone" \
    test -z "$(grep batmonitor-open "$H/linecfg/settings.json")"
# Everything of ours is gone from that install now; the main one is next.
run install.sh --no-apply >/dev/null 2>&1

out="$(run uninstall.sh)"; status=$?
check "uninstall exits 0" test "$status" -eq 0
check "says the hook and the status line were removed" \
    grep -q "^hook and status line removed from" <<<"$out"
check "only the other hook remains" test "$(hooks)" = "echo someone-else"
check "status line removed" test -z "$(statusline)"
check "settings.json still a symlink after uninstall" test -L "$S"
check "still private after uninstall" test "$(stat -c %a "$H/dotfiles/settings.json")" = 600
check "programs removed" test ! -e "$H/.local/bin/batmonitor"
check "menu entry removed" test ! -e "$D"
no_icons() {
    local f
    for f in "$H"/.local/share/icons/hicolor/*/apps/org.totorock.*; do
        [ -e "$f" ] && return 1
    done
    return 0
}
check "icons removed" no_icons
if command -v kwriteconfig6 >/dev/null; then
    check "kwinrc key removed" test -z "$(grep batmonitorEnabled "$H/.config/kwinrc" 2>/dev/null)"
fi
exit "$failed"
