from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tools" / "repair_r38_selector_option_values.py"
SPEC = importlib.util.spec_from_file_location(
    "repair_r38_selector_option_values",
    MODULE_PATH,
)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
TOOLS_DIR = str(ROOT / "tools")
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)
SPEC.loader.exec_module(MODULE)

OLD_PATTERN = (
    'Some("rollout-tail" | "context-stress" | "claim" | "context" | "init")'
)
CANONICAL_PATTERN = (
    'Some("rollout-tail" | "context-stress" | "claim" | "context" | "init" '
    '| "hook" | "mcp")'
)
VALUE_OPTIONS = (
    "--project",
    "--state-root",
    "--skill-root",
    "--host",
    "--mcp-profile",
    "--budget",
    "--max-tier",
    "--codex-home",
    "--rollout",
    "--state-file",
    "--session-hint",
)


def _source(pattern: str = CANONICAL_PATTERN) -> str:
    options = "\n".join(
        f'            "{option}"' if index == 0 else f'                | "{option}"'
        for index, option in enumerate(VALUE_OPTIONS)
    )
    return (
        "fn command_path(arguments: &[String]) -> Vec<String> {\n"
        "    let mut positional = Vec::new();\n"
        "    let mut index = 0usize;\n"
        "    while index < arguments.len() {\n"
        "        let value = &arguments[index];\n"
        "        if matches!(\n"
        "            value.as_str(),\n"
        f"{options}\n"
        "        ) {\n"
        "            index += 2;\n"
        "            continue;\n"
        "        }\n"
        "        positional.push(value.clone());\n"
        "        index += 1;\n"
        "    }\n"
        "    if matches!(\n"
        "        positional.first().map(String::as_str),\n"
        f"        {pattern}\n"
        "    ) {\n"
        "        positional.truncate(1);\n"
        "    } else {\n"
        "        positional.truncate(2);\n"
        "    }\n"
        "    positional\n"
        "}\n"
        "\n"
        "fn executable_exists(path: &Path) -> bool {\n"
        "    path.is_file()\n"
        "}\n"
    )


def test_selector_option_value_repair_migrates_legacy_single_route_pattern(
    tmp_path: Path,
) -> None:
    target = tmp_path / "syntavra.rs"
    target.write_text(_source(OLD_PATTERN), encoding="utf-8")

    assert MODULE.repair(target) is True
    first = target.read_text(encoding="utf-8")
    assert OLD_PATTERN not in first
    assert first.count(CANONICAL_PATTERN) == 1
    assert all(f'"{option}"' in first for option in VALUE_OPTIONS)
    assert first.count("positional.truncate(1);") == 1

    assert MODULE.repair(target) is False
    assert target.read_text(encoding="utf-8") == first


def test_selector_option_value_repair_accepts_canonical_source(
    tmp_path: Path,
) -> None:
    target = tmp_path / "syntavra.rs"
    canonical = _source()
    target.write_text(canonical, encoding="utf-8")

    assert MODULE.repair(target) is False
    assert target.read_text(encoding="utf-8") == canonical


def test_selector_option_value_repair_rejects_missing_value_option(
    tmp_path: Path,
) -> None:
    target = tmp_path / "syntavra.rs"
    broken_options = _source().replace('                | "--session-hint"\n', "")
    target.write_text(broken_options, encoding="utf-8")

    with pytest.raises(RuntimeError, match="value options missing"):
        MODULE.repair(target)
    assert target.read_text(encoding="utf-8") == broken_options


def test_selector_option_value_repair_rejects_duplicated_single_route(
    tmp_path: Path,
) -> None:
    target = tmp_path / "syntavra.rs"
    duplicated_route = _source().replace(
        "    if matches!(\n",
        '    let _duplicate_route_marker = "mcp";\n    if matches!(\n',
        1,
    )
    target.write_text(duplicated_route, encoding="utf-8")

    with pytest.raises(RuntimeError, match="single routes missing or duplicated"):
        MODULE.repair(target)


def test_selector_option_value_repair_rejects_duplicate_truncation_branch(
    tmp_path: Path,
) -> None:
    target = tmp_path / "syntavra.rs"
    duplicated_truncation = _source().replace(
        "    positional\n}\n",
        "    if positional.is_empty() {\n"
        "        positional.truncate(1);\n"
        "    }\n"
        "    positional\n}\n",
        1,
    )
    target.write_text(duplicated_truncation, encoding="utf-8")

    with pytest.raises(RuntimeError, match="truncation branch must be unique"):
        MODULE.repair(target)


def test_selector_option_value_repair_rejects_unsupported_route_pattern(
    tmp_path: Path,
) -> None:
    target = tmp_path / "syntavra.rs"
    drifted = _source().replace(CANONICAL_PATTERN, 'Some("rollout-tail")')
    target.write_text(drifted, encoding="utf-8")

    with pytest.raises(RuntimeError, match="must be old or canonical"):
        MODULE.repair(target)


def test_repository_selector_source_is_already_canonical() -> None:
    target = ROOT / "crates" / "syntavra-cli" / "src" / "bin" / "syntavra.rs"
    before = target.read_bytes()

    assert MODULE.repair(target) is False
    assert target.read_bytes() == before
