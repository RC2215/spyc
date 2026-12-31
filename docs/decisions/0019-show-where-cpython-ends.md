# 19. Show where CPython hands the work to the system

Status: accepted.

## Context

In many functions of `os` the real work is done by Linux, which CPython asks through the C library. Without a stop there,
`cdive` on `os.getcwd()` goes from `posix_getcwd` to the code that decodes the answer, and never says where it came from.

## Decision

`cdive` stops at the line that calls a function outside CPython, names the function and says that CPython ends there. The
next `cdive` lets the call run and names the system call it makes, or says that it made none.

## Alternatives considered

- **Running such calls without a stop:** fewer landings, but the reader never learns who did the work.
- **Entering the C library or the kernel:** SPyC shows CPython, and has no source for either.

## Consequences

One or two more landings in functions that call the system. C library functions that only move memory or support C itself are
housekeeping (0018), or they would stop everywhere.
