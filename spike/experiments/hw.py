"""The current design: access watchpoint on instr_ptr, write watchpoint on tstate->current_frame."""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcommon import *
GEN = os.environ['SRC'] + '/Python/generated_cases.c.h'
PRO = {i + 2 for i, l in enumerate(open(GEN)) if l.strip() == 'frame->instr_ptr = next_instr;'}
to_module()
f = ev('(long)frame'); ts = ev('(long)&tstate->current_frame'); fn = u64(code(f) + O['co_filename'])
cur = iw = None; ccode = 0
fw = gdb.Breakpoint(f'*(void**){ts}', gdb.BP_WATCHPOINT, gdb.WP_WRITE, internal=True)
assert fw.type == gdb.BP_HARDWARE_WATCHPOINT
gdb.execute('set $left = 0')
C = f'((PyCodeObject*)((*(_PyInterpreterFrame**){ts})->f_executable.bits & ~3))'
fw.condition = f'(*(long*){ts} && ((PyObject*){C})->ob_type == &PyCode_Type && {C}->co_filename == (PyObject*){fn}) || *(long*){ts} == $left'
def watch(x):
    global iw, cur, ccode
    if iw: iw.delete(); iw = None
    cur = x; ccode = code(x) if x else 0
    if x:
        iw = gdb.Breakpoint(f'*(void**){x + O["ip"]}', gdb.BP_WATCHPOINT, gdb.WP_ACCESS, internal=True)
        gdb.execute(f'set $left = {u64(x + O["prev"])}')
    else: gdb.execute('set $left = 0')
watch(f); t = time.time(); stops = n = 0
while n < MAX and cont():
    stops += 1; now = u64(ts)
    if now != cur:
        watch(now if is_script(now) else None); continue
    if not cur or code(cur) != ccode: watch(now if is_script(now) else None); continue
    gdb.execute(f'set $left = {u64(cur + O["prev"])}')
    sal = gdb.selected_frame().find_sal()
    if sal.symtab and sal.symtab.filename.endswith('generated_cases.c.h') and sal.line in PRO:
        ip = u64(cur + O['ip']); log(cur, ip, u16(ip) & 255); n += 1
done(t, stops, n)
