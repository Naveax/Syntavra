from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _isolated_environment(tmp_path: Path) -> dict[str, str]:
    env = dict(os.environ)
    for name in (
        "SYNTAVRA_ENGINE",
        "SYNTAVRA_PROJECT",
        "SYNTAVRA_STATE_ROOT",
        "SYNTAVRA_RUST_BIN",
    ):
        env.pop(name, None)
    home = tmp_path / "home"
    for name, path in {
        "HOME": home,
        "USERPROFILE": home,
        "APPDATA": tmp_path / "appdata",
        "LOCALAPPDATA": tmp_path / "localappdata",
        "XDG_CONFIG_HOME": tmp_path / "xdg-config",
        "XDG_STATE_HOME": tmp_path / "xdg-state",
        "XDG_CACHE_HOME": tmp_path / "xdg-cache",
        "TEMP": tmp_path / "tmp",
        "TMP": tmp_path / "tmp",
    }.items():
        path.mkdir(parents=True, exist_ok=True)
        env[name] = str(path)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    env["PYTHONUTF8"] = "1"
    return env


def _run_cli(tmp_path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    project = tmp_path / "project"
    project.mkdir(parents=True, exist_ok=True)
    state = tmp_path / "state"
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "syntavra_runtime",
            "--project",
            str(project),
            "--state-root",
            str(state),
            *arguments,
        ],
        cwd=ROOT,
        env=_isolated_environment(tmp_path),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def _run_rewrite_json(tmp_path: Path, *rewrite_arguments: str) -> tuple[dict, str]:
    completed = _run_cli(tmp_path, "run", "rewrite", *rewrite_arguments)
    assert completed.returncode == 0, {
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }
    assert "usage:" not in completed.stdout.casefold(), completed.stdout
    value = json.loads(completed.stdout)
    assert isinstance(value, dict)
    return value, completed.stdout


@pytest.mark.parametrize(
    ("with_separator", "without_separator"),
    [
        (
            ("--", "env", "CI=1", "git", "status"),
            ("env", "CI=1", "git", "status"),
        ),
        (("--", "git", "status"), ("git", "status")),
    ],
)
def test_cli_rewrite_drops_leading_dash_separator(
    tmp_path: Path,
    with_separator: tuple[str, ...],
    without_separator: tuple[str, ...],
) -> None:
    separated, separated_stdout = _run_rewrite_json(tmp_path / "dash", *with_separator)
    plain, plain_stdout = _run_rewrite_json(tmp_path / "plain", *without_separator)

    assert separated == plain
    assert separated["changed"] is True
    assert separated["safe"] is True
    assert separated["rule"] == "git-status"
    assert separated["reason"] == "reduce machine-irrelevant output"
    assert separated["original"] == list(without_separator)
    assert separated["rewritten"] == [*without_separator, "--porcelain=v2", "--branch"]
    assert "--" not in separated["original"]
    assert "--" not in separated["rewritten"]
    assert "usage:" not in separated_stdout.casefold()
    assert "usage:" not in plain_stdout.casefold()


def test_rewrite_engine_strips_only_a_leading_separator() -> None:
    from syntavra_runtime.command_rewriter import CommandRewriteEngine

    engine = CommandRewriteEngine()
    expected = engine.rewrite(["env", "CI=1", "git", "status"])
    assert engine.rewrite(["--", "env", "CI=1", "git", "status"]) == expected
    assert engine.rewrite("-- git status") == engine.rewrite("git status")
    assert engine.rewrite("-- env CI=1 git status") == expected

    preserved = engine.rewrite(["--", "git", "status", "--short"])
    assert preserved.changed is False
    assert preserved.safe is True
    assert preserved.rule == "git-status"
    assert preserved.reason == "explicit user format preserved"
    assert preserved.original == ("git", "status", "--short")

    middle = engine.rewrite(["git", "status", "--", "tracked-file"])
    assert middle.original == ("git", "status", "--", "tracked-file")
    assert middle.changed is True
    assert middle.rewritten[:4] == ("git", "status", "--", "tracked-file")

    empty = engine.rewrite(["--"])
    assert empty.changed is False
    assert empty.safe is False
    assert empty.original == ()
    assert empty.reason == "empty command"


def test_version_identity_stays_locked_to_0001_pre_release(tmp_path: Path) -> None:
    import syntavra_runtime
    from syntavra_runtime.mcp_server import MCPServer
    from syntavra_runtime.release_identity import CHANNEL, VERSION

    assert VERSION == "0.0.1"
    assert CHANNEL == "pre-release"
    assert syntavra_runtime.__version__ == "0.0.1"
    assert syntavra_runtime.__release_channel__ == "pre-release"
    assert MCPServer.VERSION == "0.0.1"

    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert notice.splitlines()[0].strip().startswith("Syntavra 0.0.1")
    assert "0.3.0" not in notice

    completed = _run_cli(tmp_path, "version")
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["identity"]["version"] == "0.0.1"
    assert payload["identity"]["channel"] == "pre-release"
    assert payload["identity"]["version_locked"] is True
