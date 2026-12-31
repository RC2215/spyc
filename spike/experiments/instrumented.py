import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcommon import *
gdb.execute('break main', to_string=True); gdb.execute('run', to_string=True); init()
inf().write_memory(ev('(long)&spyc_script'), SCRIPT.encode() + b'\0'); gdb.execute('set var spyc_armed = 1')
gdb.Breakpoint('spyc_stop', internal=True)
for _ in range(int(os.environ['AT'])): cont()
gdb.execute('set var spyc_c_armed = 1'); gdb.Breakpoint('spyc_c_stop', internal=True); t = time.time(); n = 0; names = []
while cont() and gdb.newest_frame().name() == 'spyc_c_stop':
    n += 1; names.append(gdb.block_for_pc(ev('(long)spyc_c_fn')).function.name if gdb.block_for_pc(ev('(long)spyc_c_fn')) else '?')
print('RESULT functions entered', n, round(time.time() - t, 2), 's; getcwd seen:', 'getcwd' in names, names[:12])
