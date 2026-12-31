import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcommon import *
gdb.execute('break main', to_string=True); gdb.execute('run', to_string=True); init()
inf().write_memory(ev('(long)&spyc_script'), SCRIPT.encode() + b'\0'); gdb.execute('set var spyc_armed = 1')
gdb.Breakpoint('spyc_stop', internal=True)
gdb.execute('set record full insn-number-max unlimited')
for _ in range(3): cont()
try:
    gdb.execute('record full')
    for i in range(14):
        t = time.time(); r = gdb.execute('continue', to_string=True); print('RESULT record', i, round(time.time() - t, 2), 's op', ev('spyc_at.op'), flush=True)
except gdb.error as e: print('RESULT error', str(e)[:200])
