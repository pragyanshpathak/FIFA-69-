"""Safe framed JSON networking protocol for LAN multiplayer.

Replaces raw pickle serialization over TCP sockets with:
- 4-byte big-endian length-prefixed UTF-8 JSON framing (max 64 KiB)
- Strict allowlisted Player serialization/deserialization with type & bounds checks
- Typed protocol envelopes (handshake, state, chat, continue, quit)
- Constant-time optional PIN/passphrase authentication (hmac.compare_digest)
- Terminal escape / control-character sanitization for chat & peer strings
- Safe basename sanitization for remote peer career log filenames
"""

from __future__ import annotations

import hmac
import json
import os
import re
import socket
import struct
from typing import Any, Iterable

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 65536  # 64 KiB hard upper bound
HEADER_STRUCT = struct.Struct("!I")
DEFAULT_SOCKET_TIMEOUT = 30.0
DISCOVERY_PORT = 54545
DISCOVERY_MAGIC = "FOOTBALL_HOST_AVAILABLE"

ALLOWED_MESSAGE_TYPES = frozenset({"handshake", "state", "chat", "continue", "quit"})

MAX_CHAT_LENGTH = 500
MAX_NAME_LENGTH = 64
MAX_TEXT_LENGTH = 256
MAX_LIST_ITEMS = 200

MILESTONE_KEYS = frozenset(
    {
        "first_goal",
        "first_assist",
        "first_trophy",
        "first_transfer",
        "ballon_dor",
        "world_cup",
    }
)

PLAYER_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "age": (10, 100),
    "skill": (-50, 1000),
    "fame": (-500, 100000),
    "matches": (0, 100000),
    "goals": (0, 100000),
    "assists": (0, 100000),
    "pace": (0, 500),
    "dribbling": (0, 500),
    "shooting": (0, 500),
    "passing": (0, 500),
    "defense": (0, 500),
}

PLAYER_STR_LIMITS: dict[str, int] = {
    "name": MAX_NAME_LENGTH,
    "nation": MAX_TEXT_LENGTH,
    "position": MAX_NAME_LENGTH,
    "club": MAX_TEXT_LENGTH,
    "idol": MAX_TEXT_LENGTH,
    "background": MAX_TEXT_LENGTH,
}

PLAYER_LIST_FIELDS = frozenset({"trophy_cabinet", "achievements"})

PLAYER_ALLOWLIST = frozenset(
    set(PLAYER_INT_BOUNDS)
    | set(PLAYER_STR_LIMITS)
    | PLAYER_LIST_FIELDS
    | {"milestones", "specialization"}
)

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

# Strip OSC (ESC ] ... BEL/ST or 8-bit 0x9d), DCS/SOS/PM/APC, CSI (ESC [ or 8-bit 0x9b),
# remaining 2-byte ESC sequences, and all C0 (0x00-0x1F, 0x7F) / C1 (0x80-0x9F) controls.
_ANSI_AND_CONTROL_RE = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"
    r"|\x9d[^\x07\x9c\x1b]*(?:\x07|\x9c|\x1b\\)?"
    r"|\x1b[PX^_][^\x1b]*(?:\x1b\\)?"
    r"|[\x90\x98\x9e\x9f][^\x9c\x1b]*(?:\x9c|\x1b\\)?"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|\x1b[ -/]*[@-~]"
    r"|[\x00-\x1f\x7f-\x9f]"
)

_UNSAFE_FILENAME_CHARS_RE = re.compile(r"[^A-Za-z0-9_-]+")


class ProtocolError(Exception):
    """Raised when framed JSON protocol validation or decoding fails."""


class FrameTooLargeError(ProtocolError):
    """Raised when a frame exceeds MAX_FRAME_BYTES."""


class PeerDisconnectedError(ProtocolError):
    """Raised when EOF is reached while reading from a peer socket."""


class AuthenticationError(ProtocolError):
    """Raised when PIN/passphrase handshake authentication fails."""


def sanitize_chat_text(text: Any, max_length: int = MAX_CHAT_LENGTH) -> str:
    """Strip ANSI/OSC escape sequences and C0/C1 control characters from text."""
    if not isinstance(text, str):
        raise ProtocolError(f"Expected string text, got {type(text).__name__}")
    cleaned = _ANSI_AND_CONTROL_RE.sub("", text)
    if max_length > 0 and len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


def sanitize_peer_filename(name: Any, default: str = "peer") -> str:
    """Return a safe single-component basename derived from an untrusted peer name."""
    raw = str(name) if name is not None else ""
    cleaned = _ANSI_AND_CONTROL_RE.sub("", raw)
    # Collapse any path separators, dots, whitespace, or non-ASCII/special chars to '_'
    slug = _UNSAFE_FILENAME_CHARS_RE.sub("_", cleaned).strip("_-")
    if not slug:
        slug = default
    if len(slug) > 48:
        slug = slug[:48].rstrip("_-") or default
    if slug.upper() in _WINDOWS_RESERVED_NAMES:
        slug = f"peer_{slug}"
    return slug


def save_peer_career_log(
    player_name: str,
    career_log: list[dict[str, Any]],
    directory: str | os.PathLike[str] = ".",
) -> str:
    """Safely save a career log JSON file using a sanitized basename inside directory."""
    safe_base = sanitize_peer_filename(player_name)
    filename = f"{safe_base}_career_log.json"
    base_dir = os.path.abspath(os.fspath(directory))
    target_path = os.path.abspath(os.path.join(base_dir, filename))
    if os.path.commonpath([base_dir, target_path]) != base_dir:
        raise ValueError(f"Unsafe log path derived from peer name: {player_name!r}")
    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(career_log, f, indent=4, ensure_ascii=False)
    return target_path


def verify_pin(expected_pin: str, provided_pin: Any) -> bool:
    """Constant-time comparison of session PINs/passphrases."""
    if not isinstance(expected_pin, str) or not isinstance(provided_pin, str):
        return False
    return hmac.compare_digest(
        expected_pin.encode("utf-8"),
        provided_pin.encode("utf-8"),
    )


def _recv_exact(sock: socket.socket, num_bytes: int) -> bytes:
    """Read exactly num_bytes from sock, raising PeerDisconnectedError on EOF."""
    chunks: list[bytes] = []
    remaining = num_bytes
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise PeerDisconnectedError("Peer closed the connection.")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def send_frame(
    sock: socket.socket,
    payload_obj: dict[str, Any],
    *,
    max_bytes: int = MAX_FRAME_BYTES,
) -> None:
    """Serialize a dict as UTF-8 JSON and send with a 4-byte big-endian length prefix."""
    if not isinstance(payload_obj, dict):
        raise ProtocolError("Frame payload must be a JSON object (dict).")
    try:
        encoded = json.dumps(
            payload_obj,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"Failed to encode JSON frame: {exc}") from exc

    if len(encoded) > max_bytes:
        raise FrameTooLargeError(
            f"Outbound frame size {len(encoded)} bytes exceeds limit {max_bytes}."
        )

    header = HEADER_STRUCT.pack(len(encoded))
    sock.sendall(header + encoded)


def recv_frame(
    sock: socket.socket,
    *,
    max_bytes: int = MAX_FRAME_BYTES,
) -> dict[str, Any]:
    """Receive a 4-byte length-prefixed UTF-8 JSON object from sock."""
    header = _recv_exact(sock, HEADER_STRUCT.size)
    (length,) = HEADER_STRUCT.unpack(header)
    if length == 0:
        raise ProtocolError("Received empty frame.")
    if length > max_bytes:
        raise FrameTooLargeError(
            f"Inbound frame size {length} bytes exceeds limit {max_bytes}."
        )

    body = _recv_exact(sock, length)
    try:
        decoded = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError(f"Invalid UTF-8 in frame: {exc}") from exc

    try:
        obj = json.loads(decoded)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"Malformed JSON in frame: {exc}") from exc

    if not isinstance(obj, dict):
        raise ProtocolError("Protocol frame must decode to a JSON object.")
    return obj


def send_message(
    sock: socket.socket,
    msg_type: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Send a typed protocol envelope over sock."""
    if msg_type not in ALLOWED_MESSAGE_TYPES:
        raise ProtocolError(f"Unsupported message type: {msg_type!r}")
    body = {} if payload is None else payload
    if not isinstance(body, dict):
        raise ProtocolError("Envelope payload must be a dict.")
    envelope = {
        "v": PROTOCOL_VERSION,
        "type": msg_type,
        "payload": body,
    }
    send_frame(sock, envelope)


def recv_message(
    sock: socket.socket,
    expected_types: Iterable[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Receive and validate a typed protocol envelope from sock."""
    frame = recv_frame(sock)
    version = frame.get("v")
    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"Unsupported protocol version: {version!r}")

    msg_type = frame.get("type")
    if not isinstance(msg_type, str) or msg_type not in ALLOWED_MESSAGE_TYPES:
        raise ProtocolError(f"Invalid message type: {msg_type!r}")

    payload = frame.get("payload")
    if not isinstance(payload, dict):
        raise ProtocolError("Envelope payload must be a JSON object.")

    if expected_types is not None:
        allowed = set(expected_types)
        if msg_type not in allowed:
            raise ProtocolError(
                f"Unexpected message type {msg_type!r}; expected one of {sorted(allowed)}."
            )

    return msg_type, payload


def _validate_int(field: str, value: Any, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError(f"Player field {field!r} must be an int.")
    if value < lo or value > hi:
        raise ProtocolError(
            f"Player field {field!r} value {value} out of allowed range [{lo}, {hi}]."
        )
    return value


def validate_player_dict(data: Any) -> dict[str, Any]:
    """Strictly validate and normalize an allowlisted Player dictionary."""
    if not isinstance(data, dict):
        raise ProtocolError("Player payload must be a JSON object.")

    unknown = set(data) - PLAYER_ALLOWLIST
    if unknown:
        raise ProtocolError(f"Unexpected player fields: {sorted(unknown)}")

    if "name" not in data:
        raise ProtocolError("Player payload missing required field 'name'.")

    clean: dict[str, Any] = {}

    for field, max_len in PLAYER_STR_LIMITS.items():
        if field not in data:
            continue
        raw = data[field]
        if not isinstance(raw, str):
            raise ProtocolError(f"Player field {field!r} must be a string.")
        sanitized = sanitize_chat_text(raw, max_length=max_len).strip()
        if field == "name" and not sanitized:
            raise ProtocolError("Player 'name' must not be empty.")
        clean[field] = sanitized

    for field, (lo, hi) in PLAYER_INT_BOUNDS.items():
        if field not in data:
            continue
        clean[field] = _validate_int(field, data[field], lo, hi)

    for field in PLAYER_LIST_FIELDS:
        if field not in data:
            continue
        raw_list = data[field]
        if not isinstance(raw_list, list):
            raise ProtocolError(f"Player field {field!r} must be a list.")
        if len(raw_list) > MAX_LIST_ITEMS:
            raise ProtocolError(
                f"Player field {field!r} exceeds maximum length {MAX_LIST_ITEMS}."
            )
        items: list[str] = []
        for item in raw_list:
            if not isinstance(item, str):
                raise ProtocolError(f"Items in {field!r} must be strings.")
            items.append(sanitize_chat_text(item, max_length=MAX_TEXT_LENGTH))
        clean[field] = items

    if "milestones" in data:
        raw_milestones = data["milestones"]
        if not isinstance(raw_milestones, dict):
            raise ProtocolError("Player field 'milestones' must be a dict.")
        unknown_ms = set(raw_milestones) - MILESTONE_KEYS
        if unknown_ms:
            raise ProtocolError(f"Unexpected milestone keys: {sorted(unknown_ms)}")
        milestones: dict[str, bool] = {}
        for key in MILESTONE_KEYS:
            val = raw_milestones.get(key, False)
            if not isinstance(val, bool):
                raise ProtocolError(f"Milestone {key!r} must be a bool.")
            milestones[key] = val
        clean["milestones"] = milestones

    if "specialization" in data:
        spec = data["specialization"]
        if spec is None:
            clean["specialization"] = None
        elif isinstance(spec, str):
            clean["specialization"] = sanitize_chat_text(spec, max_length=MAX_NAME_LENGTH)
        else:
            raise ProtocolError("Player field 'specialization' must be a string or None.")

    return clean


def serialize_player(player: Any) -> dict[str, Any]:
    """Extract and validate allowlisted fields from a Player instance into a JSON-safe dict."""
    raw: dict[str, Any] = {}
    for field in PLAYER_ALLOWLIST:
        if hasattr(player, field):
            val = getattr(player, field)
            if isinstance(val, list):
                raw[field] = list(val)
            elif isinstance(val, dict):
                raw[field] = dict(val)
            else:
                raw[field] = val
    return validate_player_dict(raw)


def apply_player_state(player: Any, data: dict[str, Any]) -> None:
    """Validate incoming player state and apply ONLY allowlisted attributes to player."""
    clean = validate_player_dict(data)
    for key, value in clean.items():
        if key in PLAYER_ALLOWLIST:
            setattr(player, key, value)


def deserialize_player(data: dict[str, Any], player_cls: type | None = None) -> Any:
    """Validate incoming player dict and construct a Player instance safely."""
    clean = validate_player_dict(data)
    if player_cls is None:
        from football import Player as football_player_cls

        player_cls = football_player_cls
    player = player_cls(clean["name"])
    for key, value in clean.items():
        if key in PLAYER_ALLOWLIST:
            setattr(player, key, value)
    return player


def parse_discovery_packet(data: bytes) -> dict[str, Any] | None:
    """Parse and validate a UDP LAN host discovery JSON packet."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > 1024:
        return None
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("magic") != DISCOVERY_MAGIC:
        return None
    if payload.get("v", PROTOCOL_VERSION) != PROTOCOL_VERSION:
        return None
    port = payload.get("port", 9999)
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        return None
    raw_name = payload.get("host_name", "")
    if not isinstance(raw_name, str):
        return None
    return {
        "port": port,
        "host_name": sanitize_chat_text(raw_name, max_length=MAX_NAME_LENGTH),
    }
