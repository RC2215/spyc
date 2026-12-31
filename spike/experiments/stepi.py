"""Current cdive: single machine steps until a new C function that is not plumbing. Prints where each dive lands."""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcommon import *
PLUMB = set('''_Py_VectorCallInstrumentation_StackRefSteal _Py_LoadAttr_StackRefSteal check_periodics _Py_LeaveRecursiveCallPy
PyObject_Vectorcall _PyObject_VectorcallTstate _PyObjectArray_FromStackRefArray _PyFunction_Vectorcall _PyEval_Vector
_PyEval_EvalFrameDefault'''.split())
gdb.execute('break main', to_string=True); gdb.execute('run', to_string=True); init()
inf().write_memory(ev('(long)&spyc_script'), SCRIPT.encode() + b'\0'); gdb.execute('set var spyc_armed = 1')
gdb.Breakpoint('spyc_stop', internal=True); skip = int(os.environ['AT'])
for _ in range(skip): cont()
print('RESULT at op', ev('spyc_at.op'), 'line', ev('spyc_at.line')); gdb.execute('finish', to_string=True); gdb.execute('finish', to_string=True)
T = time.time(); t = T; n = 0; prev_sp = ev('(long)$sp')
while time.time() - T < 45:
    gdb.execute('stepi', to_string=True); n += 1
    fr = gdb.newest_frame(); name = fr.name(); sal = fr.find_sal()
    if name == 'spyc_stop' or name == 'spyc_instruction': break
    if fr.function() and fr.pc() == fr.function().value().address.__int__():
        fn = sal.symtab.filename if sal.symtab else ''
        if name in PLUMB or 'Include/' in fn or '/clinic/' in fn: continue
        print(f'RESULT   {name:34} {n:6} steps {time.time()-t:.2f}s'); t = time.time(); n = 0
print(f'RESULT total {time.time()-T:.1f}s')
