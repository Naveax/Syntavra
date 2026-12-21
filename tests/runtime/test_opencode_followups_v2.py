from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from syntavra_runtime.competitive_fabric import PlatformPlanBuilder

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_ENTRY = {"type": "local", "command": ["syntavra", "mcp"]}
EXPECTED_MERGE = {"mcp": {"servers": {"syntavra": EXPECTED_ENTRY}}}


def _subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if extra:
        env.update(extra)
    return env


def _mcp_probe(project: Path, state: Path, action: tuple[str, ...]) -> list[dict]:
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "opencode-followup-probe", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    payload = "\n".join(json.dumps(item) for item in messages) + "\n"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "syntavra_runtime",
            "--project",
            str(project),
            "--state-root",
            str(state),
            "mcp",
            *action,
        ],
        cwd=ROOT,
        env=_subprocess_env(),
        input=payload,
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )
    if completed.returncode != 0 or completed.stderr.strip():
        raise AssertionError(
            {
                "action": action,
                "returncode": completed.returncode,
                "stderr": completed.stderr,
                "stdout": completed.stdout[:2000],
            }
        )
    return [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]


class OpenCodeFollowupsV2Tests(unittest.TestCase):
    def test_cli_mcp_defaults_to_serve_and_matches_explicit_serve(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            state = root / "state"
            project.mkdir()
            state.mkdir()
            implicit = _mcp_probe(project, state, ())
            explicit = _mcp_probe(project, state, ("serve",))

        self.assertEqual(implicit, explicit)
        initialize = next(row for row in implicit if row.get("id") == 1)
        self.assertEqual(initialize["result"]["serverInfo"], {"name": "syntavra", "version": "0.0.1"})
        tools_response = next(row for row in implicit if row.get("id") == 2)
        tools = tools_response["result"]["tools"]
        self.assertEqual(len(tools), 10)
        self.assertEqual(
            sorted(tool["name"] for tool in tools),
            [
                "syntavra.fabric.doctor",
                "syntavra.fabric.route",
                "syntavra.inspect.map",
                "syntavra.output.capture",
                "syntavra.output.reveal",
                "syntavra.output.search",
                "syntavra.process.completions",
                "syntavra.process.submit",
                "syntavra.session.semantic_context",
                "syntavra.status",
            ],
        )

    def test_platform_plan_builder_opencode_v2_and_effective_config_order(self) -> None:
        builder = PlatformPlanBuilder()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fresh = root / "fresh"
            fresh.mkdir()
            plan = builder.plan("opencode", project=fresh)
            self.assertEqual(plan["host"], "opencode")
            self.assertEqual(plan["scope"], "project")
            self.assertEqual(plan["mode"], "MCP_PLUS_PROXY")
            self.assertTrue(plan["enforced"])
            self.assertEqual(
                plan["files"],
                [
                    {
                        "path": "opencode.jsonc",
                        "format": "jsonc",
                        "schema": "opencode-v2-mcp-servers-local",
                        "merge": EXPECTED_MERGE,
                    },
                    {
                        "path": ".opencode/skills/syntavra/SKILL.md",
                        "source": "bundled syntavra skill",
                    },
                ],
            )
            self.assertNotIn("mcpServers", json.dumps(plan))
            self.assertEqual(plan["capabilities"]["config_path"], "opencode.jsonc")
            self.assertEqual(plan["capabilities"]["skill_path"], ".opencode/skills/syntavra")
            self.assertEqual(
                plan["capabilities"]["config_candidates"],
                [
                    "opencode.json",
                    "opencode.jsonc",
                    ".opencode/opencode.json",
                    ".opencode/opencode.jsonc",
                ],
            )
            self.assertTrue(any("opencode debug config" in item for item in plan["validation"]))

            (fresh / "opencode.jsonc").write_text("{}\n", encoding="utf-8")
            self.assertEqual(builder.plan("opencode", project=fresh)["files"][0]["path"], "opencode.jsonc")

            (fresh / "opencode.json").write_text("{}\n", encoding="utf-8")
            self.assertEqual(builder.plan("opencode", project=fresh)["files"][0]["path"], "opencode.json")

            fallback = root / "fallback"
            (fallback / ".opencode").mkdir(parents=True)
            (fallback / ".opencode" / "opencode.json").write_text("{}\n", encoding="utf-8")
            self.assertEqual(
                builder.plan("opencode", project=fallback)["files"][0]["path"],
                ".opencode/opencode.json",
            )
            (fallback / ".opencode" / "opencode.jsonc").write_text("{}\n", encoding="utf-8")
            self.assertEqual(
                builder.plan("opencode", project=fallback)["files"][0]["path"],
                ".opencode/opencode.json",
            )

            home = root / "home"
            home.mkdir()
            with patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
                user_plan = builder.plan("opencode", project=fresh, scope="user")
                self.assertEqual(user_plan["files"][0]["path"], ".config/opencode/opencode.jsonc")
                self.assertEqual(
                    user_plan["files"][1]["path"],
                    ".config/opencode/skills/syntavra/SKILL.md",
                )
                config_dir = home / ".config" / "opencode"
                config_dir.mkdir(parents=True)
                (config_dir / "opencode.json").write_text("{}\n", encoding="utf-8")
                user_plan = builder.plan("opencode", project=fresh, scope="user")
                self.assertEqual(user_plan["files"][0]["path"], ".config/opencode/opencode.json")

        codex = builder.plan("codex", project=fresh)
        self.assertEqual(codex["host"], "codex")
        self.assertEqual(codex["files"][0]["path"], ".codex/config.toml")
        self.assertNotIn("mcp", json.dumps(codex["files"][0]).replace("mcp-bridge", ""))

    def test_fabric_platform_plan_cli_opencode_emits_v2_schema(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "syntavra_runtime.engine_entry",
                    "--engine",
                    "python",
                    "--project",
                    str(project),
                    "--state-root",
                    str(project / ".syntavra" / "state"),
                    "fabric",
                    "platform-plan",
                    "--host-name",
                    "opencode",
                ],
                cwd=ROOT,
                env=_subprocess_env(),
                text=True,
                capture_output=True,
                timeout=180,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(completed.stderr, "")
            plan = json.loads(completed.stdout)

        self.assertEqual(plan["host"], "opencode")
        self.assertEqual(plan["files"][0]["path"], "opencode.jsonc")
        self.assertEqual(plan["files"][0]["format"], "jsonc")
        self.assertEqual(plan["files"][0]["schema"], "opencode-v2-mcp-servers-local")
        self.assertEqual(plan["files"][0]["merge"], EXPECTED_MERGE)
        self.assertNotIn("mcpServers", json.dumps(plan))
        self.assertNotIn("args", plan["files"][0]["merge"]["mcp"]["servers"]["syntavra"])
        self.assertEqual(plan["capabilities"]["config_path"], "opencode.jsonc")

    def test_platforms_script_opencode_install_merges_mcp_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            home = root / "home"
            project.mkdir()
            home.mkdir()
            script = ROOT / "skills" / "syntavra" / "scripts" / "platforms.py"
            base = [
                sys.executable,
                str(script),
                "--project",
                str(project),
                "--home",
                str(home),
            ]

            installed = subprocess.run(
                [*base, "install", "--platforms", "opencode"],
                cwd=ROOT,
                env=_subprocess_env(),
                text=True,
                capture_output=True,
                timeout=180,
                check=False,
            )
            self.assertEqual(installed.returncode, 0, installed.stderr)
            row = json.loads(installed.stdout)["results"][0]
            self.assertEqual(row["platform"], "opencode")
            self.assertTrue(row["changed"])
            self.assertTrue(row["mcp_config"]["changed"])
            self.assertEqual(row["mcp_config"]["relative_path"], "opencode.jsonc")
            self.assertEqual(row["mcp_config"]["schema"], "opencode-v2-mcp-servers-local")
            config = project / "opencode.jsonc"
            parsed = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(parsed, EXPECTED_MERGE)
            self.assertTrue((project / ".opencode" / "skills" / "syntavra" / "SKILL.md").is_file())

            repeated = subprocess.run(
                [*base, "install", "--platforms", "opencode"],
                cwd=ROOT,
                env=_subprocess_env(),
                text=True,
                capture_output=True,
                timeout=180,
                check=False,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            repeated_row = json.loads(repeated.stdout)["results"][0]
            self.assertFalse(repeated_row["changed"])
            self.assertFalse(repeated_row["mcp_config"]["changed"])

            removed = subprocess.run(
                [*base, "uninstall", "--platforms", "opencode"],
                cwd=ROOT,
                env=_subprocess_env(),
                text=True,
                capture_output=True,
                timeout=180,
                check=False,
            )
            self.assertEqual(removed.returncode, 0, removed.stderr)
            removed_row = json.loads(removed.stdout)["results"][0]
            self.assertTrue(removed_row["mcp_config"]["removed_file"])
            self.assertFalse(config.exists())
            self.assertFalse((project / ".opencode" / "skills" / "syntavra").exists())

    def test_catalog_opencode_paths_match_v2_contract(self) -> None:
        catalog = json.loads(
            (ROOT / "contracts" / "engine" / "r38-native-adapter-catalog-v1.json").read_text(
                encoding="utf-8"
            )
        )
        record = next(row for row in catalog["records"] if row["adapter_id"] == "opencode")
        self.assertEqual(
            record["config_paths"],
            [
                "opencode.json",
                "opencode.jsonc",
                ".opencode/opencode.json",
                ".opencode/opencode.jsonc",
                "~/.config/opencode/opencode.json",
                "~/.config/opencode/opencode.jsonc",
            ],
        )


if __name__ == "__main__":
    unittest.main()
