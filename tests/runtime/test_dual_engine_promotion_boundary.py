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
        self.assertTrue(result["ok"])
        self.assertEqual(result["claim"], surface.INCOMPLETE_CLAIM)
        self.assertIs(result["full"], False)
        self.assertEqual(result["inventory_state"], "promoted")
        self.assertEqual(result["rust"]["native_public_command_count"], 245)
        self.assertEqual(result["rust"]["launcher_bridge_command_count"], 0)
        self.assertEqual(result["rust"]["missing_native_public_command_count"], 0)
        self.assertEqual(result["rust"]["native_coverage_ppm"], 1_000_000)
        self.assertTrue(result["rust"]["implementation_complete"])
        self.assertEqual(
            result["promotion"],
            {
                "python_complete": True,
                "rust_production_promoted_count": 174,
                "rust_remaining_count": 71,
                "rust_retired": True,
                "rust_resume_allowed": False,
            },
        )

    def test_inventory_state_accepts_only_atomic_endpoints(self) -> None:
        self.assertEqual(surface._inventory_state(245, 174, 0), "frozen")
        self.assertEqual(surface._inventory_state(245, 245, 0), "promoted")
        for native, bridge in [(175, 0), (200, 0), (244, 0), (174, 1), (245, 1)]:
            with self.assertRaisesRegex(RuntimeError, "must remain atomic"):
                surface._inventory_state(245, native, bridge)
        with self.assertRaisesRegex(RuntimeError, "public command count drift"):
            surface._inventory_state(244, 174, 0)

    def test_require_full_remains_fail_closed_until_promotion(self) -> None:
        with self.assertRaises(RuntimeError) as raised:
            surface.verify(require_full=True)
        self.assertEqual(
            str(raised.exception),
            "full dual-engine parity not reached: implementation=245/245, "
            "promoted=174/245, remaining=71, rust_retired=true",
        )

    @staticmethod
    def _full_promotion_state() -> dict[str, object]:
        return {
            "python_complete": True,
            "python_surface_implemented_count": 245,
            "python_certified_capability_max": 280,
            "rust_production_promoted_count": 245,
            "rust_remaining_count": 0,
            "rust_implementation_coverage_count": 245,
            "rust_retired": False,
            "rust_resume_allowed": True,
            "atomic_promotion_target": 245,
            "expected_public_command_count": 245,
        }

    def test_genuinely_promoted_and_active_rust_satisfies_full_claim(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            contract = json.loads(surface.CONTRACT.read_text(encoding="utf-8"))
            contract["claim"] = surface.FULL_CLAIM
            full_contract = Path(directory) / "dual-engine-public-surface-v2.json"
            full_contract.write_text(json.dumps(contract), encoding="utf-8")
            with (
                patch.object(surface, "CONTRACT", full_contract),
                patch.object(
                    surface,
                    "_promotion_state",
                    return_value=self._full_promotion_state(),
                ),
            ):
                result = surface.verify()
                self.assertTrue(result["ok"])
                self.assertIs(result["full"], True)
                self.assertEqual(result["claim"], surface.FULL_CLAIM)
                self.assertEqual(result["inventory_state"], "promoted")
                self.assertTrue(result["rust"]["implementation_complete"])
                self.assertEqual(
                    result["promotion"],
                    {
                        "python_complete": True,
                        "rust_production_promoted_count": 245,
                        "rust_remaining_count": 0,
                        "rust_retired": False,
                        "rust_resume_allowed": True,
                    },
                )
                full = surface.verify(require_full=True)
                self.assertTrue(full["ok"])
                self.assertIs(full["full"], True)
                self.assertEqual(full["claim"], surface.FULL_CLAIM)


if __name__ == "__main__":
    unittest.main()
