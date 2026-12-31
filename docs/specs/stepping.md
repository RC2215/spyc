# Stepping

`rc_spyc/gdb/stepping.py` and `rc_spyc/gdb/commands.py`. The session and the commands of the zoom levels.
Stepping moves the process and returns a new `DebuggerState`; it never prints. `commands.py` registers the gdb
commands, calls stepping, hands the state to the renderer and prints the screen. It is the only module that prints.
It also turns a `SpycException` raised below it into a
`gdb.GdbError` with the same message.

Rests on spikes S5, S11 and S13 (cdive and cstep), S6 (entering a function), S10 (the check) and S12 (the program's terminal), see
[README](README.md#spikes).

## Session

### Start

1. The launcher starts gdb with the debug CPython, the script and its arguments, and loads `rc_spyc.gdb`
   ([packaging.md](packaging.md#spyc-run)).
2. The program gets a terminal of its own ([packaging.md](packaging.md#the-programs-terminal)): `set inferior-tty`.
3. `Tracker.start()` runs to the first line of the script, and the first screen is drawn at the `python` level. If the
   script never starts, for example because of a syntax error, the first screen is the exit screen, with the error in the
   Output pane.

While a command runs, the program may wait in `input()`. Its question is on the screen: the user types the answer and Enter,
and the command goes on. Ctrl-C stops the command. `quit` ends the program.

### Levels

The state carries the level of the last command. The level chooses the panes
([state-and-render.md](state-and-render.md#panes)).

| Level | Set by | Where the process is |
|---|---|---|
| `python` | `pystep`, `pynext`, `pyfinish`, the start | At an instruction start that begins a line, or for `pyfinish` the caller's next instruction |
| `bytecode` | `opstep` | At an instruction start |
| `c` | `cstep`, `cdive`, `pyreturn` | At a C line in the eval loop or in a C function below it |

### Commands

| Command | Alias | Arguments |
|---|---|---|
| `pystep` | `pn` | none |
| `pynext` | `po` | none |
| `pyfinish` | `pf` | none |
| `opstep` | `on` | none |
| `cstep` | `cn` | none |
| `cdive` | `cdv` | none |
| `pyreturn` | `cr` | none |

- An empty line repeats the last of these commands, as gdb does for its own.
- gdb's own commands still work, `continue` and `c` included: SPyC does not replace them. SPyC itself resumes the
  process with `gdb.execute('continue')`, so a SPyC command named `continue` would call itself until Python's
  recursion limit (found in the second review, `cmdtest2.py`). One of gdb's commands that moves the process
  (`step`, `next`, `finish`, `continue`) is followed by `resync()` and a redraw at the `c` level, so the screen
  never lies.
- After the program has exited, every stepping command raises `gdb.GdbError('The program has exited')`.
- A command given an argument raises `gdb.GdbError(f'{command} takes no arguments')` before anything runs.
- A name that is neither a SPyC nor a gdb command gets gdb's own error, and the screen is not redrawn.

### Scripted sessions

`--commands FILE` runs one command per line, prints each screen without clearing it, and exits.

- Blank lines and lines starting with `#` are skipped; a blank line does not repeat.
- Each screen is preceded by a line `(spyc) COMMAND`, so the output reads like a session.
- What the script prints is in the Output pane of each screen, as in a session. Its standard input is `/dev/null`, so
  `input()` raises `EOFError`. gdb takes the redirection only in `set args`, not in `run`, which drops the arguments
  (checked on gdb 15.1).
- If a command fails, its error is printed and SPyC exits with status 1.
- So that two runs print the same text: object addresses are shown as `0x…`, the script runs with
  `PYTHONHASHSEED=0` unless the user set it (set and dict-of-str order), and gdb's own messages are off
  (`-vv` turns them on). In Docker, gdb cannot turn off address randomization without the `personality` system call; SPyC sets
  `disable-randomization off` so that gdb prints no warning.
- If the program exits first, the exit screen is printed and SPyC exits with status 0.
- Colors are off unless the output is a TTY.

## pystep

Runs to the next line of any followed frame, following calls into script functions and returns from them: `run('line')`
([tracker.md](tracker.md#the-check)). The check decides inside the process, so a line that runs 12,000 instructions takes
0.03 s.

This is the rule `sys.monitoring` uses for LINE events *(3.15, `_Py_call_instrumentation_line` in
`Python/instrumentation.c`)*: an event only when the line differs from the previous instruction's. A loop on one
line (`while n: n -= 1`) is one step.

## pynext

Runs to the next line of the current frame, stepping over calls: `run('next')`. When the frame returns, yields or unwinds,
the stop is the first instruction after it in a followed frame, or the program runs to its end when there is none.

## pyfinish

Runs until the current frame returns, yields or unwinds: `run('finish')`. The stop is the caller's next instruction, at the
`python` level, with the returned value on the value stack, labeled `res` and marked new. In module code it runs to the end
of the program.

## opstep

From the `python` level, the first `opstep` does not move the process. The stop is already at an instruction start: the
step only sets the `bytecode` level, so the screen shows the line's first instruction before it runs.

From the other levels it runs to the next instruction of any followed frame: `run('instr')`.
On entering a frame it shows the frame's first instruction (`RESUME`, or `COPY_FREE_VARS` or `MAKE_CELL` in a closure, followed by
`RESUME`). A re-dispatch shows as
a second stop at the same instruction, with its message ([tracker.md](tracker.md#what-is-followed)).
From the `c` level, it runs the rest of the current instruction, and the C functions it is in, at full speed.

## Leaving the check

At an instruction start the process is inside the check, below the eval loop. `cstep` and `cdive` first call
`Tracker.arm('instr')` and finish the check's own functions, so the C they show starts at the instruction's own code. The
check stays armed while they move the process: the next instruction of a followed frame always stops it, however the
command got there.

## C line steps

Whatever reads a register or the text of a disassembled instruction is in `rc_spyc/gdb/_x86_64.py`
([decision 17](../decisions/0017-processor-code-in-one-module.md)). `stepping.py` calls it by what it does, never by a
register's name.

`cstep` moves with gdb's `next`, which stays in the current function. `cdive` moves with breakpoints on call instructions
([decision 18](../decisions/0018-stepping-inside-c.md), open to change until tasks 17 and 18 start). Neither uses gdb's
`step`.

*(gdb 15.1, gcc -O0)* gdb's `step` into a function skips its prologue by analysis and puts a temporary breakpoint
after it. For a function whose body starts with a label that a later `goto` returns to, such as `_Py_dict_lookup`
(`start:` at `dictobject.c:1335`), gcc places a never-run `nop` (line 1361) right after the prologue, gdb puts the
breakpoint there, and the process runs to its end. Found in S6 on `STORE_NAME`. So after entering a function, `cdive`
goes to its first line with `stepi`, until the line changes.

## cstep

Runs to the next line of the current C function. The functions that the line calls run without a stop: `cdive` enters them.
It works from every level: from the `python` and `bytecode` levels it stops at the first C line of the current instruction's
own code, in the eval loop, so the C of an instruction that calls no C function is seen too. After `cdive` it goes on line
by line inside the function, and from the function's end to the line of its caller.

1. At an instruction start, [leave the check](#leaving-the-check).
2. `next`.
3. Look at where it stopped:
   - In the check: the instruction is over. The step ends at the `bytecode` level, exactly where an `opstep` stops.
   - On a scaffolding line ([cases.md](cases.md#c-line-mapping)), or in a function that `cdive` passes through
     ([below](#other-instructions)): go back to 2.
   - Otherwise the step ends at the `c` level.

## cdive

Enters the function the user is looking at. What that is depends on where the process is:

| Where | `cdive` |
|---|---|
| At the `python` level | Runs to the first call of the line and enters the function it calls |
| At a call, at the `bytecode` level | Enters the function it calls |
| At any other instruction, or inside a C function | Runs to the next C function, in the order the C code calls them, depth first |

### From a Python line

1. Look for a `CALL`, `CALL_KW` or `CALL_FUNCTION_EX`, specialized forms included, among the instructions of the line from
   the current one on ([frames.md](frames.md#instructions-of-a-line)). If there is none, raise
   `gdb.GdbError(f'Line {line} calls no function: use opstep to see its instructions')` before anything runs.
2. `run('call')`. If the stop is at the call, go on as in [CALL instructions](#call-instructions).
3. If it is at a new line, the call was jumped over (`x and f()`): the step ends there, at the `python` level, with the
   message `f'Line {line} went on without a call'`.

In `f(g(x))` the first call that runs is `g`. To enter `f`, `opstep` to its `CALL`.

### CALL instructions

At the start of a call, the callee is known before it runs. *(3.15)* The callable is always the instruction's deepest
input in the metadata (`callable` for `CALL` and `CALL_KW`, `func` for `CALL_FUNCTION_EX` and most specializations),
so it is read at `stack_pointer[-n]`, where `n` is the number of inputs for the current `oparg`: `2 + oparg` for
`CALL`, `3 + oparg` for `CALL_KW`, 4 for `CALL_FUNCTION_EX` (verified against the metadata in S4b).

The rule depends on the instruction:

| Instructions | cdive |
|---|---|
| `CALL`, `CALL_KW`, `CALL_FUNCTION_EX`, and the specializations that call a C callable through its entry point: `CALL_BUILTIN_O`, `CALL_BUILTIN_FAST`, `CALL_BUILTIN_FAST_WITH_KEYWORDS`, `CALL_BUILTIN_CLASS`, `CALL_METHOD_DESCRIPTOR_O`, `CALL_METHOD_DESCRIPTOR_FAST`, `CALL_METHOD_DESCRIPTOR_FAST_WITH_KEYWORDS`, `CALL_METHOD_DESCRIPTOR_NOARGS`, `CALL_NON_PY_GENERAL`, `CALL_KW_NON_PY`, `CALL_EX_NON_PY_GENERAL` | The callable's C entry point, from the table below |
| The specializations that call Python code: `CALL_PY_EXACT_ARGS`, `CALL_PY_GENERAL`, `CALL_BOUND_METHOD_EXACT_ARGS`, `CALL_BOUND_METHOD_GENERAL`, `CALL_KW_PY`, `CALL_KW_BOUND_METHOD`, `CALL_EX_PY`, `CALL_ALLOC_AND_ENTER_INIT` | As a Python function in the table below |
| The specializations that do the work inline: `CALL_LEN`, `CALL_ISINSTANCE`, `CALL_LIST_APPEND`, `CALL_STR_1`, `CALL_TYPE_1`, `CALL_TUPLE_1` | As any other instruction (below): they never call the callable's `ml_meth`. `CALL_LEN` calls `PyObject_Length` |

The callable's C entry point:

| Callable type | cdive |
|---|---|
| `builtin_function_or_method` | Breakpoint on `((PyCFunctionObject *)callable)->m_ml->ml_meth` |
| `method_descriptor` | Breakpoint on `((PyMethodDescrObject *)callable)->d_method->ml_meth` |
| `method` (a bound method) | The same rules, applied to its `im_func` |
| `type` defined in C | Breakpoint on its `tp_vectorcall` when set, else its `tp_new` |
| `type` whose `__init__` or `__new__` is Python code, and `function` | `Tracker.follow()` its code object, unless it is in the script, then `run('instr')`, which lands on its first instruction |
| anything else | As any other instruction (below) |

SPyC sets a temporary breakpoint on the address and continues.
It lands on the function's first line, or at the next instruction of a followed frame if that comes first (the call failed
before reaching the function, or the function was not reached).

When the entry point is an Argument Clinic wrapper (file under `clinic/`), the breakpoint goes on the `NAME_impl` it calls,
so the conversion of the arguments runs without a stop. If there is no such function, `cdive` lands on the wrapper.
Verified in S11: `os.listdir`, `os.stat`, `os.access` and `os.urandom` stop directly in their `_impl`.

A library function that was entered is followed like the script, with its own source in the Python pane
([frames.md](frames.md#library-files)), until it returns. The Python functions it calls run without stops, unless `cdive`
enters them too.

Verified in S5: `len` (generic `CALL`) lands on `builtin_len`, `list.sort` on `list_sort` (clinic wrapper) then
`list_sort_impl`, `math.sqrt` on `math_sqrt`, `range(3)` on `range_vectorcall`, `dict.get` on `dict_get`, `object()`
on `object_new` (`object` has no `tp_vectorcall`).

### Other instructions

The calls a function can make are in its machine code. `cdive` puts a temporary breakpoint on each of them and lets the
process run. At each one it knows, before the call happens, where it goes.

1. At an instruction start, [leave the check](#leaving-the-check).
2. Put breakpoints on the call instructions of the current function and of its callers up to the eval loop. In the eval
   loop itself, only on those of the current instruction's own code: *(3.15)* its range comes from
   `opcode_targets_table`, and the range of the generic form is added, because a specialized form can fall back to it.
3. Continue. At a breakpoint, read the target of the call and decide:

   | Target | What `cdive` does |
   |---|---|
   | **Housekeeping** | Lets it run, at full speed |
   | **Passed through** | Enters it and adds breakpoints on its own calls |
   | A function outside CPython, such as the C library's | Stops before the call ([below](#where-cpython-ends)) |
   | Any other function | Lands on its first line, at the `c` level |

4. If the check stops the process first, the instruction ended without a C call to show: say
   `f'{opname} calls no C function'`.
5. After 3,000 breakpoint stops, stop where the process is and say `'Stopped after 3000 calls without a landing'`.

All the breakpoints are deleted when the command ends, however it ends.

- **Housekeeping** is a list of names, `_HOUSEKEEPING` in `stepping.py`: the GIL and thread state, locks, memory allocation
  and deallocation, reference counts, recursion checks, periodic checks, audit hooks (`PySys_Audit`), and the C library's
  functions for memory, strings, locks and `errno`. A name belongs
  there only if no builtin does its work in it. The function that a call instruction calls is never skipped, whatever its
  name. A test checks the list against every C function that Python code can call directly: *(3.15)* 2,385 of them, and the
  prototype's list skips none.
- **Passed through** are the functions that only hand the call on: the call dispatchers (`_PyObject_Vectorcall...`,
  `cfunction_vectorcall_...`, `method_vectorcall_...`), whatever is under `clinic/` or `Include/`, and the way back into the
  interpreter (`_PyEval_Vector`, `_PyEval_EvalFrameDefault`).
- **The specializer** (`_Py_Specialize_*`) is a landing place: watching an instruction specialize is part of what SPyC
  teaches.

### Where CPython ends

When the target is outside CPython ([decision 19](../decisions/0019-show-where-cpython-ends.md)), the process stays at the
line that calls it, at the `c` level, with the message
`f'{name}() is in the C library, not in CPython: cdive shows if it asks Linux for something'`.

The next `cdive` lets the call run, with a catchpoint on system calls and a breakpoint after the call:

- At a system call: `f'The C library asks Linux for {syscall}: "man 2 {syscall}" tells more'`. Only the first one is named.
- Back from the call without one: `'The C library answered without asking Linux'`.

The `cdive` after that goes on with the search. The C pane stays on the line of CPython all along.

An extension module built as a shared library, such as `math`, calls CPython's own functions through its PLT, so the target
is a stub such as `PyFloat_AsDouble@plt`. The function is outside CPython only if `gdb.lookup_global_symbol()` finds no
function of that name with a source file in the CPython tree. The prototype did not look, and called `PyFloat_AsDouble` a C
library function.

### Repeating cdive

From inside a dived function, `cdive` continues the same search from where the process is, so it finds the next
function in call order, deeper or later.

Seen in S13, 4 to 77 ms each: `LOAD_NAME` lands on `_PyEval_LoadName`, `STORE_NAME` on `PyDict_SetItem`,
`BINARY_OP_ADD_INT` on `_PyCompactLong_Add`, and `list(range(100000))` on `list_vectorcall`.

## pyreturn

Finishes the C functions below the eval loop and returns to the instruction's own C code in `bytecodes.c`.

- Run gdb's `finish` until the newest C frame is `_PyEval_EvalFrameDefault`. The step ends at the `c` level,
  on the line after the call.
- The check stays armed, so if a script instruction runs on the way (a C function calls back into the script), the
  process stops there, at the bytecode level.
- At the eval loop already, it raises `gdb.GdbError('Already in the eval loop: use opstep to go on')`.

## Interface

```python
class Session:
    """
    A debugging session of one script.

    :param tracker: The tracker of the script.
    :param reader: The frame reader that builds each state.
    """

    def start(self) -> DebuggerState: ...
    def pystep(self) -> DebuggerState: ...
    def pynext(self) -> DebuggerState: ...
    def pyfinish(self) -> DebuggerState: ...
    def opstep(self) -> DebuggerState: ...
    def cstep(self) -> DebuggerState: ...
    def cdive(self) -> DebuggerState: ...
    def pyreturn(self) -> DebuggerState: ...
    def resync(self) -> DebuggerState: ...
```

Each method returns the state after the step, with `message` set when the step ended in an unusual way
([state-and-render.md](state-and-render.md#debuggerstate)). After the process exits, the state has `exit_status`
set and every method raises `gdb.GdbError('The program has exited')`.

## Examples

```
Example: pystep through a loop
  Given: tests/scripts/loop.py
    1 total = 0
    2 for i in range(3):
    3     total += i
    4 print(total)
  When: the session starts at line 1, then pystep 8 times
  Then the lines after each pystep are 2, 3, 2, 3, 2, 3, 2, 4
```

```
Example: pystep into and out of a function
  Given: 1 def add(a, b): / 2     return a + b / 3 x = add(1, 2) / 4 print(x)
  When: the session starts at line 1, then pystep 4 times
  Then the stops are: line 3 <module>, line 2 add, line 3 <module>, line 4 <module>
```

```
Example: opstep shows RESUME and specialization
  Given: tests/scripts/loop.py
  When: opstep until the third pass through line 3
  Then the instruction at BINARY_OP is BINARY_OP_ADD_INT and FOR_ITER is FOR_ITER_RANGE
  And in the add() script above, opstep from the CALL on line 3 stops at RESUME in add(), where pystep
  goes on to line 2
```

```
Example: the first opstep on a line
  Given: tests/scripts/loop.py, stopped by pystep at line 3 on the third pass
  When: opstep
  Then the instruction is LOAD_NAME total, the level is bytecode, and the process has not moved
  When: opstep twice more
  Then the instruction is BINARY_OP_ADD_INT, with int 2 and int 1 on top of the value stack
```

```
Example: cdive on an add
  Given: tests/scripts/loop.py, at BINARY_OP_ADD_INT
  When: cdive
  Then the newest frame is _PyCompactLong_Add in Objects/longobject.c, at the c level
  When: pyreturn
  Then the newest frame is _PyEval_EvalFrameDefault, on a line of _BINARY_OP_ADD_INT in bytecodes.c
  When: opstep
  Then the instruction is STORE_NAME total, at the bytecode level
```

```
Example: cdive on a builtin call
  Given: n = len([1, 2, 3]), run once, at CALL
  When: cdive
  Then the newest frame is builtin_len
```

```
Example: cdive on a specialized len
  Given: for _ in range(3): n = len(xs), on the third pass, at CALL_LEN
  When: cdive
  Then the newest frame is PyObject_Length, and no breakpoint is left behind
```

```
Example: cdive on a library Python function
  Given: s = json.dumps(1), at CALL
  When: cdive
  Then the state is at the first instruction of dumps in Lib/json/__init__.py, at the bytecode level
  When: pyfinish
  Then the stop is STORE_NAME s in <module>
```

```
Example: cdive from a Python line
  Given: 1 import os / 2 path = os.getcwd(), stopped by pystep at line 2
  When: cdive
  Then the newest frame is os_getcwd_impl in Modules/posixmodule.c, at the c level
```

```
Example: cdive passes over the conversion of arguments
  Given: 1 import os / 2 names = os.listdir('.'), stopped by pystep at line 2
  When: cdive
  Then the newest frame is os_listdir_impl, not path_converter
```

```
Example: from a library function down to C
  Given: 1 import os / 2 found = os.path.exists('.'), stopped by pystep at line 2
  When: cdive
  Then the state is at the first instruction of exists in Lib/genericpath.py, at the bytecode level
  When: pystep until the line that calls os.stat, then cdive
  Then the newest frame is os_stat_impl
```

```
Example: cdive on a line with no call
  Given: tests/scripts/loop.py, stopped by pystep at line 3
  When: cdive
  Then it raises "Line 3 calls no function: use opstep to see its instructions", and the process has not moved
```

```
Example: a call that is jumped over
  Given: 1 x = 0 / 2 x and print(x) / 3 y = 1, stopped by pystep at line 2
  When: cdive
  Then the stop is line 3 at the python level, with the message "Line 2 went on without a call"
```

```
Example: cdive on a class from the script
  Given: class P: def __init__(self): self.x = 1, then p = P(), at CALL
  When: cdive
  Then the state is at the first instruction of P.__init__, at the bytecode level
```

```
Example: cdive with no C call
  Given: at LOAD_SMALL_INT
  When: cdive
  Then the state is at the next instruction and the message is "LOAD_SMALL_INT calls no C function"
```

```
Example: cstep from the bytecode level
  Given: tests/scripts/loop.py, at LOAD_SMALL_INT on line 1, at the bytecode level
  When: cstep
  Then the newest frame is _PyEval_EvalFrameDefault, on a mapped line of LOAD_SMALL_INT in bytecodes.c, at the c level
```

```
Example: cstep inside a dived function
  Given: tests/scripts/loop.py, at BINARY_OP_ADD_INT, after cdive to longobject.c:3873
  When: cstep
  Then the stop is longobject.c:3874 in _PyCompactLong_Add, at the c level
  When: cstep twice
  Then the stop is bytecodes.c:681, back in _BINARY_OP_ADD_INT
```

```
Example: cdive from function to function
  Given: tests/scripts/loop.py, third iteration, at BINARY_OP_ADD_INT
  When: cdive 4 times
  Then the first three land on _PyCompactLong_Add, medium_from_stwodigits and get_small_int
  And the fourth is at STORE_NAME, with the message "BINARY_OP_ADD_INT calls no C function"
```

```
Example: cdive passes over housekeeping
  Given: 1 import os / 2 path = os.getcwd(), stopped by pystep at line 2
  When: cdive 3 times
  Then the first two land on os_getcwd_impl and posix_getcwd, and the third stops at the line of posix_getcwd that calls
    getcwd()
```

```
Example: where CPython ends
  Given: the stop above, at the line that calls getcwd()
  Then the message is "getcwd() is in the C library, not in CPython: cdive shows if it asks Linux for something"
  When: cdive
  Then the C pane is on the same line, and the message is 'The C library asks Linux for getcwd: "man 2 getcwd" tells more'
  When: cdive
  Then the newest frame is PyUnicode_DecodeFSDefault
```

```
Example: a CPython function called from an extension module
  Given: 1 import math / 2 r = math.sqrt(2.0), stopped by pystep at line 2
  When: cdive until the level is not c
  Then no message says that PyFloat_AsDouble is in the C library
  And the call of sqrt is followed by "The C library answered without asking Linux"
```

```
Example: cstep to the end of an instruction
  Given: tests/scripts/loop.py, third iteration, at STORE_NAME total
  When: cstep until the level is bytecode
  Then every c-level stop is on a mapped line of STORE_NAME in bytecodes.c, never on an assert
  And the last stop is at JUMP_BACKWARD_NO_JIT, exactly where opstep would stop
```

```
Example: a function gdb's step runs away in
  Given: tests/scripts/loop.py, at STORE_NAME total
  When: cdive 6 times
  Then the landings are PyDict_SetItem, _PyDict_SetItem_Take2, setitem_take2_lock_held,
    setitem_take2_lock_held_known_hash, insertdict and _Py_dict_lookup, the last at dictobject.c:1336
```

```
Example: next instruction on the same address
  Given: 1 n = 0 / 2 while True: pass, at JUMP_BACKWARD on line 2
  When: cstep until the level is bytecode
  Then the stop is JUMP_BACKWARD again
```

```
Example: scripted session
  Given: steps.txt with "pn", "on", "cdv", "# a comment", "cr"
  When: spyc run --commands steps.txt tests/scripts/loop.py
  Then the output has the start screen, then four screens each after its "(spyc) COMMAND" line,
  and the exit status is 0
```

```
Example: pynext over a call
  Given: 1 def add(a, b): / 2     return a + b / 3 x = add(1, 2) / 4 print(x)
  When: the session reaches line 3, then pynext
  Then the stop is line 4 of <module>, with no stop in add
```

```
Example: pyfinish
  Given: the add() script, stopped at line 2 in add
  When: pyfinish
  Then the stop is STORE_NAME x on line 3 of <module>, and the top value is res int 3, marked new
```

```
Example: gdb's continue still works
  Given: tests/scripts/loop.py at line 3, and a gdb breakpoint set with "break builtin_print"
  When: the gdb command continue
  Then the screen is redrawn at the c level in builtin_print, and opstep goes on from there
```

```
Example: program output in a scripted session
  Given: steps.txt with "pn" twice, and a script "print('a')" / "print('b')"
  When: spyc run --commands steps.txt SCRIPT
  Then the first screen has no Output pane, the second shows "a", and the exit screen shows "a" and "b"
```

```
Example: input()
  Given: 1 name = input('name? ') / 2 print(name), in a terminal
  When: pystep, then, once "name? " is shown, "Ada" and Enter
  Then the stop is line 2, and name is 'Ada'
```

```
Example: Ctrl-C while a command runs
  Given: 1 while True: / 2     pass, in a terminal, stopped at line 1
  When: pyfinish, then Ctrl-C
  Then the command stops, the screen shows line 1 or 2, and the prompt is back
```
