# SPyC prototype

A working experiment, not the product. It shows a running Python script at three depths: the Python line, the
bytecode instructions of that line with the values they work on, and the CPython C code that does the work.

The product is written from the specs and the findings, not from this directory. Nothing outside `spike/` may import it.

## Install

You need Docker on x86-64 Linux. The build compiles CPython 3.15.3, which takes a few minutes. The image is about 460 MB.

```bash
git switch claude/spike-mvp        # in a clone of this repository
docker build -t spyc spike
alias spyc='docker run -it --rm -u "$(id -u):$(id -g)" -v "$PWD:/work" spyc'
```

Docker also keeps about 450 MB of build cache. `docker builder prune` frees it, along with the unused build cache of
your other projects.

Then, in the directory of any script of yours:

```bash
spyc my_script.py its arguments
```

Without Docker, install the packages of the build stage in the [Dockerfile](Dockerfile), `gdb` and `python3-pygments`,
then:

```bash
spyc/spike/build.sh ~/spyc-home
SPYC_HOME=~/spyc-home spyc/spike/spyc my_script.py
```

## Try this first

`examples/getcwd.py` calls `os.getcwd()`, a function that is written in C. From the `spyc/spike/examples` directory
run `spyc getcwd.py` and type:

| Type | What you see |
|---|---|
| `pn` | Line 3, `path = os.getcwd()` |
| `on`, then Enter three times | The instructions of the line. At `CALL`, SPyC says which C function it is about to run and where it is |
| `cdv` | `os_getcwd_impl`, the C function behind `os.getcwd` |
| Enter | `posix_getcwd`, which it calls |
| Enter | The line where CPython calls the C library: `cwd = getcwd(buf, buflen);` |
| Enter | The system call that the C library makes |
| `pn` | Back in Python, on the next line |

`examples/exists.py` is the other case: `os.path.exists` is written in Python. `cdv` at its `CALL` enters it, and from
there you can go on to the C of `os.stat`.

## Commands

| Level | Command | What it does |
|---|---|---|
| Python | `pn` | Run to the next line, into functions too |
| | `po` | Run to the next line of this function |
| | `pf` | Run until this function returns |
| | `pb N`, `pb FILE:N` | Stop at a line |
| | `pc` | Run to the next breakpoint, or to the end |
| Bytecode | `on` | Run to the next bytecode instruction |
| C | `cdv` | Go into the next C function that this instruction calls, or into a Python function of a library |
| | `cn` | Run to the next C line, without going into calls |
| | `cr` | Finish the C functions, back to the instruction's own C code |
| Other | `again`, `output`, `view`, `help spyc`, `q` | Restart, everything the script printed, redraw, help, quit |

Enter repeats the last command. Ctrl-C stops a script that runs too long. Everything else you type is a gdb command.

`spyc --commands FILE SCRIPT` runs the commands in FILE and prints every screen, without a terminal.

## Limits

- Python files under the script's directory are yours: SPyC stops in them. Installed packages run without stops, until
  you enter one of their functions with `cdv`.
- Only the main thread is followed. `python -m` and `python -c` are not supported.
- The script prints to a file, so `sys.stdout.isatty()` is False. `input()` works.
- CPython is built without optimization, so do not measure speed with it.
- C variables that have no value yet show whatever was in memory.
- The one-line explanations are samples, and cover the common instructions only.
- Third-party packages have to be importable by this CPython 3.15: the image has none.

## What is here

| Path | What it is |
|---|---|
| `cpython/` | What SPyC adds to CPython before building it: a check at each instruction, and line numbers of `bytecodes.c` |
| `spyc`, `spyc_inside/` | The launcher, and the part that runs inside gdb |
| `experiments/` | The alternatives that were measured. See [its README](experiments/README.md) |
