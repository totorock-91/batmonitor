#!/usr/bin/env bash
# batmonitor - build a zip to hand to somebody else, or to carry to another
# machine.
#
# The repository is public, so a git clone is the usual way in; this is for a
# machine without git, or for a single file to hand over. The archive holds the
# sources, the installer, the tests, the licence and README.md with its pictures,
# and nothing of the machine it was built on - no __pycache__, no previous dist/, no
# CLAUDE.local.md, and none of the runtime state, which lives in ~/.local/state
# and was never in here to begin with.
#
#   ./package.sh                  -> dist/batmonitor-<version>.zip
#   ./package.sh /run/media/usb   -> there instead
#
# A zip since 2026-09-22, and not the .tar.gz it was: it is what opens with a
# double click on every desktop, and it is what gets attached to a message.
# The mode bits travel inside it, so unzip and the desktops' archive tools
# hand the scripts back executable; `bash install.sh` works either way.
#
# README.md is the project's one document since 2.9.4 (2026-11-29): the
# changelog and the day-by-day log were folded into it. So it always ships.
# CLAUDE.md is only a link to it, for Claude Code, and stays out: a zip would
# carry the same text twice.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$SRC/dist"
for arg in "$@"; do
    case "$arg" in
        -*) echo "usage: $0 [output-dir]" >&2; exit 2 ;;
        *) OUT="$arg" ;;
    esac
done
# Named after the version, as written in the window itself (install.sh reads
# the same line). It was the date until 2026-10-03, and four versions made on
# 2026-10-01 went out under one name, each replacing the one before.
VERSION="$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' "$SRC/src/bin/batmonitor" | head -1)"
[ -n "$VERSION" ] || { echo "package: no VERSION in src/bin/batmonitor" >&2; exit 1; }
NAME="batmonitor-$VERSION"

# What a working copy is made of. Named one by one rather than "everything
# except": a file added here in a year should have to be thought about before
# it ships, and a stray note or capture should not travel by default.
FILES=(install.sh uninstall.sh package.sh README.md LICENSE docs src tests)
for item in "${FILES[@]}"; do
    [ -e "$SRC/$item" ] || { echo "package: missing $item" >&2; exit 1; }
done

mkdir -p "$OUT"
ARCHIVE="$OUT/$NAME.zip"
# Written by python's zipfile rather than by zip(1), which not every machine
# has: sorted, one timestamp for every entry, each file's mode kept and the
# scripts forced executable, and nothing compiled or hidden picked up on the
# way - so the same tree gives the same listing, and the archive says nothing
# about the machine it was built on.
python3 - "$SRC" "$ARCHIVE" "$NAME" "${FILES[@]}" <<'PY'
import os, stat, sys, time, zipfile

src, archive, name, items = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
executable = {"install.sh", "uninstall.sh", "package.sh", "tests/check.sh",
              "tests/install_test.sh", "src/bin/batmonitor",
              "src/bin/batmonitor-open", "src/bin/batmonitor-statusline"}
stamp = time.localtime()[:6]

paths = []
for item in items:
    full = os.path.join(src, item)
    if os.path.isdir(full):
        for root, dirs, files in os.walk(full):
            dirs[:] = sorted(d for d in dirs
                             if d != "__pycache__" and not d.startswith("."))
            for f in files:
                if f.endswith(".pyc") or f.startswith("."):
                    continue
                paths.append(os.path.relpath(os.path.join(root, f), src))
    else:
        paths.append(item)

tmp = archive + ".tmp"
with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    for rel in sorted(paths):
        mode = 0o755 if rel in executable else 0o644
        info = zipfile.ZipInfo("%s/%s" % (name, rel), date_time=stamp)
        info.external_attr = (stat.S_IFREG | mode) << 16
        info.create_system = 3                       # unix, so the mode is read
        info.compress_type = zipfile.ZIP_DEFLATED
        with open(os.path.join(src, rel), "rb") as fh:
            zf.writestr(info, fh.read())
os.replace(tmp, archive)
print("%d files" % len(paths))
PY

# A checksum to carry beside it: a truncated copy is the one failure that
# looks like a bug in the program rather than a bad copy.
if command -v sha256sum >/dev/null; then
    (cd "$OUT" && sha256sum "$NAME.zip" > "$NAME.zip.sha256")
fi

echo "$ARCHIVE  ($(du -h "$ARCHIVE" | cut -f1))"
echo
echo "on the other machine:"
echo "  unzip $NAME.zip"
echo "  cd $NAME && ./install.sh"
