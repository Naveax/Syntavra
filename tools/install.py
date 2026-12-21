#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "syntavra" / "scripts" / "platforms.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT.parent))


def _load_platforms():
    spec = importlib.util.spec_from_file_location("syntavra_platforms_script", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load platform installer: {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


platforms = _load_platforms()
_ORIGINAL_INSTALL = platforms.install
_ORIGINAL_UNINSTALL = platforms.uninstall
_ORIGINAL_STATUS = platforms.status
_ORIGINAL_DETECT = platforms.detect


def _root(scope: str, project: Path, home: Path) -> Path:
    if scope == "user":
        return home
    if scope == "project":
        return project
    raise ValueError("scope must be project or user")


def _opencode_install(platform_id: str, *, scope: str, project: Path, home: Path, force: bool = False, dry_run: bool = False):
    from syntavra_runtime.host_installation import (
        OPENCODE_MCP_SCHEMA,
        apply_prepared_opencode_config,
        prepare_opencode_config_change,
    )

    change = prepare_opencode_config_change(_root(scope, project, home), scope)
    target = Path(str(change["path"]))
    existed_before = target.exists()
    if dry_run:
        result = _ORIGINAL_INSTALL(platform_id, scope=scope, project=project, home=home, force=force, dry_run=True)
        result["mcp_config"] = {
            "dry_run": True,
            "path": change["path"],
            "relative_path": change["relative_path"],
            "changed": change["changed"],
            "schema": OPENCODE_MCP_SCHEMA,
        }
        return result
    skill_target = _root(scope, project, home) / platforms.platform_map()[platform_id]["project_target" if scope == "project" else "user_target"]
    skill_existed_before = skill_target.exists()
    result = _ORIGINAL_INSTALL(platform_id, scope=scope, project=project, home=home, force=force, dry_run=False)
    try:
        apply_prepared_opencode_config(change)
    except Exception:
        if result.get("changed") and not skill_existed_before:
            import shutil
            shutil.rmtree(skill_target, ignore_errors=True)
        raise
    result["mcp_config"] = {
        "path": change["path"],
        "relative_path": change["relative_path"],
        "changed": change["changed"],
        "schema": OPENCODE_MCP_SCHEMA,
    }
    return result


def _opencode_uninstall(platform_id: str, *, scope: str, project: Path, home: Path):
    from syntavra_runtime.host_installation import (
        OPENCODE_MCP_SCHEMA,
        apply_prepared_opencode_removal,
        prepare_opencode_config_removal,
    )

    change = prepare_opencode_config_removal(_root(scope, project, home), scope)
    result = _ORIGINAL_UNINSTALL(platform_id, scope=scope, project=project, home=home)
    apply_prepared_opencode_removal(change)
    result["mcp_config"] = {
        "path": change["path"],
        "changed": change["changed"],
        "removed_file": change["remove_file"],
        "schema": OPENCODE_MCP_SCHEMA,
    }
    return result


def _opencode_status(platform_id: str, *, scope: str, project: Path, home: Path):
    from syntavra_runtime.host_installation import OPENCODE_MCP_SCHEMA, opencode_config_status

    result = _ORIGINAL_STATUS(platform_id, scope=scope, project=project, home=home)
    status = opencode_config_status(_root(scope, project, home), scope)
    skill_installed = bool(result.get("installed"))
    result["skill_installed"] = skill_installed
    result["mcp_installed"] = bool(status["configured"])
    result["mcp_config_path"] = status["path"] or status["relative_path"]
    result["mcp_config_reasons"] = list(status["reasons"])
    result["mcp_schema"] = OPENCODE_MCP_SCHEMA
    result["installed"] = skill_installed and bool(status["configured"])
    return result


def _install(platform_id: str, **kwargs):
    if platform_id == "opencode":
        return _opencode_install(platform_id, **kwargs)
    return _ORIGINAL_INSTALL(platform_id, **kwargs)


def _uninstall(platform_id: str, **kwargs):
    if platform_id == "opencode":
        return _opencode_uninstall(platform_id, **kwargs)
    return _ORIGINAL_UNINSTALL(platform_id, **kwargs)


def _status(platform_id: str, **kwargs):
    if platform_id == "opencode":
        return _opencode_status(platform_id, **kwargs)
    return _ORIGINAL_STATUS(platform_id, **kwargs)


def _detect(project: Path, home: Path):
    rows = _ORIGINAL_DETECT(project, home)
    extra = [
        str(path)
        for path in (project / "opencode.json", project / "opencode.jsonc")
        if path.exists()
    ]
    if not extra:
        return rows
    existing = next((row for row in rows if row.get("platform") == "opencode"), None)
    if existing is None:
        rows.append({"platform": "opencode", "markers": extra})
    else:
        markers = list(existing.get("markers") or [])
        for marker in extra:
            if marker not in markers:
                markers.append(marker)
        existing["markers"] = markers
    return rows


platforms.install = _install
platforms.uninstall = _uninstall
platforms.status = _status
platforms.detect = _detect


if __name__ == "__main__":
    raise SystemExit(platforms.main())
