"""sys.monitoring: which opcodes really run under each kind of event."""
import sys, dis
mon = sys.monitoring; E = mon.events
SRC = '''
def add(a, b):
    return a + b
def work(n):
    total = 0
    for i in range(n):
        total = add(total, i)
    return total
'''
def ops(kind):
    ns = {}; exec(compile(SRC, 's', 'exec'), ns)
    codes = [ns['add'].__code__, ns['work'].__code__]
    if kind:
        mon.use_tool_id(0, 'x')
        for ev in E.__dict__ if False else ['LINE','INSTRUCTION','PY_START','PY_RETURN']: mon.register_callback(0, getattr(E, ev), lambda *a: None)
        for c in codes: mon.set_local_events(0, c, kind)
    for _ in range(3): ns['work'](50)
    r = [sorted({i.opname for i in dis.get_instructions(c, adaptive=True) if any(k in i.opname for k in ('FOR_ITER','BINARY_OP','CALL','RESUME','RETURN','INSTR'))}) for c in codes]
    if kind: mon.free_tool_id(0)
    return r
for name, k in [('none', 0), ('LINE', E.LINE), ('INSTRUCTION', E.INSTRUCTION), ('PY_START|PY_RETURN', E.PY_START | E.PY_RETURN)]: print(f'{name:20}', ops(k))
