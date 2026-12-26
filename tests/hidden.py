"""Run a command on a Windows desktop of its own, which nobody sees.

    python tests/hidden.py <program> [arguments]

What kwin_wayland --virtual is to check.sh on Linux: a bench opens real windows,
and none of them on the screen of whoever is using the machine. Whatever the
command starts comes with it. Exits with the command's own status.
"""
import ctypes as C
import subprocess
import sys
from ctypes import wintypes as W


class StartupInfo(C.Structure):
    _fields_ = [("size", W.DWORD), ("reserved", W.LPWSTR), ("desktop", W.LPWSTR),
                ("title", W.LPWSTR), ("geometry", W.DWORD * 7), ("flags", W.DWORD),
                ("show", W.WORD), ("reserved_size", W.WORD), ("reserved_bytes", C.c_void_p),
                ("stdin", W.HANDLE), ("stdout", W.HANDLE), ("stderr", W.HANDLE)]


class ProcessInfo(C.Structure):
    _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE), ("pid", W.DWORD), ("tid", W.DWORD)]


def run(command, name="batmonitor-bench"):
    kernel32 = C.WinDLL("kernel32", use_last_error=True)
    user32 = C.WinDLL("user32", use_last_error=True)
    user32.CreateDesktopW.restype = W.HANDLE
    user32.CreateDesktopW.argtypes = [W.LPCWSTR, C.c_void_p, C.c_void_p, W.DWORD, W.DWORD,
                                      C.c_void_p]
    kernel32.GetStdHandle.restype = W.HANDLE
    kernel32.CreateProcessW.argtypes = [W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL,
                                        W.DWORD, C.c_void_p, W.LPCWSTR, C.c_void_p, C.c_void_p]
    kernel32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    desktop = user32.CreateDesktopW(name, None, None, 0, 0x10000000, None)      # GENERIC_ALL
    if not desktop:
        raise C.WinError(C.get_last_error())
    start, info = StartupInfo(), ProcessInfo()
    start.size, start.desktop, start.flags = C.sizeof(start), name, 0x100       # USESTDHANDLES
    start.stdin, start.stdout, start.stderr = (kernel32.GetStdHandle(W.DWORD(-n & 0xFFFFFFFF))
                                               for n in (10, 11, 12))
    for handle in (start.stdin, start.stdout, start.stderr):
        if handle:
            kernel32.SetHandleInformation(W.HANDLE(handle), 1, 1)               # inherited
    line = C.create_unicode_buffer(subprocess.list2cmdline(command))
    if not kernel32.CreateProcessW(None, line, None, None, True, 0, None, None,
                                   C.byref(start), C.byref(info)):
        raise C.WinError(C.get_last_error())
    kernel32.WaitForSingleObject(info.process, 0xFFFFFFFF)
    status = W.DWORD()
    kernel32.GetExitCodeProcess(W.HANDLE(info.process), C.byref(status))
    return status.value


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
