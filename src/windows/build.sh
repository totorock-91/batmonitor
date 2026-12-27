#!/usr/bin/env bash
# batmonitor - build the portable Windows program:
#   dist/batmonitor-<version>-windows.zip + .sha256
#
# In MSYS2's UCRT64 terminal, from anywhere:
#   U=mingw-w64-ucrt-x86_64
#   pacman -S --needed $U-{gtk4,python,python-gobject,pyinstaller,python-pillow,ttf-adwaita-mono-nerd}
#   bash src/windows/build.sh
#
# The folder it zips stands on its own - Python, GTK 4 and the font inside - and
# writes only in its data/ (portable.py).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
export PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1

fail() { echo "build: $*" >&2; exit 1; }
for tool in python pyinstaller; do
    [[ "$(command -v "$tool")" == /ucrt64/* ]] || fail "no $tool of MSYS2's UCRT64 (see the top)"
done
FONTS=/ucrt64/share/fonts/TTF
[ -f "$FONTS/AdwaitaMonoNerdFontMono-Regular.ttf" ] || fail "no Adwaita Mono (see the top)"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' src/bin/batmonitor | head -1)"
[ -n "$VERSION" ] || fail "no VERSION in src/bin/batmonitor"

BUILD="$ROOT/build"
OUT="$ROOT/dist"
rm -rf "$BUILD"
mkdir -p "$BUILD/fonts" "$OUT"
# The two scripts under the names of modules, which is all PyInstaller collects.
cp src/bin/batmonitor "$BUILD/batmonitor_app.py"
cp src/bin/batmonitor-statusline "$BUILD/batmonitor_statusline.py"
cp "$FONTS"/AdwaitaMonoNerdFontMono-{Regular,Bold}.ttf "$BUILD/fonts/"

python - "$BUILD" "$VERSION" <<'PY'
import os, sys
from PIL import Image, ImageDraw

build, version = sys.argv[1:]
# The bat is white, for a dark desktop: on Windows' white folders it would not be
# seen, so it stands on the window's own ground here.
sizes = (16, 24, 32, 48, 64, 128, 256)
images = []
for size in sizes:
    big = size * 4
    ground = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(ground).rounded_rectangle((0, 0, big - 1, big - 1), big // 6, (13, 15, 17, 255))
    bat = Image.open("src/icons/hicolor/512x512/apps/org.totorock.batmonitor.png").convert("RGBA")
    bat = bat.resize((big * 7 // 8,) * 2, Image.LANCZOS)
    ground.alpha_composite(bat, ((big - bat.width) // 2,) * 2)
    images.append(ground.resize((size, size), Image.LANCZOS))
images[-1].save(os.path.join(build, "batmonitor.ico"), sizes=[(s, s) for s in sizes],
                append_images=images[:-1])
numbers = tuple(int(n) for n in version.split(".")) + (0,)
for name, what in (("batmonitor", "Batmonitor"),
                   ("batmonitor-statusline", "Batmonitor - Claude Code status line")):
    strings = {"ProductName": "Batmonitor", "FileDescription": what, "FileVersion": version,
               "ProductVersion": version, "OriginalFilename": name + ".exe",
               "LegalCopyright": "MIT"}
    with open(os.path.join(build, name + ".version"), "w", encoding="utf-8") as fh:
        fh.write("VSVersionInfo(ffi=FixedFileInfo(filevers=%r, prodvers=%r), kids=[StringFileInfo("
                 "[StringTable('040904B0', [%s])]), VarFileInfo([VarStruct('Translation', "
                 "[0x0409, 1200])])])" % (numbers, numbers, ", ".join(
                     "StringStruct(%r, %r)" % pair for pair in strings.items())))
PY

echo "build: compiling $VERSION"
BATMONITOR_BUILD="$(cygpath -m "$BUILD")" pyinstaller --noconfirm --log-level WARN \
    --distpath "$BUILD/out" --workpath "$BUILD/work" src/windows/batmonitor.spec
APP="$BUILD/out/batmonitor"

# The licences of what goes along: the package each library comes from, its own
# licence files where it has any, and one list of them all - version, licence and
# where the source is, which the LGPL ones ask for.
mkdir -p "$APP/licenses"
cp LICENSE "$APP/licenses/batmonitor.txt"
U=mingw-w64-ucrt-x86_64-
mapfile -t PACKAGES < <({
    find "$APP" -name '*.dll' -printf '/ucrt64/bin/%f\n' | sort -u | while read -r dll; do
        if [ -e "$dll" ]; then echo "$dll"; fi
    done | xargs pacman -Qoq
    echo "${U}python-gobject"
    echo "${U}ttf-adwaita-mono-nerd"
} | sort -u)
LC_ALL=C pacman -Qi "${PACKAGES[@]}" \
    | sed -n "s/^Name *: $U/\n/p; s/^\(Version\|URL\|Licenses\) *: /    /p" > "$APP/licenses/PACKAGES.txt"
pacman -Ql "${PACKAGES[@]}" | sed -n "s|^$U\([^ ]*\) \(/ucrt64/share/licenses/.*[^/]\)$|\1 \2|p" \
    | while read -r package file; do
        mkdir -p "$APP/licenses/$package"
        cp "$file" "$APP/licenses/$package/"
    done
[ "$(grep -c '^    http' "$APP/licenses/PACKAGES.txt")" -eq "${#PACKAGES[@]}" ] \
    || fail "a package without its licence line in PACKAGES.txt"

NAME="batmonitor-$VERSION-windows"
python - "$APP" "$OUT/$NAME.zip" "$NAME" <<'PY'
import os, sys, zipfile
app, archive, name = sys.argv[1:]
with zipfile.ZipFile(archive + ".tmp", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
    for root, dirs, files in os.walk(app):
        dirs[:] = sorted(d for d in dirs if not (root == app and d == "data"))
        for f in sorted(files):
            path = os.path.join(root, f)
            zf.write(path, os.path.join(name, os.path.relpath(path, app)))
os.replace(archive + ".tmp", archive)
PY
(cd "$OUT" && sha256sum "$NAME.zip" > "$NAME.zip.sha256")
echo "build: $(du -sh "$APP" | cut -f1) in $APP"
echo "build: $OUT/$NAME.zip ($(du -h "$OUT/$NAME.zip" | cut -f1))"
