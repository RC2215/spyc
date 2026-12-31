# 18. Step over calls in C, and dive by the calls of the current function

Status: proposed. Open to change until roadmap tasks 17 and 18 start.

## Context

Moving by machine instructions enters every function on the way. On `os.getcwd()` that is over 60 landings, most of them in
the GIL, locks and memory allocation, and `list(range(100000))` got through 1,074 items in 45 s. The prototype put breakpoints
on the calls of the current function instead, and reached the system call of `os.getcwd()` in 5 landings.

## Decision

- `cstep` runs to the next line of the current C function. The functions that the line calls run without a stop.
- `cdive` inside C goes to the next function that the code calls, found from the calls in its machine code. It passes over
  housekeeping: the GIL, locks, memory allocation, reference counts and audit hooks.

## Alternatives considered

- **`cstep` into every call:** shows everything, and buries the function's own work.
- **Machine instructions with a skip list:** the same landings can be had, but every skipped call still runs step by step.

## Consequences

A function is seen only by diving into it. The housekeeping list is tied to CPython's internal names and is checked again
for each CPython version. Finding where a call goes depends on the processor (0017).
