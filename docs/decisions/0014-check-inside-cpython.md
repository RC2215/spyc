# 14. Build a check into CPython

Status: accepted. Replaces 0003.

## Context

The prototype compared the ways to stop at each bytecode instruction. Hardware watchpoints are 3 to 230 times slower than
a check inside the process, and miss `END_FOR`, which never writes the field they watch.

## Decision

SPyC may change the CPython it builds, in two places only:

- a check at the start of each instruction, which stops the process when the tracker asked for it, and
- `#line` directives in the generated interpreter, so that gdb shows `Python/bytecodes.c`. They change the debug
  information, not the machine code.

The promise to the user is: **the same instructions and the same algorithms as a normal CPython.** Tests compare them with
a CPython that has no check.

## Alternatives considered

- **Hardware watchpoints (0003):** slower, less exact, and missing on some virtual machines.
- **Redirecting the interpreter's dispatch table from gdb:** changes nothing in CPython and gave the same results, but is
  tied to x86-64 assembly and stack offsets. It is the way back if the check becomes impossible.
- **`sys.monitoring`:** hides specialization.

## Consequences

A script that only computes runs about 5% slower. The machine no longer needs hardware watchpoints. Each new CPython
version needs the check applied again: it hangs on one `#include` line and one macro, and also applied to the sources of
3.14.0 and of CPython's main branch on 2026-12-31. The changed CPython is built on the user's machine and never shipped.
