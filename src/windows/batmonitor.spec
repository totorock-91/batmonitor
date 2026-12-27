# What PyInstaller puts in the Windows program: run by build.sh, which prepares
# the directory named by BATMONITOR_BUILD. One folder and two programs, which
# share it: the window, and the status line for Claude Code.
import os

from PyInstaller.depend.bindepend import get_imports

HERE = SPECPATH                                                         # noqa: F821
SRC = os.path.dirname(HERE)
BUILD = os.environ["BATMONITOR_BUILD"]
ICONS = os.path.join(SRC, "icons")
# Nothing here asks for these, and a hook or the library drags them in.
UNUSED = ["tkinter", "PIL", "numpy", "unittest", "pydoc", "gi.repository.Gst",
          "gi.repository.GstVideo"]


def analysis(script, datas=(), hidden=()):
    return Analysis(                                                    # noqa: F821
        [os.path.join(HERE, script)], pathex=[BUILD, os.path.join(SRC, "lib"), HERE],
        datas=list(datas), hiddenimports=list(hidden), excludes=UNUSED,
        # GTK brings its translations and two icon themes, 40 MB of them: the
        # window has no text of GTK's and one icon, its own.
        hooksconfig={"gi": {"module-versions": {"Gtk": "4.0"}, "icons": [], "themes": [],
                            "languages": []}})


# What GTK calls by name, through its typelibs, and no other library links to.
CALLED = ("libgtk-4", "libpython", "libgirepository", "libharfbuzz-gobject", "libcairo-gobject",
          "libpangocairo", "libgraphene")


def trim(a):
    """Leave out what this window has no use for: every font of the machine it is
    built on, and the decoders of a dozen image formats - its one image is a png,
    which GTK reads by itself - with the 60 MB of video codecs behind them."""
    a.datas = [d for d in a.datas
               if not d[0].replace("\\", "/").startswith(("share/fonts", "lib/gdk-pixbuf"))]
    kept = [b for b in a.binaries if "gdk-pixbuf" not in b[0].replace("\\", "/")]
    at = {os.path.basename(b[0]).lower(): b for b in kept}
    # From Python's own modules, which are in directories of theirs, and from what
    # is called by name, down their imports.
    todo = [name for name in at
            if "/" in at[name][0].replace("\\", "/") or name.startswith(CALLED)]
    needed = set()
    while todo:
        name = todo.pop()
        if name in at and name not in needed:
            needed.add(name)
            todo += [os.path.basename(n).lower() for n, _ in get_imports(at[name][1])]
    a.binaries = [b for b in kept if os.path.basename(b[0]).lower() in needed]


def program(a, name, console):
    return EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name=name,  # noqa: F821
               console=console, upx=False, icon=os.path.join(BUILD, "batmonitor.ico"),
               version=os.path.join(BUILD, name + ".version"))


window = analysis("launch.py", hidden=["batmonitor_app"], datas=[
    (os.path.join(ICONS, "bat.png"), "."),
    (os.path.join(ICONS, "hicolor"), "share/icons/hicolor"),
    (os.path.join(BUILD, "fonts"), "fonts")])
status = analysis("statusline.py", hidden=["batmonitor_statusline"])
trim(window)
trim(status)
COLLECT(program(window, "batmonitor", False), window.binaries, window.datas,  # noqa: F821
        program(status, "batmonitor-statusline", True), status.binaries, status.datas,
        name="batmonitor", upx=False)
