"""Structured JSON message definitions and protocol constants."""

from typing import Any, Dict, Optional
import uuid

PROTOCOL_VERSION = "2.0"
DEFAULT_PORT = 26104

# Message kinds
KIND_REQ = "req"
KIND_RES = "res"
KIND_EVT = "evt"

# Error codes
ERR_VERSION = "VERSION_MISMATCH"
ERR_AUTH = "AUTH_FAILED"
ERR_LOCKED = "SERVER_LOCKED"
ERR_FULL = "CAPACITY_FULL"
ERR_INVALID_REQ = "INVALID_REQUEST"
ERR_NOT_FOUND = "NOT_FOUND"
ERR_ROOM_STATE = "INVALID_ROOM_STATE"
ERR_RULE = "RULE_VIOLATION"
ERR_INTERNAL = "INTERNAL_ERROR"


def make_request(
    action: str,
    data: Optional[Dict[str, Any]] = None,
    req_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a client-to-server request envelope."""
    return {
        "kind": KIND_REQ,
        "id": req_id or uuid.uuid4().hex[:8],
        "action": action,
        "data": data or {},
    }


def make_response(
    req_id: str,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a successful server-to-client response envelope."""
    return {
        "kind": KIND_RES,
        "id": req_id,
        "ok": True,
        "data": data or {},
        "error": None,
    }


def make_error(
    req_id: str,
    code: str,
    message: str,
) -> Dict[str, Any]:
    """Build a failed server-to-client response envelope."""
    return {
        "kind": KIND_RES,
        "id": req_id,
        "ok": False,
        "data": {},
        "error": {"code": code, "message": message},
    }


def make_event(
    event: str,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build an asynchronous server-to-client push event envelope."""
    return {
        "kind": KIND_EVT,
        "event": event,
        "data": data or {},
    }
