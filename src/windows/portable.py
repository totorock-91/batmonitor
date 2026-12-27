"""Where the Windows program keeps what it writes: in data/, beside itself.

Carried on a key or dropped in a folder, it leaves nothing on the machine it
ran on. The modules already ask XDG_STATE_HOME and XDG_CONFIG_HOME where to
write, so that is all there is to say - and GTK, which asks the same, follows.
"""
import os
import sys


def program_dir():
    return os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, "frozen", False) else __file__))


def _writable(path):
    probe = os.path.join(path, ".%d.tmp" % os.getpid())
    try:
        os.makedirs(path, exist_ok=True)
        with open(probe, "w"):
            pass
        os.unlink(probe)
        return True
    except OSError:
        return False


def settle():
    """Point the modules at data/, and return it. Under the user's own
    directory where the program's cannot be written to: Program Files, a
    read-only share. To be called before the modules are imported."""
    data = os.path.join(program_dir(), "data")
    if not _writable(data):
        data = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                            "batmonitor")
    for name in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        os.environ.setdefault(name, data)
    return os.environ["XDG_STATE_HOME"]
