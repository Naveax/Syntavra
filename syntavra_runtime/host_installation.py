from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

from .codex_integration import (
    CODEX_CONFIG_PATH,
    CODEX_SKILL_PATH,
    mcp_entry as codex_mcp_entry,
    parse_config as parse_codex_config,
    render_config as render_codex_config,
    verify_entry as verify_codex_entry,
)
from .competitive_fabric import PlatformPlanBuilder
from .host_adapters import KNOWN_HOSTS, host_spec, negotiate
from .state import StateDB
from .util import canonical_json, sha256_bytes


_TEXT_BEGIN = "<!-- SYNTAVRA:BEGIN managed-host-integration -->"
_TEXT_END = "<!-- SYNTAVRA:END managed-host-integration -->"

# OpenCode v2.6.0 resolves its project write target in this exact order and uses
# the first existing file; a fresh project defaults to root ``opencode.jsonc``.
# Source evidence: ``opencode mcp add`` / Config.resolveConfigPath in v2.6.0.
OPENCODE_PROJECT_CONFIG_CANDIDATES: tuple[str, ...] = (
    "opencode.json",
    "opencode.jsonc",
    ".opencode/opencode.json",
    ".opencode/opencode.jsonc",
)
OPENCODE_FRESH_PROJECT_CONFIG = "opencode.jsonc"
OPENCODE_USER_CONFIG_CANDIDATES: tuple[str, ...] = (
    ".config/opencode/opencode.json",
    ".config/opencode/opencode.jsonc",
)
OPENCODE_FRESH_USER_CONFIG = ".config/opencode/opencode.jsonc"
OPENCODE_PROJECT_SKILL_PATH = ".opencode/skills/syntavra"
OPENCODE_USER_SKILL_PATH = ".config/opencode/skills/syntavra"
OPENCODE_MCP_SCHEMA = "opencode-v2-mcp-servers-local"
OPENCODE_JSONC_FALLBACK_NOTE = (
    "// Syntavra updated this OpenCode JSONC file; inline comments were not "
    "preserved. Existing keys were kept.\n"
)


def opencode_mcp_entry() -> dict[str, Any]:
    """Return the canonical OpenCode v2 local MCP entry for Syntavra."""

    return {"type": "local", "command": ["syntavra", "mcp"]}


def opencode_mcp_overlay() -> dict[str, Any]:
    return {"mcp": {"servers": {"syntavra": opencode_mcp_entry()}}}


def opencode_config_candidates(scope: str) -> tuple[str, ...]:
    if scope == "user":
        return OPENCODE_USER_CONFIG_CANDIDATES
    if scope == "project":
        return OPENCODE_PROJECT_CONFIG_CANDIDATES
    raise ValueError("scope must be project or user")


def opencode_fresh_config_path(scope: str) -> str:
    return OPENCODE_FRESH_USER_CONFIG if scope == "user" else OPENCODE_FRESH_PROJECT_CONFIG


def opencode_effective_config_path(root: Path, scope: str) -> str:
    """Return the first existing OpenCode config in v2 lookup order or the fresh default."""

    for relative in opencode_config_candidates(scope):
        candidate = root / relative
        if candidate.is_file():
            return relative
    return opencode_fresh_config_path(scope)


def opencode_skill_path(scope: str) -> str:
    if scope == "user":
        return OPENCODE_USER_SKILL_PATH
    if scope == "project":
        return OPENCODE_PROJECT_SKILL_PATH
    raise ValueError("scope must be project or user")


class _JsoncFormatError(ValueError):
    pass


@dataclass
class _JsoncMember:
    key: str
    key_start: int
    key_end: int
    value_start: int
    value_end: int
    node: Any


@dataclass
class _JsoncObject:
    start: int
    end: int
    members: list[_JsoncMember]

    def member(self, key: str) -> _JsoncMember | None:
        for member in self.members:
            if member.key == key:
                return member
        return None


def _skip_jsonc_space(text: str, index: int) -> int:
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n":
            index += 1
            continue
        if char == "/" and index + 1 < length:
            following = text[index + 1]
            if following == "/":
                index += 2
                while index < length and text[index] not in "\r\n":
                    index += 1
                continue
            if following == "*":
                end = text.find("*/", index + 2)
                if end < 0:
                    raise _JsoncFormatError("unterminated block comment")
                index = end + 2
                continue
        break
    return index


def _scan_jsonc_string(text: str, index: int) -> int:
    if index >= len(text) or text[index] != '"':
        raise _JsoncFormatError("expected string")
    index += 1
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == '"':
            return index + 1
        index += 1
    raise _JsoncFormatError("unterminated string")


def _strip_jsonc(text: str) -> str:
    source = text[1:] if text.startswith("\ufeff") else text
    output: list[str] = []
    index = 0
    length = len(source)
    while index < length:
        char = source[index]
        if char == '"':
            end = _scan_jsonc_string(source, index)
            output.append(source[index:end])
            index = end
            continue
        if char == "/" and index + 1 < length:
            following = source[index + 1]
            if following == "/":
                index += 2
                while index < length and source[index] not in "\r\n":
                    index += 1
                output.append(" ")
                continue
            if following == "*":
                end = source.find("*/", index + 2)
                if end < 0:
                    raise _JsoncFormatError("unterminated block comment")
                newlines = "\n" * source.count("\n", index, end + 2)
                output.append(newlines or " ")
                index = end + 2
                continue
        if char == ",":
            look = _skip_jsonc_space(source, index + 1)
            if look < length and source[look] in "}]":
                output.append(" ")
                index += 1
                continue
        output.append(char)
        index += 1
    return "".join(output)


def parse_jsonc(text: str) -> Any:
    """Parse JSONC (comments and trailing commas) into standard Python values."""

    if not isinstance(text, str):
        raise TypeError("JSONC document must be text")
    try:
        cleaned = _strip_jsonc(text)
        if not cleaned.strip():
            raise _JsoncFormatError("empty JSONC document")
        return json.loads(cleaned)
    except _JsoncFormatError as exc:
        raise ValueError(str(exc)) from exc
    except json.JSONDecodeError as exc:
        raise ValueError(str(exc)) from exc


def _parse_jsonc_value(text: str, index: int) -> tuple[Any, int]:
    length = len(text)
    if index >= length:
        raise _JsoncFormatError("unexpected end of document")
    char = text[index]
    if char == "{":
        start = index
        index += 1
        members: list[_JsoncMember] = []
        while True:
            index = _skip_jsonc_space(text, index)
            if index >= length:
                raise _JsoncFormatError("unterminated object")
            if text[index] == "}":
                return _JsoncObject(start, index + 1, members), index + 1
            if text[index] == ",":
                index += 1
                continue
            key_start = index
            key_end = _scan_jsonc_string(text, index)
            try:
                key = json.loads(text[key_start:key_end])
            except json.JSONDecodeError as exc:
                raise _JsoncFormatError(str(exc)) from exc
            index = _skip_jsonc_space(text, key_end)
            if index >= length or text[index] != ":":
                raise _JsoncFormatError("expected ':' in object")
            value_start = _skip_jsonc_space(text, index + 1)
            node, value_end = _parse_jsonc_value(text, value_start)
            members.append(_JsoncMember(str(key), key_start, key_end, value_start, value_end, node))
            index = value_end
    if char == "[":
        index += 1
        while True:
            index = _skip_jsonc_space(text, index)
            if index >= length:
                raise _JsoncFormatError("unterminated array")
            if text[index] == "]":
                return None, index + 1
            if text[index] == ",":
                index += 1
                continue
            _, index = _parse_jsonc_value(text, index)
    if char == '"':
        return None, _scan_jsonc_string(text, index)
    start = index
    while index < length:
        current = text[index]
        if current in " \t\r\n,}]":
            break
        if current == "/" and index + 1 < length and text[index + 1] in "/*":
            break
        index += 1
    if index == start:
        raise _JsoncFormatError(f"unexpected character at offset {start}")
    return None, index


def _parse_jsonc_structure(text: str) -> Any:
    source = text[1:] if text.startswith("\ufeff") else text
    index = _skip_jsonc_space(source, 0)
    node, end = _parse_jsonc_value(source, index)
    end = _skip_jsonc_space(source, end)
    if end != len(source):
        raise _JsoncFormatError("unexpected trailing content")
    return node


def _pretty_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _indent_json_block(value: Any, indent: str) -> str:
    return _pretty_json(value).replace("\n", "\n" + indent)


def _apply_text_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    result = text
    for start, end, replacement in sorted(edits, key=lambda item: item[0], reverse=True):
        result = result[:start] + replacement + result[end:]
    return result


def _line_start(text: str, offset: int) -> int:
    return text.rfind("\n", 0, offset) + 1


def _line_prefix(text: str, offset: int) -> str:
    return text[_line_start(text, offset):offset]


def _member_indent(text: str, member: _JsoncMember, parent_indent: str) -> str:
    prefix = _line_prefix(text, member.key_start)
    if prefix.strip() == "":
        return prefix
    return parent_indent + "  "


def _has_trailing_comma(text: str, last: _JsoncMember) -> bool:
    look = _skip_jsonc_space(text, last.value_end)
    return look < len(text) and text[look] == ","


def _insert_jsonc_member(text: str, obj: _JsoncObject, key: str, value: Any, parent_indent: str) -> str:
    close_brace = obj.end - 1
    close_line_start = _line_start(text, close_brace)
    close_prefix = text[close_line_start:close_brace]
    close_on_own_line = close_prefix.strip() == ""
    close_indent = close_prefix if close_on_own_line else parent_indent
    if obj.members:
        member_indent = _member_indent(text, obj.members[-1], parent_indent)
        if not member_indent:
            member_indent = parent_indent + "  "
    else:
        member_indent = (close_indent if close_on_own_line else parent_indent) + "  "
    member_text = f"{member_indent}{json.dumps(key, ensure_ascii=False)}: {_indent_json_block(value, member_indent)}"
    edits: list[tuple[int, int, str]] = []
    needs_comma = bool(obj.members) and not _has_trailing_comma(text, obj.members[-1])
    if close_on_own_line:
        if needs_comma:
            value_end = obj.members[-1].value_end
            edits.append((value_end, value_end, ","))
        edits.append((close_line_start, close_line_start, member_text + "\n"))
    else:
        prefix = ""
        if needs_comma:
            value_end = obj.members[-1].value_end
            if value_end == close_brace:
                prefix = ","
            else:
                edits.append((value_end, value_end, ","))
        edits.append((close_brace, close_brace, prefix + "\n" + member_text + "\n" + close_indent))
    return _apply_text_edits(text, edits)


def _replace_jsonc_value(text: str, member: _JsoncMember, value: Any, parent_indent: str) -> str:
    member_indent = _member_indent(text, member, parent_indent)
    rendered = _indent_json_block(value, member_indent)
    return text[:member.value_start] + rendered + text[member.value_end:]


def _jsonc_has_comments(text: str) -> bool:
    source = text[1:] if text.startswith("\ufeff") else text
    index = 0
    length = len(source)
    while index < length:
        char = source[index]
        if char == '"':
            try:
                index = _scan_jsonc_string(source, index)
            except _JsoncFormatError:
                return False
            continue
        if char == "/" and index + 1 < length and source[index + 1] in "/*":
            return True
        index += 1
    return False


def _expected_opencode_config(existing: Mapping[str, Any], entry: Mapping[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(dict(existing))
    mcp = merged.get("mcp")
    if not isinstance(mcp, dict):
        mcp = {}
    servers = mcp.get("servers")
    if not isinstance(servers, dict):
        servers = {}
    servers["syntavra"] = copy.deepcopy(dict(entry))
    mcp["servers"] = servers
    merged["mcp"] = mcp
    return merged


def _apply_entry_to_opencode_structure(text: str, root_node: Any, entry: dict[str, Any]) -> str | None:
    if not isinstance(root_node, _JsoncObject):
        return None
    mcp_member = root_node.member("mcp")
    if mcp_member is None:
        return _insert_jsonc_member(text, root_node, "mcp", {"servers": {"syntavra": entry}}, "")
    if not isinstance(mcp_member.node, _JsoncObject):
        return None
    mcp_indent = _member_indent(text, mcp_member, "")
    servers_member = mcp_member.node.member("servers")
    if servers_member is None:
        return _insert_jsonc_member(text, mcp_member.node, "servers", {"syntavra": entry}, mcp_indent)
    if not isinstance(servers_member.node, _JsoncObject):
        return None
    servers_indent = _member_indent(text, servers_member, mcp_indent)
    syntavra_member = servers_member.node.member("syntavra")
    if syntavra_member is None:
        return _insert_jsonc_member(text, servers_member.node, "syntavra", entry, servers_indent)
    return _replace_jsonc_value(text, syntavra_member, entry, servers_indent)


def render_opencode_config(existing_text: str | None) -> str:
    """Return OpenCode v2 JSONC text with ``mcp.servers.syntavra`` merged in.

    Existing keys and values are preserved. When the existing document is JSONC
    with comments, targeted edits keep comments intact; if in-place editing cannot
    be proven safe, the document is rewritten as valid JSONC with a leading note.
    """

    entry = opencode_mcp_entry()
    if existing_text is None:
        return _pretty_json(opencode_mcp_overlay()) + "\n"
    normalized = existing_text[1:] if existing_text.startswith("\ufeff") else existing_text
    parsed = parse_jsonc(normalized)
    if not isinstance(parsed, Mapping):
        raise ValueError("host config root must be an object")
    existing = dict(parsed)
    if "mcp" in existing:
        if not isinstance(existing["mcp"], Mapping):
            raise ValueError("host config key 'mcp' must be an object")
        mcp_value = existing["mcp"]
        if "servers" in mcp_value and not isinstance(mcp_value["servers"], Mapping):
            raise ValueError("host config key 'mcp.servers' must be an object")
        servers_value = mcp_value.get("servers")
        current = servers_value.get("syntavra") if isinstance(servers_value, Mapping) else None
    else:
        current = None
    if current == entry:
        return normalized
    expected = _expected_opencode_config(existing, entry)
    edited: str | None = None
    try:
        root_node = _parse_jsonc_structure(normalized)
        edited = _apply_entry_to_opencode_structure(normalized, root_node, entry)
        if edited is not None and parse_jsonc(edited) != expected:
            edited = None
    except (TypeError, ValueError):
        edited = None
    if edited is not None:
        return edited if edited.endswith("\n") else edited + "\n"
    note = OPENCODE_JSONC_FALLBACK_NOTE if _jsonc_has_comments(normalized) else ""
    return note + json.dumps(expected, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def render_opencode_config_without_syntavra(existing_text: str) -> str | None:
    """Remove Syntavra's OpenCode MCP entry; return None when the config becomes empty."""

    normalized = existing_text[1:] if existing_text.startswith("\ufeff") else existing_text
    parsed = parse_jsonc(normalized)
    if not isinstance(parsed, Mapping):
        raise ValueError("host config root must be an object")
    existing = copy.deepcopy(dict(parsed))
    mcp = existing.get("mcp")
    servers = mcp.get("servers") if isinstance(mcp, Mapping) else None
    if not isinstance(mcp, dict) or not isinstance(servers, dict) or "syntavra" not in servers:
        return normalized if normalized.endswith("\n") else normalized + "\n"
    del servers["syntavra"]
    if not servers:
        del mcp["servers"]
    if not mcp:
        del existing["mcp"]
    if not existing:
        return None
    note = OPENCODE_JSONC_FALLBACK_NOTE if _jsonc_has_comments(normalized) else ""
    return note + json.dumps(existing, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def is_syntavra_mcp_command(command: Any) -> bool:
    """Accept installed ``syntavra mcp`` and documented equivalent command forms."""

    if not isinstance(command, (list, tuple)) or not command:
        return False
    argv = [str(item) for item in command]
    if any(not item.strip() for item in argv):
        return False
    head = argv[0].replace("\\", "/").rsplit("/", 1)[-1].casefold()
    for suffix in (".exe", ".cmd", ".bat", ".com"):
        if head.endswith(suffix):
            head = head[: -len(suffix)]
            break
    rest = [item.casefold() for item in argv[1:]]
    if head == "syntavra":
        return "mcp" in rest
    if head in {"python", "pythonw", "py", "python3"} or head.startswith("python3."):
        for index, token in enumerate(argv[1:], start=1):
            if token == "-m" and index + 1 < len(argv):
                module = argv[index + 1].casefold()
                if module in {"syntavra_runtime", "syntavra_runtime.engine_entry", "syntavra_runtime.cli"}:
                    return "mcp" in [item.casefold() for item in argv[index + 2:]]
        return False
    if head in {"engine_entry.py", "mcp_server.py"}:
        return head == "mcp_server.py" or "mcp" in rest
    return False


def opencode_config_reasons(text: str) -> list[str]:
    try:
        config = parse_jsonc(text)
    except (TypeError, ValueError):
        return ["invalid-config-json"]
    if not isinstance(config, Mapping):
        return ["invalid-config-json"]
    mcp = config.get("mcp")
    servers = mcp.get("servers") if isinstance(mcp, Mapping) else None
    entry = servers.get("syntavra") if isinstance(servers, Mapping) else None
    if not isinstance(entry, Mapping):
        return ["missing-syntavra-mcp"]
    reasons: list[str] = []
    if entry.get("type") != "local":
        reasons.append("invalid-syntavra-mcp-type")
    command = entry.get("command")
    if not isinstance(command, list) or not is_syntavra_mcp_command(command):
        reasons.append("invalid-syntavra-mcp-command")
    if entry.get("disabled") is True:
        reasons.append("syntavra-mcp-disabled")
    return reasons


def prepare_opencode_config_change(root: Path, scope: str = "project") -> dict[str, Any]:
    """Validate/merge OpenCode config in memory without writing (for tool wrappers)."""

    relative = opencode_effective_config_path(root, scope)
    target = root / relative
    if target.exists() and not target.is_file():
        raise IsADirectoryError(target)
    existed = target.is_file()
    before_text: str | None = None
    if existed:
        try:
            before_text = target.read_text(encoding="utf-8", errors="strict")
        except UnicodeError as exc:
            raise ValueError(f"host config is not valid UTF-8: {target}: {exc}") from exc
    try:
        after_text = render_opencode_config(before_text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"host config is not valid JSON/JSONC: {target}: {exc}") from exc
    return {
        "path": str(target),
        "relative_path": relative,
        "existed": existed,
        "before_text": before_text,
        "after_text": after_text,
        "changed": after_text != before_text,
    }


def apply_prepared_opencode_config(change: Mapping[str, Any]) -> None:
    if not change.get("changed"):
        return
    HostInstallationManager._atomic_file(Path(str(change["path"])), str(change["after_text"]).encode("utf-8"))


def restore_opencode_config(change: Mapping[str, Any]) -> None:
    target = Path(str(change["path"]))
    if change.get("existed"):
        HostInstallationManager._atomic_file(target, str(change["before_text"]).encode("utf-8"))
    else:
        target.unlink(missing_ok=True)


def prepare_opencode_config_removal(root: Path, scope: str = "project") -> dict[str, Any]:
    for relative in opencode_config_candidates(scope):
        target = root / relative
        if target.is_file():
            before_text = target.read_text(encoding="utf-8", errors="strict")
            try:
                after_text = render_opencode_config_without_syntavra(before_text)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"host config is not valid JSON/JSONC: {target}: {exc}") from exc
            return {
                "path": str(target),
                "relative_path": relative,
                "existed": True,
                "before_text": before_text,
                "after_text": after_text,
                "remove_file": after_text is None,
                "changed": after_text != before_text,
            }
    return {"path": "", "relative_path": "", "existed": False, "before_text": None, "after_text": None, "remove_file": False, "changed": False}


def apply_prepared_opencode_removal(change: Mapping[str, Any]) -> None:
    if not change.get("existed"):
        return
    target = Path(str(change["path"]))
    if change.get("remove_file"):
        target.unlink(missing_ok=True)
        return
    if change.get("changed"):
        HostInstallationManager._atomic_file(target, str(change["after_text"]).encode("utf-8"))


def restore_prepared_opencode_removal(change: Mapping[str, Any]) -> None:
    if not change.get("existed"):
        return
    HostInstallationManager._atomic_file(Path(str(change["path"])), str(change["before_text"]).encode("utf-8"))


def opencode_config_status(root: Path, scope: str = "project") -> dict[str, Any]:
    relative = opencode_effective_config_path(root, scope)
    target = root / relative
    if not target.is_file():
        return {"configured": False, "path": "", "relative_path": relative, "reasons": ["missing-config"]}
    try:
        text = target.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeError):
        return {"configured": False, "path": str(target), "relative_path": relative, "reasons": ["invalid-config-json"]}
    reasons = opencode_config_reasons(text)
    return {
        "configured": not reasons,
        "path": str(target),
        "relative_path": relative,
        "reasons": reasons,
    }


@dataclass(frozen=True)
class InstallationChange:
    path: str
    kind: str
    action: str
    existed: bool
    before_hash: str
    after_hash: str
    backup_path: str


@dataclass(frozen=True)
class InstallationResult:
    transaction_id: str
    host: str
    scope: str
    root: str
    status: str
    changes: tuple[InstallationChange, ...]
    verification: dict[str, Any]
    created_at: float


class HostInstallationRollbackError(RuntimeError):
    """A host installation rollback failed after an apply or explicit rollback request."""

    def __init__(
        self,
        *,
        transaction_id: str,
        rollback_error: Exception,
        apply_error: Exception | None = None,
    ):
        self.transaction_id = transaction_id
        self.rollback_error = rollback_error
        self.apply_error = apply_error
        details = [
            f"transaction_id={transaction_id}",
            f"rollback_error={type(rollback_error).__name__}: {rollback_error}",
        ]
        if apply_error is not None:
            details.insert(1, f"apply_error={type(apply_error).__name__}: {apply_error}")
        super().__init__("host installation rollback failed: " + "; ".join(details))


class HostInstallationManager:
    """Atomic, reversible installer for Syntavra host integrations.

    Every write is staged, backed up, recorded in SQLite and rolled back on partial
    failure. Codex is handled through its current TOML/Agent-Skill contract, OpenCode
    through its v2 effective JSONC config (``mcp.servers.<name>`` local schema) and
    native Agent Skill directory, and older JSON hosts continue to use recursive
    merge semantics.
    """

    def __init__(
        self,
        path: Path,
        *,
        project: Path,
        skill_root: Path,
        home: Path | None = None,
    ):
        self.project = project.resolve(strict=True)
        self.skill_root = skill_root.resolve(strict=True)
        self.home = (home or Path.home()).resolve(strict=False)
        self.state = StateDB(path)
        self.storage = path.resolve(strict=False).parent / "host-installations"
        self.storage.mkdir(parents=True, exist_ok=True)
        if not (self.skill_root / "SKILL.md").is_file():
            raise FileNotFoundError(f"Syntavra skill source is incomplete: {self.skill_root}")
        with self.state.transaction(immediate=True) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS host_install_transactions(
                    transaction_id TEXT PRIMARY KEY,
                    host TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    root TEXT NOT NULL,
                    status TEXT NOT NULL,
                    manifest_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS host_install_host_idx
                    ON host_install_transactions(host,scope,created_at);
                """
            )

    def _root(self, scope: str) -> Path:
        if scope == "project":
            return self.project
        if scope == "user":
            return self.home
        raise ValueError("scope must be project or user")

    @staticmethod
    def _digest(path: Path) -> str:
        if not path.exists() and not path.is_symlink():
            return ""
        if path.is_symlink():
            return sha256_bytes(f"symlink:{os.readlink(path)}".encode("utf-8"))
        if path.is_file():
            return sha256_bytes(path.read_bytes())
        rows: list[tuple[str, str]] = []
        for child in sorted(path.rglob("*")):
            if child.is_symlink():
                rows.append((child.relative_to(path).as_posix(), f"symlink:{os.readlink(child)}"))
            elif child.is_file():
                rows.append((child.relative_to(path).as_posix(), sha256_bytes(child.read_bytes())))
        return sha256_bytes(canonical_json(rows))

    @staticmethod
    def _merge(base: Any, overlay: Any) -> Any:
        if isinstance(base, Mapping) and isinstance(overlay, Mapping):
            result = {str(key): value for key, value in base.items()}
            for key, value in overlay.items():
                name = str(key)
                result[name] = HostInstallationManager._merge(result[name], value) if name in result else value
            return result
        return overlay

    @staticmethod
    def _json_bytes(value: Mapping[str, Any]) -> bytes:
        return (json.dumps(dict(value), ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")

    def _safe_target(self, root: Path, relative: str) -> Path:
        candidate = root / relative
        cursor = root
        for part in Path(relative).parts:
            if part in {"", "."}:
                continue
            if part == "..":
                raise PermissionError(f"host path traversal rejected: {relative}")
            cursor = cursor / part
            if cursor.exists() and cursor.is_symlink():
                raise PermissionError(f"host path symlink rejected: {relative}")
        resolved_parent = candidate.parent.resolve(strict=False)
        try:
            resolved_parent.relative_to(root.resolve(strict=False))
        except ValueError as exc:
            raise PermissionError(f"host path escapes installation root: {relative}") from exc
        return candidate

    @staticmethod
    def _atomic_file(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=f".{path.name}.", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _path_exists(path: Path) -> bool:
        return path.exists() or path.is_symlink()

    @classmethod
    def _remove_path(cls, path: Path) -> None:
        if not cls._path_exists(path):
            return
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)

    @classmethod
    def _replace_staged_path(cls, staged: Path, target: Path) -> None:
        """Install a fully staged path without discarding the last live directory."""
        target.parent.mkdir(parents=True, exist_ok=True)
        if not cls._path_exists(target):
            os.replace(staged, target)
            return

        target_is_dir = target.is_dir() and not target.is_symlink()
        staged_is_dir = staged.is_dir() and not staged.is_symlink()
        if not target_is_dir and not staged_is_dir:
            os.replace(staged, target)
            return

        safety = target.parent / f".{target.name}.syntavra-safety-{uuid.uuid4().hex}"
        os.replace(target, safety)
        try:
            os.replace(staged, target)
        except Exception as install_exc:
            try:
                os.replace(safety, target)
            except Exception as restore_exc:
                raise RuntimeError(
                    "host target replacement and live-target recovery both failed: "
                    f"target={target}; safety_path={safety}; "
                    f"install_error={type(install_exc).__name__}: {install_exc}; "
                    f"restore_error={type(restore_exc).__name__}: {restore_exc}"
                ) from restore_exc
            raise
        else:
            cls._remove_path(safety)

    @classmethod
    def _stage_path_copy(cls, source: Path, target: Path, *, symlinks: bool) -> Path:
        """Copy a source completely beside target before any live-target mutation."""
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.parent / f".{target.name}.syntavra-stage-{uuid.uuid4().hex}"
        try:
            if source.is_dir() and not source.is_symlink():
                shutil.copytree(source, staged, symlinks=symlinks)
            elif source.is_symlink():
                staged.symlink_to(os.readlink(source), target_is_directory=source.is_dir())
            else:
                shutil.copy2(source, staged)
        except Exception:
            cls._remove_path(staged)
            raise
        return staged

    @classmethod
    def _copy_tree_atomic(cls, source: Path, target: Path) -> None:
        staged = cls._stage_path_copy(source, target, symlinks=False)
        try:
            cls._replace_staged_path(staged, target)
        finally:
            cls._remove_path(staged)

    @classmethod
    def _restore_previous(cls, target: Path, *, existed: bool, backup_path: str) -> None:
        if not existed:
            cls._remove_path(target)
            return
        if not backup_path:
            raise FileNotFoundError(f"missing host installation backup for existing target: {target}")
        backup = Path(backup_path)
        if not cls._path_exists(backup):
            raise FileNotFoundError(f"host installation backup missing: {backup}")
        staged = cls._stage_path_copy(backup, target, symlinks=True)
        try:
            cls._replace_staged_path(staged, target)
        finally:
            cls._remove_path(staged)

    @classmethod
    def _rollback_applied(cls, applied: list[tuple[Path, bool, str]]) -> None:
        for target, existed, backup_path in reversed(applied):
            cls._restore_previous(target, existed=existed, backup_path=backup_path)

    @staticmethod
    def _managed_text(existing: str, block: str) -> str:
        managed = f"{_TEXT_BEGIN}\n{block.rstrip()}\n{_TEXT_END}"
        if _TEXT_BEGIN in existing and _TEXT_END in existing:
            prefix, remainder = existing.split(_TEXT_BEGIN, 1)
            _, suffix = remainder.split(_TEXT_END, 1)
            return prefix.rstrip() + "\n\n" + managed + suffix
        if not existing.strip():
            return managed + "\n"
        return existing.rstrip() + "\n\n" + managed + "\n"

    def _backup(self, transaction: Path, root: Path, target: Path) -> str:
        if not target.exists() and not target.is_symlink():
            return ""
        relative = target.relative_to(root)
        backup = transaction / "backup" / relative
        backup.parent.mkdir(parents=True, exist_ok=True)
        if target.is_dir() and not target.is_symlink():
            shutil.copytree(target, backup, symlinks=True)
        elif target.is_symlink():
            backup.symlink_to(os.readlink(target))
        else:
            shutil.copy2(target, backup)
        return str(backup)

    def _skill_payload(self, target: Path) -> tuple[str, bytes | Path]:
        if target.suffix.casefold() in {".md", ".mdc", ".txt"} or target.name == "AGENTS.md":
            source = (self.skill_root / "SKILL.md").read_text(encoding="utf-8")
            existing = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
            return "managed-text", self._managed_text(existing, source).encode("utf-8")
        return "skill-directory", self.skill_root

    @staticmethod
    def _paths(host: str) -> tuple[str, str]:
        spec = host_spec(host)
        if host == "codex":
            return CODEX_CONFIG_PATH, CODEX_SKILL_PATH
        if host == "opencode":
            return OPENCODE_FRESH_PROJECT_CONFIG, OPENCODE_PROJECT_SKILL_PATH
        return spec.config_path, spec.skill_path

    def _opencode_paths(self, root: Path, scope: str) -> tuple[str, str]:
        return opencode_effective_config_path(root, scope), opencode_skill_path(scope)

    def _plan_opencode(self, *, scope: str) -> dict[str, Any]:
        root = self._root(scope)
        spec = host_spec("opencode")
        config_path, skill_path = self._opencode_paths(root, scope)
        negotiation = negotiate("opencode")
        return {
            "host": "opencode",
            "display_name": spec.display_name,
            "scope": scope,
            "project": str(self.project),
            "mode": negotiation["mode"],
            "enforced": negotiation["enforced"],
            "verified_adapter": spec.verified,
            "files": [
                {
                    "path": config_path,
                    "format": "jsonc",
                    "schema": OPENCODE_MCP_SCHEMA,
                    "merge": opencode_mcp_overlay(),
                },
                {"path": f"{skill_path}/SKILL.md", "source": "bundled syntavra skill"},
            ],
            "capabilities": {
                **asdict(spec),
                "config_path": config_path,
                "skill_path": skill_path,
                "config_candidates": list(opencode_config_candidates(scope)),
            },
            "validation": [
                "opencode debug config --standalone",
                "opencode mcp list --standalone",
                "syntavra status --doctor",
            ],
        }

    def plan(self, host: str, *, scope: str = "project") -> dict[str, Any]:
        normalized = host.casefold()
        if normalized == "opencode":
            return self._plan_opencode(scope=scope)
        if normalized != "codex":
            return PlatformPlanBuilder().plan(normalized, project=self.project, scope=scope)
        spec = host_spec(normalized)
        entry = codex_mcp_entry(("syntavra",), project=self.project, scope=scope)
        return {
            "host": "codex",
            "display_name": spec.display_name,
            "scope": scope,
            "project": str(self.project),
            "mode": negotiate("codex")["mode"],
            "enforced": negotiate("codex")["enforced"],
            "verified_adapter": spec.verified,
            "files": [
                {"path": CODEX_CONFIG_PATH, "format": "toml", "entry": entry},
                {"path": f"{CODEX_SKILL_PATH}/SKILL.md", "source": "bundled syntavra skill"},
            ],
            "capabilities": {**asdict(spec), "config_path": CODEX_CONFIG_PATH, "skill_path": CODEX_SKILL_PATH},
            "validation": ["codex mcp list", "syntavra status --doctor", "syntavra status"],
        }

    def apply(self, host: str, *, scope: str = "project", dry_run: bool = False) -> InstallationResult:
        normalized = host.casefold()
        if normalized not in KNOWN_HOSTS or normalized == "generic-mcp":
            raise ValueError(f"unsupported concrete host: {host}")
        spec = host_spec(normalized)
        root = self._root(scope)
        plan = self.plan(normalized, scope=scope)
        transaction_id = f"host-{int(time.time())}-{uuid.uuid4().hex[:12]}"
        transaction = self.storage / transaction_id
        changes: list[InstallationChange] = []
        staged: list[tuple[Path, str, bytes | Path, bool, str, str]] = []
        if normalized == "opencode":
            config_path, skill_path = self._opencode_paths(root, scope)
        else:
            config_path, skill_path = self._paths(normalized)

        if config_path:
            target = self._safe_target(root, config_path)
            if target.exists() and not target.is_file():
                raise IsADirectoryError(target)
            if normalized == "codex":
                existing_text = target.read_text(encoding="utf-8", errors="strict") if target.is_file() else ""
                entry = codex_mcp_entry(("syntavra",), project=self.project, scope=scope)
                rendered = render_codex_config(existing_text, entry).encode("utf-8")
                staged.append((target, "toml-config", rendered, target.exists(), self._digest(target), config_path))
            elif normalized == "opencode":
                existing_text = None
                if target.is_file():
                    try:
                        existing_text = target.read_text(encoding="utf-8", errors="strict")
                    except UnicodeError as exc:
                        raise ValueError(f"host config is not valid UTF-8: {target}: {exc}") from exc
                try:
                    rendered_text = render_opencode_config(existing_text)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"host config is not valid JSON/JSONC: {target}: {exc}") from exc
                staged.append((target, "jsonc-config", rendered_text.encode("utf-8"), target.exists(), self._digest(target), config_path))
            else:
                existing: dict[str, Any] = {}
                if target.is_file():
                    try:
                        loaded = json.loads(target.read_text(encoding="utf-8"))
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"host config is not valid JSON: {target}: {exc}") from exc
                    if not isinstance(loaded, Mapping):
                        raise TypeError(f"host config root must be an object: {target}")
                    existing = dict(loaded)
                overlay = next((row["merge"] for row in plan["files"] if row.get("path") == config_path), {})
                merged = self._merge(existing, overlay)
                staged.append((target, "json-config", self._json_bytes(merged), target.exists(), self._digest(target), config_path))

        if skill_path:
            target = self._safe_target(root, skill_path)
            kind, payload = self._skill_payload(target)
            staged.append((target, kind, payload, target.exists(), self._digest(target), skill_path))

        if dry_run:
            for target, kind, payload, existed, before_hash, relative in staged:
                if isinstance(payload, bytes):
                    after_hash = sha256_bytes(payload)
                else:
                    after_hash = self._digest(payload)
                changes.append(InstallationChange(relative, kind, "would-update" if existed else "would-create", existed, before_hash, after_hash, ""))
            return InstallationResult(
                transaction_id=transaction_id,
                host=normalized,
                scope=scope,
                root=str(root),
                status="dry-run",
                changes=tuple(changes),
                verification={"ok": True, "dry_run": True, "plan": plan},
                created_at=time.time(),
            )

        transaction.mkdir(parents=True, exist_ok=False)
        applied: list[tuple[Path, bool, str]] = []
        created_at = time.time()
        try:
            for target, kind, payload, existed, before_hash, relative in staged:
                backup_path = self._backup(transaction, root, target)
                if isinstance(payload, bytes):
                    self._atomic_file(target, payload)
                else:
                    self._copy_tree_atomic(payload, target)
                applied.append((target, existed, backup_path))
                after_hash = self._digest(target)
                action = "updated" if existed else "created"
                changes.append(InstallationChange(relative, kind, action, existed, before_hash, after_hash, backup_path))
            verification = self.verify(normalized, scope=scope)
            if not verification["ok"]:
                raise RuntimeError(f"installation verification failed: {verification['reasons']}")
            status = "applied"
        except Exception as apply_exc:
            try:
                self._rollback_applied(applied)
            except Exception as rollback_exc:
                raise HostInstallationRollbackError(
                    transaction_id=transaction_id,
                    apply_error=apply_exc,
                    rollback_error=rollback_exc,
                ) from rollback_exc
            shutil.rmtree(transaction, ignore_errors=True)
            raise

        result = InstallationResult(
            transaction_id=transaction_id,
            host=normalized,
            scope=scope,
            root=str(root),
            status=status,
            changes=tuple(changes),
            verification=verification,
            created_at=created_at,
        )
        manifest = transaction / "manifest.json"
        manifest.write_text(json.dumps(asdict(result), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        with self.state.transaction(immediate=True) as db:
            db.execute(
                "INSERT INTO host_install_transactions(transaction_id,host,scope,root,status,manifest_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (transaction_id, normalized, scope, str(root), status, json.dumps(asdict(result), ensure_ascii=False, sort_keys=True), created_at, time.time()),
            )
        return result

    def verify(self, host: str, *, scope: str = "project") -> dict[str, Any]:
        normalized = host.casefold()
        spec = host_spec(normalized)
        root = self._root(scope)
        reasons: list[str] = []
        details: dict[str, Any] = {}
        if normalized == "opencode":
            config_path, skill_path = self._opencode_paths(root, scope)
        else:
            config_path, skill_path = self._paths(normalized)
        if config_path:
            target = self._safe_target(root, config_path)
            if not target.is_file():
                reasons.append("missing-config")
            elif normalized == "codex":
                try:
                    entry = parse_codex_config(target.read_text(encoding="utf-8", errors="strict"))
                except (ValueError, UnicodeError):
                    reasons.append("invalid-config-toml")
                else:
                    if not entry:
                        reasons.append("missing-syntavra-mcp")
                    else:
                        reasons.extend(verify_codex_entry(entry, project=self.project, scope=scope))
                details["config"] = {"path": config_path, "hash": self._digest(target), "format": "toml"}
            elif normalized == "opencode":
                legacy_present = False
                try:
                    text = target.read_text(encoding="utf-8", errors="strict")
                except (OSError, UnicodeError):
                    reasons.append("invalid-config-json")
                else:
                    reasons.extend(opencode_config_reasons(text))
                    try:
                        parsed_config = parse_jsonc(text)
                    except (TypeError, ValueError):
                        parsed_config = None
                    if isinstance(parsed_config, Mapping):
                        legacy = parsed_config.get("mcpServers")
                        legacy_present = isinstance(legacy, Mapping) and "syntavra" in legacy
                details["config"] = {
                    "path": config_path,
                    "hash": self._digest(target),
                    "format": "jsonc",
                    "schema": OPENCODE_MCP_SCHEMA,
                    "lookup_order": list(opencode_config_candidates(scope)),
                    "effective": True,
                    "legacy_mcp_servers_present": legacy_present,
                }
            else:
                try:
                    config = json.loads(target.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    reasons.append("invalid-config-json")
                else:
                    syntavra = (config.get("mcpServers") or {}).get("syntavra") if isinstance(config, Mapping) else None
                    if not isinstance(syntavra, Mapping) or syntavra.get("command") != "syntavra":
                        reasons.append("missing-syntavra-mcp")
                    if spec.supports_pre_tool_hook or spec.supports_post_tool_hook:
                        hooks = config.get("hooks") if isinstance(config, Mapping) else None
                        if not isinstance(hooks, Mapping):
                            reasons.append("missing-hooks")
                details["config"] = {"path": config_path, "hash": self._digest(target), "format": "json"}
        if skill_path:
            target = self._safe_target(root, skill_path)
            if not target.exists():
                reasons.append("missing-skill")
            elif target.is_file():
                text = target.read_text(encoding="utf-8", errors="replace")
                if _TEXT_BEGIN not in text or _TEXT_END not in text:
                    reasons.append("unmanaged-skill-file")
            elif not (target / "SKILL.md").is_file():
                reasons.append("missing-skill-entrypoint")
            details["skill"] = {"path": skill_path, "hash": self._digest(target)}
        return {
            "ok": not reasons,
            "host": normalized,
            "scope": scope,
            "root": str(root),
            "mode": negotiate(normalized, installed=not reasons)["mode"],
            "reasons": reasons,
            "details": details,
        }

    def rollback(self, transaction_id: str) -> InstallationResult:
        with self.state.read() as db:
            row = db.execute(
                "SELECT * FROM host_install_transactions WHERE transaction_id=?",
                (transaction_id,),
            ).fetchone()
        if row is None:
            raise KeyError(transaction_id)
        if str(row["status"]) == "rolled-back":
            return InstallationResult(**json.loads(str(row["manifest_json"])))
        original = json.loads(str(row["manifest_json"]))
        root = Path(str(row["root"])).resolve(strict=False)
        rolled: list[InstallationChange] = []
        try:
            for raw in reversed(original["changes"]):
                change = InstallationChange(**raw)
                target = self._safe_target(root, change.path)
                self._restore_previous(target, existed=change.existed, backup_path=change.backup_path)
                rolled.append(InstallationChange(
                    path=change.path,
                    kind=change.kind,
                    action="restored" if change.existed else "removed",
                    existed=change.existed,
                    before_hash=change.after_hash,
                    after_hash=self._digest(target),
                    backup_path=change.backup_path,
                ))
        except Exception as rollback_exc:
            raise HostInstallationRollbackError(
                transaction_id=transaction_id,
                rollback_error=rollback_exc,
            ) from rollback_exc
        verification = {"ok": True, "rolled_back": True}
        result = InstallationResult(
            transaction_id=transaction_id,
            host=str(row["host"]),
            scope=str(row["scope"]),
            root=str(root),
            status="rolled-back",
            changes=tuple(reversed(rolled)),
            verification=verification,
            created_at=float(row["created_at"]),
        )
        with self.state.transaction(immediate=True) as db:
            db.execute(
                "UPDATE host_install_transactions SET status=?,manifest_json=?,updated_at=? WHERE transaction_id=?",
                ("rolled-back", json.dumps(asdict(result), ensure_ascii=False, sort_keys=True), time.time(), transaction_id),
            )
        return result

    def transactions(self, *, host: str = "", limit: int = 20) -> list[dict[str, Any]]:
        sql = "SELECT transaction_id,host,scope,root,status,created_at,updated_at FROM host_install_transactions"
        params: list[Any] = []
        if host:
            sql += " WHERE host=?"
            params.append(host.casefold())
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        with self.state.read() as db:
            return [dict(row) for row in db.execute(sql, params)]