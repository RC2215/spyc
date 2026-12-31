# 17. Support x86-64 only, with its code in one module

Status: accepted. Adds to 0005.

## Context

Many developers work on ARM machines, new Macs among them. SPyC supports x86-64 only (0005), and nothing has been tested on
ARM. In the prototype, almost all that depends on the processor was in one file. Separating it is cheap while the code is
being written and costly later.

## Decision

v1 runs on x86-64 only. All that depends on the processor is in `rc_spyc/gdb/_x86_64.py`: register names, the text of
disassembled instructions, and system call numbers. The check inside CPython is plain C.

## Alternatives considered

- **ARM in v1:** a second build and a second set of integration tests before anyone has used the first.
- **No separation:** the names would spread through the stepping code.

## Consequences

Another processor needs one more module, a base image and a test run, not a redesign. The module is added by the first task
that needs it.
