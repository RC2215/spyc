# Architecture map

The modules of SPyC and how data flows between them, from the launcher through gdb to the screen. The design is in
[design.md](design.md#architecture), the module layout in [packaging.md](specs/packaging.md#repository-layout),
and each part in its spec.

```mermaid
flowchart TB
    subgraph launcher["Launcher: the image's Python 3.12"]
        cli["cli.py<br/>spyc run"]
        cache["_cases_cache.py<br/>load_cases()"]
        gen["_cases_gen.py<br/>run by the target CPython"]
    end

    meta[("cases-HASH.json<br/>bytecode metadata")]
    session[("session.json")]

    subgraph gdbproc["gdb's embedded Python: rc_spyc.gdb"]
        init["__init__.py<br/>main()"]
        commands["commands.py<br/>gdb commands, the only printer"]
        stepping["stepping.py<br/>Session: pystep, opstep, cstep, cdive, ..."]
        tracker["tracker.py<br/>arms the check, Stop"]
        frames["frames.py<br/>location, value stack, call stack"]
        cases["cases.py<br/>names, stack effects, micro-ops"]
        state["state.py<br/>DebuggerState"]
        explain["explain.py<br/>explanations.json"]
        render["render.py<br/>panes and layout"]
    end

    subgraph target["Debugged CPython 3.15"]
        script["the user's script"]
        check["spyc_hook.c<br/>the check"]
    end

    screen(["the user's terminal"])
    program[("the program's pty<br/>held by cli.py")]

    cli --> cache
    cache -- "runs" --> gen
    gen -- "writes" --> meta
    cli -- "writes" --> session
    cli -- "runs gdb" --> init
    init -- "reads" --> session
    init -- "registers" --> commands
    cases -- "loads" --> meta

    commands -- "calls" --> stepping
    stepping --> tracker
    tracker -- "mode" --> check
    check -- "stops at an instruction" --> tracker
    script -- "every instruction" --> check
    tracker -- "Stop" --> stepping
    stepping -- "Stop" --> frames
    frames -- "reads memory via gdb and libpython.py" --> script
    frames -- "uses" --> cases
    frames -- "builds" --> state
    script -- "prints, reads input()" --> program
    state -- "DebuggerState" --> render
    explain -- "texts" --> render
    render -- "text" --> commands
    commands -- "prints" --> screen
    program -- "output, live while running" --> screen
    program -- "Output pane" --> state
```

## The flow of one command

1. **Launcher.** `spyc run` finds or generates the bytecode metadata with the target CPython, writes
   `session.json`, and starts gdb. It keeps running beside gdb and holds the program's terminal.
2. **Setup.** `rc_spyc.gdb.main()` loads the metadata into `Cases`, starts the tracker, and registers the
   commands.
3. **Step.** A command such as `opstep` calls the `Session` in `stepping.py`, which moves the process with the
   tracker until it returns a `Stop`. The first `opstep` on a line moves nothing: it only changes the level.
4. **Read.** `frames.py` reads the interpreter's memory at that stop: the Python location, the instructions of the
   line, the value stack with each `_PyStackRef` decoded and labeled from the stack effects in `Cases`, the locals
   and the call stack. Together they make a `DebuggerState`.
5. **Draw.** `render.py` turns the state into text, with the explanations from `explain.py`. Only `commands.py`
   prints it.

## Boundaries

- Only `commands.py`, `stepping.py`, `tracker.py`, `frames.py` and `__init__.py` (inside `main()`)
  import `gdb`. `cases.py`, `state.py`, `render.py` and `explain.py` do not, so they are unit-tested without gdb.
- The launcher side uses the stdlib only. `_cases_gen.py` runs in the target CPython, not in gdb.
- The check in `cpython/spyc_hook.c` is the only part of SPyC in the debugged CPython. It reads the interpreter's state
  and never changes it.
- Dependencies point inward: the renderer depends on `DebuggerState`, never the reverse.
