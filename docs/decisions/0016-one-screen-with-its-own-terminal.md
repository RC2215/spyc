# 16. Show the program's output in SPyC's screen, through a terminal of its own

Status: accepted. Replaces the tmux pane of 0013.

## Context

Two tmux panes are one more thing to learn: the user has to move between them to answer `input()`. The prototype showed
the output in its own screen, but through a file, so `sys.stdout.isatty()` was false and a program could behave
differently from a normal run.

## Decision

There is one screen. The program runs on a pseudo-terminal (pty) that the launcher holds. SPyC shows what it prints in an
Output pane, and live while a command runs. What the user types while a command runs goes to the program.

## Alternatives considered

- **A tmux pane (0013):** keeps the two apart, at the price of a second tool and a split terminal.
- **A file:** simpler, but the program sees that it is not on a terminal.

## Consequences

The launcher stays alive beside gdb and carries the bytes. A program that draws the whole terminal, such as a `curses`
one, is shown as plain text. The image no longer needs tmux.
