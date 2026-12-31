# 3. Track instructions with a hardware watchpoint, not `sys.monitoring`

Status: replaced by [0014](0014-check-inside-cpython.md).

## Context

SPyC must stop at every bytecode instruction of the script, and the user must see specialization happen.

## Decision

Track instructions with a hardware watchpoint on `frame->instr_ptr`. It changes nothing in the interpreter and costs
about 0.45 ms per instruction.

## Alternatives considered

- **`sys.monitoring` LINE or INSTRUCTION events:** they replace instructions with instrumented ones that run the
  generic form, which hides specialization. Measured on 3.15.3, a loop under LINE events never shows
  `FOR_ITER_RANGE`.

## Consequences

The machine must provide hardware watchpoints. A line that runs thousands of instructions takes seconds to step over.
