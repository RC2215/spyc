# Alternatives that were measured

Throwaway scripts. CPython 3.15.3 with `-O0 -g3`, gdb 15.1, lldb 18.1.3, rr 5.9.0, Ubuntu 24.04, x86-64, 4 cores of a cloud VM.
`run.sh CANDIDATE SCRIPT` expects the builds and copies of these files under `~/w`: adjust the paths before reuse.
The scripts that write `spyc_script` need the hook as it was then: today it has `spyc_root` instead.

`oracle.py` is the reference: a breakpoint at the first machine instruction of every opcode, in an unmodified CPython.
Each candidate logs function, offset and opcode of every instruction, and is compared with it line by line.

## Which instruction is running

| Candidate | Same as the reference | `mix.py`, 2,415 instructions | `comp.py`, one `pystep` over 12,000 instructions | `lib.py`, 6 lines that call libraries |
|---|---|---|---|---|
| Hardware watchpoints (`hw.py`) | Misses `END_FOR` after a loop over a generator | 1.98 s | 6.97 s | 7.30 s |
| Check inside CPython (`hook.py`) | Yes, 7 of 7 scripts | 0.58 s | 0.03 s | 0.10 s |
| Redirected dispatch table (`table.py`, `table.c`) | Yes, 6 of 6 scripts | Same as the check | Not built | Not built |
| `sys.monitoring` (`monitoring.py`) | No: `FOR_ITER_RANGE` is never seen under LINE events | | | |

The redirected dispatch table needs no change to CPython: gdb points the eval loop's table at a small routine in a preloaded
library. It depends on x86-64 assembly, computed gotos and `-O0` stack offsets, so it is the fallback, not the choice.

## Which debugger

| Candidate | Result |
|---|---|
| gdb | 0.18 ms per machine step, 0.22 ms per breakpoint stop, 0.22 ms per hardware watchpoint stop (`gdbprim.py`) |
| lldb | 0.50, 0.93 and 0.75 ms for the same (`lldbprim.py`). CPython ships no lldb helpers |
| gdb `record full` | Stops with "failed to record execution log" in the middle of `os.getcwd()` (`record.py`) |
| rr | Does not start here: it needs hardware performance counters, which this VM does not give |

## Which C function

| Candidate | `os.getcwd()` | A long instruction |
|---|---|---|
| Machine steps with the plumbing list of the specs (`stepi.py`) | Over 60 landings, most in the GIL, locks and memory | `list(range(100000))`: 1,074 items in 45 s |
| `-finstrument-functions` (`instrumented.py`) | 136 functions entered, `getcwd` itself not among them. Python runs 3 times slower | |
| Breakpoints on the calls of the current function (`../spyc_inside/dive.py`) | 5 landings, `getcwd` and its system call included, 4 to 77 ms each | Skipped calls run at full speed |

The skip lists of `dive.py` are written by hand, so `skiplists.py` checks them: of the 2,385 C functions that Python code
can call directly, 18 were skipped by name at first, all of them in `gc`, and none are now. Run it again for each CPython version.

## Is the run unchanged

`fuzz.py` runs random command sequences on 9 scripts and compares what the script printed with a run without SPyC.
90 sessions: no failure and no difference.
