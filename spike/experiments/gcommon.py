"""Shared by the gdb candidates: reads frames with raw memory reads, so the numbers show the mechanism's cost."""
import os, struct, sys, time
import gdb
for s in ('pagination off', 'confirm off', 'disable-randomization on', 'print thread-events off',
          'debuginfod enabled off', 'breakpoint pending on'):
    gdb.execute('set ' + s)
SCRIPT = os.path.abspath(gdb.parameter('args').split()[0])
OUT = open(os.environ['OUT'], 'w')
MAX = int(os.environ.get('MAX', '10000000'))
gdb.execute('set args ' + gdb.parameter('args') + ' >/dev/null 2>&1')
inf = gdb.selected_inferior
def u64(a): return struct.unpack('<Q', bytes(inf().read_memory(a, 8)))[0]
def u16(a): return struct.unpack('<H', bytes(inf().read_memory(a, 2)))[0]
def ev(e): return int(gdb.parse_and_eval(e))
def off(t, f): return ev(f'(long)&(({t}*)0)->{f}')
O = {}
def init():
    for f in ('co_filename', 'co_name', 'co_code_adaptive', '_co_firsttraceable'):
        O[f] = off('PyCodeObject', f)
    O['ip'] = off('_PyInterpreterFrame', 'instr_ptr'); O['prev'] = off('_PyInterpreterFrame', 'previous')
    O['type'] = off('PyObject', 'ob_type'); O['code'] = ev('(long)&PyCode_Type')
    O['ascii'] = ev('sizeof(PyASCIIObject)')
def text(o):
    n = u64(o + 16)
    return bytes(inf().read_memory(o + O['ascii'], n)).decode('latin1')
def code(frame):
    c = u64(frame) & ~3
    return c if c and u64(c + O['type']) == O['code'] else 0
names = {}
def is_script(frame):
    c = code(frame) if frame else 0
    return bool(c) and text(u64(c + O['co_filename'])) == SCRIPT
def log(frame, ip, op):
    c = code(frame)
    if c not in names: names[c] = text(u64(c + O['co_name']))
    OUT.write(f"{names[c]} {(ip - c - O['co_code_adaptive']) // 2} {op}\n")
def to_module():
    """Stop when the eval loop starts the script's module frame."""
    b = gdb.Breakpoint('_PyEval_EvalFrameDefault', internal=True)
    gdb.execute('run', to_string=True); init()
    while not is_script(ev('frame')): gdb.execute('continue', to_string=True)
    b.delete()
def alive(): return inf().pid != 0
def cont():
    try: gdb.execute('continue', to_string=True)
    except gdb.error: pass
    return alive()
def done(t, stops, n):
    OUT.close()
    print(f'RESULT {os.path.basename(SCRIPT)} secs={time.time()-t:.2f} stops={stops} shown={n} ms_per_stop={1000*(time.time()-t)/max(stops,1):.3f}')
    if alive(): gdb.execute('kill')
