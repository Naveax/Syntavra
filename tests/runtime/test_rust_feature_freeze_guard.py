from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.check_rust_feature_freeze import _classify, check, verify_baseline
from tools.certify_rust_feature_freeze_guard import certify

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contracts/python/rust-feature-freeze-guard-v1.json"
DUAL_ENGINE_PATH = "contracts/engine/dual-engine-public-surface-v2.json"
VERIFIER_PATH = "tools/verify_dual_engine_public_surface.py"
BOUNDARY_TEST_PATH = "tests/runtime/test_dual_engine_promotion_boundary.py"


class RustFeatureFreezeGuardTests(unittest.TestCase):
    VERIFIER_BEFORE = '''\
from __future__ import annotations

FULL_CLAIM = "FULL_DUAL_ENGINE_PARITY_PROVEN"
INCOMPLETE_CLAIM = "DUAL_ENGINE_PARITY_INCOMPLETE"


def verify(*, require_full: bool = False) -> dict[str, object]:
    claim = "DUAL_ENGINE_PARITY_INCOMPLETE"
    if claim == FULL_CLAIM:
        raise RuntimeError("FULL_DUAL_ENGINE_PARITY_PROVEN is unsupported")
    if require_full:
        raise RuntimeError("full dual-engine parity not reached")
    return {"ok": True, "claim": claim}
'''

    VERIFIER_AFTER = '''\
from __future__ import annotations

FULL_CLAIM = "FULL_DUAL_ENGINE_PARITY_PROVEN"
INCOMPLETE_CLAIM = "DUAL_ENGINE_PARITY_INCOMPLETE"


def _reject_full(claim: str) -> None:
    if claim == FULL_CLAIM:
        raise RuntimeError("FULL_DUAL_ENGINE_PARITY_PROVEN is unsupported")


def verify(*, require_full: bool = False) -> dict[str, object]:
    claim = "DUAL_ENGINE_PARITY_INCOMPLETE"
    _reject_full(claim)
    if claim != INCOMPLETE_CLAIM:
        raise RuntimeError("incomplete dual-engine coverage must fail closed")
    if require_full:
        raise RuntimeError("full dual-engine parity not reached")
    return {"ok": True, "claim": claim, "full": False}
'''

    BOUNDARY_TEST_BEFORE = '''\
from __future__ import annotations

import unittest

from tools import verify_dual_engine_public_surface as surface


class DualEnginePromotionBoundaryTests(unittest.TestCase):
    def test_current_contract_is_one_atomic_endpoint(self) -> None:
        result = surface.verify()
        self.assertTrue(result["ok"])

    def test_inventory_state_accepts_only_atomic_endpoints(self) -> None:
        self.assertEqual(surface._inventory_state(245, 174, 0), "frozen")

    def test_require_full_remains_fail_closed_until_promotion(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "full dual-engine parity not reached"):
            surface.verify(require_full=True)
'''

    BOUNDARY_TEST_AFTER = '''\
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import verify_dual_engine_public_surface as surface


class DualEnginePromotionBoundaryTests(unittest.TestCase):
    def test_current_contract_is_one_atomic_endpoint(self) -> None:
        result = surface.verify()
        self.assertEqual(result["claim"], surface.INCOMPLETE_CLAIM)
        self.assertFalse(result["full"])

    def test_inventory_state_accepts_only_atomic_endpoints(self) -> None:
        self.assertEqual(surface._inventory_state(245, 245, 0), "promoted")

    def test_require_full_remains_fail_closed_until_promotion(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "full dual-engine parity not reached"):
            surface.verify(require_full=True)

    def test_genuinely_promoted_and_active_rust_satisfies_full_claim(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            contract = json.loads(surface.CONTRACT.read_text(encoding="utf-8"))
            contract["claim"] = surface.FULL_CLAIM
            path = Path(directory) / "contract.json"
            path.write_text(json.dumps(contract), encoding="utf-8")
            self.assertTrue(path.is_file())
'''

    def _contract(self) -> dict:
        return json.loads(CONTRACT.read_text(encoding="utf-8"))

    def _dual_engine_contract(
        self,
        *,
        claim: str,
        native_count: int = 174,
        total: int = 245,
        missing_count: int | None = None,
        coverage_ppm: int | None = None,
        bridge_commands: list[str] | None = None,
        bridge_count: int | None = None,
        extra_rust: dict | None = None,
        extra_top: dict | None = None,
    ) -> dict:
        bridges = list(bridge_commands or [])
        if missing_count is None:
            missing_count = total - native_count
        if coverage_ppm is None:
            coverage_ppm = native_count * 1_000_000 // total
        if bridge_count is None:
            bridge_count = len(bridges)
        rust_surface: dict = {
            "missing_native_public_command_count": missing_count,
            "module_count": 150,
            "native_coverage_ppm": coverage_ppm,
            "native_public_command_count": native_count,
            "native_public_commands": [f"cmd {index:03d}" for index in range(native_count)],
            "python_launcher_bridge_command_count": bridge_count,
            "python_launcher_bridge_commands": bridges,
        }
        rust_surface.update(extra_rust or {})
        payload: dict = {
            "claim": claim,
            "goal": "FULL_DUAL_ENGINE_PARITY",
            "policy": {
                "full_claim_requires_every_public_command_native_in_both_engines": True,
                "hidden_fallback_forbidden": True,
                "one_install_contains_python_and_rust": True,
                "python_must_remain_independently_runnable": True,
                "rust_must_not_invoke_python": True,
                "user_selects_engine": True,
            },
            "product": "Syntavra",
            "product_version": "0.0.1",
            "python_surface": {
                "command_paths_sha256": "a" * 64,
                "digest_encoding": "canonical-json-array-utf8",
                "module_count": 220,
                "public_command_count": total,
            },
            "release_channel": "pre-release",
            "rust_surface": rust_surface,
            "schema_version": 2,
        }
        payload.update(extra_top or {})
        return payload

    def test_contract_keeps_python_first_rust_boundaries_closed(self) -> None:
        contract = self._contract()
        self.assertEqual(contract["claim"], "RUST_FEATURE_FREEZE_ENFORCED")
        self.assertTrue(contract["strict"])
        self.assertFalse(contract["policy"]["rust_feature_development_allowed"])
        self.assertFalse(contract["policy"]["rust_production_promotion_allowed"])
        self.assertFalse(contract["policy"]["native_counter_change_allowed"])
        self.assertFalse(contract["policy"]["remaining71_parity_work_allowed"])
        self.assertFalse(contract["policy"]["promotion_authority_change_allowed"])
        self.assertFalse(contract["post_python_complete"]["rust_feature_development_allowed"])
        self.assertFalse(contract["post_python_complete"]["remaining71_parity_work_allowed"])
        self.assertFalse(contract["post_python_complete"]["rust_production_promotion_allowed"])
        self.assertFalse(contract["post_python_complete"]["native_counter_change_allowed"])
        self.assertFalse(contract["post_python_complete"]["promotion_authority_change_allowed"])
        self.assertEqual(contract["expected"]["rust_implementation_coverage"], 245)
        self.assertEqual(contract["expected"]["rust_production_promoted"], 174)
        self.assertEqual(contract["expected"]["remaining_parity_promotion"], 71)
        self.assertTrue(contract["expected"]["python_complete"])
        self.assertFalse(contract["expected"]["rust_resume_allowed"])

    def test_protected_path_classes_are_explicit(self) -> None:
        contract = self._contract()
        self.assertEqual(_classify("native/syntavra-native/src/main.rs", contract), "native")
        self.assertEqual(_classify(".github/workflows/remaining71-agent-differential.yml", contract), "remaining71")
        self.assertEqual(_classify("tools/validate_remaining71_agent_differential.py", contract), "remaining71")
        self.assertEqual(_classify("contracts/engine/phase2-rust-migration-matrix-v1.json", contract), "promotion-authority")
        self.assertEqual(_classify("contracts/engine/dual-engine-public-surface-v2.json", contract), "promotion-authority")
        self.assertIsNone(_classify("syntavra_runtime/context_pack.py", contract))

    def test_baseline_is_174_promoted_71_remaining_and_resume_closed(self) -> None:
        baseline = verify_baseline(ROOT, self._contract())
        self.assertEqual(baseline["implementation_coverage"], 245)
        self.assertEqual(baseline["production_promoted"], 174)
        self.assertEqual(baseline["remaining"], 71)
        self.assertTrue(baseline["python_complete"])
        self.assertFalse(baseline["rust_resume_allowed"])

    def test_python_complete_does_not_auto_resume_native_feature_change(self) -> None:
        changed = [{"status": "M", "path": "native/syntavra-native/src/main.rs", "role": "path"}]
        with patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed):
            report = check(ROOT, base="base", head="head")
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_resumed_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["class"], "native")

    def test_explicit_security_exception_may_admit_native_only_repair(self) -> None:
        changed = [{"status": "M", "path": "native/syntavra-native/src/main.rs", "role": "path"}]
        with patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed):
            report = check(
                ROOT,
                base="base",
                head="head",
                maintenance_exception="security",
                maintenance_reason="repair a reviewed native security defect without changing promotion authority",
            )
        self.assertTrue(report["ok"])
        self.assertEqual(report["protected_change_count"], 1)
        self.assertEqual(report["denied_change_count"], 0)

    def test_python_surface_metadata_sync_is_narrowly_allowed(self) -> None:
        path = "contracts/engine/dual-engine-public-surface-v2.json"
        changed = [{"status": "M", "path": path, "role": "path"}]
        before = {
            "claim": "FULL_DUAL_ENGINE_PARITY_PROVEN",
            "python_surface": {
                "module_count": 198,
                "public_command_count": 245,
                "command_paths_sha256": "a" * 64,
                "digest_encoding": "canonical-json-array-utf8",
            },
            "rust_surface": {"native_public_command_count": 245},
        }
        after = {
            **before,
            "python_surface": {
                **before["python_surface"],
                "module_count": 206,
            },
        }
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertTrue(report["ok"])
        self.assertEqual(report["protected_change_count"], 1)
        self.assertEqual(report["allowed_python_surface_metadata_change_count"], 1)
        self.assertEqual(report["denied_change_count"], 0)
        self.assertEqual(
            report["allowed_python_surface_metadata_changes"][0]["allowance"],
            "python-surface-metadata-sync",
        )

    def test_dual_engine_rust_or_promotion_change_remains_denied(self) -> None:
        path = "contracts/engine/dual-engine-public-surface-v2.json"
        changed = [{"status": "M", "path": path, "role": "path"}]
        before = {
            "claim": "FULL_DUAL_ENGINE_PARITY_PROVEN",
            "python_surface": {
                "module_count": 198,
                "public_command_count": 245,
                "command_paths_sha256": "a" * 64,
                "digest_encoding": "canonical-json-array-utf8",
            },
            "rust_surface": {"native_public_command_count": 245},
        }
        after = {
            **before,
            "rust_surface": {"native_public_command_count": 244},
        }
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_python_surface_metadata_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["class"], "promotion-authority")

    def test_maintenance_exception_never_admits_promotion_authority_change(self) -> None:
        changed = [{"status": "M", "path": "contracts/engine/phase2-rust-migration-matrix-v1.json", "role": "path"}]
        with patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed):
            report = check(
                ROOT,
                base="base",
                head="head",
                maintenance_exception="contract-blocker",
                maintenance_reason="test-only exception path",
            )
        self.assertFalse(report["ok"])
        self.assertEqual(report["denied_changes"][0]["class"], "promotion-authority")

    def test_python_complete_does_not_auto_resume_remaining71_parity_change(self) -> None:
        changed = [{"status": "M", "path": "tools/validate_remaining71_agent_differential.py", "role": "path"}]
        with patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed):
            report = check(ROOT, base="base", head="head")
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_resumed_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["class"], "remaining71")

    def test_exception_requires_known_type_and_explicit_reason(self) -> None:
        with patch("tools.check_rust_feature_freeze._changed_paths", return_value=[]):
            with self.assertRaisesRegex(AssertionError, "unknown maintenance exception"):
                check(ROOT, base="base", head="head", maintenance_exception="feature-work", maintenance_reason="no")
            with self.assertRaisesRegex(AssertionError, "requires explicit reason"):
                check(ROOT, base="base", head="head", maintenance_exception="security", maintenance_reason="")

    def test_claim_truthfulness_correction_with_verifier_support_is_allowed(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(claim="DUAL_ENGINE_PARITY_INCOMPLETE")
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": VERIFIER_PATH, "role": "path"},
        ]
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after] * 3,
            ),
            patch(
                "tools.check_rust_feature_freeze._read_revision_text",
                side_effect=[self.VERIFIER_BEFORE, self.VERIFIER_AFTER],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertTrue(report["ok"])
        self.assertEqual(report["claim"], "RUST_FEATURE_FREEZE_ENFORCED")
        self.assertEqual(report["protected_change_count"], 2)
        self.assertEqual(report["denied_change_count"], 0)
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 2)
        self.assertEqual(
            [row["allowance"] for row in report["allowed_claim_truthfulness_changes"]],
            ["claim-truthfulness-correction", "claim-truthfulness-verifier-support"],
        )
        self.assertEqual(
            [row["class"] for row in report["allowed_claim_truthfulness_changes"]],
            ["promotion-authority", "promotion-authority"],
        )
        self.assertIn("truthfulness", report["policy"])

    def test_claim_truthfulness_correction_allows_counter_deescalation(self) -> None:
        before = self._dual_engine_contract(
            claim="FULL_DUAL_ENGINE_PARITY_PROVEN",
            native_count=245,
        )
        after = self._dual_engine_contract(
            claim="DUAL_ENGINE_PARITY_INCOMPLETE",
            native_count=174,
        )
        changed = [{"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"}]
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after, before, after],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertTrue(report["ok"])
        self.assertEqual(report["claim"], "RUST_FEATURE_FREEZE_ENFORCED")
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 1)
        self.assertEqual(
            report["allowed_claim_truthfulness_changes"][0]["allowance"],
            "claim-truthfulness-correction",
        )

    def test_claim_truthfulness_correction_rejects_native_count_increase(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(
            claim="DUAL_ENGINE_PARITY_INCOMPLETE",
            native_count=175,
        )
        changed = [{"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"}]
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after, before, after],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertFalse(report["ok"])
        self.assertEqual(report["claim"], "RUST_FEATURE_FREEZE_VIOLATION")
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["class"], "promotion-authority")

    def test_claim_truthfulness_correction_rejects_resume_flag_relaxation(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        changed = [{"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"}]
        for label, after in (
            (
                "rust_surface",
                self._dual_engine_contract(
                    claim="DUAL_ENGINE_PARITY_INCOMPLETE",
                    extra_rust={"rust_resume_allowed": True},
                ),
            ),
            (
                "top-level",
                self._dual_engine_contract(
                    claim="DUAL_ENGINE_PARITY_INCOMPLETE",
                    extra_top={"rust_resume_allowed": True},
                ),
            ),
        ):
            with self.subTest(label=label):
                with (
                    patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
                    patch(
                        "tools.check_rust_feature_freeze._read_revision_json",
                        side_effect=[before, after, before, after],
                    ),
                ):
                    report = check(ROOT, base="base", head="head")
                self.assertFalse(report["ok"])
                self.assertEqual(report["denied_change_count"], 1)
                self.assertEqual(
                    report["denied_changes"][0]["path"],
                    DUAL_ENGINE_PATH,
                )

    def test_claim_truthfulness_correction_rejects_other_claims_and_missing_reduction(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        changed = [{"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"}]
        for label, after in (
            (
                "unknown-claim",
                self._dual_engine_contract(claim="DUAL_ENGINE_PARITY_UNKNOWN"),
            ),
            (
                "missing-reduced",
                self._dual_engine_contract(
                    claim="DUAL_ENGINE_PARITY_INCOMPLETE",
                    missing_count=70,
                ),
            ),
            (
                "bridge-increase",
                self._dual_engine_contract(
                    claim="DUAL_ENGINE_PARITY_INCOMPLETE",
                    bridge_commands=["cmd bridged"],
                    bridge_count=1,
                ),
            ),
        ):
            with self.subTest(label=label):
                with (
                    patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
                    patch(
                        "tools.check_rust_feature_freeze._read_revision_json",
                        side_effect=[before, after, before, after],
                    ),
                ):
                    report = check(ROOT, base="base", head="head")
                self.assertFalse(report["ok"])
                self.assertEqual(report["denied_change_count"], 1)

    def test_verifier_change_without_contract_correction_is_denied(self) -> None:
        changed = [{"status": "M", "path": VERIFIER_PATH, "role": "path"}]
        with patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed):
            report = check(ROOT, base="base", head="head")
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["path"], VERIFIER_PATH)
        self.assertEqual(report["denied_changes"][0]["class"], "promotion-authority")

    def test_verifier_support_rejects_removed_checks_and_authority_relaxation(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(claim="DUAL_ENGINE_PARITY_INCOMPLETE")
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": VERIFIER_PATH, "role": "path"},
        ]
        removed_check = self.VERIFIER_AFTER.replace(
            '    if require_full:\n        raise RuntimeError("full dual-engine parity not reached")\n',
            "",
        )
        relaxed = self.VERIFIER_AFTER.replace(
            "    _reject_full(claim)\n",
            "    _reject_full(claim)\n    rust_resume_allowed = True\n",
        )
        for label, verifier_after in (
            ("removed-check", removed_check),
            ("resume-relaxation", relaxed),
        ):
            with self.subTest(label=label):
                self.assertNotEqual(verifier_after, self.VERIFIER_AFTER)
                with (
                    patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
                    patch(
                        "tools.check_rust_feature_freeze._read_revision_json",
                        side_effect=[before, after] * 3,
                    ),
                    patch(
                        "tools.check_rust_feature_freeze._read_revision_text",
                        side_effect=[self.VERIFIER_BEFORE, verifier_after],
                    ),
                ):
                    report = check(ROOT, base="base", head="head")
                self.assertFalse(report["ok"])
                self.assertEqual(report["allowed_claim_truthfulness_change_count"], 1)
                self.assertEqual(report["allowed_claim_truthfulness_changes"][0]["path"], DUAL_ENGINE_PATH)
                self.assertEqual(report["denied_change_count"], 1)
                self.assertEqual(report["denied_changes"][0]["path"], VERIFIER_PATH)

    def test_verifier_support_requires_valid_contract_correction(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(
            claim="DUAL_ENGINE_PARITY_INCOMPLETE",
            native_count=175,
        )
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": VERIFIER_PATH, "role": "path"},
        ]
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after] * 3,
            ),
            patch("tools.check_rust_feature_freeze._read_revision_text") as read_text,
        ):
            report = check(ROOT, base="base", head="head")
        read_text.assert_not_called()
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 2)

    def test_claim_truthfulness_correction_allows_boundary_test_update(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(claim="DUAL_ENGINE_PARITY_INCOMPLETE")
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": VERIFIER_PATH, "role": "path"},
            {"status": "M", "path": BOUNDARY_TEST_PATH, "role": "path"},
        ]
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after] * 4,
            ),
            patch(
                "tools.check_rust_feature_freeze._read_revision_text",
                side_effect=[
                    self.VERIFIER_BEFORE,
                    self.VERIFIER_AFTER,
                    self.BOUNDARY_TEST_BEFORE,
                    self.BOUNDARY_TEST_AFTER,
                ],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertTrue(report["ok"])
        self.assertEqual(report["claim"], "RUST_FEATURE_FREEZE_ENFORCED")
        self.assertEqual(report["protected_change_count"], 3)
        self.assertEqual(report["denied_change_count"], 0)
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 3)
        self.assertEqual(
            [row["allowance"] for row in report["allowed_claim_truthfulness_changes"]],
            [
                "claim-truthfulness-correction",
                "claim-truthfulness-verifier-support",
                "claim-truthfulness-boundary-test",
            ],
        )
        self.assertIn("promotion-boundary test", report["policy"])

    def test_boundary_test_change_without_contract_correction_is_denied(self) -> None:
        changed = [{"status": "M", "path": BOUNDARY_TEST_PATH, "role": "path"}]
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch("tools.check_rust_feature_freeze._read_revision_text") as read_text,
        ):
            report = check(ROOT, base="base", head="head")
        read_text.assert_not_called()
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["path"], BOUNDARY_TEST_PATH)
        self.assertEqual(report["denied_changes"][0]["class"], "promotion-authority")

    def test_boundary_test_support_rejects_removed_base_test_names(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(claim="DUAL_ENGINE_PARITY_INCOMPLETE")
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": BOUNDARY_TEST_PATH, "role": "path"},
        ]
        renamed = self.BOUNDARY_TEST_AFTER.replace(
            "def test_inventory_state_accepts_only_atomic_endpoints",
            "def test_renamed_atomic_endpoints",
        )
        self.assertNotEqual(renamed, self.BOUNDARY_TEST_AFTER)
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after] * 3,
            ),
            patch(
                "tools.check_rust_feature_freeze._read_revision_text",
                side_effect=[self.BOUNDARY_TEST_BEFORE, renamed],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 1)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["path"], BOUNDARY_TEST_PATH)

    def test_boundary_test_support_requires_fail_closed_markers(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(claim="DUAL_ENGINE_PARITY_INCOMPLETE")
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": BOUNDARY_TEST_PATH, "role": "path"},
        ]
        for label, marker in (
            ("require-full-call", "verify(require_full=True)"),
            ("fail-closed-message", "full dual-engine parity not reached"),
            ("incomplete-claim", "INCOMPLETE_CLAIM"),
            ("full-claim", "FULL_CLAIM"),
        ):
            with self.subTest(label=label):
                mutated = self.BOUNDARY_TEST_AFTER.replace(marker, "REDACTED_MARKER")
                self.assertNotEqual(mutated, self.BOUNDARY_TEST_AFTER)
                with (
                    patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
                    patch(
                        "tools.check_rust_feature_freeze._read_revision_json",
                        side_effect=[before, after] * 3,
                    ),
                    patch(
                        "tools.check_rust_feature_freeze._read_revision_text",
                        side_effect=[self.BOUNDARY_TEST_BEFORE, mutated],
                    ),
                ):
                    report = check(ROOT, base="base", head="head")
                self.assertFalse(report["ok"])
                self.assertEqual(report["allowed_claim_truthfulness_change_count"], 1)
                self.assertEqual(report["denied_change_count"], 1)
                self.assertEqual(report["denied_changes"][0]["path"], BOUNDARY_TEST_PATH)

    def test_boundary_test_support_requires_valid_contract_correction(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(
            claim="DUAL_ENGINE_PARITY_INCOMPLETE",
            native_count=175,
        )
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": BOUNDARY_TEST_PATH, "role": "path"},
        ]
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after] * 3,
            ),
            patch("tools.check_rust_feature_freeze._read_revision_text") as read_text,
        ):
            report = check(ROOT, base="base", head="head")
        read_text.assert_not_called()
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 0)
        self.assertEqual(report["denied_change_count"], 2)

    def test_boundary_test_support_rejects_added_network_or_process_calls(self) -> None:
        before = self._dual_engine_contract(claim="FULL_DUAL_ENGINE_PARITY_PROVEN")
        after = self._dual_engine_contract(claim="DUAL_ENGINE_PARITY_INCOMPLETE")
        changed = [
            {"status": "M", "path": DUAL_ENGINE_PATH, "role": "path"},
            {"status": "M", "path": BOUNDARY_TEST_PATH, "role": "path"},
        ]
        injected = self.BOUNDARY_TEST_AFTER.replace(
            "            self.assertTrue(path.is_file())\n",
            "            self.assertTrue(path.is_file())\n            import subprocess\n            subprocess.run(['git', 'status'])\n",
        )
        self.assertNotEqual(injected, self.BOUNDARY_TEST_AFTER)
        with (
            patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed),
            patch(
                "tools.check_rust_feature_freeze._read_revision_json",
                side_effect=[before, after] * 3,
            ),
            patch(
                "tools.check_rust_feature_freeze._read_revision_text",
                side_effect=[self.BOUNDARY_TEST_BEFORE, injected],
            ),
        ):
            report = check(ROOT, base="base", head="head")
        self.assertFalse(report["ok"])
        self.assertEqual(report["allowed_claim_truthfulness_change_count"], 1)
        self.assertEqual(report["denied_change_count"], 1)
        self.assertEqual(report["denied_changes"][0]["path"], BOUNDARY_TEST_PATH)

    def test_unrelated_promotion_authority_edit_remains_denied(self) -> None:
        for path in (
            "contracts/engine/phase2-rust-migration-matrix-v1.json",
            ".github/workflows/dual-engine-promotion-boundary.yml",
            "tests/runtime/test_dual_engine_promotion_boundary.py",
        ):
            with self.subTest(path=path):
                changed = [{"status": "M", "path": path, "role": "path"}]
                with patch("tools.check_rust_feature_freeze._changed_paths", return_value=changed):
                    report = check(ROOT, base="base", head="head")
                self.assertFalse(report["ok"])
                self.assertEqual(report["claim"], "RUST_FEATURE_FREEZE_VIOLATION")
                self.assertEqual(report["allowed_claim_truthfulness_change_count"], 0)
                self.assertEqual(report["denied_change_count"], 1)
                self.assertEqual(report["denied_changes"][0]["class"], "promotion-authority")

    def test_certifier_reports_guard_admission_without_resuming_rust(self) -> None:
        report = certify(ROOT)
        self.assertTrue(report["ok"])
        self.assertTrue(report["guard_admission_ready"])
        self.assertTrue(report["python_complete_ready"])
        self.assertFalse(report["rust_resume_allowed"])
        self.assertEqual(report["rust"]["implementation_coverage"], 245)
        self.assertEqual(report["rust"]["production_promoted"], 174)
        self.assertEqual(report["rust"]["remaining_parity_promotion"], 71)
        self.assertTrue(report["rust"]["feature_development_frozen"])
        self.assertTrue(report["rust"]["production_promotion_frozen"])

    def test_certifier_rejects_foreign_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(AssertionError, "must run against its own checkout"):
                certify(Path(directory))


if __name__ == "__main__":
    unittest.main()
