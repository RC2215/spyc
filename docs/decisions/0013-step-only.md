# 13. Step from the first line, show C on demand, give the program its own pane

Status: accepted. Its tmux pane is replaced by [0016](0016-one-screen-with-its-own-terminal.md).

## Context

A curious Python developer needs a small tool that is easy to start and does not overwhelm: many read no C.

## Decision

- A session runs a file or `-c CODE` and steps from its first line. There is no way to stop at a chosen place.
- The bytecode comes first. The C pane appears only when the user asks for C, with `cstep` or `cdive`.
- The program runs in a tmux pane of its own, beside SPyC's screen.

## Alternatives considered

- **Running a large program up to a chosen place:** it needs code injected into the debugged process, and it is what
  debuggers already do.
- **The C pane from the first `opstep`:** it fills the screen with C before the reader has asked for it.
- **The program's output inside SPyC's screen:** it is cut to a few lines, and `input()` has nowhere to read from.

## Consequences

Nothing of SPyC runs in the debugged process. SPyC suits short scripts: a line far from the start takes many steps to
reach.
