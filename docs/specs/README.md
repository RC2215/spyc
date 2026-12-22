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
| S1 | Can two watchpoints follow calls, returns, generators, callbacks and exceptions? | Yes, with no stop inside non-script code |
| S3 | Can the value stack be read and decoded? | Yes, including tagged ints, immortal and borrowed references, and NULL |
| S4 | Can generated C lines be mapped back to `bytecodes.c`? | Every generated line that has a source line matches it; the rest is generator scaffolding |
| S4b | Can the full metadata be generated, and is the computed stack effect right? | Yes. 2.9 s, 300 KB; the stack effect of every generic instruction matches `dis.stack_effect()` (450 cases) |
| S5 | Where does `cdive` land? | On the called C function for `CALL` (`builtin_len`, `list_sort`, `math_sqrt`, ...) and on the first real helper otherwise |
| S6 | Can a C step be trusted to stop on the next line? | Not with gdb's `step`: it runs away in `_Py_dict_lookup`. A `stepi`-based step works, about 0.4 ms per machine instruction, and ends an instruction exactly where `opstep` stops |
| S7 | Does the tracker stay correct when a script callback returns into library code? | Only with `$spyc_left`: without it, a freed frame's watchpoint reported library instructions as the script's. Also: a function's first instruction and a resumed generator's `RESUME` give no write watchpoint stop, hence the access watchpoint |
| S9 | Can the program run in a tmux pane of its own under gdb? | Yes, with `inferior-tty` set to the pane's terminal (gdb 15.1, tmux, the system's Python 3.12): `isatty()` is true, `input()` reads what is typed there, and Ctrl-C in SPyC's pane stops the program. The pane needs a process that ignores Ctrl-C, or it closes. gdb warns there once that it cannot set the controlling terminal |
