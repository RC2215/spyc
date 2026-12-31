# Roadmap

The order in which SPyC v1 is built ([design: scope](design.md#scope-for-v1)). Each task is one branch and one pull request, built from the spec sections it
names; the spec's examples for those sections become the task's tests. A task is done when the definition of done in
[CLAUDE.md](../CLAUDE.md) holds.

Sizes are in sessions of about one hour of the maintainer's time (planning, review and running it): **S** one session,
**M** two or three, **L** four or five.

## M1: from a line to the function it calls

Goal: in the Docker image, one `cdive` from the first screen of a script whose line is `os.getcwd()` lands in
`os_getcwd_impl`, and one on `os.path.exists()` in `Lib/genericpath.py`. `pystep` and `opstep` work on the way, with the
Python, Bytecode, Value stack, C and Call stack panes, in sessions run with `--commands`. This is the main question SPyC
answers ([decision 15](decisions/0015-start-from-the-call.md)).

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 1 | `claude/scaffolding` | `pyproject.toml` (PEP 621, poetry-core), the `rc_spyc` package with `exceptions.py` and `py.typed`, pre-commit (ruff, mypy, poetry checks), pytest, `tests/scripts/loop.py`, workflows `pre-commit.yaml` and the `unit` job of `tests.yaml` on Python 3.10 to 3.15 | [packaging: repository layout, CI](specs/packaging.md#repository-layout) | M |
| 2 | `claude/docker-image` | `Dockerfile`, and the `gdb` job of `tests.yaml` that builds and caches it and runs `pytest -m gdb`. Includes two open checks: is `--cap-add=SYS_PTRACE` still needed, and does the image build and trace under WSL2 ([design: open questions](design.md#open-questions)) | [packaging: Docker image, CI](specs/packaging.md#docker-image) | L |
| 3 | `claude/cpython-check` | `cpython/prepare.py` and the check, in the image's build, and the test that compares its instructions with a CPython without it | [packaging: preparing CPython](specs/packaging.md#preparing-cpython), [tracker: the check, is the run unchanged](specs/tracker.md#the-check) | M |
| 4 | `claude/gdb-session` | `spyc run` and `spyc --version` with the image's paths, starting gdb, `session.json`, the private directory, `rc_spyc.gdb.main()`, the program's exit, and `types-gdb` for mypy. The program prints to gdb's terminal until task 15 | [packaging: launcher, spyc run](specs/packaging.md#launcher), [stepping: start](specs/stepping.md#start) | M |
| 5 | `claude/cases-generator` | `_cases_gen.py`, `_cases_cache.py` and `_prepare.py`: the metadata file, its cache and the Docker build step | [cases: generation, metadata file](specs/cases.md#generation) | M |
| 6 | `claude/cases-loader` | `Cases` in `rc_spyc/gdb/cases.py`: names, stack effects with the family head's, the micro-op of a line, compiled-out lines | [cases: stack effect, C line mapping, interface](specs/cases.md#interface) | M |
| 7 | `claude/tracker` | `Tracker`: start, the modes, what is followed, `resync()`, `ProgramExited` | [tracker](specs/tracker.md#what-is-followed) | M |
| 8 | `claude/frames-python` | `FrameReader`: location, the line table with the handler rule, the instructions of a line, locals, the call stack | [frames: reading a frame, line numbers, instructions of a line, locals, call stack](specs/frames.md#reading-a-frame) | M |
| 9 | `claude/value-stack` | Decoding `_PyStackRef` with immortal and borrowed, with property-based tests, the reprs, and `StackLabels` | [frames: value stack](specs/frames.md#value-stack) | L |
| 10 | `claude/render` | The state dataclasses and the renderer's Python, Bytecode, Value stack and Call stack panes, the layout with property-based tests, colors and `NO_COLOR`, and `types-Pygments` for mypy | [state-and-render](specs/state-and-render.md), [screens: pystep, opstep](specs/screens.md#pystep) | M |
| 11 | `claude/pystep-opstep` | `Session`, `commands.py`, `pystep`, `opstep` with its first step that shows and does not run, `--commands`, the empty-line repeat, the exit screen | [stepping: session, pystep, opstep](specs/stepping.md#session) | M |
| 12 | `claude/callee` | What a call is about to run, on the screen before it runs | [frames: the called function](specs/frames.md#the-called-function) | M |
| 13 | `claude/cdive-calls` | `cdive` from a Python line and at a call, into C functions and script functions, and the C pane | [stepping: cdive](specs/stepping.md#cdive), [state-and-render: C](specs/state-and-render.md#c), [screens: cdive](specs/screens.md#cdive) | M |
| 14 | `claude/cdive-library` | `cdive` into library functions written in Python, and their source in the Python pane | [stepping: CALL instructions](specs/stepping.md#call-instructions), [frames: library files](specs/frames.md#library-files) | M |

## M2: the whole session

Goal: the rest of v1's commands, and a program that prints and reads input.

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 15 | `claude/program-terminal` | The program's pty, its output live and in the Output pane, `input()` and Ctrl-C | [packaging: the program's terminal](specs/packaging.md#the-programs-terminal), [state-and-render: Output](specs/state-and-render.md#output) | M |
| 16 | `claude/pynext-pyfinish` | `pynext` and `pyfinish` | [stepping: pynext, pyfinish](specs/stepping.md#pynext) | S |
| 17 | `claude/cstep` | `cstep`, over the calls of a line ([decision 18](decisions/0018-stepping-inside-c.md), confirm it first), and dim lines in the C pane | [stepping: C line steps, cstep](specs/stepping.md#c-line-steps), [screens: cstep](specs/screens.md#cstep) | M |
| 18 | `claude/cdive-instructions` | `cdive` on other instructions and inside C functions (decision 18, confirm it first), the housekeeping list and its check, the stop limit, and the stop where CPython calls the C library, with the system call it makes | [stepping: other instructions, where CPython ends](specs/stepping.md#other-instructions) | L |
| 19 | `claude/pyreturn` | `pyreturn` | [stepping: pyreturn](specs/stepping.md#pyreturn), [screens: pyreturn](specs/screens.md#pyreturn) | S |
| 20 | `claude/gdb-commands` | A redraw after gdb's own commands that move the process | [stepping: commands](specs/stepping.md#commands) | S |
| 21 | `claude/run-code-option` | `spyc run -c CODE` | [packaging: launcher](specs/packaging.md#launcher) | S |

## M3: explanations for v1

Goal: what the corpus reaches has a checked explanation: about 60 instructions, the 20 most frequent `cdive`
landings, the concepts and the skip entries.

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 22 | `claude/explanations-checks` | `explain.py`, the file schema, the schema, symbol, evidence and review checks, the coverage report, `tools/explanations/inventory.py` and `show.py` | [explanations: file, checks, interface](specs/explanations.md#file) | M |
| 23 | `claude/explanations-style` | The first ten entries, for the maintainer to set the style | [explanations: form, writing and review](specs/explanations.md#form) | M |
| 24 | `claude/explanations-reach` | The corpus, `landings.py`, and the reach check | [explanations: what is covered, checks](specs/explanations.md#what-is-covered) | M |
| 25 | `claude/explanations-batch-N` | Three batches of about 30 entries, each with its two reviews | [explanations: writing and review](specs/explanations.md#writing-and-review) | M each |

## M4: release 0.1.0

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 26 | `claude/readme` | The README in the layout of [style.md](style.md#docs), with the `spyc` shell alias for the Docker image, the limits (Docker only, threads, only the script file is stepped, the standard library only, deep C recursion at `-O0`), a new demo and the SPyC to CPython table | [design: release](design.md#release) | M |
| 27 | `claude/release-0.1.0` | `CHANGELOG.md`, started with 0.1.0, the version, then the maintainer tags `v0.1.0` | [design: release](design.md#release) | S |

## Order and dependencies

- Tasks 1 to 3 come first: every gdb task needs the prepared CPython in the image to run its integration tests.
- In M1, tasks 4 to 6 can be built in any order; 7 needs 3 and 4; 8 to 14 follow in order.
- M2 needs M1. Its tasks can be built in any order, but 19 needs 17 or 18.
- M3 needs `cdive` (tasks 13 and 18) for the corpus landings; task 22 can start any time after task 6.
- Totals, at the sizes above: M1 about 39 sessions, M2 about 14, M3 about 15, M4 about 4, so about 72 to 0.1.0. At one
  session a day, the first screen comes after about a month, the first dive into a C function a week later, and 0.1.0
  after about two and a half months.

## Keeping the design current

A task that finds a spec wrong fixes the spec in the same pull request, before the code. A change to the
architecture, the scope or a decision updates [design.md](design.md) first, as CLAUDE.md requires.
