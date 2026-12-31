# SPyC Specifications

The detailed design of each part of SPyC. [docs/design.md](../design.md) says what SPyC is and why;
these specs say exactly how each part works, so that each roadmap task can be built from one section.

| Spec | Part |
|---|---|
| [tracker.md](tracker.md) | Following the interpreter one instruction at a time, across calls, returns and generators |
| [frames.md](frames.md) | Reading Python locations, instructions, the value stack and the call stack |
| [cases.md](cases.md) | The bytecode metadata generated from `Python/bytecodes.c`, and the C line mapping |
| [stepping.md](stepping.md) | The session and the commands of the zoom levels |
| [state-and-render.md](state-and-render.md) | `DebuggerState` and the screen |
| [screens.md](screens.md) | The approved screens, as text |
| [explanations.md](explanations.md) | The explanation data, its schema and its checks |
| [packaging.md](packaging.md) | The launcher, the Dockerfile, CI and releases |

## Conventions

- **Facts, not guesses.** Every statement about CPython internals was checked in the source of the supported build
  (3.15.3) or measured in a spike. Each spec names the spike it rests on.
- **Examples are tests.** Each `Example` block states an input and the exact expected result.
  The task that builds the section turns each one into a test, unit or `@pytest.mark.gdb`.
- **Names are final.** Module, class and command names used here are the ones the code uses.
- **Version-specific facts are marked** with *(3.15)*. They are the places to check when moving to a new CPython.

## Spikes

Measured on CPython 3.15.3 built with `-O0 -g3` and gcc, gdb 15.1, Ubuntu 24.04, x86_64.

| Spike | Question | Result |
|---|---|---|
| S0 | Does `sys.monitoring` change what runs? | Yes. LINE events run each line's first instruction in its generic form; INSTRUCTION events do it for every instruction |
| S3 | Can the value stack be read and decoded? | Yes, including tagged ints, immortal and borrowed references, and NULL |
| S4b | Can the full metadata be generated, and is the computed stack effect right? | Yes. 2.9 s, 300 KB; the stack effect of every generic instruction matches `dis.stack_effect()` (450 cases) |
| S5 | Where does `cdive` land? | On the called C function for `CALL` (`builtin_len`, `list_sort`, `math_sqrt`, ...) and on the first real helper otherwise |
| S6 | Can a C step be trusted to stop on the next line? | Not with gdb's `step`: it runs away in `_Py_dict_lookup`. A `stepi`-based step works, about 0.4 ms per machine instruction, and ends an instruction exactly where `opstep` stops |
| S10 | Can a check inside CPython replace the watchpoints, and can `#line` directives replace the line map? | Yes. The check reports the same instructions as an unmodified CPython in 7 of 7 scripts, `END_FOR` included, 3 to 230 times faster than watchpoints ([tracker.md](tracker.md#why-a-check-inside-cpython)). With the directives gdb steps in `bytecodes.c`, and none of its DSL, `assert`, statistics or free-threaded lines has a line-table entry |
| S11 | Can `cdive` go straight to the function a line calls? | At the call, yes: in 20 sample calls the function is named right, and a breakpoint on the `_impl` passes over the conversion of arguments. Without that breakpoint `os.listdir` takes 9 dives, and from the Python line `os.getcwd` takes 33. The tracker's `call` mode has not been built yet |
| S12 | Can the program share SPyC's screen and still be on a terminal? | Yes, on a pty that the launcher holds (gdb 15.1): `isatty()` is true for input and output, `input()` reads what is typed while a command runs, the output is complete at every stop, and Ctrl-C stops the program |
| S13 | Can the C level pass over calls and housekeeping? | Yes. With breakpoints on the calls of the current function, `os.getcwd` reaches its system call in 5 landings, where machine steps make over 60. At a call outside CPython, a catchpoint names the system call (`getcwd`, `getpid`) or shows that there was none (`sqrt`). `next` steps line by line in `bytecodes.c` and in C functions, and ends an instruction where `opstep` stops |

S1, S4 and S7 tested the hardware watchpoints and the separate line map, which
[decision 14](../decisions/0014-check-inside-cpython.md) replaced, and S9 the tmux pane, which
[decision 16](../decisions/0016-one-screen-with-its-own-terminal.md) replaced.
