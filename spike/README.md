# SPyC prototype

A working experiment, not the product. It shows a running Python script at three depths: the Python line, the
bytecode instructions of that line with the values they work on, and the CPython C code that does the work.

![From the Python line os.getcwd() to its bytecode, its C functions and the system call](demo/demo.gif)

The product is written from the specs and the findings, not from this directory. Nothing outside `spike/` may import it.

## Install

You need Docker on x86-64 Linux. The build compiles CPython 3.15.3, which takes a few minutes. The image is about 460 MB.

```bash
git clone -b claude/spike-mvp REPOSITORY_URL spyc     # the address under the Code button on GitHub
spyc/spike/install.sh
```

In a clone that you already have, run `git switch claude/spike-mvp && git pull`, then `spike/install.sh`. If you set the
`spyc` alias that this README used to give, run `unalias spyc` too, or open a new terminal.

This installs a `spyc` command in `~/.local/bin`, without sudo, and builds the image. If you cannot write there, give
another directory: `spike/install.sh DIRECTORY`. Run it on the machine itself and not inside a container, because Docker
has to see the same files as your terminal. Then, from any directory:

```bash
spyc ~/project/my_script.py its arguments
```

The build trusts the certificates that your machine trusts, so on a network that replaces the certificates of sites, add
the network's certificate to the machine first. To update, run `git pull` and `install.sh` again: it builds a new image
only if something in it has changed, and removes the old one.

`spyc --uninstall` removes the command and the image. Docker also keeps about 450 MB of build cache.
`docker builder prune` frees it, along with the unused build cache of your other projects.

Without Docker, install the packages of the build stage in the [Dockerfile](Dockerfile), `gdb` and `python3-pygments`,
then:

```bash
spyc/spike/build.sh ~/spyc-home
SPYC_HOME=~/spyc-home spyc/spike/spyc my_script.py
```

## Try this first

`spyc --demo` runs the session in the picture above. Under each screen it says what you see and what to type next. You
can also type anything else, and `pr` starts over.

The script is `examples/getcwd.py`, which calls `os.getcwd()`, a function that is written in C. These are the steps:

| Type | What you see |
|---|---|
| `pn` | Line 3, `path = os.getcwd()` |
| `on` | The instructions of the line. The first is `LOAD_NAME`, which finds the module `os` |
| `cn` | The C code of `LOAD_NAME` itself, with `name = 'os'` |
| Enter | The next C line. `v_o` is the module that was found |
| `on`, then Enter twice | The next instructions. At `CALL`, SPyC says which C function it is about to run and where it is |
| `cdv` | `os_getcwd_impl`, the C function behind `os.getcwd` |
| Enter | `posix_getcwd`, which it calls |
| Enter | The line where CPython calls the C library: `cwd = getcwd(buf, buflen);` |
| Enter | The system call that the C library makes |
| `pn` | Back in Python, on the next line |
| `pc` | The script runs to its end, and you see what it printed |

`examples/exists.py` is the other case: `os.path.exists` is written in Python. `cdv` at its `CALL` enters it, and from
there you can go on to the C of `os.stat`. `cdv` at that `CALL` goes straight to `os_stat_impl`. To see first how CPython
turns the path into what Linux needs, type `cdv all`, and `cdv skip` when you have seen enough.

## Commands

| Level | Command | What it does |
|---|---|---|
| Python | `pn` | Run to the next line, into functions too |
| | `po` | Run to the next line of this function |
| | `pf` | Run until this function returns |
| | `pb N`, `pb FILE:N` | Stop at a line, in any file and in any thread. `pb` alone lists the breakpoints |
| | `pd N`, `pd FILE:N` | Remove a breakpoint |
| | `pc` | Run to the next breakpoint, or to the end |
| | `pr` | Run the script again from the start |
| Bytecode | `on` | Run to the next bytecode instruction |
| C | `cdv` | Go into the next C function that this instruction calls, or into a Python function of a library. At a `CALL` it goes straight to the function that does the work |
| | `cdv all` | The same, but stop in the functions that prepare the arguments of a `CALL` too |
| | `cdv skip` | From a function that prepares the arguments, go on to the function that does the work |
| | `cn` | Run to the next C line, without going into calls |
| | `cr` | Finish the C functions, back to the instruction's own C code |
| Other | `vars` | Print all the variables, when the screen has room only for some |
| | `link` | Print the address on GitHub of the function that you are in: C code, or a function of Python's library |
| | `output`, `view`, `help`, `q` | Everything the script printed, redraw, help, quit |

Enter repeats the last command. After `cdv skip` it goes on as `cdv`. Ctrl-C stops a script that runs too long, and then
`signal SIGINT` gives the Ctrl-C to the script itself. Everything else you type is a gdb command.

When nothing catches an exception, SPyC stops at the line that raised it, with its variables. When C code crashes, it
stops at the C line that crashed.

`spyc --commands FILE SCRIPT` runs the commands in FILE and prints every screen, without a terminal. It exits with the
status of the script, or with 1 if a command failed or an error stopped the script.

## Limits

- The script sees the files under the current directory and under its own directory. The rest of your files are not in
  the container, and neither are your environment variables and programs such as `git`.
- `localhost` is your machine, but with Docker Desktop it can be Docker's own virtual machine.
- Python files under the script's directory are yours: SPyC stops in them. Installed packages run without stops, until
  you enter one of their functions with `cdv`.
- Steps follow one thread: the main one, or the last one that stopped at a breakpoint. The processes that the script
  starts run without stops.
- `python -m` and `python -c` are not supported.
- The script prints to a file, so `sys.stdout.isatty()` is False. `input()` works.
- CPython is built without optimization, so do not measure speed with it.
- C variables that have no value yet, or no longer have one, can show whatever was in memory.
- The one-line explanations are samples, and cover the common instructions only.
- Third-party packages have to be importable by this CPython 3.15: the image has none. `tkinter` is missing too.

## What is here

| Path | What it is |
|---|---|
| `cpython/` | What SPyC adds to CPython before building it: a check at each instruction, and line numbers of `bytecodes.c` |
| `install.sh`, `spyc-host` | The installer, and the `spyc` command that it installs, which runs the image |
| `spyc`, `spyc_inside/` | The launcher inside the image, and the part that runs inside gdb |
| `demo/` | The guide of `spyc --demo`, and `record.py`, which makes the GIF again from a real run of it |
| `experiments/` | The alternatives that were measured. See [its README](experiments/README.md) |
