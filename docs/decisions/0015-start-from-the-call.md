# 15. Start from the call

Status: accepted.

## Context

The question a curious Python developer asks is "what runs when I call this?". In the prototype, `cdive` from the Python
line of `os.getcwd()` first walked through the name lookups of the line, and needed 33 dives to reach the function. At the
call itself it named the right function in 20 of 20 sample calls, but in 4 of the 16 written in C it first landed in the
code that converts the arguments.

## Decision

- Before a call runs, SPyC says what it calls: Python or C, the real name, the file and the line.
- `cdive` on a Python line runs to the first call of that line and enters the function it calls. One command is enough.
- In a C function it lands on the code that does the work, not on the argument handling before it.
- It enters library functions written in Python too, and the user steps in them as in the script.
- These are in M1, before the rest of the C level.

## Alternatives considered

- **`cdive` as "the next C function" everywhere:** exact, but it hides the function the user asked about behind lookups.
- **Refusing to enter library Python code:** it leaves out 30 of the 32 functions of `os.path`.

## Consequences

`cdive` has two meanings: on a line or a call it enters the called function, and inside C or on any other instruction it
goes to the next C function. The tracker follows library functions that the user entered.
