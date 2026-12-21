from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from syntavra_runtime.cli import main as cli_main
from syntavra_runtime.host_adapters import host_spec
from syntavra_runtime.host_installation import (
    HostInstallationManager,
    OPENCODE_MCP_SCHEMA,
    is_syntavra_mcp_command,
    parse_jsonc,
)
from syntavra_runtime.zero_friction import ZeroFrictionManager


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_ENTRY = {"type": "local", "command": ["syntavra", "mcp"]}


class OpenCodeIntegrationV2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.home = self.root / "home"
        self.skill = self.root / "skill"
        self.state = self.root / "state"
        self.project.mkdir()
        self.home.mkdir()
        self.skill.mkdir()
        (self.skill / "SKILL.md").write_text("# Syntavra Skill\n\nUse exact evidence.\n", encoding="utf-8")
        (self.skill / "REFERENCE.md").write_text("reference\n", encoding="utf-8")
        self.manager = HostInstallationManager(
            self.root / "install.sqlite3",
            project=self.project,
            skill_root=self.skill,
            home=self.home,
        )

    def tearDown(self):
        self.temp.cleanup()

    def _new_manager(self, project: Path, *, name: str = "install.sqlite3") -> HostInstallationManager:
        return HostInstallationManager(
            self.root / name,
            project=project,
            skill_root=self.skill,
            home=self.home,
        )

    def _run_cli(self, *values: str) -> tuple[int, dict]:
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = cli_main([
                "--project", str(self.project),
                "--state-root", str(self.state),
                "--skill-root", str(self.skill),
                *values,
            ])
        return code, json.loads(stream.getvalue())

    def _run_tools_installer(self, *arguments: str, project: Path, home: Path | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": str(ROOT),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "HOME": str(home or self.home),
            "USERPROFILE": str(home or self.home),
        })
        return subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools" / "install.py"),
                *arguments,
                "--project",
                str(project),
                "--home",
                str(home or self.home),
            ],
            cwd=ROOT,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )

    def test_fresh_project_creates_root_jsonc_v2_schema_and_skill(self):
        plan = self.manager.plan("opencode")
        self.assertEqual(plan["host"], "opencode")
        self.assertEqual(plan["files"][0]["path"], "opencode.jsonc")
        self.assertEqual(plan["files"][0]["format"], "jsonc")
        self.assertEqual(plan["files"][0]["merge"]["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertEqual(plan["capabilities"]["config_path"], "opencode.jsonc")
        self.assertEqual(plan["capabilities"]["skill_path"], ".opencode/skills/syntavra")
        self.assertTrue(any("opencode debug config" in item for item in plan["validation"]))

        result = self.manager.apply("opencode")
        self.assertEqual(result.status, "applied")
        self.assertTrue(result.verification["ok"], result.verification)
        changed = {change.path: change for change in result.changes}
        self.assertEqual(changed["opencode.jsonc"].kind, "jsonc-config")
        self.assertEqual(changed[".opencode/skills/syntavra"].kind, "skill-directory")

        config_path = self.project / "opencode.jsonc"
        self.assertTrue(config_path.is_file())
        parsed = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(parsed, {"mcp": {"servers": {"syntavra": EXPECTED_ENTRY}}})
        self.assertNotIn("mcpServers", parsed)
        self.assertNotIn("args", parsed["mcp"]["servers"]["syntavra"])
        self.assertFalse((self.project / ".opencode" / "opencode.json").exists())
        self.assertTrue((self.project / ".opencode" / "skills" / "syntavra" / "SKILL.md").is_file())
        self.assertTrue((self.project / ".opencode" / "skills" / "syntavra" / "REFERENCE.md").is_file())

        verified = self.manager.verify("opencode")
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["details"]["config"]["path"], "opencode.jsonc")
        self.assertEqual(verified["details"]["config"]["format"], "jsonc")
        self.assertEqual(verified["details"]["config"]["schema"], OPENCODE_MCP_SCHEMA)
        self.assertTrue(verified["details"]["config"]["effective"])

        spec = host_spec("opencode")
        self.assertEqual(spec.config_path, "opencode.jsonc")
        self.assertIn("opencode.jsonc", spec.project_markers)
        self.assertIn("mcp-servers-local", spec.integration_notes)

    def test_merge_existing_root_jsonc_preserves_keys_and_comments(self):
        config_path = self.project / "opencode.jsonc"
        original = (
            "// top-level user comment\n"
            "{\n"
            "  // keep this inner comment\n"
            "  \"theme\": \"dark\",\n"
            "  \"model\": \"fixture/model\",\n"
            "  \"mcp\": {\n"
            "    \"timeout\": 5000,\n"
            "    \"servers\": {\n"
            "      \"other\": {\"type\": \"remote\", \"url\": \"https://example.invalid/mcp\"},\n"
            "    },\n"
            "  },\n"
            "}\n"
        )
        config_path.write_text(original, encoding="utf-8")

        result = self.manager.apply("opencode")
        self.assertEqual(result.status, "applied")
        self.assertTrue(result.verification["ok"], result.verification)
        self.assertEqual([change.path for change in result.changes][0], "opencode.jsonc")
        text = config_path.read_text(encoding="utf-8")
        self.assertIn("// top-level user comment", text)
        self.assertIn("// keep this inner comment", text)
        parsed = parse_jsonc(text)
        self.assertEqual(parsed["theme"], "dark")
        self.assertEqual(parsed["model"], "fixture/model")
        self.assertEqual(parsed["mcp"]["timeout"], 5000)
        self.assertEqual(
            parsed["mcp"]["servers"]["other"],
            {"type": "remote", "url": "https://example.invalid/mcp"},
        )
        self.assertEqual(parsed["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertFalse((self.project / ".opencode" / "opencode.json").exists())
        self.assertFalse((self.project / ".opencode" / "opencode.jsonc").exists())
        self.assertTrue(self.manager.verify("opencode")["ok"])

    def test_merge_existing_root_json_never_creates_shadowed_dot_opencode_config(self):
        config_path = self.project / "opencode.json"
        original = {
            "model": "fixture/model",
            "mcp": {"servers": {"other": {"type": "local", "command": ["other-mcp"]}}},
        }
        config_path.write_text(json.dumps(original, indent=2) + "\n", encoding="utf-8")
        shadowed = self.project / ".opencode" / "opencode.json"
        shadowed.parent.mkdir(parents=True)
        legacy_shadow = json.dumps({"mcpServers": {"syntavra": {"command": "syntavra", "args": ["mcp"]}}})
        shadowed.write_text(legacy_shadow, encoding="utf-8")

        result = self.manager.apply("opencode")
        self.assertEqual(result.status, "applied")
        self.assertTrue(result.verification["ok"], result.verification)
        self.assertEqual([change.path for change in result.changes][0], "opencode.json")
        self.assertFalse((self.project / "opencode.jsonc").exists())
        self.assertEqual(shadowed.read_text(encoding="utf-8"), legacy_shadow)
        parsed = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(parsed["model"], "fixture/model")
        self.assertEqual(parsed["mcp"]["servers"]["other"], {"type": "local", "command": ["other-mcp"]})
        self.assertEqual(parsed["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertNotIn("mcpServers", parsed)
        self.assertTrue(self.manager.verify("opencode")["ok"])

    def test_effective_dot_opencode_config_is_merged_only_when_no_root_config(self):
        config_path = self.project / ".opencode" / "opencode.json"
        config_path.parent.mkdir(parents=True)
        original = {"custom": True, "mcpServers": {"legacy": {"command": "legacy"}}}
        config_path.write_text(json.dumps(original, indent=2) + "\n", encoding="utf-8")

        result = self.manager.apply("opencode")
        self.assertEqual(result.status, "applied")
        self.assertTrue(result.verification["ok"], result.verification)
        self.assertEqual([change.path for change in result.changes][0], ".opencode/opencode.json")
        self.assertFalse((self.project / "opencode.jsonc").exists())
        self.assertFalse((self.project / "opencode.json").exists())
        parsed = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertTrue(parsed["custom"])
        self.assertEqual(parsed["mcpServers"], original["mcpServers"])
        self.assertEqual(parsed["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertTrue(self.manager.verify("opencode")["ok"])

    def test_invalid_existing_config_fails_without_installing(self):
        config_path = self.project / "opencode.jsonc"
        broken = '{\n  "mcp": {\n    // unterminated comment\n'
        config_path.write_text(broken, encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            self.manager.apply("opencode")
        self.assertIn("JSON/JSONC", str(caught.exception))
        self.assertEqual(config_path.read_text(encoding="utf-8"), broken)
        self.assertFalse((self.project / ".opencode" / "skills" / "syntavra").exists())
        verified = self.manager.verify("opencode")
        self.assertFalse(verified["ok"])
        self.assertIn("invalid-config-json", verified["reasons"])
        self.assertIn("missing-skill", verified["reasons"])

    def test_dry_run_writes_nothing_and_reapply_is_idempotent(self):
        dry = self.manager.apply("opencode", dry_run=True)
        self.assertEqual(dry.status, "dry-run")
        self.assertTrue(dry.verification["dry_run"])
        self.assertEqual([change.action for change in dry.changes], ["would-create", "would-create"])
        self.assertFalse((self.project / "opencode.jsonc").exists())
        self.assertFalse((self.project / ".opencode").exists())

        first = self.manager.apply("opencode")
        config_path = self.project / "opencode.jsonc"
        first_text = config_path.read_text(encoding="utf-8")
        second = self.manager.apply("opencode")
        self.assertEqual(second.status, "applied")
        self.assertEqual(config_path.read_text(encoding="utf-8"), first_text)
        parsed = parse_jsonc(config_path.read_text(encoding="utf-8"))
        self.assertEqual(list(parsed["mcp"]["servers"]), ["syntavra"])
        self.assertTrue(self.manager.verify("opencode")["ok"])
        self.assertNotEqual(first.transaction_id, second.transaction_id)

        with_comment = self.project / "opencode.jsonc"
        text = "// keep\n" + first_text
        with_comment.write_text(text, encoding="utf-8")
        dry_existing = self.manager.apply("opencode", dry_run=True)
        self.assertEqual(dry_existing.status, "dry-run")
        self.assertEqual(with_comment.read_text(encoding="utf-8"), text)

    def test_rollback_restores_prior_jsonc_and_removes_fresh_install(self):
        config_path = self.project / "opencode.jsonc"
        original = '// user comment\n{\n  "theme": "light",\n  "mcp": {"servers": {"other": {"type": "local", "command": ["other"]}}}\n}\n'
        config_path.write_text(original, encoding="utf-8")
        result = self.manager.apply("opencode")
        self.assertTrue(self.manager.verify("opencode")["ok"])
        rolled = self.manager.rollback(result.transaction_id)
        self.assertEqual(rolled.status, "rolled-back")
        self.assertEqual(config_path.read_text(encoding="utf-8"), original)
        self.assertFalse((self.project / ".opencode" / "skills" / "syntavra").exists())
        after = self.manager.verify("opencode")
        self.assertFalse(after["ok"])
        self.assertIn("missing-syntavra-mcp", after["reasons"])
        self.assertIn("missing-skill", after["reasons"])

        fresh_project = self.root / "fresh-rollback"
        fresh_project.mkdir()
        fresh_manager = self._new_manager(fresh_project, name="fresh.sqlite3")
        applied = fresh_manager.apply("opencode")
        self.assertTrue((fresh_project / "opencode.jsonc").is_file())
        fresh_manager.rollback(applied.transaction_id)
        self.assertFalse((fresh_project / "opencode.jsonc").exists())
        self.assertFalse((fresh_project / ".opencode" / "skills" / "syntavra").exists())
        after_fresh = fresh_manager.verify("opencode")
        self.assertIn("missing-config", after_fresh["reasons"])
        self.assertIn("missing-skill", after_fresh["reasons"])

    def test_verify_validates_v2_schema_and_equivalent_commands(self):
        config_path = self.project / "opencode.json"
        skill_dir = self.project / ".opencode" / "skills" / "syntavra"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

        wrong_schema = {"mcpServers": {"syntavra": {"command": "syntavra", "args": ["mcp"]}}}
        config_path.write_text(json.dumps(wrong_schema), encoding="utf-8")
        result = self.manager.verify("opencode")
        self.assertFalse(result["ok"])
        self.assertIn("missing-syntavra-mcp", result["reasons"])
        self.assertTrue(result["details"]["config"]["legacy_mcp_servers_present"])

        bad_entries = [
            ({"mcp": {"servers": {"syntavra": {"type": "remote", "url": "https://example.invalid"}}}}, "invalid-syntavra-mcp-type"),
            ({"mcp": {"servers": {"syntavra": {"type": "local", "command": "syntavra mcp"}}}}, "invalid-syntavra-mcp-command"),
            ({"mcp": {"servers": {"syntavra": {"type": "local", "command": ["other", "mcp"]}}}}, "invalid-syntavra-mcp-command"),
            ({"mcp": {"servers": {"syntavra": {"type": "local", "command": ["syntavra", "mcp"], "disabled": True}}}}, "syntavra-mcp-disabled"),
        ]
        for payload, reason in bad_entries:
            with self.subTest(reason=reason, payload=payload):
                config_path.write_text(json.dumps(payload), encoding="utf-8")
                verified = self.manager.verify("opencode")
                self.assertFalse(verified["ok"])
                self.assertIn(reason, verified["reasons"])

        valid_commands = [
            ["syntavra", "mcp"],
            ["C:\\Tools\\syntavra.exe", "mcp"],
            ["syntavra", "mcp", "serve"],
            [sys.executable, "-m", "syntavra_runtime", "mcp"],
            [sys.executable, "-m", "syntavra_runtime.engine_entry", "mcp", "serve"],
        ]
        for command in valid_commands:
            with self.subTest(command=command):
                self.assertTrue(is_syntavra_mcp_command(command))
                config_path.write_text(
                    "// comment\n" + json.dumps({"mcp": {"servers": {"syntavra": {"type": "local", "command": command}}}}),
                    encoding="utf-8",
                )
                verified = self.manager.verify("opencode")
                self.assertTrue(verified["ok"], verified)

        config_path.write_text('{"mcp": {"servers": {"syntavra": ', encoding="utf-8")
        self.assertIn("invalid-config-json", self.manager.verify("opencode")["reasons"])

        # The effective root config is checked even when a shadowed .opencode file is valid.
        config_path.write_text(json.dumps({"theme": "x"}), encoding="utf-8")
        shadow = self.project / ".opencode" / "opencode.json"
        shadow.write_text(json.dumps({"mcp": {"servers": {"syntavra": EXPECTED_ENTRY}}}), encoding="utf-8")
        effective = self.manager.verify("opencode")
        self.assertFalse(effective["ok"])
        self.assertIn("missing-syntavra-mcp", effective["reasons"])
        self.assertEqual(effective["details"]["config"]["path"], "opencode.json")

    def test_user_scope_uses_global_config_and_skill_paths(self):
        result = self.manager.apply("opencode", scope="user")
        self.assertEqual(result.status, "applied")
        self.assertTrue(result.verification["ok"], result.verification)
        config_path = self.home / ".config" / "opencode" / "opencode.jsonc"
        self.assertTrue(config_path.is_file())
        self.assertEqual(json.loads(config_path.read_text(encoding="utf-8")), {"mcp": {"servers": {"syntavra": EXPECTED_ENTRY}}})
        self.assertTrue((self.home / ".config" / "opencode" / "skills" / "syntavra" / "SKILL.md").is_file())
        self.assertFalse((self.home / "opencode.jsonc").exists())
        self.assertFalse((self.home / ".opencode").exists())
        verified = self.manager.verify("opencode", scope="user")
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["details"]["config"]["path"], ".config/opencode/opencode.jsonc")
        self.assertEqual(verified["details"]["skill"]["path"], ".config/opencode/skills/syntavra")

        rolled = self.manager.rollback(result.transaction_id)
        self.assertEqual(rolled.status, "rolled-back")
        self.assertFalse(config_path.exists())
        self.assertFalse((self.home / ".config" / "opencode" / "skills" / "syntavra").exists())

        # Existing global opencode.json is merged rather than creating a second file.
        existing = self.home / ".config" / "opencode" / "opencode.json"
        existing.parent.mkdir(parents=True, exist_ok=True)
        existing.write_text('{"theme": "dark"}\n', encoding="utf-8")
        merged = self.manager.apply("opencode", scope="user")
        self.assertEqual(merged.status, "applied")
        self.assertFalse(config_path.exists())
        parsed = json.loads(existing.read_text(encoding="utf-8"))
        self.assertEqual(parsed["theme"], "dark")
        self.assertEqual(parsed["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertTrue(self.manager.verify("opencode", scope="user")["ok"])

    def test_zero_friction_setup_installs_detected_opencode_project(self):
        project = self.root / "zerofriction"
        project.mkdir()
        (project / "opencode.jsonc").write_text('{"theme": "dark"}\n', encoding="utf-8")
        state = self.root / "zerofriction-state"
        manager = ZeroFrictionManager(project, state_root=state)
        plan = manager.install_plan(profile="minimal")
        self.assertIn("opencode", plan.detected_hosts)
        self.assertIn("opencode", plan.installable_hosts)
        result = manager.install(dry_run=False, profile="minimal")
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["host_results"]), 1)
        self.assertEqual(result["host_results"][0]["host"], "opencode")
        self.assertTrue(result["host_results"][0]["verification"]["ok"])
        parsed = parse_jsonc((project / "opencode.jsonc").read_text(encoding="utf-8"))
        self.assertEqual(parsed["theme"], "dark")
        self.assertEqual(parsed["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertTrue((project / ".opencode" / "skills" / "syntavra" / "SKILL.md").is_file())
        self.assertFalse((project / ".opencode" / "opencode.json").exists())
        doctor = manager.doctor()
        self.assertTrue(doctor["ok"], doctor)
        self.assertEqual(doctor["configured_hosts"], ["opencode"])
        self.assertTrue(doctor["host_verification"][0]["ok"])

    def test_cli_fabric_install_verify_rollback_for_opencode(self):
        code, installed = self._run_cli("fabric", "install", "opencode", "--home", str(self.home))
        self.assertEqual(code, 0)
        self.assertEqual(installed["status"], "applied")
        self.assertTrue(installed["verification"]["ok"])
        config_path = self.project / "opencode.jsonc"
        self.assertTrue(config_path.is_file())
        self.assertEqual(json.loads(config_path.read_text(encoding="utf-8"))["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertTrue((self.project / ".opencode" / "skills" / "syntavra" / "SKILL.md").is_file())

        code, verified = self._run_cli("fabric", "verify-install", "opencode", "--home", str(self.home))
        self.assertEqual(code, 0)
        self.assertTrue(verified["ok"], verified)

        code, rolled = self._run_cli("fabric", "rollback-install", installed["transaction_id"], "--home", str(self.home))
        self.assertEqual(code, 0)
        self.assertEqual(rolled["status"], "rolled-back")
        self.assertFalse(config_path.exists())
        self.assertFalse((self.project / ".opencode" / "skills" / "syntavra").exists())

    def test_tools_install_opencode_writes_and_merges_config(self):
        completed = self._run_tools_installer("install", "--platforms", "opencode", project=self.project)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        row = payload["results"][0]
        self.assertEqual(row["platform"], "opencode")
        self.assertTrue(row["changed"])
        self.assertTrue(row["mcp_config"]["changed"])
        self.assertEqual(row["mcp_config"]["relative_path"], "opencode.jsonc")
        config_path = self.project / "opencode.jsonc"
        self.assertEqual(json.loads(config_path.read_text(encoding="utf-8"))["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertTrue((self.project / ".opencode" / "skills" / "syntavra" / "SKILL.md").is_file())
        self.assertFalse((self.project / ".opencode" / "opencode.json").exists())

        status = self._run_tools_installer("status", "--platforms", "opencode", project=self.project)
        self.assertEqual(status.returncode, 0, status.stderr)
        status_row = json.loads(status.stdout)["results"][0]
        self.assertTrue(status_row["installed"])
        self.assertTrue(status_row["skill_installed"])
        self.assertTrue(status_row["mcp_installed"])
        self.assertEqual(status_row["mcp_schema"], OPENCODE_MCP_SCHEMA)

        # Reapply is idempotent and uninstall removes the managed entry/file.
        repeated = self._run_tools_installer("install", "--platforms", "opencode", project=self.project)
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        repeated_row = json.loads(repeated.stdout)["results"][0]
        self.assertFalse(repeated_row["changed"])
        self.assertFalse(repeated_row["mcp_config"]["changed"])

        removed = self._run_tools_installer("uninstall", "--platforms", "opencode", project=self.project)
        self.assertEqual(removed.returncode, 0, removed.stderr)
        removed_row = json.loads(removed.stdout)["results"][0]
        self.assertTrue(removed_row["mcp_config"]["removed_file"])
        self.assertFalse(config_path.exists())
        self.assertFalse((self.project / ".opencode" / "skills" / "syntavra").exists())

        # Existing root JSONC merges with comments kept; uninstall preserves other keys.
        other_project = self.root / "tools-existing"
        other_project.mkdir()
        other_config = other_project / "opencode.jsonc"
        other_config.write_text(
            '// keep comment\n{\n  "theme": "dark",\n  "mcp": {"servers": {"other": {"type": "local", "command": ["other"]}}}\n}\n',
            encoding="utf-8",
        )
        installed = self._run_tools_installer("install", "--platforms", "opencode", project=other_project)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        merged_text = other_config.read_text(encoding="utf-8")
        self.assertIn("// keep comment", merged_text)
        merged = parse_jsonc(merged_text)
        self.assertEqual(merged["theme"], "dark")
        self.assertEqual(merged["mcp"]["servers"]["other"], {"type": "local", "command": ["other"]})
        self.assertEqual(merged["mcp"]["servers"]["syntavra"], EXPECTED_ENTRY)
        self.assertFalse((other_project / ".opencode" / "opencode.json").exists())

        removed_other = self._run_tools_installer("uninstall", "--platforms", "opencode", project=other_project)
        self.assertEqual(removed_other.returncode, 0, removed_other.stderr)
        remaining = parse_jsonc(other_config.read_text(encoding="utf-8"))
        self.assertEqual(remaining["theme"], "dark")
        self.assertEqual(remaining["mcp"]["servers"], {"other": {"type": "local", "command": ["other"]}})

    def test_tools_install_opencode_dry_run_writes_nothing(self):
        completed = self._run_tools_installer("install", "--platforms", "opencode", "--dry-run", project=self.project)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        row = json.loads(completed.stdout)["results"][0]
        self.assertTrue(row["dry_run"])
        self.assertTrue(row["mcp_config"]["dry_run"])
        self.assertFalse((self.project / "opencode.jsonc").exists())
        self.assertFalse((self.project / ".opencode").exists())

    def test_tools_install_opencode_detect_recognizes_root_jsonc(self):
        project = self.root / "detect-project"
        project.mkdir()
        config = project / "opencode.jsonc"
        config.write_text("{}\n", encoding="utf-8")
        completed = self._run_tools_installer("detect", project=project)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rows = json.loads(completed.stdout)["detected"]
        opencode = [row for row in rows if row.get("platform") == "opencode"]
        self.assertEqual(len(opencode), 1)
        self.assertIn(str(config), opencode[0]["markers"])


if __name__ == "__main__":
    unittest.main()
