import lldb, time
def __lldb_init_module(d, _):
    d.SetAsync(False); t = d.CreateTarget('/tmp/l'); m = t.BreakpointCreateByName('main'); p = t.LaunchSimple(None, None, '/tmp')
    th = p.GetSelectedThread(); print('state', p.GetState(), th)
    s = time.time(); [th.StepInstruction(False) for _ in range(1000)]; print('RESULT lldb stepi ms', time.time() - s)
    b = t.BreakpointCreateByName('f'); s = time.time(); [p.Continue() for _ in range(500)]; print('RESULT lldb breakpoint ms', 2 * (time.time() - s)); b.SetEnabled(False)
    v = t.FindFirstGlobalVariable('x'); e = lldb.SBError(); w = v.Watch(True, False, True, e); print(e)
    s = time.time(); [p.Continue() for _ in range(500)]; print('RESULT lldb hw watch ms', 2 * (time.time() - s)); p.Kill()
