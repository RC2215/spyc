import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcommon import *
gdb.execute('set exec-wrapper env LD_PRELOAD=' + os.path.join(os.path.dirname(os.path.abspath(__file__)), 'table.so'))
b = gdb.Breakpoint('_PyEval_EvalFrameDefault', internal=True); gdb.execute('run', to_string=True); init(); b.delete()
base = ev('(long)&opcode_targets_table')
inf().write_memory(ev('(long)&orig'), bytes(inf().read_memory(base, 2048)))
for v, n in (('frame', 'off_frame'), ('next_instr', 'off_next'), ('opcode', 'off_op'), ('stack_pointer', 'off_sp')):
    gdb.execute(f"set var {n} = (long)&{v} - (long)$rbp")
inf().write_memory(ev('(long)&script'), SCRIPT.encode() + b'\0')
inf().write_memory(base, struct.pack('<Q', ev('(long)&tramp')) * 256)
gdb.execute('set var armed = 1'); gdb.Breakpoint('table_stop', internal=True)
A = ev('(long)&at'); t = time.time(); n = 0
while n < MAX and cont():
    fr, ip, sp, op = struct.unpack('<QQQQ', bytes(inf().read_memory(A, 32))); log(fr, ip, op); n += 1
done(t, n, n)
