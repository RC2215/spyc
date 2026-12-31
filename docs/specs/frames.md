# Frames

`rc_spyc/gdb/frames.py`. Turns the addresses the [tracker](tracker.md) reports into what the screen shows:
the Python location, the instructions of the current line, the value stack, the locals and the call stack.
It only reads memory: it never calls into the debugged interpreter, except `_Py_GetBaseCodeUnit` (below).

Rests on spikes S3, S10 and S11 (see [README](README.md#spikes)).

## Reading a frame

*(3.15)* From a `_PyInterpreterFrame *frame`:

| Value | How |
|---|---|
| Code object | `frame->f_executable.bits & ~3`, checked to be a `PyCodeObject` |
| Current instruction | `frame->instr_ptr`, a `_Py_CODEUNIT *` |
| Offset, in code units | `(instr_ptr - code->co_code_adaptive) / sizeof(_Py_CODEUNIT)` |
| Opcode and oparg | `instr_ptr->op.code`, `instr_ptr->op.arg` |
| Stack base | `&frame->localsplus[code->co_nlocalsplus]` |
| Stack top | at an instruction start, `Stop.stack_pointer`, which the check reports; at any other stop, `frame->stackpointer` |
| Previous frame | `frame->previous` |

The eval loop's own C locals are never read, because away from an instruction start they can be stale: right after a frame
push, the eval loop's `frame` local is still the caller and `stack_pointer` is the caller's, and at `ceval.c:1336`
`stack_pointer` is not assigned yet. Measured in the second review: depths of -17, -745304 and 16812668 from the C
local at such stops, and the right depth every time from `frame->stackpointer`, which the push code stores.

### Line numbers

The code's location table (`co_linetable`) is decoded with `libpython.py`'s `parse_location_table()`, once per code
object, into a list of `(start, end, line)` ranges in code units. The ranges are cached by the code object's address
for the session.

- An offset with no line (*(3.15)* an exception handler's entry, such as `PUSH_EXC_INFO`) takes the line of the
  `except` clause it belongs to: the line of the next instruction that has one. When none follows (the cleanup
  `COPY`, `POP_EXCEPT`, `RERAISE` at the end of a code object), it keeps the frame's last shown line.
  `PyLocation.handler` is set in both cases.
- `RESUME` at offset 0 has the `def` line in a function, and line 0 in module code. Line 0 is never shown: the
  Python pane takes the first line of the script instead. `pystep` never stops on `RESUME`
  (see [stepping.md](stepping.md)).

## Instructions of a line

The Bytecode pane lists every instruction whose offset falls in the current line's ranges.

- The raw bytes of `co_code_adaptive` are read once per code object and line, so specialized opcodes appear as they
  are now.
- Inline cache entries are skipped: each opcode's cache size comes from the cases metadata
  ([cases.md](cases.md#metadata-file)).
- `EXTENDED_ARG` is folded into the next instruction's oparg, as `dis` does.
- *(3.15)* An instrumented opcode (when the script itself uses `sys.monitoring` or `sys.settrace`) is shown with the opcode it stands for,
  from a gdb call to `_Py_GetBaseCodeUnit(code, offset)`, an exported function. It is the only call into the
  interpreter.
- A specialized opcode carries its base: `BINARY_OP_ADD_INT` shows "specialized from `BINARY_OP`", using the family
  table of the metadata.

### Arguments

The argument column follows `dis`. The metadata records the target CPython's own `dis` tables (`hasname`,
`hasconst`, `haslocal`, `hasjump`, `hasfree`, `cmp_op`, `_nb_ops`), never gdb's Python's. *(3.15)* None of the 91
specialized opcodes is in these tables, so every kind is looked up by the family head: `LOAD_ATTR_SLOT` takes its
argument as `LOAD_ATTR` does.

| Kind | Shown as | Example |
|---|---|---|
| Name (`LOAD_NAME`, `STORE_NAME`, `LOAD_ATTR` with `oparg >> 1`, `LOAD_GLOBAL` with `oparg >> 1`) | the name from `co_names` | `LOAD_NAME total` |
| Local (`LOAD_FAST*`, `STORE_FAST*`; super-instructions show both) | the name from `co_localsplusnames` | `LOAD_FAST_BORROW_LOAD_FAST_BORROW a, b` |
| Constant | a short repr from `co_consts` | `LOAD_CONST 'b'` |
| `LOAD_SMALL_INT` | the oparg | `LOAD_SMALL_INT 3` |
| `BINARY_OP` family | the operator symbol from `_nb_ops` | `BINARY_OP_ADD_INT +=` |
| `COMPARE_OP` family | the operator from `cmp_op[oparg >> 5]` | `COMPARE_OP <` |
| Jump | the target as "to OPNAME", with the target's current name, or "to line N" | `JUMP_BACKWARD_NO_JIT to FOR_ITER_RANGE` |
| Anything else | the oparg | `CALL 1` |

## The called function

At a `CALL`, `CALL_KW` or `CALL_FUNCTION_EX`, the callable is on the value stack before the call runs
([stepping.md](stepping.md#call-instructions)). `callee()` describes it, and the Bytecode pane shows it under the
instructions:

| Callable | Language | Name and place |
|---|---|---|
| `builtin_function_or_method`, `method_descriptor` | C | The function `cdive` would land on, with its file and line from the debug information |
| `function` | Python | `co_qualname`, `co_filename` and `co_firstlineno` of its code |
| `method` | as its `im_func` | |
| `type` | C, or Python when its `__init__` or `__new__` is | The class, and the function `cdive` would land on |
| anything else | not known | Its type, and no place |

S11: in 20 sample calls from `os`, `os.path`, the builtins, `math` and `time`, the name and the language were right in all.

### Library files

*(3.15)* A module that is frozen into the interpreter, such as `os` or `genericpath`, has `<frozen NAME>` as its
`co_filename`. Its source is `Lib/NAME.py`, or `Lib/NAME/__init__.py`, in the source tree.

## Value stack

Values from the top of the stack down to the stack base, read as `_PyStackRef`.

*(3.15, default build, no `Py_STACKREF_DEBUG`)* Decoding of `bits`:

| Bits | Meaning | Shown as |
|---|---|---|
| `bits & 3 == 3` | Tagged int, an `int` the interpreter keeps in the bits themselves, value `bits >> 2` (arithmetic shift); used for internal values, such as the index that `FOR_ITER` keeps in `null_or_index` for a list or tuple | `int 2` |
| `bits & ~3 == 0` | NULL: `PyStackRef_NULL_BITS` is `Py_TAG_REFCNT`, 1 (`pycore_stackref.h:467`). `PyStackRef_ERROR` (2) never stays on the stack | `NULL` |
| otherwise | Object at `bits & ~3`; `bits & 1` means the stack does not own a counted reference | type and repr, then "immortal" or "borrowed" |

*(3.15)* References to immortal objects always carry the tag bit (`pycore_stackref.h`: "References to immortal
objects always have their tag bit set"), even a new reference that `LOAD_NAME` just made. So a tagged value whose
object is immortal (`(int32_t)ob_refcnt < 0`, `_Py_IsImmortal` in `Include/refcount.h`) is shown as **immortal**:
`None`, `True`, the small-int cache from -5 to 1024. Only the other tagged values are **borrowed**. S3's
`int 2 (borrowed)` was in fact an immortal small int.

The order of the tests matters: the tagged-int test comes first, because a tagged int also has bit 0 set.

Verified in S3 at `BINARY_OP_ADD_INT` in `total += i` with `i = 2`:
`[int 2, int 1, NULL, range_iterator]`, top first, both ints tagged. Both are immortal small ints, so both are shown
as `immortal`.

### Labels

Labels come from the stack effects in the metadata ([cases.md](cases.md#stack-effect-of-an-instruction)), which
depend on `oparg`, so `Instruction` carries it.

For a specialized instruction, the stack effect is the family head's whenever the counts differ: a specialization
replaces its head in place and deoptimizes back to it, so its visible effect is the head's. *(3.15)* Thirteen
specializations that push a frame end in `_PUSH_FRAME (new_frame -- )` and so have no outputs of their own:
`CALL_PY_EXACT_ARGS`, `CALL_PY_GENERAL`, `CALL_BOUND_METHOD_EXACT_ARGS`, `CALL_BOUND_METHOD_GENERAL`,
`CALL_ALLOC_AND_ENTER_INIT`, `CALL_KW_PY`, `CALL_KW_BOUND_METHOD`, `CALL_EX_PY`, `BINARY_OP_SUBSCR_GETITEM`,
`LOAD_ATTR_PROPERTY`, `LOAD_ATTR_GETATTRIBUTE_OVERRIDDEN`, and `FOR_ITER_GEN` and `SEND_GEN`, which lack `next` and
`retval`. With the head's effect (`CALL (callable, self_or_null, args -- res)`), the callee's return value is labeled
`res` and marked new when the caller resumes. A specialization's own names are used only where its counts match the
head's (`BINARY_OP_ADD_INT (left, right -- res)`).

The session keeps, for each frame it has stopped in, a list of labels parallel to that frame's stack, bottom first.
At each instruction stop in frame `F`, where `P` is the previous instruction that ran **in `F`**:

1. Pop `len(P.inputs)` labels and push `P`'s output names.
2. If the list's length is not the stack's depth (the first stop in a frame, a resync, an exception), it is reset:
   values with no known label show none.
3. The current instruction `I`'s inputs are the top `len(I.inputs)` values. They show `I`'s input names, last input on
   top. Each is **consumed**, unless an output of `I` at the same depth has the same name: then it is **kept**, and
   neither marked consumed nor new (`iter` and `null_or_index` in `FOR_ITER_RANGE (iter, null_or_index -- iter,
   null_or_index, next)`).
4. The values `P` pushed and did not keep are marked **new**.
5. Other values show their stored label.

At the `c` level the generated code moves `stack_pointer` in the middle of an instruction and keeps operands in C
locals (`_BINARY_OP_ADD_INT` reads `left` and `right` into locals; `STORE_NAME` pops before closing `v`).
The Value stack pane therefore shows the stack **as it was at the start of the current instruction**, read at that
stop and kept by the session, under the title `Value stack (at the start of BINARY_OP_ADD_INT)`.

### Reprs

Reprs are built from memory with `libpython.py` (`proxyval`), never by calling `__repr__` in the process:

- `int`, `float`, `bool`, `None`, `str`, `bytes`: the value, cut to 40 characters with `...`.
- `list`, `tuple`, `dict`, `set`: the first 5 items, then `...` and the length.
- Any other object: its type name and a short address, `<V at 0x7f..c0>`.

## Locals

The Python pane shows the current frame's locals in one line, with `libpython.py`'s `iter_locals()` and the same
repr rules: `locals: total = 1, i = 2`. At module level, the module's globals that the script assigned are shown
instead: names from the module code's `co_names` that exist in the globals dict, leaving out modules, functions and
classes, which would crowd the line.

## Call stack

Newest first: the current C function, then the Python frames.

- **The C entry** is gdb's newest C frame that is not SPyC's check and whose source is not under `Include/` (inline
  helpers). In the eval loop it is `_PyEval_EvalFrameDefault` with its line in `bytecodes.c`, or on scaffolding in
  `generated_cases.c.h`, the name shown for the plain copy; below it, the function `cdive` or `cstep` is in. The C
  frames below it are not listed.
- **The Python entries** come from the `tstate->current_frame` chain, following `previous` and passing over entry frames
  (`owner == FRAME_OWNED_BY_INTERPRETER`), never from an eval loop's `frame` local, which is stale right after a frame
  push. Library frames between two frames of the script are listed.
- Everything below the outermost frame of the script (the interpreter's startup, `runpy`, `main`) is cut.
- Each entry is `py` or `c`, with file name, line and function.

## Interface

```python
class FrameReader:
    """
    A reader of the debugged interpreter's frames.

    :param cases: The bytecode metadata of the build.
    :param script: Absolute path of the script.
    """

    def location(self, frame: int) -> PyLocation: ...
    def instructions(self, frame: int) -> tuple[Instruction, ...]: ...
    def value_stack(self, frame: int) -> tuple[StackValue, ...]: ...   # decoded, not yet labeled
    def local_values(self, frame: int) -> tuple[tuple[str, str], ...]: ...
    def call_stack(self) -> tuple[StackEntry, ...]: ...
    def callee(self, stop: Stop) -> Callee | None: ...
```

```python
class StackLabels:
    """
    The labels of each frame's value stack, kept across stops as described in Labels.

    :param cases: The bytecode metadata of the build.
    """

    def at_stop(
        self, frame: int, previous: Instruction | None, current: Instruction, values: tuple[StackValue, ...]
    ) -> tuple[StackValue, ...]: ...
    def forget(self, frame: int) -> None: ...
```

`at_stop()` returns new `StackValue`s with labels and marks; it does not change its input. `forget()` is called when
a frame returns. The returned types are defined in [state-and-render.md](state-and-render.md#debuggerstate).

## Errors

A frame that cannot be read (freed, or not a code frame) raises `SpycException(f'Cannot read frame at {frame:#x}')`.
The stepping command catches it, calls `Tracker.resync()`, and tries once more.

## Examples

```
Example: value stack at an add
  Given: tests/scripts/loop.py (total = 0 / for i in range(3): / total += i / print(total)), third iteration
  When: opstep reaches BINARY_OP_ADD_INT
  Then value_stack() is, top first:
    right int 2 immortal consumed, left int 1 immortal consumed, null_or_index NULL, iter range_iterator
```

```
Example: new values
  Given: the state above
  When: opstep reaches STORE_NAME total
  Then the top value is res int 3, marked new
```

```
Example: instructions of a line
  Given: tests/scripts/loop.py, line 3, third iteration
  Then instructions() is
    LOAD_NAME total, LOAD_NAME i, BINARY_OP_ADD_INT +=, STORE_NAME total, JUMP_BACKWARD_NO_JIT to FOR_ITER_RANGE
  And BINARY_OP_ADD_INT is specialized from BINARY_OP, and JUMP_BACKWARD_NO_JIT from JUMP_BACKWARD
```

```
Example: the called function
  Given: 1 import os / 2 os.getcwd() / 3 os.path.exists('.')
  Then at the CALL of line 2, callee() is os_getcwd_impl, C, Modules/posixmodule.c
  And at the CALL of line 3, callee() is exists, Python, Lib/genericpath.py:17
```

```
Example: exception handler
  Given: a script "def boom(): raise ValueError" (line 1-2), "try:" (3), "    boom()" (4),
         "except ValueError:" (5), "    pass" (6)
  When: the tracker stops at PUSH_EXC_INFO (offset 15 in code units, 30 in bytes; no line in co_linetable)
  Then location().line is 5 and location().handler is True
```

```
Example: call stack after cdive
  Given: tests/scripts/loop.py, cdive at BINARY_OP_ADD_INT
  Then call_stack() is
    c longobject.c _PyCompactLong_Add, py loop.py:3 <module>
```

```
Example: a value returned from a specialized call
  Given: def add(a, b): return a + b, then x = add(1, 2) run three times in a loop
  When: on the third call, opstep to STORE_NAME x after add returns
  Then the CALL is CALL_PY_EXACT_ARGS, and the top value is res int 3, marked new
```

```
Example: immortal and borrowed
  Given: x = 1; y = 1000001; z = x + y, at the BINARY_OP of x + y
  Then the value int 1 shows "immortal", and the value int 1000001 shows neither "immortal" nor "borrowed"
```

```
Example: stack top after a call
  Given: the add() script, opstep from CALL into add
  Then the stop is RESUME in add, the value stack is empty, and the call stack's top Python frame is add
```
