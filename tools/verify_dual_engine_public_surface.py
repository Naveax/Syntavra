#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from export_python_surface import export_surface as export_python_surface
from export_rust_surface import export_surface as export_rust_surface

CONTRACT = ROOT / "contracts" / "engine" / "dual-engine-public-surface-v2.json"
FREEZE_GUARD_CONTRACT = ROOT / "contracts" / "python" / "rust-feature-freeze-guard-v1.json"
CAPABILITY_REGISTRY = ROOT / "contracts" / "python" / "capability-completeness-registry-v1.json"
PYTHON_AUTHORITY = ROOT / "contracts" / "python" / "python-authority-v1.json"
MIGRATION_MATRIX = ROOT / "contracts" / "engine" / "phase2-rust-migration-matrix-v1.json"
POST_COMPLETION_CERTIFICATE = (
    ROOT / "contracts" / "python" / "python-post-completion-280-certificate-v1.json"
)
FULL_CLAIM = "FULL_DUAL_ENGINE_PARITY_PROVEN"
INCOMPLETE_CLAIM = "DUAL_ENGINE_PARITY_INCOMPLETE"
EXPECTED_PUBLIC_COMMAND_COUNT = 245
FROZEN_NATIVE_COMMAND_COUNT = 174
FROZEN_BRIDGE_COMMAND_COUNT = 0
PROMOTED_NATIVE_COMMAND_COUNT = 245
PROMOTED_BRIDGE_COMMAND_COUNT = 0


def _command_digest(commands: list[str]) -> str:
    payload = json.dumps(
        commands,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _inventory_state(total: int, native_count: int, bridge_count: int) -> str:
    if total != EXPECTED_PUBLIC_COMMAND_COUNT:
        raise RuntimeError(
            "dual-engine public command count drift: "
            f"expected {EXPECTED_PUBLIC_COMMAND_COUNT}, got {total}"
        )
    if (native_count, bridge_count) == (
        FROZEN_NATIVE_COMMAND_COUNT,
        FROZEN_BRIDGE_COMMAND_COUNT,
    ):
        return "frozen"
    if (native_count, bridge_count) == (
        PROMOTED_NATIVE_COMMAND_COUNT,
        PROMOTED_BRIDGE_COMMAND_COUNT,
    ):
        return "promoted"
    raise RuntimeError(
        "dual-engine inventory must remain atomic: "
        f"native={native_count}, bridged={bridge_count}; accepted states are "
        f"{FROZEN_NATIVE_COMMAND_COUNT}/{FROZEN_BRIDGE_COMMAND_COUNT} or "
        f"{PROMOTED_NATIVE_COMMAND_COUNT}/{PROMOTED_BRIDGE_COMMAND_COUNT}"
    )


def _load_json(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeError(f"required authority contract is missing: {path.name}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"authority contract must be a JSON object: {path.name}")
    return value


def _promotion_state() -> dict[str, object]:
    """Derive Rust production-promotion/retirement state from canonical registries.

    Implementation coverage and production promotion are separate facts: the
    Rust implementation inventory can cover the whole public surface while
    promotion remains frozen below it and Rust stays retired.
    """

    freeze = _load_json(FREEZE_GUARD_CONTRACT)
    registry = _load_json(CAPABILITY_REGISTRY)
    authority = _load_json(PYTHON_AUTHORITY)
    migration = _load_json(MIGRATION_MATRIX)
    certificate = _load_json(POST_COMPLETION_CERTIFICATE)

    freeze_expected = freeze.get("expected")
    freeze_policy = freeze.get("policy")
    freeze_post = freeze.get("post_python_complete")
    complete = registry.get("python_complete")
    authority_expected = authority.get("expected")
    rust_baseline = migration.get("rust_baseline")
    python_reference = migration.get("python_reference")
    containers = (
        freeze_expected,
        freeze_policy,
        freeze_post,
        complete,
        authority_expected,
        rust_baseline,
        python_reference,
    )
    if not all(isinstance(item, dict) for item in containers):
        raise RuntimeError("Rust promotion/retirement authority contracts are incomplete")
    assert isinstance(freeze_expected, dict)
    assert isinstance(freeze_policy, dict)
    assert isinstance(freeze_post, dict)
    assert isinstance(complete, dict)
    assert isinstance(authority_expected, dict)
    assert isinstance(rust_baseline, dict)
    assert isinstance(python_reference, dict)

    for container, key, label in (
        (freeze_expected, "rust_resume_allowed", "freeze guard expected.rust_resume_allowed"),
        (complete, "rust_resume_allowed", "capability registry python_complete.rust_resume_allowed"),
        (freeze_policy, "rust_retired", "freeze guard policy.rust_retired"),
        (freeze_post, "rust_retired", "freeze guard post_python_complete.rust_retired"),
        (complete, "rust_retired", "capability registry python_complete.rust_retired"),
    ):
        if key not in container:
            raise RuntimeError(f"Rust retirement state is missing: {label}")

    try:
        promoted = int(freeze_expected["rust_production_promoted"])
        remaining = int(freeze_expected["remaining_parity_promotion"])
        implementation_coverage = int(freeze_expected["rust_implementation_coverage"])
        total = int(python_reference["expected_public_route_count"])
        atomic_target = int(rust_baseline["atomic_promotion_target"])
        migration_promoted = int(rust_baseline["expected_promoted_native"])
        migration_remaining = int(rust_baseline["expected_remaining"])
        authority_promoted = int(authority_expected["rust_promoted_native_routes"])
        authority_remaining = int(authority_expected["remaining_routes"])
        authority_implemented = int(authority_expected["rust_implemented_native_routes"])
        authority_implementation_missing = int(
            authority_expected["rust_implementation_missing_routes"]
        )
        authority_public_routes = int(authority_expected["public_routes"])
        authority_python_owners = int(authority_expected["python_execution_owners"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(
            "Rust promotion/retirement authority contracts are missing required counts"
        ) from exc

    if total != EXPECTED_PUBLIC_COMMAND_COUNT or authority_public_routes != total:
        raise RuntimeError(
            "public command count authority drift across contracts: "
            f"expected {EXPECTED_PUBLIC_COMMAND_COUNT}, got {total} and {authority_public_routes}"
        )
    if atomic_target != total or promoted + remaining != total:
        raise RuntimeError("Rust promotion baseline does not partition the public surface")
    if (migration_promoted, migration_remaining) != (promoted, remaining):
        raise RuntimeError("Rust promotion baseline drift between freeze guard and migration matrix")
    if (authority_promoted, authority_remaining) != (promoted, remaining):
        raise RuntimeError("Rust promotion baseline drift between freeze guard and Python authority")
    if implementation_coverage != total:
        raise RuntimeError("Rust implementation coverage baseline drift")
    if (
        authority_implemented != implementation_coverage
        or authority_implementation_missing != total - implementation_coverage
    ):
        raise RuntimeError(
            "Rust implementation inventory drift between freeze guard and Python authority"
        )
    if authority_python_owners != total:
        raise RuntimeError("Python executable surface authority drift")

    certified_numbers = certificate.get("certified_numbers")
    if (
        certificate.get("claim") != "PYTHON_POST_COMPLETION_280_CERTIFIED"
        or not isinstance(certified_numbers, list)
        or not certified_numbers
    ):
        raise RuntimeError("Python post-completion 280 certification is missing or drifted")
    try:
        certified_through = max(int(number) for number in certified_numbers)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Python post-completion certification numbers are invalid") from exc
    if certified_through != 280:
        raise RuntimeError(
            f"Python post-completion certification drift: expected 280, got {certified_through}"
        )

    rust_retired = (
        bool(freeze_policy["rust_retired"])
        and bool(freeze_post["rust_retired"])
        and bool(complete["rust_retired"])
    )
    rust_resume_allowed = bool(freeze_expected["rust_resume_allowed"]) or bool(
        complete["rust_resume_allowed"]
    )
    if rust_retired and rust_resume_allowed:
        raise RuntimeError("Rust retirement state is inconsistent with resume authority")

    return {
        "python_complete": bool(complete.get("ready")),
        "python_surface_implemented_count": total,
        "python_certified_capability_max": certified_through,
        "rust_production_promoted_count": promoted,
        "rust_remaining_count": remaining,
        "rust_implementation_coverage_count": implementation_coverage,
        "rust_retired": rust_retired,
        "rust_resume_allowed": rust_resume_allowed,
        "atomic_promotion_target": atomic_target,
        "expected_public_command_count": total,
    }


def verify(*, require_full: bool = False) -> dict[str, object]:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    python_surface = export_python_surface()
    rust_surface = export_rust_surface()

    if contract.get("schema_version") != 2:
        raise RuntimeError("dual-engine contract schema must be 2")
    if contract.get("product") != "Syntavra":
        raise RuntimeError("dual-engine contract product mismatch")
    if contract.get("product_version") != "0.0.1":
        raise RuntimeError("product version must remain 0.0.1")
    if contract.get("release_channel") != "pre-release":
        raise RuntimeError("release channel must remain pre-release")

    commands = list(python_surface.get("cli_commands", []))
    python_row = contract.get("python_surface")
    rust_row = contract.get("rust_surface")
    if not isinstance(python_row, dict) or not isinstance(rust_row, dict):
        raise RuntimeError("dual-engine surface summaries are missing")

    expected_python = {
        "module_count": python_surface["module_count"],
        "public_command_count": len(commands),
        "command_paths_sha256": _command_digest(commands),
        "digest_encoding": "canonical-json-array-utf8",
    }
    for key, value in expected_python.items():
        if python_row.get(key) != value:
            raise RuntimeError(
                f"Python public surface drift for {key}: expected {value!r}, got {python_row.get(key)!r}"
            )

    native = rust_row.get("native_public_commands")
    bridged = rust_row.get("python_launcher_bridge_commands")
    if not isinstance(native, list) or not all(isinstance(value, str) for value in native):
        raise RuntimeError("native Rust command inventory is invalid")
    if not isinstance(bridged, list) or not all(isinstance(value, str) for value in bridged):
        raise RuntimeError("Python-launcher bridge inventory is invalid")
    if native != sorted(set(native)):
        raise RuntimeError("native Rust command inventory must be sorted and unique")
    if bridged != sorted(set(bridged)):
        raise RuntimeError("bridge command inventory must be sorted and unique")

    command_set = set(commands)
    native_set = set(native)
    bridge_set = set(bridged)
    if native_set - command_set:
        raise RuntimeError(f"unknown native Rust commands: {sorted(native_set - command_set)!r}")
    if bridge_set - command_set:
        raise RuntimeError(f"unknown bridge commands: {sorted(bridge_set - command_set)!r}")
    if native_set & bridge_set:
        raise RuntimeError("native and bridge command inventories overlap")

    total = len(commands)
    native_count = len(native)
    bridge_count = len(bridged)
    inventory_state = _inventory_state(total, native_count, bridge_count)
    missing_set = command_set - native_set
    if inventory_state == "frozen":
        if bridge_set:
            raise RuntimeError("frozen Remaining-71 state must not use a Python launcher bridge")
        if len(missing_set) != total - FROZEN_NATIVE_COMMAND_COUNT:
            raise RuntimeError("frozen Remaining-71 identity count drift")
    else:
        if native_set != command_set or bridge_set:
            raise RuntimeError("promoted dual-engine state must be the exact Python public set with zero bridge")

    expected_rust = {
        "module_count": rust_surface["module_count"],
        "native_public_command_count": native_count,
        "python_launcher_bridge_command_count": bridge_count,
        "missing_native_public_command_count": total - native_count,
        "native_coverage_ppm": native_count * 1_000_000 // total,
    }
    for key, value in expected_rust.items():
        if rust_row.get(key) != value:
            raise RuntimeError(
                f"Rust public surface drift for {key}: expected {value!r}, got {rust_row.get(key)!r}"
            )

    promotion = _promotion_state()
    if int(promotion["expected_public_command_count"]) != total:
        raise RuntimeError("authority public command count drift")
    promoted = int(promotion["rust_production_promoted_count"])
    remaining = int(promotion["rust_remaining_count"])
    rust_retired = bool(promotion["rust_retired"])
    implementation_complete = inventory_state == "promoted"
    missing_count = total - native_count

    if promoted < 0 or remaining < 0 or promoted > total or promoted + remaining != total:
        raise RuntimeError("registry production promotion does not partition the public surface")
    if promoted > native_count:
        raise RuntimeError(
            f"registry production promotion ({promoted}) exceeds native Rust "
            f"implementation inventory ({native_count})"
        )
    if missing_count > remaining:
        raise RuntimeError(
            f"contract missing native Rust routes ({missing_count}) exceed "
            f"registry remaining promotion routes ({remaining})"
        )

    registry_allows_full = promoted >= total and remaining == 0 and not rust_retired
    parity_reached = implementation_complete and registry_allows_full
    claim = contract.get("claim")

    if claim not in (FULL_CLAIM, INCOMPLETE_CLAIM):
        raise RuntimeError("incomplete dual-engine coverage must fail closed")

    if claim == FULL_CLAIM:
        unsupported: list[str] = []
        if not implementation_complete:
            unsupported.append(
                f"native Rust inventory covers {native_count}/{total} public commands "
                f"({total - native_count} missing)"
            )
        if promoted < total or remaining != 0:
            unsupported.append(
                f"registry production promotion is {promoted}/{total} with {remaining} remaining"
            )
        if rust_retired:
            unsupported.append("Rust is retired/frozen")
        if unsupported:
            raise RuntimeError(
                "FULL_DUAL_ENGINE_PARITY_PROVEN is unsupported: " + "; ".join(unsupported)
            )

    if parity_reached and claim != FULL_CLAIM:
        raise RuntimeError("complete dual-engine coverage must carry the full claim")

    full = parity_reached and claim == FULL_CLAIM
    if require_full and not full:
        if not implementation_complete:
            raise RuntimeError(
                f"full dual-engine parity not reached: native={native_count}/{total}, "
                f"bridged={bridge_count}, missing_native={total - native_count}"
            )
        raise RuntimeError(
            f"full dual-engine parity not reached: implementation={native_count}/{total}, "
            f"promoted={promoted}/{total}, remaining={remaining}, "
            f"rust_retired={str(rust_retired).lower()}"
        )

    return {
        "ok": True,
        "claim": claim,
        "full": full,
        "inventory_state": inventory_state,
        "python": {
            "module_count": python_surface["module_count"],
            "public_command_count": total,
            "surface_implemented_count": promotion["python_surface_implemented_count"],
            "certified_capability_max": promotion["python_certified_capability_max"],
            "command_paths_sha256": _command_digest(commands),
        },
        "rust": {
            "module_count": rust_surface["module_count"],
            "native_public_command_count": native_count,
            "launcher_bridge_command_count": bridge_count,
            "missing_native_public_command_count": total - native_count,
            "native_coverage_ppm": native_count * 1_000_000 // total,
            "implementation_complete": implementation_complete,
        },
        "promotion": {
            "python_complete": promotion["python_complete"],
            "rust_production_promoted_count": promoted,
            "rust_remaining_count": remaining,
            "rust_retired": rust_retired,
            "rust_resume_allowed": promotion["rust_resume_allowed"],
        },
        "policy": contract["policy"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Verify the Python/Rust public command inventory and the Rust "
            "retirement/promotion claim boundary."
        )
    )
    parser.add_argument(
        "--require-full",
        action="store_true",
        help=(
            "fail unless every Python public command is independently native in Rust, "
            "production-promoted, and Rust is not retired"
        ),
    )
    args = parser.parse_args()
    print(json.dumps(verify(require_full=args.require_full), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
