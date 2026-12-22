# 12. v1 is a walking skeleton

Status: accepted.

## Context

Found in the second review: built in the first order, the bytecode and C levels came only after about 38 sessions,
and the plan held about 109.

## Decision

v1 ships the levels that pdb lacks first, in Docker only. All four zoom levels are in it, `cstep` included: showing the
C that Python runs is what SPyC is for. Full explanation coverage follows.

## Alternatives considered

- **The first order, the whole design in v1:** the core value would come last.

## Consequences

Decision 0009 still holds: it is delivered across releases. See the
[roadmap](../roadmap.md).
