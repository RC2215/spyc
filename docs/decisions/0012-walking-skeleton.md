# 12. v1 is a walking skeleton

Status: accepted.

## Context

Found in the second review: built in the first order, the bytecode and C levels came only after about 38 sessions,
and the plan held about 109.

## Decision

v1 ships the levels that pdb lacks first, in Docker only; `cstep` and full explanation coverage follow.

## Alternatives considered

- **The first order, the whole design in v1:** the core value would come last.

## Consequences

Decisions 0004 and 0009 still hold: they are delivered across releases. See the
[roadmap](../roadmap.md).
