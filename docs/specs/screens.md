# Screens

The approved screens, as text, at 100 columns and without colors. They are the reference for
[state-and-render.md](state-and-render.md); the colored mock-ups were reviewed by the maintainer before the specs were written.
The script is `tests/scripts/loop.py`:

```python
total = 0
for i in range(3):
    total += i
print(total)
```

## pystep

After `pn` to line 3 in the third iteration.

```
Python · loop.py:3
  1 total = 0
  2 for i in range(3):
▶ 3     total += i
  4 print(total)
locals: total = 1, i = 2

Call stack (Python + C)
c   generated_cases.c.h:9838     _PyEval_EvalFrameDefault
py  loop.py:3                    <module>

(spyc)
```

## opstep

After `pn` to line 3 in the third iteration, then `on` three times: the first shows `LOAD_NAME total`, the third arrives
at `BINARY_OP_ADD_INT`.

```
Python · loop.py:3
  2 for i in range(3):
▶ 3     total += i
  4 print(total)

Bytecode · line 3
    LOAD_NAME              total
    LOAD_NAME              i
▶   BINARY_OP_ADD_INT      +=                     specialized from BINARY_OP
    STORE_NAME             total
    JUMP_BACKWARD_NO_JIT   to FOR_ITER_RANGE      specialized from JUMP_BACKWARD
Adds two ints. CPython saw that both sides were compact ints, of one 30-bit digit, so it swapped the
generic BINARY_OP for this fast path; any other value sends it back.

Value stack · BINARY_OP_ADD_INT (left, right -- res)
▶ right          int    2   immortal     ← consumed
▶ left           int    1   immortal     ← consumed
  null_or_index  NULL
  iter           range_iterator
An immortal object is never freed, so CPython does not count references to it. None, True and small
ints are immortal.

Call stack (Python + C)
c   generated_cases.c.h:179      _PyEval_EvalFrameDefault
py  loop.py:3                    <module>

(spyc)
```

## cdive

After `cdv` from `BINARY_OP_ADD_INT`. At the `c` level the Python pane shows the current line and the Bytecode pane
the current instruction only.

```
Python · loop.py:3
▶ 3     total += i

Bytecode
▶   BINARY_OP_ADD_INT  +=        inside _BINARY_OP_ADD_INT
Adds two ints. CPython saw that both sides were compact ints, of one 30-bit digit, so it swapped the
generic BINARY_OP for this fast path; any other value sends it back.

C · Objects/longobject.c:3873 · _PyCompactLong_Add
 3870 _PyCompactLong_Add(PyLongObject *a, PyLongObject *b)
 3871 {
 3872     assert(_PyLong_BothAreCompact(a, b));
▶3873     stwodigits v = medium_value(a) + medium_value(b);
 3874     return medium_from_stwodigits(v);
 3875 }
Each compact int fits in one machine word, so the add is a plain C +. The result then becomes a
Python int again.

Value stack (at the start of BINARY_OP_ADD_INT)
  right          int    2   immortal
  left           int    1   immortal
  null_or_index  NULL
  iter           range_iterator
An immortal object is never freed, so CPython does not count references to it. None, True and small
ints are immortal.

Call stack (Python + C)
c   longobject.c:3873            _PyCompactLong_Add
py  loop.py:3                    <module>

(spyc)
```

## cstep

After `cn` from the screen above: the next line of the same function. Only the C and Call stack panes change.

```
C · Objects/longobject.c:3874 · _PyCompactLong_Add
 3870 _PyCompactLong_Add(PyLongObject *a, PyLongObject *b)
 3871 {
 3872     assert(_PyLong_BothAreCompact(a, b));
 3873     stwodigits v = medium_value(a) + medium_value(b);
▶3874     return medium_from_stwodigits(v);
 3875 }

Call stack (Python + C)
c   longobject.c:3874            _PyCompactLong_Add
py  loop.py:3                    <module>
```

The next `cn` goes on in this function, over the call. `cdv` enters `medium_from_stwodigits`. From the bytecode level, `cn` shows the instruction's own C code first, as
in the `pyreturn` screen below.

## pyreturn

After `cr` from `_PyCompactLong_Add`: the instruction's own C code, on the line after the call.

```
Python · loop.py:3
▶ 3     total += i

Bytecode
▶   BINARY_OP_ADD_INT  +=        inside _BINARY_OP_ADD_INT
Adds two ints. CPython saw that both sides were compact ints, of one 30-bit digit, so it swapped the
generic BINARY_OP for this fast path; any other value sends it back.

C · Python/bytecodes.c:681 · _GUARD_TOS_INT + _GUARD_NOS_INT + _BINARY_OP_ADD_INT + _POP_TOP_INT ×2
  672 to 680  (bytecodes.c)
▶ 681         (bytecodes.c)
  682 to 685  (bytecodes.c)
Leaves the fast path when the condition is true: the instruction then runs again in its generic
form.

Value stack (at the start of BINARY_OP_ADD_INT)
  right          int    2   immortal
  left           int    1   immortal
  null_or_index  NULL
  iter           range_iterator
An immortal object is never freed, so CPython does not count references to it. None, True and small
ints are immortal.

Call stack (Python + C)
c   bytecodes.c:681              _PyEval_EvalFrameDefault
py  loop.py:3                    <module>

(spyc)
```

`(bytecodes.c)` stands for CPython's own lines, which are not copied here; the screen shows them.

## Changes from the mock-ups

- The call stack lists the current C function above the Python frames, as [frames.md](frames.md#call-stack) specifies.
- The C pane appears only after `cstep` or `cdive`, and the program's output is in the Output pane, once it has printed.
- `JUMP_BACKWARD` is `JUMP_BACKWARD_NO_JIT` in a build without the JIT, and its target shows the target's current
  name, `FOR_ITER_RANGE`.
- Explanation texts above are placeholders; the real ones come from [explanations.md](explanations.md).
- Line numbers are the real ones of 3.15.3.
