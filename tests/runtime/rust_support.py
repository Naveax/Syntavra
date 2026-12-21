from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUST_SKIP_REASON = (
    "Rust selector unavailable: rust_retired=true and the Cargo registry "
    "dependencies are not available offline"
)


@functools.lru_cache(maxsize=1)
def cargo_offline_available() -> bool:
    """Return whether Cargo can resolve the locked workspace without network."""

    if shutil.which("cargo") is None:
        return False
    cargo_home = Path(os.environ.get("CARGO_HOME") or (Path.home() / ".cargo"))
    registry = cargo_home / "registry"
    has_registry_cache = any(
        (registry / name).is_dir() for name in ("cache", "src", "index")
    )
    if (
        not has_registry_cache
        and not (ROOT / "vendor").is_dir()
        and not (ROOT / ".cargo" / "config.toml").is_file()
    ):
        # No local Cargo registry or vendored source exists; an offline build
        # cannot resolve dependencies. Avoid invoking the rustup proxy, which
        # may attempt network toolchain resolution for the pinned toolchain.
        return False
    environment = dict(os.environ)
    environment["CARGO_NET_OFFLINE"] = "true"
    try:
        completed = subprocess.run(
            [
                "cargo",
                "metadata",
                "--locked",
                "--offline",
                "--format-version",
                "1",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


@functools.lru_cache(maxsize=1)
def selector_binary() -> Path:
    """Return the real Rust selector binary or skip when unavailable.

    Python-only assertions stay in their own tests and continue to execute.
    Differential tests call this helper only when they really need the Rust
    engine. Explicit ``SYNTAVRA_R38_SELECTOR`` overrides are honoured first so
    CI can supply a prebuilt binary.
    """

    selected = os.environ.get("SYNTAVRA_R38_SELECTOR")
    if selected:
        path = Path(selected)
        assert path.is_file(), path
        return path
    if shutil.which("cargo") is None:
        pytest.skip("Rust selector unavailable: cargo is not installed")
    if not cargo_offline_available():
        pytest.skip(RUST_SKIP_REASON)
    environment = dict(os.environ)
    environment["CARGO_NET_OFFLINE"] = "true"
    completed = subprocess.run(
        [
            "cargo",
            "build",
            "--quiet",
            "--locked",
            "--offline",
            "--bin",
            "syntavra",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=900,
        env=environment,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        pytest.skip(f"Rust selector unavailable: offline cargo build failed{suffix}")
    suffix = ".exe" if sys.platform == "win32" else ""
    path = ROOT / "target" / "debug" / f"syntavra{suffix}"
    if not path.is_file():
        pytest.skip(f"Rust selector unavailable: built binary missing at {path}")
    return path
