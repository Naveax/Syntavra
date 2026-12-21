## 0.0.1 - Pre-release

- Completed the verified coding-agent product surface with bounded repository tools, exact structured edits, event streaming, and explicit diff/worktree/apply/commit/draft-PR delivery modes.

### Implemented feature inventory

- Consolidated context compilation, repository watching, and code intelligence onto one SQLite structural graph; removed the duplicate JSON graph cache.
- Added path-scoped incremental reindexing, natural-language symbol seeding, and a hard 1,500-token context-pack ceiling.
- Added the `codex-ultra` mode alias backed by the real ultra profile and explicit 1,500-token context budget.
- Added fail-closed pre-tool rewriting and expanded command-specific compaction. The current runtime carries **118 rewrite rules** and **131 compactor registrations** over **10 selector functions**; earlier interim counts of 70 or 20 compactors are superseded.
- Added six instant modes, host statusline, local savings ledger, transcript opportunity mining, and PWA dashboard.
- Added safe prompt-cache layout, expiry, refresh, and amortization planning directly in the provider gateway.
- Added incremental repository watching and code-graph analytics covering hierarchy, dead/untested code, PageRank, hotspots, cycles, coupling, provenance, risk, delete safety, refactoring, anti-patterns, and cross-repo contracts.
- Added local hybrid memory intelligence, embedding backfill, ROI ranking, critical notifications, and JSONL export.
- Added MCP secret redaction, lossless wire encoding, quota/rate-limit routing, complexity routing, and short-handoff delegation.
- Expanded controlled host contracts to more than 30 and provider gateway presets to more than 40.
- Added VS Code and dependency-free Rust companion sources plus publication-readiness manifests.
- Kept registry publication, live provider certification, and competitor superiority fail-closed until external receipts exist.

### Token-saver product unification

- Repositioned Syntavra as a token and context optimization Agent Skill/runtime middleware, not a replacement coding agent.
- Added one canonical MCP profile/tool registry, deterministic schema compilation and explicit native authorization/output pipeline.
- Added token-source attribution with confidence levels and linkage to provider usage receipts.
- Added command-specific exact-preserving output compactors (originally twenty; now part of the 131-registration / 10-selector registry described above) and task-aware repository context packs.
- Added evidence-level host metadata with Codex, Claude Code and Cursor as primary live-certification targets.
- Added fail-closed external adapters and competitor-arm templates for SignalBench.
- Added manual, provenance-aware npm/PyPI pre-release publication workflow; no registry publication or external result is claimed.

# Changelog

## Unreleased — P0–P4 runtime consolidation

- Added one canonical repository graph with Tree-sitter syntax evidence and indexed FTS5 query.
- Added one canonical streaming terminal engine with exact recovery and a never-worse guard.
- Added deterministic bounded-memory table streaming and repaired process environment inheritance.
- Added project-aware verifier discovery, provider model gateways and a model-backed agent run surface.
- Reclassified document-symbol-only LSP evidence as syntax rather than exact cross-file semantics.


## 0.0.1 — Current pre-release

Syntavra remains version-locked to **0.0.1 / pre-release** until the repository owner explicitly authorizes a version or channel change. Architectural components do not carry independent release numbers.

### Unified product scope

- Consolidated the repository under the Syntavra identity, canonical `syntavra_runtime` package, `syntavra` executable and `setup / status / run / prove` product model.
- Added a one-command, backup-first installation surface with host detection, configuration planning, doctor checks and rollback-capable operations.
- Added provider, framework, CLI, IDE, extension, SDK, MCP and remote-workspace adapter contracts with explicit maturity and external-certification boundaries.
- Added Semantic Intelligence with incremental repository parsing, symbol navigation, semantic index import, runtime evidence, impact analysis and affected-test traversal.
- Added SignalBench with repository-task planning, paired schedules, identical-arm controls, provider receipt requirements and fail-closed superiority gates.
- Added bounded active context over exact external history, typed context compilation, output externalization, multi-view session memory and deterministic recovery handles.
- Added a bounded autonomous coding-agent loop with isolated workspaces, explicit authorization, verifier execution, anti-loop controls and exact rollback receipts.
- Added capability security, secretless provider transport, probed native sandbox backends and honest fail-closed reporting when enforcement is unavailable.
- Added headless queue execution, resumable job bundles, interactive token and cost visibility, fault-injection campaigns, atomic updates and automatic rollback.
- Added signed artifact, SBOM, provenance, reproducibility, migration, recovery and public-evidence infrastructure.
- Locked Python, TypeScript, skill, marketplace, extension, CodeMeta, CLI and validation identity to 0.0.1.

### Claim boundaries

- Competitor superiority: `EXTERNAL_SUPERIORITY_NOT_PROVEN`
- Measured coding-agent benchmark: `MEASURED_AGENT_BENCHMARK_NOT_PROVEN`
- Long-context quality: `LONG_CONTEXT_QUALITY_NOT_PROVEN`
- Live adapter certification: `LIVE_INTEGRATION_CERTIFICATION_NOT_PROVEN`
- Daily coding-agent readiness: `DAILY_CODING_AGENT_READINESS_NOT_PROVEN`
- Public product maturity: `PUBLIC_PRODUCT_MATURITY_NOT_PROVEN`

Historical development labels remain available only through Git history. They are not current product, component or package identities.

## Finalization round - 2026-12-21

- **Honest parity claim:** replaced the unsubstantiated full-parity claim with `DUAL_ENGINE_PARITY_INCOMPLETE`. Historical note: the dual-engine contract and README had asserted `FULL_DUAL_ENGINE_PARITY_PROVEN`; that claim was unsupported because Rust is retired/frozen (`rust_retired=true`, `rust_resume_allowed=false`) and only 174/245 public command paths are production-promoted (71 remaining), even though the canonical Rust native implementation inventory covers 245/245 public command paths (0 missing, 1,000,000 ppm implementation coverage, 0 Python-launcher bridge routes). The Python surface implements 245/245 public command paths and is internally certified through 280 capabilities. The dual-engine contract now keeps the canonical `rust_surface` implementation inventory (245/245) separate from the production-promotion/retirement authority (174/245 promoted, 71 remaining, retired/frozen). `tools/verify_dual_engine_public_surface.py` validates the inventory counters and lists against exported surfaces, derives promotion/retirement from the freeze-guard, capability, authority, migration and post-completion contracts, and rejects any full-parity claim while the implementation inventory is incomplete, promotion is below 245, or Rust is retired.
- **Version and identity alignment:** aligned stale `0.3.0` labels in `NOTICE`, `THREAT_MODEL.md`, runtime docstrings and docs to the owner-locked `0.0.1 / pre-release` identity; no version bump is authorized. Reconciled compactor counts to the current runtime (118 rewrite rules; 131 compactor registrations over 10 selector functions).
- **OpenCode V2 integration:** OpenCode is documented as the Agent Skill folder plus an MCP server entry under `mcp.servers.syntavra` (`type: "local"`, `command: ["syntavra", "mcp"]`), written by `setup --apply` or added manually. No OpenCode hooks or plugins are installed or claimed; support remains contract-tested only.
- **CLI `--` separator fix:** `run rewrite -- <command>` now drops the leading `--` before parsing, so `syntavra run rewrite -- env CI=1 git status` rewrites identically to the no-`--` form instead of returning an unchanged command. Regression tests cover the CLI/module path, direct engine calls and version identity.
- **Test-suite stabilization:** Windows/Python 3.13 test-suite issues were stabilized with explicit platform and optional-dependency skips; internal and simulated fixtures remain labelled as internal evidence.
