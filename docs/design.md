# SPyC Design
> More than Python, less than C.

**SPyC** lets you step through a Python script, or a line of code, and zoom in, level by level, from the Python line to the bytecode
instruction that runs it and down to the CPython C code underneath. It is a terminal learning tool for the latest
CPython, on Linux, built on gdb.

Spikes on the real build ([the specs](specs/README.md#spikes) list them) proved that gdb can step a Python script
and dive into C. This document describes the production design. It is the general design; [the specs](specs/README.md) give the detailed design of each part, with the
measurements it rests on.

## Table of Contents

- [Goals](#goals)
- [Users](#users)
- [User Experience](#user-experience)
- [Architecture](#architecture)
- [Components](#components)
- [Explanations](#explanations)
- [Scope for v1](#scope-for-v1)
- [Testing](#testing)
- [Release](#release)
- [Licensing](#licensing)
- [Open Questions](#open-questions)
- [Decisions](#decisions)

## Goals

- **Learn by watching:** Show how CPython carries out the user's own code, from the Python line to the C that does
  the work, with a short explanation at each step.
- **Real CPython:** The script runs the same instructions and the same algorithms as in a normal CPython.
  Specialization, caches and the eval loop behave as in a normal run. SPyC adds one thing to the CPython it builds: a
  check that can stop before an instruction.
- **Python first:** The user starts at the Python line and zooms in only when they ask for it.
- **What runs when I call this?** This is the main question. One command goes from the line to the function it calls.
- **One command:** A Dockerfile builds everything SPyC needs. Docker is the only way to install it.
- **Plain gdb underneath:** Every gdb command keeps working, for users who want to go deeper.

## Users

Python developers who are curious about what happens beneath their code, students and teachers of CPython internals,
and new CPython contributors. They read Python well and may read little or no C: the explanations carry them through.

SPyC is not a general-purpose C debugger, not a replacement for pdb, and not a tool for debugging C extensions.

## User Experience

```bash
docker build -t spyc https://github.com/rc2215/spyc.git
docker run -it --rm --cap-add=SYS_PTRACE -v "$PWD:/work" spyc run loop.py
```

`--cap-add=SYS_PTRACE` lets gdb trace the script inside the container. The README suggests a shell alias, so that
the image is used like a local command:

```bash
alias spyc='docker run -it --rm --cap-add=SYS_PTRACE -v "$PWD:/work" spyc'
spyc run loop.py
spyc run -c "print(sum([1, 2, 3]))"
```

A session starts at the first line of the code. The user steps from there and zooms in where they are curious.

### Zoom levels

| Command | Alias | Level | What it does |
|---|---|---|---|
| `pystep` | `pn` | Python line | Run to the next line of the script |
| `pynext` | `po` | Python line | Run to the next line of the current function, stepping over calls |
| `pyfinish` | `pf` | Python line | Run until the current function returns |
| `opstep` | `on` | Bytecode instruction | Show the line's instructions, then run them one at a time |
| `cstep` | `cn` | C line | Run to the next line of the current C code, over the functions it calls |
| `cdive` | `cdv` | Called function | Enter the function that the line or the instruction calls, in C or in Python. Inside C, go to the next C function |
| `pyreturn` | `cr` | C line | Finish the C functions and return to the instruction's own C code in the eval loop |

The first `opstep` on a line runs nothing: it shows the line's first instruction before it runs. The next one runs it.

An empty line repeats the last command, so stepping is one key. The short aliases avoid gdb's own `n`, `s`, `c`, `p`
and `cd`. gdb's own `continue` stays: SPyC resumes the process with it.

### Screen

There is one screen, with the `(spyc)` prompt under it. The program runs on a terminal of its own that SPyC holds: what it
prints is shown in the Output pane, and while a command runs, live. When it waits in `input()`, the user types the answer.

Each step clears the screen and redraws it. What it shows follows the level the user is at:

| Pane | Shows | Levels |
|---|---|---|
| Python | The script around the current line | all |
| Bytecode | The instructions of the current line, the current one marked, with its specialization and explanation | bytecode, C |
| C | The C line that runs now: the instruction's own C code from `Python/bytecodes.c`, or the C function below it | C |
| Value stack | The interpreter's value stack, labeled with the names of the instruction's stack effect | bytecode, C |
| Call stack | The current C function and the Python frames | all |
| Output | The last lines the program printed, once it has printed | all |

C code appears only when the user asks for it, with `cstep` or `cdive`: a reader who knows no C meets the bytecode first.

- **Layout:** Panes stack vertically.
- **C pane:** The eval loop runs the generated `Python/generated_cases.c.h`. SPyC steps through it and shows the
  matching line of the readable `Python/bytecodes.c`, which the build's debug information names, with the current
  micro-op marked in the instruction's chain
  (`_GUARD_TOS_INT + _GUARD_NOS_INT + _BINARY_OP_ADD_INT + ...`). A line with no readable match is shown from
  the generated file in a different color.
- **Value stack:** Top first, each value with its type, a short repr, and the name the instruction's stack effect gives it
  (`(left, right -- res)`). Values the instruction consumes are marked; values it produced are marked as new.
- **Colors:** A fixed color per pane title, a highlighted current line, consumed values in red and new values in green,
  syntax highlighting with Pygments when it is installed, and explanations in a dim line under their pane.
  Colors only on a TTY and never when `NO_COLOR` is set.

### Scripted sessions

`spyc run --commands FILE SCRIPT` runs the commands in the file, prints each screen without clearing,
and exits. It makes every session reproducible, for tests and for checking a change without a terminal.

## Architecture

SPyC runs in one gdb process. It adds its commands to gdb's own console and draws the screen from there.
[architecture.md](architecture.md) maps every module and the data flow between them.

```
 launcher (Python 3.12)                 gdb's embedded Python                debug CPython
┌──────────────────────────┐  runs  ┌──────────────────────────────┐ ptrace ┌──────────────────┐
│ rc_spyc.cli               │──────►│ rc_spyc.gdb                   │◄──────►│ the user's script │
│  run                      │       │  commands ─ stepping          │        │ + SPyC's check    │
└──────────────────────────┘        │  tracker ─ frames ─ cases     │        └────────┬─────────┘
                                    │  state ─ render ─ explain     │                 │ prints, reads
                                    └──────────────────────────────┘        ┌────────┴─────────┐
                                                                            │ the program's pty │
                                                                            └──────────────────┘
```

- **Launcher** (`rc_spyc/cli.py`) starts gdb, with CPython's `libpython.py` and the gdb side loaded. It holds
  the program's terminal, and carries what is printed and typed.
- **gdb side** (`rc_spyc/gdb/`) runs in gdb's embedded Python. It tracks the interpreter, builds the state,
  and draws it.
- **The debugged CPython** runs the user's script directly, on a terminal of its own. The check compiled into it
  is the only part of SPyC there.

### State and rendering

Every command returns a `DebuggerState`: a plain dataclass with the Python location, the current instruction and its
micro-op, the C location, the value stack, the call stack and the exit status. A separate renderer
turns the state into the screen. Commands never print. This keeps the stepping logic testable on its own,
and lets a full-screen TUI be added later by drawing the same state.

### Tracking the interpreter

SPyC does not use `sys.monitoring`: its LINE and INSTRUCTION events replace instructions with instrumented ones
that run the generic, unspecialized form, so the user would never see `FOR_ITER_RANGE` or `BINARY_OP_ADD_INT`.

SPyC builds CPython with a check at the start of every instruction. It is idle until the tracker arms it. Then it decides,
inside the process, whether this instruction is one the user asked to see, and only then stops in gdb. The instructions
are the same as in a CPython without the check: 7 of 7 scripts gave the same sequence.

- `opstep` stops at the next instruction of the script, and specialization happens live (`FOR_ITER` turns into
  `FOR_ITER_RANGE` on the third pass of a loop).
- `pystep` stops at the next line. The instructions in between cost no stop: a line of 12,000 takes 0.03 s.
- Code outside the script runs with no stop. When it calls back into the script, the check stops there.
- A script that only computes runs about 5% slower. Details in [tracker.md](specs/tracker.md).

## Components

### Launcher

`rc_spyc/cli.py`, built with argparse. Entry point `spyc`.

- `spyc run SCRIPT [ARGS]...` starts a session on a file; `spyc run -c CODE [ARGS]...` on code given on the command
  line, as `python -c` does.
- `--commands FILE` runs a scripted session.
- `SPYC_PYTHON` and `SPYC_CPYTHON_SRC`, which the image sets, name the debug CPython and its source tree.

### Docker image

`Dockerfile` at the repository root, built by the user.

- Base `ubuntu:24.04`, for gdb 15, Python 3.12 inside gdb, and `python3-pygments`.
- CPython at the exact supported tag, configured with `-O0 -g3` and built with gcc, so the eval loop uses computed
  gotos and every C line is steppable. The JIT stays off.
- The CPython source is prepared before the build: the check, and `#line` directives that lead gdb to `bytecodes.c`
  ([packaging.md](specs/packaging.md#preparing-cpython)).
- The C sources stay in the image, for gdb, for the C pane and for the explanation checks.
- SPyC is installed from the build context, so the image matches the commit it was built from.
- The bytecode metadata (see [Cases](#cases)) is generated during the build.
- Runs as a non-root user, with `/work` as the working directory and `spyc` as the entry point.

### Tracker

`rc_spyc/gdb/tracker.py`. Tells the check when to stop and reads what it reports, as described in
[Tracking the interpreter](#tracking-the-interpreter).

### Stepping

`rc_spyc/gdb/stepping.py`. The commands of the zoom levels, built on the tracker.

- `pystep`, `pynext` and `pyfinish` each set a mode of the check, so whatever they pass over runs without stops.
- `cstep` moves one line in the current C code, the instruction's own or a function's, and runs the calls on the way. It
  passes over the generated scaffolding and the lines that compile to nothing.
- `cdive` on a Python line runs to its first call and enters the called function, found from the callable on the value
  stack: the C function that does the work, past the conversion of its arguments, or the first instruction of a Python
  function, from the script or from a library. Inside C and for other instructions it goes to the next function that
  the code calls, found from the calls in its machine code, and passes over housekeeping: the GIL, locks, memory and
  reference counts. It lands in the specializer (`_Py_Specialize_*`), because watching specialization is part of what SPyC
  teaches. Where CPython calls the C library it stops, and names the system call that follows. The housekeeping list lives
  in one place and is covered by integration tests.
  Measured: 4 to 77 ms per dive. Details in [stepping.md](specs/stepping.md).
- `pyreturn` finishes C frames until the eval loop is back on top.
- Errors raise `gdb.GdbError` with a short message.

### Frames

`rc_spyc/gdb/frames.py`. Reads the interpreter's internal structures, using `libpython.py` where it can.

- The Python location from `instr_ptr` and the code's line table.
- The value stack, from the eval loop's `stack_pointer` (or the frame's saved `stackpointer` away from an
  instruction start) down to the frame's stack base, with each `_PyStackRef` decoded: tagged ints, immortal and
  borrowed references, and NULL.
- The call stack: gdb's current C function, then the Python frames of the `tstate->current_frame` chain.

This module and the generated metadata are the only places that know a CPython version's internals.

### Cases

`rc_spyc/gdb/cases.py`. Describes the instructions of the build.

- A metadata file is generated from `Python/bytecodes.c` of the exact build:
  opcode names (base and specialized), each instruction's chain of micro-ops, each micro-op's stack effect,
  and the lines of each micro-op.
- At run time it answers what an instruction takes and leaves on the stack, and which micro-op a line of `bytecodes.c`
  belongs to.
- The file is generated in the Docker build. It is derived from CPython's source, so it is never committed.

### Renderer

`rc_spyc/gdb/render.py`. Turns a `DebuggerState` into the screen, as described in [Screen](#screen).
Plain functions of the state and the terminal size, with no gdb calls, so it is tested without gdb.

## Explanations

Short English explanations, written ahead of time and shipped in `rc_spyc/gdb/explanations.json`. No AI at run time.

- **What is covered:** what a corpus of short examples reaches: about 60 instructions, the 20 C functions `cdive` lands
  on most, the five concepts the value stack shows (tagged ints, immortal and borrowed references, `NULL`, new values)
  and the lines that are safe to skip. About 90 entries.
- **What is not covered** shows its name and `No explanation yet`. SPyC never guesses one.
- **Form:** at most two lines, saying what it does and why it is interesting, never repeating the name.
  Free-threaded-only code, `assert` and statistics share one "safe to skip" entry, and the code generator's own
  lines (`DEAD(...)`) another.
- **Each entry carries:** the symbol it explains, a fingerprint of each source line its claims rest on
  (a hash, so no CPython text is committed), and a short Python snippet that makes it appear.
- **Checks:** a test verifies that each symbol exists and each fingerprint matches a line inside the symbol's own
  definition in the source of the exact build. An integration test runs each snippet and verifies that the symbol is reached.
  Two independent reviews check each entry against the source; an entry is kept only when both agree,
  and an entry that fails twice is dropped and the code is shown alone. See [explanations.md](specs/explanations.md).
- The maintainer reviews the first ten entries to set the style. The tool says that the explanations were written with AI and
  checked against the source, and links to issue reporting.

## Scope for v1

v1 is a walking skeleton: the smallest SPyC that shows what pdb cannot, the bytecode and the C beneath a line, built
end to end first and widened afterwards. The bytecode and C levels come first, by about the 39th session, so they
are tried on real scripts early. See [the roadmap](roadmap.md).

**In v1 (release 0.1.0):**

- Linux on x86_64, in the Docker image only. The latest stable CPython only: 3.15.3 today.
- `spyc run` of a single file or of `-c CODE`, with arguments, and `--commands`.
- `pystep`, `pynext`, `pyfinish`, `opstep`, `cstep`, `cdive` and `pyreturn`, with the screen described above.
- The program's output in SPyC's screen, `input()` included.
- The explanations of what the corpus reaches, with their checks. The coverage check is a report, not a gate.
- The Dockerfile.

**Later, not specified yet:** the full call stack with every C frame, a wide layout, and the explanations of every
instruction.

**Out:**

- Stopping at a chosen place in the program. A session steps from the first line.
- Any install outside Docker, and hosted images.
- A full-screen TUI (Textual or gdb's own TUI). The state and renderer split keeps the door open.
- Other CPython versions, and a reduced mode without the bytecode level.
- macOS, Windows, Linux on aarch64 (its code would be one more module, see decision 17), and Docker Desktop on macOS or Windows.
- Attaching to a running process, threads, subinterpreters, free-threaded builds.
- Stepping through the user's other modules by themselves: a module next to the script runs without stops, until `cdive`
  enters one of its functions.
- Packages from outside the standard library: the image does not install them.
- Deep C recursion as in an optimized build: CPython is built with `-O0`, so C frames are larger, and recursion through
  C (`sorted` calling `__lt__` calling `sorted`) overflows the 8 MB C stack at a depth of 200 to 400.
- C extensions beyond what their own debug info allows.
- AI explanations at run time.

## Testing

- **Unit tests** cover the launcher, the renderer (with recorded states), the cases mapping (with a small metadata
  fixture of SPyC's own), and the explanations data. No gdb, no CPython source and no network.
- **Integration tests** (`@pytest.mark.gdb`) run scripts from `tests/scripts/` under real gdb, inside the Docker image,
  and assert the instruction sequence (including specialization), the value stack, where `cstep` stops and `cdive` lands,
  and that each explanation's snippet reaches its symbol.
- CI runs pre-commit and the unit tests, on Python 3.10 to 3.15, on every PR. A separate job builds the image, caches it, and runs the
  integration tests in it.

## Release

- Semantic versioning, starting at `0.1.0`. Changes are listed in `CHANGELOG.md`, in the Keep a Changelog format.
- **One CPython per major version:** each major version of SPyC supports one CPython minor version, the latest stable
  one. When a new CPython minor version is released, SPyC moves to it in a new major version.
  Earlier releases stay available by tag (`docker build https://github.com/rc2215/spyc.git#v1.4.0`).
  The README lists which SPyC version matches which CPython version. There is no maintenance branch.
- CPython patch releases are picked up within the same major version.
- A release is a tag. Users build the image from it; nothing is published.

## Licensing

SPyC is MIT. CPython code is under the PSF license and is never committed here:
the Docker image builds CPython from its own source, and the bytecode metadata is generated from that source on the
user's machine.

## Open Questions

Open:

- **Windows with WSL2:** does SPyC run there, with Docker Engine inside the Linux distribution or with Docker Desktop? v1
  supports neither Windows nor Docker Desktop, but WSL2 is a Linux on x86-64, and people will try it. Not tried yet. What to
  check: the image builds, gdb may trace in the container, the launcher's terminal works, and a script under `/mnt/c` runs.
- **Colors on a light background:** the prototype draws in the exact colors of the logo, and its yellow `#fdcf44` cannot be
  read on white (contrast 1.5, where normal text needs 4.5). Proposed: two color sets, the logo's yellow on a dark
  background and a dark gold such as `#946c00` (4.8 on white) on a light one, turned on with an option such as
  `spyc --light`, because not every terminal reports its background. The other colors need checking on white too.
  To decide with it: [the specs](specs/state-and-render.md#colors) use the 16 ANSI colors, which follow the terminal's
  theme, so exact colors would change them.

Settled in the specs, each with a spike:

- **Following calls:** the check runs for every frame and stops only in followed code. Generators, callbacks from C and
  exceptions are covered in [tracker.md](specs/tracker.md).
- **The cases metadata:** CPython's own `Tools/cases_generator`, run by the target interpreter and cached.
  See [cases.md](specs/cases.md).
- **The opcode table inside gdb:** from that metadata, including the target's `dis` tables.
- **The program's terminal:** gdb's `inferior-tty`, set to a pty that the launcher holds (S12).
  See [packaging.md](specs/packaging.md#the-programs-terminal).

## Decisions

Settled decisions, oldest first. Each has a record in [decisions/](decisions/) with its context, the alternatives
considered and its consequences. A decision changes only through a change to its record and to this index.

| # | Decision |
|---|---|
| 1 | [Build on gdb](decisions/0001-build-on-gdb.md) |
| 2 | [A learning tool for curious Python developers](decisions/0002-a-learning-tool.md) |
| 3 | [Track instructions with a hardware watchpoint, not `sys.monitoring`](decisions/0003-hardware-watchpoint-tracking.md) (replaced by 14) |
| 4 | [Four zoom levels](decisions/0004-four-zoom-levels.md) |
| 5 | [The latest CPython only, one per major version, Linux x86_64 only](decisions/0005-latest-cpython-linux-only.md) |
| 6 | [A Dockerfile the user builds, and nothing else](decisions/0006-dockerfile-only.md) |
| 7 | [One process inside gdb, a plain screen redrawn each step](decisions/0007-one-process-plain-screen.md) |
| 8 | [argparse for the launcher](decisions/0008-argparse-launcher.md) |
| 9 | [Explanations written ahead of time and checked automatically](decisions/0009-explanations-ahead-of-time.md) |
| 10 | [Package name `rc-spyc`](decisions/0010-package-name-rc-spyc.md) |
| 11 | [Every change through a reviewed PR](decisions/0011-reviewed-prs.md) |
| 12 | [v1 is a walking skeleton](decisions/0012-walking-skeleton.md) |
| 13 | [Step from the first line, show C on demand, give the program its own pane](decisions/0013-step-only.md) |
| 14 | [Build a check into CPython](decisions/0014-check-inside-cpython.md) |
| 15 | [Start from the call](decisions/0015-start-from-the-call.md) |
| 16 | [Show the program's output in SPyC's screen, through a terminal of its own](decisions/0016-one-screen-with-its-own-terminal.md) |
| 17 | [Support x86-64 only, with its code in one module](decisions/0017-processor-code-in-one-module.md) |
| 18 | [Step over calls in C, and dive by the calls of the current function](decisions/0018-stepping-inside-c.md) (proposed) |
| 19 | [Show where CPython hands the work to the system](decisions/0019-show-where-cpython-ends.md) |
