# Syntavra Threat Model

The detailed runtime model is maintained in `docs/security/THREAT_MODEL.md`.

## Protected assets

- project source, repository identity and verifier state;
- exact stdout/stderr evidence and recovery handles;
- process arguments, environment boundaries and child-process lifetime;
- project/user-scoped memory and immutable session history;
- hook, MCP and host-capability negotiation;
- benchmark workload identity, quota telemetry and claim receipts;
- Roblox Studio activation, pairing material and capability authorization.

## Principal threats

- false claims of hook or runtime enforcement;
- destructive-command execution or cwd escape;
- secret leakage through tool output, memory or evidence metadata;
- orphaned or cross-project process workers;
- stale verifier reuse after tree, dependency, environment or toolchain changes;
- cross-project memory/evidence contamination;
- malformed, rotated or duplicated rollout events;
- summary loss, context-role eviction or non-recoverable compaction;
- benchmark gaming, unequal work and fabricated quota measurements;
- encoded/generated source hidden from review;
- signed-envelope replay or Roblox capability escalation.

## Controls

- truthful host negotiation with explicit degraded modes;
- argv-only execution, repository containment and destructive-pattern blocking;
- durable SQLite/WAL job state, project-scoped workers and completion cursors;
- bounded single-pass output filtering with secret redaction and exact SHA-256 evidence;
- content-, environment-, dependency- and toolchain-bound verifier identities;
- scoped FTS5 memory, supersession and relation provenance;
- immutable hash chains and exact recursive summary-DAG expansion;
- mandatory context roles and fail-closed budget packing;
- observed paired benchmark gates requiring equal work and actual quota telemetry;
- package validation rejecting payload transports and source-materializer workflows;
- strict signed Roblox activation with single-use nonces and transitive authorization.

## Residual risks

Syntavra does not defend against a fully privileged local operating-system attacker.
Live provider behavior, native host hook semantics, Roblox Studio transport, Creator Store,
Blender, device simulation and DataStore migration require separate live certification.
Internal tests and implementation benchmarks cannot inherit independent or public maturity.
Rust remains retired (`rust_retired=true`, `rust_resume_allowed=false`): 174/245 public
command paths are production-promoted native Rust routes and 71 remain, so the canonical
parity claim is `DUAL_ENGINE_PARITY_INCOMPLETE`. The Python surface is implemented at
245/245 public command paths and internally certified through 280 capabilities; internal
certification does not establish external superiority, live integration or production
maturity.

## 0.0.1 pre-release unified runtime additions

### Host configuration mutation

The installer is backup-first, idempotent and scoped. It deep-merges managed keys, records original backups and supports dry-run and rollback. A host is never reported as enforced merely because an instruction file exists.

### Sandbox boundaries

Container and bubblewrap backends may provide network and filesystem isolation. The local-restricted backend does not claim those guarantees and strict network-disabled execution fails closed when an isolating backend is unavailable. All backends filter secrets, validate project-relative paths, bound execution time and control process trees.

### Reversible content

Visible compression may omit low-value data, but the original bytes and indexed chunks remain in the project-scoped evidence store. Handles are content-addressed and must not cross project identities. Secret values are removed from visible views without modifying exact stored evidence.

### Session integrity

Session events are hash chained. Summary nodes are derived views, not source truth. Corrupt or invalid objects are quarantined; checkpoints and exports include hashes. Background compaction may fail without blocking event ingestion.

### Benchmark integrity

Competitors execute as independent external adapters. Syntavra does not import their source. Claim-bearing results freeze execution identities and require equal verified work, actual quota data, no required-verifier skip and no security regression.
