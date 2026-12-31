# Packaging

The launcher (`rc_spyc/cli.py`), the Docker image, the tests' layout, CI and releases.

## Launcher

`rc_spyc/cli.py`, argparse, stdlib only. Entry point `spyc = "rc_spyc.cli:main"`. It runs in the image, in Ubuntu's
Python 3.12.

```
spyc run [--commands FILE] [-v] SCRIPT [ARGS...]
spyc run [--commands FILE] [-v] -c CODE [ARGS...]
spyc --version
```

`spyc --version` prints `spyc X.Y.Z`, read with `importlib.metadata` only when the option is given.

| Option | Default | Meaning |
|---|---|---|
| `-c` | none | Run `CODE` instead of a script, as `python -c` does. Exclusive with `SCRIPT` |
| `--commands` | none | Run a scripted session ([stepping.md](stepping.md#scripted-sessions)) |
| `-v` | off | Log to stderr; `-vv` adds gdb's own messages |

The debug CPython and its source tree come from `SPYC_PYTHON` and `SPYC_CPYTHON_SRC`, which the image sets.

### spyc run

1. Check that `SCRIPT` exists. With `-c`, `CODE` is written in UTF-8 to `code.py` in the session's temporary directory
   (step 3) and that file is the script: line numbers and the panes refer to the lines of `CODE`, and the Python pane
   names it `<string>`. Unlike `python -c`, `sys.argv[0]` is that file's path, not `'-c'`, and a
   traceback names that path; the README says so.
2. Get the metadata file with `_cases_cache.load_cases()` ([cases.md](cases.md#generation)). The image holds it already.
3. Create the session's private temporary directory, a context manager that removes it when the session ends, and write
   the session's parameters to `session.json` there: the script, its arguments, the metadata path, the source dir, the
   commands file and the verbosity.
4. Build the gdb command:
   ```
   gdb -q -nx -iex "set auto-load off"
       -x SRC/Tools/gdb/libpython.py
       -ex "python import sys; sys.path.insert(0, PACKAGE_PARENT)"
       -ex "python import rc_spyc.gdb; rc_spyc.gdb.main(SESSION_JSON)"
       PYTHON
   ```
   `PACKAGE_PARENT` is a directory in the session's temporary directory holding only a symlink `rc_spyc` to the
   installed package, so gdb's own Python imports the same files without seeing the rest of the launcher's
   site-packages. The gdb side sets the script and its arguments with `set args`, quoted with `shlex.join`. It uses only
   the stdlib, `gdb`, `libpython.py` and, if gdb's Python has it, Pygments.
5. Run gdb beside the program's terminal, as below. With `--commands`, return gdb's exit status, otherwise 0.

A `SpycException` becomes `spyc: MESSAGE` on stderr and exit status 2, before gdb starts. A failure of the gdb side
to start the session (no permission to trace, a CPython without the check) ends gdb, and the launcher prints its
message the same way, from a file in the session's directory.

### The program's terminal

The launcher opens a pty and gives its name to the gdb side in `session.json`. gdb gets it with `set inferior-tty`, so the
program's standard streams are a terminal (S12). The launcher starts gdb on the user's own terminal, then stays and carries
the bytes until gdb exits:

- **Output:** everything that arrives from the pty is appended to the file `output` in the session's directory, which the
  Output pane shows. While the program runs, it is also written to the user's terminal at once, so a long command shows
  its output, and a question from `input()` is seen.
- **Input:** while the program runs, what the user types is sent to the pty. Otherwise the launcher does not read the
  keyboard: it belongs to gdb's prompt. The pty does not echo, because the user's terminal already does.
- **When the program runs:** the gdb side says so over a Unix socket in the session's directory, before it lets the
  process run and after it stopped. The launcher answers each message. After a stop it first reads what is left in the
  pty, so a screen never misses output that was printed before it.
- **Ctrl-C:** the launcher ignores it, and gdb, on the same terminal, stops the program.
- **Size:** the pty has the size of the user's terminal, set at the start and on `SIGWINCH`.

With `--commands` it is the same, but nothing is written live and the keyboard is never read.
Without a terminal on standard input and output, and without `--commands`, `spyc run` stops with
`SpycException('spyc run needs a terminal: use docker run -it, or --commands FILE')`.

## Docker image

`Dockerfile` at the repository root. The user builds it; nothing is published to a registry.

```bash
docker build -t spyc https://github.com/rc2215/spyc.git          # or ...spyc.git#v0.1.0 for a release
docker run -it --rm --cap-add=SYS_PTRACE -v "$PWD:/work" spyc run loop.py
```

Build steps:

1. `FROM ubuntu:24.04`, pinned by digest.
2. `apt-get install --no-install-recommends` gdb, python3-pygments, python3-venv, build-essential, pkg-config, and the
   `-dev` packages CPython's standard modules need (libffi, libssl, zlib1g, libbz2, liblzma, libsqlite3, libreadline,
   libncurses, uuid), xz-utils, ca-certificates, curl.
3. Download `Python-3.15.3.tar.xz` from python.org, check it against the SHA-256 pinned in the Dockerfile
   (`ARG CPYTHON_VERSION`, `ARG CPYTHON_SHA256`), and unpack it to `/opt/cpython-src`.
4. Prepare the source tree with `cpython/prepare.py` ([Preparing CPython](#preparing-cpython)), then, in
   `/opt/cpython-src`: `./configure --prefix=/opt/cpython CFLAGS="-O0 -g3"`, `make -j"$(nproc)"`,
   `make install`. Built in the source tree, so `abs_srcdir` is `/opt/cpython-src`.
   No `--with-pydebug`: it changes reference counting and runs the asserts, so the interpreter would not be the one
   users run. No `--enable-optimizations`, no LTO, no JIT.
5. `COPY . /opt/spyc-src`, then `python3 -m venv /opt/spyc` with Ubuntu's Python 3.12 and
   `/opt/spyc/bin/pip install /opt/spyc-src`.
6. `ENV XDG_CACHE_HOME=/opt/spyc-cache`, then generate the metadata there:
   `/opt/spyc/bin/python -m rc_spyc._prepare` (a private module that calls `_cases_cache.load_cases()` with the
   image's paths), and make `/opt/spyc-cache` readable by everyone.
7. `useradd -m -u 1000 spyc`,
   `ENV SPYC_PYTHON=/opt/cpython/bin/python3.15 SPYC_CPYTHON_SRC=/opt/cpython-src PATH=/opt/spyc/bin:$PATH`,
   `USER spyc`, `WORKDIR /work`, `ENTRYPOINT ["spyc"]`, `CMD ["--help"]`.

The image needs `--cap-add=SYS_PTRACE` to run, not to build. Task 2 checks whether it is still needed: Docker 19.03
and later allow `ptrace` in the default seccomp profile on kernels from 4.8, and tracing one's own child needs no
capability (second review, not verified, no Docker there). If it is not needed, the flag leaves the README, the
alias and the examples. A script that writes files into `/work` writes them as
uid 1000; `--user "$(id -u):$(id -g)"` makes them the host user's. The cache does not depend on the user or on
`HOME`, so it is found under any uid.

## Preparing CPython

`cpython/prepare.py SOURCE_DIR` changes a CPython source tree once, before it is configured
([decision 14](../decisions/0014-check-inside-cpython.md)). It is stdlib only, and the build runs it with the image's Python
3.12.

1. **The check.** It copies `spyc_hook.h` and `spyc_hook.c` into `Python/` and adds two `#include` lines to
   `Python/ceval.c`, right after `#include "ceval_macros.h"`. That line must occur exactly once.
2. **The line directives.** It runs CPython's own `Tools/cases_generator` again, recording which line of
   `Python/bytecodes.c` each written line starts from, and writes `Python/generated_cases.c.h` with `#line` directives. It
   also writes `Python/generated_cases_plain.c.h`, without them ([cases.md](cases.md#c-line-mapping)). A directive cannot
   stand inside a macro's arguments or after a continued line, so none is written there.

If a line it needs is missing, it stops with a message that names the file, and the image is not built. Both files of the
check are SPyC's own (MIT). No CPython text is in the repository.

## Repository layout

```
cpython/             changes the CPython source before it is built, never shipped in the package
  prepare.py  spyc_hook.h  spyc_hook.c
rc_spyc/
  __init__.py        empty: gdb's Python imports the package without its installed metadata
  cli.py             the launcher
  exceptions.py      SpycException
  _cases_gen.py      run by the target interpreter, stdlib only
  _cases_cache.py    load_cases(): finds or generates the metadata file, stdlib only
  _prepare.py        the Docker build step
  py.typed
  gdb/
    __init__.py      main(): sets up the session and the commands; imports gdb only inside main()
    commands.py  stepping.py  tracker.py  frames.py
    _x86_64.py       all that depends on the processor (decision 17), added by the first task that needs it
    cases.py  state.py  render.py  explain.py  explanations.json   never import gdb
tests/
  conftest.py
  scripts/           scripts that integration tests run: loop.py, tracker.py, ...
  corpus/            the cdive landing corpus (explanations.md)
  fixtures/          SPyC's own fixtures: a small metadata file, recorded states
  test_*.py
tools/explanations/  inventory.py, landings.py, show.py (development only, not shipped)
Dockerfile
```

## Tests

- **Unit tests** need neither gdb nor the CPython source: the launcher (with a fake `gdb` script that prints and reads on the pty),
  the renderer (with hand-built states), `Cases` (with a small metadata fixture written by hand, not copied from
  CPython), the stack effect simulation, and the explanations' schema.
- **Property-based tests** with Hypothesis cover the pure logic that decodes memory (`_PyStackRef`) and lays out
  screens, next to the tests built from the specs' examples.
- **Integration tests**, `@pytest.mark.gdb`, run in the Docker image. They cover everything that needs gdb or the
  CPython source: the specs' examples marked so, the metadata of the real build, the explanations' symbols,
  evidence and reach checks, and `spyc run --commands` end to end.
- A missing gdb or source tree makes the integration tests fail with a clear message, never skip.

## CI

`.github/workflows/`, every action pinned to a commit SHA with a version comment, `permissions: contents: read`,
a `concurrency` group that cancels older runs of the same ref, `timeout-minutes`, and `persist-credentials: false`.

| Workflow | Runs on | Jobs |
|---|---|---|
| `pre-commit.yaml` | pull requests, pushes to `main` | `pre-commit run --all-files` |
| `tests.yaml` | pull requests, pushes to `main` | `unit`: `poetry install` and `poetry run pytest --cov`, on Python 3.10 to 3.15, failing under 90% line and branch coverage; `gdb`: build the image with the build context, cached in the Actions cache, then `docker run --cap-add=SYS_PTRACE ... pytest -m gdb` |

The `gdb` job starts with the two checks below, so that a machine or build problem is not taken for a bug in SPyC.

| Check | How |
|---|---|
| Tracing is allowed | gdb runs `PYTHON -c pass` to its end |
| The check is in the build | gdb finds the function `spyc_stop` in `PYTHON` |

## Release

As in [design.md](../design.md#release): semantic versions, the `CHANGELOG.md`, and one supported CPython minor
version per SPyC major version. A release is a tag `vX.Y.Z` on `main`; users build the image from it. The README's
table maps SPyC versions to CPython versions.

## Examples

```
Example: missing file
  When: spyc run lop.py
  Then stderr is "spyc: No such file: lop.py", the exit status is 2, and gdb was not started
```

```
Example: outside the image
  Given: no SPYC_PYTHON
  When: spyc run loop.py
  Then stderr is "spyc: No debug CPython: run SPyC in its Docker image" and the exit status is 2
```

```
Example: the image
  Given: the image built from the repository
  When: docker run --rm --cap-add=SYS_PTRACE -v "$PWD:/work" spyc run --commands steps.txt tests/scripts/loop.py
  Then the exit status is 0
  And without --cap-add=SYS_PTRACE, the result is recorded in task 2: either it is the same and the flag is dropped,
  or stderr is "spyc: gdb cannot trace the program: in Docker, add --cap-add=SYS_PTRACE" and the exit status is 2
```

```
Example: the end of a session
  Given: docker run -it --rm --cap-add=SYS_PTRACE -v "$PWD:/work" spyc run tests/scripts/loop.py
  When: quit
  Then the exit status is 0, the session's directory is gone, and the terminal echoes again
```

```
Example: gdb finds the package
  Given: SPyC installed in the image's venv, which gdb's Python does not use
  When: spyc run --commands steps.txt loop.py
  Then the session runs, importing rc_spyc.gdb from the venv's site-packages
```

```
Example: code on the command line
  When: spyc run --commands steps.txt -c "total = 0
  for i in range(3):
      total += i"
  And steps.txt holds "pn" three times
  Then the Python pane is titled "Python · <string>:3" after the third pystep
```
