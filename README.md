<p align="center">
  <img src="docs/images/logo.png" alt="SPyC" width="380">
</p>

# SPyC
> More than Python, less than C.

**SPyC** lets you step through your own Python script, or a line of code, and zoom in, level by level, from the Python line to the
bytecode instruction that runs it and down to the CPython C code underneath, with a short explanation at each step.
It is a terminal learning tool for the latest CPython, on Linux, built on gdb.

It is for Python developers who are curious about what happens beneath their code.

![CPython](https://img.shields.io/badge/CPython-3.15.3-blue)
![Platform](https://img.shields.io/badge/platform-Linux%20x86__64-lightgrey)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

## Table of Contents

- [Requirements](#requirements)
- [Installation](#installation)
- [Usage Example](#usage-example)
- [Troubleshooting](#troubleshooting)
- [License](#license)

## Requirements

- Linux on x86_64, with Docker. Docker Desktop on macOS or Windows is not supported.
- A CPU and kernel that provide hardware watchpoints. Some virtual machines and emulators do not.

SPyC runs your script with CPython 3.15.3, which the image builds for you.

Limits:

- Only the main thread is followed.
- Only the script file is stepped: a module next to it runs without stops.
- The script can import the standard library and the modules next to it, not other packages.
- A line that runs thousands of instructions, such as a long comprehension, takes seconds to step over.
- Very deep recursion through C code fails earlier than in a normal Python.

## Installation

Build the image. It contains a debug build of CPython, its C sources, gdb and SPyC.
The build compiles CPython from source, so it takes a long time:

```bash
docker build -t spyc https://github.com/rc2215/spyc.git
```

Add an alias, so the image is used like a local command:

```bash
alias spyc='docker run -it --rm --cap-add=SYS_PTRACE -v "$PWD:/work" spyc'
```

`--cap-add=SYS_PTRACE` lets gdb trace the script inside the container, and the current directory is mounted as `/work`.

## Usage Example

Run a script from the current directory, with its arguments if it takes any:

```bash
spyc run myscript.py
```

Or run a line of code:

```bash
spyc run -c "print(sum([1, 2, 3]))"
```

The code runs from a temporary file: `sys.argv[0]` and tracebacks show that file's path, not `-c` or `<string>`.

The terminal splits in two. SPyC stops at the first line and waits at the `(spyc)` prompt in its own pane. The script
prints and reads `input()` in the other one: press `Ctrl-b` and an arrow key to move between them.

Zoom in and out with these commands. An empty line repeats the last one.

| Command | Alias | What it does |
|---|---|---|
| `pystep` | `pn` | Run to the next line of the script |
| `pynext` | `po` | Run to the next line of the current function, stepping over calls |
| `pyfinish` | `pf` | Run until the current function returns |
| `opstep` | `on` | Show the instructions of the line, then run them one at a time |
| `cstep` | `cn` | Run to the next line of C, inside or below the current instruction |
| `cdive` | `cdv` | Run to the next C function the current instruction calls. Repeat to walk through them |
| `pyreturn` | `cr` | Finish the C functions and return to the instruction's own C code |

When the script ends, the screen shows its exit status. Type `quit` or press Ctrl-D to leave.

Each level shows its own panes. C code appears only when you ask for it, with `cstep` or `cdive`:

| Pane | What it shows | When |
|---|---|---|
| Python | The script around the current line, and the local variables | Always |
| Bytecode | The instructions of the current line, the current one marked, with its specialization | From `opstep` |
| Value stack | The interpreter's value stack, each value named as the instruction names it | From `opstep` |
| C | The C line that runs now, in the instruction's own code or in a C function below it | After `cstep` or `cdive` |
| Call stack | The current C function and the Python frames | Always |

## Troubleshooting

| Problem | What to do |
|---|---|
| `Hardware watchpoints are not available on this machine` | The CPU's debug registers are not exposed, as in some virtual machines and emulators. Run on a machine or VM that exposes them |
| `gdb cannot trace the program: in Docker, add --cap-add=SYS_PTRACE` | Run the image with `--cap-add=SYS_PTRACE`, as the alias does |
| The first screen is the exit screen | The script did not start, for example because of a syntax error. The script's pane shows the error |
| A command runs for a long time | The script may be waiting for input in its own pane. Otherwise press Ctrl-C in SPyC's pane: the command stops and the screen shows where the script is |
| Files the script writes belong to another user | They are written as uid 1000. Add `--user "$(id -u):$(id -g)"` to the alias |

## License

SPyC is released under the [MIT License](LICENSE).
