# Syntavra 0.0.1 — Pre-Release Token & Context Optimization Skill

Syntavra is a local-first **Agent Skill and runtime middleware** designed to reduce token and context overhead in existing AI coding agents. It does not replace Codex, Claude Code, Cursor, OpenCode or another agent/model.

Syntavra targets five cost surfaces while preserving exact recovery:

| Surface | What Syntavra does |
|---|---|
| Repository context | Retrieves exact definitions, impact paths, tests and verifiers before broad file reads |
| Tool output | Stores full stdout/stderr as exact evidence and returns bounded task-relevant views |
| MCP schemas | Exposes a small profile and deterministically compiles verbose discovery schemas |
| Session memory | Keeps active context bounded while exact external history remains searchable and recoverable |
| Measurement | Separates provider-observed usage from locally tokenized or estimated attribution |

> The only active product identity is **0.0.1 / pre-release**. The owner explicitly authorizes any version or release-channel change. External superiority, live certification, long-context quality, adoption and production maturity remain evidence-gated.

## Install

The registry package is prepared but not published yet:

```bash
npx @syntavra/install
```

Until registry publication, use the repository installer:

```bash
npx github:Naveax/Syntavra
```

The installer prefers checksum-verified portable binaries, falls back to Python 3.11+, configures detected hosts transactionally and runs a final health check.

## Engine selection

Syntavra is delivered as one dual-engine bundle containing the Python runtime, native Rust runtime and a native selector. Engine preference is explicit and persisted without hidden fallback:

```bash
syntavra engine status
syntavra engine use python --scope project
syntavra engine use rust --scope project
syntavra engine use auto --scope project

syntavra --engine python version
syntavra --engine rust version
```

Selection precedence is command override, `SYNTAVRA_ENGINE`, project configuration, user configuration and then the explicit `auto` policy. Selecting `python` never invokes Rust. Selecting `rust` never invokes Python; a command without an independent native Rust handler fails closed.

The canonical installed Python surface contains 245 executable public command paths (Python 245/245 implemented), and 280 Python capabilities are internally certified. The canonical `rust_surface` contract records the Rust **implementation inventory**: **245/245** public command paths have independent native Rust implementations (**0** missing, **1,000,000 ppm** implementation coverage, **0** Python-launcher bridge routes). Production promotion is a separate authority: Rust is retired and frozen (`rust_retired=true`, `rust_resume_allowed=false`), only **174/245** public command paths are production-promoted native Rust routes, and **71** remain unpromoted. Implementation coverage is not production promotion or certification. Bounded R23–R37 contract parity is not treated as a complete native product rewrite, and the canonical dual-engine claim is:

```text
DUAL_ENGINE_PARITY_INCOMPLETE
```

A full dual-engine parity claim is not made and must not be made while production promotion is below 245 or while Rust remains retired, even though the native Rust implementation inventory covers 245/245 public command paths. The implementation inventory is tracked in `contracts/engine/dual-engine-public-surface-v2.json`; Rust development/resume authority and the 174/245 production-promotion boundary are governed separately by the freeze guard and promotion contracts in `contracts/`.

## Product surface

```bash
syntavra setup                 # plan installation
syntavra setup --apply         # install and configure detected hosts
syntavra setup --repair --apply
syntavra status                # health, profile, evidence and observed savings
syntavra status --savings
syntavra status --doctor
syntavra run manifest
syntavra prove plan
```

Normal daily work still happens in the existing coding agent. Syntavra activates through its Agent Skill folder and, where configured, an MCP server entry; host hooks are used only for hosts whose adapters explicitly configure and verify them. No OpenCode hooks or plugins are installed or claimed.

For Codex, the managed MCP entry starts through the same Syntavra launcher using the internal `codex-mcp-bridge` route. User/global installs begin repository-unbound and require `syntavra.project.bind` before repository or process tools can run; trusted project-scope installs may auto-bind only to their exact project.

### OpenCode integration

OpenCode integration consists of the Agent Skill folder (`.opencode/skills/syntavra` for a project, `~/.config/opencode/skills/syntavra` for a user) plus an MCP server entry in the OpenCode V2 configuration under `mcp.servers.syntavra`:

```json
{
  "mcp": {
    "servers": {
      "syntavra": {
        "type": "local",
        "command": ["syntavra", "mcp"]
      }
    }
  }
}
```

`syntavra setup --apply` installs the skill folder and writes that MCP entry; the entry can also be added manually to the OpenCode V2 configuration. Syntavra does not install or claim OpenCode hooks or plugins: skill-folder discovery and this MCP entry are the entire OpenCode integration. It is contract-tested only, not live-certified.

## MCP profiles

| Profile | Purpose | Maximum public surface |
|---|---|---:|
| `minimal` | Default hot-loop token saver | 10 tools |
| `balanced` | Repository context, output, memory and provider controls | 36 tools |
| `audit` | Full inspection and administration | Entire installed catalog |

`tiny`, `optimized` and `full` remain compatibility aliases only. The installed profile, listed tools, callable tools and benchmark profile are derived from the same canonical registry.

## Implemented surfaces and evidence boundary

The repository contains implementations for command rewriting (118 fail-closed rewrite rules) and output compaction (131 compactor registrations backed by 10 selector functions, with exact-output recovery), structural repository indexing, bounded session memory, host/MCP integration, provider-usage receipts, and optional local UI or editor integrations. The Python runtime implements 245/245 public command paths and its internal capability record is certified through 280; these are implementation and internal-verification facts, not external or live evidence. Simulated workloads, including Roblox Studio profile simulations and internal component benchmarks, are labelled as simulations and remain internal evidence only.

Implementation presence is not evidence of real-world savings, integration certification, adoption, reliability, or superiority. Tool, rule and host registry counts are internal inventory only and can drift; they do not measure task success.

```bash
syntavra run rewrite -- git status
syntavra run code-intel report
syntavra run memory-search "cache decision"
syntavra prove plan
```

Evidence rules are defined in `docs/CLAIMS_POLICY.md`; the detailed implementation inventory is in `docs/IMPLEMENTATION_STATUS_001.md`.

## Exact-recovery rule

Syntavra does not treat deletion as compression:

```text
full repository/tool/session evidence
  -> content-addressed local artifact
  -> bounded task-relevant view
  -> recovery handle
  -> exact reveal/verification when required
```

Correctness, verifier success and security boundaries outrank nominal token reduction.

## Measurement rule

The primary optimization metric is:

> **provider-observed cost per verified successful task**

Raw byte reduction is reported separately. Source-level attribution identifies schema, repository, tool-output, memory, conversation and output tokens with an explicit confidence level:

- `PROVIDER_OBSERVED`
- `LOCALLY_TOKENIZED`
- `ESTIMATED`
- `UNKNOWN`

Synthetic fixtures and internal component tests cannot open public superiority claims.

## Primary certification targets

The first live-certification targets are:

1. Codex
2. Claude Code
3. Cursor

Other adapters remain contract-tested or declared bridges until external execution receipts prove live behavior.

## Benchmarking

SignalBench compares independent external arms under the same frozen repository, prompt, model, reasoning mode, context window, verifier, permissions, timeout, cache policy and hardware class. Templates include plain host, Caveman, RTK, Token Savior, repository-context tools, a combined competitor pack and Syntavra minimal/balanced arms.

Missing competitors, provider usage or verifier output fail closed; they are never replaced with synthetic results.

## Canonical documentation

- `docs/001_PRE_RELEASE.md`
- `docs/ARCHITECTURE.md`
- `docs/TOKEN_SAVER_PLAN_001.md`
- `docs/COMPETITIVE_GAP_CLOSURE_001.md`
- `docs/SECURITY_MODEL.md`
- `docs/ADAPTER_PLATFORM.md`
- `docs/SIGNALBENCH.md`
- `docs/OPERATIONS.md`
- `docs/CLAIMS_POLICY.md`
- `docs/IMPLEMENTATION_STATUS_001.md`

## Current claim boundary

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

<!--
Internal and simulated Roblox Studio evidence registry markers. These markers identify
claim records only; they do not upgrade any claim to live, public, or independent proof.
[claim:roblox.activation]
[claim:roblox.task_state]
[claim:roblox.capabilities]
[claim:roblox.simulated]
[claim:roblox.transcript]
[claim:roblox.live]
[claim:roblox.datastore]
[claim:roblox.external_engines]
[claim:roblox.tests]
-->
