import gdb, time
gdb.execute('break main', to_string=True); gdb.execute('run', to_string=True)
s = time.time(); [gdb.execute('stepi', to_string=True) for _ in range(1000)]; print('RESULT gdb stepi ms', time.time() - s)
b = gdb.Breakpoint('f', internal=True); s = time.time(); [gdb.execute('continue', to_string=True) for _ in range(500)]; print('RESULT gdb breakpoint ms', 2 * (time.time() - s)); b.delete()
b = gdb.Breakpoint('x', gdb.BP_WATCHPOINT, gdb.WP_WRITE, internal=True); s = time.time(); [gdb.execute('continue', to_string=True) for _ in range(500)]; print('RESULT gdb hw watch ms', 2 * (time.time() - s))
