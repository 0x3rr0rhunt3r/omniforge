"""Session cookies, CSRF double-submit and small crypto helpers.

Anonymous sessions are the only auth in the MVP, so the cookie *is* the
credential. Rules:

* session cookie: HttpOnly, SameSite=Lax, ``Secure`` in production;
* CSRF token: unguessable, stored in a readable cookie and mirrored in the
  ``X-CSRF-Token`` header on every unsafe request (double submit);
* unsafe requests with a foreign ``Origin`` are rejected before the token is
  even checked;
* the very first mutation may bootstrap a session (it can only create the
  caller's own empty session), after which the header is mandatory.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
from collections.abc import Sequence

from fastapi import Request

from app.core.errors import AppError

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_TOKEN_BYTES = 32


def new_csrf_token() -> str:
    return secrets.token_urlsafe(_TOKEN_BYTES)


def tokens_equal(left: str | None, right: str | None) -> bool:
    if not left or not right:
        return False
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def hash_ip(address: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{address}".encode()).hexdigest()


def _parse_ip(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(raw.strip())
    except ValueError:
        return None


def _is_trusted_proxy(
    address: str,
    trusted_proxies: Sequence[str],
) -> bool:
    peer = _parse_ip(address)
    if peer is None:
        return False
    for entry in trusted_proxies:
        try:
            network = ipaddress.ip_network(entry.strip(), strict=False)
        except ValueError:
            continue
        if peer in network:
            return True
    return False


def client_address(
    request: Request,
    trusted_proxies: Sequence[str] | None = None,
) -> str | None:
    """Client address as seen by the ASGI server or an explicitly trusted proxy.

    ``X-Forwarded-For`` is ignored unless the direct ASGI peer is listed in
    ``trusted_proxies``. When trusted, the header is walked from right to left
    and the first non-proxy IP is returned so callers cannot spoof an entry on
    the left side of the header.
    """
    peer = request.client.host if request.client else None
    if not peer or not trusted_proxies or not _is_trusted_proxy(peer, trusted_proxies):
        return peer

    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded:
        return peer

    chain = [part.strip() for part in forwarded.split(",") if part.strip()]
    for candidate in reversed(chain):
        parsed = _parse_ip(candidate)
        if parsed is None:
            continue
        if not _is_trusted_proxy(str(parsed), trusted_proxies):
            return str(parsed)
    return peer


def origin_allowed(origin: str | None, allowed_origins: list[str]) -> bool:
    if origin is None:
        return True
    return origin.rstrip("/") in {value.rstrip("/") for value in allowed_origins}


def enforce_origin(request: Request, allowed_origins: list[str]) -> None:
    if not origin_allowed(request.headers.get("origin"), allowed_origins):
        raise AppError(
            "FORBIDDEN",
            "Cross-origin request rejected.",
            status_code=403,
        )
