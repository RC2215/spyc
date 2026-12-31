# Cases

`rc_spyc/gdb/cases.py` loads the bytecode metadata of the CPython build inside gdb. `rc_spyc/_cases_gen.py`
generates it, run by the target interpreter, and `rc_spyc/_cases_cache.py` (stdlib only, used by the launcher and
the Docker build) finds or makes the cached file. Nothing outside `rc_spyc/gdb/` imports from it.
The metadata says what each opcode is called, which micro-ops it is made of, what each micro-op takes from the
value stack and gives back, and where each micro-op is in `Python/bytecodes.c`.

Rests on spikes S4b and S10 (see [README](README.md#spikes)).

## Why generate it

- gdb's Python is not the debugged CPython: its `dis` and `opcode` modules describe another version. Opcode names,
  numbers and the `dis` argument tables must come from the target interpreter.
- *(3.15)* The interpreter is generated: `Tools/cases_generator` reads the instruction definitions in
  `Python/bytecodes.c` and writes `Python/generated_cases.c.h`. The learner should read the definitions, which are
  shorter and carry the micro-op names. Only the generator's own analyzer knows which instruction they make up.
- The metadata is derived from CPython's source (PSF license), so SPyC never ships it: it is generated on the
  user's machine, from the source tree of the build (see [Licensing](../design.md#licensing)).

## Generation

`rc_spyc/_cases_gen.py` is a standalone script, run by the launcher with the **target** interpreter:

```
<target python> -I <path of rc_spyc/_cases_gen.py> <source dir> <output file>
```

- It imports `analyzer` from `<source dir>/Tools/cases_generator` and calls `analyzer.analyze_files([bytecodes.c])`.
  *(3.15)* `analyze_files(filenames: list[str]) -> Analysis`.
- It takes the `dis` tables from the interpreter running it, which is the target.
- It uses only the stdlib, so it runs in any target CPython. It is not imported by the package.
- Measured: 2.9 s on CPython 3.15.3; the output is about 300 KB of JSON.

The source dir is the target's `sysconfig.get_config_var('abs_srcdir')`. In the Docker image it is the kept
source tree. If it has no `Python/bytecodes.c`, the launcher stops with
`SpycException(f'CPython source not found in {source_dir}')`.

### Cache

The output goes to `$XDG_CACHE_HOME/spyc/cases-<hash>.json` (default `~/.cache/spyc/`), where `<hash>` is the first
16 hex digits of the SHA-256 of `bytecodes.c`, then `generated_cases.c.h`, then `_cases_gen.py` itself, so a new
SPyC release with a changed generator never reads an old file. The launcher generates it when the
file is missing, then passes its path to gdb. A rebuilt CPython with changed cases gets a new file; nothing goes stale.
The file is written to a temporary name and renamed, so an interrupted run leaves no broken cache.

## Metadata file

One JSON object, UTF-8:

| Key | Type | Content |
|---|---|---|
| `version` | int | Schema version, `1` |
| `source_hash` | str | The full SHA-256 above |
| `python` | str | The target's version, e.g. `"3.15.3"` |
| `opcodes` | `{str: str}` | Opcode number (as a string) to name: every real opcode, including specialized and instrumented ones. *(3.15)* The analyzer's `opmap` also holds 11 pseudo-ops (256 to 266, such as `SETUP_FINALLY` and `JUMP`), which never appear in bytecode; they are left out |
| `instructions` | `{str: Instruction}` | By instruction name |
| `uops` | `{str: Uop}` | By micro-op name |
| `labels` | `{str: {"lines": [int, int]}}` | The shared error and unwinding code (`error`, `exception_unwind`, ...) |
| `dis` | object | `hasname`, `hasconst`, `haslocal`, `hasfree`, `hasjump` (lists of opcodes), `cmp_op` (list of str), `nb_ops` (list of `[name, symbol]`) |

An `Instruction`:

| Key | Type | Content |
|---|---|---|
| `opcode` | int | Its number |
| `size` | int | Code units, the instruction itself plus its inline cache entries |
| `family` | str or null | The generic instruction it specializes, e.g. `"BINARY_OP"` for `BINARY_OP_ADD_INT` |
| `parts` | list of str | Its micro-ops in order, cache skips left out |
| `line` | int | Its definition line in `bytecodes.c` (`inst(...)` or `macro(...) =`) |

A `Uop`:

| Key | Type | Content |
|---|---|---|
| `inputs`, `outputs` | list of `[name, size]` | The stack effect, bottom first; `size` is `""` for one value, else a C expression in `oparg` |
| `lines` | `[int, int]` or null | First and last line of its definition in `bytecodes.c`, from the `op(...)` header to the closing brace; null for a micro-op the generator made with no definition of its own |

*(3.15)* The size expressions that occur are `0`, `1`, `2`, `oparg`, `oparg-1`, `oparg - 1`, `oparg-2`, `oparg*2`,
`oparg&1`, `oparg & 1`, `oparg >> 8` and `oparg & 0xFF`. `cases.py` evaluates them with `ast` over a whitelist of
nodes (`Constant`, `Name` `oparg`, `BinOp` with `+ - * & >>`). Anything else raises
`SpycException(f'Unsupported stack size {size!r} in {uop}')` when the file is loaded, not later.

## Stack effect of an instruction

The value stack pane names values by the stack effect of the whole instruction. `cases.py` computes it by
simulating the parts in order on a list of names:

1. Each part pops its inputs from the top. A pop from an empty list adds an input of the instruction, below the
   ones found so far.
2. Each part pushes its outputs.
3. What is left on the list is the instruction's outputs.

An input's name is the name the consuming part gives it, unless that name is `unused`; then the nearest earlier part
that named it. For `BINARY_OP_ADD_INT`, `_GUARD_TOS_INT` calls the top `value` and `_BINARY_OP_ADD_INT` calls it
`right` and consumes it, so it is `right`.

Validated in S4b: the net effect equals the target's `dis.stack_effect()` for every generic instruction with opargs
0, 1, 2, 3 and 257: 450 cases, no mismatch.

For specialized instructions the simulation is not enough: thirteen that push a frame end in `_PUSH_FRAME` and have
no outputs. `stack_effect()` therefore returns the family head's effect when the counts differ
([frames.md](frames.md#labels)).

## C line mapping

The CPython that SPyC builds is compiled from a `generated_cases.c.h` with `#line` directives
([packaging.md](packaging.md#preparing-cpython)), so gdb itself reports the line of `Python/bytecodes.c`:

- A line that comes from `bytecodes.c` is reported as that line of that file.
- A line that the generator added (cache skips, `INSTRUCTION_STATS`, stack-pointer bookkeeping, `DISPATCH()`,
  declarations of the stack variables) is **scaffolding**. It is reported as a line of
  `Python/generated_cases_plain.c.h`, a copy of the generated file without the directives. *(3.15)* The copy is
  identical to the `generated_cases.c.h` of the release.

`part_at()` gives the micro-op of a `bytecodes.c` line: the part of the current instruction whose `lines` hold it. One
micro-op can serve many instructions, so the current instruction is needed.

### Compiled-out lines

A line of `bytecodes.c` is **compiled out**, drawn dim, when the build's line table has no entry for it: it runs no code.
*(3.15)* These are the DSL lines the generator reads and drops (`DEAD(...)`, `INPUTS_DEAD()`, `SYNC_SP()`), the
`#ifdef Py_GIL_DISABLED` blocks, and the `assert` and statistics lines, which expand to nothing in this build. Checked in
S10: no line of these kinds has an entry. The `skip` and `skip-dsl` entries ([explanations.md](explanations.md#form))
explain them.

The line table belongs to the build, so `rc_spyc/gdb/frames.py` reads the lines that have an entry, once per session, from
`gdb.Symtab.linetable()`, and passes them to `Cases.compiled_out()`, which never imports `gdb`.

### The tail-calling interpreter

*(3.15)* With `--with-tail-call-interp` (clang only) each instruction is its own C function and `TARGET` means
something else. The Docker image builds with gcc and computed gotos, which is the layout the map expects.

## Interface

```python
class Cases:
    """
    The bytecode metadata of one CPython build.

    :param path: The metadata file written by ``_cases_gen.py``.
    """

    def opname(self, opcode: int) -> str: ...
    def instruction(self, name: str) -> InstructionInfo: ...
    def stack_effect(self, name: str, oparg: int) -> StackEffect: ...
    def part_at(self, instruction: str, line: int) -> str | None: ...
    def uop_source(self, uop: str) -> tuple[int, int] | None: ...
    def compiled_out(self, executable: frozenset[int]) -> frozenset[int]: ...
```

```python
# rc_spyc/_cases_cache.py, stdlib only
def load_cases(python: Path, source_dir: Path, cache_dir: Path | None = None) -> Path:
    """
    Return the path of the build's metadata file, generating it unless it is already cached.
    Note: Runs in the launcher's interpreter, and runs ``_cases_gen.py`` with the target interpreter ``python``.

    :param python: The debug CPython.
    :param source_dir: Root of its source tree.
    :param cache_dir: Root of the cache. Defaults to ``$XDG_CACHE_HOME/spyc``.
    :return: The path of the metadata file.
    """
```

- `uop_source()` returns the micro-op's `lines`, header included, or `None` when it has none.
- `part_at()` returns the instruction's micro-op whose definition holds the `bytecodes.c` line, or `None`.
- `compiled_out()` takes the `bytecodes.c` lines that have a line-table entry and returns those that are compiled out
  ([Compiled-out lines](#compiled-out-lines)).

`cases.py` never imports `gdb`, so it is unit-tested without it: every error raises `SpycException`, and
`commands.py` turns one met during a gdb command into `gdb.GdbError`.

`InstructionInfo` and `StackEffect` (inputs and outputs, each a tuple of names) are frozen dataclasses in `cases.py`.

## Errors

| When | Raises |
|---|---|
| No `bytecodes.c` under the source dir | `SpycException(f'CPython source not found in {source_dir}')` |
| The generator fails (analyzer API changed) | `SpycException(f'Cannot generate the bytecode metadata: {error}')`, with the script's stderr at `-v` |
| `version` is not 1, or `source_hash` does not match the source dir | `SpycException(f'Stale bytecode metadata in {path}')` |
| An unknown opcode in the code being run | `SpycException(f'Unknown opcode {opcode}')` |

## Examples

```
Example: specialized instruction
  Given: the metadata of 3.15.3
  Then instruction('BINARY_OP_ADD_INT') has opcode 130, size 6, family 'BINARY_OP' and parts
    _GUARD_TOS_INT, _GUARD_NOS_INT, _BINARY_OP_ADD_INT, _POP_TOP_INT, _POP_TOP_INT
  And uop_source('_GUARD_TOS_INT') is (640, 643)
```

```
Example: stack effect
  Then stack_effect('BINARY_OP_ADD_INT', 13) is inputs (left, right), outputs (res)
  And stack_effect('CALL', 1) has 3 inputs and 1 output
  And stack_effect('FOR_ITER_RANGE', 5) is inputs (iter, null_or_index), outputs (iter, null_or_index, next)
```

```
Example: C line mapping
  Given: the metadata of 3.15.3
  Then part_at('BINARY_OP_ADD_INT', 641) is _GUARD_TOS_INT
  And part_at('BINARY_OP_ADD_INT', 673) is _BINARY_OP_ADD_INT
  And part_at('BINARY_OP_ADD_INT', 1) is None
```

```
Example: every generic stack effect agrees with dis
  For each instruction without a family, not instrumented, and each oparg in 0, 1, 2, 3, 257
  that the target's dis.stack_effect() accepts:
    len(outputs) - len(inputs) == dis.stack_effect(opcode, oparg, jump=False)
```

```
Example: cache
  Given: an empty cache dir
  When: load_cases() runs twice
  Then the generator runs once and both calls return the same path
```

```
Example: compiled-out lines
  Given: the 3.15.3 metadata and the bytecodes.c lines with a line-table entry in the Docker image's build
  Then compiled_out() holds every DSL line (DEAD, INPUTS_DEAD, SYNC_SP), every line inside a Py_GIL_DISABLED block,
  and every assert( line of bytecodes.c
  And it holds no line of _BINARY_OP_ADD_INT that calls _PyCompactLong_Add
```
