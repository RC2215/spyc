# Roadmap

The order in which SPyC v1 is built ([design: scope](design.md#scope-for-v1)). Each task is one branch and one pull request, built from the spec sections it
names; the spec's examples for those sections become the task's tests. A task is done when the definition of done in
[CLAUDE.md](../CLAUDE.md) holds.

Sizes are in sessions of about one hour of the maintainer's time (planning, review and running it): **S** one session,
**M** two or three, **L** four or five.

## M1: walking skeleton

Goal: `spyc run --commands steps.txt tests/scripts/loop.py` in the Docker image runs `opstep`, `cstep` and
`cdive` and prints the Bytecode, Value stack and C panes, in the script's module frame. This is the first point where
SPyC shows what pdb cannot.

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 1 | `claude/scaffolding` | `pyproject.toml` (PEP 621, poetry-core), the `rc_spyc` package with `exceptions.py` and `py.typed`, pre-commit (ruff, mypy, poetry checks), pytest, `tests/scripts/loop.py`, workflows `pre-commit.yaml` and the `unit` job of `tests.yaml` on Python 3.10 to 3.15 | [packaging: repository layout, CI](specs/packaging.md#repository-layout) | M |
| 2 | `claude/docker-image` | `Dockerfile`, and the `gdb` job of `tests.yaml` that builds and caches it and runs `pytest -m gdb`. Includes two open checks: do GitHub-hosted runners give hardware watchpoints inside Docker, and is `--cap-add=SYS_PTRACE` still needed | [packaging: Docker image, CI](specs/packaging.md#docker-image) | L |
| 3 | `claude/gdb-session` | `spyc run` and `spyc --version` with the image's paths, starting gdb, `session.json`, the private directory, `rc_spyc.gdb.main()`, the program's exit, and `types-gdb` for mypy. gdb runs in the plain terminal until task 14 | [packaging: launcher, spyc run](specs/packaging.md#launcher), [stepping: start](specs/stepping.md#start) | M |
| 4 | `claude/cases-generator` | `_cases_gen.py`, `_cases_cache.py` and `_prepare.py`: the metadata file, its cache and the Docker build step | [cases: generation, metadata file, C line mapping](specs/cases.md#generation) | L |
| 5 | `claude/cases-loader` | `Cases` in `rc_spyc/gdb/cases.py`: names, stack effects with the family head's, source lines, prologue lines, compiled-out lines | [cases: stack effect, interface](specs/cases.md#interface) | M |
| 6 | `claude/tracker-instructions` | Tracker start, the access watchpoint, the prologue-line filter, re-dispatch, `next_instruction()` in one frame | [tracker: start, why an access watchpoint, instruction starts](specs/tracker.md#start) | M |
| 7 | `claude/value-stack` | `FrameReader` for the module frame: location, the instructions of a line, decoding `_PyStackRef` with immortal and borrowed, with property-based tests, the reprs, and `StackLabels` | [frames: reading a frame, instructions of a line, value stack](specs/frames.md#reading-a-frame) | L |
| 8 | `claude/render-bytecode` | The state dataclasses and the renderer's Bytecode and Value stack panes, the layout with property-based tests, colors and `NO_COLOR`, and `types-Pygments` for mypy | [state-and-render](specs/state-and-render.md), [screens: opstep](specs/screens.md#opstep) | M |
| 9 | `claude/opstep` | `Session`, `commands.py`, `opstep` with its first step that shows and does not run, `--commands`, the empty-line repeat, the exit screen | [stepping: session, opstep](specs/stepping.md#session) | M |
| 10 | `claude/cstep` | The C line step, `cstep`, running freely from the `c` level, detecting the next instruction by its prologue line, and the C pane with dim lines | [stepping: C line steps, cstep](specs/stepping.md#c-line-steps), [state-and-render: C](specs/state-and-render.md#c), [screens: cstep](specs/screens.md#cstep) | M |
| 11 | `claude/cdive` | `cdive` for other instructions, the plumbing list, the step limit | [stepping: other instructions](specs/stepping.md#other-instructions) | M |

## M2: following the script

Goal: v1's commands work across calls, generators, exceptions and imports: `pystep`, `pynext`, `pyfinish` and
`pyreturn` are added, with the Python and Call stack panes, and the program in its own tmux pane.

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 12 | `claude/tracker-frames` | The frame watchpoint, its condition and `$spyc_left`, scopes, generators, imports, `resync()`, `ProgramExited`, the main thread only | [tracker: frame changes, imports, interface](specs/tracker.md#frame-changes) | L |
| 13 | `claude/frames-python` | The line table with the handler rule, locals, the call stack from `tstate->current_frame` | [frames: line numbers, locals, call stack](specs/frames.md#line-numbers) | M |
| 14 | `claude/program-pane` | The tmux window and the program's pane, `input()`, Ctrl-C, and the Python and Call stack panes | [packaging: the tmux window](specs/packaging.md#the-tmux-window), [stepping: start](specs/stepping.md#start), [screens: pystep](specs/screens.md#pystep) | M |
| 15 | `claude/pystep` | `pystep` and the `python` level | [stepping: pystep](specs/stepping.md#pystep) | M |
| 16 | `claude/pynext-pyfinish` | `pynext` and `pyfinish` | [stepping: pynext, pyfinish](specs/stepping.md#pynext) | M |
| 17 | `claude/cdive-calls` | `cdive` on calls: the callable, the entry points, Python callees | [stepping: CALL instructions](specs/stepping.md#call-instructions) | M |
| 18 | `claude/pyreturn` | `pyreturn` | [stepping: pyreturn](specs/stepping.md#pyreturn), [screens: pyreturn](specs/screens.md#pyreturn) | S |
| 19 | `claude/gdb-commands` | A redraw after gdb's own commands that move the process | [stepping: commands](specs/stepping.md#commands) | S |
| 20 | `claude/run-code-option` | `spyc run -c CODE` | [packaging: launcher](specs/packaging.md#launcher) | S |

## M3: explanations for v1

Goal: what the corpus reaches has a checked explanation: about 60 instructions, the 20 most frequent `cdive`
landings, the concepts and the skip entries.

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 21 | `claude/explanations-checks` | `explain.py`, the file schema, the schema, symbol, evidence and review checks, the coverage report, `tools/explanations/inventory.py` and `show.py` | [explanations: file, checks, interface](specs/explanations.md#file) | M |
| 22 | `claude/explanations-style` | The first ten entries, for the maintainer to set the style | [explanations: form, writing and review](specs/explanations.md#form) | M |
| 23 | `claude/explanations-reach` | The corpus, `landings.py`, and the reach check | [explanations: what is covered, checks](specs/explanations.md#what-is-covered) | M |
| 24 | `claude/explanations-batch-N` | Three batches of about 30 entries, each with its two reviews | [explanations: writing and review](specs/explanations.md#writing-and-review) | M each |

## M4: release 0.1.0

| # | Branch | Task | Specs | Size |
|---|---|---|---|---|
| 25 | `claude/readme` | The README in the layout of [style.md](style.md#docs), with the `spyc` shell alias for the Docker image, the limits (Docker only, threads, only the script file is stepped, the standard library only, deep C recursion at `-O0`), a new demo and the SPyC to CPython table | [design: release](design.md#release) | M |
| 26 | `claude/release-0.1.0` | `CHANGELOG.md`, started with 0.1.0, the version, then the maintainer tags `v0.1.0` | [design: release](design.md#release) | S |

## Order and dependencies

- Tasks 1 and 2 come first: every gdb task needs the image to run its integration tests.
- In M1, tasks 3 to 5 can be built in any order; 6 needs 3 and 5; 7 to 11 follow in order. A `cstep` or `cdive`
  that enters a Python function waits for task 12.
- M2 needs M1. Within it, 12 to 16 follow the script, 17 and 18 the C level; 19 and 20 can come any time
  after 15.
- M3 needs `cdive` (tasks 11 and 17) for the corpus landings; task 21 can start any time after task 5.
- Totals, at the sizes above: M1 about 33 sessions, M2 about 20, M3 about 15, M4 about 4, so about 72 to 0.1.0. At one
  session a day, the first `opstep` screen comes after about four weeks, the first C
  screen a week later, and 0.1.0 after about two and a half months.

## Keeping the design current

A task that finds a spec wrong fixes the spec in the same pull request, before the code. A change to the
architecture, the scope or a decision updates [design.md](design.md) first, as CLAUDE.md requires.
