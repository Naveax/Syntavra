from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tools" / "verify_dual_engine_public_surface.py"
SPEC = importlib.util.spec_from_file_location("verify_dual_engine_public_surface", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def _json_command(argv: list[str]) -> Any:
    completed = subprocess.run(
        argv,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 0, {
        "argv": argv,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }
    return json.loads(completed.stdout)


def _python_engine(*arguments: str) -> Any:
    return _json_command(
        [
            sys.executable,
            "-m",
            "syntavra_runtime.engine_entry",
            "--engine",
            "python",
            *arguments,
        ]
    )


def _rust_engine(*arguments: str) -> Any:
    if shutil.which("cargo") is None:
        pytest.skip("Cargo is required for the real Rust binary differential")
    return _json_command(
        [
            "cargo",
            "run",
            "--quiet",
            "--locked",
            "--bin",
            "syntavra",
            "--",
            "--engine",
            "rust",
            *arguments,
        ]
    )


def _write_statusline_state(state_root: Path) -> None:
    state_root.mkdir(parents=True, exist_ok=True)
    (state_root / "optimization-mode.json").write_text(
        json.dumps({"mode": "review"}, separators=(",", ":")),
        encoding="utf-8",
    )
    analytics = state_root / "analytics"
    analytics.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "source": "build",
            "original_tokens": 2000,
            "visible_tokens": 500,
            "saved_tokens": 1500,
            "provider_cost_before": 1.25,
            "provider_cost_after": 0.25,
        },
        {
            "source": "cache",
            "original_tokens": 1000,
            "visible_tokens": 800,
            "saved_tokens": 200,
            "provider_cost_before": 0.5,
            "provider_cost_after": 0.4,
        },
    ]
    (analytics / "savings.jsonl").write_text(
        "\n".join(
            [
                *(json.dumps(row, separators=(",", ":")) for row in rows),
                "not-json",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def test_dual_engine_inventory_is_complete_and_fail_closed() -> None:
    result = MODULE.verify()
    assert result["ok"] is True
    assert result["claim"] == "DUAL_ENGINE_PARITY_INCOMPLETE"
    assert result["full"] is False
    assert result["inventory_state"] == "promoted"
    assert result["python"]["public_command_count"] == 245
    assert result["rust"]["module_count"] == 150
    assert result["rust"]["native_public_command_count"] == 245
    assert result["rust"]["launcher_bridge_command_count"] == 0
    assert result["rust"]["missing_native_public_command_count"] == 0
    assert result["rust"]["native_coverage_ppm"] == 1_000_000
    assert result["rust"]["implementation_complete"] is True
    assert result["python"]["surface_implemented_count"] == 245
    assert result["python"]["certified_capability_max"] == 280
    assert result["promotion"]["python_complete"] is True
    assert result["promotion"]["rust_production_promoted_count"] == 174
    assert result["promotion"]["rust_remaining_count"] == 71
    assert result["promotion"]["rust_retired"] is True
    assert result["promotion"]["rust_resume_allowed"] is False
    assert result["policy"]["hidden_fallback_forbidden"] is True
    assert result["policy"]["one_install_contains_python_and_rust"] is True


def _patched_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutate: Any,
) -> Path:
    source = ROOT / "contracts" / "engine" / "dual-engine-public-surface-v2.json"
    contract = json.loads(source.read_text(encoding="utf-8"))
    mutate(contract)
    target = tmp_path / "dual-engine-public-surface-v2.json"
    target.write_text(
        json.dumps(contract, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(MODULE, "CONTRACT", target)
    return target


def _frozen_inventory_contract(contract: dict[str, Any]) -> None:
    commands = sorted(set(MODULE.export_python_surface()["cli_commands"]))
    assert len(commands) == 245
    native = commands[: MODULE.FROZEN_NATIVE_COMMAND_COUNT]
    rust = contract["rust_surface"]
    rust["native_public_commands"] = native
    rust["native_public_command_count"] = len(native)
    rust["missing_native_public_command_count"] = len(commands) - len(native)
    rust["native_coverage_ppm"] = len(native) * 1_000_000 // len(commands)
    rust["python_launcher_bridge_commands"] = []
    rust["python_launcher_bridge_command_count"] = 0


def _override_promotion(
    monkeypatch: pytest.MonkeyPatch,
    **updates: object,
) -> None:
    state = dict(MODULE._promotion_state())
    state.update(updates)

    def patched() -> dict[str, object]:
        return dict(state)

    monkeypatch.setattr(MODULE, "_promotion_state", patched)


def test_full_claim_is_rejected_while_rust_is_retired_and_unpromoted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = MODULE.FULL_CLAIM

    _patched_contract(tmp_path, monkeypatch, mutate)
    with pytest.raises(RuntimeError) as excinfo:
        MODULE.verify()
    message = str(excinfo.value)
    assert "FULL_DUAL_ENGINE_PARITY_PROVEN is unsupported" in message
    assert "registry production promotion is 174/245 with 71 remaining" in message
    assert "Rust is retired/frozen" in message
    assert "native Rust inventory covers" not in message


def test_full_claim_is_rejected_while_rust_retired_even_if_registry_promoted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = MODULE.FULL_CLAIM

    _patched_contract(tmp_path, monkeypatch, mutate)
    _override_promotion(
        monkeypatch,
        rust_production_promoted_count=245,
        rust_remaining_count=0,
        rust_retired=True,
        rust_resume_allowed=False,
    )
    with pytest.raises(RuntimeError) as excinfo:
        MODULE.verify()
    message = str(excinfo.value)
    assert "FULL_DUAL_ENGINE_PARITY_PROVEN is unsupported" in message
    assert "registry production promotion is" not in message
    assert "Rust is retired/frozen" in message


def test_full_claim_is_rejected_while_promotion_incomplete_even_if_not_retired(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = MODULE.FULL_CLAIM

    _patched_contract(tmp_path, monkeypatch, mutate)
    _override_promotion(
        monkeypatch,
        rust_production_promoted_count=174,
        rust_remaining_count=71,
        rust_retired=False,
        rust_resume_allowed=True,
    )
    with pytest.raises(RuntimeError) as excinfo:
        MODULE.verify()
    message = str(excinfo.value)
    assert "FULL_DUAL_ENGINE_PARITY_PROVEN is unsupported" in message
    assert "registry production promotion is 174/245 with 71 remaining" in message
    assert "Rust is retired/frozen" not in message


def test_full_claim_is_accepted_only_when_fully_promoted_and_not_retired(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = MODULE.FULL_CLAIM

    _patched_contract(tmp_path, monkeypatch, mutate)
    _override_promotion(
        monkeypatch,
        rust_production_promoted_count=245,
        rust_remaining_count=0,
        rust_retired=False,
        rust_resume_allowed=True,
    )
    result = MODULE.verify(require_full=True)
    assert result["ok"] is True
    assert result["claim"] == MODULE.FULL_CLAIM
    assert result["full"] is True
    assert result["inventory_state"] == "promoted"
    assert result["rust"]["implementation_complete"] is True
    assert result["promotion"]["rust_production_promoted_count"] == 245
    assert result["promotion"]["rust_remaining_count"] == 0
    assert result["promotion"]["rust_retired"] is False
    assert result["promotion"]["rust_resume_allowed"] is True


def test_unknown_dual_engine_claim_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = "UNSUBSTANTIATED_PARITY"

    _patched_contract(tmp_path, monkeypatch, mutate)
    with pytest.raises(RuntimeError, match="incomplete dual-engine coverage must fail closed"):
        MODULE.verify()


def test_public_claim_boundary_matches_incomplete_retired_truth() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "DUAL_ENGINE_PARITY_INCOMPLETE" in readme
    assert "FULL_DUAL_ENGINE_PARITY_PROVEN" not in readme
    assert "174/245" in readme
    assert "245/245" in readme
    assert "280" in readme


def test_dual_engine_inventory_accepts_only_atomic_endpoints() -> None:
    assert MODULE._inventory_state(245, 174, 0) == "frozen"
    assert MODULE._inventory_state(245, 245, 0) == "promoted"
    for native_count, bridge_count in [
        (175, 0),
        (200, 0),
        (244, 0),
        (174, 1),
        (245, 1),
    ]:
        with pytest.raises(RuntimeError, match="dual-engine inventory must remain atomic"):
            MODULE._inventory_state(245, native_count, bridge_count)
    with pytest.raises(RuntimeError, match="public command count drift"):
        MODULE._inventory_state(244, 174, 0)


def test_frozen_inventory_endpoint_is_allowed_with_incomplete_claim_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = MODULE.INCOMPLETE_CLAIM
        _frozen_inventory_contract(contract)

    target = _patched_contract(tmp_path, monkeypatch, mutate)
    result = MODULE.verify()
    assert result["ok"] is True
    assert result["claim"] == MODULE.INCOMPLETE_CLAIM
    assert result["full"] is False
    assert result["inventory_state"] == "frozen"
    assert result["rust"]["native_public_command_count"] == 174
    assert result["rust"]["launcher_bridge_command_count"] == 0
    assert result["rust"]["missing_native_public_command_count"] == 71
    assert result["rust"]["native_coverage_ppm"] == 710_204
    assert result["rust"]["implementation_complete"] is False
    assert result["promotion"]["rust_production_promoted_count"] == 174
    assert result["promotion"]["rust_remaining_count"] == 71
    assert result["promotion"]["rust_retired"] is True
    with pytest.raises(RuntimeError, match="full dual-engine parity not reached") as excinfo:
        MODULE.verify(require_full=True)
    assert "native=174/245" in str(excinfo.value)

    contract = json.loads(target.read_text(encoding="utf-8"))
    contract["claim"] = MODULE.FULL_CLAIM
    target.write_text(json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError) as full_error:
        MODULE.verify()
    message = str(full_error.value)
    assert "FULL_DUAL_ENGINE_PARITY_PROVEN is unsupported" in message
    assert "native Rust inventory covers 174/245 public commands (71 missing)" in message
    assert "registry production promotion is 174/245 with 71 remaining" in message
    assert "Rust is retired/frozen" in message


def test_inconsistent_inventory_contracts_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def native_counter_drift(contract: dict[str, Any]) -> None:
        contract["rust_surface"]["native_public_command_count"] = 246

    _patched_contract(tmp_path, monkeypatch, native_counter_drift)
    with pytest.raises(RuntimeError, match="Rust public surface drift for native_public_command_count"):
        MODULE.verify()

    def missing_counter_drift(contract: dict[str, Any]) -> None:
        contract["rust_surface"]["missing_native_public_command_count"] = 5

    _patched_contract(tmp_path, monkeypatch, missing_counter_drift)
    with pytest.raises(
        RuntimeError,
        match="Rust public surface drift for missing_native_public_command_count",
    ):
        MODULE.verify()

    def coverage_ppm_drift(contract: dict[str, Any]) -> None:
        contract["rust_surface"]["native_coverage_ppm"] = 999_999

    _patched_contract(tmp_path, monkeypatch, coverage_ppm_drift)
    with pytest.raises(RuntimeError, match="Rust public surface drift for native_coverage_ppm"):
        MODULE.verify()

    def truncated_inventory_list(contract: dict[str, Any]) -> None:
        rust = contract["rust_surface"]
        rust["native_public_commands"] = rust["native_public_commands"][:174]

    _patched_contract(tmp_path, monkeypatch, truncated_inventory_list)
    with pytest.raises(RuntimeError, match="Rust public surface drift for native_public_command_count"):
        MODULE.verify()

    def unsorted_inventory(contract: dict[str, Any]) -> None:
        native = contract["rust_surface"]["native_public_commands"]
        native[0], native[1] = native[1], native[0]

    _patched_contract(tmp_path, monkeypatch, unsorted_inventory)
    with pytest.raises(RuntimeError, match="sorted and unique"):
        MODULE.verify()

    def python_digest_drift(contract: dict[str, Any]) -> None:
        contract["python_surface"]["command_paths_sha256"] = "0" * 64

    _patched_contract(tmp_path, monkeypatch, python_digest_drift)
    with pytest.raises(RuntimeError, match="Python public surface drift for command_paths_sha256"):
        MODULE.verify()


def test_promotion_exceeding_implementation_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = MODULE.INCOMPLETE_CLAIM
        _frozen_inventory_contract(contract)

    _patched_contract(tmp_path, monkeypatch, mutate)
    _override_promotion(
        monkeypatch,
        rust_production_promoted_count=200,
        rust_remaining_count=45,
        rust_retired=True,
        rust_resume_allowed=False,
    )
    with pytest.raises(RuntimeError, match="exceeds native Rust implementation inventory"):
        MODULE.verify()


def test_promotion_partition_drift_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mutate(contract: dict[str, Any]) -> None:
        contract["claim"] = MODULE.INCOMPLETE_CLAIM

    _patched_contract(tmp_path, monkeypatch, mutate)
    _override_promotion(
        monkeypatch,
        rust_production_promoted_count=200,
        rust_remaining_count=0,
        rust_retired=True,
        rust_resume_allowed=False,
    )
    with pytest.raises(RuntimeError, match="does not partition the public surface"):
        MODULE.verify()


def test_require_full_reports_honest_promotion_and_retirement_gap() -> None:
    with pytest.raises(RuntimeError) as excinfo:
        MODULE.verify(require_full=True)
    message = str(excinfo.value)
    assert "full dual-engine parity not reached" in message
    assert "implementation=245/245" in message
    assert "promoted=174/245" in message
    assert "remaining=71" in message
    assert "rust_retired=true" in message


def test_native_version_matches_python_exactly() -> None:
    assert _rust_engine("version") == _python_engine("version")


def test_native_context_stress_matches_python_exactly() -> None:
    assert _rust_engine("context-stress") == _python_engine("context-stress")


def test_native_context_stress_custom_window_matches_python_exactly() -> None:
    arguments = (
        "context-stress",
        "--budget",
        "1024",
        "--max-tier",
        "256000",
    )
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_context_stress_empty_tiers_matches_exit_code() -> None:
    if shutil.which("cargo") is None:
        pytest.skip("Cargo is required for the real Rust binary differential")
    arguments = ("context-stress", "--max-tier", "-1")
    python_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "syntavra_runtime.engine_entry",
            "--engine",
            "python",
            *arguments,
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    rust_result = subprocess.run(
        [
            "cargo",
            "run",
            "--quiet",
            "--locked",
            "--bin",
            "syntavra",
            "--",
            "--engine",
            "rust",
            *arguments,
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert python_result.returncode == 3, python_result.stderr
    assert rust_result.returncode == 3, rust_result.stderr
    assert json.loads(rust_result.stdout) == json.loads(python_result.stdout)


def test_native_migration_plan_matches_python_exactly(tmp_path: Path) -> None:
    arguments = (
        "--project",
        str(tmp_path),
        "migrate",
        "plan",
        "state/missing.sqlite3",
    )
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_pipeline_description_matches_python_exactly() -> None:
    assert _rust_engine("pipeline", "describe") == _python_engine("pipeline", "describe")


def test_native_plugin_inventory_matches_python_exactly() -> None:
    assert _rust_engine("plugins", "list") == _python_engine("plugins", "list")


def test_native_empty_scheduler_stats_matches_python_exactly(tmp_path: Path) -> None:
    arguments = ("--state-root", str(tmp_path / "state"), "scheduler", "stats")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_empty_scheduler_list_matches_python_exactly(tmp_path: Path) -> None:
    arguments = (
        "--state-root",
        str(tmp_path / "state"),
        "scheduler",
        "list",
        "--state",
        "queued",
        "--limit",
        "7",
    )
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_empty_telemetry_metrics_matches_python_exactly() -> None:
    assert _rust_engine("telemetry", "metrics") == _python_engine("telemetry", "metrics")


def test_native_proof_status_matches_python_exactly() -> None:
    arguments = ("proof", "status")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_prove_plan_matches_python_exactly() -> None:
    arguments = ("prove", "plan")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_cache_amortization_matches_python_exactly() -> None:
    arguments = (
        "run",
        "cache-amortize",
        "--write",
        "100",
        "--read",
        "0",
        "--uncached",
        "1000",
        "--requests",
        "1",
    )
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_empty_cache_health_matches_python_exactly(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    arguments = ("--state-root", str(state_root), "run", "cache-health")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_empty_statusline_matches_python_exactly(tmp_path: Path) -> None:
    arguments = ("--state-root", str(tmp_path / "state"), "run", "statusline")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_populated_statusline_matches_python_exactly(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    _write_statusline_state(state_root)
    arguments = ("--state-root", str(state_root), "run", "statusline")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_verbose_statusline_matches_python_exactly(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    _write_statusline_state(state_root)
    arguments = (
        "--state-root",
        str(state_root),
        "run",
        "statusline",
        "--verbose",
    )
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_provider_route_matches_python_exactly(tmp_path: Path) -> None:
    candidates = [
        {
            "provider": "openai",
            "model": "gpt-x",
            "quality": 0.9,
            "quota_remaining": 0.8,
            "latency_ms": 100.0,
            "subscription": True,
            "priority": 4,
            "max_complexity": "reasoning",
            "context_window": 200000,
        },
        {
            "provider": "local",
            "model": "qwen",
            "quality": 0.7,
            "quota_remaining": 1.0,
            "latency_ms": 30.0,
            "priority": 1,
            "max_complexity": "complex",
            "context_window": 64000,
        },
    ]
    candidate_path = tmp_path / "provider-candidates.json"
    candidate_path.write_text(
        json.dumps(candidates, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    arguments = (
        "run",
        "provider-route",
        "architecture migration proof",
        str(candidate_path),
        "--changed-files",
        "9",
        "--tokens",
        "20000",
    )
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_delegate_matches_python_exactly() -> None:
    arguments = (
        "run",
        "delegate",
        "Implement the API layer. Verify coverage and benchmark results. Audit security permissions. Update database migration and memory index.",
        "--context-path",
        "src/lib.rs",
        "--context-path",
        "tests/runtime",
        "--max-tasks",
        "4",
    )
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_delegate_small_task_matches_python_exactly() -> None:
    arguments = ("run", "delegate", "Rename the variable carefully.")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_read_route_matches_python_exactly() -> None:
    arguments = ("run", "route", "syntavra.output.search")
    assert _rust_engine(*arguments) == _python_engine(*arguments)


def test_native_denied_route_matches_python_output_and_exit_code() -> None:
    if shutil.which("cargo") is None:
        pytest.skip("Cargo is required for the real Rust binary differential")
    arguments = ("run", "route", "host.shell", "--profile", "audit")
    python_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "syntavra_runtime.engine_entry",
            "--engine",
            "python",
            *arguments,
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    rust_result = subprocess.run(
        [
            "cargo",
            "run",
            "--quiet",
            "--locked",
            "--bin",
            "syntavra",
            "--",
            "--engine",
            "rust",
            *arguments,
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert python_result.returncode == 5, python_result.stderr
    assert rust_result.returncode == 5, rust_result.stderr
    assert json.loads(rust_result.stdout) == json.loads(python_result.stdout)
