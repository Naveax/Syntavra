# Syntavra 0.0.1 — Implementation Status

Status: **repository implementation inventory**. Release channel: **pre-release**.

This document records repository-level implementation and internal checks. It does not establish real-world effectiveness, external integration certification, adoption, registry publication, provider-billed savings, or production maturity. Numeric counts below are inventory snapshots, not performance metrics.

## Execution-time optimization

- 118 fail-closed `PreToolUse` rewrite rules.
- 131 command-compactor registrations backed by 10 selector functions, with exact-output recovery.
- `run rewrite -- <command>` accepts and strips a leading `--` separator, producing the same rewrite result as the form without `--`.
- Safe wrapper handling for environment assignments, `env`, bare `sudo`, bare `time`, and `command`; ambiguous wrapper options fail closed.
- Destructive-command policy is evaluated against both original and rewritten commands.
- User-selected output formats, shell composition, redirection, and ambiguous commands disable rewriting rather than guessing.
- Optimization modes: `full`, `lite`, `ultra`, `commit`, `review`, and `compress`; `codex-ultra` selects the real `ultra` profile with a 1,500-token task-context ceiling.
- Live local statusline, source-attributed savings ledger, and transcript opportunity mining.

```bash
syntavra run mode codex-ultra
syntavra run statusline
syntavra run rewrite -- env CI=1 git status
syntavra run transcript-mine transcript.jsonl
```

## Prompt-cache and Claude lifecycle

- Stable/volatile message segmentation and stable-prefix planning.
- Refresh, expiry, amortization, and break-even reporting.
- Cache health/action data in session-start and prompt-submit hooks.
- Claude lifecycle contracts for `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `PreCompact`, `SessionStart`, `Stop`, and `SessionEnd`.
- Tool/assistant messages are not reordered automatically because sequence carries execution semantics.

## Repository intelligence

- Portable watcher, context compiler, and code-intelligence analytics share one deterministic SQLite `StructuralIndex`; the duplicate JSON graph cache is retired.
- Path-scoped incremental updates hash and reparse only changed supported files, remove deleted rows, and resolve graph edges in the same database.
- Natural-language task text is deterministically mapped to symbol seeds, and emitted context packs are hard-capped at 1,500 estimated tokens.
- Python AST backend with confidence `1.0`.
- Optional `tree-sitter-language-pack` backend with confidence `0.9`.
- Explicit deterministic lexical fallback with confidence `0.45`; fallback output is not labelled exact AST.
- A 30-language registry spanning 50+ source suffixes.
- Call/class hierarchy, implementation discovery, blast radius, dead-code and untested-symbol candidates.
- PageRank, hotspots, cycles, coupling, inferred module boundaries, signal chains, duplicates, provenance, PR risk, delete-safe preflight, refactor plans, anti-patterns, and cross-repository contracts.

```bash
syntavra run watch --iterations 1
syntavra run worker run --iterations 1
syntavra run code-intel parser-manifest
syntavra run code-intel implementations --query Base
syntavra run code-intel blast-radius --query helper
```

## Provider accounts, routing and delegation

- Persistent multi-account provider pool.
- Only `env:`, `file:`, `keyring:`, and `oauth-profile:` credential references are persisted; raw credentials are rejected.
- Subscription preference, explicit account priority, model allowlists, quota resets, rate-limit state, latency EWMA, health ratio, and circuit-breaker failover.
- Adaptive model selection by task complexity, context window, quality, price, quota, latency, and account availability.
- Automatic capability-specialized short-handoff subtasks with bounded output.

```bash
syntavra run provider-pool add openai primary env:OPENAI_API_KEY --subscription --priority 10
syntavra run provider-pool list
syntavra run provider-pool route providers.json "security migration root cause"
```

Provider presets and credential references are installation/runtime contracts, not proof that an external account was connected or certified.

## Memory, security and wire efficiency

- Hybrid BM25/cosine memory, explicit LLM-or-heuristic extraction, ROI/validity ranking, embedding backfill, notifications, and JSONL export.
- Recursive redaction for authorization material, cloud credentials, JWTs, private keys, credential-bearing URIs, and high-entropy secrets.
- Linear-time agent-config path scanning; the former nested-quantifier expression identified by CodeQL alert #6 was removed.
- Lossless compact MCP wire encoding with integrity hash and minimum-savings gate.
- Exact provider/tool evidence is stored before bounded presentation.

## Product surfaces

- Local browser dashboard and installable PWA.
- VS Code extension with status badge, mode switcher, dashboard launcher, and save-triggered reindex.
- Retired/frozen Rust companion source and three-OS build workflow; Rust is not a full-parity engine (Rust native implementation inventory covers 245/245 public command paths with 0 missing, while production promotion is frozen at 174/245 public command paths with 71 remaining).
- 44 controlled host contracts and 48 provider presets.
- npm, PyPI/uvx, VS Code Marketplace, and native publication workflows are prepared but not claimed as published.

## Evidence and claim boundary

SignalBench requires equal verified work, real provider-observed receipts, no skipped verifier, no security regression, all declared competitor arms, and the configured paired confidence gate. Missing external execution cannot be replaced with synthetic evidence.

Dual-engine parity is incomplete: Rust is retired/frozen (`rust_retired=true`, `rust_resume_allowed=false`). The canonical `rust_surface` inventory records native Rust implementations for 245/245 public command paths (0 missing, 1,000,000 ppm implementation coverage, 0 bridge routes), while production promotion is a separate frozen authority at 174/245 public command paths with 71 remaining; the surface contract lives in `contracts/engine/dual-engine-public-surface-v2.json` and the promotion/retirement authority in the freeze-guard and promotion contracts. The Python runtime implements 245/245 public command paths and its internal capability record is certified through 280; implementation presence, internal certification and simulated workloads do not establish live certification, external superiority or production maturity.

```text
DUAL_ENGINE_PARITY_INCOMPLETE
EXTERNAL_SUPERIORITY_NOT_PROVEN
LONG_CONTEXT_QUALITY_NOT_PROVEN
MEASURED_AGENT_BENCHMARK_NOT_PROVEN
LIVE_INTEGRATION_CERTIFICATION_NOT_PROVEN
DAILY_CODING_AGENT_READINESS_NOT_PROVEN
PUBLIC_PRODUCT_MATURITY_NOT_PROVEN
REGISTRY_PUBLICATION_NOT_PERFORMED
```
