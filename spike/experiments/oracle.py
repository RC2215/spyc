import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcommon import *
to_module()
base = ev('(long)&opcode_targets_table'); addrs = {}
for op in range(256): addrs.setdefault(u64(base + 8 * op), op)
unknown = ev('(long)&&_unknown_opcode') if False else None
for a in addrs: gdb.Breakpoint(f'*{a}', internal=True)
t = time.time(); stops = n = 0
while n < MAX and cont():
    pc = ev('(long)$pc'); stops += 1
    if pc not in addrs: continue
    f = ev('(long)frame')
    if is_script(f): log(f, ev('(long)next_instr'), addrs[pc]); n += 1
done(t, stops, n)
