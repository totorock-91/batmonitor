"""batmonitor-statusline.exe: the status line of src/bin, writing in the same data/
as the window beside it."""
import runpy
import sys

import portable

portable.settle()
if getattr(sys, "frozen", False):
    runpy.run_module("batmonitor_statusline", run_name="__main__")
else:
    runpy.run_path(portable.program_dir() + "/../bin/batmonitor-statusline", run_name="__main__")
