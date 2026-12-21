from __future__ import annotations

import hashlib
import inspect
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CARGO_TARGET = ROOT / "target"
_RUST_OWNED_TEST_MODULES = frozenset(
    {
        "tests/runtime/test_native_host_r38.py",
        "tests/runtime/test_dual_engine_public_surface_r38.py",
    }
)
_NATIVE_RUST_TEST_PREFIX = "tests/runtime/test_native_"
_NATIVE_RUST_TEST_SUFFIX = "_r38.py"


class _ClosingConnection(sqlite3.Connection):
    """SQLite connection whose context-manager exit also releases the handle.

    The stdlib context manager commits/rolls back but leaves the connection
    open. On Windows that keeps the database file locked until cyclic garbage
    collection, so temporary-directory cleanup fails. Some certification tools
    under ``tools/`` still use the stdlib form; closing here after the normal
    transaction exit keeps their temporary state removable without changing
    commit or rollback semantics.
    """

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> Any:
        try:
            return super().__exit__(exc_type, exc, traceback)
        finally:
            self.close()


def _install_sqlite_closing_factory() -> None:
    if sys.platform != "win32":
        return
    if getattr(sqlite3.connect, "_syntavra_closing_factory", False):
        return
    original_connect = sqlite3.connect

    def connect_with_closing_factory(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        if "factory" not in kwargs:
            kwargs["factory"] = _ClosingConnection
        return original_connect(*args, **kwargs)

    connect_with_closing_factory._syntavra_closing_factory = True  # type: ignore[attr-defined]
    sqlite3.connect = connect_with_closing_factory  # type: ignore[assignment]


def pytest_configure(config: Any) -> None:
    """Keep real Rust selector builds and runtime lookups on one exact path.

    R38 differential tests build the selector through Cargo and then execute
    ``target/debug/syntavra``. CI may provide a repository-wide
    ``CARGO_TARGET_DIR`` for unrelated build caching; allowing that value to
    redirect test-local builds makes the binary lookup fail after a successful
    Cargo invocation. Runtime tests therefore pin their own build output to the
    canonical path they verify on every platform.
    """

    del config
    os.environ["CARGO_TARGET_DIR"] = str(CANONICAL_CARGO_TARGET)
    _install_sqlite_closing_factory()


def pytest_make_parametrize_id(config: Any, val: object, argname: str) -> str | None:
    """Keep runtime test node IDs bounded on Windows.

    Pytest mirrors the current node ID into ``PYTEST_CURRENT_TEST``. Large
    security-boundary fixtures, such as R19's 64 KiB receipt transport case,
    can otherwise exceed Windows' environment-variable length limit before
    the test body runs.
    """

    del config
    if isinstance(val, str) and len(val) > 256:
        digest = hashlib.sha256(val.encode("utf-8")).hexdigest()[:16]
        return f"{argname}-len{len(val)}-sha256-{digest}"
    return None


def _test_source_requires_rust(item: Any) -> bool:
    function = getattr(item, "function", None)
    if function is None:
        return False
    try:
        source = inspect.getsource(function)
    except (OSError, TypeError):
        return False
    return any(
        marker in source
        for marker in (
            "_selector_binary(",
            "_rust_engine(",
            '"cargo"',
            "'cargo'",
            '_run("rust"',
            "_run('rust'",
        )
    )


def pytest_collection_modifyitems(config: Any, items: list[Any]) -> None:
    """Skip unavailable-Rust differentials in modules owned by other agents.

    Those files still invoke ``cargo`` directly. In an offline environment with
    ``rust_retired=true`` and an unusable Cargo registry they would block on the
    network instead of skipping. Their Python-only tests continue to execute.
    """

    del config
    if not items:
        return
    from tests.runtime.rust_support import RUST_SKIP_REASON, cargo_offline_available

    if cargo_offline_available():
        return
    for item in items:
        module = item.nodeid.split("::", 1)[0]
        if module in _RUST_OWNED_TEST_MODULES:
            if _test_source_requires_rust(item):
                item.add_marker(pytest.mark.skip(reason=RUST_SKIP_REASON))
            continue
        if (
            module.startswith(_NATIVE_RUST_TEST_PREFIX)
            and module.endswith(_NATIVE_RUST_TEST_SUFFIX)
        ):
            # Native R38 differential tests all require the real Rust selector
            # binary; skipping at collection avoids launching the Python half
            # of a differential that cannot complete in this environment.
            item.add_marker(pytest.mark.skip(reason=RUST_SKIP_REASON))
