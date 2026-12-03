"""Safe, portable save/log file I/O, integrity hashing, and console encoding helpers."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_INVALID_WINDOWS_CHARS = frozenset(':*?"<>|')
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def sanitize_save_name(name: str | None, default: str = "career") -> str:
    """Validate a save basename strictly and return the safe stem (without `.json`).

    Rejects path separators (`/`, `\\`), `..`, empty names, invalid Windows
    filename characters (`:*?"<>|`), NUL bytes, non-ASCII/punctuation outside
    `[A-Za-z0-9_-]`, names longer than 64 chars, and Windows reserved device
    names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`).
    """
    if name is None:
        name = default
    if not isinstance(name, str):
        raise ValueError("Save name must be a string.")

    raw = name.strip()
    if not raw:
        raise ValueError("Save name cannot be empty.")

    if "/" in raw or "\\" in raw or ".." in raw or "\x00" in raw:
        raise ValueError(f"Unsafe path characters in save name: {name!r}")

    if any(ch in _INVALID_WINDOWS_CHARS for ch in raw):
        raise ValueError(f"Invalid filename characters in save name: {name!r}")

    stem = raw[:-5] if raw.lower().endswith(".json") else raw
    if not stem:
        raise ValueError("Save name cannot be empty.")

    if not _SAFE_NAME_RE.fullmatch(stem):
        raise ValueError(
            f"Save name {name!r} must match ^[A-Za-z0-9_-]{{1,64}}$ (optional .json suffix)."
        )

    if stem.upper() in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"Reserved Windows device name is not allowed: {name!r}")

    return stem


def slugify_safe_name(name: str, default: str = "career", max_length: int = 48) -> str:
    """Convert an arbitrary string (e.g. player or club name) into a safe filename stem."""
    raw = str(name or "")
    normalized = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", normalized).strip("_-")
    limit = max(1, min(64, int(max_length)))
    if len(slug) > limit:
        slug = slug[:limit].rstrip("_-")
    if not slug:
        slug = default
    if slug.upper() in _WINDOWS_RESERVED_NAMES:
        suffix = "_save"
        trimmed = slug[: max(1, limit - len(suffix))]
        slug = f"{trimmed}{suffix}"
    return sanitize_save_name(slug, default=default)


def resolve_safe_save_path(base_dir: Path | str, save_name: str, suffix: str = ".json") -> Path:
    """Resolve `save_name` + `suffix` strictly inside `base_dir` and reject escapes."""
    base = Path(base_dir).resolve()
    if not isinstance(suffix, str) or "/" in suffix or "\\" in suffix or ".." in suffix or "\x00" in suffix:
        raise ValueError(f"Unsafe suffix: {suffix!r}")
    if any(ch in _INVALID_WINDOWS_CHARS for ch in suffix):
        raise ValueError(f"Invalid characters in suffix: {suffix!r}")

    stem = sanitize_save_name(save_name)
    candidate = (base / f"{stem}{suffix}").resolve()
    if not candidate.is_relative_to(base):
        raise ValueError(f"Resolved save path escapes target directory: {save_name!r}")
    return candidate


def atomic_write_json(
    path: Path | str,
    data: Any,
    *,
    backup_suffix: str | None = ".bak",
    indent: int = 4,
) -> None:
    """Serialize JSON in memory, write+fsync to a same-dir temp file, back up, and replace."""
    target = Path(path)
    serialized = json.dumps(data, indent=indent, ensure_ascii=False)
    target.parent.mkdir(parents=True, exist_ok=True)

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(serialized)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())

        if backup_suffix and target.exists():
            if backup_suffix.lower().endswith(".json") and target.suffix.lower() == ".json":
                backup_path = target.with_name(f"{target.stem}{backup_suffix}")
            else:
                backup_path = target.with_name(f"{target.name}{backup_suffix}")
            shutil.copy2(target, backup_path)

        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def compute_integrity_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest over a save payload excluding `integrity_hash`."""
    data_copy = dict(payload)
    data_copy.pop("integrity_hash", None)
    canonical = json.dumps(data_copy, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_integrity_hash(data: dict[str, Any]) -> tuple[bool, str]:
    """Verify a save dict's `integrity_hash` using constant-time comparison.

    Legacy saves that do not contain an `integrity_hash` field are accepted
    gracefully, while missing/invalid types or mismatched hashes are rejected.
    """
    if not isinstance(data, dict):
        return False, "Save data must be a JSON object."

    if "integrity_hash" not in data or data["integrity_hash"] is None:
        return True, "legacy"

    stored = data["integrity_hash"]
    if not isinstance(stored, str) or not stored:
        return False, "Invalid integrity_hash format."

    expected = compute_integrity_hash(data)
    if hmac.compare_digest(stored, expected):
        return True, "ok"
    return False, "Save file integrity check failed (file may be corrupted or modified)."


def get_manager_save_dir() -> Path:
    """Return the manager career save directory (respecting `PRAG_GAME_SAVE_DIR`)."""
    override = os.environ.get("PRAG_GAME_SAVE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / "Documents" / "FootballGameSaves"


def get_player_save_dir() -> Path:
    """Return the player career save/log directory (respecting `PRAG_GAME_SAVE_DIR`)."""
    override = os.environ.get("PRAG_GAME_SAVE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.cwd()


def configure_console_encoding() -> None:
    """Reconfigure stdout/stderr to UTF-8 and enable Windows VT100 ANSI mode safely."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            enable_vt = 0x0004  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            invalid_handle = ctypes.c_void_p(-1).value
            for std_handle in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
                handle = kernel32.GetStdHandle(std_handle)
                if handle in (0, -1, invalid_handle):
                    continue
                mode = ctypes.c_uint32()
                if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                    if not (mode.value & enable_vt):
                        kernel32.SetConsoleMode(handle, mode.value | enable_vt)
        except Exception:
            pass
