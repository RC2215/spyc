"""One line added to CPython: the process filters, gdb stops only where asked."""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gcommon import *
MODE = os.environ.get('MODE', '1')
gdb.execute('break main', to_string=True); gdb.execute('run', to_string=True); init()
inf().write_memory(ev('(long)&spyc_script'), SCRIPT.encode() + b'\0')
gdb.execute(f'set var spyc_mode = {MODE}'); gdb.execute('set var spyc_armed = 1')
gdb.Breakpoint('spyc_stop', internal=True)
A = ev('(long)&spyc_at'); t = time.time(); stops = n = 0
while n < MAX and cont():
    stops += 1; fr, ip, sp = struct.unpack('<QQQ', bytes(inf().read_memory(A + 8, 24)))
    log(fr, ip, struct.unpack('<i', bytes(inf().read_memory(A + 32, 4)))[0]); n += 1
done(t, stops, n)
