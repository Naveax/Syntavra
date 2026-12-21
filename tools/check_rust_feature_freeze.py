#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import difflib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CONTRACT_RELATIVE = Path("contracts/python/rust-feature-freeze-guard-v1.json")


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise AssertionError(f"expected JSON object: {path}")
    return value


def _require(value: bool, message: str) -> None:
    if not value:
        raise AssertionError(message)


def _changed_paths(repo: Path, base: str, head: str) -> list[dict[str, str]]:
    proc = subprocess.run(
        ["git", "diff", "--name-status", "--find-renames", f"{base}...{head}"],
        cwd=repo,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"unable to diff {base}...{head}: {proc.stderr.strip()}")
    rows: list[dict[str, str]] = []
    for raw in proc.stdout.splitlines():
        if not raw.strip():
            continue
        parts = raw.split("\t")
        status = parts[0]
        paths = parts[1:]
        if status.startswith("R") and len(paths) == 2:
            rows.append({"status": status, "path": paths[0], "role": "rename-from"})
            rows.append({"status": status, "path": paths[1], "role": "rename-to"})
        elif paths:
            rows.append({"status": status, "path": paths[-1], "role": "path"})
    return rows


def _classify(path: str, contract: dict[str, Any]) -> str | None:
    protected = contract.get("protected") or {}
    if any(path.startswith(prefix) for prefix in protected.get("native_path_prefixes", [])):
        return "native"
    if any(path.startswith(prefix) for prefix in protected.get("remaining71_path_prefixes", [])):
        return "remaining71"
    if path in set(protected.get("promotion_authority_paths", [])):
        return "promotion-authority"
    return None


_DUAL_ENGINE_SURFACE = "contracts/engine/dual-engine-public-surface-v2.json"
_DUAL_ENGINE_VERIFIER = "tools/verify_dual_engine_public_surface.py"
_DUAL_ENGINE_BOUNDARY_TEST = "tests/runtime/test_dual_engine_promotion_boundary.py"
_FALSE_FULL_PARITY_CLAIM = "FULL_DUAL_ENGINE_PARITY_PROVEN"
_TRUTHFULNESS_CORRECTION_CLAIMS = frozenset({"DUAL_ENGINE_PARITY_INCOMPLETE"})
_NATIVE_MONOTONE_KEYS = frozenset(
    {
        "native_public_command_count",
        "missing_native_public_command_count",
        "native_coverage_ppm",
        "native_public_commands",
        "python_launcher_bridge_command_count",
        "python_launcher_bridge_commands",
    }
)
_PYTHON_SURFACE_METADATA_KEYS = frozenset(
    {
        "module_count",
        "public_command_count",
        "command_paths_sha256",
        "digest_encoding",
    }
)
_VERIFIER_FORBIDDEN_ADDED_PATTERNS = (
    re.compile(
        r"""(?i)["']?(?:rust_resume_allowed|resume_allowed|rust_retired"""
        r"""|feature_development_allowed|production_promotion_allowed"""
        r"""|native_counter_change_allowed|promotion_authority_change_allowed"""
        r"""|remaining71_parity_work_allowed)["']?\]?\s*(?::|=)\s*(?:True|False)\b"""
    ),
    re.compile(r"(?i)\bif\s+(?:True|False)\b"),
    re.compile(
        r"(?i)\b(?:write_text|write_bytes|open|json\.dump|shutil\."
        r"|subprocess\.|os\.system|os\.remove|os\.unlink|sys\.exit"
        r"|exec|eval)\s*\("
    ),
)
_BOUNDARY_TEST_REQUIRED_MARKERS = (
    "verify(require_full=True)",
    "full dual-engine parity not reached",
    "INCOMPLETE_CLAIM",
    "FULL_CLAIM",
)
_BOUNDARY_TEST_FORBIDDEN_ADDED_PATTERNS = (
    re.compile(
        r"(?i)\b(?:from|import)\s+(?:subprocess|socket|urllib|http|requests|httpx"
        r"|aiohttp|ftplib|smtplib|ctypes|importlib)\b"
    ),
    re.compile(
        r"(?i)\b(?:subprocess|socket|urllib|http\.client|requests|httpx|aiohttp"
        r"|ftplib|smtplib|ctypes|importlib)\s*\."
    ),
    re.compile(r"(?i)\b(?:os\.system|os\.popen|os\.exec\w*|pty\.spawn|__import__|exec|eval|compile)\s*\("),
)


def _read_revision_text(repo: Path, revision: str, path: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"{revision}:{path}"],
        cwd=repo,
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"unable to read {path} at {revision}: {proc.stderr.strip()}"
        )
    return proc.stdout


def _read_revision_json(repo: Path, revision: str, path: str) -> dict[str, Any]:
    value = json.loads(_read_revision_text(repo, revision, path))
    if not isinstance(value, dict):
        raise AssertionError(f"expected JSON object at {revision}:{path}")
    return value


def _is_plain_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_claim_truthfulness_correction(repo: Path, *, base: str, head: str) -> bool:
    """Allow only a fail-closed false FULL claim -> INCOMPLETE correction.

    Every non-claim field other than the native/bridge coverage counters must be
    unchanged, and coverage may only stay the same or shrink: native commands and
    ppm may not increase, missing commands may not decrease, bridges may not grow,
    and no new flags may appear.
    """
    try:
        before = _read_revision_json(repo, base, _DUAL_ENGINE_SURFACE)
        after = _read_revision_json(repo, head, _DUAL_ENGINE_SURFACE)
    except Exception:
        return False

    if before.get("claim") != _FALSE_FULL_PARITY_CLAIM:
        return False
    if after.get("claim") not in _TRUTHFULNESS_CORRECTION_CLAIMS:
        return False
    if set(before) != set(after):
        return False
    for key in before:
        if key not in {"claim", "rust_surface"} and before[key] != after[key]:
            return False

    before_rust = before.get("rust_surface")
    after_rust = after.get("rust_surface")
    if not isinstance(before_rust, dict) or not isinstance(after_rust, dict):
        return False
    if set(before_rust) != set(after_rust):
        return False
    for key in before_rust:
        if key not in _NATIVE_MONOTONE_KEYS and before_rust[key] != after_rust[key]:
            return False

    before_native = before_rust.get("native_public_command_count")
    after_native = after_rust.get("native_public_command_count")
    before_missing = before_rust.get("missing_native_public_command_count")
    after_missing = after_rust.get("missing_native_public_command_count")
    before_ppm = before_rust.get("native_coverage_ppm")
    after_ppm = after_rust.get("native_coverage_ppm")
    before_bridge_count = before_rust.get("python_launcher_bridge_command_count")
    after_bridge_count = after_rust.get("python_launcher_bridge_command_count")
    if not all(
        _is_plain_int(value)
        for value in (
            before_native,
            after_native,
            before_missing,
            after_missing,
            before_ppm,
            after_ppm,
            before_bridge_count,
            after_bridge_count,
        )
    ):
        return False

    before_bridge = before_rust.get("python_launcher_bridge_commands")
    after_bridge = after_rust.get("python_launcher_bridge_commands")
    before_native_commands = before_rust.get("native_public_commands")
    after_native_commands = after_rust.get("native_public_commands")
    for value in (before_bridge, after_bridge, before_native_commands, after_native_commands):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            return False
    assert isinstance(before_bridge, list) and isinstance(after_bridge, list)
    assert isinstance(before_native_commands, list) and isinstance(after_native_commands, list)
    if len(before_bridge) != before_bridge_count or len(after_bridge) != after_bridge_count:
        return False
    if (
        len(before_native_commands) != before_native
        or len(after_native_commands) != after_native
    ):
        return False

    if not (0 <= after_native <= before_native):
        return False
    if after_missing < before_missing:
        return False
    if not (0 <= after_ppm <= before_ppm):
        return False
    if not (0 <= after_bridge_count <= before_bridge_count):
        return False
    if not set(after_bridge) <= set(before_bridge):
        return False
    if not set(after_native_commands) <= set(before_native_commands):
        return False

    python_surface = before.get("python_surface")
    total = python_surface.get("public_command_count") if isinstance(python_surface, dict) else None
    if not (_is_plain_int(total) and total > 0):
        return False
    if before_missing < 0 or after_missing < 0:
        return False
    if after_missing != total - after_native:
        return False
    if before_ppm != before_native * 1_000_000 // total:
        return False
    if after_ppm != after_native * 1_000_000 // total:
        return False
    return True


def _is_verifier_truthfulness_support(repo: Path, *, base: str, head: str) -> bool:
    """Allow verifier support only when it preserves checks and adds no relaxations.

    The verifier must keep every base function/class, module-level constant, and
    raise/assert check; added executable lines must not assign boolean literals to
    freeze/promotion authority flags, add constant-condition branches, or introduce
    file writes, process execution, or exit shortcuts.
    """
    try:
        before_source = _read_revision_text(repo, base, _DUAL_ENGINE_VERIFIER)
        after_source = _read_revision_text(repo, head, _DUAL_ENGINE_VERIFIER)
    except Exception:
        return False
    if not before_source.strip() or before_source == after_source:
        return False
    try:
        before_tree = ast.parse(before_source)
        after_tree = ast.parse(after_source)
    except SyntaxError:
        return False

    def _top_level_definitions(tree: ast.Module) -> set[str]:
        return {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }

    if not _top_level_definitions(before_tree) <= _top_level_definitions(after_tree):
        return False

    def _module_assignments(tree: ast.Module) -> dict[str, str]:
        result: dict[str, str] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        result[target.id] = ast.dump(node.value)
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.value is not None
            ):
                result[node.target.id] = ast.dump(node.value)
        return result

    after_assignments = _module_assignments(after_tree)
    for name, dumped in _module_assignments(before_tree).items():
        if after_assignments.get(name) != dumped:
            return False

    after_checks = Counter(
        ast.dump(node)
        for node in ast.walk(after_tree)
        if isinstance(node, (ast.Raise, ast.Assert))
    )
    for node in ast.walk(before_tree):
        if isinstance(node, (ast.Raise, ast.Assert)):
            dumped = ast.dump(node)
            if after_checks[dumped] <= 0:
                return False
            after_checks[dumped] -= 1

    for raw in difflib.unified_diff(
        before_source.splitlines(),
        after_source.splitlines(),
        lineterm="",
        n=0,
    ):
        if not raw.startswith("+") or raw.startswith("+++"):
            continue
        line = raw[1:]
        if line.lstrip().startswith("#"):
            continue
        code = line.split("#", 1)[0]
        if any(pattern.search(code) for pattern in _VERIFIER_FORBIDDEN_ADDED_PATTERNS):
            return False
    return True


def _is_boundary_test_truthfulness_support(
    repo: Path, *, base: str, head: str
) -> bool:
    """Allow only a test-only boundary update paired with the contract correction.

    The boundary test must still parse, preserve every base test function name,
    keep asserting fail-closed require-full behavior and both claim constants,
    and add no network, dynamic-execution, or subprocess calls. Head code is
    inspected statically and never executed by the guard.
    """
    try:
        before_source = _read_revision_text(repo, base, _DUAL_ENGINE_BOUNDARY_TEST)
        after_source = _read_revision_text(repo, head, _DUAL_ENGINE_BOUNDARY_TEST)
    except Exception:
        return False
    if not before_source.strip() or before_source == after_source:
        return False
    try:
        before_tree = ast.parse(before_source)
        after_tree = ast.parse(after_source)
    except SyntaxError:
        return False

    def _test_function_names(tree: ast.Module) -> set[str]:
        return {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test")
        }

    before_tests = _test_function_names(before_tree)
    if not before_tests or not before_tests <= _test_function_names(after_tree):
        return False
    if not all(marker in after_source for marker in _BOUNDARY_TEST_REQUIRED_MARKERS):
        return False

    for raw in difflib.unified_diff(
        before_source.splitlines(),
        after_source.splitlines(),
        lineterm="",
        n=0,
    ):
        if not raw.startswith("+") or raw.startswith("+++"):
            continue
        line = raw[1:]
        if line.lstrip().startswith("#"):
            continue
        code = line.split("#", 1)[0]
        if any(pattern.search(code) for pattern in _BOUNDARY_TEST_FORBIDDEN_ADDED_PATTERNS):
            return False
    return True


def _claim_truthfulness_allowance(
    repo: Path,
    *,
    base: str,
    head: str,
    row: dict[str, str],
    changes: list[dict[str, str]],
) -> str | None:
    if row.get("status") != "M" or row.get("role") != "path":
        return None
    path = row.get("path")
    if path == _DUAL_ENGINE_SURFACE:
        if _is_claim_truthfulness_correction(repo, base=base, head=head):
            return "claim-truthfulness-correction"
        return None
    if path not in {_DUAL_ENGINE_VERIFIER, _DUAL_ENGINE_BOUNDARY_TEST}:
        return None
    contract_corrected = any(
        candidate.get("path") == _DUAL_ENGINE_SURFACE
        and candidate.get("status") == "M"
        and candidate.get("role") == "path"
        and _is_claim_truthfulness_correction(repo, base=base, head=head)
        for candidate in changes
    )
    if not contract_corrected:
        return None
    if path == _DUAL_ENGINE_VERIFIER and _is_verifier_truthfulness_support(
        repo, base=base, head=head
    ):
        return "claim-truthfulness-verifier-support"
    if path == _DUAL_ENGINE_BOUNDARY_TEST and _is_boundary_test_truthfulness_support(
        repo, base=base, head=head
    ):
        return "claim-truthfulness-boundary-test"
    return None


def _is_python_surface_metadata_sync(
    repo: Path,
    *,
    base: str,
    head: str,
    row: dict[str, str],
) -> bool:
    if (
        row.get("path") != _DUAL_ENGINE_SURFACE
        or row.get("status") != "M"
        or row.get("role") != "path"
    ):
        return False

    before = _read_revision_json(repo, base, _DUAL_ENGINE_SURFACE)
    after = _read_revision_json(repo, head, _DUAL_ENGINE_SURFACE)

    before_other = {key: value for key, value in before.items() if key != "python_surface"}
    after_other = {key: value for key, value in after.items() if key != "python_surface"}
    if before_other != after_other:
        return False

    before_python = before.get("python_surface")
    after_python = after.get("python_surface")
    if not isinstance(before_python, dict) or not isinstance(after_python, dict):
        return False

    sentinel = object()
    changed_keys = {
        key
        for key in set(before_python) | set(after_python)
        if before_python.get(key, sentinel) != after_python.get(key, sentinel)
    }
    return bool(changed_keys) and changed_keys <= _PYTHON_SURFACE_METADATA_KEYS


def verify_baseline(repo: Path, contract: dict[str, Any]) -> dict[str, Any]:
    authority = contract.get("authority") or {}
    expected = contract.get("expected") or {}
    python_authority = _read_json(repo / authority["python_authority"])
    registry = _read_json(repo / authority["capability_registry"])
    migration = _read_json(repo / authority["migration_baseline"])

    _require(python_authority.get("claim") == "PYTHON_FEATURE_DEVELOPMENT_AUTHORITY", "Python authority claim drift")
    freeze = python_authority.get("rust_freeze") or {}
    authority_expected = python_authority.get("expected") or {}
    _require(freeze.get("active") is True, "Python authority no longer freezes Rust")
    _require(freeze.get("feature_development_allowed") is False, "Rust feature development unexpectedly enabled")
    _require(freeze.get("production_promotion_allowed") is False, "Rust production promotion unexpectedly enabled")
    _require(freeze.get("native_counter_change_allowed") is False, "Rust native counter change unexpectedly enabled")
    _require(int(authority_expected.get("rust_implemented_native_routes", -1)) == int(expected["rust_implementation_coverage"]), "Rust implementation coverage drift")
    _require(int(authority_expected.get("rust_promoted_native_routes", -1)) == int(expected["rust_production_promoted"]), "Rust promoted baseline drift")
    _require(int(authority_expected.get("remaining_routes", -1)) == int(expected["remaining_parity_promotion"]), "Rust remaining baseline drift")

    python_complete = registry.get("python_complete") or {}
    _require(bool(python_complete.get("ready")) is bool(expected["python_complete"]), "Python COMPLETE readiness drift")
    _require(bool(python_complete.get("rust_resume_allowed")) is bool(expected["rust_resume_allowed"]), "Rust resume readiness drift")

    migration_baseline = migration.get("rust_baseline") or {}
    _require(int(migration_baseline.get("expected_promoted_native", -1)) == int(expected["rust_production_promoted"]), "migration promoted baseline drift")
    _require(int(migration_baseline.get("expected_remaining", -1)) == int(expected["remaining_parity_promotion"]), "migration remaining baseline drift")
    _require(int(migration_baseline.get("expected_remaining_owned", -1)) == int(expected["remaining_owned"]), "migration owned baseline drift")
    _require(int(migration_baseline.get("expected_unowned", -1)) == int(expected["unowned"]), "migration unowned baseline drift")
    _require(int(migration_baseline.get("atomic_promotion_target", -1)) == int(expected["atomic_promotion_target"]), "migration atomic target drift")
    migration_policy = migration.get("policy") or {}
    _require(migration_policy.get("no_native_counter_change_in_this_gate") is True, "migration baseline allows native counter change")
    _require(migration_policy.get("selector_ownership_is_not_behavioral_parity") is True, "migration selector/parity boundary drift")

    return {
        "python_complete": bool(python_complete.get("ready")),
        "rust_resume_allowed": bool(python_complete.get("rust_resume_allowed")),
        "implementation_coverage": int(expected["rust_implementation_coverage"]),
        "production_promoted": int(expected["rust_production_promoted"]),
        "remaining": int(expected["remaining_parity_promotion"]),
    }


def check(
    repo: Path,
    *,
    base: str,
    head: str,
    maintenance_exception: str | None = None,
    maintenance_reason: str | None = None,
) -> dict[str, Any]:
    repo = repo.resolve()
    contract = _read_json(repo / CONTRACT_RELATIVE)
    _require(contract.get("schema_version") == 1, "freeze guard schema drift")
    _require(contract.get("claim") == "RUST_FEATURE_FREEZE_ENFORCED", "freeze guard claim drift")
    _require(contract.get("strict") is True, "freeze guard must remain strict")
    baseline = verify_baseline(repo, contract)

    maintenance = contract.get("maintenance") or {}
    allowed_exceptions = list(maintenance.get("allowed_exception_types") or [])
    if maintenance_exception is not None:
        _require(maintenance_exception in allowed_exceptions, f"unknown maintenance exception: {maintenance_exception}")
        _require(bool((maintenance_reason or "").strip()), "maintenance exception requires explicit reason")

    changes = _changed_paths(repo, base, head)
    protected_changes: list[dict[str, str]] = []
    allowed_resumed_changes: list[dict[str, str]] = []
    allowed_python_surface_metadata_changes: list[dict[str, str]] = []
    allowed_claim_truthfulness_changes: list[dict[str, str]] = []
    denied_changes: list[dict[str, str]] = []
    for row in changes:
        path_class = _classify(row["path"], contract)
        if path_class is None:
            continue
        enriched = {**row, "class": path_class}
        protected_changes.append(enriched)
        if baseline["rust_resume_allowed"] and path_class in {"native", "remaining71"}:
            allowed_resumed_changes.append({**enriched, "allowance": "python-complete-rust-resume"})
            continue
        if path_class == "promotion-authority" and _is_python_surface_metadata_sync(
            repo,
            base=base,
            head=head,
            row=row,
        ):
            allowed_python_surface_metadata_changes.append(
                {**enriched, "allowance": "python-surface-metadata-sync"}
            )
            continue
        truthfulness_allowance = (
            _claim_truthfulness_allowance(
                repo,
                base=base,
                head=head,
                row=row,
                changes=changes,
            )
            if path_class == "promotion-authority"
            else None
        )
        if truthfulness_allowance is not None:
            allowed_claim_truthfulness_changes.append(
                {**enriched, "allowance": truthfulness_allowance}
            )
            continue
        if maintenance_exception is None:
            denied_changes.append(enriched)
            continue
        if path_class != "native":
            denied_changes.append(enriched)

    ok = not denied_changes
    return {
        "ok": ok,
        "schema_version": 1,
        "claim": "RUST_FEATURE_FREEZE_ENFORCED" if ok else "RUST_FEATURE_FREEZE_VIOLATION",
        "base": base,
        "head": head,
        "baseline": baseline,
        "maintenance_exception": maintenance_exception,
        "maintenance_reason_present": bool((maintenance_reason or "").strip()),
        "changed_path_count": len(changes),
        "protected_change_count": len(protected_changes),
        "allowed_resumed_change_count": len(allowed_resumed_changes),
        "allowed_python_surface_metadata_change_count": len(
            allowed_python_surface_metadata_changes
        ),
        "allowed_claim_truthfulness_change_count": len(
            allowed_claim_truthfulness_changes
        ),
        "denied_change_count": len(denied_changes),
        "protected_changes": protected_changes,
        "allowed_resumed_changes": allowed_resumed_changes,
        "allowed_python_surface_metadata_changes": allowed_python_surface_metadata_changes,
        "allowed_claim_truthfulness_changes": allowed_claim_truthfulness_changes,
        "denied_changes": denied_changes,
        "policy": (
            "Before Python COMPLETE, ordinary CI denies native, Remaining-71 parity-program, and promotion-authority changes. "
            "Python COMPLETE does not auto-resume Rust; native feature work and Remaining-71 parity work remain frozen while Rust is retired. "
            "Canonical Python public-surface metadata synchronization and fail-closed claim truthfulness corrections "
            "(a false FULL_DUAL_ENGINE_PARITY_PROVEN claim downgraded to DUAL_ENGINE_PARITY_INCOMPLETE with only unchanged or reduced native/bridge coverage, "
            "optionally paired with verifier changes that preserve existing checks and add no authority relaxation or side effects, "
            "and with the protected promotion-boundary test updated only to assert truthful incomplete/fail-closed semantics while preserving all base test names and adding no network/exec/subprocess side effects) "
            "are the only content-scoped promotion-authority exceptions; explicit maintenance exceptions never grant production promotion."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Check a Git diff against the Syntavra Rust feature-freeze policy.")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--maintenance-exception")
    parser.add_argument("--maintenance-reason")
    parser.add_argument("--out")
    args = parser.parse_args()
    try:
        report = check(
            Path(args.repo),
            base=args.base,
            head=args.head,
            maintenance_exception=args.maintenance_exception,
            maintenance_reason=args.maintenance_reason,
        )
    except Exception as exc:
        report = {"ok": False, "schema_version": 1, "claim": "RUST_FEATURE_FREEZE_GUARD_ERROR", "error": f"{type(exc).__name__}: {exc}"}
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.out:
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0 if report.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
