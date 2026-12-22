# SPyC Design
> More than Python, less than C.

**SPyC** lets you step through a Python script, or a line of code, and zoom in, level by level, from the Python line to the bytecode
instruction that runs it and down to the CPython C code underneath. It is a terminal learning tool for the latest
CPython, on Linux, built on gdb.

Spikes on the real build (S0 to S8 in [the specs](specs/README.md#spikes)) proved that gdb can step a Python script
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
- **Real CPython, unchanged:** SPyC watches the interpreter from the outside and never changes what runs.
  Specialization, caches and the eval loop behave exactly as in a normal run, and nothing of SPyC is loaded into the
  process.
- **Python first:** The user starts at the Python line and zooms in only when they ask for it.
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
| `cstep` | `cn` | C line | Run to the next line of C, inside or below the current instruction |
| `cdive` | `cdv` | C function | Run to the next C function the current instruction calls. Repeat to walk through them |
| `pyreturn` | `cr` | C line | Finish the C functions and return to the instruction's own C code in the eval loop |

The first `opstep` on a line runs nothing: it shows the line's first instruction before it runs. The next one runs it.

An empty line repeats the last command, so stepping is one key. The short aliases avoid gdb's own `n`, `s`, `c`, `p`
and `cd`. gdb's own `continue` stays: SPyC resumes the process with it.

### Screen

The terminal is a tmux window with two panes. SPyC's screen and its `(spyc)` prompt are in one; the program has the other
to itself, where it prints and reads `input()`, so the two never mix.

Each step clears SPyC's pane and redraws one screen. What it shows follows the level the user is at:

| Pane | Shows | Levels |
|---|---|---|
| Python | The script around the current line | all |
| Bytecode | The instructions of the current line, the current one marked, with its specialization and explanation | bytecode, C |
| C | The C line that runs now: the instruction's own C code from `Python/bytecodes.c`, or the C function below it | C |
| Value stack | The interpreter's value stack, labeled with the names of the instruction's stack effect | bytecode, C |
| Call stack | The current C function and the Python frames | all |

C code appears only when the user asks for it, with `cstep` or `cdive`: a reader who knows no C meets the bytecode first.

- **Layout:** Panes stack vertically.
- **C pane:** The eval loop runs the generated `Python/generated_cases.c.h`. SPyC steps through it and shows the
  matching line of the readable `Python/bytecodes.c`, with the current micro-op marked in the instruction's chain
  (`_GUARD_TOS_INT + _GUARD_NOS_INT + _BINARY_OP_ADD_INT + ...`). A line with no readable match is shown from
  the generated file in a different color.
- **Value stack:** Top first, each value with its type, a short repr, and the name the instruction's stack effect gives it
  (`(left, right -- res)`). Values the instruction consumes are marked; values it produced are marked as new.
- **Colors:** A fixed color per pane title, a highlighted current line, consumed values in red and new values in green,
  syntax highlighting with Pygments when it is installed, and explanations in a dim line under their pane.
  Colors only on a TTY and never when `NO_COLOR` is set.

### Scripted sessions

`spyc run --commands FILE SCRIPT` runs the commands in the file, prints each screen without clearing,
and exits. It opens no tmux window: what the program prints comes out between the screens. It makes every session
reproducible, for tests and for checking a change without a terminal.

## Architecture

SPyC runs in one gdb process. It adds its commands to gdb's own console and draws the screen from there.
[architecture.md](architecture.md) maps every module and the data flow between them.

```
 launcher (Python 3.12)                 gdb's embedded Python                debug CPython
┌──────────────────────────┐  tmux  ┌──────────────────────────────┐ ptrace ┌──────────────────┐
│ rc_spyc.cli               │──────►│ rc_spyc.gdb                   │◄──────►│ the user's script │
│  run                      │       │  commands ─ stepping          │        │ (unmodified)      │
└──────────────────────────┘        │  tracker ─ frames ─ cases     │        └────────┬─────────┘
                                    │  state ─ render ─ explain     │                 │ prints, reads
                                    └──────────────────────────────┘        ┌────────┴─────────┐
                                                                            │ the program's pane│
                                                                            └──────────────────┘
```

- **Launcher** (`rc_spyc/cli.py`) opens the tmux window and starts gdb in it, with CPython's `libpython.py` and the
  gdb side loaded.
- **gdb side** (`rc_spyc/gdb/`) runs in gdb's embedded Python. It tracks the interpreter, builds the state,
  and draws it.
- **The debugged CPython** runs the user's script directly, on the terminal of its own pane. Nothing of SPyC is loaded
  into it.

### State and rendering

Every command returns a `DebuggerState`: a plain dataclass with the Python location, the current instruction and its
micro-op, the C location, the value stack, the call stack and the exit status. A separate renderer
turns the state into the screen. Commands never print. This keeps the stepping logic testable on its own,
and lets a full-screen TUI be added later by drawing the same state.

### Tracking the interpreter

SPyC does not use `sys.monitoring`: its LINE and INSTRUCTION events replace instructions with instrumented ones
that run the generic, unspecialized form, so the user would never see `FOR_ITER_RANGE` or `BINARY_OP_ADD_INT`.

At the start of every instruction the eval loop writes `frame->instr_ptr`. SPyC puts a hardware access watchpoint on
that field of the current frame and keeps only the stops on the line right after that write, so gdb stops once per
instruction, in that frame only. Measured on 3.15.3 with an `-O0 -g3` build: 0.45 to 0.71 ms per instruction, and
specialization happens live (`FOR_ITER` turns into `FOR_ITER_RANGE` on the third pass of a loop).

- `opstep` continues to the next instruction stop.
- `pystep` repeats it until the line, computed from `instr_ptr` and the code's line table, changes. A line that runs
  many instructions takes as long as all of them: a comprehension over 2,000 items is 12,016 stops, 8.5 s. The screen
  shows progress and Ctrl-C stops it.
- Calls and returns are followed by a second hardware watchpoint, on `tstate->current_frame`, with a condition gdb
  evaluates itself: it stops only when the new frame's code belongs to the script, or when the watched frame is left.
  The instruction watchpoint then moves to that frame. Code outside the script runs with no stop, apart from 0.2 to
  0.33 ms per Python frame change.
- When the watched frame returns into library code, the instruction watchpoint is removed before its memory is
  reused. Details in [tracker.md](specs/tracker.md).

A hardware watchpoint uses the CPU's debug registers through the kernel, for the traced process only.
Some virtual machines and emulators do not provide them: SPyC says so and exits.

## Components

### Launcher

`rc_spyc/cli.py`, built with argparse. Entry point `spyc`.

- `spyc run SCRIPT [ARGS]...` starts a session on a file; `spyc run -c CODE [ARGS]...` on code given on the command
  line, as `python -c` does.
- `--commands FILE` runs a scripted session.
- `SPYC_PYTHON` and `SPYC_CPYTHON_SRC`, which the image sets, name the debug CPython and its source tree.

### Docker image

`Dockerfile` at the repository root, built by the user.

- Base `ubuntu:24.04`, for gdb 15, Python 3.12 inside gdb, tmux and `python3-pygments`.
- CPython at the exact supported tag, configured with `-O0 -g3` and built with gcc, so the eval loop uses computed
  gotos and every C line is steppable. The JIT stays off.
- The C sources stay in the image, for gdb, for the C pane and for the explanation checks.
- SPyC is installed from the build context, so the image matches the commit it was built from.
- The bytecode metadata (see [Cases](#cases)) is generated during the build.
- Runs as a non-root user, with `/work` as the working directory and `spyc` as the entry point.

### Tracker

`rc_spyc/gdb/tracker.py`. Owns the watchpoints and knows which frame is current, as described in
[Tracking the interpreter](#tracking-the-interpreter).

### Stepping

`rc_spyc/gdb/stepping.py`. The commands of the zoom levels, built on the tracker.

- `pynext` and `pyfinish` narrow the frame watchpoint to the current frame and its caller, so calls run without
  stops.
- `cstep` moves one C line, inside the current instruction or below it. It steps by machine instructions, because gdb's
  own `step` can run away in functions that start with a label (`_Py_dict_lookup`), and passes over the generated
  scaffolding, the lines that compile to nothing and the inline helpers of the headers.
- `cdive` lands on the C function a `CALL` calls, found from the callable on the value stack. For other instructions
  it steps by machine instructions until a new C frame appears below the eval loop, and lands there.
  It steps over helpers that are plumbing, such as `check_periodics`. When the call is to a Python function of the script it
  lands on that function's first instruction instead; a Python function from elsewhere has no C function to show. It lands in the specializer (`_Py_Specialize_*`), because watching
  specialization is part of what SPyC teaches. The plumbing list lives in one place and is covered by integration tests.
  Measured: 0.01 to 0.25 s per dive. Details in [stepping.md](specs/stepping.md).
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

`rc_spyc/gdb/cases.py`. Maps the eval loop's code to the bytecode definitions.

- A metadata file is generated from `Python/bytecodes.c` and `Python/generated_cases.c.h` of the exact build:
  opcode names (base and specialized), each instruction's chain of micro-ops, each micro-op's stack effect,
  and the line ranges of each micro-op in both files.
- At run time it answers: which instruction and micro-op a line of `generated_cases.c.h` belongs to,
  and which line of `bytecodes.c` it matches.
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
end to end first and widened afterwards. The bytecode and C levels come first, by about the 33rd session, so they
are tried on real scripts early. See [the roadmap](roadmap.md).

**In v1 (release 0.1.0):**

- Linux on x86_64, in the Docker image only. The latest stable CPython only: 3.15.3 today.
- `spyc run` of a single file or of `-c CODE`, with arguments, and `--commands`.
- `pystep`, `pynext`, `pyfinish`, `opstep`, `cstep`, `cdive` and `pyreturn`, with the screen described above.
- The program in its own tmux pane, `input()` included.
- The explanations of what the corpus reaches, with their checks. The coverage check is a report, not a gate.
- The Dockerfile.

**Later, not specified yet:** the full call stack with every C frame, a wide layout, and the explanations of every
instruction.

**Out:**

- Stopping at a chosen place in the program. A session steps from the first line.
- Any install outside Docker, and hosted images.
- A full-screen TUI (Textual or gdb's own TUI). The state and renderer split keeps the door open.
- Other CPython versions, and a reduced mode without the bytecode level.
- macOS, Windows, Linux on aarch64, and Docker Desktop on macOS or Windows.
- Attaching to a running process, threads, subinterpreters, free-threaded builds.
- Stepping through the user's other modules: only the script file is stepped, and a module next to it runs without
  stops.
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

The questions the general design left open are settled in the specs, each with a spike:

- **Following calls:** a second watchpoint on `tstate->current_frame` with a condition evaluated by gdb, 0.2 to
  0.33 ms per frame change. Generators, callbacks from C, imports and exceptions are covered in
  [tracker.md](specs/tracker.md).
- **The cases metadata:** CPython's own `Tools/cases_generator`, run by the target interpreter and cached.
  See [cases.md](specs/cases.md).
- **The opcode table inside gdb:** from that metadata, including the target's `dis` tables.
- **The program's own pane:** gdb's `inferior-tty`, set to the tmux pane's terminal (S9).
  See [stepping.md](specs/stepping.md#start).

## Decisions

Settled decisions, oldest first. Each has a record in [decisions/](decisions/) with its context, the alternatives
considered and its consequences. A decision changes only through a change to its record and to this index.

| # | Decision |
|---|---|
| 1 | [Build on gdb](decisions/0001-build-on-gdb.md) |
| 2 | [A learning tool for curious Python developers](decisions/0002-a-learning-tool.md) |
| 3 | [Track instructions with a hardware watchpoint, not `sys.monitoring`](decisions/0003-hardware-watchpoint-tracking.md) |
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
