"""batmonitor.exe: what batmonitor-open does on Linux, then the window itself.

    batmonitor.exe                  the window, or the one already up, in front
    batmonitor.exe --version
    batmonitor.exe --refresh-quota  the window's own child: one /usage request

There is no hook and no anchoring here: the window is opened by hand and stays
where it is put. The log is this file's work, since nothing started the program
with one: a program without a console has nowhere else to say anything.
"""
import os
import sys

import portable

STATE = os.path.join(portable.settle(), "batmonitor")
LOG = os.path.join(STATE, "window.log")
LOG_MAX = 256 * 1024                             # as batmonitor-open has it


def open_log():
    """Send all this process says to window.log: Python's by its files, and
    GTK's, which writes on the C descriptors, by those."""
    try:
        os.makedirs(STATE, exist_ok=True)
        log = open(LOG, "a", encoding="utf-8", buffering=1)
    except OSError:
        log = open(os.devnull, "w")
    os.dup2(log.fileno(), 1)
    os.dup2(log.fileno(), 2)
    sys.stdout = sys.stderr = log


def set_log_aside():
    try:
        if os.path.getsize(LOG) > LOG_MAX:
            os.replace(LOG, LOG + ".1")
    except OSError:
        pass                                     # no log yet, or a refresher in it


def run_app():
    """src/bin/batmonitor, which runs its main() as it is read."""
    if getattr(sys, "frozen", False):
        import batmonitor_app                    # noqa: F401 - its copy, see build.sh
    else:
        import runpy
        runpy.run_path(os.path.join(portable.program_dir(), "..", "bin", "batmonitor"))


def main():
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, os.path.join(portable.program_dir(), "..", "lib"))
    if "--refresh-quota" in sys.argv[1:]:
        open_log()
        import claude_usage
        claude_usage._refresh_main()
        return
    import win
    if "--version" in sys.argv[1:]:
        if sys.stdout is None and win.kernel32.AttachConsole(-1):
            sys.stdout = open("CONOUT$", "w")    # the terminal it was typed in
        run_app()
        return
    if not win.first_instance("org.totorock.batmonitor"):
        win.show_window("batmonitor")
        return
    set_log_aside()
    open_log()
    run_app()


if __name__ == "__main__":
    main()
