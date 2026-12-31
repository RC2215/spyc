# Tracker

`rc_spyc/gdb/tracker.py`, and the check it drives, `cpython/spyc_hook.c`. Stops the debugged process at the start of a
bytecode instruction that the user asked to see, in whichever followed frame is running. CPython runs the same
instructions and the same algorithms as without SPyC.

Rests on spikes S0 and S10 (see [README](README.md#spikes)). The prototype of the check is in `spike/cpython/` on the
`claude/spike-mvp` branch. It is a reference for the facts, not code to copy.

## Why a check inside CPython

| Candidate | Same instructions as the reference | 2,415 instructions | One line of 12,000 instructions | 6 lines that call libraries |
|---|---|---|---|---|
| Check inside CPython | Yes, 7 of 7 scripts | 0.58 s | 0.03 s | 0.10 s |
| Hardware watchpoints on `instr_ptr` | Misses `END_FOR` after a loop over a generator | 1.98 s | 6.97 s | 7.30 s |
| Dispatch table redirected from gdb | Yes, 6 of 6 scripts | Same as the check | Not measured | Not measured |
| `sys.monitoring` | Hides specialized instructions | Not measured | Not measured | Not measured |

The reference is a breakpoint at the first machine instruction of every opcode, in an unmodified CPython.

- **Hardware watchpoints** stop in gdb for every instruction and every frame change, also when nobody wants to see it.
  *(3.15)* `END_FOR` never writes `instr_ptr`, so a watchpoint on that field cannot see it.
- **The redirected table** changes nothing in CPython, but it is x86-64 assembly tied to stack offsets. It is the way
  back if the check ever becomes impossible.
- **`sys.monitoring`** *(3.15)* stores the instrumented instruction in its deoptimized form (`_PyOpcode_Deopt`,
  `Python/instrumentation.c` lines 791 and 819), so a loop shows `FOR_ITER`, never `FOR_ITER_RANGE` (S0).

## The check

*(3.15)* Every instruction body in `Python/generated_cases.c.h` begins with a prologue that ends in
`INSTRUCTION_STATS(op)`. The macro is empty in a normal build. `spyc_hook.h`, included in `Python/ceval.c` right after
`ceval_macros.h`, redefines it:

```c
#define INSTRUCTION_STATS(op) \
    do { if (spyc_armed) spyc_instruction(tstate, frame, next_instr, stack_pointer, op); } while (0)
```

- `spyc_instruction()` decides inside the process whether this instruction is a stop. Only then it fills `spyc_at` and
  calls `spyc_stop()`, an empty function where gdb has its one permanent breakpoint.
- It only reads the interpreter's state. It never allocates, never raises and never changes a reference count.
- Until the tracker sets `spyc_armed`, one test of a flag per instruction is the whole cost: about 5% on a script that
  only computes, and nothing measurable at startup.
- The current instruction is `frame->instr_ptr`, except for `END_FOR` and `INSTRUMENTED_END_FOR`, which do not store it:
  there it is `next_instr - 1`.

How the check gets into CPython is in [packaging.md](packaging.md#preparing-cpython).

### Written by the tracker

| Variable | Meaning |
|---|---|
| `spyc_armed` | 0 until the script starts, then 1 |
| `spyc_mode` | What to stop at, below |
| `spyc_from` | The frame a `NEXT`, `FINISH` or `CALL` started in |
| `spyc_script` | The script, as its code objects name it |
| `spyc_followed` | Code objects of library functions the user entered, up to 32, ended by `NULL` |

| Mode | Stops at |
|---|---|
| `INSTR` | The next instruction of any followed frame |
| `LINE` | The next new line of any followed frame |
| `NEXT` | The next new line of `spyc_from`, or of the frame it returned to |
| `FINISH` | The first instruction after `spyc_from` has returned, yielded or unwound |
| `CALL` | The next `CALL`, `CALL_KW` or `CALL_FUNCTION_EX`, specialized forms included, of `spyc_from`, or the next new line if none comes first |

- **A new line** is an instruction whose line differs from that of the previous instruction in the same frame, or the
  first line after the frame started or went on. `RESUME`, and what comes before it, is never a line, and neither is an
  instruction without a line, such as an exception handler's entry.
- A frame's address is used again by the next call. An instruction at or before the code's first traceable one in
  `spyc_from` therefore means that the first call has ended.

### Read by the tracker

`spyc_at` holds, for the instruction that is about to run: `tstate`, `frame`, `instr`, `stack_pointer`, `op`, `line`,
and `entered`, set when the frame has just started or gone on after a yield.

## What is followed

An instruction is a candidate when it runs on the main thread, in a frame that is not an entry frame
(`FRAME_OWNED_BY_INTERPRETER`), and its code is followed. Code is followed when:

- its `co_filename` is the script. *(3.15)* `co_filename` is the path as typed, joined to the working directory and not
  normalized, so the launcher's typed path is compared, not a resolved one. Or
- it is in `spyc_followed`: a library function that the user entered with `cdive`
  ([stepping.md](stepping.md#cdive)). It leaves the list once no frame of it is on the stack.

Everything else runs at full speed with no stop: imports, library code, the functions that an entered library function
calls. When library code calls back into the script (`sorted(key=...)`, `__add__`, `__init__`), the check stops there.

- **Generators:** calling a generator function runs its `RETURN_GENERATOR`, which is a stop, because it runs. The
  generator's own instructions follow when something resumes it.
- **Specialization:** an instruction that rewrites itself and runs again gives two stops at the same address, with a
  different opcode. The second has `Stop.reason` set to `'redispatch'`, and the screen says
  `GET_ITER specialized itself into GET_ITER_SELF and runs again`.
- **After the last line:** script code that runs during shutdown, such as an `atexit` callback, is followed like any other.
- **Other threads** run without stops.

## Start

1. gdb runs the CPython with a breakpoint on `main`, before any Python code.
2. The tracker writes `spyc_script`, sets the breakpoint on `spyc_stop` and sets `spyc_armed`.
3. It runs in mode `LINE` to the first line of the script.

## Interface

```python
class Tracker:
    """
    The interpreter's current instruction.

    :param script: Path of the script, as the user gave it.
    :param cases: The bytecode metadata of the build.
    :param running: Called with ``True`` before the process runs and ``False`` after it stops.
    """

    def start(self) -> Stop: ...
    def run(self, mode: Mode) -> Stop: ...
    def arm(self, mode: Mode) -> None: ...
    def current(self) -> Stop | None: ...
    def follow(self, code: int) -> None: ...
    def resync(self) -> Stop | None: ...


@dataclass(frozen=True)
class Stop:
    frame: int          # address of the current _PyInterpreterFrame
    instr_ptr: int      # address of the current instruction
    stack_pointer: int  # top of the value stack
    opcode: int
    line: int
    entered: bool       # the frame has just started, or gone on after a yield
    reason: StopReason  # 'instruction', 'redispatch' or 'resync'


class ProgramExited(SpycException):
    status: int
```

- `Mode` is `Literal['instr', 'line', 'next', 'finish', 'call']`.
- `run()` lets the process run until the check stops it. It raises `ProgramExited` when the process ends.
- `arm()` only writes the mode. `cstep`, `cdive` and `pyreturn` move the process themselves, and the check
  still stops it at the next instruction.
- `current()` returns the stop when the process is in the check, and `None` when it is anywhere else.
- `resync()` finds the newest followed frame from `tstate->current_frame`, after a gdb command or Ctrl-C has left the
  process away from the check. It returns `None` when there is none; the session then runs in mode `instr`.
- The tracker never prints and never formats: [frames.md](frames.md) turns its numbers into locations and values.

## Errors

| Situation | Error |
|---|---|
| The CPython has no `spyc_stop` | `SpycException('This CPython was not built for SPyC: use the Docker image')` |
| The script never starts (syntax error) | `ProgramExited` with the interpreter's exit status; its error is in the Output pane |
| The user presses Ctrl-C while the process runs | The command stops, `resync()` runs, and the screen shows where the program is |

## Performance

A stop costs one gdb breakpoint, about 0.22 ms, and only instructions the user sees are stops. Instructions that are
passed over cost a function call inside the process.

**Budget:** a stepping command ends within 2 s on the test scripts. Tests assert counts, not times, so they hold on a slow
CI runner.

## Is the run unchanged

An integration test runs `tests/scripts/tracker.py` twice, with a breakpoint at every opcode in a CPython built without the
check, and with the check in mode `instr`, and compares function, offset and opcode of every instruction. A second one
compares what each test script prints with and without SPyC.

## Examples

```
Example: instruction sequence across a generator
  Given: total = sum(gen(3)), gen yields i * 2 for i in range(3)
  Then calling gen(3) stops at RETURN_GENERATOR in gen, before anything resumes it
  And the stops of its first resume begin POP_TOP, RESUME
  And those of its fourth resume are RESUME_CHECK, POP_TOP, JUMP_BACKWARD_NO_JIT, FOR_ITER_RANGE, POP_ITER,
    LOAD_COMMON_CONSTANT, RETURN_VALUE
```

```
Example: specialization
  Given: the generator above
  When: it reaches BINARY_OP for the second time
  Then the stops are BINARY_OP, then BINARY_OP_MULTIPLY_INT at the same address with reason 'redispatch'
```

```
Example: the end of a loop over a generator
  Given: "for x in gen(1): pass" in the script
  Then the stops at the end of the loop include END_FOR
```

```
Example: a loop of one instruction
  Given: "x = 1" / "while True: pass"
  Then opstep stops at JUMP_BACKWARD on line 2 again and again, once per iteration
```

```
Example: a function's first instruction
  Given: "def add(a, b): return a + b" / "x = add(1, 2)"
  When: opstep from CALL
  Then the next stop is RESUME in add, with entered set
```

```
Example: no stops in library code
  Given: s = json.dumps({'a': [1, 2, 3]})
  Then every stop between the line's first instruction and STORE_NAME s is in <module>
```

```
Example: callbacks from C
  Given: keys = sorted([3, 1, 2], key=lambda k: -k)
  Then mode line stops three times in <lambda>
```

```
Example: exception unwinding
  Given: try: boom() / except ValueError: caught = True, boom raises
  Then after RAISE_VARARGS in boom, the next stop is PUSH_EXC_INFO in <module>
```

```
Example: a callback at exit
  Given: a script that registers bye() with atexit
  When: pystep from its last line
  Then the stop is the first line of bye()
```

```
Example: a CPython without the check
  Given: SPYC_PYTHON names a CPython that was not prepared
  Then start() raises SpycException('This CPython was not built for SPyC: use the Docker image')
```
