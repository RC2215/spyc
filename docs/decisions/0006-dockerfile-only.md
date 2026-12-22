# 6. A Dockerfile the user builds, and nothing else

Status: accepted.

## Context

SPyC needs a debug build of CPython, its sources, gdb and SPyC itself, all matching.

## Decision

Ship a Dockerfile that builds the debug CPython, its sources, gdb and SPyC, so one command gets everything right.
Docker is the only way to install SPyC.

## Alternatives considered

- **Hosted images or builds:** they would ship CPython's code, and none are hosted.
- **A PyPI package for users with their own debug build:** it needs a second set of checks for every machine it meets.

## Consequences

The user builds the image, which takes a long time once. SPyC can rely on the exact build it runs on.
